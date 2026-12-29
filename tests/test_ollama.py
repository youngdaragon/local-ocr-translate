"""Ollama client against a fake server on 127.0.0.1 (no real model)."""
import time

import pytest

from helpers import FakeOllama

from local_ocr.netguard import NotLoopback
from local_ocr.ollama import OllamaClient, full_name


def test_rejects_remote_address_before_any_request():
    with pytest.raises(NotLoopback):
        OllamaClient("http://192.168.1.5:11434")


def test_models_and_chat(fake_server):
    c = OllamaClient(fake_server)
    assert "qwen2.5vl:7b" in c.models()
    r = c.chat("qwen2.5vl:7b", "OCR:", "aGk=", think=False)
    assert r["text"] == "한글 텍스트" and r["done_reason"] == "stop" and r["error"] is None
    path, body = FakeOllama.requests[-1]
    assert path == "/api/chat" and body["options"]["temperature"] == 0 and body["options"]["num_predict"] == 3072
    assert body["think"] is False and body["messages"][0]["images"] == ["aGk="]


def test_chat_without_think_omits_field(fake_server):
    OllamaClient(fake_server).chat("m", "OCR:", "aGk=")
    assert "think" not in FakeOllama.requests[-1][1]


def test_http_error_reported(fake_server):
    FakeOllama.mode = "error500"
    r = OllamaClient(fake_server).chat("m", "p", "aGk=")
    assert "repeat limit" in r["error"]


def test_stream_error_reported(fake_server):
    FakeOllama.mode = "stream_error"
    r = OllamaClient(fake_server).chat("m", "p", "aGk=")
    assert "repeat limit" in r["error"] and r["text"] == "가"


def test_stop_aborts_running_request(fake_server):
    FakeOllama.mode = "slow"
    t0 = time.monotonic()
    stop_at = t0 + 0.5
    r = OllamaClient(fake_server).chat("m", "p", "aGk=", should_stop=lambda: time.monotonic() > stop_at)
    assert r["stopped"] and time.monotonic() - t0 < 3


def test_unload_sends_keep_alive_zero(fake_server):
    assert OllamaClient(fake_server).unload("qwen2.5vl:7b") is True
    assert FakeOllama.requests[-1] == ("/api/generate", {"model": "qwen2.5vl:7b", "keep_alive": 0})


def test_server_down_raises_oserror():
    with pytest.raises(OSError):
        OllamaClient("http://127.0.0.1:9").models(timeout=2)


def test_full_name():
    assert full_name("qwen2.5vl:7b") == "qwen2.5vl:7b"
    assert full_name("hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF") == "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF:latest"


def test_truncated_stream_is_error(fake_server):
    FakeOllama.mode = "truncated"
    r = OllamaClient(fake_server).chat("m", "p", "aGk=")
    assert r["error"] and not r["stopped"]


def test_done_without_reason_is_ok(fake_server):
    FakeOllama.mode = "no_reason"
    r = OllamaClient(fake_server).chat("m", "p", "aGk=")
    assert r["error"] is None and r["text"] == "끝"


def test_bad_ps_reply_is_not_unloaded(fake_server):
    FakeOllama.mode = "bad_ps"
    assert OllamaClient(fake_server).unload("m", wait_s=0) is False


def test_done_must_be_boolean_true(fake_server):
    FakeOllama.mode = "done_string"
    assert OllamaClient(fake_server).chat("m", "p", "aGk=")["error"]


def test_capabilities_are_unknown_when_the_server_stops_answering():
    assert OllamaClient("http://127.0.0.1:9").capabilities({"name": "m:1b"}) is None
