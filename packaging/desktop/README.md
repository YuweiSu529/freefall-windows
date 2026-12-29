# Freefall Windows 桌面版

本项目基于 [Freefall](https://github.com/walidboulanouar/freefall) 开发。应用采用 MIT 许可。有关第三方组件的许可及对应源码，请参见 packaging/desktop/licenses/README.md。

需要 Windows x64 和 [Microsoft Visual C++ x64 运行库](https://aka.ms/vc14/vc_redist.x64.exe)。建议解压到路径较短的目录。如果提示缺少 VCRUNTIME 或 MSVCP，请先从微软安装运行库。内置音频使用标准 64 位 PortAudio，未包含 ASIO 版。

将绿色包解压到独立可写目录，保留 .venv、src 和启动器的相对位置，双击 Freefall.exe。启动器无需终端，使用压缩包自带的 64 位 Windows Python 运行时。源码包不含运行时。

本机已设共享网关时可沿用原设置。新电脑请先到设置中心选择独立网关，填写可信的 HTTPS API 地址和专用密钥，再核对四个模型名称。独立密钥使用当前 Windows 账户加密保护，换网关需重新提供。压缩包不包含个人配置、网关密钥、操作历史、路线记录或屏幕截图。新配置默认由用户确认敏感操作。不要用默认配置覆盖正在使用的本地配置。

LIVE 允许真实桌面操作。请先使用预演模式熟悉程序，运行中连按两次 Esc 紧急停止。程序需要屏幕捕获权限，按住说话还需麦克风权限。任务文字、截图和语音会发送至所选网关。请留意敏感信息。

启动参数 --tray 用于最小化启动。--check 只检查运行环境与应用模块，不打开应用窗口。--demo 使用模拟画面和固定虚构结果，适合先体验提交、暂停、结果与历史功能，不访问模型或真实桌面。Windows 可用“发送到 → 桌面快捷方式”创建本地入口。启动器未进行代码签名。

## 按功能学习

点击主窗口右上角的 **教程目录** 或按 **F1**，可从 12 个功能专题中任选一项学习。引导卡会指向对应控件，悬浮条和结果卡片使用模拟示例。操作类教程为只读，配置 API 时可在高亮区域填写信息。

### 使用自己的 URL 和 Key

在正常启动的程序内，打开 **设置中心 → 配置 API → 使用独立网关**。填写服务商给出的 HTTPS 基础地址，例如 `https://api.example.com/v1`，无需添加 `/chat/completions`。粘贴原始密钥，省略 `Bearer`，核对四个模型 ID 后点击 **保存设置**。独立网关无需 `model_info.txt`。换地址时请重新填写密钥，同一地址留空可以沿用已保存的值。

保存只做本地校验。请使用无敏感信息的窗口，选择 **预演** 测试连接。演示模式不连接网关。

## 首次使用与语言选择

工作台会用五步聚光灯引导介绍任务输入、执行模式、悬浮条、历史记录和设置。使用左右方向键、Enter 或按钮翻页，Esc 跳过。完成或跳过后会记住选择。关闭窗口会中断引导，下次启动仍可查看。使用 `--tray` 启动时，打开工作台才会出现引导。

在引导顶部或 **设置中心 → 界面语言** 选择语言。支持简体中文、繁體中文、English、日本語、한국어、Français、Deutsch、Español、Русский。在设置中心点击 **重看使用引导** 可再次打开。演示与正常模式各自保存选择。

切换界面语言无需联网，不会发送或改写任务草稿、配置或历史回答。新任务将使用所选语言作为回复和语音识别偏好，第三方模型支持程度可能不同。

### 桌面操作

- 点击悬浮条右侧的菜单打开主窗口，关闭主窗口会留在托盘。右键托盘可完全退出。
- Enter 提交任务，Shift + Enter 换行，Ctrl + Alt + Space 显示或隐藏输入条，按住 Ctrl + Alt + V 开始语音转写。
- Ctrl + Alt + P 暂停或继续。用户接管会保持暂停，继续前重新获取画面。点击展开按钮可补充指令、更改目标或加入队列。连按两次 Esc 停止。
- Ctrl + Alt + H 打开历史记录。双击记录查看结果、用量和执行时间线。队列遇到错误时暂停。重启后不会自动恢复执行。
- 桌面历史和证据位于 .scratch\desktop，默认保留 30 天。结果截图仅在核验通过、未检测到敏感提示并且能够定位唯一结果区域时保存。可在设置中心关闭。历史与截图可能包含业务数据，请保管好程序目录。

## 源码安装与再打包

从仓库运行时请先将 packaging/desktop/freefall-windows.default.toml 复制为根目录的 freefall-windows.toml，仅在文件不存在时操作。源码包已经附带默认配置。

在解压后的项目根目录中用 64 位 Windows Python 3.12 建立工作环境。

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[voice]' -r .\src\freefall\desktop\requirements.txt
~~~

打包时使用项目自己的 Python 环境和当前安装的依赖，不需要联网。--rebuild 仅在需要重新构建启动器时使用，依赖 Windows .NET Framework 4 C# 编译器。默认输出到 dist，已有同名文件时可使用 --output 指定新文件名。绿色包构建后还会在含空格的临时路径中解压并离屏验证。

~~~powershell
.\.venv\Scripts\python.exe -I -B -X utf8 .\packaging\desktop\package.py --rebuild --source
.\.venv\Scripts\python.exe -I -B -X utf8 .\packaging\desktop\package.py --portable
~~~
