"""Reading images (OCR), shared by the window, the old window and the command line. Local models only.

Flow per batch (why these defaults: docs/design.md):
1. direction (CPU, `boxes` method) for every image, unless the user fixed it to horizontal/vertical;
2. vertical, mixed and unknown -> PaddleOCR-VL-1.5 (prompt 'OCR:'), horizontal -> qwen2.5vl:7b (hint prompt);
   images are grouped by model and each group runs to the end before the next model is loaded (one model on the
   GPU at a time); each model is unloaded (keep_alive 0) when its group is done, and at the end in any case;
3. an output judged a repetition loop (local_ocr.loop) is replaced by PP-OCRv5 (CPU) for that image and flagged;
4. one <name>.txt per image and summary.csv in the output folder; existing files are never overwritten (name_1 ...).
"""
import base64
import io
import os
import time

from PIL import Image

from . import direction as direction_mod
from .files import unique_path, write_csv
from .lang import detect_language
from .loop import loop_reason
from .ollama import OllamaClient
from .ppocr import PPOCR, NoModel
from .settings import EngineError, require_local

# the prompts used in the measurement (docs/design.md)
_CRITERIA = ("Answer from visible image evidence. Transcribe exactly when asked. Use the coordinate "
             "convention specified in the question and identify uncertainty when evidence is unclear.")
_HINT = ("Transcribe all text in this image exactly as written, in reading order. The page may use vertical "
         "writing (top-to-bottom columns) mixed with horizontal text. For vertical text, read each column from top "
         "to bottom and the columns from right to left; write one column per output line. Read separate blocks "
         "(headline, articles, advertisements, comic panels, speech balloons) one block at a time in their natural "
         "order; Japanese manga panels go right-to-left, then top-to-bottom. Do not transcribe small ruby/furigana "
         "reading aids printed beside the main characters. Keep the original language and characters "
         "(including old or archaic forms); do not translate, modernize, correct, or add anything. "
         "Output only the transcribed text.")
PROMPT_VERTICAL = ("OCR:", None)  # (prompt, think): the measurement sent no 'think' field to PaddleOCR-VL
PROMPT_HORIZONTAL = (_CRITERIA + "\n\n" + _HINT, False)
SUMMARY_FIELDS = ("file", "output", "direction", "model", "loop_replaced", "loop_reason", "fallback_lang",
                  "seconds", "status", "note", "error",
                  "lang", "translation_output", "translate_model", "translate_seconds", "translate_status", "translate_note")
DONE, ERROR, STOPPED = "done", "error", "stopped"


def image_b64(path):
    """PNG/JPEG bytes as they are (as in the measurement); other formats converted to PNG for Ollama."""
    with open(path, "rb") as f:
        data = f.read()
    if not path.lower().endswith((".png", ".jpg", ".jpeg")):
        with Image.open(io.BytesIO(data)) as im:
            buf = io.BytesIO()
            im.convert("RGBA" if "A" in im.getbands() else "RGB").save(buf, "PNG")
            data = buf.getvalue()
    return base64.b64encode(data).decode()


class OllamaVLM:
    """The vision models, through a local Ollama server."""

    def __init__(self, url):
        self.client = OllamaClient(url)

    def models(self):
        return self.client.model_rows()

    def read(self, model, path, prompt, think, should_stop):
        return self.client.chat(model, prompt, image_b64(path), think=think, should_stop=should_stop)

    def unload(self, model):
        return self.client.unload(model)


def _route(settings, path):
    """(model, prompt, think, direction label, note) for one image."""
    if settings.direction == "horizontal":
        return settings.horizontal_model, *PROMPT_HORIZONTAL, "horizontal(지정)", ""
    if settings.direction == "vertical":
        return settings.vertical_model, *PROMPT_VERTICAL, "vertical(지정)", ""
    d = direction_mod.detect_file(path, method="boxes")["direction"]
    if d == "horizontal":
        return settings.horizontal_model, *PROMPT_HORIZONTAL, d, ""
    note = "" if d == "vertical" else f"방향 {d}: 세로 모델로 읽음"
    return settings.vertical_model, *PROMPT_VERTICAL, d, note


def run(files, settings, vlm=None, fallback=None, progress=None, should_stop=None, on_result=None, on_start=None):
    """Read every file. progress(done, total, message); on_start(result dict) before an image goes to its model;
    on_result(result dict) after each image.
    Returns dict(results=[...], summary=path, stopped=bool)."""
    require_local(settings)
    vlm = vlm or OllamaVLM(settings.ollama_url)
    fallback = fallback or PPOCR(settings.ppocr_dir)
    stop = should_stop or (lambda: False)
    report = progress or (lambda *a: None)
    os.makedirs(settings.out_dir, exist_ok=True)
    total = len(files)
    results = [{"file": f, "output": "", "direction": "", "model": "", "loop_replaced": False, "loop_reason": "",
                "fallback_lang": "", "seconds": 0.0, "status": STOPPED, "note": "", "error": "", "text": "",
                "lang": "", "lang_how": ""}
               for f in files]
    plans = []
    for i, f in enumerate(files):  # 1) direction (CPU)
        if stop():
            break
        report(0, total, f"방향 판별 {i + 1}/{total}: {os.path.basename(f)}")
        t0 = time.monotonic()
        try:
            model, prompt, think, dlabel, note = _route(settings, f)
        except Exception as e:  # unreadable image
            results[i].update(status=ERROR, error=f"이미지를 읽을 수 없다: {type(e).__name__}: {e}",
                              seconds=round(time.monotonic() - t0, 2))
            continue
        results[i].update(direction=dlabel, model=model, note=note, seconds=round(time.monotonic() - t0, 2))
        plans.append((i, model, prompt, think))
    done = sum(1 for r in results if r["status"] == ERROR)
    for r in results:
        if r["status"] == ERROR and on_result:
            on_result(r)
    report(done, total, "방향 판별 끝")
    order = list(dict.fromkeys([settings.vertical_model, settings.horizontal_model]))
    loaded = None
    try:
        for model in order:  # 2) one model at a time, its images together
            group = [p for p in plans if p[1] == model]
            if not group:
                continue
            if loaded:  # the previous model could not be unloaded: do not load a second one
                for i, *_ in group:
                    results[i].update(status=ERROR, error=f"앞 모델({loaded})을 내리지 못해 읽지 않았다")
                    done += 1
                    if on_result:
                        on_result(results[i])
                report(done, total, f"{loaded} 를 내리지 못해 {model} 묶음을 건너뜀")
                continue
            for i, _, prompt, think in group:
                if stop():
                    break
                r = results[i]
                report(done, total, f"{os.path.basename(r['file'])} 읽는 중 ({model})")
                loaded = model
                if on_start:
                    on_start(r)
                _read_one(r, vlm, fallback, settings, model, prompt, think, stop)
                if r["status"] == STOPPED:
                    break
                done += 1
                report(done, total, f"{os.path.basename(r['file'])} 끝")
                if on_result:
                    on_result(r)
            if vlm.unload(model):
                loaded = None
            else:
                loaded = model
            if stop():
                break
    finally:
        try:
            unload_failed = bool(loaded) and not vlm.unload(loaded)
        except Exception:  # summary.csv must still be written
            unload_failed = True
        summary = write_summary(settings.out_dir, results)
    return {"results": results, "summary": summary, "stopped": bool(stop()),
            "unload_failed": loaded if unload_failed else ""}


def _read_one(r, vlm, fallback, settings, model, prompt, think, stop):
    t0 = time.monotonic()
    f = r["file"]
    try:
        out = vlm.read(model, f, prompt, think, stop)
        if out.get("error") and "repeat" in out["error"] and not out.get("stopped"):
            # a repeat-limit abort can leave the runner failing later requests: unload, retry once (as measured)
            vlm.unload(model)
            out = vlm.read(model, f, prompt, think, stop)
            if out.get("error"):
                vlm.unload(model)
        if out.get("stopped"):
            r.update(status=STOPPED, seconds=round(r["seconds"] + time.monotonic() - t0, 2))
            return
        text, err = out.get("text", ""), out.get("error")
        why = loop_reason(text, out.get("done_reason"), err)
        if err and not why:
            raise EngineError(f"모델 오류({model}): {err}")
        if why:
            r["loop_reason"] = why
            try:
                text, lang = fallback.read(f, settings.fallback_lang)
                r.update(loop_replaced=True, fallback_lang=lang)
                r["note"] = (r["note"] + "; " if r["note"] else "") + f"반복 루프({why}) → PP-OCRv5({lang})로 바꿈"
            except NoModel as e:  # the looping text is not saved; the other images go on
                raise EngineError(f"루프, 대체 불가: 반복 루프({why})인데 쓸 수 있는 PP-OCRv5 모델이 없다. {e}") from None
            except Exception as e:  # the looping text is not saved
                raise EngineError(f"루프, 대체 불가: 반복 루프({why}), PP-OCRv5 대체 실패: {type(e).__name__}: {e}") from None
        stem = os.path.splitext(os.path.basename(f))[0]
        out_path = unique_path(settings.out_dir, stem, ".txt")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        lang, how = detect_language(text)
        r.update(output=out_path, text=text, status=DONE, lang=lang, lang_how=how)
    except Exception as e:
        r.update(status=ERROR, error=str(e) if isinstance(e, EngineError) else f"{type(e).__name__}: {e}")
    r["seconds"] = round(r["seconds"] + time.monotonic() - t0, 2)


def write_summary(out_dir, results, path=None):
    """path: a summary.csv this run already wrote, to be written again with the translation columns."""
    path = path or unique_path(out_dir, "summary", ".csv")
    write_csv(path, SUMMARY_FIELDS, results)
    return path
