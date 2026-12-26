"""The JSON-lines side of the command line, spoken with the Tauri window (app/src-tauri/src/engine.rs): events on
stdout, 'stop' on stdin."""
import json
import os
import sys
import threading


def json_stdout():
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


def stdin_stop():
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


def translate_events(emit):
    return {"progress": lambda d, t, m: emit({"type": "progress", "done": d, "total": t, "message": m}),
            "on_start": lambda r: emit({"type": "translate_start", "file": r["file"], "model": r["translate_model"],
                                        "lang": r["lang"], "lang_how": r["lang_how"]}),
            "on_result": lambda r: emit({"type": "translate_result", **r})}


def leave(code):
    """The stdin watcher is still blocked in a pipe read; letting the interpreter finalise under it crashes on Windows
    (0xC0000005). Everything is written (unbuffered JSON, summary closed), so leave at once."""
    sys.stderr.flush()
    os._exit(code)
