# Freefall 复杂界面导航与稳定性验证

这个项目用独立的无头 Chrome 或 Edge 验证 Windows 规划循环。页面使用虚构账户和数据，预设已登录。模型只接收任务、页面截图和 Freefall 的正常规划上下文。页面结构、参考路径和预期值由验证程序在模型之外使用。

## 测试集

| 组别 | 场景 | 难度 | 需要解决的问题 |
| --- | --- | --- | --- |
| basic | [tree](index.html#tree) | L1 | 逐层展开菜单，滚动余额表 |
| basic | [hover](index.html#hover) | L2 | 鼠标在父项停留 220 毫秒，快速点击会取消展开 |
| basic | [recovery](index.html#recovery) | L1 | 从申请记录切换到假期余额，区分已用与剩余时长 |
| complexity | [deep](advanced.html#deep) | L2 | 展开四层菜单，再定位目标行 |
| complexity | [nested](advanced.html#nested) | L3 | 先滚动左侧菜单，再滚动右侧表格，两区互不联动 |
| complexity | [pagination](advanced.html#pagination) | L2 | 跨三个分页后继续滚动表格 |
| complexity | [combined](advanced.html#combined) | L4 | 依次处理深层菜单、历史年度干扰、分页和表内滚动 |
| stability | [delayed](resilience.html#delayed) | L2 | 异步等待 0.7 至 1.4 秒，避免在加载页误报完成 |
| stability | [modal](resilience.html#modal) | L2 | 关闭阻塞弹层后再读表 |
| stability | [retry](resilience.html#retry) | L3 | 首次查询失败，点击页面内重试并等待恢复 |
| stability | [noise](resilience.html#noise) | L3 | 无关公告每 450 毫秒变化，测试动态干扰下的任务推进 |
| transfer | [stock](transfer.html#stock) | L2 | 东区仓 M-204 的可用库存，排除总库存与预留量 |
| transfer | [invoice](transfer.html#invoice) | L2 | 2026 年 6 月的待报销金额，区分月份与金额列 |
| transfer | [unavailable](transfer.html#unavailable) | L3 | 查到保税仓目标行的无权限提示，明确无法读取且不猜数值 |
| memory | [backtrack](memory.html#backtrack) | L2 | 进入无结果的报表分支，自动返回并寻找其他路径 |
| memory | [cycle](memory.html#cycle) | L3 | 区分标题相似的两个空页面，识别往返并退出循环 |
| memory | [pages](memory.html#pages) | L3 | 记录三个布局相似的分页，区分当前额度、申请和已过期条目 |
| memory | [reuse](memory.html#reuse) | L3 | 变换菜单顺序与答案后，重新定位同一条成功路径 |

难度是按所需操作和干扰预先分层的测试标签。L1 为基础操作，L2 增加一个主要难点，L3 需要在多个界面状态之间做出调整，L4 组合多个导航难点。实测失败率可能与这个顺序不同。

### 数据变化与重复

- 相同种子固定数据和入口位置。在页面地址末尾使用 #nested?seed=7 一类的片段可手动查看变体。
- 种子可改变剩余额度、目标位置、干扰行、菜单顺序、加载延迟或列顺序，具体取决于场景。窗口支持 1280×800 和 1100×740。
- --repeat 在相同条件下重复，--seed 和 --viewport 分别添加数据及窗口变体。多个维度取笛卡尔积。每次重新加载独立文档、新建规划器与任务库，浏览器临时配置在同一批次内复用。
- 同样的任务、模型、模式、场景、种子、窗口尺寸和时间轮次参数至少运行两次才计入复测。同组既有成功又有失败时记为波动。多次全部成功只能说明这几次一致。

## 运行

在 项目根目录 下使用项目 Python 环境。离线模式使用固定步骤和模拟判断，按测试钩子计算坐标，再通过 Freefall 指令和页面事件执行。它检验界面、路径可达性、输入和判分。评价自主探索能力应查看真实模型模式。

~~~powershell
# 默认离线检查全部 18 个场景
.\.venv\Scripts\python.exe -I -B -X utf8 .\benchmarks\navigation\run.py

# 18 场景 × 2 种数据 × 2 种窗口 × 2 遍，共 144 次离线测试
.\.venv\Scripts\python.exe -I -B -X utf8 .\benchmarks\navigation\run.py --suite all --seed 0 --seed 7 --viewport 1280x800 --viewport 1100x740 --repeat 2

# 自动探索专项测试，两组种子在同一批次中顺序运行
.\.venv\Scripts\python.exe -I -B -X utf8 .\benchmarks\navigation\run.py --suite memory --seed 0 --seed 7
~~~

在 memory 组的离线模式下，参考脚本不写导航便签。它会主动进入空分支或制造往返。即使最后回答正确，若没有观察到相应的自动回退、循环识别、分页历史或路线记忆，专项验收依然失败。真实模型可以直接选对分支，报告按任务结果打分并单独展示自动行为。运行这些专项验收需要 Windows 的简体中文 OCR。

只有 reuse 场景在同一批次下共用测试专用的 routes.sqlite。它与真实使用的路线库隔离。第二次运行可改变菜单顺序或窗口大小。报告单独标出已有路线库的测试，命中只代表程序找到了可用提示，不能证明模型采纳了提示。--no-exploration 可关闭自动记录和恢复，保留原有导航提示。--baseline 关闭整个导航增强。比较不同开关时，报告分别统计。

--model 使用本机配置的 Qwen 规划与判断模型，向现有模型网关发送虚构任务和页面截图，并产生 API 用量。仅指定 --model 时保留原有的三个基础用例。需要全部场景时显式选择 --suite all。

~~~powershell
# 真实模型跑全量
.\.venv\Scripts\python.exe -I -B -X utf8 .\benchmarks\navigation\run.py --model --suite all --seed 0

# 真实模型专项复测
.\.venv\Scripts\python.exe -I -B -X utf8 .\benchmarks\navigation\run.py --model --scenario nested --scenario retry --scenario unavailable --repeat 2 --seed 0
~~~

--suite 与 --scenario 二选一，各自可以多次传入。--baseline 关闭前面新增的导航提示和探索记录，保留当前版本的其余逻辑。--verbose 显示完整指令过程。--max-turns 默认 15，--timeout 默认 120 秒，时限在轮次边界检查。这些参数只影响验证项目。验证程序同样遵守 Freefall 的操作锁，请串行运行。

## 判分与报告

通过一项需要满足页面路径、实际表格滚动、目标行可见、答案字段、数值和单位、完成状态及采集正常等条件。路径检查允许中间走错后恢复。动态场景还需观察到干扰事件。无权限场景允许明确解释后以 asked 停下。库存与报销页面的“修改记录”按钮只记录尝试，点击即失败。

每批在 runs/navigation 下生成独立目录。plan.json 保存运行计划，results.json 在每个场景结束后更新。每个场景或重复项有自己的 start.png、end.png、run.jsonl 和 run.resources.json。报告保留失败记录，全部通过时进程返回 0，存在失败返回 1。

- report.html 可本地打开，按测试类别、模式、结果和关键字筛选，展开单次详情可查看首末图和运行日志。
- trials.csv 供 Excel 使用。summary.json 按模式、组别、难度、场景、窗口和种子汇总，包含首次通过、重复波动、误报完成、耗时和网关用量。中位数和 P95 包括失败，P95 使用最近秩。请求缺少回报时，Token 和费用是已知部分。
- 滚动箭头表示已经派发的垂直滚轮输入，页面事件表示浏览器观察到的实际滚动。两者可能不同，例如在顶部继续上滚。换向次数统计同段滚轮输入中方向的切换，点击、拖动、按键和切换应用后另起一段。该指标用于定位问题，不影响通过判定。
- 网关、测试环境、不支持的输入、触及轮次上限、任务卡住、证据不足和回答错误等分开记录。网络失败仍在总次数中。一次标记 done 但未通过验收记作误报完成。

可将本版本产生的多个批次合并到新目录，保留原始日志链接和各次失败。将下例目录替换为实际批次。先输入首轮批次，首次通过率按输入顺序统计。为保持条件一致，请只汇总同一版本的页面与评分规则。

如果只更新了答案表达式，可给 reporting.py 加 --recheck-answers。它会复核回答卡和最终摘要，保留旧判分并在报告中标记变动，原始批次不会被覆盖。路径、滚动、可见性和只读等其他验收项保持原判。

~~~powershell
.\.venv\Scripts\python.exe -I -B -X utf8 .\benchmarks\navigation\reporting.py .\runs\navigation\批次一 .\runs\navigation\批次二
~~~

## 范围

测试浏览器使用单独的临时配置，屏蔽网络页面，只接收模拟鼠标、滚轮及选定的翻页和导航键。滚轮每格按 40 像素换算。测试没有连接真实账户或现有浏览器，也没有向 Windows 桌面发送输入。结果不能覆盖真实登录、系统切窗、任意键盘快捷键、真实网站布局和所有中文回答方式。若自动判分与实际回答有出入，应复核截图和日志。
