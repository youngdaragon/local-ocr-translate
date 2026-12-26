"""`python -m local_ocr read` end to end against a fake Ollama on 127.0.0.1 (no real model)."""
import csv
import subprocess
import sys

from PIL import Image

from helpers import ROOT, FakeOllama, render_horizontal, render_vertical

from local_ocr.cli import main
from local_ocr.settings import VERTICAL_MODEL


def test_read_writes_txt_and_summary(tmp_path, fake_server, fake_ppocr_dir, monkeypatch, capsys):
    img = tmp_path / "한글 폴더" / "가로 글.png"
    img.parent.mkdir()
    Image.fromarray(render_horizontal()).save(img)
    out = tmp_path / "결과"
    code = main(["read", str(img.parent), "--out", str(out), "--direction", "horizontal",
                 "--ollama-url", fake_server, "--horizontal-model", "qwen2.5vl:7b", "--ppocr-dir", str(fake_ppocr_dir)])
    assert code == 0
    assert (out / "가로 글.txt").read_text(encoding="utf-8") == "한글 텍스트"
    with open(out / "summary.csv", encoding="utf-8-sig", newline="") as f:
        row = next(csv.DictReader(f))
    assert row["model"] == "qwen2.5vl:7b" and row["status"] == "done"
    # the model was unloaded at the end
    assert FakeOllama.requests[-1] == ("/api/generate", {"model": "qwen2.5vl:7b", "keep_alive": 0})
    assert sum(1 for path, _ in FakeOllama.requests if path == "/api/generate") == 1  # unload confirmed by /api/ps


def test_read_stops_when_model_missing(tmp_path, fake_server, fake_ppocr_dir):
    img = tmp_path / "a.png"
    Image.fromarray(render_vertical()).save(img)
    r = subprocess.run([sys.executable, "-m", "local_ocr", "read", str(img), "--out", str(tmp_path / "o"),
                        "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir)],
                       cwd=ROOT, capture_output=True)
    err = r.stderr.decode("utf-8")
    assert r.returncode == 2 and f"ollama pull {VERTICAL_MODEL}" in err
    assert not (tmp_path / "o").exists()


def test_read_refuses_remote_url(tmp_path):
    img = tmp_path / "a.png"
    Image.fromarray(render_vertical()).save(img)
    r = subprocess.run([sys.executable, "-m", "local_ocr", "read", str(img), "--out", str(tmp_path / "o"),
                        "--ollama-url", "http://8.8.8.8:11434"], cwd=ROOT, capture_output=True)
    assert r.returncode == 2 and "거부" in r.stderr.decode("utf-8")
