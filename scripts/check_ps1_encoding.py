"""Fail if a PowerShell script would be misread by Windows PowerShell 5.1.

PowerShell 5.1 reads a UTF-8 file without a byte order mark as the system ANSI
code page, so non-ASCII text (e.g. Chinese) turns into mojibake and can break
parsing. Every ``.ps1``/``.psm1``/``.psd1`` must be pure ASCII or UTF-8 with BOM.
"""

from __future__ import annotations

import sys
from pathlib import Path

BOM = b"\xef\xbb\xbf"
SUFFIXES = {".ps1", ".psm1", ".psd1"}
SKIP = {".git", ".venv", "venv", "node_modules"}


def bad_files(root: Path) -> list[Path]:
    bad = []
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() not in SUFFIXES or SKIP & set(path.parts):
            continue
        data = path.read_bytes()
        if data.startswith(BOM):
            continue
        if not data.isascii():
            bad.append(path)
    return bad


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
    bad = bad_files(root)
    for path in bad:
        print(f"{path}: non-ASCII PowerShell script without UTF-8 BOM (save as UTF-8 with BOM)")
    print(f"checked PowerShell encoding, {len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
