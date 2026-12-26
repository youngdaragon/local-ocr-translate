//! Paths the window gets from the user: images to read, the output folder, the preview, Explorer. A path that leads to
//! another computer is refused before it is opened.

use base64::Engine as _;
use std::path::{Path, PathBuf};

pub const IMAGE_EXTS: &[&str] = &["png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif"];

#[cfg(windows)]
#[link(name = "kernel32")]
extern "system" {
    fn GetDriveTypeW(root: *const u16) -> u32;
}

fn remote_drive(p: &Path) -> bool {
    #[cfg(windows)]
    {
        use std::path::Component;
        if let Some(Component::Prefix(pre)) = p.components().next() {
            use std::path::Prefix;
            let letter = match pre.kind() {
                Prefix::Disk(l) | Prefix::VerbatimDisk(l) => l,
                _ => return false,
            };
            let root: Vec<u16> = format!("{}:\\", letter as char).encode_utf16().chain(Some(0)).collect();
            return unsafe { GetDriveTypeW(root.as_ptr()) } == 4; // DRIVE_REMOTE
        }
    }
    let _ = p;
    false
}

fn unc(p: &Path) -> bool {
    use std::path::{Component, Prefix};
    matches!(p.components().next(), Some(Component::Prefix(pre)) if matches!(pre.kind(), Prefix::UNC(..) | Prefix::VerbatimUNC(..)))
        || {
            let t = p.to_string_lossy();
            t.starts_with("//")
                || (t.starts_with("\\\\") && !t.starts_with("\\\\?\\"))
                || t.to_uppercase().starts_with("\\\\?\\UNC\\") // Rust's parser only knows the upper-case form
        }
}

/// Why touching this path would talk to another computer (UNC share, mapped network drive, or a local link that
/// resolves to one), else None. The written path is checked first without opening it, as the engine does.
pub fn network_reason(path: &str) -> Option<String> {
    let p = Path::new(path);
    if unc(p) {
        return Some(format!("네트워크 공유 경로라 쓰지 않는다: {path}"));
    }
    if remote_drive(p) {
        return Some(format!("네트워크 드라이브라 쓰지 않는다: {path}"));
    }
    if links_to_network(p, 0) {
        return Some(format!("네트워크 위치로 이어지는 경로라 쓰지 않는다: {path}"));
    }
    None
}

/// Follow symbolic links and junctions by reading where they point, from the drive root down, so a link to a share is
/// recognised without opening the share (canonicalize would open it).
fn links_to_network(p: &Path, depth: u32) -> bool {
    if unc(p) || remote_drive(p) || depth > 32 {
        return true;
    }
    let mut cur = PathBuf::new();
    let mut parts = p.components();
    while let Some(c) = parts.next() {
        let parent = cur.clone();
        cur.push(c);
        let Ok(md) = std::fs::symlink_metadata(&cur) else { continue };
        if md.file_type().is_symlink() {
            // join() keeps an absolute target as it is and resolves a relative one against the link's folder
            return match std::fs::read_link(&cur) {
                Ok(target) => links_to_network(&parent.join(target).join(parts.as_path()), depth + 1),
                Err(_) => true,
            };
        }
    }
    false
}

/// Dropped/picked paths -> image files (a folder gives the images directly inside it, sorted by name, as the engine
/// does) and the paths skipped with a reason.
pub fn expand_paths(paths: &[String]) -> (Vec<String>, Vec<(String, String)>) {
    fn is_image(p: &Path) -> bool {
        p.extension().and_then(|e| e.to_str()).map(|e| IMAGE_EXTS.contains(&e.to_lowercase().as_str())).unwrap_or(false)
    }
    let (mut files, mut skipped, mut seen) = (vec![], vec![], std::collections::HashSet::new());
    for p in paths {
        if let Some(why) = network_reason(p) {
            skipped.push((p.clone(), why));
            continue;
        }
        // full path without '.' and '..', as the engine compares them (one row per image)
        let path = &std::path::absolute(p).unwrap_or_else(|_| PathBuf::from(p));
        let cands: Vec<PathBuf> = if path.is_dir() {
            match std::fs::read_dir(path) {
                Ok(rd) => {
                    let mut v: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|q| is_image(q)).collect();
                    v.retain(|q| match network_reason(&q.to_string_lossy()) {
                        Some(why) => {
                            skipped.push((q.to_string_lossy().to_string(), why));
                            false
                        }
                        None => q.is_file(),
                    });
                    v.sort_by_key(|q| q.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default());
                    if v.is_empty() {
                        skipped.push((p.clone(), "폴더 바로 안에 이미지가 없다(하위 폴더는 보지 않는다)".into()));
                    }
                    v
                }
                Err(e) => {
                    skipped.push((p.clone(), format!("폴더를 읽을 수 없다 ({e})")));
                    continue;
                }
            }
        } else if !path.is_file() {
            skipped.push((p.clone(), "파일이 없다".into()));
            continue;
        } else if !is_image(path) {
            skipped.push((p.clone(), "이미지 파일이 아니다".into()));
            continue;
        } else {
            vec![path.to_path_buf()]
        };
        for c in cands {
            let s = c.to_string_lossy().to_string();
            if seen.insert(s.to_lowercase()) {
                files.push(s);
            }
        }
    }
    (files, skipped)
}

/// Path arguments, relative ones resolved against the folder that process was started in.
pub fn path_args(args: impl IntoIterator<Item = String>, cwd: &Path) -> Vec<String> {
    args.into_iter().skip(1).filter(|a| !a.starts_with('-')).map(|a| cwd.join(a).to_string_lossy().to_string()).collect()
}

/// Output folder as the engine will use it: a full local path (a relative one would be resolved against a
/// different working folder by the engine and by Explorer).
pub fn check_out_dir(out: &str) -> Result<(), String> {
    let out = out.trim();
    if out.is_empty() {
        return Err("결과를 저장할 폴더를 고르세요".into());
    }
    if !Path::new(out).is_absolute() {
        return Err(format!("결과 폴더는 전체 경로로 적어야 한다 (예: C:\\자료\\OCR 결과): {out}"));
    }
    match network_reason(out) {
        Some(why) => Err(format!("결과 폴더는 이 PC 안이어야 한다: {why}")),
        None => Ok(()),
    }
}

/// An image for the preview, as a data: URL (the CSP allows no file or asset URLs). TIFF, which WebView2 cannot
/// show, is converted to PNG here.
#[tauri::command]
pub fn read_image(path: String) -> Result<String, String> {
    if let Some(why) = network_reason(&path) {
        return Err(why);
    }
    let p = Path::new(&path);
    let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase();
    let mime = match ext.as_str() {
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "bmp" => "image/bmp",
        "gif" => "image/gif",
        "webp" => "image/webp",
        "tif" | "tiff" => {
            let img = image::open(p).map_err(|e| format!("TIFF 를 열 수 없다: {e}"))?;
            let mut png = std::io::Cursor::new(Vec::new());
            img.write_to(&mut png, image::ImageFormat::Png).map_err(|e| e.to_string())?;
            return Ok(format!("data:image/png;base64,{}", base64::engine::general_purpose::STANDARD.encode(png.into_inner())));
        }
        _ => return Err("이미지 파일이 아니다".into()),
    };
    let data = std::fs::read(p).map_err(|e| format!("열 수 없다: {e}"))?;
    Ok(format!("data:{mime};base64,{}", base64::engine::general_purpose::STANDARD.encode(data)))
}

/// Explorer wants the quotes around the path only: the usual quoting of the whole argument ("/select,C:\\a b.txt")
/// makes it open Documents instead.
fn select_arg(p: &Path) -> String {
    format!("/select,\"{}\"", p.display())
}

/// Show a folder (or a file inside its folder) in Explorer.
#[tauri::command]
pub fn reveal(path: String) -> Result<(), String> {
    let p = Path::new(&path);
    if !p.is_absolute() {
        return Err(format!("전체 경로가 아니다: {path}"));
    }
    if let Some(why) = network_reason(&path) {
        return Err(why);
    }
    let mut c = std::process::Command::new("explorer.exe");
    if p.is_dir() {
        c.arg(p);
    } else if p.is_file() {
        use std::os::windows::process::CommandExt;
        c.raw_arg(select_arg(p));
    } else {
        return Err(format!("없는 경로다: {path}"));
    }
    c.spawn().map(|_| ()).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    #[test]
    fn refuses_network_paths_before_touching_them() {
        for p in ["\\\\server\\share\\a.png", "\\\\?\\UNC\\server\\share\\a.png", "\\\\?\\unc\\server\\share\\a.png", "//server/share/a.png"] {
            assert!(network_reason(p).is_some(), "{p}");
        }
        let local = std::env::temp_dir().to_string_lossy().to_string();
        assert!(network_reason(&local).is_none());
        let (files, skipped) = expand_paths(&["\\\\server\\share\\폴더".to_string()]);
        assert!(files.is_empty() && skipped[0].1.contains("네트워크"));
    }

    /// Needs the right to create symbolic links (developer mode or admin); reports and returns when it is missing.
    #[test]
    fn a_link_to_a_share_is_refused_without_opening_it() {
        let d = std::env::temp_dir().join(format!("locr-link-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        // 192.0.2.1 is a documentation address: opening it would hang for seconds
        let made = std::os::windows::fs::symlink_file(r"\\192.0.2.1\share\a.png", d.join("a.png"));
        if let Err(e) = made {
            eprintln!("skipped: cannot create symbolic links here ({e})");
            let _ = std::fs::remove_dir_all(&d);
            return;
        }
        std::fs::write(d.join("b.png"), b"x").unwrap();
        let t0 = Instant::now();
        let (files, skipped) = expand_paths(&[d.to_string_lossy().to_string()]);
        assert!(t0.elapsed() < Duration::from_secs(1), "{:?}", t0.elapsed());
        assert_eq!(files.len(), 1);
        assert!(skipped.len() == 1 && skipped[0].1.contains("네트워크"));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn same_file_written_differently_is_one_row() {
        let d = std::env::temp_dir().join(format!("locr-dup-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("a.png"), b"x").unwrap();
        let base = d.to_string_lossy().to_string();
        let (files, _) = expand_paths(&[format!("{base}\\a.png"), format!("{base}\\.\\a.png"), format!("{base}\\x\\..\\a.png")]);
        assert_eq!(files, [format!("{base}\\a.png")]);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn expands_folders_like_the_engine() {
        let tmp = std::env::temp_dir().join(format!("locr-expand-{}", std::process::id()));
        let d = tmp.join("한글 폴더");
        std::fs::create_dir_all(d.join("하위")).unwrap();
        for n in ["나.PNG", "가.jpg", "메모.txt"] {
            std::fs::write(d.join(n), b"x").unwrap();
        }
        std::fs::write(d.join("하위").join("다.png"), b"x").unwrap();
        let one = d.join("가.jpg").to_string_lossy().to_string();
        let (files, skipped) = expand_paths(&[
            d.to_string_lossy().to_string(),
            one.clone(),
            d.join("메모.txt").to_string_lossy().to_string(),
            d.join("없음.png").to_string_lossy().to_string(),
            d.join("하위").join("없는 폴더").to_string_lossy().to_string(),
        ]);
        let names: Vec<String> = files.iter().map(|f| Path::new(f).file_name().unwrap().to_string_lossy().to_string()).collect();
        assert_eq!(names, ["가.jpg", "나.PNG"]); // sorted, sub-folder not searched, duplicate dropped
        assert_eq!(skipped.len(), 3);
        let _ = std::fs::remove_dir_all(&tmp);
    }

    #[test]
    fn explorer_gets_a_path_with_spaces_in_its_own_quotes() {
        assert_eq!(select_arg(Path::new("C:\\OCR 결과\\a b.txt")), "/select,\"C:\\OCR 결과\\a b.txt\"");
    }

    #[test]
    fn relative_arguments_use_the_callers_folder() {
        let a = ["app.exe", "a.png", "--flag", "D:\\b.png"].map(String::from);
        assert_eq!(path_args(a, Path::new("C:\\자료")), ["C:\\자료\\a.png", "D:\\b.png"]);
    }

    #[test]
    fn output_folder_must_be_a_full_local_path() {
        assert!(check_out_dir("").is_err());
        assert!(check_out_dir("결과").unwrap_err().contains("전체 경로"));
        assert!(check_out_dir("\\\\nas\\공유\\결과").unwrap_err().contains("네트워크"));
        assert!(check_out_dir(&std::env::temp_dir().join("결과").to_string_lossy()).is_ok());
    }

    #[test]
    fn tiff_preview_is_converted_to_png() {
        let p = std::env::temp_dir().join(format!("locr-미리보기-{}.tif", std::process::id()));
        image::RgbImage::from_pixel(4, 3, image::Rgb([200, 10, 10])).save(&p).unwrap();
        let url = read_image(p.to_string_lossy().to_string()).unwrap();
        let _ = std::fs::remove_file(&p);
        assert!(url.starts_with("data:image/png;base64,"));
        assert!(read_image("C:\\x\\a.txt".into()).is_err());
    }
}
