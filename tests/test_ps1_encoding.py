import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_ps1_encoding", Path(__file__).parents[1] / "scripts" / "check_ps1_encoding.py"
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_repo_ps1_files_are_safe_for_powershell_51():
    assert mod.bad_files(Path(__file__).parents[1]) == []


def test_detects_utf8_without_bom(tmp_path):
    (tmp_path / "ascii.ps1").write_bytes(b"Write-Host 'ok'\n")
    (tmp_path / "bom.ps1").write_bytes(mod.BOM + "Write-Host '好'\n".encode())
    (tmp_path / "bad.ps1").write_bytes("Write-Host '好'\n".encode())
    assert [p.name for p in mod.bad_files(tmp_path)] == ["bad.ps1"]
