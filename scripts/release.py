"""The version number and the checks of a release. The steps of a release are in docs/releasing.md. Standard library only.

    python scripts/release.py version             print the version; error if the files do not agree
    python scripts/release.py version 0.5.2       write a new version into every file that has it
    python scripts/release.py check v0.5.2        error unless this commit may be released under that tag
    python scripts/release.py files v0.5.2 PACKAGES OUT    write the checksum files and the release notes

The last two are run by .github/workflows/release.yml.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/youngdaragon/local-ocr-translate"
NUMBER = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
# Every place that holds the version of the app. Patterns, so that the rest of each file stays as it is.
JSON_TOP = re.compile(r'^  "version": "([^"]*)"', re.M)
PLACES = {
    "app/package.json": [JSON_TOP],
    "app/package-lock.json": [
        JSON_TOP,
        re.compile(r'^    "": \{\r?\n      "name": "local-ocr-app",\r?\n      "version": "([^"]*)"', re.M),
    ],
    "app/src-tauri/tauri.conf.json": [JSON_TOP],
    "app/src-tauri/Cargo.toml": [re.compile(r'^\[package\]\r?\nname = "local-ocr-app"\r?\nversion = "([^"]*)"', re.M)],
    "app/src-tauri/Cargo.lock": [re.compile(r'^name = "local-ocr-app"\r?\nversion = "([^"]*)"', re.M)],
}
NOTES = """\
LocalOCR {version}

설치 방법: [Windows]({repo}/blob/{tag}/README.md#설치) · [Linux]({repo}/blob/{tag}/README.md#linux). OCR·번역 모델은 들어 있지 않아 따로 받아야 합니다.

| 파일 | 대상 |
|---|---|
| `{exe}` | Windows 10/11 |
| `{deb}` | Ubuntu 24.04, Debian 13 이상 |
| `{appimage}` | glibc 2.39 이상인 x86_64 Linux |

**서명 없음**: 설치 파일에 코드 서명을 하지 않았습니다. Windows SmartScreen 이 "Windows의 PC 보호" 경고를 띄울 수 있습니다. 이 페이지에서 받은 파일인지, SHA256 값이 같은 이름의 `.sha256` 파일과 같은지 확인한 뒤 **추가 정보 → 실행**을 누르세요. 값은 PowerShell 의 `Get-FileHash 파일이름`, Linux 의 `sha256sum -c 파일이름.sha256` 으로 확인합니다.

**라이선스**: 이 앱의 코드는 [MIT]({repo}/blob/{tag}/LICENSE)입니다. 함께 묶인 라이브러리는 각자의 라이선스를 따르며, 고지는 설치 폴더(Linux 는 `/usr/lib/LocalOCR/`, AppImage 는 그 안의 같은 위치)의 `THIRD_PARTY_NOTICES.txt` 에 있습니다. [자세히]({repo}/blob/{tag}/docs/design.md#모델과-라이브러리의-라이선스)
"""


def read(name):
    with open(ROOT / name, encoding="utf-8", newline="") as f:  # newline="": keeps the line ends
        return f.read()


def matches(name, text):
    for pattern in PLACES[name]:
        found = list(pattern.finditer(text))
        if len(found) != 1:
            sys.exit(f"{name}: expected one version for {pattern.pattern!r}, found {len(found)}")
        yield found[0]


def read_version():
    found = [(name, m[1]) for name in PLACES for m in matches(name, read(name))]
    # The JSON patterns go by the indent, so also ask a parser.
    found += [(name, json.loads(read(name)).get("version")) for name in PLACES if name.endswith(".json")]
    lock = "app/package-lock.json"
    found.append((lock, json.loads(read(lock))["packages"][""].get("version")))
    if len({version for _, version in found}) != 1:
        sys.exit("The files do not have the same version:\n" + "\n".join(f"  {version}  {name}" for name, version in found))
    return found[0][1]


def write_version(new):
    old = read_version()
    if not re.fullmatch(NUMBER, new):
        sys.exit(f"{new!r} is not a version like 0.5.2")
    if tuple(map(int, new.split("."))) <= tuple(map(int, old.split("."))):
        sys.exit(f"{new} is not higher than the current version {old}")
    for name in PLACES:
        text = read(name)
        for m in reversed(list(matches(name, text))):
            text = text[:m.start(1)] + new + text[m.end(1):]
        with open(ROOT / name, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    print(f"{old} -> {read_version()}")


def check(tag, any_branch):
    m = re.fullmatch("v" + NUMBER, tag)
    if not m:
        sys.exit(f"{tag!r} is not a tag like v0.5.2")
    version = read_version()
    if tag != f"v{version}":
        sys.exit(f"The tag is {tag}, but the version in the files is {version}")
    print(f"Version: {version} in all files")
    branch = f"release/{m[1]}.{m[2]}"
    found = subprocess.run(["git", "branch", "-r", "--contains", "HEAD", "--list", f"origin/{branch}"],
                           cwd=ROOT, check=True, capture_output=True, text=True).stdout
    if found.strip():
        print(f"Branch: this commit is on {branch}")
    elif any_branch:
        print(f"Branch: not on {branch}, ignored because of --any-branch. A tag here would be stopped.")
    else:
        sys.exit(f"This commit is not on the branch {branch} of origin")


def write_files(tag, packages, out):
    version = tag.removeprefix("v")
    names = {"exe": f"LocalOCR_{version}_x64-setup.exe", "deb": f"LocalOCR_{version}_amd64.deb",
             "appimage": f"LocalOCR_{version}_amd64.AppImage"}
    found = sorted(p.name for p in packages.iterdir())
    if found != sorted(names.values()):
        sys.exit(f"Expected {sorted(names.values())}, found {found}")
    out.mkdir()
    for name in found:
        with open(packages / name, "rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        (out / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8", newline="\n")
        print(digest, name)
    (out / "release-notes.md").write_text(NOTES.format(version=version, tag=tag, repo=REPO, **names), encoding="utf-8", newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("version")
    p.add_argument("new", nargs="?")
    p = commands.add_parser("check")
    p.add_argument("tag")
    p.add_argument("--any-branch", action="store_true", help="only report the branch (for trying the workflow in a PR)")
    p = commands.add_parser("files")
    p.add_argument("tag")
    p.add_argument("packages", type=Path)
    p.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    if args.command == "check":
        check(args.tag, args.any_branch)
    elif args.command == "files":
        write_files(args.tag, args.packages, args.out)
    elif args.new is None:
        print(read_version())
    else:
        write_version(args.new)


if __name__ == "__main__":
    main()
