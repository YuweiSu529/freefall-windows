"""Regression cases for the files leaving the working copy."""
import importlib
from pathlib import Path
import zipfile

import pytest


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_release")


@pytest.mark.parametrize("name", [
    "runs/trace.txt", "src/../settings.py", "src/.env.local", ".venv/code.py",
    "freefall-windows.toml", "src/GATEWAY.json", ".scratch/out.py", "dir\\escape.py",
    "safe.py:extra", "/private.py", "docs/private.png", "bin/program.exe", "temp./file.txt",
])
def test_refuse_personal_or_ambiguous_names(audit, name):
    with pytest.raises(ValueError):
        audit.check_file(name, b"sample")


@pytest.mark.parametrize("data", [
    b"ghp_" + b"x" * 40, b"api_key = '" + b"k" * 40 + b"'", b"Bearer " + b"Q" * 48,
    b"-----BEGIN " + b"RSA PRIVATE KEY-----", b"X:" + rb"\Users\Someone\desktop",
    b"https:" + b"//account:secret@example.test/",
])
def test_reject_credentials_without_echoing_content(audit, data):
    with pytest.raises(ValueError) as error:
        audit.check_file("app.py", data)
    assert data not in str(error.value).encode()


def test_default_permissions(audit):
    data = (audit.ROOT / audit.TEMPLATE).read_bytes()
    audit.check_file(audit.TEMPLATE, data)
    with pytest.raises(ValueError):
        audit.check_file(audit.TEMPLATE, data.replace(b"dry_run = true", b"dry_run = false"))


def test_untracked_module_cannot_ship(audit, tmp_path):
    archive = tmp_path / "leak.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("src/freefall/unknown.py", "print('sample')")
        for name in [*audit.EXTRAS, "packaging/desktop/licenses/README.md", "LICENSE", "src/freefall/desktop/app.py", "start_freefall.py"]:
            z.writestr(name, "sample")
    with pytest.raises(ValueError, match="Unexpected package entry"):
        audit.audit_archive(archive, set(), portable=False)


def test_private_marker_blocked_without_echo(audit, monkeypatch):
    monkeypatch.setenv("FREEFALL_PRIVATE_MARKERS", "corp.example.test\nowned.example.test")
    with pytest.raises(ValueError, match="private marker") as error:
        audit.check_file("notes.md", b"https://CORP.example.test/")
    assert "corp.example" not in str(error.value)
