"""Project selected local edits into the public Windows tree. No network or Git writes."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))

from audit_release import check_file


ROOT = Path(__file__).absolute().parents[1]
MANIFEST = "scripts/sync_windows.json"
EXACT = {
    "start_freefall.py", "src/freefall/desktop/requirements.txt", "src/freefall/model_picks.json",
    "src/freefall/tested_models.json", "src/freefall/update_keys.json", "protocol/freefall-protocol.v1.json",
    "tests/brain_host.py", "tests/coarse_clock.py", "tests/conftest.py", "tests/ws_test_server.py",
}
APPROVED = re.compile(
    r"src/freefall/(?:[\w]+/)*[\w]+\.py|benchmarks/navigation/[\w]+\.(?:py|html)"
    r"|tests/test_[\w]+\.py|scripts/verify_desktop_[\w]+\.py", re.ASCII
)


def validate_name(name: str) -> None:
    if (
        (name not in EXACT and not APPROVED.fullmatch(name))
        or name.casefold().startswith(("tests/test_sync_windows", "tests/test_audit_release", "tests/test_release"))
        or any(PureWindowsPath(part).is_reserved() for part in name.split("/"))
    ):
        raise ValueError("路径不属于可同步的 Windows 源码范围")


def checked_path(path: Path) -> Path:
    # Follow neither an individual file link nor a junction in a parent directory.
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("路径包含链接或重解析点，停止同步")
        if part == path and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("同步对象必须是没有硬链接的普通文件")
    return path


def normalized(data: bytes) -> bytes:
    return data.decode("utf-8-sig").replace("\r\n", "\n").encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(normalized(data)).hexdigest()


def project(name: str, data: bytes) -> bytes:
    text = normalized(data).decode("utf-8")
    if name in {"start_freefall.py", "src/freefall/desktop/voice.py"}:
        text = re.sub(
            r'(?m)^(_?MODEL_INFO = )Path\(r?"[A-Za-z]:[\\/][^"\n]*[\\/]model_info\.txt"\)$',
            r'\1Path.home() / ".freefall" / "model_info.txt"', text,
        )
    elif name == "src/freefall/desktop/settings_ui.py":
        text = re.sub(
            r'[A-Za-z]:[\\/][^"\n]*?[\\/]model_info\.txt',
            lambda _: r"%USERPROFILE%\.freefall\model_info.txt", text,
        )
    elif name == "tests/test_desktop_shell.py" or name.startswith("scripts/verify_desktop_"):
        text = text.replace('ROOT / "freefall-windows.toml"',
                            'ROOT / "packaging" / "desktop" / "freefall-windows.default.toml"')
    elif name == "tests/test_voice_local.py":
        text = re.sub(
            r'(?m)^([ \t]*monkeypatch\.setenv\("OPENAI_API_KEY", )"[^"\n]{28,}"\)$',
            r'\1"dummy-offline-test-only")', text,
        )
    result = text.encode("utf-8")
    check_file(name, result)
    return result


@dataclass(frozen=True)
class Change:
    name: str
    before: bytes | None
    after: bytes


def plan(source: Path, target: Path, include=(), retire=(), merged=()) -> list[Change]:
    source, target = Path(os.path.abspath(source)), Path(os.path.abspath(target))
    if source == target or source.is_relative_to(target) or target.is_relative_to(source):
        raise ValueError("请使用互不嵌套的源目录和独立发布仓库")
    original = checked_path(target / MANIFEST).read_bytes()
    previous = json.loads(original)
    if not isinstance(previous, dict) or not previous or not all(
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) for value in previous.values()
    ):
        raise ValueError("同步清单格式有误")
    if set(include) & previous.keys() or not set(retire).union(merged) <= previous.keys() or set(retire) & set(merged):
        raise ValueError("新增路径必须未被管理，退出与手工合并路径必须已被管理且不能重叠")
    names = [*previous, *include]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("路径重复或出现大小写冲突")

    updated = {}
    changes = []
    for name in sorted(names):
        validate_name(name)
        if name in retire:
            continue
        src, dst = checked_path(source / name), checked_path(target / name)
        if not src.is_file():
            raise ValueError(f"源文件缺失，请检查或显式使用 --retire {name}")
        candidate = project(name, src.read_bytes())
        revision = updated[name] = digest(candidate)
        if revision == previous.get(name):
            continue  # A public-only fix must survive a sync from an unchanged source.
        before = dst.read_bytes() if dst.exists() else None
        current = digest(before) if before is not None else None
        if name in merged:
            if before is None:
                raise ValueError(f"缺少已合并的目标文件 {name}")
            check_file(name, before)
        elif current != revision:
            if current != previous.get(name):
                raise ValueError(f"两边都有改动，请手工合并后使用 --merged {name}")
            changes.append(Change(name, before, candidate))
    if not updated:
        raise ValueError("同步清单不能为空")
    if updated != previous:
        manifest = (json.dumps(updated, indent=2, sort_keys=True) + "\n").encode("utf-8")
        changes.append(Change(MANIFEST, original, manifest))
    return changes


def ensure_clean(target: Path) -> None:
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", str(target), *args])

    if git("rev-parse", "--show-prefix").strip() or git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("请在独立仓库根目录运行，并先保存已跟踪文件的未提交改动")


def write_plan(target: Path, changes: list[Change]) -> None:
    # Apply only fully scanned plans. Write the manifest last so an interrupted
    # run cannot mark unpublished source revisions as synchronized.
    for change in changes:
        path = checked_path(target / change.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(change.after)
        try:
            checked_path(path)
            if (path.read_bytes() if path.exists() else None) != change.before:
                raise ValueError(f"检查后文件发生变化，已中止 {change.name}")
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="从本地开发目录同步已审阅的 Windows 源代码，默认仅预览。")
    parser.add_argument("--source", type=Path, required=True, help="独立的本地开发目录")
    parser.add_argument("--include", action="append", default=[], help="新增一个已审阅的相对路径")
    parser.add_argument("--retire", action="append", default=[], help="停止同步该路径，保留目标文件")
    parser.add_argument("--merged", action="append", default=[], help="确认已手工合并，保留目标内容")
    parser.add_argument("--apply", action="store_true", help="将审查通过的结果写入本地发布仓库")
    args = parser.parse_args()
    try:
        if args.apply:
            ensure_clean(ROOT)
        changes = plan(args.source, ROOT, args.include, args.retire, args.merged)
        for change in changes:
            print("新增" if change.before is None else "更新", change.name)
        if args.apply:
            write_plan(ROOT, changes)
        print("已写入" if args.apply else "仅预览，待更新", len(changes), "个文件")
        return 0
    except ValueError as exc:
        print(exc, file=sys.stderr)
    except (OSError, subprocess.CalledProcessError):
        print("请检查文件权限、同步清单和 Git 工作区。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
