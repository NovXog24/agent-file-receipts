"""The same tools for any agent that speaks MCP, such as Hermes Agent or Claude Code. Standard input and output only, no network port.

It understands both the older start-up (initialize, up to version 2025-11-25) and the newer one (server/discover, 2026-07-28).
"""
from __future__ import annotations

import json
import sys

from . import __version__, checker
from .workspace import TOOLS

MODERN, LEGACY = "2026-07-28", ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META = "io.modelcontextprotocol/"
MAX_LINE = 4_000_000
ABOUT = {"name": "agent-file-receipts", "version": __version__}
HOW = ("Use these tools for every file in the workspace. Paths are relative to the workspace, for example notes/today.md. "
       "A write counts only when the tool answers ok. Call file_receipt before you tell the user what you saved.")
RECEIPT_TOOL = {"name": "file_receipt", "description": "What was really saved, read and refused so far, taken from the log and the disk.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}


class Error(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.body = {"code": code, "message": message, **({"data": data} if data is not None else {})}


def answer(method, params, workspace):
    params = params if isinstance(params, dict) else {}
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    version = meta.get(META + "protocolVersion")
    if version not in (None, MODERN):
        raise Error(-32022, "Unsupported protocol version", {"supported": [MODERN], "requested": version})
    extra = {"resultType": "complete", "_meta": {META + "serverInfo": ABOUT}} if version else {}
    cache = {"ttlMs": 0, "cacheScope": "private"} if version else {}
    if method == "server/discover":
        return {"supportedVersions": [MODERN], "capabilities": {"tools": {}}, "instructions": HOW, **extra, **cache}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {}}, "serverInfo": ABOUT, "instructions": HOW}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [*TOOLS, RECEIPT_TOOL], **extra, **cache}
    if method == "tools/call":
        name = params.get("name")
        if name == "file_receipt":
            text, failed = checker.make(workspace.log.records, workspace.root).text(), False
        else:
            result = workspace.call(name, params.get("arguments") or {})
            text, failed = json.dumps(result, ensure_ascii=False), not result["ok"]
        return {"content": [{"type": "text", "text": text}], "isError": failed, **extra}
    raise Error(-32601, "Method not found")


def serve(workspace, source=None, target=None):
    source, target = source or sys.stdin.buffer, target or sys.stdout.buffer
    while line := source.readline(MAX_LINE + 1):
        if not line.strip():
            continue
        number = None
        try:
            if len(line) > MAX_LINE:
                raise Error(-32600, "Message too long")
            try:
                message = json.loads(line)
            except ValueError:
                raise Error(-32700, "Parse error") from None
            if not isinstance(message, dict) or not isinstance(message.get("method"), str):
                if isinstance(message, dict) and ("result" in message or "error" in message):
                    continue                                             # an answer to something this server never asks
                raise Error(-32600, "Invalid request")
            number = message.get("id")
            if number is None:
                continue                                                 # a notification needs no answer
            reply = {"result": answer(message["method"], message.get("params"), workspace)}
        except Error as error:
            reply = {"error": error.body}
        except Exception:  # noqa: BLE001 - one bad call must not end the session
            reply = {"error": {"code": -32603, "message": "Internal error"}}
        target.write(json.dumps({"jsonrpc": "2.0", "id": number, **reply}, ensure_ascii=True).encode("ascii") + b"\n")
        target.flush()
