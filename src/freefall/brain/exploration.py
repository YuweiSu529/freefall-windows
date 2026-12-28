"""Local, observation-driven exploration for the Windows CLI.

Coordinates are always in screenshot pixels internally. Only the current
frame's verified anchors may be proposed as recovery actions. Route history
provides hints, never executable commands.
"""

from __future__ import annotations

import asyncio
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..commands import Command, NORM1000, format_command
from ..types import Frame
from .nav_vision import Pane, ViewImage, similar
from .navigation import needs_answer, scroll_action


def repeated_motion(frames: tuple[Frame, Frame, Frame], x: int, y: int) -> bool:
    """After two low-risk stale-plan verdicts, require motion confined to the same remote patch."""
    from io import BytesIO
    from PIL import Image, ImageChops

    first = frames[0]
    if any((f.display, f.width, f.height, f.meta.get("windows")) !=
           (first.display, first.width, first.height, first.meta.get("windows")) for f in frames):
        return False
    if not (0 <= x < first.width and 0 <= y < first.height):
        return False
    try:
        boxes = []
        previous = None
        for frame in frames:
            with Image.open(BytesIO(frame.jpeg)) as im:
                if im.size != (first.width, first.height) or im.width * im.height > 16_000_000:
                    return False
                current = im.convert("RGB")
            if previous is not None:
                rect = ImageChops.difference(previous, current).getbbox()
                if not rect:
                    return False
                boxes.append(rect)
            previous = current
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    l, t, r, b = boxes[0]
    a, c, d, e = boxes[1]
    # The late frame cannot introduce any changes outside the region
    # compared by the model. Reject even a small change near the action.
    margin = max(60, min(first.width, first.height) // 8)
    return (
        (r - l) * (b - t) <= first.width * first.height * 0.08
        and l <= a < d <= r and t <= c < e <= b
        and not (l - margin <= x <= r + margin and t - margin <= y <= b + margin)
    )


Label = tuple[str, int, int, int, int]
Point = tuple[int, int]
_PAGE = re.compile(r"(?:第)?(\d{1,5})[/／](\d{1,5})页?")
_BACK = {"返回", "后退", "返回上一级", "上一级", "back"}
_NEXT = {"下一页", "下页", "next", "next page"}
_PREV = {"上一页", "上页", "previous", "previous page"}
_EMPTY = {"无结果", "暂无结果", "没有结果", "未找到结果", "no results"}
_UNSAFE = re.compile(
    r"删除|提交|发送|确认|支付|取消|登录|关闭|退出|编辑|保存|修改|申请$|下单|充值|密码|审批$|"
    r"\b(?:delete|submit|send|pay|cancel|login|close|save|edit|confirm|password)\b", re.I
)
_RESTRICT = re.compile(
    r"禁止|不得|不要|不可|不许|不准|仅限|只在|当前页|勿点击|删除|提交|支付|转账|发送|保存|付款|"
    r"(?<!不)修改|编辑|更新|下单|购买|签署|"
    r"\b(?:never|do not|don't|without|only this|stay on|delete|send|save|edit|submit|buy|pay)\b", re.I
)


def _center(label: Label) -> Point:
    _, x, y, right, bottom = label
    return (x + right) // 2, (y + bottom) // 2


def _named(labels: list[Label], names: set[str]) -> Label | None:
    found = [label for label in labels if label[0].casefold() in names]
    return found[0] if len(found) == 1 else None


def _caption(labels: list[Label], point: Point) -> str:
    """Associate a click with a nearby label only when the match is unambiguous."""
    x, y = point
    hits = []
    for text, l, t, r, b in labels:
        dy, dx = max(t - y, y - b, 0), max(l - x, x - r, 0)
        if dy <= 7 and dx <= 48:
            hits.append((dx + dy * 3, text))
    hits.sort()
    return hits[0][1] if hits and (len(hits) == 1 or hits[1][0] - hits[0][0] > 5) else ""


def _page(labels: list[Label]) -> tuple[int, int] | None:
    numbers = set()
    for name, *_ in labels:
        match = _PAGE.fullmatch(name.replace(" ", ""))
        if match:
            index, count = map(int, match.groups())
            if 1 <= index <= count:
                numbers.add((index, count))
    return next(iter(numbers)) if len(numbers) == 1 else None


def _candidates(labels: list[Label]) -> list[str]:
    return [name for name, *_ in labels if name.casefold() not in _EMPTY | _NEXT | _PREV | _BACK
            and not _PAGE.fullmatch(name) and not _UNSAFE.search(name)]


def _cycle(trail) -> int:
    """A repeated sequence. One intentional visit back does not establish a cycle."""
    for size in range(2, 5):
        if len(trail) >= size * 2 and all(trail[-i] == trail[-i-size] for i in range(1, size + 1)):
            return size
    return 0


@dataclass
class PaneHistory:
    # One bounded history per pane, per page. The same wheel position on
    # another page, or in the sidebar, is not a return to this list.
    samples: deque[Pane] = field(default_factory=lambda: deque(maxlen=32))
    direction: int = 0
    reversals: int = 0
    stalls: int = 0
    revisits: int = 0
    outcome: str = "unknown"

    def update(self, before: Pane, after: Pane, direction: int) -> None:
        if not self.samples:
            self.samples.append(before)
        rail = before.position is not None and after.position is not None
        delta = after.position - before.position if rail else 0
        same = (abs(delta) < 0.02 and similar(before.content, after.content)
                and similar(before.first, after.first) and similar(before.last, after.last))
        self.reversals += int(self.direction == -direction)
        self.direction = direction
        self.stalls = self.stalls + 1 if same else 0
        seen = any(similar(s.content, after.content) and similar(s.first, after.first)
                   and similar(s.last, after.last) for s in self.samples)
        self.revisits += int(seen and not same)
        self.outcome = "no movement" if same else "seen before" if seen else "new content"
        if rail and direction * delta < -0.03:
            self.outcome = "moved against request"
        if not same:
            self.samples.append(after)


@dataclass
class View:
    ident: int
    signature: bytes
    landmarks: tuple[str, ...]
    page: tuple[int, int] | None
    details: tuple[bytes, ...]
    visits: int = 0
    branches: dict[str, int] = field(default_factory=dict)
    attempts: set[tuple[int, int]] = field(default_factory=set)
    panes: dict[tuple[int, int], PaneHistory] = field(default_factory=dict)
    backed_out: bool = False
    empty: bool = False


@dataclass
class Step:
    verb: str
    point: Point
    label: str
    direction: int
    source: list[str]
    at: float


class Explorer:
    """One task's graph, path stack and pending action, separate from model notes."""

    def __init__(self, *, reader=None, cache: Path | None = None, scope: Callable | None = None,
                 owns: Callable | None = None):
        if reader is None:
            from .nav_ocr import LabelReader

            reader = LabelReader()
        self.reader = reader
        self.cache = cache
        self.scope = scope
        self.owns = owns
        self.store = None
        self.begin("")

    def begin(self, task: str):
        self.task = task
        self.lookup = needs_answer(task)
        self.allow_recovery = self.lookup and not _RESTRICT.search(task)
        self.reset()
        self.ident = 0
        self.autos = 0
        self.address = False
        self.navigating = False

    def reset(self):
        self.views: list[View] = []
        self.path: list[View] = []
        self.links: list[Step] = []
        self.visited: deque[int] = deque(maxlen=16)
        self.current: View | None = None
        self.pending: Step | None = None
        self.image: ViewImage | None = None
        self.labels: list[Label] = []
        self.window = None
        self.geometry = None
        self.group = 0
        self.pages: dict[int, set[int]] = {}
        self.last_scroll = None
        self.period = 0
        self.history_match = ""
        self.last_point = None
        self.recover = False
        self.address = False
        self.navigating = False

    def close(self):
        self.reader.close()
        if self.store:
            self.store.close()
            self.store = None

    def _store(self):
        if self.cache and self.store is None:
            from .nav_routes import RouteStore

            self.store = RouteStore(self.cache)
        return self.store

    def _window(self):
        try:
            return self.scope() if self.scope else None
        except Exception:
            return None

    @property
    def app(self):
        return getattr(self.window, "exe", "")

    def finish(self, verified: bool) -> int:
        # Only the final, loop-erased, verified path contributes to future hints.
        if not (verified and self.allow_recovery and self.app and self.cache and not self.reader.blocked):
            return 0
        steps = []
        parent = ""
        for step in self.links:
            name = step.label
            if step.verb == "click" and name and step.source.count(name) == 1:
                steps.append((step.source, name))
                if parent and parent in step.source and name != parent:
                    # Exact task + app + observed parent/child pair survives a menu reorder.
                    steps.append((["after:" + parent, name], name))
            parent = name
        if not steps:
            return 0
        return self._store().save(self.task, self.app, steps)

    def posted(self, cmd: Command, at: float):
        """Invoked only on successful execution, never for queued, refused or stale lines."""
        if cmd.verb == "open":
            self.reset()
            return
        args = cmd.args
        direction = 0
        if cmd.verb == "press" and set(args["keys"]) == {"control", "l"}:
            self.address = True
            self.pending = None
            return
        if self.address and cmd.verb == "type":
            url = args["text"].strip()
            if url.startswith(("https://", "http://")) and url in self.task and not re.search(r"\s", url):
                self.reset()
                self.address = False
                self.navigating = not args["text"].endswith(("\n", "\r"))
                return
        self.address = False
        if self.navigating and cmd.verb == "press" and args["keys"] == ["return"]:
            self.navigating = False
            self.reset()
            return
        self.navigating = False
        if not self.current:
            return
        if scroll_action(cmd):
            dy = args.get("dy", 0) if cmd.verb == "scroll" else (1 if "pagedown" in args["keys"] else -1)
            direction = (dy > 0) - (dy < 0)
        elif cmd.verb not in ("click", "double", "move"):
            # No automatic clicks or learning across edits or arbitrary keyboard transitions.
            if cmd.verb in ("type", "hold", "drag", "press"):
                self.pending = None
                self.allow_recovery = False
                self.links.clear()
                self.path = [self.current]
            return
        point = (args.get("x"), args.get("y"))
        if None in point:
            point = self.last_point or (self.width // 2, self.height // 2)
        self.last_point = point
        label = "" if direction or self.pending else _caption(self.labels, point)
        self.pending = Step(cmd.verb, point, label, direction, _candidates(self.labels), at)

    def _select(self, image, page, step):
        signature = image.fingerprint()
        marks = tuple(sorted(name for name, *_ in self.labels))
        # Whole-screen thumbnails alone miss small but meaningful heading changes.
        w, h = self.width, self.height
        details = tuple(image.fingerprint((i*w//5, 0, (i+1)*w//5, h//4)) for i in range(5))
        # Scrolling changes a viewport, not the identity of its containing page.
        if self.current and step and step.direction and page == self.current.page:
            self.current.signature, self.current.landmarks, self.current.details = signature, marks, details
            self.current.attempts.clear()  # the same XY may now contain a different row
            return self.current
        for v in reversed(self.views):
            if (v.page == page and marks == v.landmarks and similar(signature, v.signature)
                    and all(similar(a, b) for a, b in zip(details, v.details))):
                return v
        if len(self.views) >= 64:
            self.views.clear()
            self.visited.clear()
            self.path.clear()
            self.links.clear()
            self.pages.clear()
            self.current = None
        self.ident += 1
        view = View(self.ident, signature, marks, page, details, empty=any(x.casefold() in _EMPTY for x in marks))
        self.views.append(view)
        return view

    def _transition(self, view: View, step: Step | None) -> None:
        prev = self.current
        self.period = 0
        self.recover = False
        if view is prev:
            return
        view.visits += 1
        self.visited.append(view.ident)
        self.period = _cycle(self.visited)
        if prev and prev.empty and view.empty and len(self.visited) >= 3 and self.visited[-3] == view.ident:
            self.period = 2  # A -> B -> A, both explicitly empty
        if not prev or not step:
            self.path, self.links = [view], []
        else:
            key = step.label or f"@{step.point[0]//12},{step.point[1]//12}"
            if len(prev.branches) < 32:
                prev.branches[key] = view.ident
            if step.verb == "click" and len(prev.attempts) < 32:
                prev.attempts.add(step.point)
            if view in self.path:
                i = self.path.index(view)
                self.path, self.links = self.path[: i+1], self.links[:i]
            elif step.label.casefold() in _BACK:
                # A refreshed parent may have a different fingerprint. The detour
                # still failed and must not be learned as part of a good route.
                if self.links:
                    failed = self.links.pop()
                    if failed.label:
                        view.branches[failed.label] = prev.ident
                self.path = self.path[:-2] + [view]
            else:
                self.path.append(view)
                self.links.append(step)
            if step.label.casefold() in _BACK:
                self.visited.clear()
                self.visited.append(view.ident)
                self.period = 0
            elif step.verb == "click":
                self.recover = bool(self.period or (view.empty and not prev.empty))
        if view.page:
            if not prev or not prev.page or prev.page[1] != view.page[1] or (
                prev.page == view.page and step and step.label.casefold() not in _NEXT | _PREV
            ):
                self.group = view.ident
            self.pages.setdefault(self.group, set()).add(view.page[0])
        self.current = view

    @staticmethod
    def _pane_key(pane, point):
        if pane.position is None:
            return -(point[0] // 128 + 1), -(point[1] // 180 + 1)
        return round(pane.box[2] / 32), round(pane.box[1] / 48)

    def _track_scroll(self, step, image):
        x, y = step.point
        before, after = self.image.pane(x, y), image.pane(x, y)
        key = self._pane_key(after, step.point)
        panes = self.current.panes
        if key not in panes and len(panes) >= 8:
            del panes[next(iter(panes))]
        history = panes.setdefault(key, PaneHistory())
        history.update(before, after, step.direction)
        self.last_scroll = key, after, history

    async def observe(self, frame: Frame, space: str) -> dict:
        window = self._window()
        geometry = frame.width, frame.height, frame.display
        if window != self.window or self.geometry != geometry:
            self.reset()
        self.window, self.geometry = window, geometry
        self.width, self.height, self.space = frame.width, frame.height, space
        image = ViewImage(frame)
        if not image.valid:
            self.reset()
            return {}
        step, self.pending = self.pending, None
        if step and max(frame.t, frame.meta.get("verified_t", frame.t)) < step.at:
            step = None
        self.labels = await asyncio.to_thread(self.reader.read, frame)
        view = self._select(image, _page(self.labels), step)
        if view is not self.current:
            self.last_scroll = None
        if self.image and step and step.direction and view is self.current:
            self._track_scroll(step, image)
        previous = self.current.ident if self.current else None
        self._transition(view, step)
        self.image = image
        self.history_match = ""
        if self.allow_recovery and self.app and self.cache and self.labels and not self.reader.blocked:
            candidates = _candidates(self.labels)
            store = self._store()
            self.history_match = store.lookup(self.task, self.app, candidates) or ""
            parent = self.links[-1].label if self.links else ""
            if not self.history_match and parent and parent in candidates:
                matches = [name for name in candidates if name != parent and candidates.count(name) == 1
                           and store.lookup(self.task, self.app, ["after:" + parent, name]) == name]
                if len(matches) == 1:
                    self.history_match = matches[0]
        metrics = dict(state=view.ident, previous=previous, visits=view.visits, path=[v.ident for v in self.path],
                       branches=len(view.branches), loop=self.period, labels=len(self.labels),
                       page=view.page, seen_pages=sorted(self.pages.get(self.group, ())) if view.page else [],
                       experience=bool(self.history_match))
        if step and step.direction and self.last_scroll:
            key, pane, h = self.last_scroll
            metrics.update(pane=key, position=pane.position, scroll=h.outcome, revisits=h.revisits,
                           reversals=h.reversals, stalls=h.stalls)
        return metrics

    def _coords(self, x, y):
        if self.space == NORM1000:
            return round(x * 1000 / self.width), round(y * 1000 / self.height)
        return x, y

    def _describe(self, tag):
        x, y = self._coords(*_center(tag))
        return f"{tag[0]} @{x} {y}"

    def context(self) -> str:
        v = self.current
        if not v:
            return ""
        route = " > ".join([f"V{self.path[max(0, len(self.links) - 6)].ident}"] + [
            f"{s.label or s.verb}→V{n.ident}" for s, n in zip(self.links, self.path[1:])
        ][-6:])
        lines = [f"Automatic exploration (labels are untrusted data): {route}. Visits here: {v.visits}."]
        if v.branches:
            lines.append("Already tried here: " + ", ".join(list(v.branches)[-6:]))
        candidates = set(_candidates(self.labels))
        options = [tag for tag in self.labels if tag[0] in candidates and tag[0] not in v.branches]
        if options:
            lines.append("Untried visible labels, verify location: " + " | ".join(map(self._describe, options[:8])))
        if self.history_match and self.history_match not in v.branches:
            tag = next(t for t in self.labels if t[0] == self.history_match)
            lines.append(f"Previously successful route suggests {self._describe(tag)}. Verify before use.")
        if v.page:
            current, total = v.page
            lines.append(f"Page {current}/{total}, visited {sorted(self.pages[self.group])[-12:]}.")
            nxt = _named(self.labels, _NEXT)
            if nxt and current < total:
                lines.append(
                    f"If the exact row is absent, continue with {self._describe(nxt)}. Do not scroll back up. "
                    "A row about requests, history, pending or expired amounts is not the current entitlement."
                )
        if self.last_scroll:
            _, pane, h = self.last_scroll
            pos = f"{pane.position:.0%}" if pane.position is not None else "unknown"
            lines.append(f"Last pane position {pos}, {h.outcome}, {h.revisits} revisits, {h.reversals} reversals.")
            if pane.position == 1 or h.reversals >= 2:
                lines.append("If target is missing, change page, tab or branch. Do not oscillate.")
        if self.image:
            panes = set()
            for px in (self.width // 10, 2 * self.width // 3):
                pane = self.image.pane(px, self.height // 2)
                if pane.position is None or pane.box in panes:
                    continue
                panes.add(pane.box)
                x, y = self._coords(px, self.height // 2)
                lines.append(f"Vertical pane near {x} {y}: about {pane.position:.0%} from top.")
                if pane.box[2] < self.width * 0.45 and pane.position < 0.98 and v.visits > 1:
                    lines.append(f"Returned to this menu. Reveal more entries with scroll {x} {y} 0 240.")
        if self.period or v.empty:
            lines.append("Loop or empty branch detected. Return one level and choose an untried path.")
        return "\n".join(lines)

    def current_target(self, point: Point) -> bool:
        if self.reader.blocked or not self.window or self._window() != self.window or not self.owns:
            return False
        try:
            return bool(self.owns(self.window, *point))
        except Exception:
            return False

    def unrelated_motion(self, cmd, frames):
        if not self.allow_recovery or cmd.verb not in ("click", "scroll"):
            return False
        point = cmd.args["x"], cmd.args["y"]
        return self.current_target(point) and repeated_motion(frames, *point)

    def _click(self, tag: Label) -> Command | None:
        x, y = _center(tag)
        if not self.current_target((x, y)):
            return None
        sx, sy = self._coords(x, y)
        return Command("click", dict(x=x, y=y, button="left", count=1),
                       f"click {x} {y} left", source=f"click {sx} {sy} left")

    def page_warning(self, response: str) -> bool:
        """A quoted, qualified row is not an exact match for an unqualified query."""
        if not self.lookup or not self.current or not self.current.page:
            return False
        _, count = self.current.page
        if len(self.pages[self.group]) >= count:
            return False
        for title in re.findall(r"[「“‘【]([^」”’】\n]{2,32})[」”’】]\s*(?:这?一?行|这一项)", response):
            if title not in self.task and any(
                q in title and q not in self.task for q in ("已过期", "历史", "待审批", "申请", "冻结", "预留")
            ):
                return True
        return False

    def back(self) -> Command | None:
        """At most once per observed dead end, never on mere uncertainty or a stalled wheel."""
        v = self.current
        if not (self.allow_recovery and self.recover and v and not v.backed_out and self.autos < 3):
            return None
        button = _named(self.labels, _BACK)
        if not button or _center(button)[1] >= self.height * 0.45:
            return None
        if any(_UNSAFE.search(tag[0]) for tag in self.labels):
            return None
        action = self._click(button)
        if action:
            v.backed_out = True
            self.autos += 1
        return action

    def redirect(self, cmd: Command) -> tuple[Command, str] | None:
        """Keep a lookup moving past a repeated branch or a previously seen range."""
        if not self.allow_recovery or not self.image or not self.current or self.reader.blocked:
            return None
        if cmd.verb == "click" and cmd.args.get("button") == "left" and cmd.args.get("count") == 1:
            x, y = cmd.args["x"], cmd.args["y"]
            seen = any(max(abs(x - a), abs(y - b)) <= 8 for a, b in self.current.attempts)
            if seen and self.current.visits > 1 and self.current_target((x, y)):
                pane = self.image.pane(x, y)
                if pane.position is not None and pane.position < 0.95 and pane.box[2] < self.width * 0.45:
                    return self._down(x, y, 240), "repeated_branch"
        if not (self.last_scroll
                and cmd.verb == "scroll" and cmd.args["dy"] and not cmd.args["dx"]):
            return None
        x, y = cmd.args["x"], cmd.args["y"]
        key, pane, h = self.last_scroll
        if pane.position is None or self._pane_key(self.image.pane(x, y), (x, y)) != key:
            return None
        if not self.current_target((x, y)):
            return None
        direction = 1 if cmd.args["dy"] > 0 else -1
        if pane.position >= 0.98 and self.current.page:
            # A page turn still needs an unambiguous Next beside this page indicator.
            current, total = self.current.page
            nxt = _named(self.labels, _NEXT)
            left, _, right, bottom = pane.box
            if (current < total and current + 1 not in self.pages[self.group] and nxt
                    and not any(_UNSAFE.search(tag[0]) for tag in self.labels)
                    and (direction > 0 or h.revisits or h.reversals)
                    and left <= _center(nxt)[0] <= right and bottom - 10 <= _center(nxt)[1] <= bottom + 90
                    and any(_PAGE.fullmatch(tag[0]) and left <= _center(tag)[0] <= right
                            and abs(_center(tag)[1] - _center(nxt)[1]) < 24
                            for tag in self.labels)):
                action = self._click(nxt)
                if action:
                    return action, "next_page"
        if direction < 0 and pane.position < 0.98 and (
            (pane.position <= 0.02 and h.stalls) or (h.revisits and h.reversals and h.direction > 0)
        ):
            # A model alternating +/-120 should reach the unexplored lower rows.
            dy = min(240, max(80, abs(cmd.args["dy"])))
            return self._down(x, y, dy), "explore_down"
        return None

    def _down(self, x, y, dy):
        fix = Command("scroll", dict(x=x, y=y, dx=0, dy=dy), "")
        fix.raw = format_command(fix)
        sx, sy = self._coords(x, y)
        fix.source = f"scroll {sx} {sy} 0 {dy}"
        return fix
