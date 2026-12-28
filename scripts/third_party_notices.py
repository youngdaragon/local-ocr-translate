"""Writes THIRD_PARTY_NOTICES.txt for the Windows installer: every third-party component in it, with its license texts.

    .venv\\Scripts\\python.exe scripts\\third_party_notices.py build\\engine-work\\local-ocr-engine build\\THIRD_PARTY_NOTICES.txt

Run by scripts\\build_tauri.bat after PyInstaller and npm ci. Standard library only. Sources of the list:
  Python  packages with a file in the PyInstaller result (its .toc files), texts from the installed packages
  Rust    normal dependencies of the window for x86_64 Windows (cargo metadata --locked), texts from the crate sources
  npm     packages in app/package-lock.json that are not dev-only, texts from node_modules
  FIXED   parts that name no license of their own in those packages (DLLs, static libraries), texts from scripts/licenses/
Stops with an error when a component has no license text, so a new dependency cannot slip in without its notice.
"""
import ast
import html
import importlib.metadata
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXTS = ROOT / "scripts" / "licenses"
LICENSE_FILE = re.compile(r"(un)?licen[cs]e|copying|copyright|notice|authors", re.I)

# FIXED was written for these versions. After changing one, check its bundled libraries again, then update this.
CHECKED = {"paddlepaddle": "3.3.1", "opencv-contrib-python": "4.10.0.84"}
PADDLE = "https://github.com/PaddlePaddle/Paddle/tree/v3.3.1/third_party"
OPENCV_FFMPEG = "https://github.com/opencv/opencv_3rdparty/tree/394dca6ceb3085c979415e6385996b6570e94153/ffmpeg"
FIXED = [  # name, license, source, files in scripts/licenses
    ("Intel MKL-ML 2019.0.5 (paddle/libs/mklml.dll, libiomp5md.dll)", "Intel Simplified Software License",
     "https://github.com/oneapi-src/oneDNN/releases/tag/v0.21", ["mklml"]),
    ("oneDNN 3.6.2 (paddle/libs/mkldnn.dll)", "Apache-2.0", "https://github.com/oneapi-src/oneDNN/tree/v3.6.2",
     ["onednn", "onednn-third-party"]),
    ("LAPACK 3.10.0 (paddle/libs/liblapack.dll, libblas.dll)", "BSD-3-Clause",
     "https://github.com/Reference-LAPACK/lapack/tree/v3.10.0", ["lapack"]),
    ("GCC runtime (paddle/libs/libgcc_s_seh-1.dll, libgfortran-3.dll)", "GPL-3.0-or-later WITH GCC-exception-3.1",
     "https://gcc.gnu.org/releases.html", ["gcc-runtime-exception", "gpl-3.0"]),
    ("libquadmath (paddle/libs/libquadmath-0.dll)", "LGPL-2.1-or-later", "https://gcc.gnu.org/releases.html", ["lgpl-2.1"]),
    ("warp-ctc (paddle/libs/warpctc.dll)", "Apache-2.0", "https://github.com/baidu-research/warp-ctc", ["warp-ctc"]),
    ("warp-transducer (paddle/libs/warprnnt.dll)", "Apache-2.0", "https://github.com/PaddlePaddle/warp-transducer",
     ["warp-transducer"]),
    *[(f"{name} (part of PaddlePaddle)", lic, PADDLE, [text]) for name, lic, text in (
        ("Crypto++", "BSL-1.0", "cryptopp"), ("DLPack", "Apache-2.0", "dlpack"), ("Eigen", "MPL-2.0", "mpl-2.0"),
        ("gflags", "BSD-3-Clause", "gflags"), ("glog", "BSD-3-Clause", "glog"),
        ("JSON for Modern C++", "MIT", "nlohmann-json"), ("PocketFFT", "BSD-3-Clause", "pocketfft"),
        ("Protocol Buffers", "BSD-3-Clause", "protobuf"), ("pybind11", "BSD-3-Clause", "pybind11"),
        ("ThreadPool", "Zlib", "threadpool"), ("utf8proc", "MIT", "utf8proc"), ("Xbyak", "BSD-3-Clause", "xbyak"),
        ("xxHash", "BSD-2-Clause", "xxhash"), ("yaml-cpp", "MIT", "yaml-cpp"), ("zlib", "Zlib", "zlib"))],
    ("FFmpeg 4.4.4 (cv2/opencv_videoio_ffmpeg4100_64.dll)", "LGPL-2.1-or-later", f"https://github.com/FFmpeg/FFmpeg/tree/n4.4.4 , build scripts: {OPENCV_FFMPEG}", ["lgpl-2.1"]),
    ("libvpx 1.14.0 (in the FFmpeg DLL)", "BSD-3-Clause", "https://github.com/webmproject/libvpx/tree/v1.14.0", ["libvpx"]),
    ("libaom 3.9.0 (in the FFmpeg DLL)", "BSD-2-Clause", "https://aomedia.googlesource.com/aom/+/v3.9.0", ["aom", "aom-patents"]),
    ("OpenH264 1.8.0 (in the FFmpeg DLL)", "BSD-2-Clause", "https://github.com/cisco/openh264/tree/v1.8.0", ["openh264"]),
    ("OpenSSL (libcrypto-3.dll, libssl-3.dll, and in cryptography)", "Apache-2.0", "https://github.com/openssl/openssl",
     ["openssl"]),
    ("Libraries in Python (Expat, libmpdec, zlib and others)", "see text",
     "https://docs.python.org/3.11/license.html", ["python-incorporated-software"]),
    ("Microsoft Edge WebView2 loader (in local-ocr-app.exe)", "BSD-3-Clause",
     "https://www.nuget.org/packages/Microsoft.Web.WebView2", ["webview2-sdk"]),
    ("NSIS (the installer program)", "Zlib, bzip2 and CPL-1.0", "https://nsis.sourceforge.io", ["nsis"]),
]
# Packages whose published archive has no license file.
NO_FILE = {"bce-python-sdk": ["onednn"],  # the plain Apache-2.0 text
           "selectors": ["mpl-2.0"], "alloc-stdlib": ["alloc-stdlib"],
           "webview2-com": ["webview2-com"], "webview2-com-sys": ["webview2-com"], "webview2-com-macros": ["webview2-com"]}

INTRO = """\
LocalOCR - 서드파티 라이선스 고지 (third-party notices)

LocalOCR 자체는 MIT 라이선스입니다: https://github.com/youngdaragon/local-ocr-translate
이 설치 파일에는 아래 구성요소가 함께 들어 있고, 각각 자기 라이선스를 따릅니다. OCR·번역 모델은 들어 있지 않습니다.
라이선스 원문은 목록 뒤에 있으며, 목록의 [번호]가 원문 번호입니다.

LGPL / MPL components: they are included unmodified. "source" is where the source code can be obtained.
You may modify the LGPL libraries for your own use, reverse engineer this program to debug such changes, and run it
with your version: replace the library's files in the engine\\_internal folder of the installed program.

Microsoft Visual C++ and Universal C runtime files (msvcp140*.dll, vcruntime140*.dll, vcomp140.dll, ucrtbase.dll,
api-ms-win-*.dll) are Microsoft Distributable Code, under the terms quoted in the Python license below.
"""


def die(msg):
    sys.exit(f"[error] third_party_notices: {msg}")


def read(path):
    return Path(path).read_bytes().decode("utf-8-sig", "replace")


def fixed(names):
    return [read(TEXTS / f"{n}.txt") for n in names]


def key(path):
    return os.path.normcase(os.path.abspath(path))


def bundled_files(work):
    """Source paths of everything PyInstaller put in the engine folder."""
    out = set()
    for name in ("COLLECT", "PYZ", "PKG"):
        for part in ast.literal_eval(read(work / f"{name}-00.toc")):
            if isinstance(part, list):
                out |= {key(e[1]) for e in part if isinstance(e, tuple) and len(e) == 3 and isinstance(e[1], str)}
    return out


def python_parts(work):
    bundled = bundled_files(work)
    versions = {}
    for d in importlib.metadata.distributions():
        files = [(f, key(d.locate_file(f))) for f in d.files or []]
        if not any(p in bundled for _, p in files):
            continue
        versions[d.name] = d.version
        texts = [read(p) for f, p in files if os.path.isfile(p) and not f.name.endswith((".py", ".pyc"))
                 and (LICENSE_FILE.match(f.name) or "licenses" in f.parts)]
        lic = d.metadata.get("License-Expression") or (d.metadata.get("License") or "").strip()
        if not lic or "\n" in lic:  # some packages put the whole text there
            lic = ", ".join(c.split(" :: ")[-1] for c in d.metadata.get_all("Classifier") or [] if c.startswith("License ::"))
        yield d.name, d.version, lic, f"https://pypi.org/project/{d.name}/{d.version}/#files", texts
    for name, version in CHECKED.items():
        if versions.get(name) != version:
            die(f"the fixed list was checked for {name} {version}, but {versions.get(name)} is bundled")
    v = sys.version.split()[0]
    yield "Python", v, "PSF-2.0", f"https://www.python.org/downloads/source/ ({v})", [read(Path(sys.base_prefix) / "LICENSE.txt")]


def geos_part():
    import shapely
    v = shapely.geos_version_string
    text = next(read(f.locate()) for f in importlib.metadata.files("shapely") if f.name == "LICENSE_GEOS")
    return "GEOS (Shapely.libs/geos*.dll)", v, "LGPL-2.1-only", f"https://github.com/libgeos/geos/tree/{v}", [text]


def rust_parts():
    tauri = ROOT / "app" / "src-tauri"
    meta = json.loads(subprocess.run(
        ["cargo", "metadata", "--locked", "--format-version", "1", "--filter-platform", "x86_64-pc-windows-msvc"],
        cwd=tauri, check=True, stdout=subprocess.PIPE).stdout)
    packages = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    root = meta["resolve"]["root"]
    seen, todo = set(), [root]
    while todo:
        i = todo.pop()
        if i not in seen:
            seen.add(i)
            todo += [d["pkg"] for d in nodes[i]["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
    for p in (packages[i] for i in seen - {root}):
        folder = Path(p["manifest_path"]).parent
        texts = [read(f) for f in sorted(folder.iterdir()) if f.is_file() and LICENSE_FILE.match(f.name)]
        yield p["name"], p["version"], p["license"], f"https://crates.io/crates/{p['name']}/{p['version']}", texts
    out = subprocess.run(["rustc", "--print", "sysroot"], cwd=tauri, check=True, stdout=subprocess.PIPE, text=True).stdout
    version = subprocess.run(["rustc", "--version"], cwd=tauri, check=True, stdout=subprocess.PIPE, text=True).stdout.split()[1]
    page = read(Path(out.strip()) / "share" / "doc" / "rust" / "COPYRIGHT-library.html")
    page = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?s)<(style|head)\b.*?</\1>", "", page)))
    yield "Rust standard library", version, "MIT OR Apache-2.0", f"https://github.com/rust-lang/rust/tree/{version}", [page]


def npm_parts():
    app = ROOT / "app"
    for path, p in json.loads(read(app / "package-lock.json"))["packages"].items():
        if path and not p.get("dev"):
            name = path.split("node_modules/")[-1]
            texts = [read(f) for f in sorted((app / path).iterdir()) if f.is_file() and LICENSE_FILE.match(f.name)]
            yield name, p["version"], p["license"], f"https://www.npmjs.com/package/{name}/v/{p['version']}", texts


def main():
    work, out = Path(sys.argv[1]), Path(sys.argv[2])
    groups = [
        ("Python and its packages (engine folder)", [*python_parts(work), geos_part()]),
        ("Libraries inside those packages and the installer", [(n, "", lic, src, fixed(t)) for n, lic, src, t in FIXED]),
        ("Rust crates (window)", list(rust_parts())),
        ("npm packages (window)", list(npm_parts())),
    ]
    numbers, lines, missing = {}, [], []
    for title, parts in groups:
        lines += ["", f"== {title}: {len(parts)}", ""]
        for name, version, lic, source, texts in sorted(parts, key=lambda p: p[0].lower()):
            texts = texts or fixed(NO_FILE.get(name, []))
            if not texts or not lic:
                missing.append(f"{name} {version}")
            refs = []
            for t in texts:
                t = "\n".join(line.rstrip() for line in t.strip().splitlines())
                n = numbers.setdefault(t, len(numbers) + 1)
                if n not in refs:
                    refs.append(n)
            lines += [f"{name} {version}".rstrip() + f" | {lic} | " + " ".join(f"[{n}]" for n in refs), f"    source: {source}"]
    if missing:
        die("no license name or text for " + ", ".join(missing)
            + ". Put the text in scripts/licenses/ and name it in NO_FILE in this script.")
    count = f"Components: {sum(len(p) for _, p in groups)}, license texts: {len(numbers)}"
    body = [INTRO, count, *lines]
    for text, n in numbers.items():
        body += ["", "=" * 100, f"[{n}]", "=" * 100, "", text]
    out.write_text("\n".join(body) + "\n", encoding="utf-8")
    print(f"{out}: {count}")


if __name__ == "__main__":
    main()
