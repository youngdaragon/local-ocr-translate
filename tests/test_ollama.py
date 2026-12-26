"""Ollama client against a fake server on 127.0.0.1 (no real model)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from local_ocr.netguard import NotLoopback
from local_ocr.ollama import OllamaClient, full_name


class FakeOllama(BaseHTTPRequestHandler):
    mode = "ok"
    requests = []

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": "qwen2.5vl:7b"}, {"name": "hf.co/x/y:latest"}]})
        elif self.path == "/api/ps":
            if self.mode == "bad_ps":
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._send(200, {"models": []})
        else:
            self._send(404, {"error": "nope"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append((self.path, body))
        if self.path == "/api/generate":
            return self._send(200, {"done": True})
        if self.mode == "error500":
            return self._send(500, {"error": "repeat limit reached"})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        if self.mode == "slow":
            self.wfile.write((json.dumps({"message": {"content": "가"}, "done": False}) + "\n").encode())
            self.wfile.flush()
            time.sleep(5)
            return
        if self.mode == "done_string":
            self.wfile.write((json.dumps({"message": {"content": "partial"}, "done": "false"}) + "\n").encode())
            return
        if self.mode == "no_reason":
            self.wfile.write((json.dumps({"message": {"content": "끝"}, "done": True}) + "\n").encode())
            return
        if self.mode == "truncated":
            self.wfile.write((json.dumps({"message": {"content": "가"}, "done": False}) + "\n").encode())
            return
        if self.mode == "stream_error":
            self.wfile.write((json.dumps({"message": {"content": "가"}, "done": False}) + "\n").encode())
            self.wfile.write((json.dumps({"error": "repeat limit"}) + "\n").encode())
            return
        for piece in ["한글", " 텍스트"]:
            self.wfile.write((json.dumps({"message": {"content": piece}, "done": False}) + "\n").encode())
        self.wfile.write((json.dumps({"message": {"content": ""}, "done": True, "done_reason": "stop",
                                      "eval_count": 3}) + "\n").encode())


@pytest.fixture
def server():
    FakeOllama.mode, FakeOllama.requests = "ok", []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_rejects_remote_address_before_any_request():
    with pytest.raises(NotLoopback):
        OllamaClient("http://192.168.1.5:11434")


def test_models_and_chat(server):
    c = OllamaClient(server)
    assert "qwen2.5vl:7b" in c.models()
    r = c.chat("qwen2.5vl:7b", "OCR:", "aGk=", think=False)
    assert r["text"] == "한글 텍스트" and r["done_reason"] == "stop" and r["error"] is None
    path, body = FakeOllama.requests[-1]
    assert path == "/api/chat" and body["options"]["temperature"] == 0 and body["options"]["num_predict"] == 3072
    assert body["think"] is False and body["messages"][0]["images"] == ["aGk="]


def test_chat_without_think_omits_field(server):
    OllamaClient(server).chat("m", "OCR:", "aGk=")
    assert "think" not in FakeOllama.requests[-1][1]


def test_http_error_reported(server):
    FakeOllama.mode = "error500"
    r = OllamaClient(server).chat("m", "p", "aGk=")
    assert "repeat limit" in r["error"]


def test_stream_error_reported(server):
    FakeOllama.mode = "stream_error"
    r = OllamaClient(server).chat("m", "p", "aGk=")
    assert "repeat limit" in r["error"] and r["text"] == "가"


def test_stop_aborts_running_request(server):
    FakeOllama.mode = "slow"
    t0 = time.monotonic()
    stop_at = t0 + 0.5
    r = OllamaClient(server).chat("m", "p", "aGk=", should_stop=lambda: time.monotonic() > stop_at)
    assert r["stopped"] and time.monotonic() - t0 < 3


def test_unload_sends_keep_alive_zero(server):
    assert OllamaClient(server).unload("qwen2.5vl:7b") is True
    assert FakeOllama.requests[-1] == ("/api/generate", {"model": "qwen2.5vl:7b", "keep_alive": 0})


def test_server_down_raises_oserror():
    with pytest.raises(OSError):
        OllamaClient("http://127.0.0.1:9").models(timeout=2)


def test_full_name():
    assert full_name("qwen2.5vl:7b") == "qwen2.5vl:7b"
    assert full_name("hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF") == "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF:latest"


def test_truncated_stream_is_error(server):
    FakeOllama.mode = "truncated"
    r = OllamaClient(server).chat("m", "p", "aGk=")
    assert r["error"] and not r["stopped"]


def test_done_without_reason_is_ok(server):
    FakeOllama.mode = "no_reason"
    r = OllamaClient(server).chat("m", "p", "aGk=")
    assert r["error"] is None and r["text"] == "끝"


def test_bad_ps_reply_is_not_unloaded(server):
    FakeOllama.mode = "bad_ps"
    assert OllamaClient(server).unload("m", wait_s=0) is False


def test_done_must_be_boolean_true(server):
    FakeOllama.mode = "done_string"
    assert OllamaClient(server).chat("m", "p", "aGk=")["error"]
