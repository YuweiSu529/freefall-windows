# 从本地开发目录同步 Windows 源码

直接在此仓库开发时，可以跳过同步。维护另一个 Freefall 开发目录时，使用下列脚本把选定的改动带入当前仓库。两个仓库应放在彼此独立的目录中。

## 先预览，再写入

在 Windows 发布仓库根目录打开 PowerShell，使用已安装依赖的 Python 3.12 环境执行以下命令。将示例中的相对路径替换为实际开发目录。

~~~powershell
$source = (Resolve-Path -LiteralPath '..\freefall').Path
python -I -B -X utf8 .\scripts\sync_windows.py --source $source
~~~

可以预先设置当前进程的环境变量 `FREEFALL_PRIVATE_MARKERS`，每行一项，加入需要拦截的内部域名、用户名或项目标识。请勿把真实值写入仓库。

预览只列出文件名。确认范围后，先提交或另行保存发布仓库中已跟踪文件的改动，随后执行以下命令。

~~~powershell
python -I -B -X utf8 .\scripts\sync_windows.py --source $source --apply
git status --short
git diff
python -m pytest tests
~~~

请逐项审阅改动，包括新增文件。普通 `git diff` 不显示未跟踪文件的内容。确认后将本次修改和 `scripts/sync_windows.json` 一起提交。脚本只写本地工作区，不执行暂存、提交、推送或发布操作。

## 同步范围与脱敏

- 清单逐个列出允许同步的路径及上次脱敏后的源码摘要。仅同步选定的程序源码、验证脚本、测试和导航用例。打包工具、发布工作流、仓库说明、许可、个人配置和运行记录均由各自目录保留。
- 脚本统一文本换行，将已知的本机模型配置路径改为通用用户目录，测试和界面验证脚本改用公开配置模板，离线测试使用占位值。随后逐项运行发布审计，审计失败会在写入前中止。请继续人工检查公司域名、个人信息以及新增的截图和样例数据。
- 两边同时改过同一个文件时，脚本会报告冲突。只在发布仓库修复过的文件不会被未变化的开发源码覆盖。

## 调整清单

以下选项可按需重复使用。先加入预览命令，核对结果后再使用相同选项和 `--apply`。

| 操作 | 示例选项 | 效果 |
| --- | --- | --- |
| 加入已审阅的文件 | `--include tests/test_example.py` | 仅接受支持的路径和文件类型 |
| 停止同步 | `--retire tests/test_example.py` | 从清单移除该路径，保留发布仓库文件 |
| 手工解决冲突 | `--merged src/freefall/brain/loop.py` | 手工合并、测试并提交后使用。保留已合并的目标文件，记录当前开发源码摘要 |

脚本逐文件写入，最后更新清单。遇到中断时请先用 `git status` 和 `git diff` 检查已写入的文件，保存或恢复这些改动后再预览。任何情况下都不要用整目录复制来解决冲突。
