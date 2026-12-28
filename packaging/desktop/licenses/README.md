# 第三方组件和对应源代码

本项目自己的代码使用仓库根目录中的 [MIT 许可证](../../../LICENSE)。Windows 绿色包采用动态链接的 Qt 库，并包含 Python 运行时和多个第三方软件包。这些组件各自的版权和许可条款继续适用。此目录也会随源码包提供，以便用户自行构建。以下组件说明按实际包内所含文件适用。

## Qt 与 Qt for Python 6.8.3

Copyright (C) The Qt Company Ltd. and other contributors.

本应用使用 Qt 6.8.3、PySide6 Essentials 6.8.3 和 Shiboken6 6.8.3 的开源版本，适用 GNU Lesser General Public License version 3。请阅读 [LGPLv3](LGPL-3.0-only.txt) 和所引用的 [GPLv3](GPL-3.0-only.txt)。包中的 `LicenseRef-Qt-Commercial.txt` 由上游 Python wheel 随附，供商用许可证持有人查阅。

### 获取对应源代码

以下链接直接提供此版本所用上游库的完整源代码和构建文件，无需付费或登录。使用的库来自官方 Python wheel，没有修改库的代码。

- [Qt 6.8.3 完整源码](https://download.qt.io/archive/qt/6.8/6.8.3/single/qt-everywhere-src-6.8.3.tar.xz)
- [Qt Base 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtbase-everywhere-src-6.8.3.tar.xz) 包括 Core、Gui、Widgets、Network、OpenGL、Print Support、Test、XML、Windows 平台、样式、TLS 和基本图像插件。
- [Qt SVG 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtsvg-everywhere-src-6.8.3.tar.xz) 包括 SVG、SVG Widgets、图标及图像插件。
- [Qt Image Formats 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtimageformats-everywhere-src-6.8.3.tar.xz) 提供其他图像解码插件。
- [Qt for Python 6.8.3 源码](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz) 包括 PySide6 和 Shiboken6。Shiboken6 使用 Python 3.7.0 的部分代码，Copyright © 2001–2018 Python Software Foundation，见 [PSF 3.7.0](PSF-3.7.0.txt)。
- 可在 [Qt 归档目录](https://download.qt.io/archive/qt/6.8/6.8.3/) 和 [Qt for Python 归档目录](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/) 核对文件和校验信息。

### 替换库

可以根据 LGPLv3 修改、替换库，并为调试修改后的库而逆向工程。请先退出包括托盘在内的程序并备份安装目录。绿色包将库放在 `.venv/Lib/site-packages/PySide6/` 和 `.venv/Lib/site-packages/shiboken6/`，插件位于 `PySide6/plugins/`。可使用兼容 Windows x64、Python 3.12 和 Qt ABI 的自建版本替换相应的共享库、绑定和插件。保留目录结构后运行 `Freefall.exe --check` 和 `Freefall.exe --demo` 测试。

### Qt 内部组件

[Qt 第三方组件索引](https://doc.qt.io/qt-6.8/licenses-used-in-qt.html) 覆盖整个 Qt 系列。以下清单根据 6.8.3 标签的 `qt_attribution.json` 和相关许可文件整理，可能同时包含在特定平台、可选构建或功能中使用的组件。

- [Qt Base 第三方声明](notices-qtbase.txt)
- [Qt SVG 第三方声明](notices-qtsvg.txt)
- [Qt Image Formats 第三方声明](notices-qtimageformats.txt)
- [Unicode 的 UCD 和 CLDR 数据许可](Unicode-3.0.txt)
- [Wintab API 许可](LicenseRef-Lcs-Telegraphics.txt)
- [SHA-1 公有领域声明](LicenseRef-SHA1-Public-Domain.txt)
- [Apache Tika 媒体类型数据许可](Apache-2.0.txt)

CC0 通用条款收录在 Qt Base 清单内。各组件的原始许可文本也可以查阅 [Qt Base 6.8.3 许可目录](https://github.com/qt/qtbase/tree/v6.8.3/LICENSES)。

## Python、音频和其他依赖

- 绿色包中 Python 3.12 运行时的授权文本位于 `.venv/Scripts/LICENSE.txt`。其中包括 Python Software Foundation 和 libffi 等组件的声明。[Python 源码与版本列表](https://www.python.org/downloads/source/)
- `bundled-packages.txt` 列出绿色包中的 Python 包及版本。授权文件和元数据保留在 `.venv/Lib/site-packages/` 内对应的包或 `*.dist-info` 目录中。使用者可以在 [PyPI](https://pypi.org/) 按包名和版本查找上游发行物。
- [PortAudio 19.7.0](https://github.com/PortAudio/portaudio/tree/v19.7.0) 由 Ross Bencina 和 Phil Burk 等开发。Windows 语音输入使用随 sounddevice 提供的 PortAudio DLL，见 [PortAudio 许可](PortAudio.txt)。
- 附带的 [OpenSSL 3.0](https://github.com/openssl/openssl/tree/openssl-3.0.16) 采用 [Apache License 2.0](OpenSSL-3.0.txt)。[zlib](https://github.com/madler/zlib/tree/v1.3.1) 见 [zlib 许可](zlib-1.3.1.txt)。[SQLite](https://www.sqlite.org/copyright.html) 为公有领域软件。若发行物包含 Tcl/Tk，则参阅 [Tcl](Tcl.txt) 和 [Tk](Tk.txt)。
- Windows 系统组件由 Microsoft 提供并适用其各自的条款。如果缺少 Visual C++ 运行时，请从 [微软官方页面](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170) 获取 [x64 安装程序](https://aka.ms/vc14/vc_redist.x64.exe)。重新分发时请核对 [Microsoft 运行库分发说明](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170)。
