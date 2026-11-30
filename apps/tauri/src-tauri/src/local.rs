// Lokaler Modus: Die App bringt das Plateful-Backend (gepackt mit PyInstaller), die WebApp und Snapmaker Orca mit
// und startet das Backend selbst, nur auf 127.0.0.1. Daten liegen im App-Datenordner unter „local“.
// Gebaut wird das Paket mit apps/tauri/local/build-mac.sh; ohne das Paket gibt es den lokalen Modus nicht
// (local_available = false) und die Startseite zeigt nur die Server-Adresse.
//
// Aufbau im Ressourcen-Ordner der App:
//   local/server/plateful-server[.exe]   Backend (PyInstaller, onedir)
//   local/web/                           WebApp (frontend/dist)
//   local/orca/                          nur mit ORCA_BUNDLE=1, sonst lädt die App Orca bei Bedarf (orca.rs)

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::Manager;

/// Fester Port, damit Einstellungen der WebApp (localStorage je Adresse) erhalten bleiben; belegt → freier Port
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

/// Ist der lokale Modus in dieser App enthalten?
#[tauri::command]
pub fn local_available<R: tauri::Runtime>(app: tauri::AppHandle<R>) -> bool {
    local_dir(&app).is_some_and(|d| server_bin(&d).is_file() && d.join("web").join("index.html").is_file())
}

/// Zufälliger Schlüssel aus dem Zufall des Systems (RandomState wird vom OS geseedet), 256 Bit als Hex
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

/// Antwortet das Backend auf /api/health?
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

/// Backend starten (oder das laufende nehmen) und warten, bis es antwortet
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
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: kein Konsolenfenster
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

/// Slicen auf dem Gerät (backend/app/engine/device.py) für die WebApp vom Server: WebKit lässt eine HTTPS-Seite
/// nicht auf http://127.0.0.1 zugreifen (gemischte Inhalte). Deshalb reicht die App das Paket selbst an ihr
/// Backend weiter. Das Backend prüft Befehl und Pfade des Pakets; den Schlüssel setzt die App, die Seite kennt ihn nicht.
// Paket und Ergebnis gehen als Base64-Text: Seiten vom Server können Tauris eigenes Protokoll (ipc://) nicht
// nutzen, Tauri weicht dann auf postMessage mit JSON aus, und Binärdaten würden zu Zahlenlisten.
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
    // Orca darf dauern; der Server wartet höchstens 15 Minuten
    let _ = s.set_read_timeout(Some(Duration::from_secs(900)));
    // HTTP/1.0: Antwort ohne chunked, Ende = Verbindungsende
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
        // Fehler des Backends ({"detail": {...}}) an die WebApp durchreichen
        Err(String::from_utf8_lossy(&rest).into_owned())
    }
}

/// Beim Beenden der App das Backend mit beenden
pub fn stop() {
    if let Ok(mut guard) = SERVER.lock() {
        if let Some(mut r) = guard.take() {
            let _ = r.child.kill();
            let _ = r.child.wait();
        }
    }
}
