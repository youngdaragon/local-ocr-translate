//! Window for the local-only OCR engine. The webview only loads the files bundled with the app (CSP in
//! tauri.conf.json, navigation and new windows refused here); all model work happens in the Python engine process.

pub mod engine;
mod job;
#[cfg(target_os = "linux")]
pub mod offline;
mod paths;

use engine::{EngineCmd, Settings};
use job::{AppState, STOP_GRACE};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use tauri::{AppHandle, Emitter, Manager, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};

fn engine_cmd(app: &AppHandle) -> Result<EngineCmd, String> {
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let res = app.path().resource_dir().ok();
    engine::resolve_engine(res.as_deref(), &repo)
}

/// The folder the user started the app from. An AppImage changes to its own folder first and leaves the user's in OWD.
fn start_dir() -> PathBuf {
    #[cfg(target_os = "linux")]
    if let (Some(dir), Some(_)) = (std::env::var_os("OWD"), std::env::var_os("APPDIR")) {
        return dir.into();
    }
    std::env::current_dir().unwrap_or_default()
}

/// Files or folders given on the command line (dropped onto the exe), added when the window opens.
#[tauri::command]
fn initial_paths() -> Vec<String> {
    paths::path_args(std::env::args(), &start_dir())
}

#[tauri::command]
fn expand_paths(paths: Vec<String>) -> Value {
    let (files, skipped) = paths::expand_paths(&paths);
    json!({ "files": files, "skipped": skipped.into_iter().map(|(p, r)| json!({"path": p, "reason": r})).collect::<Vec<_>>() })
}

#[tauri::command]
async fn check(app: AppHandle, mut settings: Settings) -> Result<Value, String> {
    let cmd = engine_cmd(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        // a network output folder is reported here and not handed on: the engine would open a link to resolve it
        let net = paths::network_reason(&settings.out_dir);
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

/// WebView2 (Chromium) switches so the webview itself does not reach the network: Tauri's defaults (first three
/// features) plus no background services, a resolver that resolves nothing but localhost, and a dead proxy for any
/// request that is not loopback. The app's pages (http://tauri.localhost) and IPC (http://ipc.localhost) are served
/// inside the process, not over the network. WebKitGTK ignores them: see offline.rs for Linux.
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
    // in development the page itself comes from the Vite server over TCP
    #[cfg(target_os = "linux")]
    if !tauri::is_dev() {
        if let Err(e) = offline::lock() {
            eprintln!("네트워크 차단(seccomp)을 걸지 못해 시작하지 않는다: {e}");
            std::process::exit(1);
        }
    }
    // the single-instance plugin hands the current folder to the first window; WebKitGTK in an AppImage needs the
    // AppImage's own folder again when the window is made
    #[cfg(target_os = "linux")]
    let own_dir = std::env::current_dir().ok();
    #[cfg(target_os = "linux")]
    let _ = std::env::set_current_dir(start_dir());
    tauri::Builder::default()
        // one window at a time: two would send two models to the GPU. A second start hands its paths to the first.
        .plugin(tauri_plugin_single_instance::init(|app, args, cwd| {
            let paths = paths::path_args(args, Path::new(&cwd));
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
        .invoke_handler(tauri::generate_handler![initial_paths, expand_paths, check, job::start_job, job::start_translate,
            job::stop_job, paths::read_image, paths::reveal])
        .setup(move |app| {
            #[cfg(target_os = "linux")]
            if let Some(dir) = own_dir {
                std::env::set_current_dir(dir)?;
            }
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()));
            #[cfg(target_os = "linux")]
            let window = if tauri::is_dev() { window } else { window.proxy_url(Url::parse(offline::DEAD_PROXY)?) };
            window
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
}
