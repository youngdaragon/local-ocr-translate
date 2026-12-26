//! Window for the local-only OCR engine. The webview only loads the files bundled with the app (CSP in
//! tauri.conf.json, navigation and new windows refused here); all model work happens in the Python engine process.

pub mod engine;

use base64::Engine as _;
use engine::{EngineCmd, Job, Settings, TranslateItem};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, State, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};

/// How long a stopped engine may take to cut the model request, unload the model and write summary.csv.
/// A loop replacement in progress (PP-OCRv5 on the CPU, twice in auto language) is not interruptible.
const STOP_GRACE: Duration = Duration::from_secs(180);

/// `job` stays set until the engine has exited and, after a forced kill, its model has been unloaded. Both fields are
/// behind one lock, so a close request either sees the job (and the job's end exits the app) or sees none.
#[derive(Default)]
struct Running {
    job: Option<Arc<Job>>,
    closing: bool,
    /// a start is under way (before the engine process exists)
    starting: bool,
    /// stop was pressed during that start
    cancelled: bool,
    /// an engine's model could not be unloaded: retry with the same settings (the same Ollama address) before the
    /// next run loads another one
    model_left: Option<Settings>,
}

fn unload_ok(r: &Value) -> bool {
    r["error"] == "" && r["failed"].as_array().is_some_and(|f| f.is_empty())
}

/// The engine's last event (done, or error) says it could not unload its model.
fn left_loaded(ev: &Value) -> bool {
    ev["unload_failed"].as_str().is_some_and(|m| !m.is_empty())
}

#[derive(Default)]
struct AppState(Mutex<Running>);

fn engine_cmd(app: &AppHandle) -> Result<EngineCmd, String> {
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let res = app.path().resource_dir().ok();
    engine::resolve_engine(res.as_deref(), &repo)
}

/// Files or folders given on the command line (dropped onto the exe), added when the window opens.
#[tauri::command]
fn initial_paths() -> Vec<String> {
    path_args(std::env::args(), &std::env::current_dir().unwrap_or_default())
}

/// Path arguments, relative ones resolved against the folder that process was started in.
fn path_args(args: impl IntoIterator<Item = String>, cwd: &Path) -> Vec<String> {
    args.into_iter().skip(1).filter(|a| !a.starts_with('-')).map(|a| cwd.join(a).to_string_lossy().to_string()).collect()
}

#[tauri::command]
fn expand_paths(paths: Vec<String>) -> Value {
    let (files, skipped) = engine::expand_paths(&paths);
    json!({ "files": files, "skipped": skipped.into_iter().map(|(p, r)| json!({"path": p, "reason": r})).collect::<Vec<_>>() })
}

#[tauri::command]
async fn check(app: AppHandle, mut settings: Settings) -> Result<Value, String> {
    let cmd = engine_cmd(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        // a network output folder is reported here and not handed on: the engine would open a link to resolve it
        let net = engine::network_reason(&settings.out_dir);
        if net.is_some() {
            settings.out_dir.clear();
        }
        let mut rep = engine::run_check(cmd.command(&engine::check_args(&settings)))?;
        if let (Some(why), Some(problems)) = (net, rep["problems"].as_array_mut()) {
            problems.push(json!(format!("결과 폴더는 이 PC 안이어야 한다: {why}")));
            rep["ready"] = json!(false);
        }
        Ok(rep)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Output folder as the engine will use it: a full local path (a relative one would be resolved against a
/// different working folder by the engine and by Explorer).
fn check_out_dir(out: &str) -> Result<(), String> {
    let out = out.trim();
    if out.is_empty() {
        return Err("결과를 저장할 폴더를 고르세요".into());
    }
    if !Path::new(out).is_absolute() {
        return Err(format!("결과 폴더는 전체 경로로 적어야 한다 (예: C:\\자료\\OCR 결과): {out}"));
    }
    match engine::network_reason(out) {
        Some(why) => Err(format!("결과 폴더는 이 PC 안이어야 한다: {why}")),
        None => Ok(()),
    }
}

#[tauri::command(async)]
fn start_job(app: AppHandle, state: State<'_, AppState>, files: Vec<String>, settings: Settings) -> Result<(), String> {
    if files.is_empty() {
        return Err("읽을 이미지가 없다".into());
    }
    launch(app, state, &files, files.join("\n"), engine::read_args, settings)
}

/// Translate texts that were already read; the images are not read again.
#[tauri::command(async)]
fn start_translate(app: AppHandle, state: State<'_, AppState>, items: Vec<TranslateItem>, settings: Settings) -> Result<(), String> {
    if items.is_empty() {
        return Err("번역할 글이 없다".into());
    }
    let outputs: Vec<String> = items.iter().map(|i| i.output.clone()).collect();
    let list = serde_json::to_string(&items).map_err(|e| e.to_string())?;
    launch(app, state, &outputs, list, engine::translate_args, settings)
}

/// Start the engine on a list file (`list` is its content, `inputs` the paths in it) as the one running job.
fn launch(app: AppHandle, state: State<'_, AppState>, inputs: &[String], list_text: String,
    args: fn(&Path, &Settings) -> Vec<String>, settings: Settings) -> Result<(), String> {
    check_out_dir(&settings.out_dir)?;
    if let Some(why) = inputs.iter().find_map(|f| engine::network_reason(f)) {
        return Err(why);
    }
    let engine = engine_cmd(&app)?;
    let left = {
        let mut running = state.0.lock().unwrap();
        if running.job.is_some() || running.starting || running.closing {
            return Err("이미 다른 작업을 하는 중이다".into());
        }
        running.starting = true;
        running.cancelled = false;
        running.model_left.clone()
    };
    let started = start_engine(&app, &state, engine, left, list_text, args, settings);
    state.0.lock().unwrap().starting = false;
    started
}

/// The slow part of a start. The lock is not held while a left-over model is unloaded (up to a minute), so the window
/// can be closed meanwhile.
fn start_engine(app: &AppHandle, state: &State<'_, AppState>, engine: EngineCmd, left: Option<Settings>, list_text: String,
    args: fn(&Path, &Settings) -> Vec<String>, settings: Settings) -> Result<(), String> {
    if let Some(old) = left {
        let r = engine::run_unload(engine.command(&engine::unload_args(&old)));
        if !unload_ok(&r) {
            return Err(format!("지난번에 올린 모델을 내리지 못해 시작하지 않았다. ollama ps 로 확인하고 ollama stop 으로 내리세요. {}",
                r["error"].as_str().unwrap_or("")));
        }
        state.0.lock().unwrap().model_left = None;
    }
    let tmp = std::env::temp_dir();
    if let Some(why) = engine::network_reason(&tmp.to_string_lossy()) {
        return Err(format!("임시 폴더(TEMP)가 이 PC 밖이다: {why}"));
    }
    let list = tmp.join(format!("local-ocr-list-{}-{}.txt", std::process::id(), now_ms()));
    std::fs::write(&list, list_text).map_err(|e| format!("목록 파일을 쓰지 못했다: {e}"))?;
    let cmd = engine.command(&args(&list, &settings));
    let (a1, a2, list_end) = (app.clone(), app.clone(), list.clone());
    let unload_failed = Arc::new(AtomicBool::new(false));
    let failed_w = unload_failed.clone();
    let mut running = state.0.lock().unwrap();
    if running.closing || running.cancelled {
        let _ = std::fs::remove_file(&list);
        return Err("시작하기 전에 중단했다".into());
    }
    let job = Job::spawn(
        cmd,
        move |ev| {
            if left_loaded(&ev) {
                failed_w.store(true, Ordering::SeqCst);
            }
            let _ = a1.emit("engine", ev);
        },
        move |ended| {
            let _ = std::fs::remove_file(&list_end);
            let mut ev = serde_json::to_value(&ended).unwrap_or_default();
            ev["type"] = json!("ended");
            let mut left = unload_failed.load(Ordering::SeqCst);
            if ended.killed {
                // the engine could not unload its model itself: do it now (only this app's models, if loaded)
                ev["unload"] = engine::run_unload(engine.command(&engine::unload_args(&settings)));
                left = !unload_ok(&ev["unload"]);
            }
            let closing = {
                let st = a2.state::<AppState>();
                let mut running = st.0.lock().unwrap();
                running.job = None;
                running.model_left = left.then_some(settings);
                running.closing
            };
            let _ = a2.emit("engine", ev);
            if closing {
                a2.exit(0);
            }
        },
    )
    .map_err(|e| {
        let _ = std::fs::remove_file(&list);
        format!("엔진을 시작하지 못했다: {e}")
    })?;
    running.job = Some(job);
    Ok(())
}

fn now_ms() -> u128 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0)
}

#[tauri::command]
fn stop_job(state: State<'_, AppState>) {
    let mut running = state.0.lock().unwrap();
    match running.job.as_ref() {
        Some(j) => j.stop(STOP_GRACE),
        None => running.cancelled = running.starting,
    }
}

/// An image for the preview, as a data: URL (the CSP allows no file or asset URLs). TIFF, which WebView2 cannot
/// show, is converted to PNG here.
#[tauri::command]
fn read_image(path: String) -> Result<String, String> {
    if let Some(why) = engine::network_reason(&path) {
        return Err(why);
    }
    let p = Path::new(&path);
    let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase();
    let mime = match ext.as_str() {
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "bmp" => "image/bmp",
        "gif" => "image/gif",
        "webp" => "image/webp",
        "tif" | "tiff" => {
            let img = image::open(p).map_err(|e| format!("TIFF 를 열 수 없다: {e}"))?;
            let mut png = std::io::Cursor::new(Vec::new());
            img.write_to(&mut png, image::ImageFormat::Png).map_err(|e| e.to_string())?;
            return Ok(format!("data:image/png;base64,{}", base64::engine::general_purpose::STANDARD.encode(png.into_inner())));
        }
        _ => return Err("이미지 파일이 아니다".into()),
    };
    let data = std::fs::read(p).map_err(|e| format!("열 수 없다: {e}"))?;
    Ok(format!("data:{mime};base64,{}", base64::engine::general_purpose::STANDARD.encode(data)))
}

/// Explorer wants the quotes around the path only: the usual quoting of the whole argument ("/select,C:\\a b.txt")
/// makes it open Documents instead.
fn select_arg(p: &Path) -> String {
    format!("/select,\"{}\"", p.display())
}

/// Show a folder (or a file inside its folder) in Explorer.
#[tauri::command]
fn reveal(path: String) -> Result<(), String> {
    let p = Path::new(&path);
    if !p.is_absolute() {
        return Err(format!("전체 경로가 아니다: {path}"));
    }
    if let Some(why) = engine::network_reason(&path) {
        return Err(why);
    }
    let mut c = std::process::Command::new("explorer.exe");
    if p.is_dir() {
        c.arg(p);
    } else if p.is_file() {
        use std::os::windows::process::CommandExt;
        c.raw_arg(select_arg(p));
    } else {
        return Err(format!("없는 경로다: {path}"));
    }
    c.spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// WebView2 (Chromium) switches so the webview itself does not reach the network: Tauri's defaults (first three
/// features) plus no background services, a resolver that resolves nothing but localhost, and a dead proxy for any
/// request that is not loopback. The app's pages (http://tauri.localhost) and IPC (http://ipc.localhost) are served
/// inside the process, not over the network.
const WEBVIEW_ARGS: &str = concat!(
    "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection,AutofillServerCommunication,",
    "OptimizationHints,MediaRouter,Translate ",
    "--disable-background-networking --disable-component-update --disable-domain-reliability --disable-sync ",
    "--no-pings --disable-client-side-phishing-detection --no-first-run --metrics-recording-only ",
    "--host-resolver-rules=\"MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1\" ",
    "--proxy-server=http://127.0.0.1:9"
);

/// Only the app's own pages: tauri://localhost (http://tauri.localhost on Windows), and the Vite server in dev.
fn local_page(url: &Url) -> bool {
    match (url.scheme(), url.host_str()) {
        ("tauri", _) => true,
        ("http" | "https", Some("tauri.localhost")) => true,
        ("http", Some("127.0.0.1")) if tauri::is_dev() => url.port() == Some(5173),
        _ => false,
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        // one window at a time: two would send two models to the GPU. A second start hands its paths to the first.
        .plugin(tauri_plugin_single_instance::init(|app, args, cwd| {
            let paths = path_args(args, Path::new(&cwd));
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.set_focus();
            }
            if !paths.is_empty() {
                let _ = app.emit("open-paths", paths);
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState::default())
        .invoke_handler(tauri::generate_handler![initial_paths, expand_paths, check, start_job, start_translate, stop_job, read_image, reveal])
        .setup(|app| {
            WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("로컬 OCR")
                .inner_size(1280.0, 820.0)
                .min_inner_size(960.0, 620.0)
                .additional_browser_args(WEBVIEW_ARGS)
                .on_navigation(local_page)
                .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
                .build()?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                // a running engine is stopped first, so the model it loaded is unloaded from the GPU
                let app = window.app_handle();
                let st = app.state::<AppState>();
                let mut running = st.0.lock().unwrap();
                if let Some(j) = running.job.clone() {
                    api.prevent_close();
                    running.closing = true;
                    drop(running);
                    let _ = app.emit("closing", ());
                    j.stop(STOP_GRACE);
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_local_pages_are_allowed() {
        for ok in ["tauri://localhost/index.html", "http://tauri.localhost/", "https://tauri.localhost/x"] {
            assert!(local_page(&Url::parse(ok).unwrap()), "{ok}");
        }
        for bad in ["https://example.com/", "http://tauri.localhost.evil.com/", "file:///C:/x.html", "http://8.8.8.8/",
            "data:text/html,hi", "about:blank"] {
            assert!(!local_page(&Url::parse(bad).unwrap()), "{bad}");
        }
    }

    #[test]
    fn a_model_the_engine_could_not_unload_is_noticed() {
        assert!(left_loaded(&json!({"type": "done", "summary": "s", "stopped": false, "unload_failed": "gemma4:latest"})));
        assert!(left_loaded(&json!({"type": "error", "message": "m", "unload_failed": "gemma4:latest"})));
        assert!(!left_loaded(&json!({"type": "done", "summary": "s", "stopped": true, "unload_failed": ""})));
        assert!(!left_loaded(&json!({"type": "result", "file": "a", "status": "done"})));
    }

    #[test]
    fn explorer_gets_a_path_with_spaces_in_its_own_quotes() {
        assert_eq!(select_arg(Path::new("C:\\OCR 결과\\a b.txt")), "/select,\"C:\\OCR 결과\\a b.txt\"");
    }

    #[test]
    fn relative_arguments_use_the_callers_folder() {
        let a = ["app.exe", "a.png", "--flag", "D:\\b.png"].map(String::from);
        assert_eq!(path_args(a, Path::new("C:\\자료")), ["C:\\자료\\a.png", "D:\\b.png"]);
    }

    #[test]
    fn output_folder_must_be_a_full_local_path() {
        assert!(check_out_dir("").is_err());
        assert!(check_out_dir("결과").unwrap_err().contains("전체 경로"));
        assert!(check_out_dir("\\\\nas\\공유\\결과").unwrap_err().contains("네트워크"));
        assert!(check_out_dir(&std::env::temp_dir().join("결과").to_string_lossy()).is_ok());
    }

    #[test]
    fn tiff_preview_is_converted_to_png() {
        let p = std::env::temp_dir().join(format!("locr-미리보기-{}.tif", std::process::id()));
        image::RgbImage::from_pixel(4, 3, image::Rgb([200, 10, 10])).save(&p).unwrap();
        let url = read_image(p.to_string_lossy().to_string()).unwrap();
        let _ = std::fs::remove_file(&p);
        assert!(url.starts_with("data:image/png;base64,"));
        assert!(read_image("C:\\x\\a.txt".into()).is_err());
    }
}
