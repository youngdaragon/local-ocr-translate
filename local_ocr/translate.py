"""Text already read from images -> Korean, with local models only (one direction: any language -> Korean).

- a page is cut at blank lines, long paragraphs at sentence ends (translate_text.py); every piece is asked on its own
  and put back in place, so none can go missing. A piece without a usable answer is marked in the output and the page
  is 'check'.
- pages are grouped by model (settings.translate_models) and each model is unloaded before the next one is loaded, as
  for reading.
- the text files written by `read` are only read here; a translation is a new file <name>.ko.txt.
"""
import os
import re
import time

from .files import network_path_reason, unique_path, write_csv
from .lang import detect_language, is_korean, script_counts
from .ollama import OllamaClient, OllamaError, by_name, full_name, is_cloud
from .settings import require_local, translate_models
from .translate_text import build_prompt, check_answer, split_pieces

# as measured on 2026-12-14 (temperature 0, seed 42, num_ctx 4096), with room for a whole paragraph in the answer
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 2048}
FIELDS = ("lang", "translation_output", "translate_model", "translate_seconds", "translate_status", "translate_note")
SUMMARY_FIELDS = ("file", "output") + FIELDS
DONE, CHECK, SKIPPED, ERROR, STOPPED = "done", "check", "skipped", "error", "stopped"


class OllamaText:
    def __init__(self, url):
        self.client = OllamaClient(url)

    def models(self):
        return self.client.model_rows()

    def generate(self, model, prompt, options, should_stop):
        return self.client.chat(model, prompt, think=False, should_stop=should_stop, options=options)

    def unload(self, model):
        return self.client.unload(model)


def model_for(settings, lang):
    if settings.translate_fast:
        return settings.translate_model_fast
    other = settings.translate_model_other
    if other and full_name(other) != full_name(settings.translate_model) and lang not in ("en", "ja", "zh"):
        return other
    return settings.translate_model


class _ModelError(Exception):
    pass


class _Stopped(Exception):
    pass


def _ask(llm, model, text, lang, stop):
    """(translation, '') or (last answer, problem). One more try with another seed when the answer is unusable."""
    for retry in (False, True):
        out = llm.generate(model, build_prompt(text, lang, retry), {**OPTIONS, "seed": OPTIONS["seed"] + retry}, stop)
        if out.get("stopped"):
            raise _Stopped
        if out.get("error"):
            if "repeat" not in out["error"]:
                raise _ModelError(out["error"])
            llm.unload(model)  # a repeat-limit abort can leave the runner failing later requests
            t, why = "", "같은 말 반복"
        else:
            t, why = check_answer(text, out.get("text", ""), out.get("done_reason"))
        if not why:
            break
    return t, why


# ---- a run ----
def _row(item):
    return {"file": item["file"], "output": item.get("output", ""), "lang": "", "lang_how": "", "translation": "",
            "translation_output": "", "translate_model": "", "translate_seconds": 0.0, "translate_status": STOPPED,
            "translate_note": ""}


def _plan(item):
    """Read the text and decide the language. Returns (result row, pieces); each piece with whether to translate it."""
    r = _row(item)
    net = network_path_reason(r["output"])
    if net:
        r.update(translate_status=ERROR, translate_note=f"이 PC 안의 글 파일만 번역한다: {net}")
        return r, []
    try:
        with open(r["output"], encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        r.update(translate_status=ERROR, translate_note=f"읽은 글 파일을 열 수 없다: {e}")
        return r, []
    asked = item.get("lang") or "auto"
    lang, how = detect_language(text) if asked == "auto" else (asked, "직접 지정")
    pieces = split_pieces(text)
    r.update(lang=lang, lang_how=how)
    by_hand = asked not in ("auto", "ko")
    todo = [p for p in pieces if _to_translate(p.text, by_hand)]
    if lang == "none" or not script_counts(text):
        r.update(translate_status=SKIPPED, translate_note="번역할 글이 없음")
    elif lang == "ko" or not todo:
        note = "한국어라 건너뜀"
        if any(sum(script_counts(p.text).values()) >= 20 for p in todo):
            note += ". 외국어 문단이 섞여 있음: 번역하려면 언어를 직접 고르세요"
        r.update(lang="ko", translate_status=SKIPPED, translate_note=note)
    return r, [(p, _to_translate(p.text, by_hand)) for p in pieces]


def _to_translate(text, by_hand=False):
    """Not for numbers only, nor Korean. With a language given by hand, also Korean paragraphs with foreign parts."""
    n = script_counts(text)
    if by_hand and is_korean(text):  # foreign words, but not acronyms such as PDF
        return any(not w.isupper() and not script_counts(w).get("hangul") for w in re.findall(r"[^\W\d_]{2,}", text))
    return bool(n) and not is_korean(text)


def _model_problem(installed, model):
    row = installed.get(full_name(model))
    if row is None:
        return f"번역 모델 없음: {model}. 설치: ollama pull {model}"
    if is_cloud(model, row):
        return f"클라우드 모델이라 쓸 수 없다(글이 외부로 나감): {model}"
    return ""


def run(items, settings, llm=None, progress=None, should_stop=None, on_start=None, on_result=None):
    """items: dicts with file (image), output (text file written by read), lang ('auto' or a code of LANGS).
    progress(done, total, message) counts pieces. Returns dict(results, stopped, unload_failed)."""
    require_local(settings)
    llm = llm or OllamaText(settings.ollama_url)
    stop, report = should_stop or (lambda: False), progress or (lambda *a: None)
    tell = on_result or (lambda r: None)
    plans, results = [], []
    report(0, 0, "번역 준비")
    for item in items:
        if stop():
            results.append(_row(item))
            continue
        r, pieces = _plan(item)
        results.append(r)
        if r["translate_status"] == STOPPED:
            r["translate_model"] = model_for(settings, r["lang"])
            plans.append((r, pieces))
        else:
            tell(r)
    left = {id(r): sum(todo for _, todo in pieces) for r, pieces in plans}
    count = {"done": 0, "total": sum(left.values())}
    report(0, count["total"], "번역 준비")

    def fail(r, why):
        r.update(translate_status=ERROR, translate_note=why)
        count["done"] += left[id(r)]
        report(count["done"], count["total"], f"{os.path.basename(r['file'])} 번역 못 함")
        tell(r)

    installed, rows_error = {}, ""
    if plans and not stop():
        try:
            installed = by_name(llm.models())
        except (OSError, OllamaError) as e:
            rows_error = f"Ollama 가 꺼져 있거나 응답하지 않는다: {e}"
    loaded = ""
    try:
        for model in translate_models(settings):
            group = [p for p in plans if p[0]["translate_model"] == model]
            if not group or stop():
                continue
            problem = rows_error or _model_problem(installed, model) or (loaded and f"앞 모델({loaded})을 내리지 못해 번역하지 않았다")
            if problem:
                fast = settings.translate_model_fast
                if (not settings.translate_fast and model != fast and not rows_error and not loaded
                        and not _model_problem(installed, fast)):
                    problem += f". '빠르게'를 켜면 이 모델 대신 {fast} 로 번역한다"
                for r, _ in group:
                    fail(r, problem)
                continue
            loaded = model
            for r, pieces in group:
                if stop():
                    break
                if on_start:
                    on_start(r)
                try:
                    _translate_one(r, pieces, settings, llm, model, stop, count, report)
                except _Stopped:
                    break
                except (_ModelError, OSError) as e:
                    done_here = left[id(r)] - r.pop("_left", left[id(r)])
                    left[id(r)] -= done_here
                    hint = "" if settings.translate_fast or model == settings.translate_model_fast else \
                        f". '빠르게'를 켜면 {settings.translate_model_fast} 로 번역한다"
                    fail(r, f"번역 오류({model}): {e}{hint}")
                    continue
                tell(r)
            if llm.unload(model):
                loaded = ""
    finally:
        if loaded:
            try:
                loaded = "" if llm.unload(loaded) else loaded
            except Exception:
                pass
    return {"results": results, "stopped": bool(stop()), "unload_failed": loaded}


def _translate_one(r, pieces, settings, llm, model, stop, count, report):
    t0, name = time.monotonic(), os.path.basename(r["file"])
    out, problems, answered = [], [], 0
    r["_left"] = todo = sum(ask for _, ask in pieces)
    for i, (p, ask) in enumerate(pieces):
        if ask:
            if stop():
                raise _Stopped
            report(count["done"], count["total"], f"{name} 번역 중 ({model})")
            text, why = _ask(llm, model, p.text, r["lang"], stop)
            answered += bool(text)
            if why:
                problems.append(why)
                text = f"[확인 필요: {why}]\n{text}" if text else f"[번역 실패: {why}. 아래는 원문]\n{p.text}"
            count["done"] += 1
            r["_left"] -= 1
            report(count["done"], count["total"], f"{name} 번역 중 ({model})")
        else:
            text = p.text
        out.append(text + (p.sep or (" " if i + 1 < len(pieces) else "")))
    r.pop("_left")
    r["translate_seconds"] = round(time.monotonic() - t0, 2)
    if not answered:
        r.update(translate_status=ERROR, translate_note=f"쓸 수 있는 답이 없음: {', '.join(dict.fromkeys(problems))}")
        return
    r["translation"] = "".join(out)
    stem = os.path.splitext(os.path.basename(r["output"]))[0]
    path = unique_path(settings.out_dir, stem + ".ko", ".txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(r["translation"])
    r.update(translation_output=path, translate_status=CHECK if problems else DONE)
    if problems:
        r["translate_note"] = f"확인 필요 {len(problems)}/{todo}곳: {', '.join(dict.fromkeys(problems))}"


def write_summary(out_dir, results):
    """Summary of a translate-only run (a read run has these columns in its own summary.csv)."""
    path = unique_path(out_dir, "translate_summary", ".csv")
    write_csv(path, SUMMARY_FIELDS, results)
    return path
