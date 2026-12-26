//! The one running job (reading or translating): start, stop, and unloading a model the engine left behind.

use crate::engine::{self, EngineCmd, Job, Settings, TranslateItem};
use crate::paths::{check_out_dir, network_reason};
use serde_json::{json, Value};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, State};

/// How long a stopped engine may take to cut the model request, unload the model and write summary.csv.
/// A loop replacement in progress (PP-OCRv5 on the CPU, twice in auto language) is not interruptible.
pub const STOP_GRACE: Duration = Duration::from_secs(180);

/// `job` stays set until the engine has exited and, after a forced kill, its model has been unloaded. Both fields are
/// behind one lock, so a close request either sees the job (and the job's end exits the app) or sees none.
#[derive(Default)]
pub struct Running {
    pub job: Option<Arc<Job>>,
    pub closing: bool,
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
pub struct AppState(pub Mutex<Running>);

#[tauri::command(async)]
pub fn start_job(app: AppHandle, state: State<'_, AppState>, files: Vec<String>, settings: Settings) -> Result<(), String> {
    if files.is_empty() {
        return Err("읽을 이미지가 없다".into());
    }
    launch(app, state, &files, files.join("\n"), engine::read_args, settings)
}

/// Translate texts that were already read; the images are not read again.
#[tauri::command(async)]
pub fn start_translate(app: AppHandle, state: State<'_, AppState>, items: Vec<TranslateItem>, settings: Settings) -> Result<(), String> {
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
    if let Some(why) = inputs.iter().find_map(|f| network_reason(f)) {
        return Err(why);
    }
    let engine = crate::engine_cmd(&app)?;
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
    if let Some(why) = network_reason(&tmp.to_string_lossy()) {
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
pub fn stop_job(state: State<'_, AppState>) {
    let mut running = state.0.lock().unwrap();
    match running.job.as_ref() {
        Some(j) => j.stop(STOP_GRACE),
        None => running.cancelled = running.starting,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_model_the_engine_could_not_unload_is_noticed() {
        assert!(left_loaded(&json!({"type": "done", "summary": "s", "stopped": false, "unload_failed": "gemma4:latest"})));
        assert!(left_loaded(&json!({"type": "error", "message": "m", "unload_failed": "gemma4:latest"})));
        assert!(!left_loaded(&json!({"type": "done", "summary": "s", "stopped": true, "unload_failed": ""})));
        assert!(!left_loaded(&json!({"type": "result", "file": "a", "status": "done"})));
    }
}
