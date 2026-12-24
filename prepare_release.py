"""Validate dependencies and assemble the same runtime trees for NSIS and ZIP."""
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TAURI = ROOT / "src-tauri"
ENGINE = TAURI / "resources/ccmz-engine"


def prepare():
    python = ROOT / "python_dist"
    for file in ("sheet_pipeline.py", "library_ops.py", "jianpu_render.py", "chord_diagram.py",
                 "docs/THIRD_PARTY.md", "python_dist/LICENSE.txt"):
        if not (ROOT / file).is_file():
            raise FileNotFoundError(file)
    subprocess.run([python / "python.exe", "-B", "-c",
                    "import fitz, PIL, numpy, ddddocr, rapidocr_onnxruntime"], check=True)
    version = subprocess.check_output([ENGINE / "node.exe", "-v"], text=True).strip()
    if version != "v22.22.2":
        raise ValueError("需要 Node.js v22.22.2 x64 及其对应的许可证")
    packages = json.loads((ENGINE / "package-lock.json").read_text(encoding="utf8"))["packages"]
    for name, info in packages.items():
        if name and not info.get("optional"):
            pkg = json.loads((ENGINE / name / "package.json").read_text(encoding="utf8"))
            if pkg["version"] != info["version"]:
                raise ValueError(name)
    web = TAURI / "target/web-runtime"
    py = TAURI / "target/py-runtime"
    for tree in (web, py):
        if tree.exists():
            if tree.resolve().parent != TAURI / "target":
                raise ValueError(tree)
            shutil.rmtree(tree)
    web.mkdir(parents=True)
    for name in ("node.exe", "ccmz2pdf.mjs", "ktvc8_fetch.mjs", "package.json", "package-lock.json"):
        shutil.copy2(ENGINE / name, web)
    shutil.copy2(ROOT / "docs/NODE-LICENSE.txt", web / "LICENSE.txt")
    shutil.copytree(ENGINE / "node_modules", web / "node_modules", ignore=shutil.ignore_patterns(".bin"))
    shutil.copytree(python, py, ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", "*.log", "Scripts", "pip", "pip-*.dist-info",
        "sheet_pipeline.py", "library_ops.py", "chord_diagram.py", "jianpu_render.py"))
    subprocess.run([py / "python.exe", "-B", "-c",
                    "import fitz, PIL, numpy, ddddocr, rapidocr_onnxruntime"], check=True)
    subprocess.run([web / "node.exe", "-e", "require('puppeteer-core')"], cwd=web, check=True)


if __name__ == "__main__":
    prepare()
