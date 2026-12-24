#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Novid Atkinson <https://github.com/NovXog24>
# SPDX-License-Identifier: Apache-2.0
"""Packs what people download. The names never change, so a link to the latest version never breaks.

    python tools/pack.py     -> dist/agent-file-receipts.zip (everything), dist/agent-receipts.pyz (the tool in one file),
                                dist/hermes-ten-runs.md (the test), dist/SHA256SUMS.txt

Only files that git knows go in. The same input gives the same ZIP, byte for byte. (Python 3.14 on Windows compresses
the same files a little differently, so a ZIP made there has another checksum.)
"""
import hashlib
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT, NAME = Path(__file__).resolve().parents[1], "agent-file-receipts"
LEFT_OUT = re.compile(r"\.git|media/|tests/|tools/")
START = b"import sys\n\nfrom agent_receipts.__main__ import main\n\nsys.exit(main())\n"


def add(pack, name, body):
    info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
    info.create_system, info.compress_type, info.external_attr = 3, zipfile.ZIP_DEFLATED, 0o100644 << 16
    pack.writestr(info, body)


def main():
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.splitlines()
    files = sorted(f for f in files if not LEFT_OUT.match(f))
    whole, single, test = dist / f"{NAME}.zip", dist / "agent-receipts.pyz", dist / "hermes-ten-runs.md"
    with zipfile.ZipFile(whole, "w") as pack:
        for name in files:
            body = (ROOT / name).read_bytes()
            if name.endswith(".md"):                                      # pictures are not in the ZIP, so point to the web
                body = body.replace(b"](media/", f"](https://raw.githubusercontent.com/NovXog24/{NAME}/main/media/".encode())
            add(pack, f"{NAME}/{name}", body)
    with open(single, "wb") as file:                                      # Python can start a ZIP that has a __main__.py
        file.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(file, "w") as pack:
            add(pack, "__main__.py", START)
            for name in files:
                if name.startswith("agent_receipts/") or name in {"LICENSE", "NOTICE"}:
                    add(pack, name, (ROOT / name).read_bytes())
    shutil.copy(ROOT / "examples/hermes-ten-runs.md", test)
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (whole, single, test)]
    (dist / "SHA256SUMS.txt").write_text("".join(lines), encoding="ascii", newline="\n")
    print("".join(lines), end="")


if __name__ == "__main__":
    main()
