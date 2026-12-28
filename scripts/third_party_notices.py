"""Writes THIRD_PARTY_NOTICES.txt for the Windows installer and the Linux packages: every third-party component in it, with its license texts.

    .venv\\Scripts\\python.exe scripts\\third_party_notices.py build\\engine-work\\local-ocr-engine build\\THIRD_PARTY_NOTICES.txt

Run by scripts\\build_tauri.bat and scripts/build_tauri.sh after PyInstaller and npm ci. A third argument names the AppDir
of an AppImage, whose system libraries are added. Standard library only. Sources of the list:
  Python  packages with a file in the PyInstaller result (its .toc files), texts from the installed packages
  Rust    normal dependencies for x86_64 Windows or Linux (cargo metadata --locked) of the window and of the Rust extensions in
          the Python packages (from the Cargo.lock in their source archives on PyPI), texts from the crate sources
  npm     packages in app/package-lock.json that are not dev-only, and Vite (it adds its own code), from node_modules
  FIXED   parts that name no license of their own in those packages (DLLs, static libraries), texts from scripts/licenses/
  System  (Linux) Debian/Ubuntu packages that own the other bundled files, texts from /usr/share/doc/*/copyright
Stops with an error when a component has no license text, so a new dependency cannot slip in without its notice.
"""
import ast
import hashlib
import html
import importlib.metadata
import io
import json
import os
import re
import ssl
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import urllib.request
from pathlib import Path

LINUX = sys.platform == "linux"
ROOT = Path(__file__).resolve().parents[1]
TEXTS = ROOT / "scripts" / "licenses"
CRATE_PATH = re.compile(rb"index\.crates\.io-[0-9a-f]+[\\/]+([\w-]+?)-(\d+\.\d+\.\d+[\w.+-]*)[\\/]")  # left in Rust binaries
LICENSE_FILE = re.compile(r"(un)?licen[cs]e|copying|copyright|notice", re.I)

# FIXED was written for these versions. After changing one, check its bundled libraries again, then update this.
CHECKED = {"paddlepaddle": "3.3.1", "opencv-contrib-python": "4.10.0.84"}
PADDLE = "https://github.com/PaddlePaddle/Paddle/tree/v3.3.1/third_party"
OPENCV_FFMPEG = "https://github.com/opencv/opencv_3rdparty/tree/394dca6ceb3085c979415e6385996b6570e94153/ffmpeg"
GCC = ("https://gcc.gnu.org/pub/gcc/releases/gcc-6.2.0/ and https://gcc.gnu.org/pub/gcc/releases/gcc-4.9.3/ (the DLLs name "
       "both), built by the MinGW-W64 project: https://sourceforge.net/projects/mingw-w64/files/")
COMMON = [  # name, license, source, files in scripts/licenses
    *[(f"{name} (part of PaddlePaddle)", lic, PADDLE, [text]) for name, lic, text in (
        ("Crypto++", "BSL-1.0", "cryptopp"), ("DLPack", "Apache-2.0", "dlpack"), 
        ("gflags", "BSD-3-Clause", "gflags"), ("glog", "BSD-3-Clause", "glog"),
        ("JSON for Modern C++", "MIT", "nlohmann-json"), ("PocketFFT", "BSD-3-Clause", "pocketfft"),
        ("Protocol Buffers", "BSD-3-Clause", "protobuf"), ("pybind11", "BSD-3-Clause", "pybind11"),
        ("ThreadPool", "Zlib", "threadpool"), ("utf8proc", "MIT", "utf8proc"), ("Xbyak", "BSD-3-Clause", "xbyak"),
        ("xxHash", "BSD-2-Clause", "xxhash"), ("yaml-cpp", "MIT", "yaml-cpp"), ("zlib", "Zlib", "zlib"))],
    ("Eigen (part of PaddlePaddle)", "MPL-2.0",
     "https://gitlab.com/libeigen/eigen/-/tree/f612df273689a19d25b45ca4f8269463207c4fee , changed files: "
     "https://github.com/PaddlePaddle/Paddle/tree/v3.3.1/patches/eigen", ["mpl-2.0"]),
    ("Libraries in Python (Expat, libmpdec, zlib and others)", "see text",
     "https://docs.python.org/3.11/license.html", ["python-incorporated-software"]),
]
WINDOWS = [
    ("Intel MKL-ML 2019.0.5 (paddle/libs/mklml.dll, libiomp5md.dll)", "Intel Simplified Software License",
     "https://github.com/oneapi-src/oneDNN/releases/tag/v0.21", ["mklml"]),
    ("oneDNN 3.6.2 (paddle/libs/mkldnn.dll)", "Apache-2.0", "https://github.com/oneapi-src/oneDNN/tree/v3.6.2",
     ["onednn", "onednn-third-party"]),
    ("LAPACK 3.10.0 (paddle/libs/liblapack.dll, libblas.dll)", "BSD-3-Clause",
     "https://github.com/Reference-LAPACK/lapack/tree/v3.10.0", ["lapack"]),
    ("MinGW-w64 runtime and winpthreads (in the MinGW DLLs of paddle/libs and the FFmpeg DLL)", "MIT, BSD and others",
     "https://github.com/mingw-w64/mingw-w64", ["mingw-w64-runtime", "winpthreads"]),
    ("GCC runtime (paddle/libs/libgcc_s_seh-1.dll, libgfortran-3.dll)", "GPL-3.0-or-later WITH GCC-exception-3.1",
     GCC, ["gcc-runtime-exception", "gpl-3.0"]),
    ("libquadmath (paddle/libs/libquadmath-0.dll)", "LGPL-2.1-or-later", GCC, ["lgpl-2.1"]),
    ("warp-ctc (paddle/libs/warpctc.dll)", "Apache-2.0", "https://github.com/baidu-research/warp-ctc", ["warp-ctc"]),
    ("warp-transducer (paddle/libs/warprnnt.dll)", "Apache-2.0", "https://github.com/PaddlePaddle/warp-transducer",
     ["warp-transducer"]),
    ("FFmpeg 4.4.4 (cv2/opencv_videoio_ffmpeg4100_64.dll)", "LGPL-2.1-or-later", f"https://github.com/FFmpeg/FFmpeg/tree/n4.4.4 , build scripts: {OPENCV_FFMPEG}", ["lgpl-2.1"]),
    ("libvpx 1.14.0 (in the FFmpeg DLL)", "BSD-3-Clause", "https://github.com/webmproject/libvpx/tree/v1.14.0", ["libvpx"]),
    ("libaom 3.9.0 (in the FFmpeg DLL)", "BSD-2-Clause", "https://aomedia.googlesource.com/aom/+/v3.9.0", ["aom", "aom-patents"]),
    ("Microsoft Edge WebView2 loader (in local-ocr-app.exe)", "BSD-3-Clause",
     "https://www.nuget.org/packages/Microsoft.Web.WebView2", ["webview2-sdk"]),
    ("NSIS (the installer program)", "Zlib, bzip2 and CPL-1.0", "https://nsis.sourceforge.io", ["nsis"]),
    ("nsis_tauri_utils (in the installer program)", "Apache-2.0 OR MIT", "https://github.com/tauri-apps/nsis-tauri-utils",
     ["nsis-tauri-utils"]),
]
# manylinux wheels: these libraries are listed by the packages' own texts only in part.
GCC_LINUX = "https://gcc.gnu.org/pub/gcc/releases/ , built by the CentOS project: https://vault.centos.org/7.9.2009/os/Source/SPackages/"
LINUX_ONLY = [
    ("Intel MKL-ML 2019.0.5 (paddle/libs/libmklml_intel.so, libiomp5.so)", "Intel Simplified Software License",
     "https://github.com/oneapi-src/oneDNN/releases/tag/v0.21", ["mklml"]),
    ("oneDNN 3.6.2 (paddle/libs/libdnnl.so.3)", "Apache-2.0", "https://github.com/oneapi-src/oneDNN/tree/v3.6.2",
     ["onednn", "onednn-third-party"]),
    ("LAPACK 3.10.0 (paddle/libs/liblapack.so.3, libblas.so.3)", "BSD-3-Clause",
     "https://github.com/Reference-LAPACK/lapack/tree/v3.10.0", ["lapack"]),
    ("OpenVINO 2025.0.0 (paddle/libs/libopenvino*.so)", "Apache-2.0", "https://github.com/openvinotoolkit/openvino/tree/2025.0.0",
     ["apache-2.0", "openvino-third-party", "openvino-onednn-third-party"]),
    ("oneTBB 2021.13.0 (paddle/libs/libtbb.so.12)", "Apache-2.0", "https://github.com/oneapi-src/oneTBB/tree/v2021.13.0",
     ["apache-2.0", "onetbb-third-party"]),
    ("GCC runtime (paddle/libs and opencv_contrib_python.libs: libgfortran.so.3)", "GPL-3.0-or-later WITH GCC-exception-3.1",
     GCC_LINUX, ["gcc-runtime-exception", "gpl-3.0"]),
    ("libquadmath (paddle/libs and opencv_contrib_python.libs: libquadmath.so.0)", "LGPL-2.1-or-later", GCC_LINUX, ["lgpl-2.1"]),
    ("warp-ctc (paddle/libs/libwarpctc.so)", "Apache-2.0", "https://github.com/baidu-research/warp-ctc", ["warp-ctc"]),
    ("warp-transducer (paddle/libs/libwarprnnt.so)", "Apache-2.0", "https://github.com/PaddlePaddle/warp-transducer",
     ["warp-transducer"]),
    ("OpenBLAS 0.3.3 (opencv_contrib_python.libs)", "BSD-3-Clause", "https://github.com/OpenMathLib/OpenBLAS/tree/v0.3.3", ["openblas"]),
    ("libxkbcommon (opencv_contrib_python.libs)", "MIT", "https://github.com/xkbcommon/libxkbcommon", ["libxkbcommon"]),
    ("FFmpeg 5.1 (opencv_contrib_python.libs: libavcodec.so.59 and others)", "LGPL-2.1-or-later",
     "https://github.com/FFmpeg/FFmpeg/tree/n5.1.4 , build files: https://github.com/opencv/opencv-python/tree/84", ["lgpl-2.1"]),
    ("Qt 5.15 (opencv_contrib_python.libs: libQt5*.so.5)", "LGPL-3.0-only",
     "https://download.qt.io/archive/qt/5.15/ , build files: https://github.com/opencv/opencv-python/tree/84", ["lgpl-3.0", "gpl-3.0"]),
]
APPIMAGE = [
    ("AppImage runtime (start of the .AppImage file)", "MIT", "https://github.com/AppImage/type2-runtime", ["appimage-runtime"]),
    ("libfuse 3.15.0 (in the AppImage runtime)", "LGPL-2.1-only",
     "https://github.com/libfuse/libfuse/tree/fuse-3.15.0 , changes and build files: https://github.com/AppImage/type2-runtime",
     ["lgpl-2.1"]),
    ("squashfuse 0.5.2 (in the AppImage runtime)", "BSD-2-Clause", "https://github.com/vasi/squashfuse/tree/0.5.2", ["squashfuse"]),
    ("Zstandard (in the AppImage runtime)", "BSD-3-Clause", "https://github.com/facebook/zstd", ["zstd"]),
    ("zlib (in the AppImage runtime)", "Zlib", "https://zlib.net", ["zlib"]),
    ("mimalloc (in the AppImage runtime)", "MIT", "https://github.com/microsoft/mimalloc", ["mimalloc"]),
    ("musl (in the AppImage runtime)", "MIT", "https://musl.libc.org", ["musl"]),
    ("AppRun (AppImageKit)", "MIT", "https://github.com/AppImage/AppImageKit", ["appimagekit"]),
    ("libtiff 4.7.2 (usr/lib/libtiff.so.6, built without JBIG-KIT by scripts/build_tauri.sh)", "libtiff",
     "https://download.osgeo.org/libtiff/tiff-4.7.2.tar.xz", ["libtiff"]),
    ("linuxdeploy-plugin-gtk (apprun-hooks)", "MIT", "https://github.com/tauri-apps/linuxdeploy-plugin-gtk", ["linuxdeploy-plugin-gtk"]),
]
# GPL libraries that scripts/build_tauri.sh keeps out of the Linux packages.
KEPT_OUT = ("libreadline", "libgdbm", "libjbig")
# Folders of libraries that wheels bring along, checked against the lists above or the package's own license text.
WHEEL_LIBS = {"numpy.libs", "opencv_contrib_python.libs", "pillow.libs", "shapely.libs"}
# Packages whose metadata does not name the license (their license file does).
NO_NAME = {"setuptools": "MIT"}
# Packages whose published archive has no license file.
NO_FILE = {"bce-python-sdk": ["bce-python-sdk"],
           "selectors": ["mpl-2.0"], "alloc-stdlib": ["alloc-stdlib"],
           "dlopen2": ["dlopen2"], "libappindicator-sys": ["libappindicator"],
           "webview2-com": ["webview2-com"], "webview2-com-sys": ["webview2-com"], "webview2-com-macros": ["webview2-com"]}

INTRO = """\
LocalOCR - 서드파티 라이선스 고지 (third-party notices)

LocalOCR 자체는 MIT 라이선스입니다: https://github.com/youngdaragon/local-ocr-translate
이 설치 파일에는 아래 구성요소가 함께 들어 있고, 각각 자기 라이선스를 따릅니다. OCR·번역 모델은 들어 있지 않습니다.
라이선스 원문은 목록 뒤에 있으며, 목록의 [번호]가 원문 번호입니다.

LGPL / MPL components: this project does not modify them. "source" is where the source code can be obtained.
You may modify the LGPL libraries for your own use, reverse engineer this program to debug such changes, and run it
with your version. {replace} The Python
modules of python-bidi and crc32c are inside {engine} instead: install your version in .venv and build the
program again from its source with {build}. The notice step in that script looks up versions published on
PyPI; for your own copy with an unpublished version, leave that step out and put this file in the build folder.
"""
WINDOWS_INTRO = """
Microsoft Visual C++ and Universal C runtime files (msvcp140*.dll, vcruntime140*.dll, vcomp140.dll, ucrtbase.dll,
api-ms-win-*.dll) are Microsoft Distributable Code, under the terms quoted in the Python license below.
"""
APPIMAGE_INTRO = """
This AppImage also contains libraries of the Linux distribution it was built on ("System packages" below). The build
changed two things in them: the library search path (rpath), and in WebKitGTK the path /usr, which became ././ . Your own
version of a library goes into the folder that "LocalOCR_*.AppImage --appimage-extract" writes; start AppRun there.
libfuse is not in that folder but inside the AppImage runtime, the first part of the file. To use your own version, build
https://github.com/AppImage/type2-runtime with it and pack the folder again: appimagetool --runtime-file RUNTIME FOLDER
"""


def die(msg):
    sys.exit(f"[error] third_party_notices: {msg}")


def read(path):
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def license_texts(folder):
    return [read(f) for f in sorted(Path(folder).iterdir()) if f.is_file() and LICENSE_FILE.match(f.name)]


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
                 and (LICENSE_FILE.match(f.name) or f.name.startswith("AUTHORS") or "licenses" in f.parts)]
        lic = d.metadata.get("License-Expression") or (d.metadata.get("License") or "").strip()
        if not lic or "\n" in lic:  # some packages put the whole text there
            lic = ", ".join(c.split(" :: ")[-1] for c in d.metadata.get_all("Classifier") or [] if c.startswith("License ::"))
        yield d.name, d.version, lic or NO_NAME.get(d.name, ""), f"https://pypi.org/project/{d.name}/{d.version}/#files", texts
    for name, version in CHECKED.items():
        if versions.get(name) != version:
            die(f"the fixed list was checked for {name} {version}, but {versions.get(name)} is bundled")
    v = sys.version.split()[0]
    text = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt" if LINUX else Path(sys.base_prefix) / "LICENSE.txt"
    yield "Python", v, "PSF-2.0", f"https://www.python.org/downloads/source/ ({v})", [read(text)]


def versioned_parts():
    """Libraries inside Python packages whose version is asked from the installed package."""
    import shapely
    from cryptography.hazmat.backends.openssl.backend import backend
    geos = shapely.geos_version_string
    geos_text = next(read(f.locate()) for f in importlib.metadata.files("shapely") if f.name == "LICENSE_GEOS")
    yield f"GEOS ({'shapely.libs/libgeos*.so' if LINUX else 'Shapely.libs/geos*.dll'})", geos, "LGPL-2.1-only", f"https://github.com/libgeos/geos/tree/{geos}", [geos_text]
    openssl = [("in cryptography", backend.openssl_version_text())]
    if not LINUX:  # there Tcl/Tk and Python's OpenSSL are system packages
        import tkinter
        tcl = tkinter.Tcl().eval("info patchlevel")
        openssl.append(("libcrypto-3.dll, libssl-3.dll", ssl.OPENSSL_VERSION))
        yield ("Tcl/Tk (tcl86t.dll, tk86t.dll)", tcl, "TCL", "https://www.tcl-lang.org/software/tcltk/",
               [read(Path(sys.base_prefix) / f) for f in ("tcl/tk8.6/license.terms", "LICENSE.txt")])  # Tcl's is in Python's
    for where, text in openssl:
        v = text.split()[1]
        yield f"OpenSSL ({where})", v, "Apache-2.0", f"https://github.com/openssl/openssl/tree/openssl-{v}", fixed(["openssl"])


def system_files():
    """{file: Debian package} of this PC, with /lib written as /usr/lib (they are the same folder)."""
    owner = {}
    for f in Path("/var/lib/dpkg/info").glob("*.list"):
        for line in read(f).splitlines():
            owner[re.sub(r"^/lib(?=/|64/)", "/usr/lib", line)] = f.name[:-len(".list")].split(":")[0]
    return owner


def system_packages(names):
    """The Debian packages by name. Their copyright files quote common licenses by path only, so those are added."""
    asked = subprocess.run(["dpkg-query", "-W", "-f", "${Package}\t${Version}\t${source:Package}\t${source:Version}\n", *sorted(names)],
                           check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout
    site = "https://launchpad.net/ubuntu/+source/{}/{}" if "ID=ubuntu" in read("/etc/os-release").splitlines() \
        else "https://snapshot.debian.org/package/{}/{}/"
    for name, version, source, source_version in {tuple(line.split("\t")) for line in asked.splitlines()}:
        file = Path("/usr/share/doc") / name / "copyright"
        texts = [read(file)] if file.is_file() else []
        lic = ", ".join(sorted(set(re.findall(r"^License:[ \t]*(\S.*)$", "".join(texts), re.M)))) or "see text"
        for common in sorted(set(re.findall(r"/usr/share/common-licenses/([\w.+-]*\w)", "".join(texts)))):
            if (Path("/usr/share/common-licenses") / common).is_file():
                texts.append(read(Path("/usr/share/common-licenses") / common))
        yield name, version, lic, site.format(source, source_version), texts


def engine_system_packages(work):
    """Packages of the bundled engine files that belong to neither a Python package nor Python itself."""
    owner, names, unknown = system_files(), set(), []
    wheels = {key(d.locate_file(f)) for d in importlib.metadata.distributions() for f in d.files or []}
    for path in bundled_files(work):
        libs = next((p for p in Path(path).parts if p.endswith(".libs")), None)
        if libs and libs not in WHEEL_LIBS:
            die(f"new libraries in a Python package, check their licenses: {path}")
        if not os.path.isfile(path) or path in wheels:
            continue
        package = next((owner[p] for p in (re.sub(r"^/lib(?=/|64/)", "/usr/lib", q) for q in (path, os.path.realpath(path))) if p in owner), None)
        if package:
            names.add(package)
        elif not path.startswith((sys.base_prefix + "/", f"{ROOT}/")):
            unknown.append(path)
    if unknown:
        die(f"bundled files of unknown origin: {sorted(unknown)}")
    if not any(n.startswith("libssl") for n in names):
        die("this Python does not use the system's OpenSSL. Build with a Python that uses the system libraries.")
    return names


def appdir_system_packages(appdir):
    """Packages of the files linuxdeploy copied into the AppDir."""
    owner, names, unknown, by_name = system_files(), set(), [], {}
    for path, package in owner.items():
        by_name.setdefault(os.path.basename(path), set()).add((path, package))
    for f in appdir.rglob("*"):
        rel = f.relative_to(appdir).as_posix()
        if (f.is_symlink() or not f.is_file() or rel.startswith(("usr/lib/LocalOCR/", "usr/share/doc/", "apprun-hooks/", "AppRun"))
                or rel in ("usr/bin/local-ocr-app", "usr/lib/libtiff.so.6") or f.name.startswith("LocalOCR.") or f.name == "local-ocr-app.png"
                or f.name in ("gschemas.compiled", "immodules.cache", "loaders.cache", "giomodule.cache")):  # made by this build
            continue
        real = (f"/{rel}", f"/{rel}".replace("/usr/lib/", "/usr/lib/x86_64-linux-gnu/", 1))
        found = by_name.get(f.name, ())
        same = {package for path, package in found if path in real} \
            or {package for path, package in found if "/lib/" in path and ".so" in f.name}  # linuxdeploy moves libraries up
        names |= same
        if not same:
            unknown.append(rel)
    if unknown:
        die(f"files of unknown origin in the AppDir: {sorted(unknown)}")
    return names


def cargo(*args):
    """Runs cargo or rustc in the window's folder, so the same toolchain is used every time."""
    return subprocess.run(args, cwd=ROOT / "app" / "src-tauri", check=True, stdout=subprocess.PIPE).stdout.decode("utf-8")


def linked_crates(manifest):
    """{(name, version): package} of the crates.io crates linked into the build of this Cargo project."""
    meta = json.loads(cargo("cargo", "metadata", "--locked", "--format-version", "1",
                            "--filter-platform", "x86_64-unknown-linux-gnu" if LINUX else "x86_64-pc-windows-msvc", "--manifest-path", str(manifest)))
    packages = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    seen, todo = set(), list(meta["workspace_members"])
    while todo:
        i = todo.pop()
        if i in seen or any("proc-macro" in t["kind"] for t in packages[i]["targets"]):  # macros run at build time only
            continue
        seen.add(i)
        todo += [d["pkg"] for d in nodes[i]["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
    return {(packages[i]["name"], packages[i]["version"]): packages[i] for i in seen if packages[i]["source"]}


def extension_crates(work):
    """Crates linked into the Rust extensions of the bundled Python packages. The wheels do not name them."""
    bundled, crates = bundled_files(work), {}
    for d in importlib.metadata.distributions():
        named = set()
        for f in d.files or []:
            if f.suffix == (".so" if LINUX else ".pyd") and key(d.locate_file(f)) in bundled:
                named |= {(n.decode(), v.decode()) for n, v in CRATE_PATH.findall(d.locate_file(f).read_bytes())}
        if not named:
            continue
        with urllib.request.urlopen(f"https://pypi.org/pypi/{d.name}/{d.version}/json", timeout=60) as r:
            sdist = next((u for u in json.load(r)["urls"] if u["packagetype"] == "sdist"), None)
        if not sdist:
            die(f"{d.name} {d.version} contains Rust crates but has no source archive on PyPI")
        with urllib.request.urlopen(sdist["url"], timeout=60) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != sdist["digests"]["sha256"]:
            die(f"wrong checksum: {sdist['url']}")
        with tempfile.TemporaryDirectory() as tmp:
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                t.extractall(tmp, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))  # from Python 3.11.4
            found = {}
            for lock in Path(tmp).rglob("Cargo.lock"):
                found |= linked_crates(lock.parent / "Cargo.toml")
        if named - found.keys():
            die(f"crates in {d.name} but not in its source archive: {sorted(named - found.keys())}")
        crates |= found
    return crates


def rust_parts(work):
    crates = linked_crates(ROOT / "app" / "src-tauri" / "Cargo.toml") | extension_crates(work)
    for (name, version), p in crates.items():
        yield name, version, p["license"], f"https://crates.io/crates/{name}/{version}", license_texts(Path(p["manifest_path"]).parent)
    version = cargo("rustc", "--version").split()[1]
    page = read(Path(cargo("rustc", "--print", "sysroot").strip()) / "share" / "doc" / "rust" / "COPYRIGHT-library.html")
    page = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?s)<(style|head)\b.*?</\1>", "", page)))
    yield "Rust standard library (the Python packages contain other versions of it)", version, "MIT OR Apache-2.0", f"https://github.com/rust-lang/rust/tree/{version}", [page]


def npm_parts():
    app = ROOT / "app"
    lock = json.loads(read(app / "package-lock.json"))["packages"]
    for path in [p for p, v in lock.items() if p and not v.get("dev")] + ["node_modules/vite"]:
        p = json.loads(read(app / path / "package.json"))  # what is installed is what gets bundled
        yield p["name"], p["version"], p["license"], f"https://www.npmjs.com/package/{p['name']}/v/{p['version']}", license_texts(app / path)


def main():
    work, out = Path(sys.argv[1]), Path(sys.argv[2])
    appdir = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    how = {"replace": "Replace the library's files in the engine\\_internal folder of the installed program.",
           "engine": "local-ocr-engine.exe", "build": "scripts\\build_tauri.bat"}
    intro, parts_fixed = INTRO + WINDOWS_INTRO, COMMON + WINDOWS
    if LINUX:
        how = {"replace": "Replace the library's files in the engine/_internal folder of the installed program (/usr/lib/LocalOCR).",
               "engine": "local-ocr-engine", "build": "scripts/build_tauri.sh"}
        intro, parts_fixed = INTRO + (APPIMAGE_INTRO if appdir else ""), COMMON + LINUX_ONLY + (APPIMAGE if appdir else [])
    groups = [
        ("Python and its packages (engine folder)", [*python_parts(work), *versioned_parts()]),
        ("Libraries inside those packages and the installer", [(n, "", lic, src, fixed(t)) for n, lic, src, t in parts_fixed]),
        ("Rust crates (window and Python packages)", list(rust_parts(work))),
        ("npm packages (window)", list(npm_parts())),
    ]
    if LINUX:
        names = engine_system_packages(work) | (appdir_system_packages(appdir) if appdir else set())
        if gpl := sorted(n for n in names if n.startswith(KEPT_OUT)):
            die(f"GPL libraries that should not be in the package: {gpl}")
        groups.append(("System packages", list(system_packages(names))))
    numbers, lines, missing = {}, [], []
    for title, parts in groups:
        lines += ["", f"== {title}: {len(parts)}", ""]
        for name, version, lic, source, texts in sorted(parts, key=lambda p: p[0].lower()):
            texts = [t for t in texts if t.strip()] or fixed(NO_FILE.get(name, []))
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
    body = [intro.format(**how), count, *lines]
    for text, n in numbers.items():
        body += ["", "=" * 100, f"[{n}]", "=" * 100, "", text]
    out.write_text("\n".join(body) + "\n", encoding="utf-8")
    print(f"{out}: {count}")


if __name__ == "__main__":
    main()
