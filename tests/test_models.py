"""What the window needs to let the user pick models: the installed ones, which can see images, this PC's memory."""
import json
import subprocess
import sys

from helpers import ROOT, FakeOllama, H, V, check_cli, read_events, save_page, start_cli

from local_ocr import check, memory
from local_ocr.settings import TRANSLATE_MODEL, TRANSLATE_MODEL_FAST

VLM, TEXT, EMBED = ["completion", "vision"], ["completion", "tools"], ["embedding"]


def installed(server, tags, show=None, *args):
    FakeOllama.tags, FakeOllama.show = tags, show or {}
    return check_cli(["--ollama-url", server, *args])["installed"]


def test_installed_models_with_size_and_vision(fake_server):
    assert installed(fake_server, [
        {"name": "b:7b", "size": 5, "capabilities": TEXT}, {"name": "A:latest", "size": 6, "capabilities": VLM},
    ]) == [{"name": "A:latest", "size": 6, "vision": True}, {"name": "b:7b", "size": 5, "vision": False}]
    assert not any(path == "/api/show" for path, _ in FakeOllama.requests)  # the list already said it


def test_cloud_and_embedding_models_are_not_offered(fake_server):
    rows = installed(fake_server, [
        {"name": "x:cloud", "capabilities": VLM}, {"name": "y:120b-cloud", "capabilities": VLM},
        {"name": "z:latest", "remote_host": "https://ollama.com:443", "capabilities": VLM},
        {"name": "embed:latest", "size": 1, "capabilities": EMBED}, {"name": "ok:1b", "size": 2, "capabilities": TEXT}])
    assert [m["name"] for m in rows] == ["ok:1b"]


def test_an_older_ollama_is_asked_model_by_model(fake_server):
    """/api/tags without capabilities: /api/show has them; without them there either, it is unknown (null)."""
    rows = installed(fake_server, [{"name": "eye:1b"}, {"name": "gone:1b"}, {"name": "old:1b"}, {"name": "x:cloud"}],
                     {"eye:1b": {"capabilities": VLM}, "old:1b": {"details": {}}, "x:cloud": {"capabilities": VLM}})
    assert rows == [{"name": "eye:1b", "size": 0, "vision": True}, {"name": "gone:1b", "size": 0, "vision": None},
                    {"name": "old:1b", "size": 0, "vision": None}]
    assert not any(body.get("model") == "x:cloud" for _, body in FakeOllama.requests)


def test_no_list_when_ollama_is_down_or_refused():
    assert check_cli(["--ollama-url", "http://127.0.0.1:9"])["installed"] is None
    assert check_cli(["--ollama-url", "http://8.8.8.8:11434"])["installed"] is None


def test_picked_models_are_the_ones_checked(fake_server):
    FakeOllama.tags = [{"name": V, "capabilities": VLM}, {"name": "my:1b", "capabilities": TEXT}]
    rep = check_cli(["--ollama-url", fake_server, "--horizontal-model", "my:1b", "--translate-model", "none:1b"])
    assert [(m["name"], m["role"], m["present"]) for m in rep["models"]] == [(V, "vertical", True), ("my:1b", "horizontal", True)]
    assert rep["ready"] is True  # no vision: the window warns, nothing is blocked
    assert [(m["name"], m["present"]) for m in rep["translate_models"]] == [("none:1b", False)]
    gone = check_cli(["--ollama-url", fake_server, "--horizontal-model", H])
    assert gone["ready"] is False and any(f"ollama pull {H}" in p for p in gone["problems"])


def test_the_vertical_model_picked_for_horizontal_too_is_one_row(fake_server):
    FakeOllama.tags = [{"name": V, "capabilities": VLM}]
    rep = check_cli(["--ollama-url", fake_server, "--horizontal-model", V])
    assert [(m["name"], m["role"]) for m in rep["models"]] == [(V, "both")]
    for only in ("horizontal", "vertical"):
        rep = check_cli(["--ollama-url", fake_server, "--horizontal-model", V, "--direction", only])
        assert [(m["name"], m["role"]) for m in rep["models"]] == [(V, only)]


def test_a_server_that_hangs_is_not_asked_about_every_model():
    class Hanging:
        asked = 0

        def capabilities(self, row):
            self.asked += 1
            raise TimeoutError
    client = Hanging()
    rows = check._installed(client, {f"m{i}:1b": {"name": f"m{i}:1b"} for i in range(5)})
    assert client.asked == 1 and [m["vision"] for m in rows] == [None] * 5


def test_reading_and_translating_use_the_picked_models(tmp_path, fake_server, fake_ppocr_dir):
    FakeOllama.tags = [{"name": "eye:1b"}, {"name": "tr:1b"}]
    p = start_cli(["read", str(save_page(tmp_path / "in")), "--out", str(tmp_path / "o"), "--direction", "horizontal",
                   "--jsonl", "--ollama-url", fake_server, "--ppocr-dir", str(fake_ppocr_dir),
                   "--horizontal-model", "eye:1b"])
    evs = read_events(p)
    p.stdin.close()
    assert p.wait(30) == 0 and next(e for e in evs if e["type"] == "result")["model"] == "eye:1b"
    text = tmp_path / "a.txt"
    text.write_text("The cat sat on the mat and looked at the moon.", encoding="utf-8")
    p = start_cli(["translate", str(text), "--out", str(tmp_path / "o"), "--jsonl", "--ollama-url", fake_server,
                   "--translate-model", "tr:1b"])
    evs = read_events(p)
    p.stdin.close()
    p.wait(30)
    assert next(e for e in evs if e["type"] == "translate_result")["translate_model"] == "tr:1b"
    assert {b["model"] for path, b in FakeOllama.requests if path == "/api/chat"} == {"eye:1b", "tr:1b"}


def test_unload_covers_the_picked_model(fake_server, monkeypatch):
    """The window runs this with the job's models after it had to kill the engine."""
    monkeypatch.setattr(FakeOllama, "loaded", [{"name": "eye:1b"}, {"name": "other:1b"}])
    r = subprocess.run([sys.executable, "-m", "local_ocr", "unload", "--ollama-url", fake_server,
                        "--horizontal-model", "eye:1b"], cwd=ROOT, capture_output=True)
    assert json.loads(r.stdout)["unloaded"] == ["eye:1b"]


def test_memory_of_this_pc(fake_server):
    m = check_cli(["--ollama-url", fake_server])["memory"]
    assert m["ram"] > 2**30 and m["vram"] >= 0


def test_unknown_graphics_memory_is_zero(monkeypatch):
    def broken():
        raise OSError("no driver")
    monkeypatch.setattr(memory, "_VRAM", (broken, broken))
    assert memory.vram() == 0


def test_graphics_memory_from_the_first_source_that_knows_it(monkeypatch):
    monkeypatch.setattr(memory, "_VRAM", (lambda: 0, lambda: 8 * 2**30))
    assert memory.vram() == 8 * 2**30


def test_a_few_megabytes_of_shared_graphics_memory_do_not_count(monkeypatch):
    monkeypatch.setattr(memory, "_VRAM", (lambda: 128 * 2**20,))
    assert memory.vram() == 0


def test_the_window_shows_the_engines_default_models():
    """app/src/models.ts names the defaults before the first check has run."""
    ts = (ROOT / "app" / "src" / "models.ts").read_text(encoding="utf-8")
    for name in (H, TRANSLATE_MODEL, TRANSLATE_MODEL_FAST):
        assert f'"{name}"' in ts
