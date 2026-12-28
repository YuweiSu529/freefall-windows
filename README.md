# Freefall Windows 桌面版

这个 Windows 桌面助手支持用中文或语音提交任务，在悬浮条中查看进度，并在历史记录里查看结果和资源消耗。它基于 [Freefall](https://github.com/walidboulanouar/freefall/tree/67d375713405aab12cea4bc5eadab121d822af71) 开发，采用 [MIT 许可](LICENSE)。此仓库是独立维护的 Windows 源码快照。

![中文任务工作台，使用模拟数据](docs/workbench.png)

## 先体验演示模式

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

此快照包含 Python 桌面端和相关测试，未附带原项目的 macOS 应用、独立 Windows CLI 客户端或发布流水线。上游的版本检查不代表这个桌面版本的更新。
