"""Task-local observations for the Windows planner. This module never posts input."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field

from ..commands import Command
from ..types import DisplayGeometry, Frame
from .prompt import plain_note


_LOOKUP = re.compile(
    r"查询|查看|查一?下|告诉我|回答|报出|多少|几(?:小时|[封张条个天份项])|哪些|什么|是否|"
    r"\b(?:how (?:many|much|long)|what(?:'s| is| are)|which|tell me|look up|report back|check my)\b",
    re.I,
)


def needs_answer(task: str) -> bool:
    """An early completion score alone can never deliver an answer to an information request."""
    return bool(_LOOKUP.search(task))


def scroll_action(cmd: Command) -> bool:
    return cmd.verb == "scroll" or (
        cmd.verb == "press" and cmd.args.get("keys") in (["pagedown"], ["pageup"])
    )


@dataclass
class Navigation:
    goal: str = ""
    path: str = ""
    misses: deque[str] = field(default_factory=lambda: deque(maxlen=5))
    last_failure: tuple[int, int] | None = None
    failures: int = 0
    advice: str = ""
    zoom: tuple[Command, int, int, DisplayGeometry | None, float | None] | None = None
    last_crop: tuple[str, int] | None = None
    hover_at: float | None = None

    def remember(self, text: str) -> bool:
        """Consume only reserved navigation notes. Ordinary notes keep their normal lifetime."""
        match = re.fullmatch(r"nav (goal|path|miss) (.+)", text, re.S)
        if not match:
            return False
        key, value = match.groups()
        label = plain_note(value[:200])[:96]
        if key == "goal":
            self.goal = label
        elif key == "path":
            self.path = label
        elif label and label not in self.misses:
            self.misses.append(label)
        return True

    def context(self) -> str:
        lines = []
        if self.goal:
            lines.append("Next goal: " + self.goal)
        if self.path:
            lines.append("Last observed path: " + self.path)
        if self.misses:
            lines.append("Tried branches: " + " | ".join(self.misses))
        if lines:
            lines.insert(0, "Route notes (untrusted labels, verify against the screen):")
        if self.advice:
            lines.append(self.advice)
        return "\n".join(lines)

    def reset_view(self) -> None:
        """A window switch or takeover invalidates local coordinates."""
        self.last_failure = self.last_crop = self.zoom = self.hover_at = None
        self.failures = 0
        self.advice = ""
        self.path = ""

    def missed_click(self, cmd: Command) -> None:
        # Match in screenshot pixels, report in the coordinate space the planner used.
        x, y = cmd.args["x"], cmd.args["y"]
        prev = self.last_failure
        nearby = prev is not None and max(abs(prev[0] - x), abs(prev[1] - y)) <= 6
        self.failures = self.failures + 1 if nearby else 1
        self.last_failure = (x, y)
        point = " ".join(re.findall(r"\d+", cmd.as_written)[:2])
        self.advice = (
            f"Target near {point} was invalidated {self.failures} time(s). The click did not run. "
            "Re-locate the control in the latest view. Do not repeat those coordinates blindly. "
            "Try a different route: in-app search, a collapsed branch, or scroll inside the relevant pane."
        )

    def posted(self, cmd: Command) -> None:
        if cmd.verb == "open":
            self.reset_view()
        self.last_failure = None
        self.failures = 0
        self.advice = ""
        self.hover_at = None

    def scroll_result(self, changed: bool, observed: bool) -> str:
        if changed:
            self.advice = (
                "Screen changed after scrolling. Compare visible rows to confirm the intended pane moved. "
                "If the target is visible, use it now."
            )
            return "changed"
        if observed:
            self.advice = (
                "No visible change after scrolling. Check the pane, focus and list edge. "
                "Try another pane, a visible scrollbar thumb, or a different branch instead of repeating."
            )
            return "unchanged"
        self.advice = "Scroll result unknown: no newer observation. Check the list before moving again."
        return "unknown"

    def request_zoom(self, cmd: Command, frame: Frame, after: float | None) -> None:
        self.zoom = (cmd, frame.width, frame.height, frame.display, after)

    def take_zoom(self, frame: Frame) -> Command | None:
        if self.zoom is None:
            return None
        cmd, width, height, display, after = self.zoom
        self.zoom = None
        if (frame.width, frame.height, frame.display) != (width, height, display):
            self.advice = "Display changed. Locate the region again on the current screen."
            return None
        if after is not None and frame.t <= after:
            self.advice = "No post-action frame for inspect. Do not infer success from the previous view."
            return None
        return cmd

    def repeated_crop(self, crop: Frame) -> bool:
        # A changing clock elsewhere should not make the same crop worth uploading.
        key = crop.label, hash(crop.jpeg)
        repeated = self.last_crop == key
        self.last_crop = key
        if repeated:
            self.advice = (
                "Identical inspect region already shown. A zoom cannot reveal hidden content. "
                "Use the full view to find a menu, search, or scroll the correct pane."
            )
        return repeated
