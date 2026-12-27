#!/usr/bin/env python3
"""验收便携 zip 与安装包解包目录的一致性（仅标准库，Python 3.11+）。

用法:
    py -3 tests/check_bundle.py <便携zip路径> <安装包解包目录>

退出码 0 表示通过，非 0 表示存在缺项、越界、重复或内容差异。
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPTS = ("sheet_pipeline.py", "library_ops.py", "chord_diagram.py", "jianpu_render.py")
THIRD_PARTY = "THIRD_PARTY.md"
EXE = "score-studio.exe"
TREES = ("python_dist/", "ccmz-engine/")
COMMON_TOP = (*SCRIPTS, THIRD_PARTY, EXE)
REQUIRED = (
    *COMMON_TOP,
    "python_dist/python.exe",
    "python_dist/msvcp140.dll",
    "python_dist/msvcp140_1.dll",
    "python_dist/vcruntime140.dll",
    "python_dist/vcruntime140_1.dll",
    "ccmz-engine/node.exe",
    "ccmz-engine/node_modules/puppeteer-core/package.json",
    "ccmz-engine/LICENSE.txt",
)
PORTABLE_ONLY = frozenset({"README.txt"})
TEXT_FILES = frozenset((*SCRIPTS, THIRD_PARTY))
FORBIDDEN_DIR = "ccmz-engine/dist"
FORBIDDEN_NAME = "__pycache__"
BUNDLE_UNK = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
BUNDLE_NSS = b"__TAURI_BUNDLE_TYPE_VAR_NSS"
INSTALLER_IGNORED_DIR = "$pluginsdir"
INSTALLER_IGNORED_FILES = frozenset({"uninstall.exe"})
CHUNK = 1 << 20

PORTABLE = "便携包"
INSTALLER = "安装包"
DRIVE = re.compile(r"^[A-Za-z]:")
USAGE = "用法: py -3 tests/check_bundle.py <便携zip路径> <安装包解包目录>"


class BundleError(Exception):
    """包结构不合法（越界、重复、无法读取等），无法继续比对。"""


def _normalize_key(raw: str) -> str:
    text = raw.replace("\\", "/")
    parts = text.split("/")
    if "\x00" in text or text.startswith("/") or DRIVE.match(text) or ".." in parts:
        raise BundleError(f"{PORTABLE}路径越界: {raw!r}")
    return "/".join(part for part in parts if part not in ("", "."))


def _normalize_newlines(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _same_stream(left, right) -> bool:
    """逐块比较两个字节流，不假设两侧分块边界一致。"""
    left_iter, right_iter = iter(left), iter(right)
    a = b = b""
    while True:
        if not a:
            a = next(left_iter, b"")
        if not b:
            b = next(right_iter, b"")
        if not a or not b:
            return a == b
        size = min(len(a), len(b))
        if a[:size] != b[:size]:
            return False
        a, b = a[size:], b[size:]


class Portable:
    """便携 zip 的只读视图：条目名清单 + 按需读取。"""

    def __init__(self, archive: zipfile.ZipFile):
        self._archive = archive
        self._infos: dict[str, zipfile.ZipInfo] = {}
        self.names: set[str] = set()
        self.files: set[str] = set()
        seen: set[str] = set()
        for info in archive.infolist():
            key = _normalize_key(info.filename)
            if not key:
                if info.is_dir():
                    continue
                raise BundleError(f"{PORTABLE}存在空路径条目: {info.filename!r}")
            if key.casefold() in seen:
                raise BundleError(f"{PORTABLE}存在重复条目: {key}")
            seen.add(key.casefold())
            self.names.add(key)
            if not info.is_dir():
                self._infos[key] = info
                self.files.add(key)

    def read(self, key: str) -> bytes:
        return self._archive.read(self._infos[key])

    def chunks(self, key: str):
        with self._archive.open(self._infos[key]) as handle:
            while chunk := handle.read(CHUNK):
                yield chunk


class Installer:
    """安装包解包目录的只读视图：文件名清单 + 按需读取。"""

    def __init__(self, directory: Path):
        self._root = directory
        self.names: set[str] = set()
        self.files: set[str] = set()
        for path in sorted(directory.rglob("*")):
            rel = path.relative_to(directory).as_posix()
            parts = rel.split("/")
            if parts[0].casefold() == INSTALLER_IGNORED_DIR:
                continue
            if path.is_file():
                if len(parts) == 1 and parts[0].casefold() in INSTALLER_IGNORED_FILES:
                    continue
                self.files.add(rel)
            self.names.add(rel)

    def read(self, key: str) -> bytes:
        return (self._root / key).read_bytes()

    def chunks(self, key: str):
        with open(self._root / key, "rb") as handle:
            while chunk := handle.read(CHUNK):
                yield chunk


def validate(label: str, view) -> list[str]:
    problems: list[str] = []
    for key in sorted(view.names):
        if any(part.casefold() == FORBIDDEN_NAME for part in key.split("/")):
            problems.append(f"{label}禁止包含 {FORBIDDEN_NAME}: {key}")
        if key == FORBIDDEN_DIR or key.startswith(FORBIDDEN_DIR + "/"):
            problems.append(f"{label}禁止包含 {FORBIDDEN_DIR}: {key}")
    for key in sorted(view.files):
        if key.startswith(TREES) or key in COMMON_TOP:
            continue
        if label == PORTABLE and key in PORTABLE_ONLY:
            continue
        problems.append(f"{label}存在意外文件: {key}")
    for key in REQUIRED:
        if key not in view.files:
            problems.append(f"{label}缺少必需文件: {key}")
    return problems


def compare(portable: Portable, installer: Installer) -> list[str]:
    problems: list[str] = []
    for key in sorted(portable.files ^ installer.files):
        if key in PORTABLE_ONLY or key in REQUIRED:
            continue
        if key in portable.files:
            problems.append(f"{INSTALLER}缺少: {key}")
        else:
            problems.append(f"{PORTABLE}缺少: {key}")
    for key in sorted(portable.files & installer.files):
        if key == EXE:
            continue
        if key in TEXT_FILES:
            same = _normalize_newlines(portable.read(key)) == _normalize_newlines(installer.read(key))
        else:
            same = _same_stream(portable.chunks(key), installer.chunks(key))
        if not same:
            problems.append(f"内容不一致: {key}")
    return problems


def check_exe(portable: Portable, installer: Installer) -> list[str]:
    if EXE not in portable.files or EXE not in installer.files:
        return []
    left, right = portable.read(EXE), installer.read(EXE)
    problems: list[str] = []
    # Tauri also embeds an NSS comparison constant in both executables.
    # Only one placeholder may be patched, with all other bytes unchanged.
    if left.count(BUNDLE_UNK) != 1:
        problems.append(f"{PORTABLE} {EXE} 必须恰好包含一个 {BUNDLE_UNK.decode()}")
    if right != left.replace(BUNDLE_UNK, BUNDLE_NSS):
        problems.append(f"{EXE} 除 UNK 替换为 NSS 外存在其他差异")
    return problems


def check_sources(portable: Portable, installer: Installer) -> list[str]:
    problems: list[str] = []
    for key in SCRIPTS:
        source = ROOT / key
        if not source.is_file():
            problems.append(f"项目根目录缺少源码: {key}")
            continue
        expected = _normalize_newlines(source.read_bytes())
        for label, view in ((PORTABLE, portable), (INSTALLER, installer)):
            if key in view.files and _normalize_newlines(view.read(key)) != expected:
                problems.append(f"{label} {key} 与项目根目录源码不一致")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(USAGE, file=sys.stderr)
        return 2
    zip_path, install_dir = Path(argv[1]), Path(argv[2])
    try:
        if not zip_path.is_file():
            raise BundleError(f"便携 zip 不存在: {zip_path}")
        if not install_dir.is_dir():
            raise BundleError(f"安装包解包目录不存在: {install_dir}")
        with zipfile.ZipFile(zip_path) as archive:
            portable, installer = Portable(archive), Installer(install_dir)
            problems = validate(PORTABLE, portable)
            problems += validate(INSTALLER, installer)
            problems += compare(portable, installer)
            problems += check_exe(portable, installer)
            problems += check_sources(portable, installer)
    except (BundleError, zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
        print(f"[FAIL] {exc}")
        return 1

    if problems:
        for item in problems:
            print(f"[FAIL] {item}")
        print(f"验收未通过：{len(problems)} 项问题")
        return 1
    print(f"[OK] 验收通过：便携包 {len(portable.files)} 个文件，安装包 {len(installer.files)} 个文件")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv))
