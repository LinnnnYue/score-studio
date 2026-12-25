#!/usr/bin/env python3
"""曲谱工坊换机验收：仅标准库，针对已解压的 Windows 应用目录。"""
import hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

CLEAR = ("SCORE_", "PYTHON", "NODE_", "QT", "VIRTUAL_ENV", "CONDA", "PYENV", "PYVENV", "__PYVENV", "PIPENV", "POETRY", "_CE_", "UV_")
USAGE = "用法: py -3 tests/check_relocation.py <解压后的 Windows 应用目录>"
NAME = "换机验收 曲谱"


class CheckError(Exception):
    pass


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(CLEAR)}
    env["PATH"] = os.path.join(env.get("SystemRoot") or env.get("WINDIR") or r"C:\Windows", "System32")
    return env


def run(args, cwd, timeout, env, label):
    try:
        proc = subprocess.run([str(a) for a in args], cwd=str(cwd), env=env,
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    except subprocess.TimeoutExpired as exc:
        raise CheckError(f"{label} 超时（{timeout}s）") from exc
    except OSError as exc:
        raise CheckError(f"{label} 无法启动: {exc}") from exc
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:]) or "无输出"
        raise CheckError(f"{label} 退出码 {proc.returncode}: {tail}")
    return proc


def parse_result(proc, outdir, label):
    lines = [l for l in (proc.stdout or "").splitlines() if l.startswith("SCORE_RESULT=")]
    if not lines: raise CheckError(f"{label} 未输出 SCORE_RESULT=")
    try:
        raw = json.loads(lines[-1][len("SCORE_RESULT="):]).get("path")
        path = Path(raw).resolve(strict=True)
    except (ValueError, AttributeError, TypeError, OSError) as exc:
        raise CheckError(f"{label} 的 SCORE_RESULT 无效: {lines[-1][:200]}") from exc
    if not isinstance(raw, str) or not raw or path.parent != outdir.resolve() or path.suffix.lower() != ".pdf" or not path.is_file():
        raise CheckError(f"{label} 输出路径不在指定目录或不是 PDF: {raw}")
    return path


def pdf_pages(py, pdf, cwd, env, label):
    code = "import sys, fitz; d=fitz.open(sys.argv[1]); n=d.page_count; d.close(); print(n)"
    proc = run([py, "-B", "-X", "utf8", "-c", code, pdf], cwd, 60, env, label)
    out = (proc.stdout or "").strip().splitlines()
    if not out or not out[-1].isdigit() or int(out[-1]) < 1:
        raise CheckError(f"{label} 未返回可读页数: {(proc.stdout or '')[:200]}")
    return int(out[-1])


def doctor(py, script, cwd, env):
    proc = run([py, "-B", "-X", "utf8", script, "--env-doctor"], cwd, 180, env, "环境体检 --env-doctor")
    lines = [l for l in (proc.stdout or "").splitlines() if l.strip().startswith("{")]
    try:
        data = json.loads(lines[-1]) if lines else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise CheckError("--env-doctor 未输出有效 JSON")
    items = {i.get("id"): i for i in data["items"] if isinstance(i, dict)}
    py_item, eng_item = items.get("python"), items.get("ccmz_engine")
    if not py_item or py_item.get("status") != "ok" or "内置运行时" not in str(py_item.get("detail", "")):
        raise CheckError(f"--env-doctor python 不可用或非内置: {py_item}")
    if not eng_item or eng_item.get("status") != "ok":
        raise CheckError(f"--env-doctor ccmz_engine 不可用: {eng_item}")


def main(argv):
    if len(argv) != 2:
        print(USAGE, file=sys.stderr); return 2
    app = Path(argv[1])
    if not app.is_dir():
        print(f"[FAIL] 应用目录不存在或不是目录: {argv[1]}", file=sys.stderr); return 1
    app = app.resolve()
    env, work = clean_env(), None
    try:
        work = Path(tempfile.mkdtemp(prefix="曲谱 换机 # 验收-"))
        wres = work.resolve()
        if wres == app or app in wres.parents: raise CheckError("临时工作目录不能位于应用目录内")
        env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(wres)
        sheet_py = app / "sheet_pipeline.py"; py = app / "python_dist" / "python.exe"
        engine = app / "ccmz-engine"; node = engine / "node.exe"
        for p, label in ((sheet_py, "sheet_pipeline.py"), (py, "内置 Python"), (node, "内置 Node"), (engine / "node_modules/puppeteer-core/package.json", "puppeteer-core")):
            if not p.is_file(): raise CheckError(f"缺少组件: {label}（{p}）")
        outdir = work / "输出 曲谱#验收"
        outdir.mkdir()
        png = work / "纯白 图片#输入.png"
        doctor(py, sheet_py, work, env)
        node_code = "import * as p from 'puppeteer-core'; const ok=typeof p.launch==='function'||typeof (p.default&&p.default.launch)==='function'; if(!ok) throw new Error('puppeteer-core 缺少 launch'); console.log('puppeteer-core import ok');"
        proc = run([node, "--input-type=module", "-e", node_code], engine, 60, env, "验证 puppeteer-core")
        if "puppeteer-core import ok" not in (proc.stdout or ""): raise CheckError("puppeteer-core 导入未返回预期结果")
        image_code = "import sys; from PIL import Image; Image.new('RGB', (120, 160), 'white').save(sys.argv[1], 'PNG')"
        run([py, "-B", "-X", "utf8", "-c", image_code, png], work, 60, env, "Pillow 生成纯白图片")
        if not png.is_file() or png.stat().st_size == 0: raise CheckError("纯白图片未生成")
        args = [py, "-B", "-X", "utf8", sheet_py, "--input", png, "--output-dir", outdir, "--name", NAME]
        first = parse_result(run(args, work, 180, env, "第一次 sheet_pipeline"), outdir, "第一次 sheet_pipeline")
        first_hash = hashlib.sha256(first.read_bytes()).hexdigest()
        second = parse_result(run(args, work, 180, env, "第二次 sheet_pipeline"), outdir, "第二次 sheet_pipeline")
        if second == first: raise CheckError("第二次 sheet_pipeline 覆盖了第一次输出")
        if hashlib.sha256(first.read_bytes()).hexdigest() != first_hash: raise CheckError("第一次输出内容在第二次调用后被改动")
        pages1 = pdf_pages(py, first, work, env, "读取第一次 PDF")
        pages2 = pdf_pages(py, second, work, env, "读取第二次 PDF")
    except CheckError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr); return 1
    except Exception as exc:
        print(f"[FAIL] 未预期错误: {exc}", file=sys.stderr); return 1
    finally:
        if work: shutil.rmtree(work, ignore_errors=True)
    print(f"[OK] 换机验收通过：{first.name}（{pages1} 页）、{second.name}（{pages2} 页）")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv))
