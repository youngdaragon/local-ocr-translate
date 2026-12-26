"""Loopback-only model address and the in-process network guard."""
import socket
import threading
import urllib.request

import pytest

from local_ocr import netguard
from local_ocr.netguard import NotLoopback, check_model_url


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:11434", "http://127.0.0.1:11434/", "http://localhost:11434", "http://[::1]:11434",
    "http://LOCALHOST:8080",
])
def test_loopback_urls_accepted(url):
    assert check_model_url(url).startswith("http://")


@pytest.mark.parametrize("url", [
    "http://192.168.0.10:11434", "http://10.0.0.1:11434", "http://example.com:11434", "https://api.openai.com",
    "http://127.0.0.1@evil.example:11434",  # userinfo trick: the real host is evil.example
    "http://127.0.0.2:11434",  # only 127.0.0.1, ::1 and localhost are allowed
    "http://0.0.0.0:11434", "ftp://127.0.0.1", "127.0.0.1:11434", "", "http://[::ffff:8.8.8.8]:11434",
    "http://127.0.0.1:11434/../x?y", "file:///etc/passwd",
])
def test_non_loopback_urls_rejected(url):
    with pytest.raises(NotLoopback):
        check_model_url(url)


def test_guard_blocks_external_connect_and_records_it():
    with netguard.guarded() as log:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(netguard.BlockedConnection):
                s.connect(("8.8.8.8", 53))
        finally:
            s.close()
        with pytest.raises(netguard.BlockedConnection):
            socket.getaddrinfo("example.com", 80)
        with pytest.raises(Exception):  # urllib wraps the block in URLError
            urllib.request.urlopen("http://example.com/", timeout=2)
    assert any(e["blocked"] and e["address"][0] == "8.8.8.8" for e in log)
    assert any(e["blocked"] and e["address"][0] == "example.com" for e in log)


def test_guard_allows_loopback_connect():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    t = threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True)
    t.start()
    with netguard.guarded() as log:
        c = socket.create_connection(("127.0.0.1", port), timeout=5)
        c.close()
    srv.close()
    assert any(not e["blocked"] and e["address"][0] == "127.0.0.1" for e in log)
    assert not any(e["blocked"] for e in log)


def test_guard_inactive_outside_context():
    with netguard.guarded():
        pass
    # outside the context nothing is recorded or blocked (getaddrinfo of loopback is harmless either way)
    socket.getaddrinfo("127.0.0.1", 80)
