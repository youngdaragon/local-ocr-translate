import os
import threading
from http.server import ThreadingHTTPServer

import pytest
from PIL import Image

from helpers import FakeOllama, render_horizontal, render_vertical

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def fake_server(monkeypatch):
    FakeOllama.mode, FakeOllama.requests = "ok", []
    monkeypatch.setattr(FakeOllama, "tags", FakeOllama.tags)  # what a test sets is put back
    monkeypatch.setattr(FakeOllama, "show", {})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def fake_ppocr_dir(tmp_path):
    root = tmp_path / "모델"
    for n in ("PP-OCRv5_server_det", "PP-OCRv5_server_rec", "korean_PP-OCRv5_mobile_rec"):
        (root / n).mkdir(parents=True)
        for f in ("inference.yml", "inference.pdiparams", "inference.json"):
            (root / n / f).write_text("x")
    return root


@pytest.fixture
def images(tmp_path):
    d = tmp_path / "입력 폴더"
    d.mkdir()
    Image.fromarray(render_horizontal()).save(d / "가로.png")
    Image.fromarray(render_vertical()).save(d / "세로.png")
    Image.fromarray(render_vertical()).save(d / "세로2.jpg")
    (d / "메모.txt").write_text("x", encoding="utf-8")
    return d
