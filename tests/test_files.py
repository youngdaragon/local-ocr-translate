"""Inputs, output names and the network-path rule."""
import os

from helpers import H, V

from local_ocr.files import expand_inputs, network_path_reason, unique_path
from local_ocr.ollama import cloud_name


def test_expand_inputs_folder_and_files(images, tmp_path):
    files, skipped = expand_inputs([images, images / "가로.png", images / "메모.txt", tmp_path / "없음.png"])
    assert [os.path.basename(f) for f in files] == ["가로.png", "세로.png", "세로2.jpg"]  # duplicate dropped
    assert len(skipped) == 2


def test_unique_path(tmp_path):
    a = unique_path(str(tmp_path), "x", ".txt")
    b = unique_path(str(tmp_path), "x", ".txt")
    assert os.path.basename(a) == "x.txt" and os.path.basename(b) == "x_1.txt"


def test_extended_unc_any_case_and_cloud_names_rejected():
    assert network_path_reason(r"\\?\unc\server\share\x")
    assert network_path_reason(r"\\?\UNC\server\share\x")
    for m in ("demo-cloud", "demo-cloud:latest", "gpt-oss:120b-cloud", "x:cloud"):
        assert cloud_name(m), m
    assert not cloud_name(H) and not cloud_name(V)
