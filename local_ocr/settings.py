"""Settings of one run, the default models, and which models a run with these settings uses."""
from dataclasses import dataclass, field

from .files import network_path_reason
from .netguard import NotLoopback, check_model_url
from .ollama import full_name
from .ppocr import default_model_root

VERTICAL_MODEL = "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF:latest"
HORIZONTAL_MODEL = "qwen2.5vl:7b"
# translation to Korean (local_ocr/translate.py): one translation model for every language, a small one for "빠르게".
# Measured: docs/design.md.
TRANSLATE_MODEL = "hf.co/tencent/Hy-MT3-30B-A3B-GGUF:Q4_K_M"
TRANSLATE_MODEL_FAST = "gemma4:latest"
DIRECTIONS = ("auto", "horizontal", "vertical")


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


def require_local(settings):
    """Refuse a run whose model address or output folder is not on this PC."""
    try:
        check_model_url(settings.ollama_url)
    except NotLoopback as e:
        raise EngineError(f"모델 주소 거부: {e}") from None
    net = network_path_reason(settings.out_dir)
    if net:
        raise EngineError(f"출력 폴더는 이 PC 안이어야 한다: {net}")


def needed_models(settings):
    if settings.direction == "horizontal":
        return [settings.horizontal_model]
    if settings.direction == "vertical":
        return [settings.vertical_model]
    return list(dict.fromkeys([settings.vertical_model, settings.horizontal_model]))


def fallback_langs(settings):
    return ("ch", "korean") if settings.fallback_lang == "auto" else (settings.fallback_lang,)


def translate_models(settings):
    """{model: role} the translation may use with these settings, in the order they run."""
    if settings.translate_fast:
        return {settings.translate_model_fast: "translate_fast"}
    other = settings.translate_model_other
    if other and full_name(other) != full_name(settings.translate_model):
        return {settings.translate_model: "translate_main", other: "translate_other"}
    return {settings.translate_model: "translate"}
