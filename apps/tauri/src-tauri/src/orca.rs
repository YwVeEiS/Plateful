// Download Snapmaker Orca for local mode when needed: the app normally doesn't bundle Orca (saves
// about 480 MB) but downloads it from GitHub the first time local mode starts, checks the SHA-256 checksum
// and stores it in the app data folder (orca/<version>/). On the Mac only the part for the own
// processor is kept (ditto --arch). An app with Orca built in (build-mac.sh with ORCA_BUNDLE=1) uses
// that one, then nothing needs to be downloaded.
//
// Downloaded with the system's curl (macOS, Windows 10+, Linux) so the app needs no HTTPS library of its own.

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Mutex;
use std::time::Duration;

use tauri::Manager;

pub const VERSION: &str = "2.4.2";

struct Asset {
    url: &'static str,
    sha256: &'static str,
    size: u64,
}

#[cfg(target_os = "macos")]
const ASSET: Option<Asset> = Some(Asset {
    url: "https://github.com/Snapmaker/OrcaSlicer/releases/download/v2.4.2/Snapmaker_Orca_Mac_universal_V2.4.2.dmg",
    sha256: "4fcac3352090892a7f7c497483843dd60675bfdd9d51a04371ece1ef60d79549",
    size: 263_742_550,
});
#[cfg(windows)]
const ASSET: Option<Asset> = Some(Asset {
    url: "https://github.com/Snapmaker/OrcaSlicer/releases/download/v2.4.2/Snapmaker_Orca_Windows_V2.4.2_portable.zip",
    sha256: "a688de4c12daa38c53f3d9715853c5a4cf9b686db93a984fc877855f895cfe25",
    size: 167_957_066,
});
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const ASSET: Option<Asset> = Some(Asset {
    url: "https://github.com/Snapmaker/OrcaSlicer/releases/download/v2.4.2/Snapmaker_Orca_Linux_ubuntu_2404_V2.4.2.AppImage",
    sha256: "aa0a0fd603f8070911edd6346dafc388daf75e1d3fe08cff8f8c910e36f07b58",
    size: 137_746_936,
});
#[cfg(not(any(target_os = "macos", windows, all(target_os = "linux", target_arch = "x86_64"))))]
const ASSET: Option<Asset> = None;

#[derive(Clone, Default, serde::Serialize)]
pub struct Progress {
    /// idle | download | verify | install | done | error
    state: String,
    done: u64,
    total: u64,
    error: String,
}

static PROGRESS: Mutex<Option<Progress>> = Mutex::new(None);

fn set(p: Progress) {
    if let Ok(mut g) = PROGRESS.lock() {
        *g = Some(p);
    }
}

fn state(s: &str, done: u64, total: u64) {
    set(Progress { state: s.into(), done, total, error: String::new() });
}

/// Orca program and profile folder below an Orca folder (built in: local/orca, downloaded: orca/<version>)
pub fn paths(o: &Path) -> (PathBuf, PathBuf) {
    if cfg!(target_os = "macos") {
        let app = o.join("Snapmaker Orca.app").join("Contents");
        (app.join("MacOS").join("Snapmaker_Orca"), app.join("Resources").join("profiles"))
    } else if cfg!(windows) {
        // the portable ZIP has snapmaker-orca.exe (2.4.1 and 2.4.2), not OrcaSlicer's orca-slicer.exe
        (o.join("snapmaker-orca.exe"), o.join("resources").join("profiles"))
    } else {
        (o.join("squashfs-root").join("AppRun"), o.join("squashfs-root").join("resources").join("profiles"))
    }
}

fn bundled<R: tauri::Runtime>(app: &tauri::AppHandle<R>) -> Option<PathBuf> {
    let dir = app.path().resource_dir().ok()?.join("local").join("orca");
    paths(&dir).0.is_file().then_some(dir)
}

fn installed_dir<R: tauri::Runtime>(app: &tauri::AppHandle<R>) -> Option<PathBuf> {
    app.path().app_data_dir().ok().map(|d| d.join("orca").join(VERSION))
}

/// Marker written only after setup has fully finished (half or broken states count as missing)
const MARK: &str = ".plateful-ok";

/// Folder with a usable Orca: built in or downloaded
pub fn find<R: tauri::Runtime>(app: &tauri::AppHandle<R>) -> Option<PathBuf> {
    bundled(app).or_else(|| installed_dir(app).filter(|d| paths(d).0.is_file() && d.join(MARK).is_file()))
}

#[derive(serde::Serialize)]
pub struct Status {
    installed: bool,
    can_download: bool,
    size: u64,
    version: &'static str,
    progress: Option<Progress>,
}

#[tauri::command]
pub fn orca_status<R: tauri::Runtime>(app: tauri::AppHandle<R>) -> Status {
    Status {
        installed: find(&app).is_some(),
        can_download: ASSET.is_some(),
        size: ASSET.as_ref().map_or(0, |a| a.size),
        version: VERSION,
        progress: PROGRESS.lock().ok().and_then(|g| g.clone()),
    }
}

/// Start the download in the background; orca_status reports the progress
#[tauri::command]
pub fn orca_install<R: tauri::Runtime>(app: tauri::AppHandle<R>) -> Result<(), String> {
    if let Ok(g) = PROGRESS.lock() {
        if let Some(p) = g.as_ref() {
            if matches!(p.state.as_str(), "download" | "verify" | "install") {
                return Ok(());
            }
        }
    }
    let asset = ASSET.as_ref().ok_or("not_supported")?;
    let dest = installed_dir(&app).ok_or("no_data_dir")?;
    state("download", 0, asset.size);
    std::thread::spawn(move || {
        if let Err(e) = install(asset, &dest) {
            set(Progress { state: "error".into(), done: 0, total: 0, error: e });
        }
    });
    Ok(())
}

fn install(asset: &Asset, dest: &Path) -> Result<(), String> {
    let root = dest.parent().ok_or("path")?.to_path_buf();
    let tmp = root.join("tmp");
    let _ = std::fs::remove_dir_all(&tmp);
    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
    let file = tmp.join(asset.url.rsplit('/').next().unwrap_or("orca"));

    // Download: curl in the background, progress from the file size
    let mut child = Command::new(if cfg!(windows) { "curl.exe" } else { "curl" })
        .args(["-fsSL", "--retry", "3", "--connect-timeout", "20", "-o"])
        .arg(&file)
        .arg(asset.url)
        .spawn()
        .map_err(|e| format!("curl: {e}"))?;
    loop {
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            if !status.success() {
                return Err(format!("download ({status})"));
            }
            break;
        }
        let done = std::fs::metadata(&file).map(|m| m.len()).unwrap_or(0);
        state("download", done, asset.size.max(done));
        std::thread::sleep(Duration::from_millis(300));
    }

    state("verify", 0, 0);
    let sum = sha256(&file)?;
    if !sum.eq_ignore_ascii_case(asset.sha256) {
        let _ = std::fs::remove_dir_all(&tmp);
        return Err("checksum".into());
    }

    state("install", 0, 0);
    let stage = tmp.join("stage");
    std::fs::create_dir_all(&stage).map_err(|e| e.to_string())?;
    unpack(&file, &tmp, &stage)?;
    if !paths(&stage).0.is_file() {
        return Err("unpack".into());
    }
    // replace older versions and a half-finished state
    if let Ok(list) = std::fs::read_dir(&root) {
        for e in list.flatten() {
            let n = e.file_name();
            if n != "tmp" {
                let _ = std::fs::remove_dir_all(e.path());
            }
        }
    }
    std::fs::write(stage.join(MARK), VERSION).map_err(|e| e.to_string())?;
    std::fs::rename(&stage, dest).map_err(|e| e.to_string())?;
    let _ = std::fs::remove_dir_all(&tmp);
    state("done", 0, 0);
    Ok(())
}

fn run(cmd: &mut Command) -> Result<String, String> {
    let out = cmd.output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().chars().take(300).collect());
    }
    Ok(String::from_utf8_lossy(&out.stdout).into_owned())
}

fn sha256(file: &Path) -> Result<String, String> {
    let out = if cfg!(windows) {
        run(Command::new("certutil").arg("-hashfile").arg(file).arg("SHA256"))?
            .lines()
            .nth(1)
            .unwrap_or("")
            .replace(' ', "")
    } else if cfg!(target_os = "macos") {
        run(Command::new("/usr/bin/shasum").args(["-a", "256"]).arg(file))?
    } else {
        run(Command::new("sha256sum").arg(file))?
    };
    Ok(out.split_whitespace().next().unwrap_or("").to_string())
}

#[cfg(target_os = "macos")]
fn unpack(file: &Path, tmp: &Path, stage: &Path) -> Result<(), String> {
    let mnt = tmp.join("mnt");
    std::fs::create_dir_all(&mnt).map_err(|e| e.to_string())?;
    run(Command::new("/usr/bin/hdiutil")
        .args(["attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint"])
        .arg(&mnt)
        .arg(file))?;
    let result = (|| {
        let app = std::fs::read_dir(&mnt)
            .map_err(|e| e.to_string())?
            .flatten()
            .map(|e| e.path())
            .find(|p| p.extension().is_some_and(|x| x == "app"))
            .ok_or("no_app")?;
        // only the own processor (saves a good 130 MB). Snapmaker's signature no longer fits after that, and macOS
        // kills Orca ("damaged", exit -9); so re-sign ad hoc and verify.
        let arch = if cfg!(target_arch = "aarch64") { "arm64" } else { "x86_64" };
        let out = stage.join("Snapmaker Orca.app");
        run(Command::new("/usr/bin/ditto").args(["--arch", arch]).arg(&app).arg(&out))?;
        run(Command::new("/bin/chmod").args(["-R", "u+w"]).arg(&out))?;
        run(Command::new("/usr/bin/codesign").args(["--force", "--deep", "--sign", "-"]).arg(&out))?;
        run(Command::new("/usr/bin/codesign").args(["--verify", "--deep"]).arg(&out))?;
        Ok(())
    })();
    let _ = run(Command::new("/usr/bin/hdiutil").args(["detach", "-force"]).arg(&mnt));
    result
}

#[cfg(windows)]
fn unpack(file: &Path, _tmp: &Path, stage: &Path) -> Result<(), String> {
    // tar.exe (Windows 10+) also unpacks ZIP; if everything is in one subfolder, that becomes the Orca folder
    run(Command::new("tar").arg("-xf").arg(file).arg("-C").arg(stage))?;
    if !paths(stage).0.is_file() {
        if let Some(sub) = std::fs::read_dir(stage).ok().and_then(|l| l.flatten().map(|e| e.path()).find(|p| p.is_dir())) {
            for e in std::fs::read_dir(&sub).map_err(|e| e.to_string())?.flatten() {
                std::fs::rename(e.path(), stage.join(e.file_name())).map_err(|e| e.to_string())?;
            }
        }
    }
    Ok(())
}

#[cfg(target_os = "linux")]
fn unpack(file: &Path, _tmp: &Path, stage: &Path) -> Result<(), String> {
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(file, std::fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
    run(Command::new(file).arg("--appimage-extract").current_dir(stage))?;
    Ok(())
}

#[cfg(not(any(target_os = "macos", windows, target_os = "linux")))]
fn unpack(_file: &Path, _tmp: &Path, _stage: &Path) -> Result<(), String> {
    Err("not_supported".into())
}
