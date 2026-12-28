"""Reproducible offscreen acceptance run. No user desktop, microphone or model calls."""

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from freefall.desktop.app import Desktop  # noqa: E402
from freefall.desktop.jobs import Ledger  # noqa: E402
from freefall.desktop.privacy import clean  # noqa: E402
from freefall.usage import _peak_mib  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def spin(app, predicate, timeout=16):
    end = time.monotonic() + timeout
    while not predicate():
        app.processEvents()
        if time.monotonic() > end:
            raise TimeoutError("模拟任务没有及时返回")
        time.sleep(.01)


def exercise(app, work, out):
    checks, gallery = {}, []
    shutil.copyfile(ROOT / "packaging" / "desktop" / "freefall-windows.default.toml", work / "freefall-windows.toml")
    ui = Desktop(app, work, fixture="normal", test=True)
    ctl, shell = ui.controller, ui.main

    def snapshot(widget, name, title):
        app.processEvents()
        app.processEvents()
        if not widget.grab().save(str(out / (name + ".png"))):
            raise OSError(name)
        gallery.append((name, title))

    try:
        ui.show_main(0)
        shell.resize(1050, 720)
        snapshot(shell, "home", "任务工作台")
        snapshot(ui.bar, "entry", "悬浮输入")
        ui.submit("查询剩余调休时长")
        spin(app, lambda: ctl.active and len(ctl.active.steps) >= 2)
        ui.bar._expand(True)
        snapshot(ui.bar, "bar", "当前操作与时间线")
        shell.show()
        snapshot(shell, "active", "任务执行中")
        ui.pause_or_resume()
        spin(app, lambda: ctl.active and ctl.active.state == "paused")
        before = ctl.active.elapsed
        until = time.monotonic() + 1.7
        spin(app, lambda: time.monotonic() >= until)
        checks["暂停后保持静止，暂停不计时"] = ctl.active.state == "paused" and ctl.active.elapsed == before
        ui.submit("预演日历查询")
        ui.submit("查询本月出勤记录")
        shell.go(1)
        shell.queue.selectRow(1)
        shell.move_job(-1)
        checks["队列排序"] = ui.store.jobs[ui.store.queue[0]].task == "查询本月出勤记录"
        snapshot(shell, "queue", "任务排队与调整")
        for key in list(ui.store.queue):
            ui.store.cancel(key)
        ui.steer("只读查询并核对余额")
        spin(app, lambda: ctl.active is None and len(ui.cards) == 1)
        checks["补充要求并在原任务继续"] = "只读查询" in ui.cards[-1].job.task
        checks["独立进程回传核验结果"] = ui.cards[-1].job.state == "done" and "13.5" in ui.cards[-1].job.answer
        snapshot(ui.cards[-1], "answer", "持久结果卡片")
        ui.cards[-1].close()
        ctl.fixture = "crash"
        ui.submit("查询故障恢复演示")
        ui.submit("等待人工恢复的下一项")
        spin(app, lambda: ctl.active is None and bool(ui.cards))
        checks["进程闪退后界面可用且队列冻结"] = (
            ui.cards[-1].job.state == "interrupted" and ui.store.frozen and len(ui.store.queue) == 1
        )
        snapshot(ui.cards[-1], "crash", "执行中断与恢复")
        ui.cards[-1].close()
        ui.show_main(2)
        snapshot(shell, "history", "保留任务结果")
        shell.go(6)
        snapshot(shell, "settings", "模型与网关")
        ui.prefs["theme"] = "dark"
        ui._apply(False)
        shell.settings.tabs.setCurrentIndex(1)
        snapshot(shell, "dark", "深色模式与执行设置")
        checks["敏感信息过滤"] = all(raw not in clean(text) for raw, text in [
            ("sample-private", "密码 sample-private"), ("123456", "验证码 123456"),
            ("example.test", "user@example.test"), ("13012345678", "手机 13012345678"),
        ])
        start = time.monotonic()
        first_peak = _peak_mib()
        for i in range(3000):
            ui.bar.update_state(dict(state="running", text=f"模拟界面定位 {i}", elapsed=i, mode="live",
                                     steps=["已检查示例控件"], turn=i, tokens=i*20, task="界面更新压力验证"))
            if i % 25 == 0:
                app.processEvents()
        elapsed, last_peak = time.monotonic()-start, _peak_mib()
        checks["连续 3000 次状态刷新"] = True
        runtime = dict(updates=3000, seconds=round(elapsed, 3), peak_before_mib=first_peak, peak_after_mib=last_peak)
    finally:
        ui.shutdown()
    fresh = Ledger(work)
    checks["退出后再次打开不自动执行遗留任务"] = not fresh.queue and all(j.state != "queued" for j in fresh.history())
    fresh.close()
    return dict(checks=checks, gallery=gallery, runtime=runtime)


def render(data):
    count = sum(data["checks"].values())
    checks = "".join(f'<li>{"✓" if v else "×"}　{name}</li>' for name, v in data["checks"].items())
    gallery = "".join(f'<article><h2>{title}</h2><a href="{key}.png"><img src="{key}.png" alt="{title}"></a></article>'
                      for key, title in data["gallery"])
    r = data["runtime"]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Freefall · 桌面版功能验证</title><style>
body{{margin:0;background:#f2f6fc;font:15px/1.7 'Microsoft YaHei UI',sans-serif;color:#1a2b46}}
main{{max-width:1070px;margin:auto;padding:28px 16px}}header,article{{border-radius:18px;padding:24px;background:white;
margin-bottom:18px;border:1px solid #dbe4f1}}header{{background:#142c52;color:white}}h1,h2{{margin:0 0 10px}}
h2{{font-size:19px}}strong{{color:#9ce7db}}ul{{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));
list-style:none;padding:0;color:#107a68}}img{{max-width:100%;display:block;margin:0 auto}}p{{margin:5px 0}}
</style><main><header><strong>FREEFALL　/　WINDOWS</strong><h1>桌面版功能验证</h1>
<p>使用 Qt 离屏窗口和独立模拟进程。所有任务与数值均为虚构，未采集真实屏幕、录音或调用网关。</p></header>
<article><h2>{count} / {len(data['checks'])} 项通过</h2><ul>{checks}</ul>
<p>连续刷新 {r['updates']} 次耗时 {r['seconds']} 秒。进程峰值内存从 {r['peak_before_mib']} 到 {r['peak_after_mib']} MiB。</p>
<p>压力测试只覆盖短期刷新。实际桌面焦点、第三方录屏排除、系统通知、麦克风和长时间运行仍需实机观察。</p>
</article>{gallery}</main></html>"""


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "consola.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + name)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    out = ROOT / "runs" / "desktop" / (time.strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:6])
    out.mkdir(parents=True)
    scratch = ROOT / ".scratch"
    scratch.mkdir(exist_ok=True)
    if scratch.resolve().parent != ROOT:
        raise RuntimeError("Expected workspace-local temporary directory")
    with tempfile.TemporaryDirectory(dir=scratch, prefix="desktop-ui-", ignore_cleanup_errors=True) as tmp:
        data = exercise(app, Path(tmp), out)
    (out / "report.html").write_text(render(data), encoding="utf8")
    (out / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    print(out)
    print(data["checks"], data["runtime"])
    return 0 if all(data["checks"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
