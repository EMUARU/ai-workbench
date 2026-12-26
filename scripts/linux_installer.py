"""Fill the version and the checksum of a wheel into installer/install.sh.

python scripts/linux_installer.py dist/ai_workbench-X.Y.Z-py3-none-any.whl dist/install.sh
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "installer" / "install.sh"


def filled(wheel: Path) -> str:
    text = SOURCE.read_text("utf-8")
    values = {
        "VERSION": wheel.name.split("-")[1],
        "SHA256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
    }
    for name, value in values.items():
        empty = f'\n{name}=""'
        if text.count(empty) != 1:
            raise SystemExit(f"{SOURCE}: {name} is not there once")
        text = text.replace(empty, f'\n{name}="{value}"')
    return text


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(filled(Path(sys.argv[1])), "utf-8")
