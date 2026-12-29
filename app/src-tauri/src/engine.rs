//! The Python OCR engine as a child process.
//!
//! `read --jsonl` and `translate --jsonl` write one JSON object per stdout line; a `stop` line on its stdin (or stdin closing) makes it
//! stop the running model, unload it and write summary.csv. This module starts that process, forwards the events,
//! and on stop waits a grace period before killing the process tree.

use serde::Deserialize;
use serde_json::Value;
use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// The shapes `local_ocr read|translate --jsonl` write (see local_ocr/cli.py). Only used to validate a line; the
/// line itself is forwarded as JSON.
#[derive(Debug, Deserialize, PartialEq)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum EngineMsg {
    Skipped { path: String, reason: String },
    NotReady { problems: Vec<String> },
    Error { message: String },
    Progress { done: u64, total: u64, message: String },
    Start { file: String, model: String, direction: String },
    Result { file: String, status: String },
    TranslateStart { file: String, model: String, lang: String },
    TranslateResult { file: String, translate_status: String },
    Done { summary: String, stopped: bool },
}

/// A stdout line -> the event to forward, or None for anything that is not a well-formed engine event
/// (a library writing to stdout, a truncated line).
pub fn parse_line(line: &str) -> Option<Value> {
    let v: Value = serde_json::from_str(line.trim()).ok()?;
    serde_json::from_value::<EngineMsg>(v.clone()).ok()?;
    Some(v)
}

/// How to start the engine: the bundled PyInstaller folder, or the project's .venv when developing.
#[derive(Debug, Clone, PartialEq)]
pub struct EngineCmd {
    pub program: PathBuf,
    pub prefix: Vec<String>,
    pub cwd: PathBuf,
}

impl EngineCmd {
    pub fn command(&self, args: &[String]) -> Command {
        let mut c = Command::new(&self.program);
        c.args(&self.prefix).args(args).current_dir(&self.cwd);
        // process-local only: UTF-8 pipes for the Python side
        c.env("PYTHONUTF8", "1").env("PYTHONIOENCODING", "utf-8");
        #[cfg(windows)]
        c.creation_flags(CREATE_NO_WINDOW);
        #[cfg(target_os = "linux")]
        if let (Some(appdir), Some(libs)) = (std::env::var_os("APPDIR"), std::env::var_os("LD_LIBRARY_PATH")) {
            // the engine has its own libraries; those an AppImage brings for the window do not fit it
            let keep: Vec<_> = std::env::split_paths(&libs).filter(|p| !p.starts_with(&appdir)).collect();
            c.env("LD_LIBRARY_PATH", std::env::join_paths(keep).unwrap_or_default());
        }
        c
    }
}

fn start(#[allow(unused_mut)] mut cmd: Command) -> std::io::Result<Child> {
    #[cfg(target_os = "linux")]
    return crate::offline::spawn(cmd);
    #[cfg(not(target_os = "linux"))]
    cmd.spawn()
}

const ENGINE: &str = if cfg!(windows) { "local-ocr-engine.exe" } else { "local-ocr-engine" };
const VENV_PYTHON: &str = if cfg!(windows) { ".venv/Scripts/python.exe" } else { ".venv/bin/python" };
const SETUP: &str = if cfg!(windows) { "setup_venv.bat" } else { "setup_venv.sh" };

/// `resource_dir/engine/local-ocr-engine[.exe]` (installed app) first, then `<repo>/.venv` python `-m local_ocr`
/// (development, repo = two folders above this crate).
pub fn resolve_engine(resource_dir: Option<&Path>, repo: &Path) -> Result<EngineCmd, String> {
    if let Some(r) = resource_dir {
        let exe = r.join("engine").join(ENGINE);
        if exe.is_file() {
            return Ok(EngineCmd { program: exe, prefix: vec![], cwd: r.join("engine") });
        }
    }
    let py = repo.join(VENV_PYTHON);
    if py.is_file() && repo.join("local_ocr").join("__main__.py").is_file() {
        return Ok(EngineCmd { program: py, prefix: vec!["-m".into(), "local_ocr".into()], cwd: repo.to_path_buf() });
    }
    Err(format!(
        "OCR 엔진을 찾지 못했다. 설치본이면 engine 폴더가 빠졌고, 개발 중이면 {} 에서 {SETUP} 을 먼저 실행하세요.",
        repo.display()
    ))
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct Settings {
    pub out_dir: String,
    pub direction: String,
    pub ollama_url: String,
    pub ppocr_dir: String,
    pub fallback_lang: String,
    /// translate everything read right after reading
    #[serde(default)]
    pub translate: bool,
    /// the small translation model for every language
    #[serde(default)]
    pub translate_fast: bool,
    /// models picked in the window ("" = the engine's default)
    #[serde(default)]
    pub horizontal_model: String,
    #[serde(default)]
    pub translate_model: String,
    #[serde(default)]
    pub translate_model_other: String,
    #[serde(default)]
    pub translate_model_fast: String,
}

/// One text to translate: the image it was read from, the text file `read` wrote, the language ("auto" or a code).
#[derive(Debug, Clone, Deserialize, serde::Serialize)]
pub struct TranslateItem {
    pub file: String,
    pub output: String,
    pub lang: String,
}

/// `--option value` for each value that is given (empty values = engine defaults).
fn options(pairs: &[(&str, &str)]) -> Vec<String> {
    let given = pairs.iter().filter(|(_, v)| !v.trim().is_empty());
    given.flat_map(|(k, v)| [k.to_string(), v.trim().to_string()]).collect()
}

fn model_args(s: &Settings) -> Vec<String> {
    options(&[("--horizontal-model", &s.horizontal_model), ("--translate-model", &s.translate_model),
        ("--translate-model-other", &s.translate_model_other), ("--translate-model-fast", &s.translate_model_fast)])
}

/// Engine options shared by `read`, `translate` and `check`.
pub fn setting_args(s: &Settings) -> Vec<String> {
    let mut a = options(&[("--direction", &s.direction), ("--ollama-url", &s.ollama_url), ("--ppocr-dir", &s.ppocr_dir),
        ("--fallback-lang", &s.fallback_lang)]);
    a.extend(model_args(s));
    if s.translate_fast {
        a.push("--translate-fast".into());
    }
    a
}

/// `read` with the image paths in a list file (UTF-8, one per line): a long folder would not fit the Windows
/// command line (32 767 characters).
pub fn read_args(list_file: &Path, s: &Settings) -> Vec<String> {
    let mut a = job_args("read", list_file, s);
    if s.translate {
        a.push("--translate".into());
    }
    a
}

/// `translate` with a JSON list of TranslateItem: only the text files are used, no image is read again.
pub fn translate_args(list_file: &Path, s: &Settings) -> Vec<String> {
    job_args("translate", list_file, s)
}

fn job_args(cmd: &str, list_file: &Path, s: &Settings) -> Vec<String> {
    let mut a = vec![cmd.to_string(), "--list".into(), list_file.to_string_lossy().to_string()];
    a.push("--out".into());
    a.push(s.out_dir.clone());
    a.push("--jsonl".into());
    a.extend(setting_args(s));
    a
}

/// With the job's models: `unload` only unloads the models it is told about (and the defaults).
pub fn unload_args(s: &Settings) -> Vec<String> {
    let mut a = vec!["unload".to_string()];
    a.extend(options(&[("--ollama-url", &s.ollama_url)]));
    a.extend(model_args(s));
    a
}

pub fn check_args(s: &Settings) -> Vec<String> {
    let mut a = vec!["check".to_string()];
    if !s.out_dir.trim().is_empty() {
        a.push("--out".into());
        a.push(s.out_dir.clone());
    }
    a.extend(setting_args(s));
    a
}

#[derive(Debug, Clone, serde::Serialize, PartialEq)]
pub struct Ended {
    pub code: Option<i32>,
    pub killed: bool,
    pub stderr_tail: String,
}

/// A running `read --jsonl` or `translate --jsonl` process.
pub struct Job {
    stdin: Mutex<Option<ChildStdin>>,
    child: Arc<Mutex<Child>>,
    #[cfg_attr(not(windows), allow(dead_code))]
    pid: u32,
    finished: Arc<AtomicBool>,
    killed: Arc<AtomicBool>,
    stop_requested: AtomicBool,
}

const STDERR_TAIL_LINES: usize = 12;

impl Job {
    /// Start `cmd`; `on_event` gets each engine event, `on_end` runs once after the process has exited and its
    /// output is read.
    pub fn spawn<E, F>(mut cmd: Command, on_event: E, on_end: F) -> std::io::Result<Arc<Job>>
    where
        E: Fn(Value) + Send + 'static,
        F: FnOnce(Ended) + Send + 'static,
    {
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        let mut child = start(cmd)?;
        let stdout = child.stdout.take().expect("piped");
        let stderr = child.stderr.take().expect("piped");
        let stdin = child.stdin.take();
        let pid = child.id();
        let job = Arc::new(Job {
            stdin: Mutex::new(stdin),
            child: Arc::new(Mutex::new(child)),
            pid,
            finished: Arc::new(AtomicBool::new(false)),
            killed: Arc::new(AtomicBool::new(false)),
            stop_requested: AtomicBool::new(false),
        });
        let tail = Arc::new(Mutex::new(VecDeque::<String>::new()));
        let tail_w = tail.clone();
        let err_thread = thread::spawn(move || {
            let mut r = BufReader::new(stderr);
            let mut buf = Vec::new();
            while r.read_until(b'\n', &mut buf).map(|n| n > 0).unwrap_or(false) {
                let line = String::from_utf8_lossy(&buf).trim_end().to_string();
                buf.clear();
                if line.is_empty() {
                    continue;
                }
                let mut t = tail_w.lock().unwrap();
                t.push_back(line);
                if t.len() > STDERR_TAIL_LINES {
                    t.pop_front();
                }
            }
        });
        let (child_w, finished, killed) = (job.child.clone(), job.finished.clone(), job.killed.clone());
        thread::spawn(move || {
            let mut r = BufReader::new(stdout);
            let mut buf = Vec::new();
            loop {
                buf.clear();
                match r.read_until(b'\n', &mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(_) => {
                        if let Some(v) = parse_line(&String::from_utf8_lossy(&buf)) {
                            on_event(v);
                        }
                    }
                }
            }
            // drain anything left so the child never blocks on a full pipe, then reap it
            let _ = r.read_to_end(&mut buf);
            let code = loop {
                if let Ok(Some(st)) = child_w.lock().unwrap().try_wait() {
                    break st.code();
                }
                thread::sleep(Duration::from_millis(50));
            };
            let _ = err_thread.join();
            finished.store(true, Ordering::SeqCst);
            let stderr_tail = tail.lock().unwrap().iter().cloned().collect::<Vec<_>>().join("\n");
            on_end(Ended { code, killed: killed.load(Ordering::SeqCst), stderr_tail });
        });
        Ok(job)
    }

    pub fn is_finished(&self) -> bool {
        self.finished.load(Ordering::SeqCst)
    }

    /// Ask the engine to stop (it cuts the running model request, unloads the model and writes summary.csv).
    /// If it has not exited after `grace`, the process tree is killed.
    pub fn stop(self: &Arc<Self>, grace: Duration) {
        if self.stop_requested.swap(true, Ordering::SeqCst) {
            return;
        }
        if let Some(stdin) = self.stdin.lock().unwrap().as_mut() {
            let _ = stdin.write_all(b"stop\n");
            let _ = stdin.flush();
        }
        let me = self.clone();
        thread::spawn(move || {
            let end = Instant::now() + grace;
            while Instant::now() < end {
                if me.is_finished() {
                    return;
                }
                thread::sleep(Duration::from_millis(100));
            }
            if !me.is_finished() {
                me.kill();
            }
        });
    }

    /// Kill the engine and everything it started (a venv python.exe starts the real interpreter as a child).
    pub fn kill(&self) {
        self.killed.store(true, Ordering::SeqCst);
        #[cfg(windows)]
        {
            let _ = Command::new("taskkill")
                .args(["/PID", &self.pid.to_string(), "/T", "/F"])
                .creation_flags(CREATE_NO_WINDOW)
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
        let _ = self.child.lock().unwrap().kill();
    }
}

/// Run `check` and return its JSON.
pub fn run_check(cmd: Command) -> Result<Value, String> {
    run_json(cmd, &[0])
}

/// Run `unload`; exit code 1 still carries the JSON that names the models it could not unload.
pub fn run_unload(cmd: Command) -> Value {
    run_json(cmd, &[0, 1]).unwrap_or_else(|e| serde_json::json!({"unloaded": [], "failed": [], "error": e}))
}

fn run_json(mut cmd: Command, ok_codes: &[i32]) -> Result<Value, String> {
    cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let out = start(cmd).and_then(Child::wait_with_output).map_err(|e| format!("엔진을 실행하지 못했다: {e}"))?;
    let text = String::from_utf8_lossy(&out.stdout);
    let last = text.lines().rev().find(|l| l.trim_start().starts_with('{'));
    match last.and_then(|l| serde_json::from_str::<Value>(l).ok()) {
        Some(v) if out.status.code().is_some_and(|c| ok_codes.contains(&c)) => Ok(v),
        _ => {
            let err = String::from_utf8_lossy(&out.stderr);
            let tail: Vec<&str> = err.lines().rev().take(6).collect();
            Err(format!(
                "엔진 명령 실패 (코드 {:?}): {}",
                out.status.code(),
                tail.into_iter().rev().collect::<Vec<_>>().join("\n")
            ))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;

    #[test]
    fn parses_engine_events() {
        let v = parse_line(r#"{"type":"progress","done":1,"total":3,"message":"가 끝"}"#).unwrap();
        assert_eq!(v["done"], 1);
        let r = parse_line(
            "{\"type\":\"result\",\"file\":\"C:\\\\자료\\\\a.png\",\"status\":\"done\",\"text\":\"글\",\"loop_replaced\":false}\r\n",
        )
        .unwrap();
        assert_eq!(r["file"], "C:\\자료\\a.png");
        assert_eq!(r["text"], "글"); // extra fields are forwarded as they are
        assert!(parse_line(r#"{"type":"done","summary":"s.csv","stopped":true,"unload_failed":""}"#).is_some());
        assert!(parse_line(r#"{"type":"not_ready","problems":["x"]}"#).is_some());
        assert!(parse_line(r#"{"type":"start","file":"a","model":"m","direction":"vertical"}"#).is_some());
        assert!(parse_line(r#"{"type":"translate_start","file":"a","model":"m","lang":"fr","lang_how":"낱말"}"#).is_some());
        let t = parse_line(r#"{"type":"translate_result","file":"a","translate_status":"check","translation":"글"}"#).unwrap();
        assert_eq!(t["translation"], "글");
        assert!(parse_line(r#"{"type":"translate_result","file":"a"}"#).is_none());
    }

    #[test]
    fn rejects_non_events() {
        for bad in [
            "",
            "Creating model: ('PP-OCRv5_server_det', None)",
            r#"{"type":"progress","done":1}"#,               // missing fields
            r#"{"type":"surprise","x":1}"#,                   // unknown type
            r#"{"done":1,"total":2,"message":"no type"}"#,    // no tag
            r#"{"type":"progress","done":"1","total":2,"message":"m"}"#, // wrong field type
            r#"{"type":"result","file":"a","status":"done""#, // truncated
            r#"[1,2]"#,
        ] {
            assert!(parse_line(bad).is_none(), "accepted: {bad}");
        }
    }

    #[test]
    fn builds_engine_arguments() {
        let s = Settings {
            out_dir: "C:\\결과 폴더".into(),
            direction: "vertical".into(),
            ollama_url: "".into(),
            ppocr_dir: " C:\\모델 ".into(),
            fallback_lang: "auto".into(),
            translate: false,
            translate_fast: false,
            ..Default::default()
        };
        let a = read_args(Path::new("C:\\tmp\\목록.txt"), &s);
        assert_eq!(
            a,
            ["read", "--list", "C:\\tmp\\목록.txt", "--out", "C:\\결과 폴더", "--jsonl", "--direction", "vertical",
                "--ppocr-dir", "C:\\모델", "--fallback-lang", "auto"]
        );
        assert_eq!(unload_args(&Settings { ollama_url: "http://127.0.0.1:1".into(), ..Default::default() }),
            ["unload", "--ollama-url", "http://127.0.0.1:1"]);
        let both = Settings { translate: true, translate_fast: true, ..s.clone() };
        let a = read_args(Path::new("l.txt"), &both);
        assert!(a.contains(&"--translate".to_string()) && a.contains(&"--translate-fast".to_string()));
        let t = translate_args(Path::new("l.json"), &both);
        assert_eq!(t[..3], ["translate", "--list", "l.json"]);
        assert!(t.contains(&"--translate-fast".to_string()) && !t.contains(&"--translate".to_string()));
        assert!(check_args(&both).contains(&"--translate-fast".to_string()));
        let c = check_args(&Settings { out_dir: "".into(), ..s });
        assert_eq!(c[0], "check");
        assert!(!c.contains(&"--out".to_string()));
    }

    #[test]
    fn picked_models_are_passed_on() {
        // as the window sends them; one that is not picked is "" and keeps the engine's default
        let s: Settings = serde_json::from_value(serde_json::json!({
            "out_dir": "o", "direction": "auto", "ollama_url": "http://127.0.0.1:1", "ppocr_dir": "", "fallback_lang": "auto",
            "horizontal_model": "eye:7b", "translate_model": "", "translate_model_fast": "f:1b", "translate_model_other": "o:1b"
        }))
        .unwrap();
        let models = ["--horizontal-model", "eye:7b", "--translate-model-other", "o:1b", "--translate-model-fast", "f:1b"];
        let l = Path::new("l.txt");
        for a in [read_args(l, &s), translate_args(l, &s), check_args(&s)] {
            assert!(a.windows(models.len()).any(|w| w == models), "{a:?}");
        }
        // after a kill the engine's own unload must know the picked models too
        assert_eq!(unload_args(&s), [&["unload", "--ollama-url", "http://127.0.0.1:1"], &models[..]].concat());
    }

    fn shell(script: &str) -> Command {
        let (program, args): (_, &[&str]) =
            if cfg!(windows) { ("powershell", &["-NoProfile", "-NonInteractive", "-Command"]) } else { ("bash", &["-c"]) };
        let mut c = Command::new(program);
        c.args(args).arg(script);
        c
    }

    #[test]
    fn failed_unload_keeps_the_model_names() {
        let print = if cfg!(windows) { "" } else { "echo " };
        let c = shell(&format!(r#"{print}'{{"unloaded":[],"failed":["m:7b"],"error":""}}'; exit 1"#));
        assert_eq!(run_unload(c)["failed"][0], "m:7b");
        assert!(!run_unload(shell("exit 3"))["error"].as_str().unwrap().is_empty());
    }

    #[test]
    fn resolves_bundled_engine_before_venv() {
        let tmp = std::env::temp_dir().join(format!("locr-resolve-{}", std::process::id()));
        let res = tmp.join("res");
        let repo = tmp.join("repo");
        std::fs::create_dir_all(res.join("engine")).unwrap();
        std::fs::create_dir_all(repo.join(VENV_PYTHON).parent().unwrap()).unwrap();
        std::fs::create_dir_all(repo.join("local_ocr")).unwrap();
        std::fs::write(repo.join(VENV_PYTHON), b"").unwrap();
        std::fs::write(repo.join("local_ocr/__main__.py"), b"").unwrap();
        let dev = resolve_engine(Some(&res), &repo).unwrap();
        assert_eq!(dev.prefix, vec!["-m", "local_ocr"]);
        std::fs::write(res.join("engine").join(ENGINE), b"").unwrap();
        let bundled = resolve_engine(Some(&res), &repo).unwrap();
        assert!(bundled.program.ends_with(Path::new("engine").join(ENGINE)) && bundled.prefix.is_empty());
        assert!(resolve_engine(None, &tmp.join("nothing")).is_err());
        let _ = std::fs::remove_dir_all(&tmp);
    }

    /// A fake engine (PowerShell, or bash on Linux): prints a start event, then waits for a stdin line. With `obey` it answers
    /// `stop` with a done(stopped) event and exits 1; without it, it ignores stdin and sleeps.
    fn fake_engine(obey: bool) -> Command {
        #[cfg(not(windows))]
        let script = if obey {
            r#"echo '{"type":"start","file":"a.png","model":"m","direction":"vertical"}'; echo 'log line from a library'; read -r l; if [ "$l" = stop ]; then echo '{"type":"done","summary":"s.csv","stopped":true,"unload_failed":""}'; exit 1; fi; exit 5"#
        } else {
            r#"echo '{"type":"start","file":"a.png","model":"m","direction":"vertical"}'; echo stuck >&2; exec sleep 60"#
        };
        #[cfg(windows)]
        let script = if obey {
            r#"[Console]::Out.WriteLine('{"type":"start","file":"a.png","model":"m","direction":"vertical"}'); [Console]::Out.WriteLine('log line from a library'); $l = [Console]::In.ReadLine(); if ($l -eq 'stop') { [Console]::Out.WriteLine('{"type":"done","summary":"s.csv","stopped":true,"unload_failed":""}'); exit 1 }; exit 5"#
        } else {
            r#"[Console]::Out.WriteLine('{"type":"start","file":"a.png","model":"m","direction":"vertical"}'); [Console]::Error.WriteLine('stuck'); Start-Sleep -Seconds 60"#
        };
        shell(script)
    }

    fn run_fake(obey: bool, grace: Duration) -> (Vec<Value>, Ended, Duration) {
        let (tx, rx) = mpsc::channel();
        let (etx, erx) = mpsc::channel();
        let job = Job::spawn(fake_engine(obey), move |v| tx.send(v).unwrap(), move |e| etx.send(e).unwrap()).unwrap();
        let first = rx.recv_timeout(Duration::from_secs(30)).expect("start event");
        assert_eq!(first["type"], "start");
        let t0 = Instant::now();
        job.stop(grace);
        job.stop(grace); // a second press does nothing more
        let ended = erx.recv_timeout(Duration::from_secs(30)).expect("ended");
        let mut evs = vec![first];
        evs.extend(rx.try_iter());
        assert!(job.is_finished());
        (evs, ended, t0.elapsed())
    }

    #[test]
    fn stop_line_ends_an_obedient_engine_without_killing() {
        let (evs, ended, _) = run_fake(true, Duration::from_secs(20));
        let types: Vec<&str> = evs.iter().map(|e| e["type"].as_str().unwrap()).collect();
        assert_eq!(types, ["start", "done"]); // the log line was not forwarded
        assert_eq!(evs[1]["stopped"], true);
        assert_eq!(ended, Ended { code: Some(1), killed: false, stderr_tail: String::new() });
    }

    #[test]
    fn engine_ignoring_stop_is_killed_after_grace() {
        let (_, ended, took) = run_fake(false, Duration::from_millis(1500));
        assert!(ended.killed);
        assert_ne!(ended.code, Some(0));
        assert!(ended.stderr_tail.contains("stuck"));
        assert!(took >= Duration::from_millis(1400) && took < Duration::from_secs(20), "{took:?}");
    }
}
