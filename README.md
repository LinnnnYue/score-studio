# Score Studio · 曲谱工坊

> 把散落的曲谱皈依为统一形制：**提取（多源链接 / 本地）→ 透明底转白底 → LANCZOS 缩放至 2009px 宽 → 300DPI·95 PDF → 输出至自定义目录**。开箱即用，双击即开。
>
> 外壳主题：**古典 · 巴洛克 & 教堂**，无边框高级感 Flutter 风窗口。

![应用预览](docs/preview/01-process.png)

Tauri 2 · Python 子进程管线 · 无边框窗口 · 本地优先

---

## v0.3.20 使用提示

- 升级后首次巡检会重建旧页眉缓存。巡检按文件名和已有元数据解析，使用首页较大的单行文字核对曲名。遇到页眉冲突、编配后缀或异常符号时保留原名，跳过批量改名和联网补全。扫描本身不会修改 PDF。
- 在「全部曲谱」按曲名、歌手或页数排序，排练置顶仍在最前。「最近打开」保留原有顺序。
- 相邻屏幕能完整容纳窗口时可横跨两屏。屏幕断开后，窗口在下次收到移动或缩放通知时重新检查位置。
- 简谱按声部保留跨小节的歌词行。连音组遇到不完整或混合时值时会逐音标注，建议对照原谱。

## 🎬 成果预览

> 真机截图，作者自用状态（非宣传图，含真实曲谱数据）。

| 处理台 · 皈依为统一形制 | 曲库 · 已皈依的形制墙 |
| :---: | :---: |
| ![](docs/preview/01-process.png) | ![](docs/preview/02-library.png) |

| 曲库搜索 · 「妖精」 | 曲库搜索 · 「鬼灭」 | 曲库搜索 · 「周杰伦」 |
| :---: | :---: | :---: |
| ![](docs/preview/03-library-search-fairy.png) | ![](docs/preview/04-library-search-demon.png) | ![](docs/preview/05-library-search-zhoujielun.png) |

---

## ✨ 核心功能

### I. 处理台

把本地图片或 PDF 拖进处理台。同一队列项中的页面按顺序合并，点击「新建曲谱」可另起一份。标准化会把原 PDF 页面转成图片，成品不保留原来的可选文字、链接和书签。请保留原件。

输出先在目标目录内生成并检查，再以新文件名保存。遇到同名文件会追加 (2)、(3)。损坏的合并输入会中止这一份，其他队列项分别记成功或失败。

可尝试处理有权使用的网页和图片直链。普通网页按候选图的尺寸、体积和比例筛选，页面结构或访问限制可能导致缺页。请对照来源核对页数。已知图片地址时，可用空格或换行分隔多张直链。

| 输出选择 | 所需条件与限制 |
| --- | --- |
| 小提琴单行 | 有可用旋律数据和 MuseScore 4 时排版 |
| 钢琴大谱表 | 取决于双谱表数据和 MuseScore 4 |
| 数字简谱 | 需要可用的旋律数据和 Edge，复杂声部与调拍变化需人工核对 |
| 吉他和弦谱 | MuseScore 4 排主谱，Edge 打印匹配的六弦指法表 |
| 尤克里里和弦谱 | MuseScore 4 排主谱，Edge 打印匹配的四弦指法表 |

谱种设置用于支持的酷狗来源。来源数据不足时，钢琴和简谱会停止导出。单声部双谱表按上方谱表提取旋律。指法表缺失、弦数不符或未覆盖主谱和弦时，只保留主谱并提示，和弦谱不包含 TAB。虫虫单行排版需要 MuseScore 4，本版未附第三方网页备用渲染工具及字体。

简谱按小节读取调号、拍号和时值单位。首个乐器上方谱表中的多个独立声部按时间位置分行排列，等时叠音纵向排列。每小节最多六个独立声部。跨谱表叠音、时值不一致的叠音请使用钢琴大谱表。完整且等时的连音组统一标记，多段歌词分行，临时升降号保留原谱音名的写法。不完整或混合时值连音组逐音标注，装饰音会略过。请对照原谱复核。小节内变调变拍、无法准确表示的时值或过密小节会停止排版。

### II. 曲库 · 形制墙
- **封面大小**　点「标准封面」在标准、大、紧凑三档间切换。选择保存在本机。跨屏移动后窗口按目标屏幕工作区调整，窄屏收紧侧栏。浏览时优先保留键盘焦点对应的谱卡。用方向键可在封面之间移动。
- **真实封面**：PyMuPDF 渲染 PDF 首页缩略图（按 `basename+size+mtime` 缓存）
- **组合搜索**　按 Ctrl+F 聚焦搜索框，用空格组合曲名、歌手、专辑和子目录。按 Enter 将焦点移到第一项，再按 Enter 打开。
- **排练置顶**　点击封面右上角的星标，常用谱会排到最前。切到「排练置顶」只看已标记的曲谱。
- **最近打开**　按曲库目录在本机记录最近 50 个相对路径。清空记录不会删除文件。应用内成功改名或撤销会同步更新路径。外部改名或移动文件后请刷新并重新标记。
- **点击开 PDF**：卡片点击直接调用系统默认程序打开

### III. 巡检 · 命名规范化
统一「曲名-歌手-专辑」文件名结构：
- **数字 PDF**：PyMuPDF 抽首页文字补名；扫描件：解析文件名 + 标记待人工补名
- **预览优先、绝不静默改**：先展示预览表（当前文件名 / 解析结果 / 建议新名 / 专辑 / 采纳）→ 勾选 → 二次确认 → 才真正重命名
- **联网补全专辑（可选增强）**：iTunes 取证 + 本地中文来源作品兜底（`红莲华 → 鬼灭之刃`、`前前前世 → 你的名字`），离线优雅降级，不阻塞主流程
- **专辑可手填**：双击专辑列直接输入中文名，建议新名实时重算

### IV. 无边框高级感窗口
真·无边框（16px 圆角 + 金箔细边 + 弥散阴影），巴洛克古典主题，页面切换无交界线。

---

## 🚀 快速开始

### 下载与启动

[下载 Windows x64 最新版](https://github.com/LinnnnYue/score-studio/releases/latest)。各包的大小和 SHA-256 见对应发行说明。

- 安装版 `Score-Studio_0.3.20_x64-setup.exe` 支持开始菜单与卸载，安装时可能要求管理员权限。
- 便携版 `Score-Studio-Portable_0.3.20_x64.zip` 请完整解压到新目录，再双击 `score-studio.exe`。请勿跨版本混用程序和脚本。
- 两版均内置 Python 和 Node.js。桌面界面依赖 WebView2。首次启动请选择已有目录。曲库移动后请重新选择。
- 本地整理可离线使用。部分来源需要 Edge 或 [MuseScore 4](https://musescore.org/zh-hans/download)。设置中可检查组件。自动安装需要官方校验值，校验失败时请手动安装。
- 巡检改名前请备份。当前会话可撤销最近一批成功改名，恢复文件名及曲名、歌手、专辑字段。切换目录或退出后失效，撤销不会恢复文件的逐字节副本。

### 换机与故障排查

请复制完整便携目录，或在新电脑上重新安装。旧曲库路径失效时会重新提示选择目录。先用一张本地图片验证能否生成 PDF，再到「设置 → 运行环境」检查所需组件。

- 无法打开窗口时，检查 [WebView2 Runtime x64](https://developer.microsoft.com/microsoft-edge/webview2/)。
- 处理运行时启动失败时，检查解压是否完整。两包已带应用本地的 Microsoft C++ 运行库，如果旧版报错提示缺少 DLL，请关闭旧版，直接运行 0.3.20 安装包，勿将便携包覆盖进旧目录。使用自定义 Python 时需要 Python 3.11+、PyMuPDF、Pillow 和 NumPy。
- 缺少 MuseScore 或 Edge 不影响本地图片和 PDF 整理。简谱及和弦指法表打印需要 Edge 浏览器，单独的 WebView2 Runtime 无法代替它。

在安装或解压目录中打开 PowerShell，执行 `.\score-studio.exe --diagnose | Out-String` 可在不启动界面时检查内置组件。报告列出缺少的文件、WebView2 版本和各项检查状态。顶层 `ok` 表示内置运行时与窗口基础组件可用，MuseScore 和 Edge 的状态另见 `checks`。诊断不会扫描个人曲库。网页自检会实际导入内置模块并检查启动接口。首次超过 20 秒后会再试一次，上限 60 秒。两次超时表示仍未确认，建议稍后重试。诊断结果中的 `web_probe` 提供状态码、尝试次数、耗时和建议，不含原始错误日志。

### 典型工作流
1. **处理**：把微信文章 / 弹琴吧链接或本地曲谱图片拖进处理台 → 一键生成统一形制 PDF
2. **曲库**：浏览输出目录 PDF 墙，关键词即搜即得
3. **巡检**：扫描曲谱库 → 预览建议名（含中文专辑）→ 勾选 → 二次确认 → 重命名
4. **联网补全**：批量补全中文专辑，进度实时显示

---

## 🛠️ 技术栈

- **桌面框架**：Tauri 2（Rust 后端 + WebView2）
- **PDF 管线**：Python 子进程（PyMuPDF / Pillow / numpy）
- **矢量谱排版**：MuseScore 4 CLI（无头模式，`QT_QPA_PLATFORM=offscreen`）
- **前端**：原生 JS/CSS/HTML（巴洛克古典主题）
- **窗口形态**：无边框 + 圆角裁剪（`SetWindowRgn`）+ 金箔细边

网页来源、组件下载和联网补全会使用网络。补全只查询空白专辑，可能向 iTunes 或维基百科发送曲名和歌手。手填 Cookie 只在当前桌面会话使用，限词曲网指定 HTTPS 页面。

### 从源码构建 Windows x64

使用 Python 3.11+、Node.js 22 或更新版本、Rust MSVC、Visual Studio C++ 构建工具和 WebView2。安装 Visual Studio C++ x64 可再分发组件。打包时由 vswhere 定位，也可将 `SCORE_VC_REDIST` 指向 VS 的 `VC\Redist\MSVC\版本\x64\Microsoft.VC*.CRT` 实际目录。在新检出目录执行以下 PowerShell 命令。准备网页组件时从 [Node.js 官方发布目录](https://nodejs.org/dist/v22.22.2/) 获取对应版本，核对官方 SHA-256 后将 win-x64/node.exe 放入 src-tauri/resources/ccmz-engine/。

```powershell
npm ci
npm ci --prefix src-tauri/resources/ccmz-engine
py -3 -X utf8 _build_python_dist.py
.\python_dist\python.exe -X utf8 -c "import os,sys,unittest; sys.path.insert(0,os.getcwd()); unittest.main(module=None,argv=['test','discover','-s','tests'])"
node tests/ui.mjs
py -3 -X utf8 prepare_release.py
cargo check --manifest-path src-tauri/Cargo.toml --locked
npm run tauri -- build --bundles nsis
py -3 -X utf8 make_portable.py
```

安装 MuseScore 4 和 Edge 后，在 PowerShell 设置 `$env:SCORE_RENDER_TESTS='1'` 再运行 `npm test`，可用离线样本实际生成并检查五种 PDF。未设置时跳过五项真实排版测试。运行 `npm run build` 后用 `node tests/library_scale.cjs` 验证五档浏览器显示比例、三档封面和六次连续切换时的焦点位置。安装版构建完全结束后再生成便携包，避免带入安装器标记。用 7-Zip 将安装版解包至空目录，启动前运行 `py -3 tests/check_bundle.py <便携包路径> <安装版解包目录>` 核对程序和运行时。再用 `py -3 tests/check_relocation.py <解压后的应用目录>` 分别验证安装版与便携版在受限 PATH 下能否用中文路径重复导出。

打包脚本会检查运行环境并整理资源。安装包输出到 src-tauri/target/release/bundle/nsis，便携包输出到仓库根目录。已有 python_dist 或同名便携包时，先自行备份。参见[第三方组件说明](docs/THIRD_PARTY.md)。

---

### Windows 安装验收

在没有系统级 Visual C++ 运行库的干净 Windows 10/11 x64 测试虚拟机中，以管理员身份运行以下脚本。离线系统缺少 WebView2 时请先安装微软官方运行时。不要从真实电脑移除系统组件来制造测试条件。

将已校验的两个安装包放入虚拟机的 C 盘 QA 文件夹。第一步必须实际复现旧版 PDF 模块的 DLL 加载失败。保留同一台虚拟机和用户账户，第二步直接升级，检查安装目录、应用本地运行库、同名导出及旧 PDF 哈希。

```powershell
.\tests\direct_upgrade.ps1 -IsolatedGuest -PhaseName Baseline -SetupExe C:\QA\Score-Studio_0.3.17_x64-setup.exe
.\tests\direct_upgrade.ps1 -IsolatedGuest -PhaseName Upgrade -SetupExe C:\QA\Score-Studio_0.3.19_x64-setup.exe
```

脚本依赖同目录的 `test_install_upgrade.ps1` 中的通用验收函数。单独运行旧脚本时仍按 0.3.18 版本检查。

## ⚙️ 处理参数（默认值）

| 项 | 值 |
|---|---|
| 目标宽度 | 2009 px |
| 缩放算法 | LANCZOS |
| 输出分辨率 | 300 DPI |
| PDF 质量 | 95 |
| 透明底→白底 | 开 |
| 文件名规则 | 曲名-歌手-专辑 |

---

## 💖 支持作者

> 曲谱工坊为非商业个人项目，作者长期维护与迭代。如果您觉得它对您有帮助，欢迎打赏支持继续开发。

**微信收款**（扫码支持作者）：

![微信收款码](docs/preview/tip_victorian.png)

**爱发电**（持续支持）：[小凛酱丷 的爱发电主页](https://afdian.com/a/LinnYue)

---

## 📄 关于

- 完整使用预览：见 [docs/SUPPORT.md](docs/SUPPORT.md)
- 作者：**小凛酱丷**
- 反馈与建议：欢迎在仓库提交 [Issue](https://github.com/LinnnnYue/score-studio/issues)
