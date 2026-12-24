"""Runs an agent as a separate program and keeps the hands on this side.

The agent program talks JSON, one object per line:

  it gets     {"task": "...", "tools": [...]}
  it sends    {"type": "tool_call", "id": "1", "name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}
  it gets     {"id": "1", "result": {"ok": true, ...}}
  it sends    {"type": "done", "text": "its answer"}

It can only ask. This side decides, does the work, checks it and writes it down. The program starts in an empty
folder with a nearly empty environment, so your keys and tokens are not handed to it. That is not a sandbox: a
hostile program still runs as you. The receipt shows any change to the workspace that did not come through the tools.
"""
from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import tempfile
import threading
import time

from .workspace import TOOLS

MAX_LINE, MAX_ANSWER = 400_000, 32_000
KEEP = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "COMSPEC", "PATHEXT")


class AgentFailed(RuntimeError):
    pass


def _pump(stream, lines):
    while True:
        line = stream.readline(MAX_LINE + 1)
        lines.put(line)
        if not line or len(line) > MAX_LINE:
            return


def _drain(stream, tail):
    while chunk := stream.read(4096):
        tail[:] = (bytes(tail) + chunk)[-2000:]


def _stop(process):
    if process.poll() is None:
        try:
            process.terminate() if os.name == "nt" else os.killpg(process.pid, signal.SIGTERM)
            process.wait(3)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            process.kill() if os.name == "nt" else os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def _close(process, readers):
    """The program is gone, so both readers reach the end; then every pipe is closed."""
    for reader in readers:
        reader.join(2)
    for stream in (process.stdin, process.stdout, process.stderr):
        try:
            stream.close()
        except OSError:
            pass


def run(command, task, workspace, max_calls=20, seconds=300, share=()):
    """Returns the agent's final words. What it really did is in workspace.log."""
    end, lines, tail = time.monotonic() + seconds, queue.Queue(), bytearray()
    with tempfile.TemporaryDirectory(prefix="agent-", ignore_cleanup_errors=True) as home:
        env = {k: os.environ[k] for k in (*KEEP, *share) if k in os.environ} | {"HOME": home, "USERPROFILE": home, "TMPDIR": home, "TEMP": home, "TMP": home, "PYTHONDONTWRITEBYTECODE": "1"}
        process = subprocess.Popen(command, cwd=home, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=os.name != "nt")
        readers = [threading.Thread(target=_pump, args=(process.stdout, lines), daemon=True),
                   threading.Thread(target=_drain, args=(process.stderr, tail), daemon=True)]
        for reader in readers:
            reader.start()

        def send(message):
            try:
                process.stdin.write(json.dumps(message).encode("ascii") + b"\n")
                process.stdin.flush()
            except OSError:
                pass                                                    # it stopped; the next read says why

        try:
            send({"task": task, "tools": TOOLS})
            calls = 0
            while True:
                try:
                    line = lines.get(timeout=max(0.01, end - time.monotonic()))
                except queue.Empty:
                    raise AgentFailed(f"The agent did not finish within {seconds} seconds") from None
                if not line:
                    process.wait(3)
                    readers[1].join(1)
                    why = tail.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no message"]
                    raise AgentFailed("The agent stopped early: " + why[0][:200])
                if len(line) > MAX_LINE:
                    raise AgentFailed("The agent sent a line that is too long")
                try:
                    message = json.loads(line)
                    kind = message["type"]
                except (ValueError, KeyError, TypeError):
                    raise AgentFailed("The agent sent something that is not in the protocol") from None
                if kind == "done" and isinstance(message.get("text"), str):
                    return message["text"][:MAX_ANSWER]
                if kind != "tool_call" or not isinstance(message.get("id"), (str, int)):
                    raise AgentFailed("The agent sent something that is not in the protocol")
                calls += 1
                if calls > max_calls:
                    raise AgentFailed(f"The agent asked for more than {max_calls} tool calls")
                send({"id": message["id"], "result": workspace.call(message.get("name"), message.get("arguments"))})
        finally:
            _stop(process)
            _close(process, readers)
