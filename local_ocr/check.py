"""Is everything ready? preflight() is the go/no-go before reading, check_report() what the start screen shows. Also
unloading this app's models after the engine had to be killed. Nothing is downloaded or installed here."""
from . import memory
from .files import network_path_reason
from .netguard import NotLoopback, check_model_url
from .ollama import OllamaError, by_name, full_name, is_cloud
from .ppocr import LANGS, PPOCR
from .read import OllamaVLM
from .settings import DIRECTIONS, fallback_langs, needed_models, translate_models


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
        have = by_name(vlm.models())
    except (OSError, OllamaError) as e:
        problems.append(f"Ollama 가 꺼져 있거나 응답하지 않는다({settings.ollama_url}): {e}. Ollama 를 켜고 다시 시작하세요.")
        have = None
    if have is not None:
        for m in needed_models(settings):
            row = have.get(full_name(m))
            if row is None:
                problems.append(f"Ollama 모델 없음: {m}. 설치: ollama pull {m}")
            elif is_cloud(m, row):
                problems.append(f"클라우드 모델이라 쓸 수 없다(이미지가 외부로 나감): {m}")
    return problems


_PPOCR_ARGS = "use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False"
_PPOCR_CTOR = {"korean": "PaddleOCR(lang='korean', " + _PPOCR_ARGS + ")",
               "ch": "PaddleOCR(text_recognition_model_name='PP-OCRv5_server_rec', " + _PPOCR_ARGS + ")",
               "en": "PaddleOCR(lang='en', " + _PPOCR_ARGS + ")"}


def ppocr_install_command(langs):
    """The one-time download command (README '설치') for the recognisers `langs` need. Run by the owner, not the app."""
    return ('python -c "from paddleocr import PaddleOCR; ' + "; ".join(_PPOCR_CTOR[lang] for lang in langs) + '"')


def _installed(client, rows):
    """The models the user can pick: [{name, size in bytes (0: unknown), vision (None: unknown)}] by name. Not the cloud
    models, nor those that cannot write text (embeddings)."""
    out, answers = [], True
    for name, row in sorted(rows.items(), key=lambda r: r[0].lower()):
        if is_cloud(name, row):
            continue
        try:
            caps = client.capabilities(row) if answers else row.get("capabilities")
        except OSError:  # no answer in time: do not wait again for each of the others
            caps, answers = None, False
        if caps is None or "completion" in caps:
            out.append({"name": name, "size": row.get("size") or 0, "vision": None if caps is None else "vision" in caps})
    return out


def check_report(settings, vlm=None, fallback=None):
    """What the start screen shows: Ollama up or not, each needed model present or not (with the install command),
    missing PP-OCRv5 folders. `problems`/`ready` are exactly preflight() (the go/no-go used by `read`): a missing
    translation model is only shown in `translate_models`, reading works without it. `installed` (None: no answer from
    Ollama) and `memory` (bytes, 0: unknown) are for picking models in the window."""
    roles = {settings.vertical_model: "vertical", settings.horizontal_model: "horizontal"}
    if settings.direction == "vertical":
        roles = {settings.vertical_model: "vertical"}
    elif settings.direction == "auto" and settings.vertical_model == settings.horizontal_model:
        roles = {settings.vertical_model: "both"}
    rep = {"ollama": {"url": settings.ollama_url, "running": False, "error": ""},
           "models": [{"name": m, "role": roles.get(m, ""), "present": None, "cloud": False,
                       "install": f"ollama pull {m}"} for m in needed_models(settings)],
           "translate_models": [{"name": m, "role": role, "present": None, "cloud": False,
                                 "install": f"ollama pull {m}"} for m, role in translate_models(settings).items()],
           "installed": None, "memory": {"ram": memory.ram(), "vram": memory.vram()},
           "ppocr": {"root": settings.ppocr_dir, "missing": [], "available": [], "install": "", "install_korean": ""}}
    try:
        check_model_url(settings.ollama_url)
    except NotLoopback as e:
        rep["ollama"]["error"] = f"모델 주소 거부: {e}"
        vlm = False
    if vlm is not False:
        vlm = vlm or OllamaVLM(settings.ollama_url)
        try:
            have = by_name(vlm.models())
            rep["ollama"]["running"] = True
            for m in rep["models"] + rep["translate_models"]:
                row = have.get(full_name(m["name"]))
                m["present"] = row is not None
                m["cloud"] = is_cloud(m["name"], row)
            rep["installed"] = _installed(vlm.client, have)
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
