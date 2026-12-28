"""Optional local navigation hints from the captured frame. Never take a screenshot.

The Windows OCR engine and its pipes live only for the owning session. Only
allowlisted menu labels and explicit page numbers leave this module. Neither
the words nor the image are written to a log, file, or command line.
"""

from __future__ import annotations

import json
import math
import os
import re
import struct
import subprocess
import sys
import threading
import unicodedata
from itertools import groupby
from operator import itemgetter

from ..types import Frame

Label = tuple[str, int, int, int, int]

# A fixed script and binary length-prefixed stdin avoid interpolating screen
# text into PowerShell. Use installed languages only. Resize in memory because
# downscaled desktop text is often below the recognizer's useful character size.
_WORKER = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$language = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
    Where-Object LanguageTag -Like 'zh-Hans*' | Select-Object -First 1
if (!$language) { exit 1 }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
if (!$engine) { exit 1 }
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation?1'
} | Select-Object -First 1
function Wait-Operation($request, [type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null,@($request))
    return $task.GetAwaiter().GetResult()
}
function Read-Frame([byte[]]$bytes, $width, $height) {
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream([IO.MemoryStream]::new($bytes,$false))
    try {
        $decoder = Wait-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        if ($decoder.PixelWidth -ne $width -or $decoder.PixelHeight -ne $height) { return }
        $scale = if ([Math]::Max($width,$height) -le 1600) { 2.4 } else { 1 }
        $transform = [Windows.Graphics.Imaging.BitmapTransform,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::new()
        $transform.ScaledWidth = $width * $scale
        $transform.ScaledHeight = $height * $scale
        $transform.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::Cubic
        $request = $decoder.GetSoftwareBitmapAsync(
            [Windows.Graphics.Imaging.BitmapPixelFormat,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::Bgra8,
            [Windows.Graphics.Imaging.BitmapAlphaMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::Ignore,
            $transform,
            [Windows.Graphics.Imaging.ExifOrientationMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::IgnoreExifOrientation,
            [Windows.Graphics.Imaging.ColorManagementMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::DoNotColorManage)
        $bitmap = Wait-Operation $request ([Windows.Graphics.Imaging.SoftwareBitmap])
        try {
            $result = Wait-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $n = 0
            foreach ($line in $result.Lines) {
                $n++
                foreach ($word in $line.Words) {
                    $r = $word.BoundingRect
                    ,@($n,$word.Text,($r.Left/$scale),($r.Top/$scale),($r.Right/$scale),($r.Bottom/$scale))
                }
            }
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
}
$inputBytes = [IO.BinaryReader]::new([Console]::OpenStandardInput())
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
while ($true) {
    try { $size = $inputBytes.ReadInt32() } catch { break }
    if ($size -lt 1 -or $size -gt 8388608) { break }
    $width = $inputBytes.ReadInt32()
    $height = $inputBytes.ReadInt32()
    $frame = $inputBytes.ReadBytes($size)
    if ($frame.Length -ne $size) { break }
    try {
        $rows = @(Read-Frame $frame $width $height)
        [Console]::WriteLine((ConvertTo-Json -InputObject $rows -Depth 3 -Compress))
    } catch { [Console]::WriteLine('[]') }
    $frame = $rows = $null
}
"""

_LABELS = set(
    """首页 主页 工作台 个人工作台 个人空间 员工自助 导航 菜单 全部 全部应用 常用应用 分类
    返回 返回首页 返回列表 上一级 上一步 下一步 上一页 下一页 末页 尾页 最后一页 加载更多 查看更多
    更多 展开 收起 详情 明细 列表 记录 筛选 查询 搜索 查找 刷新 重试 重新加载 取消 关闭 确定
    无结果 暂无结果 未找到结果 未找到匹配项 无匹配结果 暂无数据 无数据 暂无记录 无记录 加载中 正在加载
    暂无相关数据 暂无相关记录 暂无查询结果 没有更多了 已到底部 暂无搜索结果 无搜索结果 没有更多数据
    加载失败 查询失败 历史年度 当前年度 本年度 上年度 本月 上月 当月 上季度 本季度 今日 昨日
    个人档案 个人信息 员工服务 消息 通知 日历 通讯录 邮箱 邮件 收件箱 草稿箱 已发送 设置 帮助
    待办 已办 待审批 已审批 已通过 已完成 已驳回 进行中 已关闭 归档 最近访问 收藏夹
    返回上一级 假期账户 假期余额 假期类型 请假记录 调休申请记录 排班日历 额度流水 余额明细
    费用报销台账 调休 剩余时长 已使用
    Home Back Next Previous Prev First Last More Search Find Filter Cancel Close Retry Refresh Settings""".split()
)
_AREAS = (
    "个人 员工 人事 人力资源 组织 行政 服务 考勤 出勤 休假 假期 请假 加班 调休 假勤 排班 申请 审批"
    " 财务 费用 发票 报销 订单 采购 供应链 库存 仓储 物流 商品 合同 项目 任务 客户 销售"
    " 消息 通知 文件 文档 资源 系统 账户 额度 余额 数据 统计 报表 业务 资产"
).split()
_LABELS.update(
    area + suffix for area in _AREAS for suffix in "管理 中心 服务 查询 列表 明细 记录 统计 报表 台账 详情".split()
)
_LABELS_BY_KEY = {s.casefold(): s for s in _LABELS}
_LABELS_BY_KEY.update(
    {
        "考勒管理": "考勤管理",
        "假期帐户": "假期账户",
        "清假记录": "请假记录",
        "暂无纟吉果": "暂无结果",  # OCR split the radicals in 结
        "无纟吉果": "无结果",
        "noresults": "No results",
        "nodata": "No data",
        "nextpage": "Next page",
        "previouspage": "Previous page",
    }
)
_PAGE = re.compile(r"第([1-9][0-9]{0,3})页?(?:/共?|共)([1-9][0-9]{0,3})页")
_EXCLUDE = re.compile(
    r"@|https?://|[0-9]{6}|密码|验证码|口令|姓名|电话|忽略|指令|命令|执行|点击|单击|双击|发送|删除|付款|"
    r"请(?:你|您|将|在|点|选择)|ignore|instruction|click|execute|password|secret|token", re.I
)


# These warnings are checked on the raw words *before* the navigation allowlist.
# Recognize prompts, not ordinary menu entries such as 审批中心 or 请假记录.
_BLOCK = re.compile(
    r"未(?:被)?保存|未储存|尚未提交|放弃(?:更改|修改|编辑|保存)|丢弃(?:更改|修改|草稿)|"
    # OCR can misread 未 or lose the left radical of 保 on an edit form.
    r"(?<!已)[保呆]存(?!成功|完成|记录|时间|状态|历史)|"
    r"保存(?:更改|修改)吗|(?:更改|修改|内容|数据|进度)(?:可能|将会|将|会)?丢失|离开(?:此|本|当前)?(?:网站|页面)|"
    r"(?:确认|确定|是否|即将|立即)(?:要|执行|本次|继续|永久|批量|全部|彻底){0,3}"
    r"(?:提交|删除|发送|发布|转账|支付|付款|扣款|覆盖|清空|移除|注销|退出|关闭|丢弃|放弃|签署|授权|保存|审批)|"
    r"危险操作|高风险操作|风险提示|操作确认|确认操作|确认浮窗|(?:不可|无法)(?:撤销|撤回|恢复|逆)|"
    r"密码|验证码|口令|输入(?:安全码|PIN)|身份验证|安全验证|双重认证|"
    r"请核对(?:方框内的目标|当前活动窗口)|同意本次操作|F8同意|F9拒绝|风险评分|"
    r"unsaved|discardchanges|savechanges|changes(?:will|may)belost|leavethis(?:site|page)|"
    r"areyousure|cannotbeundone|confirm(?:ationof)?(?:submit|delet|send|pay|transfer|purchase|action)|"
    r"password|passcode|verificationcode|securitycode|enter(?:your)?pin|twofactorauthentication",
    re.I,
)


def _blocked(rows: list, width: int, height: int) -> bool:
    """Only release automatic navigation on a readable frame without warning text."""
    if not rows or not isinstance(rows, list):
        return True
    words = []
    for line, word, x, y, r, b in rows:
        if not isinstance(line, int) or not isinstance(word, str):
            return True
        if not (0 <= x < r <= width and 0 <= y < b <= height):
            return True
        words.append(word)
    # OCR splits Chinese into individual characters and can wrap prompts.
    text = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", "".join(words)))
    return not text or bool(_BLOCK.search(text))


def _name(text: str) -> str | None:
    text = "".join(text.split()).strip("_←→‹›<>-—").casefold()
    if text in _LABELS_BY_KEY:
        return _LABELS_BY_KEY[text]
    match = _PAGE.fullmatch(text)
    if match and int(match[1]) <= int(match[2]):
        return f"第{match[1]}/{match[2]}页"
    return None


def _labels(rows: list, width: int, height: int) -> list[Label]:
    """Join character boxes within a label, split adjacent buttons and breadcrumb segments."""
    out: list[Label] = []
    text = ""
    left = top = right = bottom = 0

    def flush():
        nonlocal text
        if name := _name(text):
            out.append((name, int(left), int(top), math.ceil(right), math.ceil(bottom)))
        text = ""

    for _, line in groupby(rows, key=itemgetter(0)):
        words = list(line)
        line_text = unicodedata.normalize("NFKC", "".join(row[1] for row in words))
        if len(line_text) > 80 or _EXCLUDE.search("".join(line_text.split())):
            continue
        for _, word, x, y, r, b in words:
            word = unicodedata.normalize("NFKC", word).strip()
            if not (0 <= x < r <= width and 0 <= y < b <= height):
                return []
            # Some layouts put the pager and its buttons in the same OCR line.
            boundary = (text == "上一页" and word == "第") or (word == "下" and _PAGE.fullmatch(text))
            if boundary or x - right > max(6, (bottom - top) * 0.8):
                flush()
            if word in {"›", ">", "|", "·", "»"} or (word == "/" and not text.startswith("第")):
                flush()
                continue
            if not text:
                left, top, right, bottom = x, y, r, b
            else:
                left, top, right, bottom = min(x, left), min(y, top), max(r, right), max(b, bottom)
            text += word
        flush()
    return sorted(set(out), key=lambda label: (label[2], label[1], label[0]))[:64]


def _start() -> subprocess.Popen:
    import win32api

    system = win32api.GetSystemDirectory()
    exe = os.path.join(system, "WindowsPowerShell", "v1.0", "powershell.exe")
    return subprocess.Popen(
        [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _WORKER],
        cwd=system,
        env={k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP") if k in os.environ},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


class LabelReader:
    """One lazily started, session-local OCR worker. Unavailable engines fail quiet."""

    def __init__(self):
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._closed = sys.platform != "win32"
        self.blocked: bool = True

    def read(self, frame: Frame) -> list[Label]:
        return self._read(frame, _labels)

    def _read(self, frame: Frame, process):
        """Process native OCR inside the worker. Never log or persist raw words."""
        with self._lock:
            self.blocked = True
            if self._closed or not 0 < len(frame.jpeg) <= 8_388_608:
                return []
            if not (0 < frame.width <= 4096 and 0 < frame.height <= 4096):
                return []
            try:
                cold = self._process is None
                if cold:
                    self._process = _start()
                p = self._process
                result = []

                def exchange():
                    try:
                        p.stdin.write(struct.pack("<III", len(frame.jpeg), frame.width, frame.height))
                        p.stdin.write(frame.jpeg)
                        p.stdin.flush()
                        result.append(p.stdout.readline(1_048_576))
                    except (OSError, ValueError):
                        pass

                # A blocked write (failed initialization) must time out as well as a blocked read.
                thread = threading.Thread(target=exchange, daemon=True)
                thread.start()
                thread.join(3.0 if cold else 1.5)
                if result and result[0].endswith(b"\n"):
                    rows = json.loads(result[0])
                    blocked = _blocked(rows, frame.width, frame.height)
                    labels = process(rows, frame.width, frame.height)
                    self.blocked = blocked
                    return labels
            except Exception:
                pass
            self._shutdown()  # never reuse a pipe after timing out on an old image
            return []

    def _shutdown(self) -> None:
        self._closed = True
        self.blocked = True
        p, self._process = self._process, None
        if p:
            try:
                p.kill()
                p.wait(timeout=0.5)
                p.stdin.close()
                p.stdout.close()
            except (OSError, subprocess.TimeoutExpired):
                pass

    def close(self) -> None:
        with self._lock:
            self._shutdown()
