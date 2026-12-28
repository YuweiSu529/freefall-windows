"""Conservative local-only result evidence, processed with Windows OCR."""

from __future__ import annotations

import io
import os
from pathlib import Path
import re
import unicodedata
from uuid import uuid4

from PIL import Image

from ..brain.nav_ocr import LabelReader, _blocked
from ..types import Frame
from .privacy import clean, sensitive


def evidence_box(rows, width, height, answer: str, point=None):
    """Only save a small strip containing a uniquely grounded answer, never a fallback full screen."""
    if _blocked(rows, width, height):
        return None
    lines = {}
    for line, word, l, t, r, b in rows:
        lines.setdefault(line, []).append((word, int(l), int(t), int(r), int(b)))
    all_text = ["".join(w[0] for w in words) for words in lines.values()]
    if any(sensitive(s) or re.search(r"登录|验证码|授权|login|sign.in|密码", s, re.I) for s in all_text):
        return None
    units = r"(?:小时|分钟|天|件|封|个|条|元|份|次|项|%)"
    numbers = re.findall(r"(?<![\d.])(\d{1,8}(?:\.\d+)?)\s*(" + units + ")", answer)
    if not numbers:
        return None
    def normalized(value):
        value = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
        return re.sub(r"(?<=\d)[·、,](?=\d{1,2}(?!\d))", ".", value)
    matches = []
    for value, unit in dict.fromkeys(numbers):
        pattern = r"(?<![\d.])" + re.escape(value + unit)
        for words, text in zip(lines.values(), all_text):
            if re.search(pattern, normalized(text)):
                matches.append((min(w[1] for w in words), min(w[2] for w in words),
                                max(w[3] for w in words), max(w[4] for w in words)))
    if len(matches) != 1:
        return None
    l, t, r, b = matches[0]
    if r <= l or b <= t or (r-l) > width * .87 or (b-t) > height * .14:
        return None
    box = max(0, l-6), max(0, t-4), min(width, r+6), min(height, b+4)
    # Exclude a crop crossing an email, account number or other sensitive line.
    for words, text in zip(lines.values(), all_text):
        if any(x < box[2] and y < box[3] and x2 > box[0] and y2 > box[1] for _, x, y, x2, y2 in words):
            if clean(text) != text or re.search(r"@|\d{6,}", text):
                return None
    return box


def save_evidence(root: Path, frame: Frame, task: str, answer: str, point=None) -> str:
    if not frame or sensitive(task) or sensitive(answer) or not answer:
        return ""
    reader = LabelReader()
    try:
        rect = reader._read(frame, lambda rows, w, h: evidence_box(rows, w, h, answer, point))
        if reader.blocked or not rect:
            return ""
        folder = Path(root) / ".scratch" / "desktop" / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve() != folder.absolute():
            return ""
        path = folder / (uuid4().hex + ".png")
        with Image.open(io.BytesIO(frame.jpeg)) as image:
            if image.size != (frame.width, frame.height):
                return ""
            out = io.BytesIO()
            image.crop(rect).convert("RGB").save(out, "PNG")
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
            f.write(out.getvalue())
        return str(path)
    except Exception:
        return ""
    finally:
        reader.close()
