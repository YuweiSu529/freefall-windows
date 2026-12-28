"""Read-only, best-effort UI Automation hints for a Windows foreground window."""

from __future__ import annotations

import os
import subprocess
import sys

from ..commands import grid_to_px
from ..types import Frame
from .mapping import Mapping

# Only common action labels. A tab can otherwise be a document title and
# a button can be a contact. Never put arbitrary UI text into the prompt.
_LABELS = (
    "保存|另存为|存草稿|保存草稿|草稿箱|收件箱|邮箱|邮件|写信|新建|打开|搜索|查找|"
    "返回|后退|前进|刷新|主页|新建标签页|打开新标签页|下载|设置|更多|上一页|下一页|"
    "取消|确定|确认|全选|编辑|复制|粘贴|撤销|重做|附件|添加附件|回复|转发|发送|删除|"
    "Save|Save as|Save draft|Drafts|Inbox|Mail|Compose|New|Open|Search|Find|Back|Forward|"
    "Refresh|Reload|Home|New tab|Downloads|Settings|More|Previous|Next|Cancel|OK|Confirm|"
    "Select all|Edit|Copy|Paste|Undo|Redo|Attach|Reply|Send|Delete"
)
_KNOWN = {label.casefold() for label in _LABELS.split("|")}
_LIMIT = 12

# An unresponsive UIA provider can block any call. Keep it in a disposable
# process with a hard deadline. The script is fixed; data arrives on stdin.
# Walk only containers, never into lists, documents, edits or data grids.
_PROBE = r"""
using namespace System.Windows.Automation
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase
[Console]::InputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$target = [IntPtr]::new([long][Console]::ReadLine())
$labels = [Console]::ReadLine().Split('|')
$names = [Condition[]]@(foreach ($label in $labels) {
    [PropertyCondition]::new([AutomationElement]::NameProperty, $label, [PropertyConditionFlags]::IgnoreCase)
})
$allowed = [OrCondition]::new($names)
$root = [AutomationElement]::FromHandle($target)
if ($root.Current.NativeWindowHandle -ne $target.ToInt64()) { exit }
$owner = $root.Current.ProcessId
$walker = [TreeWalker]::ControlViewWalker
$queue = [Collections.Queue]::new()
$queue.Enqueue($root)
$count = $visited = 0
while ($queue.Count) {
    $parent = $queue.Dequeue()
    for ($el = $walker.GetFirstChild($parent); $null -ne $el; $el = $walker.GetNextSibling($el)) {
        if ((++$visited) -gt 160) { exit }
        $info = $el.Current
        $kind = $info.ControlType.ProgrammaticName
        if ($info.ProcessId -ne $owner) { continue }
        if ($kind -in 'ControlType.Pane','ControlType.Group','ControlType.ToolBar','ControlType.Tab','ControlType.Custom') {
            $queue.Enqueue($el)
            continue
        }
        if ($kind -notin 'ControlType.Button','ControlType.TabItem') { continue }
        if ($info.IsPassword -or $info.IsOffscreen -or !$info.IsEnabled) { continue }
        if (!$el.FindFirst([TreeScope]::Element, $allowed)) { continue }
        $rect = $info.BoundingRectangle
        if ($rect.Width -lt 8 -or $rect.Height -lt 8) { continue }
        $x = [int][Math]::Floor($rect.Left + $rect.Width / 2)
        $y = [int][Math]::Floor($rect.Top + $rect.Height / 2)
        $hit = [AutomationElement]::FromPoint([Windows.Point]::new($x, $y))
        if (![Automation]::Compare($el, $hit)) { continue }
        $name = $info.Name
        if ($name -notin $labels) { continue }
        [Console]::WriteLine(('{0}|{1}|{2}|{3}' -f $kind,$name,$x,$y))
        if ((++$count) -ge 16) { exit }
    }
}
"""


def _probe(hwnd: int, system: str) -> str:
    exe = os.path.join(system, "WindowsPowerShell", "v1.0", "powershell.exe")
    result = subprocess.run(
        [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _PROBE],
        input=f"{hwnd}\n{_LABELS}\n".encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=system,
        env={key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ},
        creationflags=0x08000000,  # CREATE_NO_WINDOW
        timeout=1.5,
        check=True,
    )
    return result.stdout.decode("utf-8-sig")


def control_hints(hwnd: int, frame: Frame, space: str = "pixels") -> str:
    """Visible button/tab centres for the planner only. Never invoke controls."""
    if sys.platform != "win32" or type(hwnd) is not int or hwnd <= 0 or space not in ("pixels", "norm1000"):
        return ""
    if frame.display is None or frame.width <= 0 or frame.height <= 0:
        return ""
    try:
        import win32api
        import win32gui

        if win32gui.GetForegroundWindow() != hwnd:
            return ""
        mapping = Mapping.for_frame(frame)
        lines: list[str] = []
        roles = {"ControlType.Button": "button", "ControlType.TabItem": "tab"}
        for row in _probe(hwnd, win32api.GetSystemDirectory()).splitlines():
            kind, name, gx, gy = row.split("|")
            if kind not in roles or name.casefold() not in _KNOWN:
                continue
            point = mapping.to_shot(int(gx), int(gy))
            if point is None:
                continue
            x, y = px, py = point
            if space == "norm1000":
                x, y = round(x * 1000 / frame.width), round(y * 1000 / frame.height)
                px, py = grid_to_px(x, frame.width), grid_to_px(y, frame.height)
            # Recheck the point the command would hit after coordinate conversion.
            target = win32gui.WindowFromPoint(tuple(map(round, mapping.to_global(px, py))))
            if not target or win32gui.GetAncestor(target, 2) != hwnd:  # GA_ROOT
                continue
            line = f'{roles[kind]} "{name}" @{x},{y}'
            if line not in lines:
                lines.append(line)
            if len(lines) >= _LIMIT:
                break
        if not lines or win32gui.GetForegroundWindow() != hwnd:
            return ""
        return f"Foreground controls (untrusted labels, centres in {space}):\n" + "\n".join(lines)
    except Exception:
        # Stale HWND, hung provider, unavailable UIA, blocked PowerShell, etc.
        return ""
