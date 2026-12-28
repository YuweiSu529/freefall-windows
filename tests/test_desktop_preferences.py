"""Desktop settings tested only against throwaway profiles and fake credentials."""

from __future__ import annotations

import json
import sys
import tomllib

import pytest

from freefall.desktop import preferences as prefs

PROFILE = """# 模拟工作区
provider = "openai-compatible:qwen/qwen4-max" # keep
decider = "structured:openai-compatible:qwen/qwen4-35b-a3b"
grounder = "openai-compatible:qwen/qwen3-vl"
stt = "openai-compatible:qwen/qwen3-asr"
auto_approve_live = true
unlimited_live_turns = true
max_seconds = 120
windows_navigation = true
windows_exploration = true
[windows_apps]
"办公" = 'C:\\Program Files\\Office\\office.exe'
"""


@pytest.fixture
def root(tmp_path):
    (tmp_path / "freefall-windows.toml").write_bytes(PROFILE.replace("\n", "\r\n").encode("utf-8-sig"))
    return tmp_path


def test_preferences_merge_retains_other_fields_and_default_keys(root):
    assert prefs.load_preferences(root)["mode"] == "live"
    prefs.save_preferences(root, {"position": [100, 50], "theme": "dark", "hotkeys": {"pause": ""}})
    prefs.save_preferences(root, {"mode": "dry-run", "sound": True})
    current = prefs.load_preferences(root)
    assert current["theme"] == "dark" and current["position"] == [100, 50] and current["sound"]
    assert current["mode"] == "dry-run" and current["hotkeys"]["pause"] == ""
    assert current["hotkeys"]["voice"] == "Ctrl+Alt+V"
    assert prefs.DEFAULTS["hotkeys"]["pause"] == "Ctrl+Alt+P"


def test_broken_preferences_use_safe_preview(root):
    prefs.save_preferences(root, {"mode": "live"})
    (root / ".scratch/desktop/preferences.json").write_text("{", encoding="utf8")
    recovered = prefs.load_preferences(root)
    assert recovered["mode"] == "dry-run" and not recovered["evidence"]


@pytest.mark.parametrize("patch", [{"retention": -1}, {"mode": "other"}, {"retries": 20}, {"opacity": 1.1}])
def test_invalid_preference_does_not_override_previous_file(root, patch):
    prefs.save_preferences(root, {"theme": "dark"})
    with pytest.raises(ValueError):
        prefs.save_preferences(root, patch)
    assert prefs.load_preferences(root)["theme"] == "dark"


def test_editing_profile_preserves_metadata_and_nested_app_table(root):
    pytest.importorskip("tomlkit")
    changes = {"provider": prefs.model_spec("provider", "qwen/new"), "max_seconds": 180, "max_turns": 6,
               "unlimited_live_turns": False, "app_response_timeout_s": 1.75, "auto_approve_live": False}
    original = prefs.load_profile(root)
    prefs.save_settings(root, {"retries": 3, "retention": 60}, changes, "", "")
    raw = (root / "freefall-windows.toml").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode("utf-8-sig")
    assert "# 模拟工作区" in text and '# keep' in text
    assert tomllib.loads(text) == {**original, **changes}
    assert prefs.load_preferences(root)["retries"] == 3
    assert prefs.resolve_gateway(root) is None


def test_atomic_settings_restore_if_preferences_fail(root, monkeypatch):
    pytest.importorskip("tomlkit")
    original = (root / "freefall-windows.toml").read_bytes()
    write = prefs._write

    def unavailable(path, data):
        if path.name == "preferences.json":
            raise OSError("disk full")
        write(path, data)

    monkeypatch.setattr(prefs, "_write", unavailable)
    with pytest.raises(OSError):
        prefs.save_settings(root, {"autostart": True}, {"max_seconds": 60}, "", "")
    assert (root / "freefall-windows.toml").read_bytes() == original
    assert prefs.resolve_gateway(root) is None
    assert not prefs.load_preferences(root)["autostart"]


def test_shared_gateway_accepts_existing_spelling_without_writing(root):
    fixture = root / "example.txt"
    fixture.write_text("BasUrl：https://fixture.invalid/v1/\nkey:fake-key\n", encoding="utf-8-sig")
    previous = fixture.read_bytes()
    assert prefs.read_gateway(root, fixture) == ("https://fixture.invalid/v1", "fake-key")
    assert fixture.read_bytes() == previous
    assert not (root / ".scratch").exists()


@pytest.mark.parametrize("address", [
    "http://fixture.invalid/v1", "https://user@fixture.invalid", "https://fixture.invalid/?key=x",
    "https://fixture.invalid/#frag", "https://fixture.invalid:65536", "https://fixture.invalid\\extra",
    "https://fixture.\ninvalid",
])
def test_bad_address_cannot_redirect_credentials(root, address):
    with pytest.raises(ValueError):
        prefs.save_settings(root, {}, {}, address, "fake-key")
    assert not (root / ".scratch").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows current-user DPAPI")
def test_saved_key_is_bound_to_the_exact_gateway_and_not_exposed_in_preferences(root):
    address = "https://fixture.invalid/v1"
    sample = "synthetic-secret-9126"
    prefs.save_settings(root, {}, {}, address, sample)
    assert prefs.custom_endpoint(root) == address
    assert prefs.read_gateway(root, root / "does-not-exist.txt") == (address, sample)
    prefs.save_settings(root, {}, {}, address + "/", "")
    folder = root / ".scratch/desktop"
    assert all(sample not in f.read_text(encoding="utf8") for f in folder.glob("*.json"))
    assert "gateway" not in prefs.load_preferences(root)
    with pytest.raises(ValueError):
        prefs.save_settings(root, {}, {}, address + "/other", "")
    gateway = folder / "gateway.json"
    bad = json.loads(gateway.read_text(encoding="utf8"))
    bad["base"] = "https://other.invalid/v1"
    gateway.write_text(json.dumps(bad), encoding="utf8")
    with pytest.raises(ValueError):
        prefs.read_gateway(root, root / "does-not-exist.txt")
    prefs.save_settings(root, {}, {}, "", "")
    assert prefs.resolve_gateway(root) is None
    assert "protected" not in gateway.read_text(encoding="utf8")


def test_invalid_profile_updates_fail_before_persisting_any_setting(root):
    for change in [{"max_turns": -1}, {"max_seconds": 0}, {"max_seconds": float("nan")},
                   {"api_key": "fake"}, {"provider": "other:foo"}]:
        with pytest.raises(ValueError):
            prefs.save_settings(root, {"theme": "dark"}, change, "", "")
    assert not (root / ".scratch").exists()


def test_prefixed_and_unprefixed_model_identifiers(root):
    assert prefs.model_spec("decider", "qwen/new") == "structured:openai-compatible:qwen/new"
    assert prefs.model_spec("stt", "openai-compatible:qwen/asr") == "openai-compatible:qwen/asr"
    with pytest.raises(ValueError):
        prefs.model_spec("provider", "qwen/key\nreplacement = true")
