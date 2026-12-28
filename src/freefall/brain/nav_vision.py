"""Small screenshot-only observations. A scrollbar is a hint, never evidence of task completion."""

from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops

from ..types import Frame

Box = tuple[int, int, int, int]  # left, top, right, bottom in screenshot pixels, PIL convention
_EDGE = re.compile(rb"[\x20-\xff]{22,}")


@dataclass(frozen=True)
class Pane:
    box: Box
    position: float | None
    content: bytes
    first: bytes
    last: bytes


@dataclass(frozen=True)
class _Bar:
    x: int
    top: int
    bottom: int
    width: int
    position: float


def similar(a: bytes, b: bytes) -> bool:
    """Tolerate small brightness and compression differences, never match missing observations."""
    if not a or len(a) != len(b):
        return False
    if a == b:
        return True
    # Compare the residual above the noise floor. A localized high-contrast
    # difference should count even on an otherwise blank dashboard.
    budget = max(12, len(a) // 10)
    for left, right in zip(a, b):
        budget -= max(0, abs(left - right) - 3)
        if budget < 0:
            return False
    return True


def _thumb(gray: Image.Image, x: int, y: int) -> _Bar | None:
    """Look for a narrow uniform thumb plus a distinguishable continuation of its track."""
    w, h = gray.size
    pix = gray.load()
    shade = pix[x, y]
    left, right = x, x + 1
    while left and x - left < 26 and abs(pix[left - 1, y] - shade) < 20:
        left -= 1
    while right < w and right - x < 26 and abs(pix[right, y] - shade) < 20:
        right += 1
    width = right - left
    if not 3 <= width <= 24:
        return None
    x = (left + right) // 2
    shade = pix[x, y]
    start, end = y, y + 1
    while start and abs(pix[x, start - 1] - shade) < 24:
        start -= 1
    while end < h and abs(pix[x, end] - shade) < 24:
        end += 1
    if end - start < max(22, 2 * width):
        return None

    # Take a median across three pixels to limit ringing near a JPEG block boundary.
    def sample(row: int) -> int:
        return sorted((pix[x - 1, row], pix[x, row], pix[x + 1, row]))[1]

    # A single noisy scanline close to the footer can incorrectly extend
    # the track across the whole footer. Use several rows on either side.
    tones = {
        sorted(sample(row) for row in range(probe - 3, probe + 4))[3]
        for probe in (start - 12, end + 11) if 3 <= probe < h - 3
    }
    best = None
    for track in sorted(tones):
        if abs(track - shade) < 30:
            continue

        def extend(origin: int, step: int) -> int:
            # Permit two noisy scanlines, for example at a rounded end cap.
            length = 0
            for offset in range(1, h):
                row = origin + step * offset
                if not 0 <= row < h:
                    break
                if abs(sample(row) - track) <= 7:
                    length = offset
                elif offset >= 6 and offset - length >= 3:
                    break
            return length

        above, below = extend(start, -1), extend(end - 1, 1)
        top, bottom = start - above, end + below
        if bottom - top < 68 or max(above, below) < 16:
            continue
        # A vertical divider, chart bar or glyph on a flat background has no
        # narrow, independently visible track at the same x.
        # In the middle of a list, a sticky header can hide the contrast
        # along one stretch. Check both exposed stretches of the same rail.
        rows = [
            row
            for lo, hi in ((top, start), (end, bottom)) if hi - lo >= 12
            for row in range(lo + 3, hi - 3, max(1, (hi - lo) // 16))
        ]
        neighbors = [cx for cx in (left - 9, right + 8) if 0 <= cx < w]
        # On a high-contrast theme both silhouettes have strong edges. The
        # track must continue across at least the entire width of the thumb.
        # Otherwise its broad empty segment would be read as a reversed thumb.
        if any(sum(abs(pix[cx, row] - track) <= 16 for row in rows) <= len(rows) // 2 for cx in (left, right - 1)):
            continue
        if not any(sum(abs(pix[cx, row] - track) >= 8 for row in rows) > len(rows) // 2 for cx in neighbors):
            continue
        if best is None or bottom - top > best.bottom - best.top:
            # At an end stop the inset around the thumb is usually the same
            # on all sides. Use its horizontal padding to steady the crop.
            inset = 0
            for i in range(1, min(left, w - right, width // 2) + 1):
                if max(abs(pix[col, y] - track) for col in (left - i, right + i - 1)) > 10:
                    break
                inset = i
            # Equal-width segments need additional evidence. Only accept the
            # segment with clearly stronger contrast against both sides.
            if not inset and any(
                sum(abs(pix[cx, row] - shade) > abs(pix[cx, row] - track) + 16 for row in rows) <= len(rows) // 2
                for cx in neighbors
            ):
                continue
            if above <= inset + 5:
                position, top = 0.0, max(0, start - inset)
            elif below <= inset + 5:
                position, bottom = 1.0, min(h, end + inset)
            else:
                position = above / (above + below)
            best = _Bar(x, top, bottom, width, position)
    return best


def _bars(gray: Image.Image) -> list[_Bar]:
    """Locate sustained vertical contrast in bulk before examining candidate shapes."""
    w, h = gray.size
    if w < 32 or h < 68:
        return []
    edges = ImageChops.difference(gray.crop((0, 0, w - 4, h)), gray.crop((4, 0, w, h)))
    columns = edges.transpose(Image.Transpose.TRANSPOSE).tobytes()
    bars = []
    for x in range(0, w - 4, 4):
        for match in _EDGE.finditer(columns, x * h, (x + 1) * h):
            y = (match.start() + match.end()) // 2 - x * h
            for column in (x, x + 4):
                if any(abs(column - b.x) <= b.width // 2 + 1 and b.top <= y < b.bottom for b in bars):
                    continue
                if bar := _thumb(gray, column, y):
                    bars.append(bar)
    return bars


class ViewImage:
    def __init__(self, frame: Frame):
        self.valid = False
        self._full = (0, 0, max(0, frame.width), max(0, frame.height))
        self._bars: list[_Bar] | None = None
        try:
            with Image.open(BytesIO(frame.jpeg)) as im:
                if im.size != (frame.width, frame.height) or im.width * im.height > 16_000_000:
                    return
                self._gray = im.convert("L")
        except (OSError, ValueError, TypeError, Image.DecompressionBombError):
            return
        self.valid = True

    def fingerprint(self, box: Box | None = None) -> bytes:
        """A deterministic luminance thumbnail. Use similar() for lossy input."""
        if not self.valid:
            return b""
        image = self._gray
        if box is not None:
            l, t, r, b = box
            bounds = max(0, l), max(0, t), min(image.width, r), min(image.height, b)
            if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
                return b""
            image = image.crop(bounds)
        size = (40, 8) if image.width > 5 * image.height else (32, 24)
        return image.resize(size, Image.Resampling.BILINEAR).tobytes()

    def _left_edge(self, right: int, top: int, bottom: int) -> int:
        """A panel commonly has a vertical border even when its sibling has no scrollbar."""
        image = self._gray
        limit = right - 48
        if limit < 6:
            return 0
        diff = ImageChops.difference(image.crop((0, top, limit, bottom)), image.crop((5, top, limit + 5, bottom)))
        strong = diff.point(lambda n: 255 if n >= 7 else 0).resize((limit, 1), Image.Resampling.BOX).tobytes()
        return next((i + 1 for i in range(limit - 1, 0, -1) if strong[i] >= 165), 0)

    def _body_top(self, left: int, top: int, right: int, bottom: int) -> int:
        """Avoid comparing only a tinted fixed header when the visible rows have moved."""
        pix = self._gray.load()
        edges = left + 8, right - 10
        for row in range(top + 16, top + min(72, (bottom - top) // 4)):
            if all(abs(pix[col, row + off] - pix[col, top + 6]) >= 7 for col in edges for off in range(4)):
                # Align to block boundaries so compression noise at the edge
                # does not shift every sampled character by a few pixels.
                return top + (row - top + 7) // 8 * 8
        return top

    def pane(self, x: int, y: int) -> Pane:
        """Prefer the closest enclosing right-hand rail. No confident rail means unknown position."""
        _, _, w, h = self._full
        if not self.valid or not (0 <= x < w and 0 <= y < h):
            return Pane(self._full, None, b"", b"", b"")
        if self._bars is None:
            self._bars = _bars(self._gray)
        box, content, position = self._full, self._full, None
        candidates = (bar for bar in self._bars if bar.top <= y < bar.bottom and x < bar.x + bar.width // 2 + 4)
        for bar in sorted(candidates, key=lambda item: item.x):
            right = max(1, bar.x - bar.width // 2 - 3)
            left = self._left_edge(right, bar.top, bar.bottom)
            if right - left < 48 or left > x:
                continue
            box = left, bar.top, min(w, bar.x + bar.width // 2 + 4), bar.bottom
            content = left, self._body_top(left, bar.top, right, bar.bottom), right, (bar.bottom - 4) // 8 * 8
            position = bar.position
            break
        l, t, r, b = content
        band = min(60, max(1, (b - t) // 6))
        return Pane(
            box,
            position,
            self.fingerprint(content),
            self.fingerprint((l, t, r, t + band)),
            self.fingerprint((l, b - band, r, b)),
        )
