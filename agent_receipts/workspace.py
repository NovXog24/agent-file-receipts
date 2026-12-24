"""The only hands the agent gets: read, write and list files inside one folder. Every call is written down.

  * A path can never leave the folder. Links are not followed, not even when one appears halfway through a call.
  * A file that was there before the agent started stays as it is, unless you allow overwriting.
  * After every write the file is opened again and compared. Only then does the tool report success.
  * The log is one JSON line per call. Each line carries the hash of the line before it, so an edited log shows.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import secrets
import stat
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

MAX_PATH, MAX_WRITE, MAX_READ = 1024, 256_000, 1_000_000
MAX_FILES, MAX_BYTES = 5_000, 500_000_000
RESERVED = re.compile(r"^((con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(\..*)?|\.git|git~\d+)$", re.IGNORECASE)
LINKLIKE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)

_path = {"type": "string", "description": "File inside the workspace, for example notes/today.md"}
TOOLS = [
    {"name": "write_file", "description": "Save text to a file in the workspace. The file is read back before success is reported.",
     "inputSchema": {"type": "object", "properties": {"path": _path, "content": {"type": "string", "description": "The full text of the file"}},
                     "required": ["path", "content"], "additionalProperties": False}},
    {"name": "read_file", "description": "Read a text file in the workspace.",
     "inputSchema": {"type": "object", "properties": {"path": _path}, "required": ["path"], "additionalProperties": False}},
    {"name": "list_files", "description": "List the files in the workspace.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
]


class Refused(ValueError):
    """The tool did not do it. The reason is written for a person."""


class BrokenLog(ValueError):
    """The log was edited, cut in the middle or is not a log."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Log:
    """One JSON line per call, only ever added to."""

    def __init__(self, file):
        self.file = Path(file)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(self.file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))      # always a new file
        self.records: list[dict] = []

    @staticmethod
    def seal(record):
        return digest(json.dumps({k: v for k, v in record.items() if k != "seal"}, sort_keys=True, separators=(",", ":")).encode("ascii"))

    def add(self, tool, **fields):
        record = {"n": len(self.records) + 1, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tool": tool, **fields,
                  "prev": self.records[-1]["seal"] if self.records else "0" * 64}
        record["seal"] = self.seal(record)
        with open(self.file, "a", encoding="ascii", newline="\n") as out:
            out.write(json.dumps(record) + "\n")
            out.flush()
            os.fsync(out.fileno())
        self.records.append(record)
        return record

    @classmethod
    def read(cls, file):
        """The records of a finished log. Raises BrokenLog at the first line that does not fit."""
        records, prev = [], "0" * 64
        for n, line in enumerate(Path(file).read_text(encoding="ascii", errors="strict").splitlines(), 1):
            try:
                record = json.loads(line)
                fits = record["n"] == n and record["prev"] == prev and record["seal"] == cls.seal(record)
            except (ValueError, KeyError, TypeError) as error:
                raise BrokenLog(f"Line {n} of the log cannot be read") from error
            if not fits:
                raise BrokenLog(f"The log was changed at line {n}")
            records.append(record)
            prev = record["seal"]
        if not records or records[0]["tool"] != "start":
            raise BrokenLog("This is not a receipts log")
        return records


def key(path: str) -> str:
    """Two names that a Mac or Windows disk treats as one file get one key."""
    return unicodedata.normalize("NFC", path).casefold()


def is_link(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & LINKLIKE)


def walk(root: Path):
    """(path inside the folder, full path, info) for every real file. Links are never followed."""
    for folder, names, files in os.walk(root, followlinks=False):
        names[:] = sorted(n for n in names if n.lower() != ".git" and not is_link(os.lstat(os.path.join(folder, n))))
        for name in sorted(files):
            full = os.path.join(folder, name)
            info = os.lstat(full)
            if stat.S_ISREG(info.st_mode) and not is_link(info):
                yield Path(full).relative_to(root).as_posix(), full, info


def inventory(root: Path) -> dict[str, str]:
    """{path: hash} for the whole folder, so a change made behind the tools can be seen."""
    found, total = {}, 0
    for path, full, info in walk(root):
        total += info.st_size
        if len(found) >= MAX_FILES or total > MAX_BYTES:
            raise ValueError("This folder is too big to watch. Give the agent a folder of its own.")
        with open(full, "rb") as file:
            found[path] = hashlib.file_digest(file, "sha256").hexdigest()
    return found


class Workspace:
    def __init__(self, root, log: Log, overwrite=False):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("The workspace must be a folder")
        if log.file.resolve().is_relative_to(self.root):
            raise ValueError("The log must be outside the workspace, where the agent cannot reach it")
        self.log, self.overwrite, self.mine = log, overwrite, set()
        before = inventory(self.root)
        self.before = {key(p) for p in before}
        log.add("start", files=before, overwrite=overwrite)

    # ------------------------------------------------------------------ the one door
    def call(self, name, arguments) -> dict:
        """Run one tool. Whatever happens, it is written down, and the agent gets a plain answer."""
        asked = arguments.get("path") if isinstance(arguments, dict) else None
        noted = {"path": asked[:300]} if isinstance(asked, str) else {}
        try:
            wanted = {"write_file": {"path", "content"}, "read_file": {"path"}, "list_files": set()}.get(name)
            if wanted is None:
                raise Refused("There is no such tool")
            if not isinstance(arguments, dict) or set(arguments) != wanted or not all(isinstance(v, str) for v in arguments.values()):
                raise Refused(f"{name} needs {' and '.join(sorted(wanted, reverse=True))}, as text, and nothing else" if wanted else f"{name} takes no arguments")
            facts, answer = getattr(self, "_" + name)(**arguments)
        except (Refused, OSError) as error:
            reason = str(error) if isinstance(error, Refused) else (error.strerror or type(error).__name__)
            self.log.add(str(name)[:40], ok=False, error=reason, **noted)
            return {"ok": False, "error": reason}
        self.log.add(name, ok=True, **facts)
        return {"ok": True, **facts, **answer}

    # ------------------------------------------------------------------ tools
    def _write_file(self, path, content):
        parts = self._parts(path)
        name = "/".join(parts)
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError:
            raise Refused("The content is not valid text") from None
        if len(data) > MAX_WRITE:
            raise Refused(f"The file is larger than {MAX_WRITE:,} bytes")
        if key(name) in self.before and not self.overwrite:
            raise Refused("That file was here before the agent. It is left as it is")
        self._save(parts, data)
        self.mine.add(key(name))
        if self._load(parts) != data:                                    # opened again, from the disk
            raise Refused("The file on the disk is not what was written")
        return {"path": name, "bytes": len(data), "sha256": digest(data), "read_back": True}, {}

    def _read_file(self, path):
        parts = self._parts(path)
        data = self._load(parts)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("That is not a text file") from None
        return {"path": "/".join(parts), "bytes": len(data), "sha256": digest(data)}, {"content": text}

    def _list_files(self):
        files = [{"path": path, "bytes": info.st_size} for path, _, info in walk(self.root)]
        return {"count": len(files)}, {"files": files[:500]}

    # ------------------------------------------------------------------ paths
    def _parts(self, raw):
        if not 1 <= len(raw) <= MAX_PATH:
            raise Refused(f"A path has 1 to {MAX_PATH} characters")
        if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in raw):
            raise Refused("The path has hidden characters")
        text, inside = raw.replace("\\", "/") if os.name == "nt" else raw, self.root.as_posix().rstrip("/") + "/"
        if text.startswith(inside):
            text = text[len(inside):]                                    # the full path of a file in here is fine
        parts = [p for p in text.split("/") if p not in ("", ".")]
        if text.startswith(("/", "~")) or ":" in text or ".." in parts:
            raise Refused("That path is outside the workspace")
        if not parts:
            raise Refused("Name a file, not a folder")
        for part in parts:
            if RESERVED.match(part) or part.endswith((" ", ".")) or "\\" in part or len(part.encode()) > 200:
                raise Refused("That name is not allowed")
        return parts

    def _folder(self, parts, create):
        """Open the folder one step at a time, refusing links at every step. Linux and Mac."""
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        here = os.open(self.root, flags)
        try:
            for part in parts:
                if create:
                    try:
                        os.mkdir(part, 0o755, dir_fd=here)
                    except FileExistsError:
                        pass
                try:
                    deeper = os.open(part, flags, dir_fd=here)
                except NotADirectoryError:
                    raise Refused("Part of that path is a link or a file") from None
                except OSError as error:
                    if error.errno == errno.ELOOP:
                        raise Refused("Part of that path is a link or a file") from None
                    raise
                os.close(here)
                here = deeper
            return here
        except BaseException:
            os.close(here)
            raise

    def _windows(self, parts, create=False):
        """Windows cannot open folder by folder, so each step is checked instead."""
        here = self.root
        for part in parts[:-1]:
            here = here / part
            if create:
                here.mkdir(exist_ok=True)
            info = os.lstat(here)
            if is_link(info) or not stat.S_ISDIR(info.st_mode):
                raise Refused("Part of that path is a link or a file")
        target = here / parts[-1]
        if os.path.lexists(target) and (is_link(os.lstat(target)) or not stat.S_ISREG(os.lstat(target).st_mode)):
            raise Refused("That name is a link or a folder")
        return target

    def _check_owner(self, parts, exists):
        if exists and not self.overwrite and key("/".join(parts)) not in self.mine:
            raise Refused("That file appeared while the agent was working. It is left as it is")

    def _save(self, parts, data):
        part = f".{secrets.token_hex(8)}.part"                           # written aside, then swapped in: never half a file
        if os.name == "nt":
            target = self._windows(parts, create=True)
            self._check_owner(parts, os.path.lexists(target))
            aside = target.with_name(part)
            try:
                with open(aside, "xb") as out:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(aside, target)
            finally:
                aside.unlink(missing_ok=True)
            return
        folder = self._folder(parts[:-1], create=True)
        try:
            try:
                old = os.stat(parts[-1], dir_fd=folder, follow_symlinks=False)
            except FileNotFoundError:
                old = None
            if old and not stat.S_ISREG(old.st_mode):
                raise Refused("That name is a link or a folder")
            self._check_owner(parts, old is not None)
            handle = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=folder)
            try:
                with os.fdopen(handle, "wb") as out:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(part, parts[-1], src_dir_fd=folder, dst_dir_fd=folder)
            except BaseException:
                try:
                    os.unlink(part, dir_fd=folder)
                except FileNotFoundError:
                    pass
                raise
        finally:
            os.close(folder)

    def _load(self, parts):
        if os.name == "nt":
            handle = os.open(self._windows(parts), os.O_RDONLY | os.O_BINARY)
        else:
            folder = self._folder(parts[:-1], create=False)
            try:
                handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
            except OSError as error:
                if error.errno == errno.ELOOP:
                    raise Refused("That name is a link") from None
                raise
            finally:
                os.close(folder)
        with os.fdopen(handle, "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise Refused("That is not a file")
            data = file.read(MAX_READ + 1)
        if len(data) > MAX_READ:
            raise Refused(f"The file is larger than {MAX_READ:,} bytes")
        return data
