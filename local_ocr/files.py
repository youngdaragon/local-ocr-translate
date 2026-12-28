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


# Linux: types of mounts whose files are on another computer; autofs may mount one when it is touched. The same list as
# in app/src-tauri/src/paths.rs.
NETWORK_FS = {
    "nfs", "nfs4", "cifs", "smb3", "smbfs", "ncpfs", "afs", "ceph", "glusterfs", "lustre", "gfs2", "ocfs2", "davfs", "autofs",
    *("fuse." + n for n in ("sshfs", "rclone", "davfs", "davfs2", "curlftpfs", "smbnetfs", "glusterfs", "ceph", "ceph-fuse",
                            "s3fs", "gcsfuse", "goofys", "gvfsd-fuse", "kio-fuse", "google-drive-ocamlfuse", "onedriver"))}


def on_network_mount(path, mountinfo="/proc/self/mountinfo"):
    """Whether the mount that holds path (absolute, without '..') is a network one. Opens nothing but the mount list."""
    mounts = []
    with open(mountinfo, encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            left, _, right = line.partition(" - ")
            own, below, _, _, at = left.split(" ")[:5]  # its number, the number of the mount it lies on, the mount point
            for code, char in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
                at = at.replace(code, char)
            mounts.append((own, below, at, right.split(" ")[0]))
    # from the root mount down, as the kernel looks a path up; the order of the list does not say which one is on top
    numbers = {m[0] for m in mounts}
    on = [m for m in mounts if m[2] == "/" and (m[1] == m[0] or m[1] not in numbers)][:1]
    network = True  # no root mount in the list: cannot tell, so refuse
    while on:
        network = on[0][3] in NETWORK_FS
        on = sorted((m for m in mounts if m[1] == on[0][0] != m[0] and (path + "/").startswith(m[2].rstrip("/") + "/")),
                    key=lambda m: len(m[2]))[:1]
    return network


def network_path_reason(path):
    """Why writing to path would leave this PC (UNC share, mapped network drive or network mount), else None."""
    if os.fspath(path).startswith("\\\\") and sys.platform != "win32":  # a share as written on Windows
        return f"네트워크 공유 경로다: {path}"
    # the written path first (no file system access), then the resolved one: a local folder link to a share
    # resolves to the share. realpath opens the path, so it only runs on paths that are already known to be local.
    for p in (os.path.abspath(path), None):
        if p is None:
            # on Linux abspath would drop "link/.." before the link is followed
            p = os.path.realpath(os.path.abspath(path) if sys.platform == "win32" else path)
        if p.upper().startswith("\\\\?\\UNC\\") or (p.startswith("\\\\") and not p.startswith("\\\\?\\")):
            return f"네트워크 공유 경로다: {path}"
        drive = os.path.splitdrive(p[4:] if p.startswith("\\\\?\\") else p)[0]
        if sys.platform == "win32" and drive:
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4:  # DRIVE_REMOTE
                return f"네트워크 드라이브다: {path}"
        if sys.platform == "linux" and on_network_mount(p):
            return f"네트워크 위치다: {path}"
    return None
