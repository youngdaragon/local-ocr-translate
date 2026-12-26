"""`read --translate`, `translate` and the translation part of `check` as the window runs them (fake Ollama)."""
import csv
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_cli_read import fake_ppocr_dir, fake_server  # noqa: F401 (fixtures)
from test_jsonl import ROOT, _check, _events, _image, _start
from test_ollama import FakeOllama

from local_ocr import engine

EN = "Please close the window before you leave."
KO = "나가기 전에 창문을 닫아 주세요."


@pytest.fixture
def translating(monkeypatch):
    """The fake server reads images as EN and translates to KO; both translation models are installed."""
    get, post = FakeOllama.do_GET, FakeOllama.do_POST
    installed = ["qwen2.5vl:7b", engine.TRANSLATE_MODEL, engine.TRANSLATE_MODEL_FAST]
    ctl = {"models": installed, "slow_translate": False}

    def do_get(self):
        if self.path == "/api/tags":
            return self._send(200, {"models": [{"name": m} for m in ctl["models"]]})
        return get(self)

    def do_post(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append((self.path, body))
        if self.path == "/api/generate":
            return self._send(200, {"done": True})
        reading = "images" in body["messages"][0]
        self.send_response(200)
        self.end_headers()
        if ctl["slow_translate"] and not reading:
            self.wfile.write((json.dumps({"message": {"content": "나"}, "done": False}) + "\n").encode())
            self.wfile.flush()
            time.sleep(5)
            return
        text = EN if reading else KO
        self.wfile.write((json.dumps({"message": {"content": text}, "done": True, "done_reason": "stop"}) + "\n").encode())

    monkeypatch.setattr(FakeOllama, "do_GET", do_get)
    monkeypatch.setattr(FakeOllama, "do_POST", do_post)
    return ctl


def _read(img, out, url, ppocr, *more):
    return _start(["read", str(img), "--out", str(out), "--direction", "horizontal", "--jsonl", "--ollama-url", url,
                   "--ppocr-dir", str(ppocr), *more])


def _rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_read_reports_the_language_without_translating(tmp_path, fake_server, fake_ppocr_dir, translating):
    p = _read(_image(tmp_path / "in"), tmp_path / "o", fake_server, fake_ppocr_dir)
    evs = _events(p)
    p.stdin.close()
    assert p.wait(30) == 0
    res = next(e for e in evs if e["type"] == "result")
    assert res["lang"] == "en" and res["lang_how"] == "낱말"
    assert not any(e["type"].startswith("translate") for e in evs)
    row = _rows(evs[-1]["summary"])[0]
    assert row["lang"] == "en" and row["translate_status"] == ""


def test_read_then_translate(tmp_path, fake_server, fake_ppocr_dir, translating):
    imgs = [_image(tmp_path / "in", "가.png"), _image(tmp_path / "in", "나.png")]
    p = _read(imgs[0].parent, tmp_path / "o", fake_server, fake_ppocr_dir, "--translate")
    evs = _events(p)
    p.stdin.close()
    assert p.wait(30) == 0
    types = [e["type"] for e in evs]
    assert max(i for i, t in enumerate(types) if t == "result") < types.index("translate_start")  # all read first
    tr = [e for e in evs if e["type"] == "translate_result"]
    assert [e["file"] for e in tr] == [str(i) for i in imgs] and {e["translation"] for e in tr} == {KO}
    # reading model unloaded before the translation model is asked
    posts = [(path, b["model"]) for path, b in FakeOllama.requests]
    assert posts == [("/api/chat", "qwen2.5vl:7b")] * 2 + [("/api/generate", "qwen2.5vl:7b")] \
        + [("/api/chat", engine.TRANSLATE_MODEL)] * 2 + [("/api/generate", engine.TRANSLATE_MODEL)]
    ask = next(b for path, b in FakeOllama.requests if b["model"] == engine.TRANSLATE_MODEL)
    assert ask["options"]["num_ctx"] == 4096 and ask["think"] is False and "images" not in ask["messages"][0]
    rows = _rows(evs[-1]["summary"])
    assert [r["translate_status"] for r in rows] == ["done", "done"] and rows[0]["model"] == "qwen2.5vl:7b"
    assert Path(rows[0]["output"]).read_text(encoding="utf-8") == EN
    assert Path(rows[0]["translation_output"]).read_text(encoding="utf-8") == KO
    assert len(list((tmp_path / "o").glob("*.csv"))) == 1


@pytest.mark.parametrize("fast_installed", [True, False])
def test_reading_works_without_translation_models(tmp_path, fake_server, fake_ppocr_dir, translating, fast_installed):
    translating["models"] = ["qwen2.5vl:7b"] + [engine.TRANSLATE_MODEL_FAST] * fast_installed
    p = _read(_image(tmp_path / "in"), tmp_path / "o", fake_server, fake_ppocr_dir, "--translate")
    evs = _events(p)
    p.stdin.close()
    assert p.wait(30) == 1  # the translation is missing, and says why
    assert next(e for e in evs if e["type"] == "result")["status"] == "done"
    tr = next(e for e in evs if e["type"] == "translate_result")
    assert tr["translate_status"] == "error" and f"ollama pull {engine.TRANSLATE_MODEL}" in tr["translate_note"]
    assert ("'빠르게'" in tr["translate_note"]) == fast_installed  # only point to "fast" when its model is there


def _translate(tmp_path, url, items, *more):
    lst = tmp_path / "목록.json"
    lst.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return _start(["translate", "--list", str(lst), "--out", str(tmp_path / "o"), "--jsonl", "--ollama-url", url, *more])


def test_translate_only_does_not_read_images_again(tmp_path, fake_server, translating):
    src = tmp_path / "가 나.txt"
    src.write_text(EN, encoding="utf-8")
    p = _translate(tmp_path, fake_server, [{"file": "C:\\그림\\가 나.png", "output": str(src), "lang": "fr"}])
    evs = _events(p)
    p.stdin.close()
    assert p.wait(30) == 0
    r = next(e for e in evs if e["type"] == "translate_result")
    assert r["file"] == "C:\\그림\\가 나.png" and r["lang"] == "fr" and r["translate_model"] == engine.TRANSLATE_MODEL
    assert not any("images" in b.get("messages", [{}])[0] for _, b in FakeOllama.requests)
    assert _rows(evs[-1]["summary"])[0]["translation_output"] == r["translation_output"]


def test_translate_stop_cuts_the_request_and_unloads(tmp_path, fake_server, translating):
    translating["slow_translate"] = True
    src = tmp_path / "a.txt"
    src.write_text(EN, encoding="utf-8")
    p = _translate(tmp_path, fake_server, [{"file": "a.png", "output": str(src)}], "--translate-fast")
    _events(p, until="translate_start")
    time.sleep(0.5)
    t0 = time.monotonic()
    p.stdin.write(b"stop\n")
    p.stdin.flush()
    evs = _events(p)
    assert p.wait(30) == 1 and time.monotonic() - t0 < 4
    assert evs[-1]["stopped"] is True and not list((tmp_path / "o").glob("*.ko.txt"))
    assert FakeOllama.requests[-1] == ("/api/generate", {"model": engine.TRANSLATE_MODEL_FAST, "keep_alive": 0})


def test_translate_text_files_on_the_command_line(tmp_path, fake_server, translating):
    src = tmp_path / "a.txt"
    src.write_text(EN, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "local_ocr", "translate", str(src), "--out", str(tmp_path / "o"),
                        "--ollama-url", fake_server], cwd=ROOT, capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert (tmp_path / "o" / "a.ko.txt").read_text(encoding="utf-8") == KO


def test_translate_refuses_remote_url(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text(EN, encoding="utf-8")
    p = _translate(tmp_path, "http://8.8.8.8:11434", [{"file": "a.png", "output": str(src)}])
    evs = _events(p, until="error")
    p.stdin.close()
    assert p.wait(30) == 2 and "거부" in evs[-1]["message"]


def test_check_reports_translation_models_without_blocking_reading(fake_server, fake_ppocr_dir, translating):
    translating["models"] = ["qwen2.5vl:7b", engine.TRANSLATE_MODEL_FAST]
    args = ["--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir), "--direction", "horizontal"]
    rep = _check(args)
    assert rep["ready"] is True and [m["role"] for m in rep["models"]] == ["horizontal"]
    assert [(m["name"], m["role"], m["present"]) for m in rep["translate_models"]] == [
        ("hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M", "translate", False)]
    assert rep["translate_models"][0]["install"] == "ollama pull hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M"
    assert [(m["name"], m["role"], m["present"]) for m in _check(args + ["--translate-fast"])["translate_models"]] == [
        ("gemma4:latest", "translate_fast", True)]
    split = _check(args + ["--translate-model", "a:1b", "--translate-model-other", "b:1b"])["translate_models"]
    assert [(m["name"], m["role"]) for m in split] == [("a:1b", "translate_main"), ("b:1b", "translate_other")]


def test_unload_covers_the_translation_models():
    class Client:
        def loaded(self):
            return [engine.TRANSLATE_MODEL, engine.TRANSLATE_MODEL_FAST, "other:1b"]

    class VLM:
        client = Client()

        def unload(self, m):
            return True
    assert engine.unload_app_models(engine.Settings(out_dir=""), VLM())["unloaded"] == [
        engine.TRANSLATE_MODEL, engine.TRANSLATE_MODEL_FAST]


def test_reading_model_left_loaded_is_reported_and_nothing_else_is_loaded(tmp_path, fake_server, fake_ppocr_dir, translating,
                                                                       monkeypatch, capsys):
    from local_ocr.__main__ import main
    monkeypatch.setattr(engine.OllamaVLM, "unload", lambda self, m: False)
    img = _image(tmp_path / "in")
    code = main(["read", str(img), "--out", str(tmp_path / "o"), "--direction", "horizontal", "--translate",
                 "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)])
    assert code == 1 and not any(b["model"] == engine.TRANSLATE_MODEL for _, b in FakeOllama.requests)
    row = _rows(tmp_path / "o" / "summary.csv")[0]
    assert row["translate_status"] == "error" and "내리지 못해" in row["translate_note"]


def test_unwritable_summary_is_an_error_event(tmp_path, fake_server, translating):
    src = tmp_path / "a.txt"
    src.write_text("이미 한국어인 글입니다.", encoding="utf-8")
    (tmp_path / "o").write_text("a file where the output folder should be")
    p = _translate(tmp_path, fake_server, [{"file": "a.png", "output": str(src)}])
    evs = _events(p, until="error")
    p.stdin.close()
    assert p.wait(30) == 2 and evs[-1]["type"] == "error" and "요약" in evs[-1]["message"]


def test_model_left_loaded_is_told_even_when_the_summary_fails(tmp_path, fake_server, translating, monkeypatch, capfd):
    from types import SimpleNamespace
    from local_ocr import __main__ as cli, translate
    events = []
    monkeypatch.setattr(cli, "_json_stdout", lambda: events.append)
    monkeypatch.setattr(cli, "_stdin_stop", lambda: None)
    monkeypatch.setattr(cli, "_settings", lambda a, out: engine.Settings(out_dir=out))
    monkeypatch.setattr(translate, "run", lambda *a, **k: {"results": [], "stopped": False, "unload_failed": "gemma4:latest"})
    monkeypatch.setattr(translate, "write_summary", lambda *a: (_ for _ in ()).throw(PermissionError("denied")))
    a = SimpleNamespace(jsonl=True, out=str(tmp_path), inputs=["a.txt"], lang="auto", list=None)
    assert cli._translate(a) == 2
    assert events[-1]["type"] == "error" and events[-1]["unload_failed"] == "gemma4:latest"


def test_read_then_translate_tells_a_model_left_loaded_when_the_summary_fails(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from local_ocr import __main__ as cli
    events = []
    monkeypatch.setattr(cli, "_json_stdout", lambda: events.append)
    monkeypatch.setattr(cli, "_stdin_stop", lambda: None)
    monkeypatch.setattr(cli, "_settings", lambda a, out: engine.Settings(out_dir=out))
    monkeypatch.setattr(engine, "preflight", lambda s: [])
    monkeypatch.setattr(engine, "run", lambda *a, **k: {"results": [], "stopped": False, "unload_failed": "", "summary": "s"})

    def disk_full(res, *a, **k):
        res["unload_failed"] = "gemma4:latest"
        raise OSError(28, "disk full")
    monkeypatch.setattr(cli, "_translate_read", disk_full)
    a = SimpleNamespace(out=str(tmp_path), inputs=[str(_image(tmp_path / "in"))], list=None, translate=True)
    assert cli._read_jsonl(a) == 2
    assert events[-1]["type"] == "error" and events[-1]["unload_failed"] == "gemma4:latest"


def test_list_on_a_network_share_is_refused(tmp_path):
    p = _start(["translate", "--list", r"\\192.0.2.1\share\l.json", "--out", str(tmp_path / "o"), "--jsonl"])
    evs = _events(p, until="error")
    p.stdin.close()
    assert p.wait(30) == 2 and "네트워크" in evs[-1]["message"]
