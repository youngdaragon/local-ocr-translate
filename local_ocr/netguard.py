"""Local-only network rules.

check_model_url: a model server address must be http(s) on 127.0.0.1, ::1 or localhost (normalised to 127.0.0.1, so no
name lookup happens). Anything else is refused before any request is made.

install / guarded: a Python audit hook (sys.addaudithook) that refuses socket connections and name lookups to anything
but loopback inside this process, and records every attempt. It sees all Python-level sockets (urllib, http.client,
requests, huggingface_hub, modelscope ...). It cannot see sockets opened by native code that bypasses Python
(none of the libraries used here are known to do that; the integration check also watches the OS connection table).
"""
import contextlib
import ipaddress
import socket
import sys
import threading
from urllib.parse import urlsplit

ALLOWED_HOSTS = ("127.0.0.1", "::1", "localhost")


class NotLoopback(ValueError):
    pass


class BlockedConnection(PermissionError):
    pass


def check_model_url(url: str) -> str:
    """Return the normalised base URL ('http://127.0.0.1:11434') or raise NotLoopback."""
    try:
        p = urlsplit((url or "").strip())
        host, port = p.hostname, p.port
    except ValueError as e:
        raise NotLoopback(f"주소를 읽을 수 없다: {url!r} ({e})") from None
    if p.scheme not in ("http", "https") or not host:
        raise NotLoopback(f"http://127.0.0.1:포트 형식이어야 한다: {url!r}")
    if p.username is not None or p.password is not None or "@" in p.netloc:
        raise NotLoopback(f"주소에 사용자 정보(@)를 넣을 수 없다: {url!r}")
    if host.lower() not in ALLOWED_HOSTS:
        raise NotLoopback(f"이 PC 안의 주소(127.0.0.1, ::1, localhost)만 쓸 수 있다: {url!r}")
    if p.path not in ("", "/") or p.query or p.fragment:
        raise NotLoopback(f"주소에는 호스트와 포트만 적는다: {url!r}")
    host = "127.0.0.1" if host.lower() == "localhost" else host
    hostpart = f"[{host}]" if ":" in host else host
    return f"{p.scheme}://{hostpart}:{port or (443 if p.scheme == 'https' else 80)}"


def _is_loopback_host(host) -> bool:
    if host is None or host == "":
        return True  # getaddrinfo(None, port): local wildcard, no lookup
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    h = str(host).strip("[]").split("%")[0]
    if h.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False  # a name: resolving it would ask a DNS server
    if ip.is_loopback:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    return bool(mapped and mapped.is_loopback)


_lock = threading.Lock()
_logs = []  # active logs (lists); events go to all of them
_enforce = False
_installed = False


def _hook(event, args):
    if not (_enforce or _logs) or not event.startswith("socket."):
        return
    if event in ("socket.connect", "socket.sendto"):
        addr = args[1]
        if not isinstance(addr, tuple):  # AF_UNIX path etc.: local
            return
        host = addr[0]
    elif event == "socket.getaddrinfo":
        addr = (args[0], args[1])
        host = args[0]
    elif event in ("socket.gethostbyname", "socket.gethostbyaddr"):
        addr = (args[0], None)
        host = args[0]
    else:
        return
    blocked = not _is_loopback_host(host)
    rec = {"event": event, "address": tuple(a.decode() if isinstance(a, bytes) else a for a in addr), "blocked": blocked}
    for log in list(_logs):
        log.append(rec)
    if blocked:
        raise BlockedConnection(f"외부 연결 차단(로컬 전용): {event} {addr!r}")


def _ensure_hook():
    global _installed
    with _lock:
        if not _installed:
            sys.addaudithook(_hook)
            _installed = True


def install():
    """Enforce for the rest of the process (the app and CLI call this first)."""
    global _enforce
    _ensure_hook()
    _enforce = True


@contextlib.contextmanager
def guarded():
    """Enforce and record inside the block. Yields the list of recorded attempts."""
    global _enforce
    _ensure_hook()
    log, prev = [], _enforce
    _logs.append(log)
    _enforce = True
    try:
        yield log
    finally:
        _logs.remove(log)
        _enforce = prev


def watch():
    """Record (and enforce) from now on; returns the live list. Used by the integration check."""
    install()
    log = []
    _logs.append(log)
    return log
