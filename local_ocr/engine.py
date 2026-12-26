"""OCR engine shared by the GUI and the CLI. Local models only.

Flow per batch (why these defaults: docs/design.md):
1. direction (CPU, `boxes` method) for every image, unless the user fixed it to horizontal/vertical;
2. vertical, mixed and unknown -> PaddleOCR-VL-1.5 (prompt 'OCR:'), horizontal -> qwen2.5vl:7b (hint prompt);
   images are grouped by model and each group runs to the end before the next model is loaded (one model on the
   GPU at a time); each model is unloaded (keep_alive 0) when its group is done, and at the end in any case;
3. an output judged a repetition loop (local_ocr.loop) is replaced by PP-OCRv5 (CPU) for that image and flagged;
4. one <name>.txt per image and summary.csv in the output folder; existing files are never overwritten (name_1 ...).
"""
import base64
import csv
import io
import os
import sys
import time
from dataclasses import dataclass, field

from PIL import Image

from . import direction as direction_mod
from .lang import detect_language
from .loop import loop_reason
from .netguard import NotLoopback, check_model_url
from .ollama import OllamaClient, OllamaError, full_name
from .ppocr import LANGS, PPOCR, NoModel, default_model_root

VERTICAL_MODEL = "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF:latest"
HORIZONTAL_MODEL = "qwen2.5vl:7b"
# translation to Korean (local_ocr/translate.py): one translation model for every language, a small one for "빠르게".
# Measured: docs/design.md.
TRANSLATE_MODEL = "hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M"
TRANSLATE_MODEL_FAST = "gemma4:latest"
DIRECTIONS = ("auto", "horizontal", "vertical")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif")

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


class EngineError(RuntimeError):
    pass


@dataclass
class Settings:
    out_dir: str
    direction: str = "auto"  # auto | horizontal | vertical
    ollama_url: str = "http://127.0.0.1:11434"
    vertical_model: str = VERTICAL_MODEL
    horizontal_model: str = HORIZONTAL_MODEL
    ppocr_dir: str = field(default_factory=default_model_root)
    fallback_lang: str = "auto"  # auto | ch | korean | en
    translate_model: str = TRANSLATE_MODEL
    translate_model_other: str = ""  # if set: languages other than English/Japanese/Chinese
    translate_model_fast: str = TRANSLATE_MODEL_FAST
    translate_fast: bool = False  # translate_model_fast for every language


def expand_inputs(paths):
    """Files and folders -> (image files, [(path, reason skipped)]). A folder gives the images directly inside it,
    sorted by name (sub-folders are not searched)."""
    files, skipped, seen = [], [], set()
    for p in paths:
        p = os.fspath(p)
        if os.path.isdir(p):
            try:
                names = os.listdir(p)
            except OSError as e:
                skipped.append((p, f"폴더를 읽을 수 없다 ({e.strerror or e})"))
                continue
            found = sorted((os.path.join(p, n) for n in names
                            if n.lower().endswith(IMAGE_EXTS) and os.path.isfile(os.path.join(p, n))), key=str.casefold)
            if not found:
                skipped.append((p, "폴더 바로 안에 이미지가 없다(하위 폴더는 보지 않는다)"))
            cand = found
        elif not os.path.isfile(p):
            skipped.append((p, "파일이 없다"))
            continue
        elif not p.lower().endswith(IMAGE_EXTS):
            skipped.append((p, "이미지 파일이 아니다(" + ", ".join(e[1:] for e in IMAGE_EXTS) + ")"))
            continue
        else:
            cand = [p]
        for f in cand:
            k = os.path.normcase(os.path.abspath(f))
            if k not in seen:
                seen.add(k)
                files.append(f)
    return files, skipped


def unique_path(folder, stem, ext):
    """folder/stem.ext, or stem_1.ext, stem_2.ext ... when taken. The file is created (empty) so it is reserved."""
    os.makedirs(folder, exist_ok=True)
    n = 0
    while True:
        p = os.path.join(folder, f"{stem}{'' if n == 0 else f'_{n}'}{ext}")
        try:
            with open(p, "x", encoding="utf-8"):
                return p
        except FileExistsError:
            n += 1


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


def needed_models(settings):
    if settings.direction == "horizontal":
        return [settings.horizontal_model]
    if settings.direction == "vertical":
        return [settings.vertical_model]
    return list(dict.fromkeys([settings.vertical_model, settings.horizontal_model]))


def _cloud_name(model):
    """'x:cloud', 'x-cloud', 'x:7b-cloud', 'x-cloud:latest' style names (Ollama cloud models)."""
    name, _, tag = full_name(model).rpartition(":")
    return tag == "cloud" or tag.endswith("-cloud") or name.endswith("-cloud")


def network_path_reason(path):
    """Why writing to path would leave this PC (UNC share or mapped network drive), else None."""
    # the written path first (no file system access), then the resolved one: a local folder link to a share
    # resolves to the share. realpath opens the path, so it only runs on paths that are already known to be local.
    for p in (os.path.abspath(path), None):
        if p is None:
            p = os.path.realpath(os.path.abspath(path))
        if p.upper().startswith("\\\\?\\UNC\\") or (p.startswith("\\\\") and not p.startswith("\\\\?\\")):
            return f"네트워크 공유 경로다: {path}"
        drive = os.path.splitdrive(p[4:] if p.startswith("\\\\?\\") else p)[0]
        if sys.platform == "win32" and drive:
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4:  # DRIVE_REMOTE
                return f"네트워크 드라이브다: {path}"
    return None


def fallback_langs(settings):
    return ("ch", "korean") if settings.fallback_lang == "auto" else (settings.fallback_lang,)


def preflight(settings, vlm=None, fallback=None):
    """Problems that must be fixed before starting (empty list = ready). Nothing is downloaded or installed.
    PP-OCRv5 is not one of them: it only replaces repetition loops, and a loop with no usable PP-OCRv5 model marks
    that image alone "루프, 대체 불가" (`fallback` stays in the signature for callers)."""
    problems = []
    if settings.direction not in DIRECTIONS:
        problems.append(f"방향 모드는 {', '.join(DIRECTIONS)} 중 하나: {settings.direction!r}")
    if settings.fallback_lang not in LANGS:
        problems.append(f"PP-OCRv5 언어는 {', '.join(LANGS)} 중 하나: {settings.fallback_lang!r}")
    try:
        check_model_url(settings.ollama_url)
    except NotLoopback as e:
        return problems + [f"모델 주소 거부: {e}"]
    if vlm is None:
        vlm = OllamaVLM(settings.ollama_url)
    net = network_path_reason(settings.out_dir) if settings.out_dir else None
    if net:
        problems.append(f"출력 폴더는 이 PC 안이어야 한다(결과가 다른 컴퓨터로 전송됨): {net}")
    try:
        rows = [m if isinstance(m, dict) else {"name": m} for m in vlm.models()]
    except (OSError, OllamaError) as e:
        problems.append(f"Ollama 가 꺼져 있거나 응답하지 않는다({settings.ollama_url}): {e}. Ollama 를 켜고 다시 시작하세요.")
        rows = None
    if rows is not None:
        have = {full_name(r.get("name") or r.get("model") or ""): r for r in rows}
        for m in needed_models(settings):
            row = have.get(full_name(m))
            if row is None:
                problems.append(f"Ollama 모델 없음: {m}. 설치: ollama pull {m}")
            elif row.get("remote_host") or row.get("remote_model") or _cloud_name(m):
                problems.append(f"클라우드 모델이라 쓸 수 없다(이미지가 외부로 나감): {m}")
    return problems


_PPOCR_ARGS = "use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False"
_PPOCR_CTOR = {"korean": "PaddleOCR(lang='korean', " + _PPOCR_ARGS + ")",
               "ch": "PaddleOCR(text_recognition_model_name='PP-OCRv5_server_rec', " + _PPOCR_ARGS + ")",
               "en": "PaddleOCR(lang='en', " + _PPOCR_ARGS + ")"}


def ppocr_install_command(langs):
    """The one-time download command (README '설치') for the recognisers `langs` need. Run by the owner, not the app."""
    return ('python -c "from paddleocr import PaddleOCR; ' + "; ".join(_PPOCR_CTOR[lang] for lang in langs) + '"')


def unload_app_models(settings, vlm=None):
    """Unload this app's models (reading and translation) if Ollama lists them as loaded (used after the engine was killed).
    Returns dict(unloaded, failed, error). Other models the owner loaded are left alone."""
    out = {"unloaded": [], "failed": [], "error": ""}
    try:
        check_model_url(settings.ollama_url)
        vlm = vlm or OllamaVLM(settings.ollama_url)
        loaded = {full_name(m) for m in vlm.client.loaded()}
    except (NotLoopback, OSError, OllamaError) as e:
        out["error"] = str(e) or type(e).__name__
        return out
    for m in dict.fromkeys([m for m in (settings.vertical_model, settings.horizontal_model, settings.translate_model,
                                        settings.translate_model_other, settings.translate_model_fast) if m]):
        if full_name(m) in loaded:
            out["unloaded" if vlm.unload(m) else "failed"].append(m)
    return out


def translate_models(settings):
    """{model: role} the translation may use with these settings, in the order they run."""
    if settings.translate_fast:
        return {settings.translate_model_fast: "translate_fast"}
    other = settings.translate_model_other
    if other and full_name(other) != full_name(settings.translate_model):
        return {settings.translate_model: "translate_main", other: "translate_other"}
    return {settings.translate_model: "translate"}


def check_report(settings, vlm=None, fallback=None):
    """What the start screen shows: Ollama up or not, each needed model present or not (with the install command),
    missing PP-OCRv5 folders. `problems`/`ready` are exactly preflight() (the go/no-go used by `read`): a missing
    translation model is only shown in `translate_models`, reading works without it."""
    roles = {settings.vertical_model: "vertical", settings.horizontal_model: "horizontal"}
    rep = {"ollama": {"url": settings.ollama_url, "running": False, "error": ""},
           "models": [{"name": m, "role": roles.get(m, ""), "present": None, "cloud": False,
                       "install": f"ollama pull {m}"} for m in needed_models(settings)],
           "translate_models": [{"name": m, "role": role, "present": None, "cloud": False,
                                 "install": f"ollama pull {m}"} for m, role in translate_models(settings).items()],
           "ppocr": {"root": settings.ppocr_dir, "missing": [], "available": [], "install": "", "install_korean": ""}}
    try:
        check_model_url(settings.ollama_url)
    except NotLoopback as e:
        rep["ollama"]["error"] = f"모델 주소 거부: {e}"
        vlm = False
    if vlm is not False:
        vlm = vlm or OllamaVLM(settings.ollama_url)
        try:
            rows = [m if isinstance(m, dict) else {"name": m} for m in vlm.models()]
            rep["ollama"]["running"] = True
            have = {full_name(r.get("name") or r.get("model") or ""): r for r in rows}
            for m in rep["models"] + rep["translate_models"]:
                row = have.get(full_name(m["name"]))
                m["present"] = row is not None
                m["cloud"] = bool(row and (row.get("remote_host") or row.get("remote_model"))) or _cloud_name(m["name"])
        except (OSError, OllamaError) as e:
            rep["ollama"]["error"] = str(e) or type(e).__name__
    fallback = fallback or PPOCR(settings.ppocr_dir)
    if settings.fallback_lang in LANGS:
        langs = fallback_langs(settings)
        rep["ppocr"]["missing"] = fallback.missing(langs)
        rep["ppocr"]["available"] = [lang for lang in langs if not fallback.missing((lang,))]
        lacking = [lang for lang in langs if lang not in rep["ppocr"]["available"]]
        other = [lang for lang in lacking if lang != "korean"]  # the Korean recogniser is optional: its own command
        rep["ppocr"]["install"] = ppocr_install_command(other) if other else ""
        rep["ppocr"]["install_korean"] = ppocr_install_command(["korean"]) if "korean" in lacking else ""
    rep["problems"] = preflight(settings, vlm or None, fallback)
    rep["ready"] = not rep["problems"]
    return rep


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
    try:
        check_model_url(settings.ollama_url)
    except NotLoopback as e:
        raise EngineError(f"모델 주소 거부: {e}") from None
    net = network_path_reason(settings.out_dir)
    if net:
        raise EngineError(f"출력 폴더는 이 PC 안이어야 한다: {net}")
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
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=SUMMARY_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(results)
    return path
