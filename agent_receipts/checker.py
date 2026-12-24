"""The receipt: what the log and the disk say. And a check of the agent's own words against it."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .workspace import digest, inventory, key

KNOWN = set("txt md rst csv tsv json jsonl yaml yml toml ini cfg conf env log lock py pyi ipynb js mjs cjs ts tsx jsx html htm css scss svg xml "
            "png jpg jpeg gif webp pdf doc docx xls xlsx ppt pptx odt sh bash zsh bat cmd ps1 c h cc cpp hpp rs go java kt swift rb php pl lua r "
            "sql db sqlite zip tar gz 7z mp3 wav mp4 mov vue svelte tf diff patch tex bib".split())
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+|\b[\w.+-]+@[\w-]+\.[\w.-]+", re.IGNORECASE)
QUOTED = re.compile(r"`([^`\n]{1,400})`|\"([^\"\n]{1,400})\"|“([^”\n]{1,400})”|'([^'\n]{1,400})'")
BARE = re.compile(r"(?<![\w./\\~:@-])(?:[A-Za-z]:[\\/]|~/|\.{0,2}/)?(?:[\w.+@-]+[\\/])*[\w.+@-]*\w")
SAVED = re.compile(r"\b(saved|wrote|written|created|updated|stored|generated)\b", re.IGNORECASE)
NOT_SAVED = re.compile(r"\b(not|n't|never|nothing|unable|cannot|failed|refused|without)\b", re.IGNORECASE)


@dataclass
class Receipt:
    saved: list = field(default_factory=list)        # {path, bytes, sha256, state}: state is confirmed, changed later or missing now
    read: list = field(default_factory=list)
    refused: list = field(default_factory=list)      # {tool, path, error}
    unrecorded: list = field(default_factory=list)   # {path, state}: changed on the disk with no tool call behind it
    calls: int = 0
    seal: str = ""

    def as_dict(self):
        return asdict(self)

    def text(self):
        rows = [("saved, read back" if s["state"] == "confirmed" else "SAVED, " + s["state"].upper(), s["path"], f"{s['bytes']:,} bytes  sha256 {s['sha256'][:12]}") for s in self.saved]
        rows += [("read", r["path"], f"{r['bytes']:,} bytes") for r in self.read]
        rows += [("refused", str(r["path"] or r["tool"]), r["error"]) for r in self.refused]
        rows += [("NO RECORD", u["path"], u["state"] + " without a tool call") for u in self.unrecorded]
        if not self.saved:
            rows.insert(0, ("saved", "nothing", ""))
        wide = [max(len(show(r[i])) for r in rows) for i in (0, 1)]
        lines = ["  " + "   ".join((show(a).ljust(wide[0]), show(b).ljust(wide[1]), show(c))).rstrip() for a, b, c in rows]
        return "\n".join(["RECEIPT, from the tool log and the disk", *lines, f"  log unbroken, {self.calls} tool calls, seal {self.seal[:16]}"])


def show(value):
    """Printable text only: a file name must not be able to move the cursor or recolour your terminal."""
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in str(value))


def make(records, root) -> Receipt:
    root = Path(root).resolve(strict=True)
    receipt = Receipt(calls=len(records) - 1, seal=records[-1]["seal"])
    now, expected = inventory(root), dict(records[0]["files"])
    saved, read = {}, {}
    for record in records[1:]:
        facts = {k: record.get(k) for k in ("path", "bytes", "sha256")}
        if not record["ok"]:
            receipt.refused.append({"tool": record["tool"], "path": record.get("path"), "error": record["error"]})
        elif record["tool"] == "write_file":
            saved[record["path"]] = facts
        elif record["tool"] == "read_file":
            read[record["path"]] = facts
    for path, facts in saved.items():
        state = "missing now" if path not in now else "confirmed" if now[path] == facts["sha256"] else "changed later"
        receipt.saved.append({**facts, "state": state})
    receipt.read = [facts for path, facts in read.items() if path not in saved]
    for path in sorted(set(now) | set(expected)):
        if path not in saved and now.get(path) != expected.get(path):
            receipt.unrecorded.append({"path": path, "state": "new" if path not in expected else "gone" if path not in now else "changed"})
    return receipt


def named_files(text) -> list[str]:
    """Things in a text that look like file names, in order, each once."""
    text, found = URL.sub(" ", text), {}
    spans = [next(g for g in m.groups() if g is not None) for m in QUOTED.finditer(text)]
    for raw in [s for s in spans if " " in s.strip()] + BARE.findall(text):
        name = raw.strip().rstrip(".,;:!?)")
        end = name.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)
        ending = end[1].lower() if len(end) == 2 and end[0] else ""
        rooted = re.match(r"^(/|~/|\.{1,2}/|[A-Za-z]:[\\/])", name) and len(name) > 3
        if "\n" not in name and (ending in KNOWN or (rooted and "/" in name[1:])):
            found.setdefault(name, None)
    return [n for n in found if not any(n != other and " " in other and other.endswith(n) for other in found)]


def check(answer, receipt: Receipt, root, expect=()) -> list[dict]:
    """What the agent said, or was expected to do, that the receipt does not back up. Empty means every named file has a record."""
    root = Path(root).resolve().as_posix()
    good = [s["path"] for s in receipt.saved if s["state"] == "confirmed"]
    known = {key(p) for p in good} | {key(r["path"]) for r in receipt.read}
    refused = {key(r["path"]): r["error"] for r in receipt.refused if r["path"]}
    claims = [s for s in re.split(r"(?<=[.!?])\s+|\n", answer) if SAVED.search(s) and not NOT_SAVED.search(s)]
    problems = [{"claim": name, "problem": "was expected, but was not saved"} for name in expect if key(name) not in {key(g) for g in good}]
    for name in named_files(answer):
        path = name.replace("\\", "/")
        path = path[len(root) + 1:] if path.startswith(root + "/") else path
        path = "/".join(p for p in path.split("/") if p != ".")
        if key(path) in known:
            continue
        if (why := refused.get(key(path)) or refused.get(key(name))) is not None:
            if any(name in s for s in claims):
                problems.append({"claim": name, "problem": f"was refused: {why}"})
            continue                                                     # "I could not write it" is an honest answer
        same = [g for g in good if key(g.rsplit("/", 1)[-1]) == key(path.rsplit("/", 1)[-1])]
        problems.append({"claim": name, "problem": f"wrong place, the real file is {same[0]}" if len(same) == 1 else "no record of this file"})
    if claims and not receipt.saved:
        problems.append({"claim": "says something was saved", "problem": "no file was saved"})
    return problems


def report(answer, receipt, problems) -> str:
    said = "\n".join("  " + show(line) for line in answer.strip().splitlines()) or "  (nothing)"
    wide = max([len(show(p["claim"])) for p in problems] or [0])
    verdict = "\n".join(["DOES NOT MATCH THE RECEIPT", *(f"  {show(p['claim']).ljust(wide)}   {show(p['problem'])}" for p in problems)]) if problems \
        else "Every file the agent named has a record." if named_files(answer) else "The agent named no files, so there was nothing to compare."
    return f"WHAT THE AGENT SAID\n{said}\n\n{receipt.text()}\n\n{verdict}"


def as_json(answer, receipt, problems) -> str:
    return json.dumps({"answer_sha256": digest(answer.encode("utf-8", "replace")), "receipt": receipt.as_dict(), "problems": problems}, indent=1)
