"""The laptop side of the cloud trial backup (#64), with stub ssh, scp and push."""

import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "windows" / "pull-cloud-backup.ps1"
SHELL = shutil.which("powershell") or shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not SHELL, reason="needs PowerShell")

SSH = """
import os, sys
with open(os.environ["STUB_PUSHES"] + ".ssh", "a", encoding="utf-8") as f:
    f.write("ssh\\n")
if not os.environ["STUB_PACK"]:
    sys.exit(255)
print(os.environ["STUB_PACK"])
"""
SCP = """
import os, shutil, sys
shutil.copytree(os.path.join(os.environ["STUB_REMOTE"], os.environ["STUB_PACK"]), sys.argv[-1])
sys.exit(int(os.environ["STUB_SCP_EXIT"]))
"""
PUSH = """
import os, sys
with open(os.environ["STUB_PUSHES"], "a", encoding="utf-8") as f:
    f.write("push\\n")
sys.exit(int(os.environ["STUB_PUSH_EXIT"]))
"""


def pack_name(days_ago: int) -> str:
    return f"aiw-{datetime.now() - timedelta(days=days_ago):%Y%m%d}-033000"


class Laptop:
    def __init__(self, tmp: Path):
        self.dest, self.remote, self.bin = tmp / "dest", tmp / "remote", tmp / "bin"
        self.pushes = tmp / "pushes"
        for d in (self.dest, self.remote, self.bin):
            d.mkdir()
        for name, code in {"ssh": SSH, "scp": SCP, "push": PUSH}.items():
            (self.bin / f"{name}.py").write_text(code, encoding="utf-8")
            if os.name == "nt":
                args = "" if name == "ssh" else " %*"
                text = f'@"{sys.executable}" "%~dp0{name}.py"{args}\n'
                (self.bin / f"{name}.cmd").write_text(text)
            else:
                stub = self.bin / name
                stub.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$0.py" "$@"\n')
                stub.chmod(0o755)

    def remote_pack(self, days_ago: int, *, damaged: bool = False) -> str:
        name = pack_name(days_ago)
        folder = self.remote / name
        folder.mkdir()
        sums = []
        for file in ("openclaw.tar.gz", "data.tar.gz"):
            (folder / file).write_bytes(file.encode())
            sums.append(f"{hashlib.sha256(file.encode()).hexdigest()}  {file}\n")
        (folder / "SHA256SUMS").write_text("".join(sums), newline="\n")
        if damaged:
            (folder / "data.tar.gz").write_bytes(b"changed")
        return name

    def waiting_for(self, days: int) -> None:
        """The first try was this many days ago."""
        (self.dest / "since").write_text(f"{datetime.now() - timedelta(days=days):%Y%m%d}")

    def env(self, pack: str = "", *, push_exit: int = 0, scp_exit: int = 0) -> dict[str, str]:
        return os.environ | {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_PACK": pack,
            "STUB_REMOTE": str(self.remote),
            "STUB_PUSHES": str(self.pushes),
            "STUB_PUSH_EXIT": str(push_exit),
            "STUB_SCP_EXIT": str(scp_exit),
        }

    def run(self, pack: str = "", *extra: str, **exits: int) -> int:
        push = self.bin / ("push.cmd" if os.name == "nt" else "push")
        command = [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)]
        command += ["-Dest", str(self.dest), "-Secretary", str(push)]
        command += ["-RetryWaitSec", "0", *extra]
        env = self.env(pack, **exits)
        return subprocess.run(
            command, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=90
        ).returncode

    @property
    def pushed(self) -> int:
        return len(self.pushes.read_text().splitlines()) if self.pushes.exists() else 0

    @property
    def packs(self) -> list[str]:
        return sorted(p.name for p in self.dest.glob("aiw-2*"))


@pytest.fixture
def laptop(tmp_path):
    folder = tmp_path / "with space"
    folder.mkdir()
    return Laptop(folder)


def test_a_fresh_pack_is_kept_and_nobody_is_told(laptop):
    for days in range(1, 9):
        (laptop.dest / pack_name(days)).mkdir()
    name = laptop.remote_pack(0)
    assert laptop.run(name) == 0
    assert len(laptop.packs) == 7
    assert laptop.packs[-1] == name
    assert laptop.pushed == 0


def test_damaged_or_cut_off_packs_are_refused_and_leave_nothing(laptop):
    assert laptop.run(laptop.remote_pack(0, damaged=True)) == 1
    assert laptop.run(laptop.remote_pack(1), scp_exit=1) == 1
    assert laptop.packs == []
    assert not (laptop.dest / ".part").exists()


def test_told_when_the_cloud_stopped_making_backups(laptop):
    """ssh works, but the newest pack there is old."""
    name = laptop.remote_pack(5)
    laptop.waiting_for(9)
    laptop.run(name)
    laptop.run(name)
    assert laptop.packs == [name]
    assert laptop.pushed == 1


def test_told_when_no_pull_has_ever_worked(laptop):
    assert laptop.run() == 1
    assert laptop.pushed == 0
    laptop.waiting_for(4)
    assert laptop.run() == 1
    assert laptop.pushed == 1


def test_an_undelivered_push_is_tried_again(laptop):
    laptop.waiting_for(4)
    laptop.run(push_exit=1)
    laptop.run()
    laptop.run()
    assert laptop.pushed == 2


def test_the_scheduled_launcher_is_valid_and_starts_this_script(laptop):
    assert laptop.run("", "-WriteLauncher") == 0
    assert not (laptop.dest / "pull.log").exists()  # writing it does not pull
    launcher = laptop.dest / "pull.vbs"
    text = launcher.read_text(encoding="utf-16").strip()
    before, after = 'WScript.Quit CreateObject("WScript.Shell").Run("', '", 0, True)'
    assert text.startswith(before)
    assert text.endswith(after)
    literal = text[len(before) : -len(after)]
    assert '"' not in literal.replace('""', "")  # every quote inside is doubled
    command = literal.replace('""', '"')
    assert f'-File "{SCRIPT}"' in command
    assert f'-Dest "{laptop.dest}"' in command

    if os.name == "nt":
        name = laptop.remote_pack(0)
        run = ["cscript.exe", "//B", "//Nologo", str(launcher)]
        assert subprocess.run(run, env=laptop.env(name), timeout=90).returncode == 0
        assert laptop.packs == [name]


def test_only_real_packs_are_pruned(laptop):
    (laptop.dest / "aiw-2020-notes").mkdir()
    for days in range(1, 9):
        (laptop.dest / pack_name(days)).mkdir()
    assert laptop.run(laptop.remote_pack(0)) == 0
    assert (laptop.dest / "aiw-2020-notes").exists()
    assert len(laptop.packs) == 7 + 1


@pytest.mark.parametrize("files", [["openclaw.tar.gz"] * 2, ["openclaw.tar.gz"]])
def test_a_pack_must_list_every_file_once(laptop, files):
    name = laptop.remote_pack(0)
    folder = laptop.remote / name
    (folder / "data.tar.gz").unlink()
    line = (folder / "SHA256SUMS").read_text().splitlines()[0]
    (folder / "SHA256SUMS").write_text("".join(f"{line}\n" for _ in files), newline="\n")
    assert laptop.run(name) == 1
    assert laptop.packs == []


def test_writing_the_launcher_again_keeps_the_waiting_date(laptop):
    laptop.waiting_for(4)
    laptop.run("", "-WriteLauncher")
    laptop.run()
    assert laptop.pushed == 1


def test_a_file_listed_twice_is_refused_even_when_all_files_are_there(laptop):
    name = laptop.remote_pack(0)
    sums = laptop.remote / name / "SHA256SUMS"
    lines = sums.read_text().splitlines()
    sums.write_text("\n".join([*lines, lines[0]]) + "\n", newline="\n")
    assert laptop.run(name) == 1
    assert laptop.packs == []


def test_full_width_digits_are_not_a_pack_name(laptop):
    odd = laptop.dest / "aiw-2026１２１２-033000"
    odd.mkdir()
    for days in range(1, 9):
        (laptop.dest / pack_name(days)).mkdir()
    assert laptop.run(laptop.remote_pack(0)) == 0
    assert odd.exists()
    assert len(laptop.packs) == 7 + 1


def test_an_old_pack_counts_even_without_a_waiting_date(laptop):
    """Such as right after installing again."""
    (laptop.dest / pack_name(5)).mkdir()
    assert laptop.run() == 1
    assert laptop.pushed == 1


def test_two_names_from_the_host_are_refused(laptop):
    names = laptop.remote_pack(0) + "\n" + laptop.remote_pack(1)
    assert laptop.run(names) == 1
    assert laptop.packs == []
    assert "回傳的名稱不對" in (laptop.dest / "pull.log").read_text(encoding="utf-8-sig")


def test_a_pack_from_the_future_is_refused(laptop):
    """It would sort last for ever: never pruned, and no old backup would be reported."""
    laptop.waiting_for(4)
    assert laptop.run(laptop.remote_pack(-3)) == 1
    assert laptop.packs == []
    assert laptop.pushed == 1
    assert laptop.run(laptop.remote_pack(-1)) == 0  # clocks and time zones may differ a little


def test_an_unreachable_host_is_tried_three_times(laptop):
    """The laptop may have just woken up, before Tailscale is connected."""
    assert laptop.run() == 1
    tries = Path(f"{laptop.pushes}.ssh").read_text().splitlines()
    assert len(tries) == 3
