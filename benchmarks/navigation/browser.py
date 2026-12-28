"""Headless Chromium fixture. Only the new, isolated tab receives simulated input."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from PIL import Image
from websockets.sync.client import connect

from freefall.act.events import OSEvent
from freefall.types import DisplayGeometry
from scenarios import SCENARIOS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VIEWPORTS = {"1280x800": (1280, 800), "1100x740": (1100, 740)}
KEYS = {
    "pagedown": ("PageDown", 34), "pageup": ("PageUp", 33), "end": ("End", 35), "home": ("Home", 36),
    "down": ("ArrowDown", 40), "up": ("ArrowUp", 38), "left": ("ArrowLeft", 37), "right": ("ArrowRight", 39),
    "return": ("Enter", 13), "tab": ("Tab", 9), "escape": ("Escape", 27), "space": (" ", 32),
}


class Page:
    """One synchronized connection for the capture thread and the Freefall dispatcher."""

    name = "synthetic-ehr"

    def __init__(self, socket):
        self.socket = socket
        self.lock = threading.Lock()
        self.serial = 0
        self.session = None
        self.x = self.y = 0
        target = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        self.call("Network.enable")
        self.call("Network.setBlockedURLs", urls=["http://*", "https://*", "file://*"])
        self.display = None

    def call(self, method, **params):
        with self.lock:
            self.serial += 1
            msg = {"id": self.serial, "method": method, "params": params}
            if self.session and not method.startswith("Browser."):
                msg["sessionId"] = self.session
            self.socket.send(json.dumps(msg))
            while True:
                data = json.loads(self.socket.recv(timeout=8))
                if data.get("id") == self.serial:
                    if "error" in data:
                        raise RuntimeError(f"{method}: {data['error']['message']}")
                    return data["result"]

    def evaluate(self, js):
        reply = self.call("Runtime.evaluate", expression=js, returnByValue=True)
        if "exceptionDetails" in reply:
            raise RuntimeError(reply["exceptionDetails"]["text"])
        return reply["result"].get("value")

    def load(self, scenario, seed=0, viewport="1280x800"):
        """Use a new document even for consecutive repetitions of the same case."""
        w, h = VIEWPORTS[viewport]
        self.display = DisplayGeometry(1, 0, 0, w, h, 1)
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
        self.call("Input.dispatchMouseEvent", type="mouseMoved", x=0, y=0)
        self.x = self.y = 0
        self.call("Page.navigate", url="about:blank")
        for _ in range(50):
            if self.evaluate("location.href === 'about:blank'"):
                break
            time.sleep(0.02)
        else:
            raise RuntimeError("Old fixture still loaded")
        content = base64.b64encode((HERE / SCENARIOS[scenario].file).read_bytes()).decode()
        self.call("Page.navigate", url=f"data:text/html;charset=utf-8;base64,{content}#{scenario}?seed={seed}")
        for _ in range(100):
            time.sleep(0.05)
            if self.evaluate("typeof testState === 'function' && testState().scenario") == scenario:
                if self.state()["seed"] != seed:
                    raise RuntimeError("Fixture seed mismatch")
                return
        raise RuntimeError("Fixture did not load")

    def state(self):
        return self.evaluate("testState()")

    def smoke_point(self, key):
        """Offline reference script only. Require a visible and unobstructed control."""
        selector = json.dumps(f'[data-test="{key}"]')
        point = self.evaluate("""(() => {
            const el = document.querySelector(""" + selector + """);
            if (!el) return null;
            const {x,y,width,height} = el.getBoundingClientRect();
            const cx=x+width/2, cy=y+height/2;
            if (!width || !height || !el.contains(document.elementFromPoint(cx,cy))) return null;
            return [Math.round(1000*cx/innerWidth),Math.round(1000*cy/innerHeight)];
        })()""")
        if not point:
            raise RuntimeError(f"Reference control unavailable: {key}")
        return point

    def grab(self, display, max_edge):
        raw = self.call("Page.captureScreenshot", format="png", optimizeForSpeed=True)["data"]
        return Image.open(io.BytesIO(base64.b64decode(raw))).convert("RGB")

    def post(self, event: OSEvent):
        if event.x is not None and event.y is not None:
            self.x, self.y = event.x, event.y
        if event.kind == "scroll":
            self.call("Input.dispatchMouseEvent", type="mouseWheel", x=self.x, y=self.y,
                      deltaX=-40 * event.dx, deltaY=-40 * event.dy)
        elif event.kind.startswith("mouse_"):
            if event.button not in (None, "left"):
                raise ValueError("This fixture accepts only the primary mouse button")
            kind = {"mouse_down": "mousePressed", "mouse_up": "mouseReleased"}.get(event.kind, "mouseMoved")
            self.call("Input.dispatchMouseEvent", type=kind, x=self.x, y=self.y,
                      button="left" if event.kind != "mouse_move" else "none",
                      buttons=int(event.kind in ("mouse_down", "mouse_drag")),
                      clickCount=event.click_state if kind != "mouseMoved" else 0)
        elif event.kind in ("key_down", "key_up") and event.key in KEYS:
            key, vk = KEYS[event.key]
            self.call("Input.dispatchKeyEvent", type="keyDown" if event.kind == "key_down" else "keyUp",
                      key=key, windowsVirtualKeyCode=vk)
        else:
            raise ValueError(f"Unsupported input for read-only fixture: {event.kind}")


@contextmanager
def browser():
    choices = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ]
    exe = next((path for path in choices if path.is_file()), None)
    if exe is None:
        raise RuntimeError("Chrome or Edge required")
    scratch = ROOT / ".scratch"
    scratch.mkdir(exist_ok=True)
    if scratch.resolve().parent != ROOT:
        raise ValueError("Expected a workspace-local temporary directory")
    with tempfile.TemporaryDirectory(prefix="nav-profile-", dir=scratch, ignore_cleanup_errors=True) as tmp:
        args = [
            str(exe), "--headless=new", f"--user-data-dir={tmp}", "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--disable-background-networking", "--disable-component-update", "--disable-sync",
            "--host-resolver-rules=MAP * ~NOTFOUND", "about:blank",
        ]
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith(("_KEY", "_TOKEN", "_SECRET"))}
        process = subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            info = Path(tmp) / "DevToolsActivePort"
            for _ in range(150):
                if info.exists() and len(info.read_text().splitlines()) >= 2:
                    break
                if process.poll() is not None:
                    raise RuntimeError("Headless browser exited during launch")
                time.sleep(0.1)
            port, path = info.read_text().splitlines()[:2]
            with connect(f"ws://127.0.0.1:{int(port)}{path}", proxy=None, max_size=8 << 20) as socket:
                page = Page(socket)
                try:
                    yield page
                finally:
                    with suppress(Exception):
                        page.call("Browser.close")
        finally:
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=4)
