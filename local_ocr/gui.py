"""OCR window (PySide6). Reading is done by local_ocr.read; this file only lists images, holds settings, runs the
engine in a worker thread and shows results (image and text side by side)."""
import json
import os
import sys
import threading

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget)

from . import check, netguard, read
from .files import IMAGE_EXTS, expand_inputs
from .ppocr import default_model_root
from .settings import EngineError, Settings

APP_NAME = "로컬 OCR"
FILTER = "이미지 (" + " ".join("*" + e for e in IMAGE_EXTS) + ");;모든 파일 (*)"
DIRECTION_LABELS = [("자동 (글 방향 판별)", "auto"), ("가로 (qwen2.5vl:7b)", "horizontal"),
                    ("세로 (PaddleOCR-VL-1.5)", "vertical")]
LANG_LABELS = [("자동 (있는 모델로 읽고 고름: 중·일·영, 한국어)", "auto"), ("중·일·영 (server_rec)", "ch"), ("한국어", "korean"), ("영어", "en")]
STATUS = {"done": "완료", "error": "오류", "stopped": "중단"}
COL_FILE, COL_DIR, COL_MODEL, COL_STATUS = range(4)


def config_path():
    base = os.environ.get("LOCAL_OCR_CONFIG_DIR") or os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LocalOCR")
    return os.path.join(base, "last.json")


def short_model(m):
    return "PaddleOCR-VL-1.5" if "PaddleOCR-VL" in m else m


class Worker(QObject):
    """Runs fn(progress, should_stop, on_result) in a thread; done(result) or failed(message)."""
    progress = Signal(int, int, str)
    result = Signal(object)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn, self.stop_flag = fn, threading.Event()

    def go(self):
        try:
            self.done.emit(self.fn(self.progress.emit, self.stop_flag.is_set, self.result.emit))
        except EngineError as e:
            self.failed.emit(str(e))
        except Exception as e:  # show unexpected errors in the window too
            self.failed.emit(f"{type(e).__name__}: {e}")


class MainWindow(QMainWindow):
    def __init__(self, vlm=None, fallback=None):
        super().__init__()
        self.setWindowTitle(APP_NAME + " — 이 PC 안의 모델만 사용")
        self.resize(1200, 780)
        self.setAcceptDrops(True)
        self.vlm, self.fallback = vlm, fallback  # None = real backends (tests pass fakes)
        self.texts, self.thread, self.worker = {}, None, None

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["파일", "방향", "모델", "상태"])
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(COL_FILE, QHeaderView.Stretch)
        for c in (COL_DIR, COL_MODEL, COL_STATUS):
            self.tree.header().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.tree.currentItemChanged.connect(self.show_current)
        self.image = QLabel("이미지 파일이나 폴더를 끌어다 놓거나 [파일 추가]/[폴더 추가]를 누르세요")
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumSize(320, 240)
        self.image.setStyleSheet("background:#28282c;color:#ccc")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        preview = QSplitter(Qt.Horizontal)
        preview.addWidget(self.image)
        preview.addWidget(self.text)
        preview.setSizes([500, 500])
        main = QSplitter(Qt.Horizontal)
        main.addWidget(self.tree)
        main.addWidget(preview)
        main.setSizes([380, 820])

        btns = QHBoxLayout()
        self.add_files_btn = QPushButton("파일 추가")
        self.add_dir_btn = QPushButton("폴더 추가")
        self.clear_btn = QPushButton("목록 비우기")
        for b, fn in ((self.add_files_btn, self.pick_files), (self.add_dir_btn, self.pick_dir), (self.clear_btn, self.clear)):
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)

        form = QFormLayout()
        self.direction = QComboBox()
        for label, v in DIRECTION_LABELS:
            self.direction.addItem(label, v)
        form.addRow("글 방향", self.direction)
        self.out_dir = QLineEdit()
        out_row = QHBoxLayout()
        out_row.addWidget(self.out_dir)
        b = QPushButton("찾기")
        b.clicked.connect(self.pick_out)
        out_row.addWidget(b)
        form.addRow("출력 폴더", out_row)
        self.url = QLineEdit("http://127.0.0.1:11434")
        form.addRow("Ollama 주소(이 PC만)", self.url)
        self.ppocr_dir = QLineEdit(default_model_root())
        pp_row = QHBoxLayout()
        pp_row.addWidget(self.ppocr_dir)
        b2 = QPushButton("찾기")
        b2.clicked.connect(self.pick_ppocr)
        pp_row.addWidget(b2)
        form.addRow("PP-OCRv5 모델 폴더", pp_row)
        self.lang = QComboBox()
        for label, v in LANG_LABELS:
            self.lang.addItem(label, v)
        form.addRow("루프 대체(PP-OCRv5) 언어", self.lang)

        run_row = QHBoxLayout()
        self.start_btn = QPushButton("시작")
        self.stop_btn = QPushButton("중단")
        self.stop_btn.setEnabled(False)
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.bar = QProgressBar()
        self.status = QLabel("")
        run_row.addWidget(self.start_btn)
        run_row.addWidget(self.stop_btn)
        run_row.addWidget(self.bar, 1)

        lay = QVBoxLayout()
        lay.addLayout(btns)
        lay.addWidget(main, 1)
        lay.addLayout(form)
        lay.addLayout(run_row)
        lay.addWidget(self.status)
        w = QWidget()
        w.setLayout(lay)
        self.setCentralWidget(w)
        self.load_settings()

    # ---- list
    def add_paths(self, paths):
        files, skipped = expand_inputs(paths)
        have = {self.tree.topLevelItem(i).data(COL_FILE, Qt.UserRole) for i in range(self.tree.topLevelItemCount())}
        for f in files:
            if f in have:
                continue
            it = QTreeWidgetItem([os.path.basename(f), "", "", "대기"])
            it.setData(COL_FILE, Qt.UserRole, f)
            it.setToolTip(COL_FILE, f)
            self.tree.addTopLevelItem(it)
        if not self.out_dir.text() and files:
            self.out_dir.setText(os.path.join(os.path.dirname(os.path.abspath(files[0])), "ocr_결과"))
        if self.tree.currentItem() is None and self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        if skipped:
            self.status.setText("건너뜀: " + "; ".join(f"{os.path.basename(p)} ({why})" for p, why in skipped))

    def files(self):
        return [self.tree.topLevelItem(i).data(COL_FILE, Qt.UserRole) for i in range(self.tree.topLevelItemCount())]

    def pick_files(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "이미지 고르기", "", FILTER)
        self.add_paths(fs)

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "폴더 고르기")
        if d:
            self.add_paths([d])

    def pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "출력 폴더", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    def pick_ppocr(self):
        d = QFileDialog.getExistingDirectory(self, "PP-OCRv5 모델 폴더", self.ppocr_dir.text())
        if d:
            self.ppocr_dir.setText(d)

    def clear(self):
        if self.thread is None:
            self.tree.clear()
            self.texts.clear()
            self._pix = None
            self.image.setPixmap(QPixmap())
            self.text.clear()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # ---- preview
    def show_current(self, it, _prev=None):
        if it is None:
            return
        f = it.data(COL_FILE, Qt.UserRole)
        self._pix = QPixmap(f)
        if self._pix.isNull():
            self.image.setText("미리보기를 열 수 없다")
        else:
            self._fit_image()
        r = self.texts.get(f)
        if r is None:
            self.text.setPlainText("")
            return
        head = []
        if r["note"]:
            head.append(f"[표시] {r['note']}")
        if r["error"]:
            head.append(f"[오류] {r['error']}")
        self.text.setPlainText(("\n".join(head) + "\n\n" if head else "") + r.get("text", ""))

    def _fit_image(self):
        if getattr(self, "_pix", None) is not None and not self._pix.isNull():
            self.image.setPixmap(self._pix.scaled(self.image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_image()

    # ---- settings
    def settings(self):
        return Settings(out_dir=self.out_dir.text().strip(), direction=self.direction.currentData(),
                        ollama_url=self.url.text().strip(), ppocr_dir=self.ppocr_dir.text().strip(),
                        fallback_lang=self.lang.currentData())

    def load_settings(self):
        try:
            with open(config_path(), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return
        for combo, key in ((self.direction, "direction"), (self.lang, "fallback_lang")):
            i = combo.findData(d.get(key))
            if i >= 0:
                combo.setCurrentIndex(i)
        self.url.setText(d.get("ollama_url") or self.url.text())
        self.ppocr_dir.setText(d.get("ppocr_dir") or self.ppocr_dir.text())

    def save_settings(self):
        s = self.settings()
        try:
            os.makedirs(os.path.dirname(config_path()), exist_ok=True)
            with open(config_path(), "w", encoding="utf-8") as f:
                json.dump({"direction": s.direction, "fallback_lang": s.fallback_lang, "ollama_url": s.ollama_url,
                           "ppocr_dir": s.ppocr_dir}, f, ensure_ascii=False)
        except OSError:
            pass

    # ---- run
    def start(self):
        files = self.files()
        if not files:
            QMessageBox.information(self, APP_NAME, "읽을 이미지를 먼저 추가하세요.")
            return
        s = self.settings()
        if not s.out_dir:
            QMessageBox.information(self, APP_NAME, "출력 폴더를 고르세요.")
            return
        self.save_settings()
        vlm, fb = self.vlm, self.fallback

        def job(progress, should_stop, on_result):
            problems = check.preflight(s, vlm, fb)
            if problems:
                return {"problems": problems}
            return read.run(files, s, vlm=vlm, fallback=fb, progress=progress, should_stop=should_stop, on_result=on_result)

        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            for c in (COL_DIR, COL_MODEL):
                it.setText(c, "")
            it.setText(COL_STATUS, "대기")
            it.setForeground(COL_STATUS, QColor(0, 0, 0))
        self.texts.clear()
        self.bar.setRange(0, len(files))
        self.bar.setValue(0)
        self.status.setText("준비 점검 중 (Ollama·모델 확인)...")
        self._set_running(True)
        self.thread, self.worker = QThread(), Worker(job)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.go)
        self.worker.progress.connect(self.on_progress)
        self.worker.result.connect(self.on_result)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.thread.start()

    def stop(self):
        if self.worker:
            self.worker.stop_flag.set()
            self.status.setText("중단하는 중... (지금 읽는 이미지를 끊고 모델을 내린다)")

    def _set_running(self, on):
        for w in (self.start_btn, self.add_files_btn, self.add_dir_btn, self.clear_btn):
            w.setEnabled(not on)
        self.stop_btn.setEnabled(on)

    def _finish_thread(self):
        if self.thread:
            self.thread.quit()
            self.thread.wait()
        self.thread = self.worker = None
        self._set_running(False)

    def on_progress(self, done, total, msg):
        self.bar.setValue(done)
        self.status.setText(msg)

    def _item(self, f):
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(COL_FILE, Qt.UserRole) == f:
                return it
        return None

    def on_result(self, r):
        self.texts[r["file"]] = r
        it = self._item(r["file"])
        if it is None:
            return
        it.setText(COL_DIR, r["direction"])
        it.setText(COL_MODEL, short_model(r["model"]) + (" → PP-OCRv5" if r["loop_replaced"] else ""))
        st = STATUS.get(r["status"], r["status"])
        if r["loop_replaced"]:
            st += " (루프 대체)"
        it.setText(COL_STATUS, st)
        if r["status"] == "error":
            it.setForeground(COL_STATUS, QColor(200, 30, 30))
            it.setToolTip(COL_STATUS, r["error"])
        elif r["loop_replaced"] or r["note"]:
            it.setForeground(COL_STATUS, QColor(180, 110, 0))
        if it is self.tree.currentItem():
            self.show_current(it)

    def on_done(self, res):
        self._finish_thread()
        if "problems" in res:
            self.status.setText("시작하지 못했다: 준비가 안 됨")
            QMessageBox.warning(self, APP_NAME, "시작 전에 고쳐야 할 것:\n\n" + "\n\n".join("• " + p for p in res["problems"]))
            return
        for r in res["results"]:
            if r["file"] not in self.texts:
                self.on_result(r)
        n_err = sum(1 for r in res["results"] if r["status"] == "error")
        n_loop = sum(1 for r in res["results"] if r["loop_replaced"])
        head = "중단됨" if res["stopped"] else "끝"
        self.status.setText(f"{head}: 완료 {sum(1 for r in res['results'] if r['status'] == 'done')}, 오류 {n_err}, "
                            f"루프 대체 {n_loop}. 요약: {res['summary']}")
        if n_err:
            QMessageBox.warning(self, APP_NAME, f"오류 {n_err}건. 목록에서 빨간 항목을 눌러 내용을 보세요.")
        if res.get("unload_failed"):
            QMessageBox.warning(self, APP_NAME, f"모델을 내리지 못했다: {res['unload_failed']}\n명령: ollama stop {res['unload_failed']}")

    def on_failed(self, msg):
        self._finish_thread()
        self.status.setText("오류: " + msg)
        QMessageBox.critical(self, APP_NAME, msg)

    def closeEvent(self, e):
        if self.worker:  # stop, then wait until the model is unloaded and summary.csv is written
            self.worker.stop_flag.set()
            self.status.setText("중단하고 모델을 내리는 중... 끝나면 창이 닫힌다")
            QApplication.processEvents()
        if self.thread:
            self.thread.quit()
            self.thread.wait()
        super().closeEvent(e)


def main(argv=None):
    netguard.install()  # this process talks to loopback only
    app = QApplication.instance() or QApplication(sys.argv if argv is None else argv)
    w = MainWindow()
    args = (sys.argv[1:] if argv is None else argv[1:])
    if args:
        w.add_paths(args)
    w.show()
    return app.exec()
