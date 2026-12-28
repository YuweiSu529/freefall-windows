"""Assess the specific desktop input about to be posted against its planning frame."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from ..commands import Command
from ..types import Frame


def pending_action(cmd: Command, frame: Frame) -> str:
    """Use the parsed screenshot coordinates even when the planner writes on a grid."""
    args = cmd.args
    if cmd.verb in {"type", "el_type"}:
        return "type into the focused field (text withheld)"
    if cmd.verb == "press":
        return "press " + "+".join(args["keys"])
    if cmd.verb == "hold":
        return "hold " + args["key"]
    if "x" in args or "x1" in args:
        points = ["x", "y"] if "x" in args else ["x1", "y1", "x2", "y2"]
        coordinates = " ".join(str(args[key]) for key in points)
        if cmd.verb == "scroll":
            coordinates += f" {args['dx']} {args['dy']}"
        return f"{cmd.verb} {coordinates} (pixels in image 1, {frame.width}x{frame.height}, origin top left)"
    return cmd.verb


def change(before: Frame, after: Frame, last_changed_t: float | None) -> str | None:
    """Heartbeat frames can follow a real change while the planner or gate is busy."""
    if before is after:
        return None
    if (before.width, before.height, before.display) != (after.width, after.height, after.display):
        return "display_changed"
    if before.meta.get("windows") != after.meta.get("windows"):
        return "windows_changed"
    if not after.changed and (last_changed_t is None or last_changed_t <= before.t):
        return None
    if before.jpeg == after.jpeg:
        return None
    return "pixels_changed"


async def wait_for_quiet(
    changes: Callable[[], int],
    stopped: Callable[[], bool],
    *,
    quiet_s: float = 0.35,
    timeout_s: float = 1.5,
) -> bool:
    """Give a redirect or repaint time to finish. Never wait indefinitely for a static desktop."""
    clock = asyncio.get_running_loop().time
    since = clock()
    deadline = since + timeout_s
    last = changes()
    while not stopped():
        now = clock()
        current = changes()
        if current != last:
            since, last = now, current
        if now - since >= quiet_s:
            return True
        if now >= deadline:
            break
        await asyncio.sleep(min(0.05, deadline - now))
    return False
