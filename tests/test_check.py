"""preflight(): what stops a run before it starts (fake model backends)."""
import pytest

from helpers import FakeFallback, FakeVLM, H, V

from local_ocr.check import preflight
from local_ocr.files import network_path_reason
from local_ocr.read import run
from local_ocr.settings import EngineError, Settings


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


def test_cloud_model_rejected(tmp_path):
    vlm = FakeVLM(models=[{"name": V}, {"name": H, "remote_host": "https://ollama.com:443"}])
    p = preflight(Settings(out_dir=str(tmp_path)), vlm, FakeFallback())
    assert any("클라우드" in x and H in x for x in p)


def test_network_output_folder_rejected(tmp_path):
    p = preflight(Settings(out_dir=r"\\server\share\ocr"), FakeVLM(), FakeFallback())
    assert any("이 PC 안" in x for x in p)
    with pytest.raises(EngineError):
        run([], Settings(out_dir=r"\\server\share\ocr"), vlm=FakeVLM(), fallback=FakeFallback())
    assert network_path_reason(str(tmp_path)) is None
