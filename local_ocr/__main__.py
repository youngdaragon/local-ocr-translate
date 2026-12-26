import argparse
import json
import os
import sys
import threading

from .direction import METHODS, detect_file


def _out(text, stream=None):
    (stream or sys.stdout).buffer.write((text + "\n").encode("utf-8"))
    (stream or sys.stdout).flush()


def _settings(a, out):
    from . import engine
    return engine.Settings(out_dir=out, direction=a.direction, ollama_url=a.ollama_url, vertical_model=a.vertical_model,
                           horizontal_model=a.horizontal_model, fallback_lang=a.fallback_lang,
                           translate_model=a.translate_model, translate_model_other=a.translate_model_other,
                           translate_model_fast=a.translate_model_fast, translate_fast=a.translate_fast,
                           **({"ppocr_dir": a.ppocr_dir} if a.ppocr_dir else {}))


def _json_stdout():
    """Keep the real stdout for JSON lines only; anything else written to fd 1 (library logs, native code) goes to
    stderr. Returns emit(dict)."""
    sys.stdout.flush()
    fd = os.dup(1)
    os.dup2(2, 1)
    out = os.fdopen(fd, "wb", buffering=0)
    lock = threading.Lock()

    def emit(obj):
        with lock:
            out.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    return emit


def _stdin_stop():
    """A 'stop' line on stdin, or stdin closing (the window went away), stops the run."""
    ev = threading.Event()

    def watch():
        try:
            for line in sys.stdin.buffer:
                if line.strip() == b"stop":
                    break
        except (OSError, ValueError):
            pass
        ev.set()
    threading.Thread(target=watch, daemon=True).start()
    return ev.is_set


def _read_jsonl(a):
    """`read --jsonl`: one JSON object per stdout line (skipped, not_ready, error, progress, start, result,
    translate_start, translate_result, done)."""
    from . import engine, netguard
    emit = _json_stdout()
    netguard.install()
    stop = _stdin_stop()
    s = _settings(a, a.out)
    try:
        files, skipped = engine.expand_inputs(_inputs(a))
    except (OSError, UnicodeDecodeError) as e:
        emit({"type": "error", "message": f"목록 파일을 읽을 수 없다: {a.list} ({e})"})
        return 2
    for p, why in skipped:
        emit({"type": "skipped", "path": p, "reason": why})
    if not files:
        emit({"type": "error", "message": "읽을 이미지가 없다"})
        return 2
    problems = engine.preflight(s)
    if problems:
        emit({"type": "not_ready", "problems": problems})
        return 2
    res = {}
    try:
        res = engine.run(files, s, should_stop=stop,
                         progress=lambda d, t, m: emit({"type": "progress", "done": d, "total": t, "message": m}),
                         on_start=lambda r: emit({"type": "start", "file": r["file"], "model": r["model"],
                                                  "direction": r["direction"]}),
                         on_result=lambda r: emit({"type": "result", **r}))
        if a.translate:
            _translate_read(res, s, stop, **_translate_events(emit))
    except (engine.EngineError, OSError) as e:  # OSError: summary.csv could not be written
        emit({"type": "error", "message": str(e), "unload_failed": res.get("unload_failed", "")})
        return 2
    emit({"type": "done", "summary": res["summary"], "stopped": res["stopped"], "unload_failed": res.get("unload_failed", ""),
          "total": len(files), "ok": sum(1 for r in res["results"] if r["status"] == "done")})
    return _exit_code(res)


def _exit_code(res):
    bad = any(r.get("status", "done") != "done" or r.get("translate_status", "") in ("error", "stopped", "check")
              for r in res["results"])
    return 1 if res["stopped"] or res.get("unload_failed") or bad else 0


def _translate_events(emit):
    return {"progress": lambda d, t, m: emit({"type": "progress", "done": d, "total": t, "message": m}),
            "on_start": lambda r: emit({"type": "translate_start", "file": r["file"], "model": r["translate_model"],
                                        "lang": r["lang"], "lang_how": r["lang_how"]}),
            "on_result": lambda r: emit({"type": "translate_result", **r})}


def _translate_read(res, s, stop, **callbacks):
    """After reading every image: translate what was read and add it to the results and to this run's summary.csv."""
    from . import engine, translate
    read = [r for r in res["results"] if r["status"] == "done"]
    if not read or res["stopped"]:
        return
    if res["unload_failed"]:  # do not load a second model
        for r in read:
            r.update(translate_status="error", translate_note=f"읽기 모델({res['unload_failed']})을 내리지 못해 번역하지 않았다")
            if callbacks.get("on_result"):
                callbacks["on_result"](r)
    else:
        tr = translate.run([{"file": r["file"], "output": r["output"], "lang": "auto"} for r in read], s,
                           should_stop=stop, **callbacks)
        for r, t in zip(read, tr["results"]):
            r.update({k: t[k] for k in translate.FIELDS + ("translation", "lang_how")})
        res.update(stopped=tr["stopped"], unload_failed=tr["unload_failed"])
    try:
        engine.write_summary(s.out_dir, res["results"], res["summary"])
    except PermissionError:  # opened in Excel meanwhile
        res["summary"] = engine.write_summary(s.out_dir, res["results"])


def _translate(a):
    """`translate`: text files (or the window's --list of image/text/language) -> Korean, no image is read."""
    from . import engine, netguard, translate
    emit = _json_stdout() if a.jsonl else None
    netguard.install()
    stop = _stdin_stop() if a.jsonl else None

    def fail(msg, left=""):
        emit({"type": "error", "message": msg, "unload_failed": left}) if emit else _out(f"[오류] {msg}", sys.stderr)
        return 2
    s = _settings(a, a.out)
    items = [{"file": p, "output": p, "lang": a.lang} for p in a.inputs]
    if a.list:
        net = engine.network_path_reason(a.list)
        if net:
            return fail(f"목록 파일은 이 PC 안이어야 한다: {net}")
        try:
            with open(a.list, encoding="utf-8-sig") as f:
                items += [{"file": str(i["file"]), "output": str(i["output"]),
                           "lang": i.get("lang") if i.get("lang") in translate.LANGS else "auto"} for i in json.load(f)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            return fail(f"목록 파일을 읽을 수 없다: {a.list} ({e})")
    if not items:
        return fail("번역할 글이 없다")
    try:
        res = translate.run(items, s, should_stop=stop, **(_translate_events(emit) if emit else {
            "progress": lambda d, t, m: _out(f"[{d}/{t}] {m}", sys.stderr)}))
    except (engine.EngineError, OSError) as e:
        return fail(str(e))
    try:
        summary = translate.write_summary(s.out_dir, res["results"])
    except OSError as e:
        return fail(f"번역 요약을 저장하지 못했다: {e}", res["unload_failed"])
    if emit:
        emit({"type": "done", "summary": summary, "stopped": res["stopped"], "unload_failed": res["unload_failed"],
              "total": len(items), "ok": sum(1 for r in res["results"] if r["translate_status"] in ("done", "skipped"))})
    else:
        _print_translations(res["results"])
        _out(f"요약: {summary}")
        if res["unload_failed"]:
            _out(f"[경고] 모델을 내리지 못했다: {res['unload_failed']} (ollama stop {res['unload_failed']})", sys.stderr)
    return _exit_code(res)


def _print_translations(results):
    for r in results:
        if r.get("translate_status"):
            _out(f"번역 {r['translate_status']}\t{r['lang']}\t{r.get('translate_model', '')}\t{r.get('translate_seconds', 0)}s\t"
                 f"{r['file']}\t{' '.join(x for x in (r.get('translation_output'), r['translate_note']) if x)}")


def _leave(code):
    """The stdin watcher is still blocked in a pipe read; letting the interpreter finalise under it crashes on Windows
    (0xC0000005). Everything is written (unbuffered JSON, summary closed), so leave at once."""
    sys.stderr.flush()
    os._exit(code)


def _inputs(a):
    """Command-line inputs plus the lines of --list (UTF-8, one path per line: no command-line length limit)."""
    paths = list(a.inputs)
    if a.list:
        with open(a.list, encoding="utf-8-sig") as f:
            paths += [line.rstrip("\r\n") for line in f if line.strip()]
    return paths


def _unload(a):
    """`unload`: unload this app's models if loaded (the window runs this after it had to kill the engine)."""
    from . import engine, netguard
    netguard.install()
    res = engine.unload_app_models(_settings(a, ""))
    sys.stdout.buffer.write((json.dumps(res, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()
    return 1 if res["failed"] or res["error"] else 0


def _check(a):
    """`check`: the start screen's status as one JSON object on stdout."""
    from . import engine, netguard
    netguard.install()
    rep = engine.check_report(_settings(a, a.out))
    sys.stdout.buffer.write((json.dumps(rep, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()
    return 0


def _read(a):
    from . import engine, netguard
    if a.jsonl:
        _leave(_read_jsonl(a))
    netguard.install()  # this process talks to loopback only
    s = _settings(a, a.out)
    files, skipped = engine.expand_inputs(_inputs(a))
    for p, why in skipped:
        _out(f"[건너뜀] {p}: {why}", sys.stderr)
    if not files:
        _out("[오류] 읽을 이미지가 없다", sys.stderr)
        return 2
    problems = engine.preflight(s)
    if problems:
        for p in problems:
            _out(f"[준비 안 됨] {p}", sys.stderr)
        return 2
    try:
        show = {"progress": lambda d, t, m: _out(f"[{d}/{t}] {m}", sys.stderr)}
        res = engine.run(files, s, **show)
        if a.translate:
            _translate_read(res, s, None, **show)
    except engine.EngineError as e:
        _out(f"[오류] {e}", sys.stderr)
        return 2
    for r in res["results"]:
        flag = " [루프→PP-OCRv5]" if r["loop_replaced"] else ""
        _out(f"{r['status']}\t{r['direction']}\t{r['model']}{flag}\t{r['seconds']}s\t{r['file']}\t{r['output'] or r['error']}")
    _print_translations(res["results"])
    _out(f"요약: {res['summary']}")
    if res.get("unload_failed"):
        _out(f"[경고] 모델을 내리지 못했다: {res['unload_failed']} (ollama stop {res['unload_failed']})", sys.stderr)
    return _exit_code(res)


def main(argv=None):
    from . import engine
    from .lang import LANGS
    ap = argparse.ArgumentParser(prog="python -m local_ocr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("direction", help="detect text direction of an image (no LLM)")
    d.add_argument("image")
    d.add_argument("--method", choices=METHODS, default="boxes")
    d.add_argument("--regions", action="store_true", help="include per-region details")
    r = sub.add_parser("read", help="read text from images with local models only")
    r.add_argument("inputs", nargs="*", help="image files or folders")
    r.add_argument("--list", help="UTF-8 text file with one image file or folder per line (added to inputs)")
    r.add_argument("--out", required=True, help="output folder")
    r.add_argument("--jsonl", action="store_true",
                   help="JSON event per stdout line; a 'stop' line on stdin (or stdin closing) stops the run")
    r.add_argument("--translate", action="store_true", help="translate everything read to Korean after reading")
    t = sub.add_parser("translate", help="translate text files to Korean with local models only (<name>.ko.txt)")
    t.add_argument("inputs", nargs="*", help="UTF-8 text files, e.g. the .txt files `read` wrote")
    t.add_argument("--list", help='JSON file [{"file": image, "output": text file, "lang": code or "auto"}, ...]')
    t.add_argument("--lang", choices=("auto", *LANGS), default="auto", help="language of the inputs")
    t.add_argument("--out", required=True, help="output folder")
    t.add_argument("--jsonl", action="store_true", help="events and stop as for `read --jsonl`")
    c = sub.add_parser("check", help="readiness (Ollama, models, PP-OCRv5) as JSON")
    c.add_argument("--out", default="", help="output folder to check (optional)")
    u = sub.add_parser("unload", help="unload this app's models from Ollama if loaded (JSON result)")
    for p in (r, t, c, u):
        p.add_argument("--direction", choices=engine.DIRECTIONS, default="auto")
        p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="loopback only")
        p.add_argument("--vertical-model", default=engine.VERTICAL_MODEL)
        p.add_argument("--horizontal-model", default=engine.HORIZONTAL_MODEL)
        p.add_argument("--ppocr-dir", help="folder holding the PP-OCRv5 model folders (default: ~/.paddlex/official_models)")
        p.add_argument("--fallback-lang", choices=("auto", "ch", "korean", "en"), default="auto")
        p.add_argument("--translate-model", default=engine.TRANSLATE_MODEL, help="every language")
        p.add_argument("--translate-model-other", default="",
                       help="if given: languages other than English, Japanese, Chinese")
        p.add_argument("--translate-model-fast", default=engine.TRANSLATE_MODEL_FAST, help="used with --translate-fast")
        p.add_argument("--translate-fast", action="store_true", help="--translate-model-fast for every language")
    a = ap.parse_args(argv)
    if a.cmd == "read":
        if not a.inputs and not a.list:
            ap.error("read: give image files/folders or --list FILE")
        return _read(a)
    if a.cmd == "translate":
        return _leave(_translate(a)) if a.jsonl else _translate(a)
    if a.cmd == "unload":
        return _unload(a)
    if a.cmd == "check":
        return _check(a)
    res = detect_file(a.image, method=a.method)
    if not a.regions:
        res["regions"] = [{k: reg[k] for k in ("bbox", "direction")} for reg in res["regions"]]
    sys.stdout.buffer.write((json.dumps(res, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
