"""Synthetic local files only. The sync tests never contact Git or a gateway."""

import importlib
import json
from pathlib import Path
import stat
import sys
from types import SimpleNamespace

import pytest


@pytest.fixture
def sync(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("sync_windows")


NAME = "src/freefall/example.py"


def put(root, name, data):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def trees(sync, tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    original = b"item = 1\n"
    put(src, NAME, original.replace(b"\n", b"\r\n"))
    put(dst, NAME, original)
    put(dst, sync.MANIFEST, json.dumps({NAME: sync.digest(original)}).encode())
    return src, dst


def test_sync_preview_apply_and_repeat(sync, trees, monkeypatch):
    src, dst = trees
    assert sync.plan(src, dst) == []
    put(src, "freefall-windows.toml", b"private")
    put(src, "runs/job.jsonl", b"mock")
    put(src, "src/freefall/unreviewed.py", b"test")
    put(src, NAME, b"item = 2\n")
    monkeypatch.setattr(sync, "ROOT", dst)
    monkeypatch.setattr(sys, "argv", ["sync_windows.py", "--source", str(src)])
    checks = []
    monkeypatch.setattr(sync, "ensure_clean", checks.append)
    assert sync.main() == 0
    assert (dst / NAME).read_bytes() == b"item = 1\n" and not checks
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--apply"])
    assert sync.main() == 0 and checks == [dst]
    assert (dst / NAME).read_bytes() == b"item = 2\n"
    assert sync.plan(src, dst) == []
    assert {p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file()} == {NAME, sync.MANIFEST}


def test_public_fixes_conflicts_and_manual_merge(sync, trees):
    src, dst = trees
    put(dst, NAME, b"item = 3\n")
    assert sync.plan(src, dst) == []
    put(src, NAME, b"item = 2\n")
    with pytest.raises(ValueError, match="--merged"):
        sync.plan(src, dst)
    merged = sync.plan(src, dst, merged=[NAME])
    assert [item.name for item in merged] == [sync.MANIFEST]
    sync.write_plan(dst, merged)
    assert (dst / NAME).read_bytes() == b"item = 3\n"
    assert sync.plan(src, dst) == []


def test_scanner_error_prevents_writes(sync, trees, monkeypatch):
    src, dst = trees
    put(src, NAME, b"item = 2\n")
    extra = "tests/test_extra.py"
    put(src, extra, b"")

    def reject(name, data):
        if name == extra:
            raise ValueError("blocked")

    monkeypatch.setattr(sync, "check_file", reject)
    with pytest.raises(ValueError, match="blocked"):
        sync.plan(src, dst, include=[extra])
    assert (dst / NAME).read_bytes() == b"item = 1\n" and not (dst / extra).exists()


def test_explicit_include_and_retire(sync, trees):
    src, dst = trees
    extra = "tests/test_extra.py"
    path = put(src, extra, b"def test_extra(): pass\n")
    sync.write_plan(dst, sync.plan(src, dst, include=[extra]))
    path.unlink()
    with pytest.raises(ValueError, match="--retire"):
        sync.plan(src, dst)
    sync.write_plan(dst, sync.plan(src, dst, retire=[extra]))
    assert (dst / extra).is_file() and sync.plan(src, dst) == []


@pytest.mark.parametrize("name", [
    ".env", "freefall-windows.toml", "src/freefall/../../x.py", "/src/freefall/x.py",
    "src/freefall/test:stream.py", "src/freefall/AUX.py", "scripts/audit_release.py",
    "tests/test_sync_windows.py", "packaging/desktop/package.py", "src/freefall/personal.json",
])
def test_forbidden_paths(sync, name):
    with pytest.raises(ValueError):
        sync.validate_name(name)


def test_refuse_links_changed_files_and_nested_roots(sync, trees):
    src, dst = trees
    put(src, NAME, b"item = 2\n")
    planned = sync.plan(src, dst)
    put(dst, NAME, b"revision = 3\n")
    with pytest.raises(ValueError):
        sync.write_plan(dst, planned)
    assert (dst / NAME).read_bytes() == b"revision = 3\n"
    with pytest.raises(ValueError):
        sync.plan(src, src / "dist")
    (src / "link.py").hardlink_to(src / NAME)
    with pytest.raises(ValueError, match="硬链接"):
        sync.plan(src, dst)


def test_reparse_point_in_destination_parent(sync, trees, monkeypatch):
    src, dst = trees
    lstat = Path.lstat

    def inspect(path):
        info = lstat(path)
        if path == dst / "src":
            return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return info

    monkeypatch.setattr(Path, "lstat", inspect)
    with pytest.raises(ValueError, match="重解析点"):
        sync.plan(src, dst)


def test_project_only_known_templates(sync):
    source_path = "X" + ":" + r"\sample\model_info.txt"
    sample = f'MODEL_INFO = Path(r"{source_path}")\n'.encode()
    assert b'Path.home() / ".freefall" / "model_info.txt"' in sync.project("start_freefall.py", sample)
    assert b"%USERPROFILE%" in sync.project("src/freefall/desktop/settings_ui.py", sample)
    assert b"default.toml" in sync.project("tests/test_desktop_shell.py", b'ROOT / "freefall-windows.toml"')
    fixture = b'monkeypatch.setenv("OPENAI_API_KEY", "' + (b"_" * 40) + b'")'
    assert b"dummy-offline-test-only" in sync.project("tests/test_voice_local.py", fixture)
