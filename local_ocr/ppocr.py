"""PP-OCRv5 on CPU (no LLM): the replacement reader for outputs judged to be repetition loops.

Models are read only from a local folder (default: PaddleX cache %USERPROFILE%/.paddlex/official_models). They are
never downloaded here: every model is given by folder, and a missing folder stops before PaddleOCR is created.
Settings as in the measurement (docs/design.md): no document orientation / unwarping /
text-line orientation models, device cpu, enable_mkldnn False.
"""
import os
import re
import threading
from pathlib import Path

import numpy as np
from PIL import Image

DET = "PP-OCRv5_server_det"
REC = {"ch": "PP-OCRv5_server_rec",  # Chinese (simplified/traditional), Japanese, English
       "korean": "korean_PP-OCRv5_mobile_rec", "en": "en_PP-OCRv5_mobile_rec"}
LANGS = ("auto",) + tuple(REC)
NEEDED_FILES = ("inference.yml", "inference.pdiparams")


def default_model_root():
    return str(Path.home() / ".paddlex" / "official_models")


def _complete(d: Path) -> bool:
    return all((d / f).is_file() for f in NEEDED_FILES) and ((d / "inference.json").is_file() or (d / "inference.pdmodel").is_file())


def missing_models(root, langs=("ch", "korean")):
    """Names of required model folders that are not present under root."""
    root = Path(root)
    names = [DET] + [REC[lang] for lang in langs]
    return [n for n in names if not _complete(root / n)]


def order(texts, boxes):
    """Reading order: mostly tall boxes -> vertical page, columns right-to-left; else rows."""
    items = [(t, b) for t, b in zip(texts, boxes) if t.strip()]
    if not items:
        return ""
    tall = sum(len(t) for t, b in items if (b[3] - b[1]) > 1.3 * (b[2] - b[0]))
    if tall > 0.5 * sum(len(t) for t, _ in items):
        items.sort(key=lambda it: -(it[1][0] + it[1][2]) / 2)
        cols = []
        for t, b in items:
            cx, w = (b[0] + b[2]) / 2, b[2] - b[0]
            if cols and abs(cx - cols[-1]["cx"]) < 0.5 * max(w, 1):
                cols[-1]["items"].append((b[1], t))
            else:
                cols.append({"cx": cx, "items": [(b[1], t)]})
        return "\n".join("".join(t for _, t in sorted(c["items"])) for c in cols)
    items.sort(key=lambda it: (it[1][1] + it[1][3]) / 2)
    lines = []
    for t, b in items:
        cy, h = (b[1] + b[3]) / 2, b[3] - b[1]
        if lines and abs(cy - lines[-1]["cy"]) < 0.5 * h:
            lines[-1]["items"].append((b[0], t))
        else:
            lines.append({"cy": cy, "items": [(b[0], t)]})
    return "\n".join(" ".join(t for _, t in sorted(line["items"])) for line in lines)


def load_bgr(path) -> np.ndarray:
    """Image as BGR uint8 array; Unicode (Korean) paths work (no cv2.imread). Transparency goes on white."""
    with Image.open(path) as im:
        im.load()
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            rgb = Image.alpha_composite(bg, rgba).convert("RGB")
        else:
            rgb = im.convert("RGB")
    return np.ascontiguousarray(np.asarray(rgb)[:, :, ::-1])


class NoModel(FileNotFoundError):
    """No usable PP-OCRv5 model in the folder: the loop cannot be replaced (reading itself goes on)."""


def _offline_env():
    """Process-local settings so PaddleX/hub libraries do not reach the network (not system-wide variables)."""
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"


class PPOCR:
    def __init__(self, model_root=None):
        self.root = Path(model_root or default_model_root())
        self._engines, self._lock = {}, threading.Lock()

    def missing(self, langs=("ch", "korean")):
        return missing_models(self.root, langs)

    def available(self, langs=("ch", "korean")):
        """The languages whose recogniser and the detector are both in the folder."""
        return [lang for lang in langs if not self.missing((lang,))]

    def _engine(self, lang):
        with self._lock:
            if lang not in self._engines:
                miss = self.missing((lang,))
                if miss:
                    raise NoModel(f"PP-OCRv5 모델 없음: {', '.join(miss)} (폴더 {self.root})")
                _offline_env()
                from paddleocr import PaddleOCR  # slow import (seconds): only when a loop needs replacing
                self._engines[lang] = PaddleOCR(
                    text_detection_model_name=DET, text_detection_model_dir=str(self.root / DET),
                    text_recognition_model_name=REC[lang], text_recognition_model_dir=str(self.root / REC[lang]),
                    use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
                    device="cpu", enable_mkldnn=False)
            return self._engines[lang]

    def _read(self, img, lang):
        res = self._engine(lang).predict(img)[0]
        texts = list(res["rec_texts"])
        weight = sum(len(t) * float(sc) for t, sc in zip(texts, res["rec_scores"]))  # confidence-weighted chars
        return order(texts, res["rec_boxes"].tolist()), weight

    def read(self, path, lang="auto"):
        """(text, language used). 'auto' runs the Chinese/Japanese and the Korean recogniser and keeps the one with
        the larger confidence-weighted character count: each model reads the other's script as few, low-confidence
        characters (chosen on 10 test pages). A recogniser whose model is
        not in the folder is skipped (the Korean one is optional); NoModel if none is there."""
        langs = ("ch", "korean") if lang == "auto" else (lang,)
        cands = self.available(langs)
        if not cands:
            raise NoModel(f"PP-OCRv5 모델 없음: {', '.join(self.missing(langs))} (폴더 {self.root})")
        img = load_bgr(path)
        best = max(((*self._read(img, cand), cand) for cand in cands), key=lambda x: x[1])
        return best[0], best[2]
