//! Linux: a real webview tries to reach a server on this PC, which stands for any address. Without the lock it gets
//! there (so the probe works); with the seccomp filter alone, or the dead proxy alone, nothing arrives. Needs a display.

#[cfg(not(target_os = "linux"))]
fn main() {}

#[cfg(target_os = "linux")]
fn main() {
    use std::net::TcpListener;
    use std::process::Command;
    if let Ok(mode) = std::env::var("PROBE_MODE") {
        return probe(&mode, &std::env::var("PROBE_ADDR").unwrap());
    }
    for (mode, reached) in [("open", true), ("seccomp", false), ("proxy", false)] {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        server.set_nonblocking(true).unwrap();
        let out = Command::new(std::env::current_exe().unwrap())
            .env("PROBE_MODE", mode)
            .env("PROBE_ADDR", server.local_addr().unwrap().to_string())
            .output()
            .unwrap();
        // connections wait in the listener's queue until they are counted here
        let connections = server.incoming().take_while(|c| c.is_ok()).count();
        let text = String::from_utf8_lossy(&out.stdout);
        println!("{mode}: {connections} connections, page said {:?}", text.trim());
        assert!(text.contains("tried all"), "{mode}: the page did not run: {}", String::from_utf8_lossy(&out.stderr));
        assert_eq!(connections > 0, reached, "{mode}");
    }
}

#[cfg(target_os = "linux")]
fn probe(mode: &str, addr: &str) {
    use local_ocr_app_lib::offline;
    use tauri::{http::Response, Url, WebviewUrl, WebviewWindowBuilder};
    if mode == "seccomp" {
        offline::lock().unwrap();
    }
    // no CSP here: only the layer under test may stop the requests. Nothing answers, so each try has a time limit.
    let page = format!(
        r#"<!doctype html><title>probe</title><script>
        const wait = new Promise((r) => setTimeout(r, 3000));
        const image = new Promise((r) => {{ const i = new Image(); i.onload = i.onerror = r; i.src = "http://{addr}/i.png"; }});
        const socket = new Promise((r) => {{ const s = new WebSocket("ws://{addr}/"); s.onopen = s.onerror = r; }}).catch(() => 0);
        const request = fetch("http://{addr}/f", {{ mode: "no-cors" }}).catch(() => 0);
        Promise.race([wait, Promise.all([image, socket, request])]).then(() => {{ document.title = "tried all"; }});
        </script>"#
    );
    let proxy = mode == "proxy";
    tauri::Builder::default()
        .register_uri_scheme_protocol("probe", move |_, _| {
            Response::builder().header("Content-Type", "text/html").body(page.clone().into_bytes()).unwrap()
        })
        .setup(move |app| {
            let window =
                WebviewWindowBuilder::new(app, "probe", WebviewUrl::CustomProtocol(Url::parse("probe://localhost/")?));
            let window = if proxy { window.proxy_url(Url::parse(offline::DEAD_PROXY)?) } else { window };
            window
                .on_document_title_changed(|_, title| {
                    if title == "tried all" {
                        println!("{title}");
                        std::process::exit(0);
                    }
                })
                .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .unwrap();
}
