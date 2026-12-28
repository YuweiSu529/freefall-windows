# Freefall Windows 桌面版

将绿色包解压到独立可写目录，保留 .venv、src 和启动器的相对位置，双击 Freefall.exe。启动器无需终端，使用压缩包自带的 64 位 Windows Python 运行时。源码包不含运行时。

本机已设共享网关时可沿用原设置。新电脑请先到设置中心选择独立网关，填写可信的 HTTPS API 地址和专用密钥，再核对四个模型名称。独立密钥使用当前 Windows 账户加密保护，换网关需重新提供。压缩包不包含个人配置、网关密钥、操作历史、路线记录或屏幕截图。新配置默认由用户确认敏感操作。不要用默认配置覆盖正在使用的本地配置。

LIVE 允许真实桌面操作。请先使用预演模式熟悉程序，运行中连按两次 Esc 紧急停止。程序需要屏幕捕获权限，按住说话还需麦克风权限。任务文字、截图和语音会发送至所选网关。请留意敏感信息。

启动参数 --tray 用于最小化启动。--check 只检查运行环境与应用模块，不打开应用窗口。--demo 使用模拟画面和固定虚构结果，适合先体验提交、暂停、结果与历史功能，不访问模型或真实桌面。Windows 可用“发送到 → 桌面快捷方式”创建本地入口。启动器未进行代码签名。

### 桌面操作

- 点击悬浮条右侧的菜单打开主窗口，关闭主窗口会留在托盘。右键托盘可完全退出。
- Enter 提交任务，Shift + Enter 换行，Ctrl + Alt + Space 显示或隐藏输入条，按住 Ctrl + Alt + V 开始语音转写。
- Ctrl + Alt + P 暂停或继续。用户接管会保持暂停，继续前重新获取画面。点击展开按钮可补充指令、更改目标或加入队列。连按两次 Esc 停止。
- Ctrl + Alt + H 打开历史记录。双击记录查看结果、用量和执行时间线。队列遇到错误时暂停。重启后不会自动恢复执行。
- 桌面历史和证据位于 .scratch\desktop，默认保留 30 天。结果截图仅在核验通过、未检测到敏感提示并且能够定位唯一结果区域时保存。可在设置中心关闭。历史与截图可能包含业务数据，请保管好程序目录。

## 源码安装与再打包

在解压后的项目根目录中用 64 位 Windows Python 3.12 建立工作环境。

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[voice]' -r .\src\freefall\desktop\requirements.txt
~~~

打包时使用项目自己的 Python 环境和当前安装的依赖，不需要联网。--rebuild 仅在需要重新构建启动器时使用，依赖 Windows .NET Framework 4 C# 编译器。默认输出到 dist，已有同名文件时可使用 --output 指定新文件名。绿色包构建后还会在含空格的临时路径中解压并离屏验证。

~~~powershell
.\.venv\Scripts\python.exe -I -B -X utf8 .\packaging\desktop\package.py --source
.\.venv\Scripts\python.exe -I -B -X utf8 .\packaging\desktop\package.py --portable
~~~
