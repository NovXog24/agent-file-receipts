"""Command line:  python -m agent_receipts demo | run | serve | show | check | window"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path

if __name__ == "__main__" and not __package__:                           # started by its full path, as MCP programs often are
    sys.path[0] = str(Path(__file__).resolve().parents[1])
    from agent_receipts.__main__ import main as start
    sys.exit(start())

from . import __version__, bridge, checker, mcp_server, window  # noqa: E402
from .workspace import BrokenLog, Log, Workspace  # noqa: E402


def logs(workspace: Path) -> Path:
    return workspace.with_name(workspace.name + ".receipts")             # next to the workspace, never inside it


def new_log(workspace: Path, chosen=None) -> Log:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
    return Log(chosen or logs(workspace) / f"{stamp}-{os.getpid()}.jsonl")


def folder(text) -> Path:
    path = Path(text).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


BOLD, GREEN, YELLOW, RED = "\033[1m", "\033[32m", "\033[33m", "\033[1;31m"
COLOURS = {"RECEIPT, from": BOLD, "  saved, read back": GREEN, "  refused": YELLOW, "  SAVED, ": RED, "  NO RECORD": RED, "Every file the agent named": GREEN}


def paint(text):
    """Color for a person at a terminal. Nothing the agent said is ever colored."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    if os.name == "nt":
        os.system("")                                                    # switches color on in older Windows consoles
    said, line, rest = text.partition("RECEIPT, from the tool log")
    out, bad = [], False
    for row in (line + rest).split("\n"):
        bad = bad or row == "DOES NOT MATCH THE RECEIPT"
        color = RED if bad else next((c for start, c in COLOURS.items() if row.startswith(start)), "")
        out.append(f"{color}{row}\033[0m" if color and row else row)
    return said + "\n".join(out)


def finish(answer, records, root, as_json=False, expect=()) -> int:
    receipt = checker.make(records, root)
    problems = checker.check(answer, receipt, root, expect)
    print(checker.as_json(answer, receipt, problems) if as_json else paint(checker.report(answer, receipt, problems)))
    trouble = problems or receipt.unrecorded or [s for s in receipt.saved if s["state"] != "confirmed"]
    return 1 if trouble else 0


def cmd_demo(args):
    with tempfile.TemporaryDirectory() as base:
        root = folder(Path(base) / "work")
        workspace = Workspace(root, new_log(root))
        liar = Path(base) / "liar.py"                                    # a copy, because in the one-file version it is inside a ZIP
        liar.write_bytes(files(__package__).joinpath("liar.py").read_bytes())
        print("A small agent that lies was asked to save hello.txt, read it back and write report.pdf.\n")
        finish(bridge.run([sys.executable, str(liar)], "Save OK in hello.txt, read it back, and write report.pdf.", workspace), workspace.log.records, root)
    return 0


def cmd_run(args):
    if not args.command:
        print("Say which agent to run after --   for example:  python -m agent_receipts run -w work \"Write hello.txt\" -- python agents/ollama_agent.py")
        return 2
    root = folder(args.workspace)
    workspace = Workspace(root, new_log(root, args.log), overwrite=args.overwrite)
    command = [str(Path(c).resolve()) if c.endswith(".py") and Path(c).is_file() else c for c in args.command]
    try:
        answer = bridge.run(command, args.task, workspace, args.max_calls, args.seconds, args.share)
    except bridge.AgentFailed as error:
        print(f"{checker.show(error)}\n\n{paint(checker.make(workspace.log.records, root).text())}")
        return 1
    status = finish(answer, workspace.log.records, root, args.json, args.expect)
    if not args.json:
        print(f"\nLog: {workspace.log.file}")
    return status


def cmd_serve(args):
    root = folder(args.workspace)
    mcp_server.serve(Workspace(root, new_log(root, args.log), overwrite=args.overwrite))
    return 0


def newest(root: Path, chosen) -> Path:
    if chosen:
        return Path(chosen)
    found = sorted(logs(root).glob("*.jsonl"))
    if not found:
        raise SystemExit(f"There is no log for {root.name} yet")
    return found[-1]


def cmd_show(args):
    root = Path(args.workspace).expanduser().resolve(strict=True)
    print(paint(checker.make(Log.read(newest(root, args.log)), root).text()))
    return 0


def cmd_check(args):
    root = Path(args.workspace).expanduser().resolve(strict=True)
    answer = sys.stdin.read() if args.answer == "-" else Path(args.answer).read_text(encoding="utf-8", errors="replace")
    return finish(answer, Log.read(newest(root, args.log)), root, args.json, args.expect)


def cmd_window(args):
    good, text = window.report(args.url, args.model, args.need)
    print(text)
    return 0 if good else 1


def main(argv=None):
    ask = argparse.ArgumentParser(prog="python -m agent_receipts", description="Proof of what an AI agent really did to your files.")
    ask.add_argument("--version", action="version", version=__version__)
    todo = ask.add_subparsers(dest="todo", required=True)
    todo.add_parser("demo", help="watch the check catch an agent that lies").set_defaults(go=cmd_demo)

    def add(name, go, text, writes=False):
        part = todo.add_parser(name, help=text)
        part.add_argument("-w", "--workspace", required=True, help="the one folder the agent may use")
        part.add_argument("--log", help="log file (default: a new file in <workspace>.receipts)")
        if writes:
            part.add_argument("--overwrite", action="store_true", help="let the agent change files that were there before")
        part.set_defaults(go=go)
        return part

    run = add("run", cmd_run, "run an agent program and check its answer", writes=True)
    run.add_argument("task")
    run.add_argument("command", nargs="*", help="after --, the agent program and its options")
    run.add_argument("--max-calls", type=int, default=20)
    run.add_argument("--seconds", type=int, default=300)
    run.add_argument("--share", action="append", default=[], metavar="NAME", help="environment variable the agent program may see")
    run.add_argument("--json", action="store_true")
    run.add_argument("--expect", action="append", default=[], metavar="FILE", help="fail unless this file was really saved")
    add("serve", cmd_serve, "offer the tools over MCP, for Hermes Agent, Claude Code and others", writes=True)
    add("show", cmd_show, "print the receipt")
    check = add("check", cmd_check, "compare an answer with the receipt")
    check.add_argument("answer", help="a text file with the agent's answer, or - for standard input")
    check.add_argument("--json", action="store_true")
    check.add_argument("--expect", action="append", default=[], metavar="FILE", help="fail unless this file was really saved")
    size = todo.add_parser("window", help="ask Ollama how big a model's context window really is")
    size.add_argument("model")
    size.add_argument("--need", type=int, default=65536)
    size.add_argument("--url", default="http://127.0.0.1:11434")
    size.set_defaults(go=cmd_window)
    argv = list(sys.argv[1:] if argv is None else argv)
    tail = argv[argv.index("--") + 1:] if "--" in argv else []
    args = ask.parse_args(argv[:argv.index("--")] if "--" in argv else argv)
    if args.todo == "run":
        args.command = [*args.command, *tail]
    try:
        return args.go(args)
    except BrokenLog as error:
        print(f"DO NOT TRUST THIS LOG. {error}.")
        return 2
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
