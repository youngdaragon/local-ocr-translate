"""Reading flow with fake model backends (no Ollama, no PaddleOCR)."""
import csv
import os

import pytest
from PIL import Image

from helpers import LOOP, FakeFallback, FakeVLM, H, V, render_vertical

from local_ocr.files import expand_inputs
from local_ocr.read import SUMMARY_FIELDS, run
from local_ocr.settings import EngineError, Settings


def _run(files, tmp_path, vlm=None, fb=None, **kw):
    s = Settings(out_dir=str(tmp_path / "출력"), **kw)
    return run(files, s, vlm=vlm or FakeVLM(), fallback=fb or FakeFallback()), s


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
        Image.fromarray(render_vertical()).save(tmp_path / sub / "쪽.png")
    res, _ = _run([str(tmp_path / "a" / "쪽.png"), str(tmp_path / "b" / "쪽.png")], tmp_path)
    assert sorted(os.path.basename(r["output"]) for r in res["results"]) == ["쪽.txt", "쪽_1.txt"]


def test_summary_csv_columns(images, tmp_path):
    files, _ = expand_inputs([images])
    res, _ = _run(files, tmp_path, vlm=FakeVLM({"세로.png": {"text": LOOP, "done_reason": "stop"}}))
    with open(res["summary"], encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == list(SUMMARY_FIELDS)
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
    with pytest.raises(EngineError):
        run([str(images / "세로.png")], s, vlm=FakeVLM(), fallback=FakeFallback())
    assert not (tmp_path / "o").exists()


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
