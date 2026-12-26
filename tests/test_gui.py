"""Window with fake backends (pytest-qt)."""
import os

import pytest
from PIL import Image
from PySide6.QtWidgets import QMessageBox

import test_direction
from test_engine import LOOP, FakeFallback, FakeVLM

from local_ocr import gui


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_OCR_CONFIG_DIR", str(tmp_path / "cfg"))
    shown = []
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, _n=name: shown.append((_n, a[2])))
    return shown


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "그림 폴더"
    d.mkdir()
    Image.fromarray(test_direction.render_vertical()).save(d / "세로.png")
    Image.fromarray(test_direction.render_horizontal()).save(d / "가로.png")
    return d


def _wait_done(qtbot, w):
    qtbot.waitUntil(lambda: w.thread is None, timeout=20000)


def test_run_shows_results_side_by_side(qtbot, folder, tmp_path, cfg):
    vlm = FakeVLM({"세로.png": {"text": LOOP, "done_reason": "stop"}})
    w = gui.MainWindow(vlm=vlm, fallback=FakeFallback())
    qtbot.addWidget(w)
    w.add_paths([str(folder)])
    assert w.tree.topLevelItemCount() == 2
    w.out_dir.setText(str(tmp_path / "출력"))
    w.start()
    _wait_done(qtbot, w)
    items = {w.tree.topLevelItem(i).text(0): w.tree.topLevelItem(i) for i in range(2)}
    assert "루프 대체" in items["세로.png"].text(gui.COL_STATUS)
    assert items["가로.png"].text(gui.COL_STATUS) == "완료"
    w.tree.setCurrentItem(items["세로.png"])
    assert "대체 글" in w.text.toPlainText() and "반복 루프" in w.text.toPlainText()
    assert w.image.pixmap() is not None and not w.image.pixmap().isNull()
    assert os.path.exists(tmp_path / "출력" / "세로.txt") and "요약" in w.status.text()
    assert cfg == []


def test_start_blocked_when_not_ready(qtbot, folder, tmp_path, cfg):
    w = gui.MainWindow(vlm=FakeVLM(down=True), fallback=FakeFallback())
    qtbot.addWidget(w)
    w.add_paths([str(folder)])
    w.out_dir.setText(str(tmp_path / "출력"))
    w.start()
    _wait_done(qtbot, w)
    assert cfg and cfg[0][0] == "warning" and "꺼져" in cfg[0][1]
    assert not (tmp_path / "출력").exists()


def test_remote_url_rejected_in_window(qtbot, folder, tmp_path, cfg):
    w = gui.MainWindow(vlm=FakeVLM(), fallback=FakeFallback())
    qtbot.addWidget(w)
    w.add_paths([str(folder)])
    w.out_dir.setText(str(tmp_path / "출력"))
    w.url.setText("http://10.1.2.3:11434")
    w.start()
    _wait_done(qtbot, w)
    assert cfg and "거부" in cfg[0][1]


def test_error_shown(qtbot, folder, tmp_path, cfg):
    w = gui.MainWindow(vlm=FakeVLM({"가로.png": {"text": "", "error": "boom"}}), fallback=FakeFallback())
    qtbot.addWidget(w)
    w.add_paths([str(folder / "가로.png")])
    w.out_dir.setText(str(tmp_path / "출력"))
    w.start()
    _wait_done(qtbot, w)
    it = w.tree.topLevelItem(0)
    assert it.text(gui.COL_STATUS) == "오류" and "boom" in w.text.toPlainText()
    assert cfg[0][0] == "warning"


def test_direction_mode_passed(qtbot, folder, tmp_path):
    vlm = FakeVLM()
    w = gui.MainWindow(vlm=vlm, fallback=FakeFallback())
    qtbot.addWidget(w)
    w.add_paths([str(folder)])
    w.out_dir.setText(str(tmp_path / "출력"))
    w.direction.setCurrentIndex(w.direction.findData("vertical"))
    w.start()
    _wait_done(qtbot, w)
    assert {m for m, *_ in vlm.calls} == {gui.engine.VERTICAL_MODEL}
