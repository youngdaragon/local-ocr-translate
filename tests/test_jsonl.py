"""Machine-readable engine modes used by the Tauri window: `read --jsonl` (events on stdout, stop on stdin) and `check`."""
import json
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

import test_direction
from test_cli_read import fake_ppocr_dir, fake_server  # noqa: F401 (fixtures)
from test_ollama import FakeOllama

from local_ocr import engine

ROOT = Path(__file__).resolve().parents[1]


def _start(args):
    return subprocess.Popen([sys.executable, "-m", "local_ocr", *args], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _events(proc, until="done", timeout=60):
    """Read JSON lines until an event of type `until` (or EOF). Stdin stays open (closing it means stop)."""
    out, end = [], time.monotonic() + timeout
    for line in proc.stdout:
        ev = json.loads(line.decode("utf-8"))
        out.append(ev)
        if ev["type"] == until or time.monotonic() > end:
            break
    return out


def _image(folder, name="가로 글.png"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    Image.fromarray(test_direction.render_horizontal()).save(p)
    return p


def test_jsonl_events_for_one_image(tmp_path, fake_server, fake_ppocr_dir):
    img = _image(tmp_path / "한글 폴더")
    out = tmp_path / "결과"
    p = _start(["read", str(img), "--out", str(out), "--direction", "horizontal", "--jsonl",
                "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)])
    evs = _events(p)
    p.stdin.close()
    assert p.wait(30) == 0
    types = [e["type"] for e in evs]
    assert types[-1] == "done" and "progress" in types
    start = next(e for e in evs if e["type"] == "start")
    res = next(e for e in evs if e["type"] == "result")
    assert start["file"] == str(img) and start["model"] == "qwen2.5vl:7b"
    assert types.index("start") < types.index("result")
    assert res["file"] == str(img) and res["status"] == "done" and res["text"] == "한글 텍스트"
    assert res["direction"] == "horizontal(지정)" and Path(res["output"]).read_text(encoding="utf-8") == "한글 텍스트"
    assert evs[-1]["stopped"] is False and Path(evs[-1]["summary"]).is_file()
    # stdout carries only JSON (log lines, if any, go to stderr)
    assert p.stdout.read() == b""


def test_jsonl_stop_line_stops_the_running_model(tmp_path, fake_server, fake_ppocr_dir):
    FakeOllama.mode = "slow"  # streams one piece, then hangs 5 s
    img = _image(tmp_path / "in")
    p = _start(["read", str(img), "--out", str(tmp_path / "o"), "--direction", "horizontal", "--jsonl",
                "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)])
    _events(p, until="start")
    time.sleep(0.5)
    t0 = time.monotonic()
    p.stdin.write(b"stop\n")
    p.stdin.flush()
    evs = _events(p)
    assert p.wait(30) == 1
    assert time.monotonic() - t0 < 4  # did not wait for the 5 s stream
    assert evs[-1]["type"] == "done" and evs[-1]["stopped"] is True
    assert not any(e["type"] == "result" and e["status"] == "done" for e in evs)
    # the model was still unloaded after the stop
    assert ("/api/generate", {"model": "qwen2.5vl:7b", "keep_alive": 0}) in FakeOllama.requests


def test_jsonl_stdin_eof_means_stop(tmp_path, fake_server, fake_ppocr_dir):
    """The window process went away (pipe closed): the engine stops and unloads instead of running on."""
    FakeOllama.mode = "slow"
    img = _image(tmp_path / "in")
    p = _start(["read", str(img), "--out", str(tmp_path / "o"), "--direction", "horizontal", "--jsonl",
                "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)])
    _events(p, until="start")
    p.stdin.close()
    evs = _events(p)
    assert p.wait(30) == 1 and evs[-1]["stopped"] is True


def test_jsonl_not_ready(tmp_path, fake_server, fake_ppocr_dir):
    img = _image(tmp_path / "in")
    p = _start(["read", str(img), "--out", str(tmp_path / "o"), "--jsonl",  # auto needs the vertical model too
                "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)])
    evs = _events(p, until="not_ready")
    p.stdin.close()
    assert p.wait(30) == 2
    assert evs[-1]["type"] == "not_ready"
    assert any(f"ollama pull {engine.VERTICAL_MODEL}" in x for x in evs[-1]["problems"])


def test_jsonl_skipped_and_no_images(tmp_path, fake_server, fake_ppocr_dir):
    txt = tmp_path / "a.txt"
    txt.write_text("x")
    p = _start(["read", str(txt), "--out", str(tmp_path / "o"), "--jsonl", "--ollama-url", fake_server])
    evs = _events(p, until="error")
    p.stdin.close()
    assert p.wait(30) == 2
    assert evs[0]["type"] == "skipped" and evs[0]["path"] == str(txt)
    assert evs[-1]["type"] == "error"


def _check(args):
    r = subprocess.run([sys.executable, "-m", "local_ocr", "check", *args], cwd=ROOT, capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout.decode("utf-8"))


def test_check_reports_models_and_ppocr(tmp_path, fake_server):
    rep = _check(["--ollama-url", fake_server, "--ppocr-dir", str(tmp_path / "없는 폴더")])
    assert rep["ready"] is False
    assert rep["ollama"]["running"] is True
    by_role = {m["role"]: m for m in rep["models"]}
    assert by_role["horizontal"]["present"] is True and by_role["horizontal"]["name"] == "qwen2.5vl:7b"
    assert by_role["vertical"]["present"] is False
    assert by_role["vertical"]["install"] == f"ollama pull {engine.VERTICAL_MODEL}"
    assert "korean_PP-OCRv5_mobile_rec" in rep["ppocr"]["missing"] and rep["ppocr"]["root"] == str(tmp_path / "없는 폴더")
    assert rep["ppocr"]["available"] == [] and "PP-OCRv5_server_rec" in rep["ppocr"]["install"]  # a command to copy
    assert "korean" not in rep["ppocr"]["install"] and "korean" in rep["ppocr"]["install_korean"]  # Korean apart
    assert rep["problems"] and not any("PP-OCRv5" in x for x in rep["problems"])  # only the missing vertical model


def test_check_ready_without_korean_ppocr_model(tmp_path, fake_server):
    root = tmp_path / "모델"
    for n in ("PP-OCRv5_server_det", "PP-OCRv5_server_rec"):
        (root / n).mkdir(parents=True)
        for f in ("inference.yml", "inference.pdiparams", "inference.json"):
            (root / n / f).write_text("x")
    rep = _check(["--ollama-url", fake_server, "--ppocr-dir", str(root), "--direction", "horizontal"])
    assert rep["ready"] is True and rep["problems"] == []
    assert rep["ppocr"]["missing"] == ["korean_PP-OCRv5_mobile_rec"] and rep["ppocr"]["available"] == ["ch"]
    assert rep["ppocr"]["install"] == "" and "korean" in rep["ppocr"]["install_korean"]
    assert "PP-OCRv5_server_rec" not in rep["ppocr"]["install_korean"]


def test_check_only_needed_models_and_ready(tmp_path, fake_server, fake_ppocr_dir):
    rep = _check(["--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir), "--direction", "horizontal"])
    assert [m["role"] for m in rep["models"]] == ["horizontal"]
    assert rep["ready"] is True and rep["problems"] == [] and rep["ppocr"]["missing"] == []


def test_check_ollama_down(tmp_path, fake_ppocr_dir):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens here
    rep = _check(["--ollama-url", f"http://127.0.0.1:{port}", "--ppocr-dir", str(fake_ppocr_dir)])
    assert rep["ollama"]["running"] is False and rep["ollama"]["error"]
    assert rep["ready"] is False and all(m["present"] is None for m in rep["models"])


def test_check_refuses_remote_url_without_contacting_it():
    rep = _check(["--ollama-url", "http://8.8.8.8:11434"])
    assert rep["ready"] is False and rep["ollama"]["running"] is False and "거부" in rep["ollama"]["error"]


def test_jsonl_reads_paths_from_list_file(tmp_path, fake_server, fake_ppocr_dir):
    """Many images: the window passes them in a UTF-8 list file, not on the command line (length limit)."""
    a, b = _image(tmp_path / "한글 폴더", "가.png"), _image(tmp_path / "다른 폴더", "나 나.png")
    lst = tmp_path / "목록.txt"
    lst.write_text(f"{a}\n{b}\n\n", encoding="utf-8")
    p = _start(["read", "--list", str(lst), "--out", str(tmp_path / "o"), "--direction", "horizontal", "--jsonl",
                "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)])
    evs = _events(p)
    p.stdin.close()
    assert p.wait(30) == 0
    assert [e["file"] for e in evs if e["type"] == "result"] == [str(a), str(b)]


def test_read_needs_inputs_or_list(tmp_path):
    r = subprocess.run([sys.executable, "-m", "local_ocr", "read", "--out", str(tmp_path)], cwd=ROOT, capture_output=True)
    assert r.returncode == 2 and b"--list" in r.stderr


def test_check_install_command_follows_fallback_language(tmp_path, fake_server):
    rep = _check(["--ollama-url", fake_server, "--ppocr-dir", str(tmp_path), "--fallback-lang", "en"])
    assert rep["ppocr"]["missing"] == ["PP-OCRv5_server_det", "en_PP-OCRv5_mobile_rec"]
    assert "lang='en'" in rep["ppocr"]["install"] and "korean" not in rep["ppocr"]["install"]
    auto = _check(["--ollama-url", fake_server, "--ppocr-dir", str(tmp_path)])["ppocr"]
    assert "PP-OCRv5_server_rec" in auto["install"] and "korean" not in auto["install"]  # Korean is optional:
    assert "lang='korean'" in auto["install_korean"]  # its own command


class LoadedOllama(FakeOllama):
    """/api/ps lists qwen2.5vl:7b and an unrelated model until qwen is unloaded (keep_alive 0)."""
    unloaded = False

    def do_GET(self):
        if self.path == "/api/ps":
            ms = [{"name": "other:1b"}] + ([] if type(self).unloaded else [{"name": "qwen2.5vl:7b"}])
            return self._send(200, {"models": ms})
        return super().do_GET()

    def do_POST(self):
        n = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(n))
        type(self).requests.append((self.path, body))
        if body.get("keep_alive") == 0 and body.get("model") == "qwen2.5vl:7b":
            type(self).unloaded = True
        self._send(200, {"done": True})


def test_unload_only_this_apps_loaded_models():
    import threading
    from http.server import ThreadingHTTPServer
    LoadedOllama.requests, LoadedOllama.unloaded = [], False
    srv = ThreadingHTTPServer(("127.0.0.1", 0), LoadedOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = subprocess.run([sys.executable, "-m", "local_ocr", "unload", "--ollama-url",
                            f"http://127.0.0.1:{srv.server_address[1]}"], cwd=ROOT, capture_output=True)
    finally:
        srv.shutdown()
        srv.server_close()
    res = json.loads(r.stdout.decode("utf-8"))
    assert r.returncode == 0 and res == {"unloaded": ["qwen2.5vl:7b"], "failed": [], "error": ""}
    assert [b["model"] for _, b in LoadedOllama.requests] == ["qwen2.5vl:7b"]  # other:1b and the absent model untouched


def test_jsonl_unreadable_list_is_an_error_event(tmp_path):
    p = _start(["read", "--list", str(tmp_path / "없음.txt"), "--out", str(tmp_path / "o"), "--jsonl"])
    evs = _events(p, until="error")
    p.stdin.close()
    assert p.wait(30) == 2
    assert evs[-1]["type"] == "error" and "목록" in evs[-1]["message"]
