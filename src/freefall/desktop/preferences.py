"""Project-local Windows preferences and the profile shared with the CLI.

Keep this module importable without Qt or the GUI packages installed. Credentials
are never part of the preference dictionary or the TOML document.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import tempfile
import threading
import time
import tomllib
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

DEFAULTS = {
    "guide_seen": False, "language": "",
    "theme": "system", "opacity": 0.93, "mode": "live", "visuals": True, "notifications": True,
    "sound": False, "speak": False, "evidence": True, "retention": 30, "autostart": False, "retries": 1,
    "hotkeys": {
        "toggle": "Ctrl+Alt+Space", "voice": "Ctrl+Alt+V", "pause": "Ctrl+Alt+P", "history": "Ctrl+Alt+H",
    },
}
MODELS = {
    "provider": "openai-compatible:",
    "decider": "structured:openai-compatible:",
    "grounder": "openai-compatible:",
    "stt": "openai-compatible:",
}
SWITCHES = (
    "windows_app_priority", "windows_navigation", "windows_exploration", "windows_route_memory",
    "auto_approve_live", "unlimited_live_turns", "confirmations", "resource_report",
)
_LOCK = threading.RLock()


def _folder(root: Path) -> Path:
    return Path(root) / ".scratch" / "desktop"


def _write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(exist_ok=True, parents=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        # Windows may briefly deny replacement when a scanner opens the new file.
        # Keep the original intact and retry only the atomic rename.
        for delay in (0, 0.01, 0.025, 0.05, 0.1):
            if delay:
                time.sleep(delay)
            try:
                os.replace(tmp, path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in {5, 32, 33} or delay == 0.1:
                    raise
    finally:
        Path(tmp).unlink(missing_ok=True)


def _encode(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf8")


def _normalize(data: dict) -> dict:
    out = {**deepcopy(DEFAULTS), **data}
    if not isinstance(out["language"], str):
        out["language"] = ""
    out["hotkeys"] = {**DEFAULTS["hotkeys"], **data.get("hotkeys", {})}
    for field, default in DEFAULTS.items():
        value = out[field]
        if isinstance(default, bool) and not isinstance(value, bool):
            raise ValueError("开关值无效")
    if out["theme"] not in ("light", "dark", "system") or out["mode"] not in ("live", "dry-run"):
        raise ValueError("无效的主题或执行模式")
    if not (0.4 <= out["opacity"] <= 1 and type(out["retention"]) is int and 1 <= out["retention"] <= 3650):
        raise ValueError("请检查透明度与历史保留天数")
    if not all(isinstance(h, str) for h in out["hotkeys"].values()):
        raise ValueError("快捷键必须是文本")
    if type(out["retries"]) is not int or not 0 <= out["retries"] <= 5:
        raise ValueError("自动重试次数应在 0 至 5 之间。")
    return out


def load_preferences(root: Path) -> dict:
    with _LOCK:
        path = _folder(root) / "preferences.json"
        try:
            return _normalize(json.loads(path.read_text(encoding="utf-8-sig")))
        except FileNotFoundError:
            return deepcopy(DEFAULTS)
        except (OSError, ValueError, TypeError, AttributeError):
            # A corrupt local configuration must not silently switch a preview into LIVE.
            return {**deepcopy(DEFAULTS), "mode": "dry-run", "evidence": False}


def _merge(root: Path, data: dict) -> dict:
    prefs = load_preferences(root)
    keys = {**prefs["hotkeys"], **data.get("hotkeys", {})}
    return _normalize({**prefs, **data, "hotkeys": keys})


def save_preferences(root: Path, data: dict) -> None:
    with _LOCK:
        _write(_folder(root) / "preferences.json", _encode(_merge(root, data)))


def _endpoint(value: str) -> str:
    base = value.strip().rstrip("/")
    try:
        url = urlsplit(base)
        valid = (
            url.scheme == "https" and url.hostname and not url.username and "@" not in url.netloc
            and not url.query and not url.fragment and not re.search(r"[\s\\?#\x00-\x1f]", base)
            and url.port != 0
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("请输入完整的 HTTPS 接口地址，地址中不能包含账号、查询参数或密钥。")
    return base


def _gateway(root: Path) -> dict:
    try:
        info = json.loads((_folder(root) / "gateway.json").read_text(encoding="utf8"))
        if not isinstance(info, dict) or info.get("source") not in ("shared", "custom"):
            raise ValueError
        if info["source"] == "custom":
            info["base"] = _endpoint(info["base"])
            if not info.get("protected"):
                raise ValueError
        return info
    except FileNotFoundError:
        return {"source": "shared"}
    except (KeyError, OSError, ValueError, AttributeError):
        raise ValueError("独立网关配置无法读取，请重新设置。") from None


def custom_endpoint(root: Path) -> str:
    """For the settings UI. Never loads the shared file or decrypts a saved key."""
    return _gateway(root).get("base", "")


def _key_context(base: str) -> bytes:
    return ("Freefall.desktop.gateway.v1\n" + base).encode("utf8")


def gateway_base(value: str) -> str:
    base = _endpoint(value)
    if urlsplit(base).path.lower().endswith(("/chat/completions", "/audio/transcriptions")):
        raise ValueError("请填写基础地址，去掉末尾的 /chat/completions 或 /audio/transcriptions。")
    return base


def check_gateway_key(key: str) -> None:
    if re.match(r"(?i)^bearer\s+", key.strip()):
        raise ValueError("请只填写原始密钥，去掉 Bearer 前缀。")
    if not re.fullmatch(r"[!-~]{1,4096}", key.strip()):
        raise ValueError("请检查独立网关密钥格式。")


def _protected(root: Path, base: str, key: str) -> dict:
    if not base:
        if key:
            raise ValueError("独立网关需要填写接口地址。")
        return {"source": "shared"}
    base = gateway_base(base)
    if not key.strip():
        current = _gateway(root)
        if current.get("base") != base:
            raise ValueError("启用或更换独立网关时，请输入该地址专用的密钥。")
        return current
    check_gateway_key(key)
    try:
        import win32crypt

        # DPAPI current-user protection, no machine-wide flag. Changing the endpoint
        # invalidates the key, even if the plaintext address is edited on disk.
        blob = win32crypt.CryptProtectData(
            key.strip().encode("utf8"), "Freefall", _key_context(base), None, None, 1
        )
    except Exception:
        raise ValueError("Windows 无法保护密钥，配置未保存。") from None
    return {"source": "custom", "base": base, "protected": base64.b64encode(blob).decode("ascii")}


def resolve_gateway(root: Path) -> tuple[str, str] | None:
    info = _gateway(root)
    if info["source"] == "shared":
        return None
    base = info["base"]
    try:
        import win32crypt

        blob = base64.b64decode(info["protected"], validate=True)
        key = win32crypt.CryptUnprotectData(blob, _key_context(base), None, None, 1)[1].decode("utf8")
        if not key:
            raise ValueError
        return base, key
    except Exception:
        raise ValueError("独立网关地址或 Windows 账户已变更，请在设置中重新输入密钥。") from None


def read_gateway(root: Path, model_info: Path) -> tuple[str, str]:
    independent = resolve_gateway(root)
    if independent:
        return independent
    fields = {}
    try:
        lines = Path(model_info).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise ValueError("未能读取共享网关，请在设置中心配置独立 HTTPS 网关。") from None
    for line in lines:
        pair = re.split(r"[:：]", line, maxsplit=1)
        if len(pair) == 2:
            fields[pair[0].strip().lower()] = pair[1].strip()
    base = fields.get("basurl") or fields.get("baseurl") or fields.get("base_url") or ""
    if not fields.get("key"):
        raise ValueError("请检查共享网关的地址和密钥配置。")
    return _endpoint(base), fields["key"]


def load_profile(root: Path) -> dict:
    return tomllib.loads((Path(root) / "freefall-windows.toml").read_text(encoding="utf-8-sig"))


def model_spec(role: str, value: str) -> str:
    prefix = MODELS[role]
    model = value.strip().removeprefix(prefix)
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_./:+-]{0,199}", model):
        raise ValueError("请填写有效的模型标识，例如 qwen/qwen4-max。")
    return prefix + model


def _render_profile(raw: bytes, changes: dict) -> bytes:
    """Edit known top-level scalars only. Reparse to protect unknown sections and comments."""
    text = raw.decode("utf-8-sig")
    original = tomllib.loads(text)
    for key, value in changes.items():
        if key in MODELS:
            if not isinstance(value, str) or model_spec(key, value) != value:
                raise ValueError("模型标识必须使用当前兼容接口。")
        elif key in SWITCHES:
            if not isinstance(value, bool):
                raise ValueError("请检查开关值。")
        elif key in ("max_seconds", "max_turns", "app_response_timeout_s", "risk_timeout_s"):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("参数必须是有效数值。")
            if (key == "max_turns" and (value < 0 or type(value) is not int)) or (key != "max_turns" and value <= 0):
                raise ValueError("请检查时间与执行轮数。")
        else:
            raise ValueError("不支持该配置项。")
    pending = {k: v for k, v in changes.items() if original.get(k) != v}
    if not pending:
        return raw
    import tomlkit

    doc = tomlkit.parse(text)
    for name, value in pending.items():
        doc[name] = value
    updated = tomlkit.dumps(doc)
    if "\r\n" in text:
        updated = updated.replace("\r\n", "\n").replace("\n", "\r\n")
    if tomllib.loads(updated) != {**original, **changes}:
        raise ValueError("配置文件格式复杂，未覆盖手动设置。")
    return updated.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf8")


def save_settings(root: Path, prefs: dict, changes: dict, base: str, key: str) -> dict:
    """Validate all files before replacing any. Restore previous files on an interrupted save."""
    with _LOCK:
        gateway = _protected(root, base, key)
        merged = _merge(root, prefs)
        directory = _folder(root)
        profile = Path(root) / "freefall-windows.toml"
        old = profile.read_bytes()
        updates = {
            profile: _render_profile(old, changes),
            directory / "gateway.json": _encode(gateway),
            directory / "preferences.json": _encode(merged),
        }
        prior = {file: file.read_bytes() if file.exists() else None for file in updates}
        if prior[profile] != old:
            raise ValueError("配置文件刚被修改，请重新加载后再试。")
        written = []
        try:
            for path, data in updates.items():
                if prior[path] != data:
                    _write(path, data)
                    written.append(path)
        except OSError:
            for path in reversed(written):
                if prior[path] is None:
                    path.unlink(missing_ok=True)
                else:
                    _write(path, prior[path])
            raise
        return merged
