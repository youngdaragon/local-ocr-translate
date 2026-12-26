"""Input images, output files and the rule that everything written stays on this PC."""
import csv
import os
import sys

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif")


def expand_inputs(paths):
    """Files and folders -> (image files, [(path, reason skipped)]). A folder gives the images directly inside it,
    sorted by name (sub-folders are not searched)."""
    files, skipped, seen = [], [], set()
    for p in paths:
        p = os.fspath(p)
        if os.path.isdir(p):
            try:
                names = os.listdir(p)
            except OSError as e:
                skipped.append((p, f"폴더를 읽을 수 없다 ({e.strerror or e})"))
                continue
            found = sorted((os.path.join(p, n) for n in names
                            if n.lower().endswith(IMAGE_EXTS) and os.path.isfile(os.path.join(p, n))), key=str.casefold)
            if not found:
                skipped.append((p, "폴더 바로 안에 이미지가 없다(하위 폴더는 보지 않는다)"))
            cand = found
        elif not os.path.isfile(p):
            skipped.append((p, "파일이 없다"))
            continue
        elif not p.lower().endswith(IMAGE_EXTS):
            skipped.append((p, "이미지 파일이 아니다(" + ", ".join(e[1:] for e in IMAGE_EXTS) + ")"))
            continue
        else:
            cand = [p]
        for f in cand:
            k = os.path.normcase(os.path.abspath(f))
            if k not in seen:
                seen.add(k)
                files.append(f)
    return files, skipped


def unique_path(folder, stem, ext):
    """folder/stem.ext, or stem_1.ext, stem_2.ext ... when taken. The file is created (empty) so it is reserved."""
    os.makedirs(folder, exist_ok=True)
    n = 0
    while True:
        p = os.path.join(folder, f"{stem}{'' if n == 0 else f'_{n}'}{ext}")
        try:
            with open(p, "x", encoding="utf-8"):
                return p
        except FileExistsError:
            n += 1


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def network_path_reason(path):
    """Why writing to path would leave this PC (UNC share or mapped network drive), else None."""
    # the written path first (no file system access), then the resolved one: a local folder link to a share
    # resolves to the share. realpath opens the path, so it only runs on paths that are already known to be local.
    for p in (os.path.abspath(path), None):
        if p is None:
            p = os.path.realpath(os.path.abspath(path))
        if p.upper().startswith("\\\\?\\UNC\\") or (p.startswith("\\\\") and not p.startswith("\\\\?\\")):
            return f"네트워크 공유 경로다: {path}"
        drive = os.path.splitdrive(p[4:] if p.startswith("\\\\?\\") else p)[0]
        if sys.platform == "win32" and drive:
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4:  # DRIVE_REMOTE
                return f"네트워크 드라이브다: {path}"
    return None
