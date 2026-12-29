# Freefall Windows 桌面版

这个 Windows 桌面助手支持用中文或语音提交任务，在悬浮条中查看进度，并在历史记录里查看结果和资源消耗。它基于 [Freefall](https://github.com/walidboulanouar/freefall/tree/67d375713405aab12cea4bc5eadab121d822af71) 开发，采用 [MIT 许可](LICENSE)。Windows 桌面版独立维护，版本号与上游核心分开。

![中文任务工作台，使用模拟数据](docs/workbench.png)

## 按功能学习

点击主窗口右上角的 **教程目录** 或按 **F1**，可从 12 个功能专题中任选一项学习。引导卡会指向对应控件，悬浮条和结果卡片使用模拟示例。操作类教程为只读，配置 API 时可在高亮区域填写信息。

### 使用自己的 URL 和 Key

在正常启动的程序内，打开 **设置中心 → 配置 API → 使用独立网关**。填写服务商给出的 HTTPS 基础地址，例如 `https://api.example.com/v1`，无需添加 `/chat/completions`。粘贴原始密钥，省略 `Bearer`，核对四个模型 ID 后点击 **保存设置**。独立网关无需 `model_info.txt`。换地址时请重新填写密钥，同一地址留空可以沿用已保存的值。

保存只做本地校验。请使用无敏感信息的窗口，选择 **预演** 测试连接。演示模式不连接网关。

[查看完整操作说明和故障排查](docs/tutorials.md)

## 首次使用与语言选择

工作台会用五步聚光灯引导介绍任务输入、执行模式、悬浮条、历史记录和设置。使用左右方向键、Enter 或按钮翻页，Esc 跳过。完成或跳过后会记住选择。关闭窗口会中断引导，下次启动仍可查看。使用 `--tray` 启动时，打开工作台才会出现引导。

在引导顶部或 **设置中心 → 界面语言** 选择语言。支持简体中文、繁體中文、English、日本語、한국어、Français、Deutsch、Español、Русский。在设置中心点击 **重看使用引导** 可再次打开。演示与正常模式各自保存选择。

切换界面语言无需联网，不会发送或改写任务草稿、配置或历史回答。新任务将使用所选语言作为回复和语音识别偏好，第三方模型支持程度可能不同。

## 下载 Windows 版

从 [GitHub Releases](https://github.com/YuweiSu529/freefall-windows/releases) 选择预发布版的 **Freefall-Windows-x64.zip**。下载同一版本的 SHA256SUMS 并[核对校验值](docs/release.md#核验下载)。解压到可写目录，在该目录运行 PowerShell 命令 `.\Freefall.exe --demo` 体验演示，或双击 Freefall.exe 进入正常模式。启动器尚未签名。

系统需安装 [Microsoft Visual C++ x64 运行库](https://aka.ms/vc14/vc_redist.x64.exe)。第三方组件和对应源码见[许可说明](packaging/desktop/licenses/README.md)。

## 从源码体验演示模式

在 Windows x64 上安装 64 位 Python 3.12，在项目根目录打开 PowerShell，依次运行以下命令。演示模式使用模拟数据，可以体验提交、暂停、排队和查看结果，无需密钥，也不会操作真实桌面。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[voice,dev]' -r .\src\freefall\desktop\requirements.txt
if (-not (Test-Path -LiteralPath .\freefall-windows.toml)) {
    Copy-Item -LiteralPath .\packaging\desktop\freefall-windows.default.toml -Destination .\freefall-windows.toml
}
.\.venv\Scripts\python.exe -I -B -X utf8 -m freefall.desktop.app --demo
```

## 连接模型

关闭演示版后，用以下命令启动桌面版。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 -m freefall.desktop.app
```

在设置中心选择独立网关，填写可信的 HTTPS 地址与专用密钥，并核对规划、风险判断、视觉定位和语音识别模型。模板中的模型名仅供示例。共享网关模式可读取当前用户目录下的 `%USERPROFILE%\.freefall\model_info.txt`。

**LIVE 会操作真实桌面。** 请先选预演模式。连接模型后，任务文本、屏幕内容和语音可能发送至所选服务商。连按两次 Esc 可紧急停止。个人配置、网关密钥、历史记录、截图和生成文件应保留在本机。

## 开发与验证

- 运行 `.\.venv\Scripts\python.exe -m pytest tests` 执行随源码提供的测试。
- [导航与稳定性验证](benchmarks/navigation/README.md) 涵盖滚动、多级菜单、失败恢复和状态记忆等场景。
- [桌面操作与打包说明](packaging/desktop/README.md) 包含快捷键与打包方法。首次构建请用以下命令生成启动器和源码包，需要 .NET Framework 4 C# 编译器。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 .\packaging\desktop\package.py --rebuild --source
```

## 维护与发布

- [本地同步与脱敏](docs/sync.md) 说明如何从另一份开发目录安全同步已审阅的文件。
- [测试、构建与发布](docs/release.md) 介绍 GitHub Actions 自动检查、生成绿色包和发布 Beta 版本的流程。
- 此仓库包含 Windows Python 桌面端和相关测试，未附带原项目的 macOS 应用或独立 Windows CLI 客户端。桌面版请通过此仓库的 Releases 获取更新。
