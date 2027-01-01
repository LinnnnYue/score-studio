#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::io::{Read, Write};
use std::process::{Child, Command, Stdio};

use serde::Serialize;
use tauri::Manager;

/// Windows：子进程加 CREATE_NO_WINDOW（0x08000000），
/// 根治 GUI 应用每次调用 Python 子进程时闪现/关闭命令行窗口。
#[cfg(target_os = "windows")]
fn hide_console(cmd: &mut Command) {
    use std::os::windows::process::CommandExt;
    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
}
#[cfg(not(target_os = "windows"))]
fn hide_console(_cmd: &mut Command) {}

/// 解析 Python 解释器优先级（探测式，进程内缓存一次）：
/// 1) 环境变量 SCORE_PYTHON（调试/覆盖，信任用户）
/// 2) 打包内嵌 python_dist/python.exe —— 校验 import fitz/PIL/numpy 通过才用；
///    历史坏包（目录被压平缺 PIL）自动跳过，避免「假可用」导致 ModuleNotFoundError
/// 3) 系统已装 Python（py -3 / python / python3）—— 同样校验三件套；
///    跳过 WindowsApps 的「商店假 python stub」（重定向器，启动即 9009）
/// 4) 兜底 "python"（前端显形诊断）
fn resolve_python(app: &tauri::AppHandle) -> String {
    static CACHE: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    let p = CACHE.get_or_init(|| resolve_python_uncached(app)).clone();
    if p == "python" {
        // 兜底命中：记录诊断，供 spawn 失败时前端显形真实原因
        set_py_diag("未找到可用的 Python 运行时（内置 python_dist 校验失败，系统探测亦无可用解释器，已跳过 Windows 商店假 stub）");
    }
    p
}

/// 全局 Python 探测诊断（进程内最后一次解析的说明），spawn 失败时拼进错误消息。
static PY_DIAG: std::sync::OnceLock<std::sync::Mutex<String>> = std::sync::OnceLock::new();
fn set_py_diag(msg: &str) {
    let m = PY_DIAG.get_or_init(|| std::sync::Mutex::new(String::new()));
    if let Ok(mut g) = m.lock() {
        *g = msg.to_string();
    }
}
fn get_py_diag() -> String {
    PY_DIAG
        .get()
        .and_then(|m| m.lock().ok())
        .map(|g| g.clone())
        .unwrap_or_default()
}

fn python_ready(cmd: &mut Command) -> bool {
    cmd.args(["-B", "-X", "utf8", "-c", "import sys, fitz, PIL, numpy; sys.exit(sys.version_info < (3, 11))"]);
    hide_console(cmd);
    match cmd.output() {
        Ok(o) => o.status.success(),
        Err(_) => false,
    }
}

/// 是否为 Windows 商店「假 python stub」：位于 WindowsApps 目录的可执行文件，
/// 实际是重定向到商店的 AppInstallerPythonRedirector.exe，启动必失败/退出码 9009。
fn is_windowsapps_stub(path: &std::path::Path) -> bool {
    #[cfg(target_os = "windows")]
    {
        if let Some(s) = path.to_str() {
            let lower = s.to_lowercase();
            if lower.contains("windowsapps") {
                return true;
            }
        }
    }
    false
}

fn resolve_python_uncached(app: &tauri::AppHandle) -> String {
    if let Ok(p) = env::var("SCORE_PYTHON") {
        let candidate = p.trim().trim_matches('"');
        if !candidate.is_empty() && !is_windowsapps_stub(std::path::Path::new(candidate))
            && python_ready(&mut Command::new(candidate))
        {
            return candidate.to_string();
        }
    }
    // ① 内嵌 python_dist：exe 同级优先（NSIS 版 python_dist 在 $INSTDIR\python_dist），
    //    resource_dir 兜底（未来若改用 tauri resources 打包）
    let mut bundled: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            bundled.push(dir.join("python_dist").join("python.exe"));
        }
    }
    if let Ok(res) = app.path().resource_dir() {
        bundled.push(res.join("python_dist").join("python.exe"));
    }
    for p in bundled {
        if p.exists() {
            let mut cmd = Command::new(&p);
            if python_ready(&mut cmd) {
                return p.to_string_lossy().to_string();
            }
        }
    }
    // ② 系统已装 Python：跳过 WindowsApps 假 stub；校验三件套通过才用
    let candidates: [(&str, &[&str]); 3] =
        [("py", &["-3"]), ("python", &[]), ("python3", &[])];
    for (c, pre) in candidates {
        // 先解析候选命令的真实绝对路径（如 `py -3` → C:\Python314\python.exe），
        // 以判定并跳过 WindowsApps stub
        if let Some(real) = real_python_path(c, pre) {
            if is_windowsapps_stub(std::path::Path::new(&real)) {
                continue; // 商店假 stub，跳过
            }
            let mut cmd = Command::new(&real);
            if python_ready(&mut cmd) {
                return real;
            }
        } else {
            let mut cmd = Command::new(c);
            cmd.args(pre);
            if python_ready(&mut cmd) {
                return c.to_string();
            }
        }
    }
    "python".to_string()
}

/// 解析候选命令对应的真实 python 可执行文件绝对路径（如 `py -3` → C:\Python314\python.exe）。
fn real_python_path(c: &str, pre: &[&str]) -> Option<String> {
    let mut cmd = Command::new(c);
    cmd.args(pre);
    cmd.args(["-X", "utf8", "-c", "import sys; print(sys.executable)"]);
    hide_console(&mut cmd);
    if let Ok(o) = cmd.output() {
        if o.status.success() {
            let p = String::from_utf8_lossy(&o.stdout).trim().to_string();
            if !p.is_empty() {
                return Some(p);
            }
        }
    }
    None
}

fn script_override(key: &str) -> Option<String> {
    let value = env::var(key).ok()?;
    let path = std::path::Path::new(value.trim().trim_matches('"'));
    (path.is_absolute() && path.is_file()).then(|| path.to_string_lossy().into_owned())
}

fn bundled_script(mut paths: Vec<std::path::PathBuf>, name: &str) -> String {
    if cfg!(debug_assertions) {
        paths.push(std::path::PathBuf::from(name));
    }
    paths.iter().find(|p| p.is_file()).or_else(|| paths.first())
        .map(|p| p.to_string_lossy().into_owned()).unwrap_or_default()
}

/// Ignore stale overrides after relocation. Never run a replacement from the launch folder.
fn resolve_pipeline(app: &tauri::AppHandle) -> String {
    if let Some(p) = script_override("SCORE_PIPELINE") {
        return p;
    }
    let mut candidates: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(res) = app.path().resource_dir() {
        candidates.push(res.join("sheet_pipeline.py"));
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("sheet_pipeline.py"));
        }
    }
    bundled_script(candidates, "sheet_pipeline.py")
}

/// 解析 library_ops.py 脚本路径（与 sheet_pipeline.py 同目录，或内嵌目录/exe 同级）。
fn resolve_library_ops(app: &tauri::AppHandle) -> String {
    if let Some(p) = script_override("SCORE_LIBRARY_OPS") {
        return p;
    }
    // 优先取 sheet_pipeline.py 同目录下的 library_ops.py
    let pipeline = resolve_pipeline(app);
    if let Some(parent) = std::path::Path::new(&pipeline).parent() {
        let sibling = parent.join("library_ops.py");
        if sibling.exists() {
            return sibling.to_string_lossy().to_string();
        }
    }
    let mut candidates: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(res) = app.path().resource_dir() {
        candidates.push(res.join("library_ops.py"));
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("library_ops.py"));
        }
    }
    bundled_script(candidates, "library_ops.py")
}

/// 子进程异常结果：code -1 = 启动失败，-2 = 执行超时（已强制终止）。
struct RunErr {
    code: i32,
    message: String,
}

/// 子进程超时阈值（看门狗）：网络半开 / 畸形输入 / 引擎挂起时，超时即 kill。
const PROC_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(120);

fn command_timeout(cmd: &Command) -> std::time::Duration {
    if cmd.get_args().any(|arg| arg == "--env-autoinstall") {
        std::time::Duration::from_secs(1800)
    } else if cmd.get_args().any(|arg| arg == "--env-doctor") {
        // A cold start imports native PDF libraries and checks the registry in addition
        // to running the two bounded Node probes (20 s and 60 s).
        std::time::Duration::from_secs(240)
    } else {
        PROC_TIMEOUT
    }
}

fn doctor_failure(code: &str, message: &str) -> serde_json::Value {
    serde_json::json!({"ok":false,"need":1,"items":[],"error":message,"error_code":code})
}

fn parse_doctor_output(stdout: &str) -> serde_json::Value {
    stdout.lines().rev().find_map(|line| {
        serde_json::from_str::<serde_json::Value>(line).ok()
            .filter(|data| data["items"].as_array().is_some_and(|items| !items.is_empty()))
    }).unwrap_or_else(|| doctor_failure("invalid_output", "体检未返回有效结果，请检查程序与脚本版本是否一致。"))
}

fn collect_doctor(cmd: &mut Command) -> serde_json::Value {
    let start = std::time::Instant::now();
    let mut report = match run_child_timeout(cmd, None) {
        Ok((status, stdout, _)) if status.success() => parse_doctor_output(&stdout),
        Ok((status, _, _)) => doctor_failure("process_exit", &format!("体检进程异常退出（{}），请检查内置运行库。", status)),
        Err(e) if e.code == -2 => doctor_failure("doctor_timeout", "整体体检超过 240 秒，无法确认组件状态，请稍后重试。"),
        Err(e) if e.code == 9009 => doctor_failure("start_failed", "无法启动内置 Python，请完整解压或重新安装。"),
        Err(_) => doctor_failure("process_error", "体检进程异常，请稍后重试。"),
    };
    report["elapsed_ms"] = serde_json::json!(start.elapsed().as_millis() as u64);
    report
}

#[cfg(test)]
mod doctor_tests {
    use super::*;

    #[test]
    fn timeouts_are_scoped_to_each_command() {
        let mut cmd = Command::new("python");
        assert_eq!(command_timeout(cmd.arg("meta")), PROC_TIMEOUT);
        assert_eq!(command_timeout(Command::new("python").arg("--env-doctor")).as_secs(), 240);
        assert_eq!(command_timeout(Command::new("python").arg("--env-autoinstall")).as_secs(), 1800);
    }

    #[test]
    fn tolerate_trailing_output_without_faking_success() {
        let line = r#"{"items":[{"id":"python","status":"ok"}]}"#;
        let data = parse_doctor_output(&format!("log\n{}\nwarning\n", line));
        assert_eq!(data["items"][0]["status"], "ok");
        assert_eq!(parse_doctor_output("{}")["error_code"], "invalid_output");
        let missing = collect_doctor(&mut Command::new("scorestudio-test-nonexistent-19.exe"));
        assert_eq!(missing["error_code"], "start_failed");
        assert_eq!(missing["ok"], false);
    }
}

/// spawn（不吞 stdout/stderr，供上层流式逐行扫描，如验证码弹窗事件推送）。
fn run_child_stream(cmd: &mut Command, _app: &tauri::AppHandle) -> Result<Child, RunErr> {
    cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).stdin(Stdio::null());
    cmd.spawn().map_err(|e| {
        let diag = get_py_diag();
        let msg = if diag.is_empty() {
            format!("子进程启动失败（退出码 9009）：{}", e)
        } else {
            format!("子进程启动失败（退出码 9009）：{}. {}", diag, e)
        };
        RunErr { code: 9009, message: msg }
    })
}

/// spawn + 带超时的进程执行（标准库实现，无新增依赖）：
/// - stdout / stderr 交由独立线程收集，主线程每 50ms 轮询 `try_wait()`；
/// - 超过 PROC_TIMEOUT 仍未退出 → `child.kill()` 并返回超时错误；
/// - 正常退出 → 返回 `(ExitStatus, stdout, stderr)`。
/// 避免 `cmd.output()` 阻塞等待导致「处理中」永久卡死。
fn run_child_timeout(
    cmd: &mut Command,
    input: Option<&str>,
) -> Result<(std::process::ExitStatus, String, String), RunErr> {
    let timeout = command_timeout(cmd);
    let mut child: Child = cmd
        .stdin(if input.is_some() { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| {
            let diag = get_py_diag();
            let msg = if diag.is_empty() {
                format!("子进程启动失败（退出码 9009）：{}", e)
            } else {
                format!("子进程启动失败（退出码 9009）：{}. {}", diag, e)
            };
            RunErr { code: 9009, message: msg }
        })?;

    // 需要 stdin 时先写入并关闭（Python 侧 `sys.stdin.read()` 读光，当前用法不会死锁）。
    if let (Some(text), Some(mut si)) = (input, child.stdin.take()) {
        let _ = si.write_all(text.as_bytes());
        let _ = si.flush();
        // si 在此析构关闭 stdin → Python 读到 EOF
    }

    let out_pipe = child.stdout.take().expect("stdout pipe");
    let err_pipe = child.stderr.take().expect("stderr pipe");
    let out_handle = std::thread::spawn(move || {
        let mut buf = String::new();
        let _ = read_to_end_lossy(out_pipe, &mut buf);
        buf
    });
    let err_handle = std::thread::spawn(move || {
        let mut buf = String::new();
        let _ = read_to_end_lossy(err_pipe, &mut buf);
        buf
    });

    let start = std::time::Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break st,
            Ok(None) => {
                if start.elapsed() >= timeout {
                    let _ = child.kill();
                    let _ = child.wait(); // 回收进程；随后读取线程读至 EOF 自然结束
                    let _ = out_handle.join();
                    let _ = err_handle.join();
                    return Err(RunErr {
                        code: -2,
                        message: format!("操作超时（{} 秒），请检查任务状态后重试", timeout.as_secs()),
                    });
                }
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
            Err(e) => return Err(RunErr { code: -1, message: e.to_string() }),
        }
    };
    let out = out_handle.join().unwrap_or_default();
    let err = err_handle.join().unwrap_or_default();
    Ok((status, out, err))
}

/// 把管道读到底并转成 UTF-8 损失字符串（与 `String::from_utf8_lossy` 语义一致）。
fn read_to_end_lossy(mut pipe: impl Read, buf: &mut String) -> std::io::Result<()> {
    let mut bytes = Vec::new();
    pipe.read_to_end(&mut bytes)?;
    buf.push_str(&String::from_utf8_lossy(&bytes));
    Ok(())
}

/// 调用 Python 脚本并返回 stdout 中的 JSON 文本（用于 library_ops）。
fn run_python_json(app: &tauri::AppHandle, script: &str, args: &[&str]) -> String {
    let python = resolve_python(app);
    let mut cmd = Command::new(&python);
    hide_console(&mut cmd);
    if python == "py" {
        cmd.arg("-3");
    }
    cmd.arg(script);
    for a in args {
        cmd.arg(a);
    }
    match run_child_timeout(&mut cmd, None) {
        Ok((_status, out, _err)) => out.trim().to_string(),
        Err(e) => format!("{{\"error\":\"{}\"}}", e.message),
    }
}

/// 曲库/巡检专用：捕获 stdout + stderr + 退出码，失败时前端可见真实错误（杜绝静默失败）。
/// stderr 字段：即使 ok 也携带 Python 侧诊断输出（如空目录三态诊断），前端显形。
#[derive(Serialize)]
struct PyResult {
    ok: bool,
    out: String,
    error: Option<String>,
    code: i32,
    stderr: Option<String>,
}

/// 带 stdin 输入的完整调用：批量数据走 stdin，规避 Windows 命令行 32767 字符上限
/// （此前巡检数百份时 items JSON 塞命令行 → os error 206 文件名过长）。
fn run_python_full_stdin(app: &tauri::AppHandle, script: &str, args: &[&str], input: &str) -> PyResult {
    let python = resolve_python(app);
    let mut cmd = Command::new(&python);
    hide_console(&mut cmd);
    if python == "py" {
        cmd.arg("-3");
    }
    cmd.arg(script);
    for a in args {
        cmd.arg(a);
    }
    match run_child_timeout(&mut cmd, Some(input)) {
        Ok((status, out, err)) => {
            let code = status.code().unwrap_or(-1);
            let ok = status.success() && !out.trim().is_empty();
            let err_trim = err.trim().to_string();
            PyResult {
                ok,
                out: out.trim().to_string(),
                error: if ok { None } else { Some(err_trim.clone()) },
                code,
                stderr: if err_trim.is_empty() { None } else { Some(err_trim) },
            }
        }
        Err(e) => PyResult {
            ok: false,
            out: String::new(),
            error: Some(e.message),
            code: e.code,
            stderr: None,
        },
    }
}

fn run_python_full(app: &tauri::AppHandle, script: &str, args: &[&str]) -> PyResult {
    let python = resolve_python(app);
    let mut cmd = Command::new(&python);
    hide_console(&mut cmd);
    if python == "py" {
        cmd.arg("-3");
    }
    cmd.arg(script);
    for a in args {
        cmd.arg(a);
    }
    match run_child_timeout(&mut cmd, None) {
        Ok((status, out, err)) => {
            let code = status.code().unwrap_or(-1);
            let ok = status.success() && !out.trim().is_empty();
            let err_trim = err.trim().to_string();
            PyResult {
                ok,
                out: out.trim().to_string(),
                error: if ok { None } else { Some(err_trim.clone()) },
                code,
                stderr: if err_trim.is_empty() { None } else { Some(err_trim) },
            }
        }
        Err(e) => PyResult {
            ok: false,
            out: String::new(),
            error: Some(e.message),
            code: e.code,
            stderr: None,
        },
    }
}

#[derive(Serialize)]
struct ProcessResult {
    ok: bool,
    path: Option<String>,
    log: String,
    error: Option<String>,
}

/// 调用 Python 曲谱管道（sheet_pipeline.py）。
/// Python 路径与脚本路径可由环境变量覆盖（便于打包时指向内嵌 sidecar）。
/// async：PDF 处理在后台线程执行，主线程不阻塞 → 根治 Windows「窗口未响应/泛白/转圈」。
#[tauri::command]
async fn process_scores(
    app: tauri::AppHandle,
    input: String,
    output_dir: String,
    theme: String,
    name: String,
    cookie: Option<String>,
    captcha: Option<String>,
    sheet_kind: Option<String>,
) -> ProcessResult {
    fn process_scores_inner(app: tauri::AppHandle, input: String, output_dir: String,
                                   theme: String, name: String, cookie: Option<String>,
                                   captcha: Option<String>, sheet_kind: Option<String>) -> ProcessResult {
        let python = resolve_python(&app);
        let script = resolve_pipeline(&app);

        let mut cmd = Command::new(&python);
        hide_console(&mut cmd);
        if let Some(ck) = cookie {
            if !ck.trim().is_empty() {
                cmd.env("SCORE_KTVC8_COOKIE", ck.trim());
            }
        }
        // 前端已支持验证码弹窗（同会话 @ask 模式）：允许 Python 在自动识别失败时挂起等答案文件
        cmd.env("SCORE_KTVC8_INTERACTIVE", "1");
        if python == "py" {
            cmd.arg("-3");
        }
        cmd.arg(&script);
        if let Some(ca) = captcha {
            if !ca.trim().is_empty() {
                cmd.arg("--captcha").arg(ca.trim());
            }
        }
        cmd
            .arg("--input")
            .arg(&input)
            .arg("--output-dir")
            .arg(&output_dir);
        if !theme.is_empty() {
            cmd.arg("--theme").arg(&theme);
        }
        if !name.is_empty() {
            cmd.arg("--name").arg(&name);
        }
        if let Some(sk) = sheet_kind {
            if !sk.trim().is_empty() {
                cmd.arg("--sheet-kind").arg(sk.trim());
            }
        }

        // spawn 子进程：stdout 逐行扫描，发现验证码标记 → emit 事件给前端 → 前端弹窗
        let mut child = match run_child_stream(&mut cmd, &app) {
            Ok(c) => c,
            Err(e) => {
                return ProcessResult {
                    ok: false,
                    path: None,
                    log: String::new(),
                    error: Some(e.message),
                };
            }
        };
        let so = child.stdout.take().expect("stdout pipe");
        let se = child.stderr.take().expect("stderr pipe");
        let out_handle = std::thread::spawn({
            let app = app.clone();
            move || {
                use std::io::{BufRead, BufReader};
                let mut full = String::new();
                let reader = BufReader::new(so);
                for line in reader.lines() {
                    let Ok(line) = line else { continue };
                    if line.contains("__KTVC8_CAPTCHA_SHOW__:") {
                        let path = line.split("__KTVC8_CAPTCHA_SHOW__:").nth(1)
                            .unwrap_or("").trim().to_string();
                        use tauri::Emitter;
                        let _ = app.emit("ktvc8-captcha", path);
                    }
                    full.push_str(&line);
                    full.push('\n');
                }
                full
            }
        });
        let err_handle = std::thread::spawn(move || {
            let mut buf = String::new();
            let _ = read_to_end_lossy(se, &mut buf);
            buf
        });

        let start = std::time::Instant::now();
        let ok_status = loop {
            match child.try_wait() {
                Ok(Some(st)) => break st.success(),
                Ok(None) => {
                    if start.elapsed() >= std::time::Duration::from_secs(900) {
                        let _ = child.kill();
                        let _ = child.wait();
                        let _ = out_handle.join();
                        let _ = err_handle.join();
                        return ProcessResult {
                            ok: false,
                            path: None,
                            log: String::new(),
                            error: Some("处理超过 15 分钟，已终止，请检查输出目录".to_string()),
                        };
                    }
                    std::thread::sleep(std::time::Duration::from_millis(50));
                }
                Err(e) => {
                    let _ = out_handle.join();
                    let _ = err_handle.join();
                    return ProcessResult {
                        ok: false,
                        path: None,
                        log: String::new(),
                        error: Some(e.to_string()),
                    };
                }
            }
        };
        let out = out_handle.join().unwrap_or_default();
        let err = err_handle.join().unwrap_or_default();
        let combined = format!("{}{}", out, err);
        let path = out.lines().last()
            .and_then(|line| line.strip_prefix("SCORE_RESULT="))
            .and_then(|json| serde_json::from_str::<serde_json::Value>(json).ok())
            .and_then(|v| v.get("path")?.as_str().map(str::to_owned))
            .filter(|p| ok_status && std::path::Path::new(p).is_file());
        let ok = path.is_some();
        ProcessResult {
            ok,
            path,
            log: out.lines().filter(|line| !line.starts_with("SCORE_RESULT="))
                .collect::<Vec<_>>().join("\n"),
            error: if ok { None } else { Some(combined.trim().to_string()) },
        }
    }

    tauri::async_runtime::spawn_blocking(move || process_scores_inner(app, input, output_dir, theme, name, cookie, captcha, sheet_kind))
    .await
    .unwrap_or(ProcessResult {
        ok: false,
        path: None,
        log: String::new(),
        error: Some("后台任务调度失败".to_string()),
    })
}

/// 写入词曲网验证码答案文件（前端弹窗输入 → @ask 同会话 Python 读取继续）。
/// 路径固定为系统 TEMP/score_ktvc8_answer.txt——与 Python 侧 tempfile.gettempdir() 对齐
/// （Windows 上两者都源自 TEMP/TMP 环境变量），避免路径不一致导致的静默失败。
#[tauri::command]
fn write_text_file(text: String) -> bool {
    let tmp = std::env::var("TEMP")
        .or_else(|_| std::env::var("TMP"))
        .unwrap_or_else(|_| std::env::temp_dir().to_string_lossy().to_string());
    let path = std::path::Path::new(&tmp).join("score_ktvc8_answer.txt");
    std::fs::write(&path, text).is_ok()
}

/// 读取词曲网验证码图片 → base64 data URI（前端弹窗显示，规避 CSP/asset 协议配置）。
/// 纯 Rust 手写 base64（不引入额外依赖）。
#[tauri::command]
fn read_captcha_image(path: String) -> String {
    const TBL: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    fn b64(data: &[u8]) -> String {
        let mut out = String::new();
        for chunk in data.chunks(3) {
            let b = [chunk[0],
                     chunk.get(1).copied().unwrap_or(0),
                     chunk.get(2).copied().unwrap_or(0)];
            out.push(TBL[(b[0] >> 2) as usize] as char);
            out.push(TBL[(((b[0] & 0x03) << 4) | (b[1] >> 4)) as usize] as char);
            out.push(if chunk.len() > 1 { TBL[(((b[1] & 0x0F) << 2) | (b[2] >> 6)) as usize] as char } else { '=' });
            out.push(if chunk.len() > 2 { TBL[(b[2] & 0x3F) as usize] as char } else { '=' });
        }
        out
    }
    match std::fs::read(&path) {
        Ok(bytes) => format!("data:image/png;base64,{}", b64(&bytes)),
        Err(e) => format!("__ERR__:{}", e),
    }
}

/// 列出输出目录中的 PDF（曲库视图）。
#[tauri::command]
fn list_library(dir: String) -> Vec<String> {
    let mut items = Vec::new();
    if let Ok(entries) = std::fs::read_dir(&dir) {
        for e in entries.flatten() {
            if let Some(ext) = e.path().extension() {
                if ext.eq_ignore_ascii_case("pdf") {
                    if let Some(n) = e.file_name().to_str() {
                        items.push(n.to_string());
                    }
                }
            }
        }
    }
    items.sort();
    items
}

/// 用系统文件管理器打开指定路径。
#[tauri::command]
fn open_path(path: String) -> Result<(), String> {
    let target = std::path::Path::new(&path);
    let pdf = target.extension().is_some_and(|e| e.eq_ignore_ascii_case("pdf"));
    if !target.is_absolute() || !(target.is_dir() || (pdf && target.is_file())) {
        return Err("文件或目录已移动，请刷新曲库或重新选择目录。".into());
    }
    open::that(target).map_err(|_| "系统无法打开该路径，请检查访问权限和默认 PDF 阅读器。".into())
}

/// 获取曲库元数据（轻量索引：含页数/大小/解析字段，不含缩略图 base64）。
/// 返回 PyResult{ok, out(JSON), error, code, stderr}——失败/空结果时前端可见 stderr，杜绝静默空。
#[tauri::command]
async fn get_library(app: tauri::AppHandle, dir: String) -> PyResult {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let dir = dir.trim().to_string();
        run_python_full(&app, &script, &["meta", "--dir", &dir])
    })
    .await
    .unwrap_or(PyResult {
        ok: false,
        out: String::new(),
        error: Some("后台任务调度失败".to_string()),
        code: -1,
        stderr: None,
    })
}

/// 按需获取单个 PDF 首页缩略图 base64（懒加载，命中文件缓存直接返回）。返回 base64 文本。
/// async：后台线程渲染，主线程不阻塞。
#[tauri::command]
async fn get_thumb(app: tauri::AppHandle, dir: String, name: String) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let dir = dir.trim().to_string();
        let name = name.trim().to_string();
        // 用 --key=value 等号形式：rel 可能以 '-' 开头（如 '-1.pdf'），避免 argparse 误判为选项
        let args = [format!("thumb"), format!("--dir={}", dir), format!("--name={}", name)];
        let refs: Vec<&str> = args.iter().map(|s| s.as_str()).collect();
        run_python_json(&app, &script, &refs)
    })
    .await
    .unwrap_or_default()
}

/// 批量缩略图：一次 Python 进程渲染多张（滚动加载性能关键，杜绝逐张启进程闪窗口）。
/// rels 为 JSON 数组字符串，如 '["a.pdf","b.pdf"]'。返回 PyResult{ok, out({rel:b64}), ...}。
/// async：后台线程渲染多张，主线程不阻塞。
#[tauri::command]
async fn get_thumbs_batch(app: tauri::AppHandle, dir: String, rels: String) -> PyResult {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let dir = dir.trim().to_string();
        let rels = rels.trim().to_string();
        let args = [format!("thumb_batch"), format!("--dir={}", dir), format!("--rels={}", rels)];
        let refs: Vec<&str> = args.iter().map(|s| s.as_str()).collect();
        run_python_full(&app, &script, &refs)
    })
    .await
    .unwrap_or(PyResult {
        ok: false,
        out: String::new(),
        error: Some("后台任务调度失败".to_string()),
        code: -1,
        stderr: None,
    })
}

/// 扫描曲库并给出命名规范化建议。返回 PyResult{ok, out(JSON), error, code, stderr}。
/// async：Python 子进程在后台线程执行，主线程不阻塞 → 根治 Windows「窗口未响应/泛白/转圈」。
#[tauri::command]
async fn inspect_library(app: tauri::AppHandle, dir: String) -> PyResult {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let dir = dir.trim().to_string();
        run_python_full(&app, &script, &["inspect", "--dir", &dir])
    })
    .await
    .unwrap_or(PyResult {
        ok: false,
        out: String::new(),
        error: Some("后台任务调度失败".to_string()),
        code: -1,
        stderr: None,
    })
}

/// 执行批量重命名（仅在前端预览确认后调用）。payload 为 JSON 字符串。
/// async：后台线程执行。
#[tauri::command]
async fn rename_items(app: tauri::AppHandle, dir: String, payload: String) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let dir = dir.trim().to_string();
        let res = run_python_full_stdin(&app, &script, &["rename", "--dir", &dir], &payload);
        if res.ok { res.out } else { serde_json::json!({"error": res.error}).to_string() }
    })
    .await
    .unwrap_or_else(|_| "{\"error\":\"后台任务调度失败\"}".into())
}

/// 联网补全歌曲的真实专辑归属（iTunes 优先，Wikipedia/本地词库兜底）。返回 JSON 文本。
/// 用 run_python_full：失败时 stderr/退出码随结果回传，前端显形真实原因（杜绝「不可用」哑弹）。
/// async：后台线程联网，主线程不阻塞。
#[tauri::command]
async fn album_tag(app: tauri::AppHandle, title: String, artist: String) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let title = title.trim().to_string();
        let artist = artist.trim().to_string();
        let res = run_python_full(&app, &script, &["albumtag", "--title", &title, "--artist", &artist]);
        serde_json::to_string(&res).unwrap_or_else(|_| "{\"ok\":false,\"error\":\"序列化失败\"}".into())
    })
    .await
    .unwrap_or_else(|_| "{\"ok\":false,\"error\":\"后台任务调度失败\"}".into())
}

/// 批量并发补全专辑（一次 Python 进程并发处理多首，杜绝逐首 round-trip 卡顿）。
/// items 为 JSON 数组字符串（可能极大）——走 stdin 传参，规避 Windows 命令行 32767 上限。
/// 返回 PyResult{ok, out, error, code, stderr}。async：后台线程执行，主线程不阻塞。
#[tauri::command]
async fn album_tag_batch(app: tauri::AppHandle, items: String) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_library_ops(&app);
        let res = run_python_full_stdin(&app, &script, &["albumbatch"], &items);
        serde_json::to_string(&res).unwrap_or_else(|_| "{\"ok\":false,\"error\":\"序列化失败\"}".into())
    })
    .await
    .unwrap_or_else(|_| "{\"ok\":false,\"error\":\"后台任务调度失败\"}".into())
}


/// 环境体检：调 Python 侧 env_doctor，返回 JSON 供前端渲染引导面板。
#[tauri::command]
async fn env_doctor(app: tauri::AppHandle) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_pipeline(&app);
        if !std::path::Path::new(&script).is_file() {
            return serde_json::json!({"ok":false,"items":[],"error":"缺少处理脚本，请完整解压便携包或重新安装。"}).to_string();
        }
        let python = resolve_python(&app);
        let mut cmd = Command::new(&python);
        if python == "py" {
            cmd.arg("-3");
        }
        cmd.args(["-B", "-X", "utf8"]).arg(&script).arg("--env-doctor");
        hide_console(&mut cmd);
        let mut data = collect_doctor(&mut cmd);
        if data.get("error_code").is_some() {
            return data.to_string();
        }
        if let Some(items) = data["items"].as_array_mut() {
            let dir = std::path::Path::new(&script).parent().unwrap_or(std::path::Path::new("."));
            for file in ["library_ops.py", "chord_diagram.py", "jianpu_render.py"] {
                if !dir.join(file).is_file() {
                    items.push(serde_json::json!({"id":file,"name":"程序文件","status":"bad",
                        "detail":format!("缺少 {}，请完整解压或重新安装。",file)}));
                }
            }
            if !dir.join("python_dist").join("python.exe").is_file() && python != "python"
                && env::var_os("SCORE_PYTHON").is_none()
            {
                items.push(serde_json::json!({"id":"runtime","name":"内置运行时","status":"warn",
                    "detail":"正在使用系统 Python。换机前请完整解压便携包。"}));
            }
            if !items.is_empty() {
                let need = items.iter().filter(|i| i["status"] != "ok").count();
                data["need"] = serde_json::json!(need);
                data["ok"] = serde_json::json!(need == 0);
            }
        }
        data.to_string()
    })
    .await
    .unwrap_or_else(|_| "{\"ok\":false,\"need\":0,\"items\":[]}".into())
}

/// 执行一项环境自助修复（修正插件位置 / 复检引擎）。返回 {ok, message}。
#[tauri::command]
async fn env_fix(app: tauri::AppHandle, item_id: String) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_pipeline(&app);
        let out = run_python_json(&app, &script, &["--env-fix", &item_id]);
        let last = out.lines().last().unwrap_or("").trim().to_string();
        if last.starts_with('{') {
            last
        } else {
            format!("{{\"ok\":false,\"message\":\"{}\"}}",
                    last.replace('"', "'").chars().take(200).collect::<String>())
        }
    })
    .await
    .unwrap_or_else(|_| "{\"ok\":false,\"message\":\"调度失败\"}".into())
}

/// 小白一条龙：自动下载并安装缺失组件（下载 100+MB，可能数分钟，走后台线程）。
#[tauri::command]
async fn env_autoinstall(app: tauri::AppHandle, item_id: String) -> String {
    tauri::async_runtime::spawn_blocking(move || {
        let script = resolve_pipeline(&app);
        let out = run_python_json(&app, &script, &["--env-autoinstall", &item_id]);
        let last = out.lines().last().unwrap_or("").trim().to_string();
        if last.starts_with('{') {
            last
        } else {
            format!("{{\"ok\":false,\"message\":\"{}\"}}",
                    last.replace('"', "'").chars().take(200).collect::<String>())
        }
    })
    .await
    .unwrap_or_else(|_| "{\"ok\":false,\"message\":\"调度失败\"}".into())
}

/// 读取安装进度。直接读进度文件，不启 Python（前端每秒轮询，必须够轻）。
#[tauri::command]
fn env_progress() -> String {
    let p = std::env::temp_dir().join("score_studio_env_progress.json");
    std::fs::read_to_string(p).unwrap_or_else(|_| "{}".into())
}

/// 用系统默认浏览器打开下载页。**白名单域名**，避免被利用做任意跳转。
#[tauri::command]
fn open_url(url: String) -> bool {
    const ALLOW: [&str; 3] = [
        "https://musescore.org/",
        "https://www.microsoft.com/",
        "https://microsoft.com/",
    ];
    if !ALLOW.iter().any(|p| url.starts_with(p)) {
        return false;
    }
    let mut cmd = Command::new("cmd");
    hide_console(&mut cmd);
    cmd.args(["/C", "start", "", &url]);
    cmd.spawn().map(|_| true).unwrap_or(false)
}


/// Windows：将无边框窗口裁剪为圆角矩形，绕过 WebView2 透明兼容性问题。
#[cfg(target_os = "windows")]
fn apply_rounded_corners<R: tauri::Runtime>(window: &tauri::WebviewWindow<R>) {
    if let Ok(hwnd) = window.hwnd() {
        unsafe {
            use windows::Win32::Foundation::RECT;
            use windows::Win32::Graphics::Gdi::{CreateRoundRectRgn, SetWindowRgn};
            use windows::Win32::UI::WindowsAndMessaging::GetClientRect;
            if window.is_maximized().unwrap_or(false) {
                SetWindowRgn(hwnd, None, true);
                return;
            }
            let mut rect = RECT { left: 0, top: 0, right: 0, bottom: 0 };
            if GetClientRect(hwnd, &mut rect).is_ok() {
                let w = rect.right - rect.left;
                let h = rect.bottom - rect.top;
                if w <= 0 || h <= 0 { return; }
                let radius = (16.0 * window.scale_factor().unwrap_or(1.0)).round() as i32;
                let rgn = CreateRoundRectRgn(0, 0, w, h, radius * 2, radius * 2);
                if !rgn.is_invalid() {
                    SetWindowRgn(hwnd, Some(rgn), true);
                }
            }
        }
    }
}

#[tauri::command]
async fn directory_available(dir: String) -> bool {
    tauri::async_runtime::spawn_blocking(move || std::path::Path::new(&dir).is_dir())
        .await.unwrap_or(false)
}

// Work-area coordinates may be negative on a display to the left or above the primary.
#[cfg(any(target_os = "windows", test))]
fn fit_axis(pos: i32, size: u32, origin: i32, available: u32) -> (i32, u32) {
    let fitted = size.min(available);
    let last = origin.saturating_add((available - fitted).min(i32::MAX as u32) as i32);
    (pos.clamp(origin, last), fitted)
}

// A horizontal span is intentional when each display covers the whole window
// height. A gap, a taskbar or a disconnected monitor still triggers recovery.
#[cfg(any(target_os = "windows", test))]
fn spans_work_areas(
    (x, y, width, height): (i32, i32, u32, u32),
    areas: &[(i32, i32, u32, u32)],
) -> bool {
    let mut edge = i64::from(x);
    let right = edge + i64::from(width);
    let bottom = i64::from(y) + i64::from(height);
    while edge < right {
        let next = areas.iter()
            .filter(|&&(a, b, _, h)| i64::from(a) <= edge && b <= y && i64::from(b) + i64::from(h) >= bottom)
            .map(|&(a, _, w, _)| i64::from(a) + i64::from(w))
            .max().unwrap_or(edge);
        if next <= edge {
            return false;
        }
        edge = next;
    }
    true
}

#[cfg(target_os = "windows")]
fn fit_work_area<R: tauri::Runtime>(window: &tauri::WebviewWindow<R>) {
    if window.is_maximized().unwrap_or(false) || window.is_minimized().unwrap_or(false)
        || window.is_fullscreen().unwrap_or(false) {
        return;
    }
    let Some(monitor) = window.current_monitor().ok().flatten()
        .or_else(|| window.primary_monitor().ok().flatten()) else { return };
    let (Ok(pos), Ok(size)) = (window.outer_position(), window.outer_size()) else { return };
    let area = monitor.work_area();
    if area.size.width == 0 || area.size.height == 0 || size.width == 0 || size.height == 0 {
        return;
    }
    let scale = monitor.scale_factor();
    let min_w = ((620.0 * scale).round() as u32).min(area.size.width);
    let min_h = ((340.0 * scale).round() as u32).min(area.size.height);
    let (x, width) = fit_axis(pos.x, size.width.max(min_w), area.position.x, area.size.width);
    let (y, height) = fit_axis(pos.y, size.height.max(min_h), area.position.y, area.size.height);
    let _ = window.set_min_size(Some(tauri::PhysicalSize::new(min_w, min_h)));
    if x != pos.x && y == pos.y && size.width >= min_w && height == size.height {
        if let Ok(monitors) = window.available_monitors() {
            let areas: Vec<_> = monitors.iter().map(|m| {
                let r = m.work_area();
                (r.position.x, r.position.y, r.size.width, r.size.height)
            }).collect();
            if spans_work_areas((pos.x, pos.y, size.width, size.height), &areas) {
                return;
            }
        }
    }
    if (width, height) != (size.width, size.height) {
        let _ = window.set_size(tauri::PhysicalSize::new(width, height));
    }
    if (x, y) != (pos.x, pos.y) {
        let _ = window.set_position(tauri::PhysicalPosition::new(x, y));
    }
}

#[cfg(test)]
mod placement_tests {
    use super::fit_axis;

    #[test]
    fn across_adjacent_displays() {
        let areas = [(-1920, 0, 1920, 1040), (0, 50, 2560, 1350)];
        let window = (-400, 80, 1200, 800);
        assert!(super::spans_work_areas(window, &areas));
        assert!(!super::spans_work_areas(window, &areas[..1]));
        assert!(!super::spans_work_areas((-400, 0, 1200, 800), &areas));
        assert!(!super::spans_work_areas(window, &[areas[0], (20, 0, 1920, 1080)]));
    }

    #[test]
    fn negative_origin_and_reserved_space() {
        assert_eq!(fit_axis(-1800, 1000, -1920, 1920), (-1800, 1000));
        assert_eq!(fit_axis(-300, 1000, -1920, 1920), (-1000, 1000));
        assert_eq!(fit_axis(-2500, 1400, -1280, 1280), (-1280, 1280));
        assert_eq!(fit_axis(-220, 800, 40, 1000), (40, 800));
        assert_eq!(fit_axis(600, 800, 40, 1000), (240, 800));
    }
}

#[cfg(target_os = "windows")]
fn startup_error(message: &str) {
    use windows::core::HSTRING;
    use windows::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};
    unsafe {
        let _ = MessageBoxW(None, &HSTRING::from(message), &HSTRING::from("曲谱工坊"), MB_ICONERROR | MB_OK);
    }
}

// Can also run before WebView2 is available. Do not read the user's library or write a report.
fn diagnose_bundle(root: &std::path::Path) -> serde_json::Value {
    let python = root.join("python_dist/python.exe");
    let pipeline = root.join("sheet_pipeline.py");
    let missing: Vec<_> = ["python_dist/msvcp140.dll", "python_dist/msvcp140_1.dll",
        "python_dist/vcruntime140.dll", "python_dist/vcruntime140_1.dll", "sheet_pipeline.py", "library_ops.py", "jianpu_render.py",
        "chord_diagram.py", "python_dist/python.exe", "ccmz-engine/node.exe",
        "ccmz-engine/ktvc8_fetch.mjs", "ccmz-engine/node_modules/puppeteer-core/package.json"]
        .into_iter().filter(|file| !root.join(file).is_file()).collect();
    let mut cmd = Command::new(python);
    cmd.args(["-B", "-X", "utf8"]).arg(pipeline).arg("--env-doctor")
        .current_dir(root).env_remove("SCORE_CCMZ_ENGINE").env_remove("SCORE_KTVC8_COOKIE");
    hide_console(&mut cmd);
    let report = collect_doctor(&mut cmd);
    let mut checks = serde_json::Map::new();
    let mut web_probe = serde_json::Value::Null;
    if let Some(items) = report["items"].as_array() {
        for item in items {
            if let Some(id) = item["id"].as_str() {
                checks.insert(id.to_owned(), item["status"].clone());
                if id == "ccmz_engine" {
                    web_probe = serde_json::json!({
                        "code":item["code"], "attempts":item["attempts"],
                        "elapsed_ms":item["elapsed_ms"], "detail":item["detail"]
                    });
                }
            }
        }
    }
    let webview = tauri::webview_version().ok();
    let ok = missing.is_empty() && webview.is_some()
        && ["python", "ccmz_engine"].iter().all(|id| checks.get(*id).is_some_and(|s| s == "ok"));
    serde_json::json!({"ok":ok,"version":env!("CARGO_PKG_VERSION"),"missing":missing,
                       "webview2":webview,"checks":checks,"web_probe":web_probe,
                       "elapsed_ms":report["elapsed_ms"],"error_code":report["error_code"],
                       "error":report["error"]})
}

fn main() {
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--diagnose")) {
        let result = env::current_exe().ok()
            .and_then(|exe| exe.parent().map(diagnose_bundle))
            .unwrap_or_else(|| serde_json::json!({"ok":false}));
        println!("{}", result);
        std::process::exit(if result["ok"] == true { 0 } else { 1 });
    }
    #[cfg(target_os = "windows")]
    if tauri::webview_version().is_err() {
        startup_error("无法启动界面。请安装或修复 Microsoft Edge WebView2 Runtime（x64），再重新打开曲谱工坊。\nhttps://developer.microsoft.com/microsoft-edge/webview2/");
        return;
    }
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            process_scores,
            read_captcha_image,
            write_text_file,
            directory_available,
            list_library,
            open_path,
            get_library,
            get_thumb,
            get_thumbs_batch,
            inspect_library,
            rename_items,
            album_tag,
            album_tag_batch,
            env_doctor,
            env_fix,
            env_autoinstall,
            env_progress,
            open_url
        ])
        .setup(|app| {
            // Windows：用 SetWindowRgn 把窗体裁剪为圆角，配合 CSS 半径对齐。
            #[cfg(target_os = "windows")]
            if let Some(window) = app.get_webview_window("main") {
                fit_work_area(&window);
                apply_rounded_corners(&window);
                // Coalesce move/scale messages. The final physical size is delivered after the
                // DPI event. Do not move the window back while it crosses a monitor boundary.
                let (tx, rx) = std::sync::mpsc::sync_channel::<()>(1);
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    while rx.recv().is_ok() {
                        while rx.recv_timeout(std::time::Duration::from_millis(350)).is_ok() {}
                        let Some(window) = handle.get_webview_window("main") else { break };
                        let target = window.clone();
                        let _ = window.run_on_main_thread(move || {
                            fit_work_area(&target);
                            apply_rounded_corners(&target);
                        });
                    }
                });
                let window_for_events = window.clone();
                let _ = window.on_window_event(move |event| {
                    if matches!(event, tauri::WindowEvent::ScaleFactorChanged { .. }
                        | tauri::WindowEvent::Moved(_) | tauri::WindowEvent::Focused(true)) {
                        let _ = tx.try_send(());
                    }
                    if matches!(event, tauri::WindowEvent::Resized(_) | tauri::WindowEvent::ScaleFactorChanged { .. }) {
                        apply_rounded_corners(&window_for_events);
                    }
                });
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
