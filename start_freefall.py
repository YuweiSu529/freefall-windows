"""Project-local Freefall launcher for Windows. No credentials are saved here."""

import asyncio
import math
import os
from pathlib import Path
import secrets
import sys
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PROFILE = ROOT / "freefall-windows.toml"
MODEL_INFO = Path.home() / ".freefall" / "model_info.txt"
CLIENT = ROOT / ".tools/windows/PFiles64/Freefall/bin/freefall-windows.exe"


def configure():
    from freefall.desktop.preferences import read_gateway

    base, key = read_gateway(ROOT, MODEL_INFO)
    url = urlsplit(base)
    if not key or url.scheme != "https" or not url.hostname or "@" in url.netloc or url.query or url.fragment:
        raise SystemExit(f"请检查 {MODEL_INFO} 中的 HTTPS 地址和 key。")

    # Match the app's environment overrides, including commands without --config.
    profile = tomllib.loads(PROFILE.read_text(encoding="utf-8-sig"))
    for name in ("provider", "decider", "grounder", "stt", "live_provider"):
        if not profile.get(name):
            raise SystemExit(f"{PROFILE.name} 缺少 {name}。")
    for name, value in profile.items():
        if isinstance(value, dict):
            continue  # tables such as windows_apps are read only from the local TOML
        os.environ["FREEFALL_" + name.upper()] = str(value)
    os.environ["FREEFALL_DATA_DIR"] = str(ROOT / ".scratch/data")
    os.environ["FREEFALL_RUNS_DIR"] = str(ROOT / "runs")
    os.environ["FREEFALL_OPENAI_COMPATIBLE_BASE_URL"] = base
    os.environ["OPENAI_COMPATIBLE_API_KEY"] = key
    # The internal gateway is reachable directly. Keep TLS verification enabled.
    os.environ["NO_PROXY"] = ",".join(filter(None, [os.getenv("NO_PROXY"), url.hostname, "127.0.0.1", "localhost"]))
    return url.hostname


async def windows(args, *, preview=False):
    """Run the verified native client with a private, short-lived source brain."""
    from freefall.config import load_config
    from freefall.providers._http import aclose_all
    from freefall.server import Hub, listen, ws_logger

    cfg = load_config(PROFILE)
    if preview:
        # The native client's 30 s default can expire before the brain reports its result.
        seconds = math.ceil(cfg.max_seconds) + 10
        args = ["--mode", "dry-run", "--seconds", str(seconds), *args]
    token = secrets.token_hex(32)
    hub = Hub(cfg, owner_token=token)
    async with listen(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None], logger=ws_logger()) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1/session"
        env = os.environ.copy()
        env.pop("OPENAI_COMPATIBLE_API_KEY", None)
        env.update(FREEFALL_OWNER_TOKEN=token, FREEFALL_OWNER_BRAIN=url)
        proc = await asyncio.create_subprocess_exec(CLIENT, *args, "--brain", url, env=env)
        try:
            return await proc.wait()
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()
            await aclose_all()


def main(args):
    host = configure()
    if not args:
        print("Freefall · 预演模式（DRY RUN）   |   回车退出，连按两次 Esc 停止任务")
        print(f"预演会将任务和屏幕内容发至 {host}，不会点击或输入。")
        print("要打开应用、切换页面或输入内容，请双击 freefall-live.cmd。")
        print("输入 /test 可用模拟画面测试连接。指定应用时请填进程名，如 notepad。")
        while True:
            task = input("\n预演任务 > ").strip()
            if not task:
                return 0
            if task == "/test":
                asyncio.run(windows(["--fake", "--text", "请说出画面中矩形的颜色。"], preview=True))
                continue
            app = input("仅共享哪个应用？直接回车共享整个主屏幕 > ").strip()
            scope = ["--private", app] if app else []
            status = asyncio.run(windows(["--text", task, *scope], preview=True))
            if status:
                print("预演未完成。ok=true 仅表示预演指令已处理，桌面没有执行这些操作。")
    if args[0] == "client":
        return asyncio.run(windows(args[1:]))

    from freefall import cli

    if args == ["run", "--live"] and sys.stdin.isatty():
        import ctypes

        from freefall.safety.terminal import ask_line

        ctypes.windll.kernel32.SetConsoleTitleW("Freefall LIVE - 桌面控制")
        print("Freefall LIVE · 桌面控制（单次任务）")
        cfg = cli.load_config(PROFILE)
        turns = cfg.cli_turns(live=True)
        limit = "不限轮次" if turns is None else f"最多 {turns} 轮"
        print(f"{limit}，每轮开始时检查 {cfg.max_seconds:g} 秒时限。")
        if cfg.resource_report:
            print("本次运行结束后，资源报告会保存在 runs 文件夹。")
        if cfg.windows_app_priority:
            print("窗口优先 · 优先使用已打开的应用。匹配的应用名、前台状态和常用控件位置可发往模型。")
        if cfg.windows_navigation and cfg.windows_exploration:
            print("自动探索 · 本地识别菜单和页码，导航线索会随画面交给模型。只读查询可受控回退或翻页。")
            if cfg.windows_route_memory:
                print("路线提示 · 仅缓存核验成功的导航摘要，不自动回放。")
        if cfg.auto_approve_live:
            print("自动同意模式 · 只处理本次任务，启动后不会逐项询问。")
        elif cfg.desktop_confirmations and cfg.confirmations:
            print("出现确认浮窗时，按 F8 同意一次，按 F9 拒绝。无需回车或切换窗口，移动鼠标会中断操作。")
        print(f"确认后，任务和屏幕画面会发往 {host}，Freefall 可以操作鼠标和键盘。")
        print("输入任务后，按提示键入 live 确认。执行中连按两次 Esc 可停止。")
        task = ask_line("\n任务（直接回车退出）> ").strip()
        if not task:
            return 0
        status = cli.main(["run", "--config", str(PROFILE), "--live", "--text=" + task])
        ask_line("\n本次运行已结束，按回车关闭窗口。")
        return status

    if args[0] in {"run", "serve", "doctor"}:
        args[1:1] = ["--config", str(PROFILE)]
    if args[0] == "doctor":
        # 0.3.0 lists this key but omits it from the diagnostic's provider count.
        cli.KEY_ENV_FOR.setdefault("openai-compatible", "OPENAI_COMPATIBLE_API_KEY")
        if "--ping" in args and not any(arg.split("=")[0] == "--ping-spec" for arg in args):
            args.extend(["--ping-spec", os.environ["FREEFALL_PROVIDER"]])
    if args[0] == "run" and not {"-h", "--help"}.intersection(args):
        print(f"任务和屏幕将发往 {host}。使用语音输入时也会发送音频。", flush=True)
    return cli.main(args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (EOFError, KeyboardInterrupt):
        sys.exit(0)
    except (OSError, ValueError) as exc:
        sys.exit(f"Freefall 启动失败。{exc}")
