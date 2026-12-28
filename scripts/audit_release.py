"""Check tracked files and distributable ZIPs without printing matched values."""
from __future__ import annotations

import argparse
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import subprocess
import tomllib
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = "packaging/desktop/freefall-windows.default.toml"
FORBIDDEN = {
    ".git", ".aws", ".ssh", ".scratch", ".tools", ".venv", ".idea", ".vscode",
    "runs", "dist", "build", "__pycache__", "model_info.txt", "gateway.json",
    "preferences.json", "freefall-windows.toml", "pyvenv.cfg", "direct_url.json",
}
SENSITIVE = re.compile(
    rb"(?:github_pat_|gh[pousr]_|sk-(?:proj-)?)[a-zA-Z0-9_-]{24,}"
    rb"|(?:AKIA|ASIA)[A-Z0-9]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    rb"|https?://[^\s/:'\"<>]+:[^\s@/'\"<>]+@"
    rb"|(?i:(?:token|secret|password|api[_-]?key)\s*['\"]?\s*[:=]\s*['\"][A-Za-z0-9_./+=-]{28,}"
    rb"|bearer +[a-z0-9._-]{28,}|[a-z]:[/\\]+users[/\\]+(?!public\b|default\b)[^/\\\s]+[/\\]"
    rb"|[a-z]:[/\\]+[^'\"\r\n]{0,160}[/\\]+model_info\.txt)"
)
EXTRAS = {"Freefall.exe", "Freefall.ico", "freefall-windows.toml", "使用说明.txt"}
SUFFIXES = {".py", ".md", ".toml", ".json", ".html", ".ps1", ".txt", ".cs", ".yml", ".yaml"}


def check_name(name: str) -> None:
    if (not name or PureWindowsPath(name).drive or "\\" in name or ":" in name
            or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in name.split("/"))):
        raise ValueError("Unsafe file path")
    if any(p.lower() in FORBIDDEN or p.lower().startswith(".env") for p in name.split("/")):
        raise ValueError("Local state or configuration detected")


def check_local_markers(data: bytes) -> None:
    # Machine-specific identifiers stay in the local environment, never in the public rules.
    markers = os.getenv("FREEFALL_PRIVATE_MARKERS", "").splitlines()
    for marker in markers:
        marker = marker.strip().lower()
        if marker and any(marker.encode(enc) in data.lower() for enc in ("utf8", "utf-16-le")):
            raise ValueError("Local private marker detected")


def check_file(name: str, data: bytes) -> None:
    check_name(name)
    if name == "docs/workbench.png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid workbench preview")
    elif name not in {"LICENSE", ".gitignore", ".gitattributes"}:
        if PurePosixPath(name).suffix.lower() not in SUFFIXES or b"\x00" in data:
            raise ValueError("Unapproved file type")
    check_local_markers(data)
    if SENSITIVE.search(data):
        raise ValueError("Possible credential or local path")
    if name == TEMPLATE:
        cfg = tomllib.loads(data.decode("utf-8-sig"))
        if (cfg.get("auto_approve_live") is not False or cfg.get("confirmations") is not True
                or cfg.get("dry_run") is not True or cfg.get("windows_apps") != {}
                or any(k in cfg for k in ("keys", "key_envs", "base_urls", "base_url", "api_key"))):
            raise ValueError("Unsafe public configuration")


def repository_files() -> set[str]:
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")[:-1]
    if not {TEMPLATE, "README.md", "LICENSE", "docs/workbench.png"}.issubset(names):
        raise ValueError("Missing release files")
    for name in names:
        source = ROOT / name
        try:
            if source.resolve() != source or not source.is_file():
                raise ValueError("Link or missing file")
            check_file(name, source.read_bytes())
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from None
    print(f"Checked {len(names)} repository files")
    return set(names)


def audit_archive(path: Path, tracked: set[str], *, portable: bool) -> None:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if len({n.lower() for n in names}) != len(names):
            raise ValueError("Duplicate entries")
        required = EXTRAS | {"packaging/desktop/licenses/README.md", "LICENSE", "src/freefall/desktop/app.py", "start_freefall.py"}
        if portable:
            required |= {".venv/Scripts/pythonw.exe", "bundled-packages.txt"}
        if not required.issubset(names):
            raise ValueError("Incomplete package")
        for n in names:
            if n in EXTRAS:
                check_local_markers(z.read(n))
                origin = {"freefall-windows.toml": TEMPLATE, "使用说明.txt": "packaging/desktop/README.md"}.get(n, n)
            elif portable and n == "README.md":
                origin = "packaging/desktop/README.md"
            elif portable and n.startswith(".venv/"):
                check_name(n.removeprefix(".venv/"))
                if n.lower().endswith((".pyc", ".pth", ".log", ".db", ".sqlite", ".pfx", ".key", ".jsonl")):
                    raise ValueError("Unexpected runtime file")
                if os.getenv("FREEFALL_PRIVATE_MARKERS"):
                    check_local_markers(z.read(n))
                # Inspect executable runtime content separately from third-party test/example strings.
                if n.lower().endswith((".exe", ".pyd", ".dll")):
                    data = z.read(n)
                    if re.search(rb"(?i)[a-z]:\\users\\[^\\]+\\(?:desktop|documents|appdata)\\", data):
                        raise ValueError(f"{n}: embedded user path")
                continue
            elif portable and n == "bundled-packages.txt":
                check_file(n, z.read(n))
                continue
            else:
                check_name(n)
                if n not in tracked:
                    raise ValueError(f"Unexpected package entry: {n}")
                origin = n
            if z.read(n) != (ROOT / origin).read_bytes():
                raise ValueError(f"Content mismatch: {n}")
        if z.testzip():
            raise ValueError("Invalid ZIP checksum")
        print(f"Checked {len(names)} files in {path.name}")


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--dist", type=Path)
    options = args.parse_args()
    files = repository_files()
    if options.dist:
        for filename, portable in (("Freefall-Windows-x64.zip", True), ("Freefall-Source.zip", False)):
            audit_archive(options.dist / filename, files, portable=portable)


if __name__ == "__main__":
    main()
