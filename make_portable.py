"""组装「解压即用」便携版 Score Studio（免中间目录，流式直写 zip）。

产物：项目根目录下的 Score-Studio-Portable_x64.zip
内容：score-studio.exe + python_dist/（内嵌 Python）+ ccmz-engine/（虫虫渲染引擎）
      + sheet_pipeline.py + library_ops.py + README.txt

设计要点：
- 便携布局必须与 src-tauri/src/main.rs 的 resolve_python/resolve_pipeline 对齐：
  exe 同级目录下需存在 python_dist/python.exe 与 sheet_pipeline.py。
- 不落中间目录（避免大体积临时副本），直接 zipfile 流式打包。
- 该脚本不依赖 Tauri 构建产物之外的任何外部工具，纯标准库实现。
"""

import os
import sys
import json
from prepare_release import prepare
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
EXE = os.path.join(ROOT, "src-tauri", "target", "release", "score-studio.exe")
PY_DIST = os.path.join(ROOT, "src-tauri", "target", "py-runtime")
SCRIPT = os.path.join(ROOT, "sheet_pipeline.py")
LIB_OPS = os.path.join(ROOT, "library_ops.py")
CCMZ_ENGINE = os.path.join(ROOT, "src-tauri", "target", "web-runtime")
with open(os.path.join(ROOT, "package.json"), encoding="utf8") as manifest:
    VERSION = json.load(manifest)["version"]
ZIP_NAME = os.path.join(ROOT, f"Score-Studio-Portable_{VERSION}_x64.zip")


def fail(msg):
    print(f"[ERROR] {msg}")
    sys.exit(1)


def _skip_rel(rel):
    """zip 内跳过缓存与 git 元数据（pycache 是运行期产物，不需要分发）。"""
    parts = rel.replace("\\", "/").split("/")
    return any(p in ("__pycache__", ".git") for p in parts)


def _add_tree(z, src, prefix):
    n = 0
    for base, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for name in files:
            full = os.path.join(base, name)
            rel = os.path.relpath(full, src)
            z.write(full, os.path.join(prefix, rel))
            n += 1
    return n


def main():
    if not os.path.isfile(EXE):
        fail(f"未找到 release 产物：{EXE}\n请先运行 `npx tauri build` 完成编译。")
    with open(EXE, "rb") as binary:
        if b"__TAURI_BUNDLE_TYPE_VAR_UNK" not in binary.read():
            fail("主程序包含安装器标记或版本不兼容，请等 Tauri 构建结束后再打包。")
    if os.path.exists(ZIP_NAME):
        fail("目标文件已存在，请先将旧版移出输出目录。")
    prepare()
    readme = (
        f"曲谱工坊 {VERSION} · Windows x64 便携版\n"
        "完整解压到新目录，再运行 score-studio.exe。请保留全部子目录。\n"
        "内置 Python 和 Node.js，界面需要 WebView2。首次启动请选择已有曲库目录。\n"
        "本地图片和 PDF 可离线处理。部分网页和简谱功能需要 Edge，五线谱和和弦谱排版需要 MuseScore 4。\n"
        "若界面无法启动，请安装或修复 WebView2 Runtime x64 和 Microsoft Visual C++ 2015–2022 x64 运行库。\n"
        "请仅处理有权使用的素材，批量改名前请备份曲库。组件说明见 THIRD_PARTY.md。\n"
    )

    print("[1/5] 流式打包 score-studio.exe ...")
    with zipfile.ZipFile(ZIP_NAME, "x", zipfile.ZIP_DEFLATED) as z:
        z.write(EXE, "score-studio.exe")
        n_py = _add_tree(z, PY_DIST, "python_dist")
        print(f"[2/5] python_dist/ 已入包（{n_py} 文件）...")
        z.write(SCRIPT, "sheet_pipeline.py")
        for extra in ("jianpu_render.py", "chord_diagram.py", "library_ops.py"):
            z.write(os.path.join(ROOT, extra), extra)
        z.write(os.path.join(ROOT, "docs", "THIRD_PARTY.md"), "THIRD_PARTY.md")
        n_en = _add_tree(z, CCMZ_ENGINE, "ccmz-engine")
        print(f"[3/5] 网页辅助组件已入包（{n_en} 文件）...")
        z.writestr("README.txt", readme)

    size_mb = os.path.getsize(ZIP_NAME) / (1024 * 1024)
    print(f"[OK] 便携包已生成：{ZIP_NAME}  ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()