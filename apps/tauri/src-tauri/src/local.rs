// Local mode: the app bundles the Plateful backend (packed with PyInstaller), the web app and Snapmaker Orca
// and starts the backend itself, on 127.0.0.1 only. Data lives in the app data folder under "local".
// The bundle is built with apps/tauri/local/build-mac.sh; without it there is no local mode
// (local_available = false) and the start page only shows the server address.
//
// Layout in the app's resource folder:
//   local/server/plateful-server[.exe]   Backend (PyInstaller, onedir)
//   local/web/                           WebApp (frontend/dist)
//   local/orca/                          only with ORCA_BUNDLE=1, otherwise the app downloads Orca when needed (orca.rs)

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::Manager;

/// Fixed port so the web app's settings (localStorage per address) are kept; taken → free port
const PORT: u16 = 38321;

struct Running {
    child: Child,
    port: u16,
    key: String,
}

static SERVER: Mutex<Option<Running>> = Mutex::new(None);

#[derive(serde::Serialize)]
pub struct Started {
    port: u16,
    key: String,
}

fn local_dir<R: tauri::Runtime>(app: &tauri::AppHandle<R>) -> Option<PathBuf> {
    app.path().resource_dir().ok().map(|d| d.join("local"))
}

fn server_bin(dir: &Path) -> PathBuf {
    dir.join("server").join(if cfg!(windows) { "plateful-server.exe" } else { "plateful-server" })
}

/// Is local mode included in this app?
#[tauri::command]
pub fn local_available<R: tauri::Runtime>(app: tauri::AppHandle<R>) -> bool {
    local_dir(&app).is_some_and(|d| server_bin(&d).is_file() && d.join("web").join("index.html").is_file())
}

/// Random key from the system's randomness (RandomState is seeded by the OS), 256 bits as hex
fn random_key() -> String {
    use std::collections::hash_map::RandomState;
    use std::hash::{BuildHasher, Hasher};
    let mut out = String::with_capacity(64);
    for i in 0..4u64 {
        let mut h = RandomState::new().build_hasher();
        h.write_u64(i);
        h.write_u128(Instant::now().elapsed().as_nanos());
        out.push_str(&format!("{:016x}", h.finish()));
    }
    out
}

fn free_port() -> Option<u16> {
    if TcpListener::bind(("127.0.0.1", PORT)).is_ok() {
        return Some(PORT);
    }
    TcpListener::bind(("127.0.0.1", 0)).ok()?.local_addr().ok().map(|a| a.port())
}

/// Does the backend answer on /api/health?
fn healthy(port: u16) -> bool {
    let Ok(mut s) = TcpStream::connect_timeout(&([127, 0, 0, 1], port).into(), Duration::from_millis(500)) else {
        return false;
    };
    let _ = s.set_read_timeout(Some(Duration::from_secs(2)));
    if s.write_all(b"GET /api/health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n").is_err() {
        return false;
    }
    let mut buf = String::new();
    let _ = s.read_to_string(&mut buf);
    buf.starts_with("HTTP/1.1 200") || buf.starts_with("HTTP/1.0 200")
}

/// Start the backend (or use the running one) and wait until it answers
#[tauri::command]
pub async fn local_start<R: tauri::Runtime>(app: tauri::AppHandle<R>) -> Result<Started, String> {
    tauri::async_runtime::spawn_blocking(move || start(&app)).await.map_err(|e| e.to_string())?
}

fn start<R: tauri::Runtime>(app: &tauri::AppHandle<R>) -> Result<Started, String> {
    let mut guard = SERVER.lock().map_err(|_| "lock".to_string())?;
    if let Some(r) = guard.as_mut() {
        if matches!(r.child.try_wait(), Ok(None)) && healthy(r.port) {
            return Ok(Started { port: r.port, key: r.key.clone() });
        }
        let _ = r.child.kill();
        *guard = None;
    }
    let dir = local_dir(app).ok_or("no_resources")?;
    let bin = server_bin(&dir);
    if !bin.is_file() {
        return Err("not_available".into());
    }
    let data = app.path().app_data_dir().map_err(|e| e.to_string())?.join("local");
    std::fs::create_dir_all(&data).map_err(|e| e.to_string())?;
    let log = std::fs::File::create(data.join("server.log")).map_err(|e| e.to_string())?;
    let port = free_port().ok_or("no_port")?;
    let key = random_key();
    let (orca_bin, orca_profiles) = crate::orca::paths(&crate::orca::find(app).ok_or("orca_missing")?);
    let mut cmd = Command::new(&bin);
    cmd.current_dir(&data)
        .env("DATA_DIR", &data)
        .env("STATIC_DIR", dir.join("web"))
        .env("ORCA_BIN", orca_bin)
        .env("ORCA_PROFILES", orca_profiles)
        .env("ORCA_VERSION", crate::orca::VERSION)
        .env("PLATEFUL_VERSION", env!("CARGO_PKG_VERSION"))
        .env("PLATEFUL_LOCAL_KEY", &key)
        .env("PLATEFUL_LOCAL_PORT", port.to_string())
        .env("PLATEFUL_PARENT_PID", std::process::id().to_string())
        .stdin(Stdio::null())
        .stdout(log.try_clone().map_err(|e| e.to_string())?)
        .stderr(log);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window
    }
    let mut child = cmd.spawn().map_err(|e| format!("spawn: {e}"))?;
    let deadline = Instant::now() + Duration::from_secs(90);
    loop {
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!("exited: {status}"));
        }
        if healthy(port) {
            break;
        }
        if Instant::now() > deadline {
            let _ = child.kill();
            return Err("timeout".into());
        }
        std::thread::sleep(Duration::from_millis(300));
    }
    *guard = Some(Running { child, port, key: key.clone() });
    Ok(Started { port, key })
}

/// Slicing on the device (backend/app/engine/device.py) for the web app from the server: WebKit doesn't let an HTTPS page
/// access http://127.0.0.1 (mixed content). So the app hands the package to its
/// backend itself. The backend checks the package's command and paths; the app sets the key, the page doesn't know it.
// Package and result travel as Base64 text: pages from the server can't use Tauri's own protocol (ipc://),
// Tauri then falls back to postMessage with JSON, and binary data would turn into number lists.
#[tauri::command]
pub async fn device_slice<R: tauri::Runtime>(app: tauri::AppHandle<R>, zip: String) -> Result<String, String> {
    use base64::Engine;
    let b64 = base64::engine::general_purpose::STANDARD;
    let body = b64.decode(zip.as_bytes()).map_err(|_| r#"{"code":"device_zip_invalid"}"#.to_string())?;
    drop(zip);
    let out = tauri::async_runtime::spawn_blocking(move || {
        let s = start(&app).map_err(|e| format!(r#"{{"code":"device_unreachable","detail":"{}"}}"#, e.replace('"', "'")))?;
        post_device(s.port, &s.key, &body)
    })
    .await
    .map_err(|e| e.to_string())??;
    Ok(b64.encode(out))
}

fn post_device(port: u16, key: &str, body: &[u8]) -> Result<Vec<u8>, String> {
    let fail = |e: std::io::Error| format!(r#"{{"code":"device_unreachable","detail":"{e}"}}"#);
    let mut s = TcpStream::connect(("127.0.0.1", port)).map_err(fail)?;
    // Orca may take a while; the server waits at most 15 minutes
    let _ = s.set_read_timeout(Some(Duration::from_secs(900)));
    // HTTP/1.0: answer without chunking, end = connection close
    let head = format!(
        "POST /api/device/slice HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nX-Plateful: 1\r\nX-Plateful-Local: {key}\r\n\
         Content-Type: application/zip\r\nContent-Length: {}\r\n\r\n",
        body.len()
    );
    s.write_all(head.as_bytes()).map_err(fail)?;
    s.write_all(body).map_err(fail)?;
    let mut out = Vec::new();
    s.read_to_end(&mut out).map_err(fail)?;
    let split = out.windows(4).position(|w| w == b"\r\n\r\n").ok_or_else(|| r#"{"code":"device_failed"}"#.to_string())?;
    let status_ok = out.starts_with(b"HTTP/1.1 200") || out.starts_with(b"HTTP/1.0 200");
    let rest = out.split_off(split + 4);
    if status_ok {
        Ok(rest)
    } else {
        // pass backend errors ({"detail": {...}}) on to the web app
        Err(String::from_utf8_lossy(&rest).into_owned())
    }
}

/// Stop the backend together with the app
pub fn stop() {
    if let Ok(mut guard) = SERVER.lock() {
        if let Some(mut r) = guard.take() {
            let _ = r.child.kill();
            let _ = r.child.wait();
        }
    }
}
