"""Minimal client for a local Ollama server (http.client: no proxy, no redirects, loopback address only)."""
import contextlib
import http.client
import json
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

from .netguard import check_model_url

# Same request options as the measurement in docs/design.md.
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 8192, "num_predict": 3072}


class OllamaError(RuntimeError):
    pass


def full_name(model: str) -> str:
    """'qwen2.5vl:7b' stays, 'foo' -> 'foo:latest' (how /api/tags lists models)."""
    last = model.rsplit("/", 1)[-1]
    return model if ":" in last else model + ":latest"


def cloud_name(model):
    """'x:cloud', 'x-cloud', 'x:7b-cloud', 'x-cloud:latest' style names (Ollama cloud models)."""
    name, _, tag = full_name(model).rpartition(":")
    return tag == "cloud" or tag.endswith("-cloud") or name.endswith("-cloud")


def by_name(rows):
    """{full name: row} of the installed models; rows as from model_rows(), or plain names."""
    rows = [m if isinstance(m, dict) else {"name": m} for m in rows]
    return {full_name(r.get("name") or r.get("model") or ""): r for r in rows}


def is_cloud(model, row):
    """Remote-backed by its name or by its installed row (None: not installed)."""
    return bool(row and (row.get("remote_host") or row.get("remote_model"))) or cloud_name(model)


class OllamaClient:
    def __init__(self, base_url="http://127.0.0.1:11434", timeout=900):
        self.base = check_model_url(base_url)
        p = urlsplit(self.base)
        self._https, self._host, self._port = p.scheme == "https", p.hostname, p.port
        self.timeout = timeout

    def _conn(self, timeout=None):
        cls = http.client.HTTPSConnection if self._https else http.client.HTTPConnection
        return cls(self._host, self._port, timeout=timeout or self.timeout)

    def _request(self, method, path, body=None, timeout=None):
        conn = self._conn(timeout)
        try:
            data = None if body is None else json.dumps(body).encode()
            conn.request(method, path, body=data, headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            raw = r.read()
        except http.client.HTTPException as e:  # truncated body etc.
            raise OllamaError(f"{type(e).__name__}: {e}") from None
        finally:
            conn.close()
        try:
            js = json.loads(raw)
        except ValueError:
            js = None
        if r.status >= 400:
            raise OllamaError((js.get("error") if isinstance(js, dict) else None) or f"HTTP {r.status}")
        if not isinstance(js, dict):
            raise OllamaError(f"알 수 없는 응답: {raw[:200].decode('utf-8', 'replace')!r}")
        return js

    def models(self, timeout=5):
        """Installed model names. Raises OSError when the server is not running."""
        return [m.get("name") or m.get("model") for m in self.model_rows(timeout)]

    def model_rows(self, timeout=5):
        """/api/tags rows; a cloud (remote-backed) model has remote_host / remote_model."""
        return self._request("GET", "/api/tags", timeout=timeout).get("models", [])

    def capabilities(self, row, timeout=2):
        """What a model can do (['completion', 'vision', ...]) from its /api/tags row, or from /api/show when an older
        server leaves it out there. None: the server does not say."""
        caps = row.get("capabilities")
        if caps is None:
            try:
                caps = self._request("POST", "/api/show", {"model": row.get("name") or row.get("model")},
                                     timeout=timeout).get("capabilities")
            except (OSError, OllamaError):
                pass
        return caps if isinstance(caps, list) else None

    def loaded(self, timeout=5):
        """Models in memory (/api/ps). A reply without a 'models' list is an error, not 'nothing loaded'."""
        ms = self._request("GET", "/api/ps", timeout=timeout).get("models")
        if not isinstance(ms, list) or not all(isinstance(m, dict) for m in ms):
            raise OllamaError("/api/ps 응답에 models 목록이 없다")
        return [m.get("name") or m.get("model") for m in ms]

    def unload(self, model, wait_s=15):
        """Same as `ollama stop MODEL` (keep_alive 0). True when /api/ps no longer lists the model."""
        try:
            self._request("POST", "/api/generate", {"model": model, "keep_alive": 0}, timeout=60)
        except (OSError, OllamaError):
            pass
        end = time.monotonic() + wait_s
        while True:
            try:
                if full_name(model) not in {full_name(m) for m in self.loaded()}:
                    return True
            except (OSError, OllamaError):
                return False
            if time.monotonic() > end:
                return False
            time.sleep(0.5)

    def chat(self, model, prompt, image_b64=None, think=None, should_stop=None, options=None):
        """Stream one /api/chat request. Returns dict(text, done_reason, error, eval_count, wall_s, stopped)."""
        message = {"role": "user", "content": prompt, **({"images": [image_b64]} if image_b64 else {})}
        body = {"model": model, "stream": True, "keep_alive": "10m", "messages": [message],
                "options": dict(options or OPTIONS)}
        if think is not None:
            body["think"] = think
        t0 = time.monotonic()
        parts, done_reason, err, evals, stopped, finished_ok = [], None, None, None, False, False
        conn = self._conn()
        finished = threading.Event()
        holder = {}  # the socket: http.client drops conn.sock when the server will close, the response keeps it

        def watch():  # stop button: close the socket so a blocked read returns at once
            while not finished.wait(0.2):
                if should_stop and should_stop():
                    try:
                        sock = holder.get("sock") or conn.sock
                        if sock is not None:
                            if sys.platform != "win32":  # on Linux only shutdown() wakes a blocked recv
                                with contextlib.suppress(OSError):
                                    sock.shutdown(socket.SHUT_RDWR)
                            # shutdown() does not wake a blocked recv on Windows; closing the OS handle does.
                            # detach() first: the response's file object keeps the Python socket from really closing.
                            socket.socket(fileno=sock.detach()).close()
                    except OSError:
                        pass
                    return

        w = threading.Thread(target=watch, daemon=True)
        w.start()
        try:
            conn.connect()
            holder["sock"] = conn.sock
            conn.request("POST", "/api/chat", body=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            if r.status >= 400:
                raw = r.read()
                try:
                    err = json.loads(raw).get("error") or f"HTTP {r.status}"
                except ValueError:
                    err = f"HTTP {r.status} {raw[:200].decode('utf-8', 'replace')}"
            else:
                for line in r:
                    if not line.strip():
                        continue
                    msg = json.loads(line)
                    if msg.get("error"):
                        err = msg["error"]
                        break
                    parts.append((msg.get("message") or {}).get("content", ""))
                    if msg.get("done") is True:
                        done_reason, evals, finished_ok = msg.get("done_reason"), msg.get("eval_count"), True
                        break
        except (OSError, http.client.HTTPException, ValueError) as e:
            if should_stop and should_stop():
                stopped = True
            else:
                err = f"{type(e).__name__}: {e}"
        finally:
            finished.set()
            conn.close()
        if should_stop and should_stop() and not finished_ok and err is None:
            stopped = True
        if not stopped and err is None and not finished_ok:
            err = "응답이 끝나기 전에 연결이 끊겼다"
        return {"text": "".join(parts), "done_reason": done_reason, "error": err, "eval_count": evals,
                "wall_s": round(time.monotonic() - t0, 2), "stopped": stopped}
