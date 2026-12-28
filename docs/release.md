# Windows 测试、打包与 Beta 发布

[Windows build and beta release](../.github/workflows/windows.yml) 在 GitHub 托管的 Windows x64 环境运行。它使用 Python 3.12、项目内的虚拟环境和 .NET Framework 4 编译器。测试使用模拟任务与 Qt 离屏模式，无需个人配置、网关密钥或真实桌面操作。

| 触发方式 | 执行内容 |
| --- | --- |
| Pull Request | 审查源码，安装并检查依赖，执行测试，构建、解压验证并审查两个压缩包 |
| 推送到 `main` | 完成上述检查并保留 7 天的构建产物 |
| 在 Actions 页面手动运行 | 测试和打包，可下载产物，不会发布 |
| 推送指向 `main` 最新提交的新 Beta 标签 | 上述检查通过后，在独立任务中重新核对标签、分支和校验和，创建 GitHub 预发布版本 |

## 发布前检查

1. 在干净的开发副本中核对 `git remote -v` 和 `git status`。检查拟公开的提交记录、个人信息、第三方许可及默认的操作确认设置。
2. 在 `docs/releases/<标签名>.md` 编写版本说明。例如 `docs/releases/v0.1.0-beta.md`。没有对应说明时使用 GitHub 自动生成的发布说明。
3. 合并到 `main` 后等待 Actions 通过。下载产物并在独立可写目录中解压，先运行 `.\Freefall.exe --demo`。手动验证需要真实桌面的功能，例如麦克风、热键、窗口焦点变化及紧急停止。
4. 为 `main` 和 `v*` 标签配置仓库规则，限制创建、修改或删除发布标签的权限。正常测试只读仓库，发布任务单独申请 `contents: write`。无需另存个人令牌。

## 推送新标签

确认工作目录干净、当前提交就是远端 `main`，再将示例版本改为本次尚未使用的版本号。标签支持 `vX.Y.Z-beta` 和 `vX.Y.Z-beta.N`。

```powershell
$tag = 'v0.1.0-beta.1'
git fetch origin main --tags
if ($LASTEXITCODE -ne 0) { throw '无法获取远程分支与标签' }
if ((git status --porcelain) -or (git rev-parse HEAD) -ne (git rev-parse origin/main)) {
    throw '请先核对本地改动并将当前提交对齐到 origin/main'
}
git tag $tag
if ($LASTEXITCODE -ne 0) { throw '创建标签失败' }
git push origin "refs/tags/$tag"
```

发布任务只读取同一工作流生成的指定产物，不检出或运行项目代码。发现标签被移动、`main` 已前进或校验和不符时，发布会停止。现有发布不会被覆盖。临时故障可在原提交仍满足检查时重跑工作流。修改源码后应使用新标签。

## 核验下载

- `Freefall-Windows-x64.zip` 含 Windows 运行时和启动器。
- `Freefall-Source.zip` 含桌面应用源码、启动器和打包工具。开发及完整测试请使用仓库中的代码。
- `SHA256SUMS` 记录上述文件的 SHA-256 值。

将三个文件放在同一目录，用以下命令计算校验值并与清单对照。

```powershell
Get-Content -LiteralPath .\SHA256SUMS
Get-FileHash -Algorithm SHA256 -LiteralPath .\Freefall-Windows-x64.zip, .\Freefall-Source.zip
```

校验和用于核对文件内容。启动器尚未签名，请从可信的发布页面下载。
