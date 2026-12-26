"""Engine flow with fake model backends (no Ollama, no PaddleOCR)."""
import csv
import os

import pytest

from local_ocr import engine
from local_ocr.engine import Settings, expand_inputs, preflight, run, unique_path

from PIL import Image

import test_direction


def render_horizontal():
    return Image.fromarray(test_direction.render_horizontal())


def render_vertical():
    return Image.fromarray(test_direction.render_vertical())

V, H = engine.VERTICAL_MODEL, engine.HORIZONTAL_MODEL
LOOP = "가나다라마바사" * 20


class FakeVLM:
    def __init__(self, outputs=None, models=(V, H), down=False):
        self.outputs = outputs or {}  # basename -> list of dicts (one per call) or a dict
        self._models, self.down = list(models), down
        self.calls, self.events = [], []

    def models(self):
        if self.down:
            raise ConnectionRefusedError("refused")
        return self._models

    def read(self, model, path, prompt, think, should_stop):
        name = os.path.basename(path)
        self.calls.append((model, name, prompt, think))
        self.events.append(("read", model))
        out = self.outputs.get(name, {"text": f"{name} 글", "done_reason": "stop"})
        if isinstance(out, list):
            out = out.pop(0)
        return {"error": None, "stopped": False, **out}

    unload_ok = True

    def unload(self, model):
        self.events.append(("unload", model))
        return self.unload_ok


class FakeFallback:
    root = "fake"

    def __init__(self, missing=()):
        self._missing, self.calls = list(missing), []

    def missing(self, langs):
        return self._missing

    def read(self, path, lang):
        self.calls.append((os.path.basename(path), lang))
        return "대체 글", ("korean" if lang == "auto" else lang)


@pytest.fixture
def images(tmp_path):
    d = tmp_path / "입력 폴더"
    d.mkdir()
    render_horizontal().save(d / "가로.png")
    render_vertical().save(d / "세로.png")
    render_vertical().save(d / "세로2.jpg")
    (d / "메모.txt").write_text("x", encoding="utf-8")
    return d


def _run(files, tmp_path, vlm=None, fb=None, **kw):
    s = Settings(out_dir=str(tmp_path / "출력"), **kw)
    return run(files, s, vlm=vlm or FakeVLM(), fallback=fb or FakeFallback()), s


def test_expand_inputs_folder_and_files(images, tmp_path):
    files, skipped = expand_inputs([images, images / "가로.png", images / "메모.txt", tmp_path / "없음.png"])
    assert [os.path.basename(f) for f in files] == ["가로.png", "세로.png", "세로2.jpg"]  # duplicate dropped
    assert len(skipped) == 2


def test_routes_by_direction_and_groups_models(images, tmp_path):
    files, _ = expand_inputs([images])
    vlm = FakeVLM()
    res, s = _run(files, tmp_path, vlm=vlm)
    by = {os.path.basename(r["file"]): r for r in res["results"]}
    assert by["가로.png"]["model"] == H and by["가로.png"]["direction"] == "horizontal"
    assert by["세로.png"]["model"] == V and by["세로.png"]["direction"] == "vertical"
    # one model at a time: all vertical reads, unload, then horizontal reads, unload
    assert vlm.events == [("read", V), ("read", V), ("unload", V), ("read", H), ("unload", H)]
    prompts = {m: (p, t) for m, _, p, t in vlm.calls}
    assert prompts[V] == ("OCR:", None) and prompts[H][1] is False and "vertical writing" in prompts[H][0]
    for r in res["results"]:
        assert r["status"] == "done" and open(r["output"], encoding="utf-8").read().endswith("글")


def test_forced_direction_skips_detection(images, tmp_path):
    files, _ = expand_inputs([images])
    res, _ = _run(files, tmp_path, direction="horizontal")
    assert {r["model"] for r in res["results"]} == {H}
    assert all(r["direction"] == "horizontal(지정)" for r in res["results"])


def test_mixed_or_unknown_goes_to_vertical_and_is_flagged(tmp_path):
    p = tmp_path / "빈.png"
    Image.new("L", (300, 300), 255).save(p)  # blank page -> unknown
    res, _ = _run([str(p)], tmp_path)
    r = res["results"][0]
    assert r["direction"] == "unknown" and r["model"] == V and "세로 모델" in r["note"]


def test_loop_replaced_by_ppocr_only_for_that_image(images, tmp_path):
    files, _ = expand_inputs([images])
    vlm = FakeVLM({"세로.png": {"text": LOOP, "done_reason": "stop"}, "가로.png": {"text": "x", "done_reason": "length"}})
    fb = FakeFallback()
    res, _ = _run(files, tmp_path, vlm=vlm, fb=fb)
    by = {os.path.basename(r["file"]): r for r in res["results"]}
    assert by["세로.png"]["loop_replaced"] and by["세로.png"]["loop_reason"] == "pattern"
    assert by["세로.png"]["fallback_lang"] == "korean"  # language the fallback reports it used
    assert by["가로.png"]["loop_reason"] == "length"
    assert not by["세로2.jpg"]["loop_replaced"]
    assert open(by["세로.png"]["output"], encoding="utf-8").read() == "대체 글"
    assert sorted(fb.calls) == [("가로.png", "auto"), ("세로.png", "auto")]


def test_repeat_error_unloads_and_retries_once(images, tmp_path):
    vlm = FakeVLM({"세로.png": [{"text": "", "error": "repeat limit"}, {"text": "", "error": "repeat limit"}]})
    res, _ = _run([str(images / "세로.png")], tmp_path, vlm=vlm)
    r = res["results"][0]
    assert vlm.events == [("read", V), ("unload", V), ("read", V), ("unload", V), ("unload", V)]
    assert r["loop_replaced"] and r["loop_reason"] == "repeat_error"


def test_failed_fallback_saves_no_loop_text(images, tmp_path):
    class Broken(FakeFallback):
        def read(self, path, lang):
            raise RuntimeError("paddle broke")
    vlm = FakeVLM({"세로.png": {"text": LOOP, "done_reason": "stop"}})
    res, _ = _run([str(images / "세로.png")], tmp_path, vlm=vlm, fb=Broken())
    r = res["results"][0]
    assert r["status"] == "error" and "paddle broke" in r["error"] and not r["output"]
    assert r["error"].startswith("루프, 대체 불가")
    assert not (tmp_path / "출력" / "세로.txt").exists()


def test_loop_without_any_fallback_model_marks_only_that_image(images, tmp_path):
    from local_ocr.ppocr import NoModel

    class Empty(FakeFallback):
        def read(self, path, lang):
            raise NoModel("PP-OCRv5 모델 없음: PP-OCRv5_server_det")
    files, _ = expand_inputs([images])
    vlm = FakeVLM({"세로.png": {"text": LOOP, "done_reason": "stop"}})
    res, _ = _run(files, tmp_path, vlm=vlm, fb=Empty(missing=["PP-OCRv5_server_det"]))
    by = {os.path.basename(r["file"]): r for r in res["results"]}
    assert by["세로.png"]["status"] == "error" and by["세로.png"]["error"].startswith("루프, 대체 불가")
    assert by["세로.png"]["loop_reason"] == "pattern" and not by["세로.png"]["output"]
    assert by["가로.png"]["status"] == "done" and by["세로2.jpg"]["status"] == "done"  # the others go on


def test_unload_failure_blocks_next_model(images, tmp_path):
    files, _ = expand_inputs([images])
    vlm = FakeVLM()
    vlm.unload_ok = False
    res, _ = _run(files, tmp_path, vlm=vlm)
    assert ("read", H) not in vlm.events
    by = {os.path.basename(r["file"]): r for r in res["results"]}
    assert by["가로.png"]["status"] == "error" and "내리지 못해" in by["가로.png"]["error"]


def test_same_model_for_both_directions_reads_once(images, tmp_path):
    files, _ = expand_inputs([images])
    vlm = FakeVLM(models=[V])
    res, _ = _run(files, tmp_path, vlm=vlm, horizontal_model=V)
    assert len(vlm.calls) == 3 and len(os.listdir(tmp_path / "출력")) == 4  # 3 txt + summary


def test_cloud_model_rejected(tmp_path):
    vlm = FakeVLM(models=[{"name": V}, {"name": H, "remote_host": "https://ollama.com:443"}])
    p = preflight(Settings(out_dir=str(tmp_path)), vlm, FakeFallback())
    assert any("클라우드" in x and H in x for x in p)


def test_network_output_folder_rejected(tmp_path):
    p = preflight(Settings(out_dir=r"\\server\share\ocr"), FakeVLM(), FakeFallback())
    assert any("이 PC 안" in x for x in p)
    with pytest.raises(engine.EngineError):
        run([], Settings(out_dir=r"\\server\share\ocr"), vlm=FakeVLM(), fallback=FakeFallback())
    assert engine.network_path_reason(str(tmp_path)) is None


def test_progress_reaches_total_when_all_images_fail(tmp_path):
    bad = tmp_path / "깨짐.png"
    bad.write_bytes(b"x")
    seen = []
    run([str(bad)], Settings(out_dir=str(tmp_path / "o")), vlm=FakeVLM(), fallback=FakeFallback(),
        progress=lambda d, t, m: seen.append((d, t)))
    assert seen[-1] == (1, 1)


def test_other_model_error_is_reported_not_replaced(images, tmp_path):
    vlm = FakeVLM({"세로.png": {"text": "", "error": "model crashed"}})
    res, _ = _run([str(images / "세로.png")], tmp_path, vlm=vlm)
    r = res["results"][0]
    assert r["status"] == "error" and "model crashed" in r["error"] and not r["output"]


def test_existing_files_not_overwritten(images, tmp_path):
    out = tmp_path / "출력"
    out.mkdir()
    (out / "세로.txt").write_text("원래 것", encoding="utf-8")
    (out / "summary.csv").write_text("old", encoding="utf-8")
    res, _ = _run([str(images / "세로.png")], tmp_path)
    assert (out / "세로.txt").read_text(encoding="utf-8") == "원래 것"
    assert os.path.basename(res["results"][0]["output"]) == "세로_1.txt"
    assert os.path.basename(res["summary"]) == "summary_1.csv"


def test_same_stem_from_two_folders_gets_numbers(tmp_path):
    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()
        render_vertical().save(tmp_path / sub / "쪽.png")
    res, _ = _run([str(tmp_path / "a" / "쪽.png"), str(tmp_path / "b" / "쪽.png")], tmp_path)
    assert sorted(os.path.basename(r["output"]) for r in res["results"]) == ["쪽.txt", "쪽_1.txt"]


def test_summary_csv_columns(images, tmp_path):
    files, _ = expand_inputs([images])
    res, _ = _run(files, tmp_path, vlm=FakeVLM({"세로.png": {"text": LOOP, "done_reason": "stop"}}))
    with open(res["summary"], encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == list(engine.SUMMARY_FIELDS)
    row = {os.path.basename(r["file"]): r for r in rows}["세로.png"]
    assert row["loop_replaced"] == "True" and row["model"] == V and float(row["seconds"]) >= 0


def test_unreadable_image_is_error_and_others_continue(images, tmp_path):
    bad = images / "깨짐.png"
    bad.write_bytes(b"not a png")
    res, _ = _run([str(bad), str(images / "세로.png")], tmp_path)
    by = {os.path.basename(r["file"]): r for r in res["results"]}
    assert by["깨짐.png"]["status"] == "error" and by["세로.png"]["status"] == "done"


def test_stop_keeps_finished_and_unloads(images, tmp_path):
    files, _ = expand_inputs([images])
    vlm = FakeVLM()
    s = Settings(out_dir=str(tmp_path / "출력"))
    res = run(files, s, vlm=vlm, fallback=FakeFallback(), should_stop=lambda: len(vlm.calls) >= 1)
    st = [r["status"] for r in res["results"]]
    assert res["stopped"] and st.count("done") == 1 and st.count("stopped") == 2
    assert vlm.events[-1] == ("unload", V) and os.path.exists(res["summary"])


def test_run_refuses_remote_model_url(images, tmp_path):
    s = Settings(out_dir=str(tmp_path / "o"), ollama_url="http://203.0.113.5:11434")
    with pytest.raises(engine.EngineError):
        run([str(images / "세로.png")], s, vlm=FakeVLM(), fallback=FakeFallback())
    assert not (tmp_path / "o").exists()


def test_preflight_ready(tmp_path):
    assert preflight(Settings(out_dir=str(tmp_path)), FakeVLM(), FakeFallback()) == []


def test_preflight_does_not_need_ppocr(tmp_path):
    """PP-OCRv5 only replaces repetition loops: missing models (Korean or all) never stop reading."""
    s = Settings(out_dir=str(tmp_path))
    assert preflight(s, FakeVLM(), FakeFallback(missing=["korean_PP-OCRv5_mobile_rec"])) == []
    assert preflight(s, FakeVLM(), FakeFallback(missing=["PP-OCRv5_server_det", "PP-OCRv5_server_rec"])) == []


def test_preflight_reports_missing_things(tmp_path):
    s = Settings(out_dir=str(tmp_path))
    p = preflight(s, FakeVLM(models=[H]), FakeFallback(missing=["korean_PP-OCRv5_mobile_rec"]))
    assert any("ollama pull " + V in x for x in p) and not any("PP-OCRv5" in x for x in p)
    assert any("꺼져" in x for x in preflight(s, FakeVLM(down=True), FakeFallback()))
    # fixed horizontal mode needs only the horizontal model
    assert preflight(Settings(out_dir=str(tmp_path), direction="horizontal"), FakeVLM(models=[H]), FakeFallback()) == []


def test_preflight_rejects_remote_url_without_contacting_it(tmp_path):
    vlm = FakeVLM()
    p = preflight(Settings(out_dir=str(tmp_path), ollama_url="http://example.com:11434"), vlm, FakeFallback())
    assert p and "거부" in p[0] and vlm.calls == []


def test_unique_path(tmp_path):
    a = unique_path(str(tmp_path), "x", ".txt")
    b = unique_path(str(tmp_path), "x", ".txt")
    assert os.path.basename(a) == "x.txt" and os.path.basename(b) == "x_1.txt"


def test_extended_unc_any_case_and_cloud_names_rejected():
    assert engine.network_path_reason(r"\\?\unc\server\share\x")
    assert engine.network_path_reason(r"\\?\UNC\server\share\x")
    for m in ("demo-cloud", "demo-cloud:latest", "gpt-oss:120b-cloud", "x:cloud"):
        assert engine._cloud_name(m), m
    assert not engine._cloud_name(engine.HORIZONTAL_MODEL) and not engine._cloud_name(engine.VERTICAL_MODEL)


def test_last_model_unload_failure_is_reported(images, tmp_path):
    vlm = FakeVLM()
    vlm.unload_ok = False
    res, _ = _run([str(images / "세로.png")], tmp_path, vlm=vlm)
    assert res["unload_failed"] == V


def test_skipped_group_counts_in_progress(images, tmp_path):
    files, _ = expand_inputs([images])
    vlm, seen, got = FakeVLM(), [], []
    vlm.unload_ok = False
    run(files, Settings(out_dir=str(tmp_path / "o")), vlm=vlm, fallback=FakeFallback(),
        progress=lambda d, t, m: seen.append((d, t)), on_result=got.append)
    assert seen[-1] == (3, 3) and len(got) == 3


def test_on_start_called_before_each_model_read(images, tmp_path):
    files, _ = expand_inputs([images])
    log = []
    run(files, Settings(out_dir=str(tmp_path / "o")), vlm=FakeVLM(), fallback=FakeFallback(),
        on_start=lambda r: log.append(("start", os.path.basename(r["file"]), r["model"])),
        on_result=lambda r: log.append(("result", os.path.basename(r["file"]))))
    assert log == [("start", "세로.png", V), ("result", "세로.png"), ("start", "세로2.jpg", V), ("result", "세로2.jpg"),
                   ("start", "가로.png", H), ("result", "가로.png")]
