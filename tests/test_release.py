import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clone with the real version files at 0.5.1, and a bare "origin" to push branches to."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test")
    work = tmp_path / "work"
    for name in release.PLACES:
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, work / name)
    monkeypatch.setattr(release, "ROOT", work)
    current = release.read_version()
    for name in release.PLACES:
        text = (work / name).read_bytes().replace(f'"{current}"'.encode(), b'"0.5.1"')
        (work / name).write_bytes(text)
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "origin.git")], check=True)
    git("init", "-q", "-b", "main")
    git("remote", "add", "origin", str(tmp_path / "origin.git"))
    git("add", ".")
    git("commit", "-q", "-m", "first")
    git("push", "-q", "origin", "main")
    return work


def git(*args):
    subprocess.run(["git", *args], cwd=release.ROOT, check=True)


def commit(message="fix"):
    git("commit", "-q", "--allow-empty", "-m", message)


def versions(root):
    """Read with real parsers, not with the patterns of the script."""
    lock = json.loads((root / "app/package-lock.json").read_text(encoding="utf-8"))
    cargo_lock = tomllib.loads((root / "app/src-tauri/Cargo.lock").read_text(encoding="utf-8"))
    return [
        json.loads((root / "app/package.json").read_text(encoding="utf-8"))["version"],
        lock["version"],
        lock["packages"][""]["version"],
        tomllib.loads((root / "app/src-tauri/Cargo.toml").read_text(encoding="utf-8"))["package"]["version"],
        next(p["version"] for p in cargo_lock["package"] if p["name"] == "local-ocr-app"),
        json.loads((root / "app/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"],
    ]


def test_this_repository_has_one_version():
    assert set(versions(ROOT)) == {release.read_version()}


def test_set_version_changes_only_the_version_lines(repo):
    before = {name: (repo / name).read_bytes().splitlines(keepends=True) for name in release.PLACES}
    release.main(["version", "0.5.2"])
    assert versions(repo) == ["0.5.2"] * 6
    changed = 0
    for name, old in before.items():
        new = (repo / name).read_bytes().splitlines(keepends=True)
        assert len(old) == len(new)
        for a, b in zip(old, new):
            if a != b:
                assert a.replace(b"0.5.1", b"0.5.2") == b  # line ends included
                changed += 1
    assert changed == 6


@pytest.mark.parametrize("bad", ["v0.5.2", "0.5", "0.5.2-rc1", "0.05.2", "0.5.1", "0.4.9", "0.5.2٣", ""])
def test_set_version_refuses(repo, bad):
    with pytest.raises(SystemExit):
        release.main(["version", bad])
    assert versions(repo) == ["0.5.1"] * 6


def test_check_passes_on_the_release_branch(repo):
    git("switch", "-q", "-c", "release/0.5")
    commit()
    git("push", "-q", "origin", "release/0.5")
    git("switch", "-q", "--detach")  # as on a checked out tag
    release.main(["check", "v0.5.1"])
    commit("later")
    git("push", "-q", "origin", "HEAD:release/0.5")
    git("switch", "-q", "--detach", "HEAD~")  # not the newest commit of the branch
    release.main(["check", "v0.5.1"])


def test_check_stops_without_a_release_branch(repo):
    with pytest.raises(SystemExit, match="release/0.5"):
        release.main(["check", "v0.5.1"])


def test_check_stops_when_the_commit_is_not_on_the_release_branch(repo):
    git("push", "-q", "origin", "main:release/0.5")
    commit("only on main")
    git("push", "-q", "origin", "main")
    with pytest.raises(SystemExit, match="release/0.5"):
        release.main(["check", "v0.5.1"])


def test_check_stops_on_the_release_branch_of_another_version(repo):
    git("push", "-q", "origin", "main:release/0.4", "main:release/0.50", "main:other/release/0.5")
    with pytest.raises(SystemExit, match="release/0.5"):
        release.main(["check", "v0.5.1"])


@pytest.mark.parametrize("tag", ["v0.5.2", "v0.5.10", "0.5.1", "v0.5", "v0.5.1-rc1", "v0.5.1\nx=y"])
def test_check_stops_when_the_tag_is_not_the_version(repo, tag):
    git("push", "-q", "origin", "main:release/0.5")
    with pytest.raises(SystemExit):
        release.main(["check", tag])
    with pytest.raises(SystemExit):
        release.main(["check", tag, "--any-branch"])


@pytest.mark.parametrize("name, count", [(n, len(p)) for n, p in release.PLACES.items()])
def test_check_stops_when_one_place_differs(repo, name, count):
    git("push", "-q", "origin", "main:release/0.5")
    good = (repo / name).read_bytes()
    for i in range(count):
        at = [m.start(1) for m in map(lambda p: p.search(good.decode()), release.PLACES[name])][i]
        text = good.decode()
        (repo / name).write_bytes((text[:at] + "9" + text[at + 1:]).encode())
        with pytest.raises(SystemExit, match="9.5.1"):
            release.main(["check", "v0.5.1"])


def test_check_reads_the_top_version_of_a_json_file(repo):
    git("push", "-q", "origin", "main:release/0.5")
    (repo / "app/package.json").write_text('{"version": "0.5.2", "other": {\n  "version": "0.5.1"\n}}', encoding="utf-8")
    with pytest.raises(SystemExit, match="0.5.2"):
        release.main(["check", "v0.5.1"])


def test_check_reads_the_root_package_of_the_lock_file(repo):
    git("push", "-q", "origin", "main:release/0.5")
    path = repo / "app/package-lock.json"
    lock = json.loads(path.read_text(encoding="utf-8"))
    root = lock["packages"][""]
    lock["packages"][""] = {**root, "version": "0.5.2"}
    text = json.dumps({"other": 0, **lock}, indent=1)
    decoy = '\n    "": {\n      "name": "local-ocr-app",\n      "version": "0.5.1"\n    }\n'
    text = text.replace('"other": 0', '"other": {' + decoy + '},\n  "version": "0.5.1"', 1)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit, match="0.5.2"):
        release.main(["check", "v0.5.1"])


def test_any_branch_skips_only_the_branch(repo, capsys):
    release.main(["check", "v0.5.1", "--any-branch"])
    assert "release/0.5" in capsys.readouterr().out


PACKAGES = ["LocalOCR_0.5.1_x64-setup.exe", "LocalOCR_0.5.1_amd64.deb", "LocalOCR_0.5.1_amd64.AppImage"]


def test_files_writes_checksums_and_notes(tmp_path):
    packages, out = tmp_path / "packages", tmp_path / "out"
    packages.mkdir()
    for name in PACKAGES:
        (packages / name).write_bytes(name.encode())
    release.main(["files", "v0.5.1", str(packages), str(out)])
    for name in PACKAGES:
        digest = hashlib.sha256(name.encode()).hexdigest()
        assert (out / f"{name}.sha256").read_bytes() == f"{digest}  {name}\n".encode()
    assert len(list(out.iterdir())) == 4
    notes = (out / "release-notes.md").read_text(encoding="utf-8")
    for part in ("0.5.1", "/blob/v0.5.1/README.md#설치", "SmartScreen", "THIRD_PARTY_NOTICES.txt", *PACKAGES):
        assert part in notes


@pytest.mark.parametrize("names", [PACKAGES[:2], [*PACKAGES, "extra.txt"], [*PACKAGES[:2], "LocalOCR_0.5.0_amd64.AppImage"]])
def test_files_stops_unless_exactly_the_three_packages(tmp_path, names):
    packages = tmp_path / "packages"
    packages.mkdir()
    for name in names:
        (packages / name).write_bytes(b"x")
    with pytest.raises(SystemExit):
        release.main(["files", "v0.5.1", str(packages), str(tmp_path / "out")])
