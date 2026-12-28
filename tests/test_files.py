"""Inputs, output names and the network-path rule."""
import os
import sys

import pytest
from helpers import H, V

from local_ocr import files
from local_ocr.files import expand_inputs, network_path_reason, on_network_mount, unique_path
from local_ocr.ollama import cloud_name


def test_expand_inputs_folder_and_files(images, tmp_path):
    files, skipped = expand_inputs([images, images / "가로.png", images / "메모.txt", tmp_path / "없음.png"])
    assert [os.path.basename(f) for f in files] == ["가로.png", "세로.png", "세로2.jpg"]  # duplicate dropped
    assert len(skipped) == 2


def test_unique_path(tmp_path):
    a = unique_path(str(tmp_path), "x", ".txt")
    b = unique_path(str(tmp_path), "x", ".txt")
    assert os.path.basename(a) == "x.txt" and os.path.basename(b) == "x_1.txt"


def test_network_mounts_are_recognised(tmp_path):
    m = tmp_path / "mountinfo"
    m.write_text("22 1 8:1 / / rw - ext4 /dev/sda1 rw\n"
                 "30 22 0:50 / /mnt/nas\\040share rw - nfs4 nas:/x rw\n"
                 "31 30 8:2 / /mnt/nas\\040share/disk rw - ext4 /dev/sdb1 rw\n"
                 "32 22 0:51 / /net rw - autofs systemd-1 rw\n"
                 "33 32 8:3 / /net rw - ext4 /dev/sdc1 rw\n"
                 "35 22 8:4 / /srv/disk rw - ext4 /dev/sdd1 rw\n"
                 "36 22 0:53 / /srv rw - cifs //nas/srv rw\n"
                 "37 38 0:54 / /data/moved rw - nfs nas:/y rw\n"
                 "38 22 8:5 / /data rw - ext4 /dev/sde1 rw\n", encoding="utf-8")
    assert on_network_mount("/mnt/nas share/a.png", m) and on_network_mount("/mnt/nas share", m)
    assert on_network_mount("/srv/disk/a", m)  # hidden under a later mount
    assert on_network_mount("/data/moved/a", m)  # moved there: listed before the mount it lies on
    for p in ("/home/me", "/mnt/nas share/disk/a", "/mnt/nas share2", "/net/a", "/data/a", "/"):
        assert not on_network_mount(p, m), p
    m.write_text("1 1 8:1 / / rw - ext4 /dev/sda1 rw\n", encoding="utf-8")  # a root that names itself
    assert not on_network_mount("/a", m)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux paths")
def test_a_link_followed_by_dotdot_is_checked_where_it_leads(tmp_path, monkeypatch):
    (tmp_path / "nas" / "deep").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "nas" / "deep")
    monkeypatch.setattr(files, "on_network_mount", lambda p: p.startswith(str(tmp_path / "nas")))
    assert network_path_reason(tmp_path / "link" / ".." / "out")
    assert not network_path_reason(tmp_path / "out")


def test_extended_unc_any_case_and_cloud_names_rejected():
    assert network_path_reason(r"\\?\unc\server\share\x")
    assert network_path_reason(r"\\?\UNC\server\share\x")
    for m in ("demo-cloud", "demo-cloud:latest", "gpt-oss:120b-cloud", "x:cloud"):
        assert cloud_name(m), m
    assert not cloud_name(H) and not cloud_name(V)
