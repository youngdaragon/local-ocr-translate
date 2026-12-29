"""Shared by the tests: rendered pages, fake model backends, a fake Ollama server, the command line as a child process."""
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from local_ocr.settings import HORIZONTAL_MODEL, VERTICAL_MODEL

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "testdata" / "fonts" / "ShipporiMincho-Regular.ttf"
TEXT = "春夏秋冬東西南北山川草木日月星雲風雨雪花鳥魚虫犬猫馬牛羊海空道町村橋"
V, H = VERTICAL_MODEL, HORIZONTAL_MODEL
LOOP = "가나다라마바사" * 20


def font(size):
    return ImageFont.truetype(str(FONT), size)


def render_horizontal(n_lines=6, per_line=14, size=28, gap=0.6):
    f = font(size)
    pitch = int(size * (1 + gap))
    img = Image.new("L", (per_line * size + 60, n_lines * pitch + 60), 255)
    d = ImageDraw.Draw(img)
    k = 0
    for i in range(n_lines):
        for j in range(per_line):
            d.text((30 + j * size, 30 + i * pitch), TEXT[k % len(TEXT)], font=f, fill=0)
            k += 1
    return np.array(img)


def render_vertical(n_cols=6, per_col=14, size=28, gap=0.6):
    f = font(size)
    pitch = int(size * (1 + gap))
    img = Image.new("L", (n_cols * pitch + 60, per_col * size + 60), 255)
    d = ImageDraw.Draw(img)
    k = 0
    for i in range(n_cols):
        x = img.width - 30 - size - i * pitch  # right to left
        for j in range(per_col):
            d.text((x, 30 + j * size), TEXT[k % len(TEXT)], font=f, fill=0)
            k += 1
    return np.array(img)


def save_page(folder, name="가로 글.png"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    Image.fromarray(render_horizontal()).save(p)
    return p


class FakeOllama(BaseHTTPRequestHandler):
    mode = "ok"
    requests = []
    tags = [{"name": "qwen2.5vl:7b"}, {"name": "hf.co/x/y:latest"}]  # rows of /api/tags
    loaded = []  # rows of /api/ps until they are unloaded
    show = {}  # model -> reply of /api/show (not in it: 404)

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
            self._send(200, {"models": self.tags})
        elif self.path == "/api/ps":
            if self.mode == "bad_ps":
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                gone = [b["model"] for path, b in self.requests if path == "/api/generate"]
                self._send(200, {"models": [m for m in self.loaded if m["name"] not in gone]})
        else:
            self._send(404, {"error": "nope"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append((self.path, body))
        if self.path == "/api/generate":
            return self._send(200, {"done": True})
        if self.path == "/api/show":
            reply = self.show.get(body["model"])
            return self._send(200, reply) if reply else self._send(404, {"error": "model not found"})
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


class FakeVLM:
    def __init__(self, outputs=None, models=(V, H), down=False):
        self.outputs = outputs or {}  # basename -> list of dicts (one per call) or a dict
        self._models, self.down = list(models), down
        self.calls, self.events = [], []

    def models(self):
        if self.down:
            raise ConnectionRefusedError("refused")
        return self._models

    def read(self, model, path, prompt, think, should_stop):
        name = os.path.basename(path)
        self.calls.append((model, name, prompt, think))
        self.events.append(("read", model))
        out = self.outputs.get(name, {"text": f"{name} 글", "done_reason": "stop"})
        if isinstance(out, list):
            out = out.pop(0)
        return {"error": None, "stopped": False, **out}

    unload_ok = True

    def unload(self, model):
        self.events.append(("unload", model))
        return self.unload_ok


class FakeFallback:
    root = "fake"

    def __init__(self, missing=()):
        self._missing, self.calls = list(missing), []

    def missing(self, langs):
        return self._missing

    def read(self, path, lang):
        self.calls.append((os.path.basename(path), lang))
        return "대체 글", ("korean" if lang == "auto" else lang)


def start_cli(args):
    return subprocess.Popen([sys.executable, "-m", "local_ocr", *args], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def read_events(proc, until="done", timeout=60):
    """Read JSON lines until an event of type `until` (or EOF). Stdin stays open (closing it means stop)."""
    out, end = [], time.monotonic() + timeout
    for line in proc.stdout:
        ev = json.loads(line.decode("utf-8"))
        out.append(ev)
        if ev["type"] == until or time.monotonic() > end:
            break
    return out


def check_cli(args):
    r = subprocess.run([sys.executable, "-m", "local_ocr", "check", *args], cwd=ROOT, capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout.decode("utf-8"))
