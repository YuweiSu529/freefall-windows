"""Distribution tests, without touching the desktop or using a real profile."""

import struct
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

import package


def test_source_archive_contains_public_profile_and_no_working_state(tmp_path):
    target = tmp_path / "offline.zip"
    package.build_archive(target, portable=False)
    package.verify_archive(target, portable=False)
    with zipfile.ZipFile(target) as z:
        public = tomllib.loads(z.read("freefall-windows.toml").decode("utf8"))
        assert not public["windows_apps"] and not public["auto_approve_live"] and public["confirmations"]
        assert all("qwen/" in public[key] for key in ("provider", "decider", "stt", "grounder"))
        assert not {"keys", "key_envs", "base_urls"}.intersection(public)
        assert "Freefall.exe" in z.namelist() and "src/freefall/desktop/app.py" in z.namelist()
        assert "packaging/desktop/licenses/LGPL-3.0-only.txt" in z.namelist()
        if (package.ROOT / ".git").exists():
            assert {"docs/workbench.png", "tests/test_audit_release.py"}.issubset(z.namelist())
        assert not any(n.startswith((".venv/", ".tools/", ".scratch/", "runs/")) for n in z.namelist())
        assert not any(n.endswith(("model_info.txt", "gateway.json", "preferences.json")) for n in z.namelist())
    with pytest.raises(FileExistsError):
        package.build_archive(target, portable=False)


def test_launcher_pe_subsystem_is_windows_gui():
    data = (package.ROOT / "Freefall.exe").read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    assert data[pe:pe + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", data, pe + 24 + 68)[0] == 2


@pytest.mark.parametrize("name", [
    "_sounddevice_data/portaudio-binaries/libportaudio64bit-asio.dll",
    "_sounddevice_data/portaudio-binaries/libportaudio.dylib",
    "PySide6/vcruntime140.dll", "PySide6/opengl32sw.dll", "PySide6/plugins/imageformats/qpdf.dll",
    "../Scripts/tool.exe", "__editable__.freefall.pth", "pkg/__pycache__/run.pyc", "pkg.dist-info/direct_url.json",
    "pkg/tests/fixtures/key.txt", "pkg.dist-info/RECORD", "tool.ps1",
])
def test_unneeded_installer_files_cannot_enter_runtime(name):
    assert not package.included(Path(name))


def test_any_user_profile_is_rejected(tmp_path):
    config = tmp_path / "private.toml"
    config.write_text("secret='mock'\n", encoding="utf8")
    with zipfile.ZipFile(tmp_path / "fixture.zip", "x") as z:
        for path in ["freefall-windows.toml", "runs/fixture.txt", ".scratch/desktop/key.json", "../elsewhere"]:
            with pytest.raises(ValueError):
                package._safe_write(z, config, Path(path))
        assert not z.namelist()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only launcher")
def test_read_only_launcher_check():
    import subprocess

    executable = str(package.ROOT / "Freefall.exe")
    for flag, code in [("--check", 0), ("--unsupported", 64)]:
        result = subprocess.run(
            [executable, flag], cwd=package.ROOT, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert result.returncode == code
