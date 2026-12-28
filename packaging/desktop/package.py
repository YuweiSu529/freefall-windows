"""Build a local, offline Windows distribution using an explicit allowlist.

The portable runtime is assembled from the base CPython binaries, standard
library and installed wheels. No venv launchers, .pth files, pyvenv.cfg,
working profiles, history, logs, databases, or user credentials are copied.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import threading
import tomllib
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNTIME = Path(".venv/Scripts")
SITE = Path(".venv/Lib/site-packages")
DATA = {"model_picks.json", "tested_models.json", "update_keys.json", "desktop/requirements.txt"}
DEFAULT = HERE / "freefall-windows.default.toml"
QT_LIBS = {"Core", "Gui", "Network", "Widgets", "Svg", "SvgWidgets", "Test", "PrintSupport", "OpenGL", "Xml"}
PYTHON_PATHS = (
    ".", "DLLs", "../Lib", "../../src", "../Lib/site-packages", "../Lib/site-packages/win32",
    "../Lib/site-packages/win32/lib", "../Lib/site-packages/Pythonwin", "import site",
)


def build_launcher():
    framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET"
    compiler = next(
        (framework / target / "v4.0.30319/csc.exe" for target in ("Framework64", "Framework")
         if (framework / target / "v4.0.30319/csc.exe").is_file()), None
    )
    if not compiler:
        raise RuntimeError("Windows .NET Framework 4 C# compiler is missing")
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "icon.py")], check=True, cwd=ROOT)
    subprocess.run([
        str(compiler), "/nologo", "/target:winexe", "/codepage:65001", "/platform:anycpu", "/optimize+",
        "/reference:System.Windows.Forms.dll", "/win32icon:Freefall.ico", "/out:Freefall.exe", str(HERE / "Launcher.cs"),
    ], cwd=ROOT, check=True)


def project_files(source: bool):
    tracked = None
    if (ROOT / ".git").exists():
        paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        tracked = set(paths.decode("utf8").split("\0")[:-1])
    license_dir = HERE / "licenses"
    if not (license_dir / "README.md").is_file():
        raise ValueError("Missing third-party notices")
    for notice in sorted(license_dir.iterdir()):
        rel = notice.relative_to(ROOT)
        if notice.suffix not in {".md", ".txt"} or (tracked is not None and rel.as_posix() not in tracked):
            raise ValueError("Unexpected license file")
        yield notice, rel
    if source and tracked is not None:
        for name in sorted(tracked):
            if name.startswith(("tests/", "scripts/", "docs/", "benchmarks/navigation/", "protocol/",
                                ".github/workflows/")) or name in {".gitignore", "packaging/desktop/test_package.py"}:
                yield ROOT / name, Path(name)
    yield (ROOT if source else HERE) / "README.md", Path("README.md")
    for relative in ("Freefall.exe", "Freefall.ico", "start_freefall.py", "LICENSE", "pyproject.toml"):
        yield ROOT / relative, Path(relative)
    yield DEFAULT, Path("freefall-windows.toml")
    package = ROOT / "src/freefall"
    for path in sorted(package.rglob("*")):
        rel = path.relative_to(package)
        if path.suffix == ".py" or rel.as_posix() in DATA:
            if tracked is not None and path.relative_to(ROOT).as_posix() not in tracked:
                raise ValueError("Unexpected untracked application file")
            if path.is_symlink() or not path.resolve().is_relative_to(package):
                raise ValueError("Application source points outside the package")
            yield path, path.relative_to(ROOT)
    for item in ("shortcut.ps1", "README.md"):
        yield HERE / item, Path("packaging/desktop") / item
    if source:
        for item in ("Launcher.cs", "icon.py", "build.ps1", "package.py", DEFAULT.name):
            yield HERE / item, Path("packaging/desktop") / item


def runtime_files():
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("Build with a 64-bit Windows CPython 3.12 environment")
    base = Path(sys.base_prefix)
    for name in ("python.exe", "pythonw.exe", "python312.dll", "python3.dll", "LICENSE.txt"):
        yield base / name, RUNTIME / name
    for file in (base / "DLLs").iterdir():
        if (file.suffix in {".dll", ".pyd"} and "test" not in file.stem
                and file.name.lower() not in {"tcl86t.dll", "tk86t.dll", "_tkinter.pyd"}):
            yield file, RUNTIME / "DLLs" / file.name
    stdlib = base / "Lib"
    for file in stdlib.rglob("*.py"):
        rel = file.relative_to(stdlib)
        if any(name in rel.parts for name in ("site-packages", "__pycache__", "test", "tests", "idlelib",
                                              "turtledemo", "ensurepip", "venv", "sitecustomize.py", "usercustomize.py")):
            continue
        if file.is_symlink() or not file.resolve().is_relative_to(stdlib):
            raise RuntimeError("Unexpected link in the Python standard library")
        yield file, Path(".venv/Lib") / rel


def wheels():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    requirements = project["dependencies"] + project["optional-dependencies"]["voice"]
    requirements += (ROOT / "src/freefall/desktop/requirements.txt").read_text(encoding="utf8").splitlines()
    for spec in requirements:
        if not spec.strip() or spec.lstrip().startswith("#") or "darwin" in spec:
            continue
        name, version = spec.partition(";")[0].strip().split("==")
        dist = metadata.distribution(name)
        if version != dist.version:
            raise RuntimeError(f"Required {name}=={version}, found {dist.version}")
        yield dist
    # Optional, used for colors by some Windows CLI entry points.
    try:
        yield metadata.distribution("colorama")
    except metadata.PackageNotFoundError:
        pass


def included(rel: Path) -> bool:
    if rel.is_absolute() or ".." in rel.parts or any(n in rel.parts for n in ("__pycache__", "tests", "test")):
        return False
    if rel.name in {"RECORD", "direct_url.json", "INSTALLER", "REQUESTED"}:
        return False
    if rel.suffix.lower() in {".pyc", ".pyo", ".pth", ".bat", ".cmd", ".ps1", ".exe", ".chm", ".pdb", ".lib"}:
        return False
    if rel.name.lower().endswith(".dll") and rel.name.lower().startswith(
        ("vcruntime", "msvcp", "concrt", "vcamp", "vccorlib", "vcomp")
    ):
        return False
    if rel.parts[:2] == ("_sounddevice_data", "portaudio-binaries"):
        return rel.name == "libportaudio64bit.dll"
    if rel.parts[0] == "PySide6":
        if rel.name in {"opengl32sw.dll", "qpdf.dll"}:
            return False
        if len(rel.parts) > 2 and rel.parts[1] != "plugins":
            return False
        if len(rel.parts) > 2 and rel.parts[2] not in {"platforms", "styles", "imageformats", "iconengines", "tls"}:
            return False
        if rel.name.startswith("Qt6") and rel.suffix == ".dll":
            return rel.stem[3:] in QT_LIBS
        if rel.name.startswith("Qt") and rel.suffix == ".pyd":
            return rel.stem[2:] in QT_LIBS
        return rel.suffix in {".dll", ".pyd", ".py"} and rel.name != "pyside6qml.abi3.dll"
    return True


def wheel_files(dist):
    distroot = Path(dist.locate_file("")).resolve()
    site = (Path(sys.prefix) / "Lib/site-packages").resolve()
    if distroot != site or not dist.files:
        raise RuntimeError(f"Check installed wheel metadata for {dist.name}")
    for raw in dist.files:
        rel = Path(raw)
        if not included(rel):
            continue
        file = Path(dist.locate_file(raw))
        if file.is_symlink() or not file.resolve().is_relative_to(site):
            raise RuntimeError(f"Unexpected path in {dist.name}")
        if rel.parts[0] == "pywin32_system32" and file.suffix == ".dll":
            yield file, RUNTIME / file.name
        else:
            yield file, SITE / rel


def _safe_write(z, source, dest):
    if (dest.is_absolute() or ".." in dest.parts or source.is_symlink()
            or source.resolve() != source.absolute() or not source.is_file()):
        raise ValueError(f"Unexpected package file: {dest}")
    if any(s in dest.parts for s in (".git", ".tools", ".scratch", "runs", ".env", "pyvenv.cfg")):
        raise ValueError("User data cannot be distributed")
    if dest.name == "freefall-windows.toml" and source != DEFAULT:
        raise ValueError("Refusing to package the working configuration")
    z.write(source, dest.as_posix())


def build_archive(target: Path, *, portable: bool):
    versions = []
    target.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        for src, dest in project_files(not portable):
            _safe_write(z, src, dest)
        if portable:
            for src, dest in runtime_files():
                _safe_write(z, src, dest)
            z.writestr((RUNTIME / "python312._pth").as_posix(), "\n".join(PYTHON_PATHS) + "\n")
            for dist in wheels():
                versions.append(f"{dist.name} {dist.version}")
                for src, dest in wheel_files(dist):
                    _safe_write(z, src, dest)
            z.writestr("bundled-packages.txt", "\n".join(sorted(versions)) + "\n")
        z.writestr("使用说明.txt", (HERE / "README.md").read_bytes())


def check_worker(stage: Path):
    """Exercise the extracted Pythonw IPC worker with synthetic frames and a recording backend only."""
    command = [
        str(stage / RUNTIME / "pythonw.exe"), "-I", "-B", "-X", "utf8", "-m", "freefall.desktop.worker",
        "--fixture", "normal",
    ]
    request = dict(op="start", root=str(stage), owner_pid=os.getpid(), task="offline test",
                   mode="live", ui_hidden=True, evidence=False)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          cwd=stage, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        timer = threading.Timer(30, proc.kill)
        timer.start()
        try:
            proc.stdin.write((json.dumps(request) + "\n").encode())
            proc.stdin.flush()
            result = None
            for line in proc.stdout:
                event = json.loads(line)
                if event.get("type") == "result":
                    result = event
            if proc.wait(timeout=5) or not result or result.get("status") != "done" or not result.get("verified"):
                raise RuntimeError("Extracted worker fixture failed")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def verify_archive(target: Path, *, portable: bool):
    with zipfile.ZipFile(target) as z:
        names = z.namelist()
        if len({n.casefold() for n in names}) != len(names):
            raise ValueError("Duplicate archive entries")
        if z.testzip() or z.read("freefall-windows.toml") != DEFAULT.read_bytes():
            raise ValueError("Archive validation failed")
        if any(re.search(r"(^|/)(\.scratch|\.tools|\.git|runs|\.env)(/|$)|\.(pth|pyc|sqlite|log)$", n) for n in names):
            raise ValueError("Unexpected user data in archive")
        if portable:
            scratch = ROOT / ".scratch"
            scratch.mkdir(exist_ok=True)
            if scratch.resolve().parent != ROOT:
                raise RuntimeError("Expected a project-local temporary directory")
            with tempfile.TemporaryDirectory(prefix="desktop verify ", dir=scratch) as tmp:
                stage = Path(tmp)
                if stage.resolve().parent != scratch.resolve():
                    raise RuntimeError("Invalid temporary directory")
                z.extractall(stage)
                code = subprocess.run([str(stage / "Freefall.exe"), "--check"], cwd=stage, timeout=40).returncode
                if code:
                    raise RuntimeError(f"Extracted launcher --check failed with exit code {code}")
                check = (
                    "import sys,pathlib,sqlite3,ssl,win32api,pythoncom,win32con,win32gui,win32crypt,sounddevice;"
                    "from freefall.desktop import app,worker,style,preferences,voice,hotkeys;"
                    "from freefall import cli;from freefall.act import windows_native;"
                    "from freefall.brain import Brain;from freefall.safety import SafetyGate;"
                    "from freefall.audio.stt import OpenAITranscription;"
                    "from PySide6.QtWidgets import QApplication;"
                    "q=QApplication([]);assert not style.icon().isNull();"
                    "p=pathlib.Path.cwd().resolve();"
                    "assert all(pathlib.Path(k).resolve().is_relative_to(p) for k in sys.path);"
                    "assert pathlib.Path(app.__file__).resolve().parents[3]==p;assert worker.ROOT==p;"
                    "assert not (p/'.scratch').exists() and not (p/'runs').exists()"
                )
                env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
                subprocess.run([str(stage / RUNTIME / "python.exe"), "-I", "-B", "-X", "utf8", "-c", check],
                               check=True, cwd=stage, env=env, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                check_worker(stage)
    print(f"Verified {len(names)} files in {target}")
    with target.open("rb") as f:
        print("SHA256", hashlib.file_digest(f, "sha256").hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="Rebuild the .NET launcher before packaging")
    kinds = parser.add_mutually_exclusive_group(required=True)
    kinds.add_argument("--portable", action="store_true", help="Package CPython 3.12, installed wheels, app and launcher")
    kinds.add_argument("--source", action="store_true", help="Package application source and launcher only")
    parser.add_argument("--output", type=Path, help="Target ZIP file, new file only")
    args = parser.parse_args()
    if args.rebuild:
        build_launcher()
    target = args.output or ROOT / "dist" / ("Freefall-Windows-x64.zip" if args.portable else "Freefall-Source.zip")
    build_archive(target, portable=args.portable)
    verify_archive(target, portable=args.portable)


if __name__ == "__main__":
    main()
