"""PP-OCRv5 wrapper. All but one test need no model; that one uses the real models if this PC has them."""
import os
from pathlib import Path

import pytest
from PIL import Image

from local_ocr import ppocr


def test_missing_models_lists_absent_folders(tmp_path):
    d = tmp_path / ppocr.DET
    d.mkdir()
    for f in ("inference.yml", "inference.pdiparams", "inference.json"):
        (d / f).write_text("x")
    assert ppocr.missing_models(tmp_path, ("ch",)) == ["PP-OCRv5_server_rec"]
    (tmp_path / "PP-OCRv5_server_rec").mkdir()  # empty folder is not a model
    assert ppocr.missing_models(tmp_path, ("ch",)) == ["PP-OCRv5_server_rec"]


def test_missing_model_stops_before_paddle_is_created(tmp_path):
    p = tmp_path / "x.png"
    Image.new("RGB", (8, 8)).save(p)
    with pytest.raises(FileNotFoundError, match="PP-OCRv5"):
        ppocr.PPOCR(tmp_path).read(p, "ch")


class _FakeEngine:
    def __init__(self, texts, scores):
        import numpy as np
        self.r = {"rec_texts": texts, "rec_scores": scores, "rec_boxes": np.array([[0, 10 * i, 50, 10 * i + 8] for i in range(len(texts))])}

    def predict(self, img):
        return [self.r]


def test_auto_keeps_recogniser_with_more_confident_characters(tmp_path, monkeypatch):
    p = tmp_path / "a.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(p)
    eng = {"ch": _FakeEngine(["是"], [0.5]), "korean": _FakeEngine(["한국어 문장", "둘째 줄"], [0.9, 0.8])}
    for n in (ppocr.DET, ppocr.REC["ch"], ppocr.REC["korean"]):
        _fake_model(tmp_path, n)
    o = ppocr.PPOCR(tmp_path)
    monkeypatch.setattr(o, "_engine", lambda lang: eng[lang])
    assert o.read(p, "auto") == ("한국어 문장\n둘째 줄", "korean")
    assert o.read(p, "ch") == ("是", "ch")
    eng["ch"] = _FakeEngine(["東京都庁の前にある大きな公園の中"], [0.95])
    assert o.read(p, "auto")[1] == "ch"


def test_order_vertical_columns_right_to_left():
    boxes = [[100, 0, 120, 100], [50, 0, 70, 100]]
    assert ppocr.order(["左列", "右列"], [boxes[1], boxes[0]]) == "右列\n左列"


def test_order_horizontal_rows():
    assert ppocr.order(["b", "a", "c"], [[50, 0, 90, 10], [0, 0, 40, 10], [0, 20, 40, 30]]) == "a b\nc"


def test_load_bgr_unicode_path_and_alpha(tmp_path):
    p = tmp_path / "한글 경로" / "그림.png"
    p.parent.mkdir()
    Image.new("RGBA", (4, 3), (255, 0, 0, 0)).save(p)
    a = ppocr.load_bgr(p)
    assert a.shape == (3, 4, 3) and a[0, 0].tolist() == [255, 255, 255]
    Image.new("RGB", (4, 3), (255, 0, 0)).save(p)
    assert ppocr.load_bgr(p)[0, 0].tolist() == [0, 0, 255]  # BGR


def _fake_model(root, name):
    d = root / name
    d.mkdir(parents=True)
    for f in ("inference.yml", "inference.pdiparams", "inference.json"):
        (d / f).write_text("x")


def test_auto_reads_with_the_recognisers_that_are_there(tmp_path, monkeypatch):
    """No Korean model (as in the default folder on this PC): 'auto' uses the Chinese/Japanese/English one alone."""
    _fake_model(tmp_path, ppocr.DET)
    _fake_model(tmp_path, ppocr.REC["ch"])
    p = tmp_path / "a.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(p)
    o = ppocr.PPOCR(tmp_path)
    asked = []
    monkeypatch.setattr(o, "_engine", lambda lang: asked.append(lang) or _FakeEngine(["Hello"], [0.9]))
    assert o.available(("ch", "korean")) == ["ch"]
    assert o.read(p, "auto") == ("Hello", "ch") and asked == ["ch"]


def test_no_recogniser_at_all_is_its_own_error(tmp_path):
    p = tmp_path / "a.png"
    Image.new("RGB", (8, 8)).save(p)
    _fake_model(tmp_path, ppocr.REC["korean"])  # a recogniser without the detector is no use
    with pytest.raises(ppocr.NoModel, match=ppocr.DET):
        ppocr.PPOCR(tmp_path).read(p, "auto")


_REAL = Path.home() / ".paddlex" / "official_models"


@pytest.mark.skipif(os.environ.get("LOCAL_OCR_REAL_PPOCR") != "1"
                    or not all((_REAL / n / "inference.pdiparams").is_file() for n in (ppocr.DET, ppocr.REC["ch"])),
                    reason="slow (minutes on CPU): set LOCAL_OCR_REAL_PPOCR=1 for this command; needs the server models")
def test_real_fallback_without_korean_model(tmp_path, monkeypatch):
    """Copies (reads only) the detector and the Chinese/Japanese/English recogniser to a temp folder: no Korean model.
    PaddleX's own cache folder goes to the temp folder too, so ~/.paddlex is not written."""
    import shutil
    import sys
    assert "paddlex" not in sys.modules  # PaddleX reads its cache folder when first imported
    monkeypatch.setenv("PADDLE_PDX_CACHE_HOME", str(tmp_path / "paddlex_cache"))
    for n in (ppocr.DET, ppocr.REC["ch"]):
        shutil.copytree(_REAL / n, tmp_path / "models" / n)
    page = Path(__file__).parent.parent / "testdata" / "synth" / "images" / "en_comic_arial__clean.png"
    with Image.open(page) as im:
        im.crop((0, 0, 800, 300)).save(tmp_path / "crop.png")
    o = ppocr.PPOCR(tmp_path / "models")
    assert o.missing(("ch", "korean")) == [ppocr.REC["korean"]]
    text, lang = o.read(tmp_path / "crop.png")
    assert lang == "ch" and sum(c.isascii() and c.isalpha() for c in text) > 20
    import paddlex.utils.cache
    assert paddlex.utils.cache.CACHE_DIR == str(tmp_path / "paddlex_cache")
