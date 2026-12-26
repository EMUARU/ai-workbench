"""Build the Windows installer: python scripts/build_installer.py  (on Windows, in a checkout).

Needs Inno Setup 6. Puts Python from python.org's own NuGet package (checked by SHA-256) and
our wheel into dist/stage, then the installer into dist/.
"""

from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "3.13.17"
SHA256 = "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5"
URL = f"https://api.nuget.org/v3-flatcontainer/python/{PYTHON}/python.{PYTHON}.nupkg"
ISCC = (r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe")


def python(stage: Path) -> None:
    package = stage / "python.nupkg"
    with urllib.request.urlopen(URL, timeout=120) as src:  # noqa: S310 - fixed https address
        data = src.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("Python's package is not the one we know")
    package.write_bytes(data)
    with zipfile.ZipFile(package) as z:
        z.extractall(stage, [n for n in z.namelist() if n.startswith("tools/")])  # noqa: S202
    package.unlink()
    (stage / "tools").rename(stage / "python")


def icon(png: Path, to: Path) -> None:
    """An .ico that holds one PNG (allowed since Windows Vista)."""
    data = png.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    size = [0 if n >= 256 else n for n in (width, height)]
    to.write_bytes(
        struct.pack("<HHH", 0, 1, 1)
        + struct.pack("<BBBBHHII", *size, 0, 0, 1, 32, len(data), 22)
        + data
    )


def main() -> None:
    dist, stage = ROOT / "dist", ROOT / "dist" / "stage"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    python(stage)
    exe = stage / "python" / "python.exe"
    wheels = stage / "wheels"
    run = lambda *cmd: subprocess.run([str(c) for c in cmd], check=True)  # noqa: E731,S603
    run(sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", wheels, ROOT)
    run(exe, "-m", "pip", "install", "--no-compile", *wheels.glob("*.whl"))
    icon(ROOT / "src/ai_workbench/panel/static/icon-192.png", stage / "app.ico")
    note = "這個資料夾是 AI Workbench 的。安裝程式靠這個檔案認得它，請不要刪。\r\n"
    (stage / "ai-workbench.txt").write_bytes(note.encode("utf-8-sig"))
    iscc = next(p for p in ISCC if Path(p).exists())
    iss = ROOT / "installer" / "ai-workbench.iss"
    run(iscc, "/Qp", f"/DVersion={version}", f"/DStage={stage}", f"/O{dist}", iss)
    built = dist / f"AI-Workbench-{version}.exe"
    print(built, hashlib.sha256(built.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
