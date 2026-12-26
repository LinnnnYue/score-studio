# 曲谱工坊 0.3.18 组件说明

- Windows x64 包在 python_dist 目录中随附 Microsoft Visual C++ 运行库，来自 Visual Studio 的 x64 CRT 可再分发目录，按 Microsoft 再分发许可提供。
- Python 3.13 的许可见 python_dist/LICENSE.txt。图像与文字处理使用 Pillow、NumPy、PyMuPDF、RapidOCR、ddddocr、ONNX Runtime、OpenCV 等，随包保留各发行包提供的许可文件与版本信息，位于 python_dist/Lib/site-packages。
- PyMuPDF 由 Artifex 提供，按 AGPL 或商业许可分发。参阅 pymupdf 对应 dist-info 中的 COPYING 和 [上游源码](https://github.com/pymupdf/PyMuPDF/tree/1.28.2)。
- Node.js 22.22.2 的许可见 ccmz-engine/LICENSE.txt。网页辅助使用 Puppeteer Core 25.8.0（Apache-2.0），依赖清单见该目录的 package-lock.json，各组件许可随 node_modules 保留。
- 桌面界面基于 Tauri 2（MIT 或 Apache-2.0），使用系统 WebView2。Edge 和 MuseScore 4 单独安装。本版不附第三方网页排版工具及配套字体。
- [本版源码、构建脚本和依赖锁文件](https://github.com/LinnnnYue/score-studio/tree/v0.3.18)。各组件遵循各自许可。请仅处理获授权的内容。
