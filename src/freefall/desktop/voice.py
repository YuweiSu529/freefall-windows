"""Push-to-talk for the desktop composer. Only the returned transcript goes into the editor."""

from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Qt, Signal, Slot

from .i18n import CODES
from .preferences import MODELS, load_preferences, load_profile, read_gateway

_MODEL_INFO = Path.home() / ".freefall" / "model_info.txt"
_RATE = 16000
_MAX_SECONDS = 120


def _record(stop: threading.Event) -> tuple[bytes, int]:
    import sounddevice as sd

    # Request mono at the device's native rate. Windows devices can reject 16 kHz.
    rate = int(sd.query_devices(kind="input")["default_samplerate"])
    chunks: list[bytes] = []
    overflow = threading.Event()

    def receive(data, frames, timing, status):
        if status.input_overflow:
            overflow.set()
        if not stop.is_set():
            chunks.append(bytes(data))

    if not stop.is_set():
        with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16", callback=receive):
            stop.wait(_MAX_SECONDS)
    if overflow.is_set():
        raise RuntimeError("audio data unavailable")
    return b"".join(chunks), rate


async def _transcribe(root: Path, pcm: bytes, rate: int, cancelled: threading.Event) -> str:
    from ..audio.sources import resample
    from ..audio.stt import OpenAITranscription
    from ..providers._http import aclose_all

    profile = load_profile(root)
    spec = profile["stt"]
    if not spec.startswith(MODELS["stt"]):
        raise ValueError("invalid ASR profile")
    base, key = read_gateway(root, _MODEL_INFO)
    host = urlsplit(base).hostname
    exclusions = os.environ.get("NO_PROXY", "").split(",")
    if host and host not in exclusions:
        os.environ["NO_PROXY"] = ",".join(filter(None, [*exclusions, host]))
    selected = load_preferences(root)["language"]
    spoken = selected.split("-")[0] if selected in CODES else profile.get("stt_language", "zh")
    stt = OpenAITranscription(spec.removeprefix(MODELS["stt"]), key, base, vendor="openai-compatible",
                              language=spoken)
    data = resample(pcm, rate, _RATE)
    if cancelled.is_set():
        return ""
    task = asyncio.create_task(stt.transcribe(data, _RATE))
    try:
        async with asyncio.timeout(35):
            while not task.done():
                if cancelled.is_set():
                    return ""
                await asyncio.wait([task], timeout=0.1)
            return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await aclose_all()


class VoiceInput(QObject):
    """Record on a worker thread. Stale completions after cancel never populate the next task."""

    text = Signal(str)
    error = Signal(str)
    recording = Signal(bool)
    processing = Signal(bool)
    _reply = Signal(int, str, str)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.root = Path(root)
        self._ticket = 0
        self._stop: threading.Event | None = None
        self._cancel: threading.Event | None = None
        self._processing = False
        self._reply.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @property
    def busy(self) -> bool:
        return self._stop is not None or self._processing

    @Slot()
    def start(self) -> None:
        if self.busy:
            return
        self._ticket += 1
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self.recording.emit(True)
        threading.Thread(
            target=self._run,
            args=(self._ticket, self._stop, self._cancel),
            name="Freefall Voice",
            daemon=True,
        ).start()

    @Slot()
    def stop(self) -> None:
        if self._stop is not None and not self._stop.is_set():
            self._stop.set()
            self.recording.emit(False)

    @Slot()
    def cancel(self) -> None:
        self._ticket += 1
        if self._cancel:
            self._cancel.set()
        self.stop()
        if self._processing:
            self.processing.emit(False)
        self._stop = self._cancel = None
        self._processing = False

    def _run(self, ticket: int, stop: threading.Event, cancel: threading.Event) -> None:
        def reply(kind, message=""):
            if not cancel.is_set():
                try:
                    self._reply.emit(ticket, kind, message)
                except RuntimeError:
                    pass  # Qt is shutting down.

        try:
            pcm, rate = _record(stop)
        except Exception:
            reply("error", "无法采集语音，请检查默认麦克风和 Windows 麦克风权限。")
            return
        if cancel.is_set():
            return
        if len(pcm) < 0.15 * rate * 2:
            reply("error", "录音太短，请按住说话，结束后松开。")
            return
        reply("processing")
        try:
            result = asyncio.run(_transcribe(self.root, pcm, rate, cancel)).strip()
        except Exception:
            # Provider messages can echo the transcript or authorization headers.
            reply("error", "语音转写失败，请检查网关、转写模型和网络。")
            return
        if result:
            reply("text", result)
        else:
            reply("error", "没有识别出文字，请重新录音。")

    @Slot(int, str, str)
    def _deliver(self, ticket, kind, message) -> None:
        if ticket != self._ticket:
            return
        self.stop()
        if kind == "processing":
            self._processing = True
            self.processing.emit(True)
            return
        if self._processing:
            self.processing.emit(False)
        self._processing = False
        self._stop = self._cancel = None
        if kind == "text":
            self.text.emit(message)
        else:
            self.error.emit(message)


def speak(text: str) -> bool:
    """Speak plain text through Windows SAPI on the calling worker thread."""
    if not text.strip():
        return False
    try:
        import pythoncom
        from win32com.client import Dispatch

        pythoncom.CoInitialize()
        try:
            Dispatch("SAPI.SpVoice").Speak(text, 16)  # SPF_IS_NOT_XML
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        return False
    return True
