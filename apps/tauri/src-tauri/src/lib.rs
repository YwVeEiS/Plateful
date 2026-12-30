// Plateful app: a thin shell around the Plateful web app on your own server.
// On first start the start page (src/index.html) asks for the server address, after that
// the app opens the server directly. On desktop, "Change server …" (Mac: Plateful menu, otherwise Server menu) goes back to the address,
// in the web app itself "More → About Plateful → Change server".
//
// macOS: the app registers for the slicer buttons of MakerWorld, Printables and Snapmaker Space (bambustudioopen://,
// prusaslicer://, orcaslicer://, snapmaker-orca://, see Info.plist). Such a link goes to the start page (?open=…),
// which passes it on to "Open from link" in the web app. Whether the buttons open Plateful or the installed
// slicer is set by the menu item "Plateful → Slicer Buttons Open Plateful".

#[cfg(desktop)]
mod local;
#[cfg(desktop)]
mod orca;

/// Address of the built-in start page per platform
#[cfg(desktop)]
fn start_page(query: &str) -> Option<tauri::Url> {
    let base = if cfg!(windows) { "http://tauri.localhost" } else { "tauri://localhost" };
    tauri::Url::parse(&format!("{base}/index.html?{query}")).ok()
}

#[cfg(desktop)]
fn setup_menu(app: &tauri::App) -> tauri::Result<()> {
    use tauri::Manager;

    #[cfg(target_os = "macos")]
    let links = mac_menu(app)?;
    #[cfg(not(target_os = "macos"))]
    {
        use tauri::menu::{Menu, MenuItem, Submenu};
        let handle = app.handle();
        let menu = Menu::default(handle)?;
        let change = MenuItem::with_id(handle, "change-server", "Server …", true, Some("CmdOrCtrl+Shift+K"))?;
        menu.append(&Submenu::with_items(handle, "Server", true, &[&change])?)?;
        app.set_menu(menu)?;
    }
    app.on_menu_event(move |app, event| {
        if event.id() == "change-server" {
            if let (Some(window), Some(url)) = (app.get_webview_window("main"), start_page("change=1")) {
                let _ = window.navigate(url);
            }
        }
        #[cfg(target_os = "macos")]
        if event.id() == "slicer-links" {
            mac::set_default(!mac::is_default());
            // the check mark shows the actual state, even if macOS refuses the change
            let _ = links.set_checked(mac::is_default());
        }
    });
    Ok(())
}

/// Menu bar on the Mac, in the system language (German or English). "Change server" and the switch
/// for the slicer buttons are in the "Plateful" app menu.
#[cfg(target_os = "macos")]
fn mac_menu(app: &tauri::App) -> tauri::Result<tauri::menu::CheckMenuItem<tauri::Wry>> {
    use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem as P, Submenu};

    let de = mac::prefers_german();
    let t = |d: &'static str, e: &'static str| if de { d } else { e };
    let h = app.handle();

    let change = MenuItem::with_id(h, "change-server", t("Server wechseln …", "Change Server …"), true, Some("CmdOrCtrl+Shift+K"))?;
    let links = CheckMenuItem::with_id(
        h,
        "slicer-links",
        t("Slicer-Knöpfe öffnen Plateful", "Slicer Buttons Open Plateful"),
        true,
        mac::is_default(),
        None::<&str>,
    )?;
    let app_menu = Submenu::with_items(h, "Plateful", true, &[
        &P::about(h, Some(t("Über Plateful", "About Plateful")), None)?,
        &P::separator(h)?,
        &change,
        &links,
        &P::separator(h)?,
        &P::services(h, Some(t("Dienste", "Services")))?,
        &P::separator(h)?,
        &P::hide(h, Some(t("Plateful ausblenden", "Hide Plateful")))?,
        &P::hide_others(h, Some(t("Andere ausblenden", "Hide Others")))?,
        &P::show_all(h, Some(t("Alle einblenden", "Show All")))?,
        &P::separator(h)?,
        &P::quit(h, Some(t("Plateful beenden", "Quit Plateful")))?,
    ])?;
    let edit = Submenu::with_items(h, t("Bearbeiten", "Edit"), true, &[
        &P::undo(h, Some(t("Widerrufen", "Undo")))?,
        &P::redo(h, Some(t("Wiederholen", "Redo")))?,
        &P::separator(h)?,
        &P::cut(h, Some(t("Ausschneiden", "Cut")))?,
        &P::copy(h, Some(t("Kopieren", "Copy")))?,
        &P::paste(h, Some(t("Einsetzen", "Paste")))?,
        &P::select_all(h, Some(t("Alles auswählen", "Select All")))?,
    ])?;
    let view = Submenu::with_items(h, t("Darstellung", "View"), true, &[
        &P::fullscreen(h, Some(t("Vollbildmodus", "Enter Full Screen")))?,
    ])?;
    let window = Submenu::with_items(h, t("Fenster", "Window"), true, &[
        &P::minimize(h, Some(t("Im Dock ablegen", "Minimize")))?,
        &P::maximize(h, Some(t("Zoomen", "Zoom")))?,
        &P::separator(h)?,
        &P::close_window(h, Some(t("Fenster schließen", "Close Window")))?,
    ])?;
    let _ = window.set_as_windows_menu_for_nsapp();
    app.set_menu(Menu::with_items(h, &[&app_menu, &edit, &view, &window])?)?;
    Ok(links)
}

/// Slicer link that still has to go to the start page. On a cold start the link arrives before the window has
/// loaded its first page (which would overwrite it); then it goes on after the first load.
#[cfg(target_os = "macos")]
static PENDING: std::sync::Mutex<Option<String>> = std::sync::Mutex::new(None);
#[cfg(target_os = "macos")]
static LOADED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// Remember the slicer link and pass it on right away if the window has already loaded a page
#[cfg(target_os = "macos")]
fn open_slicer_link<R: tauri::Runtime>(app: &tauri::AppHandle<R>, link: &str) {
    use tauri::Manager;
    let scheme = link.split("://").next().unwrap_or("").to_ascii_lowercase();
    if !mac::SCHEMES.contains(&scheme.as_str()) {
        return;
    }
    if let Ok(mut p) = PENDING.lock() {
        *p = Some(link.to_string());
    }
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
        if LOADED.load(std::sync::atomic::Ordering::SeqCst) {
            deliver(&window);
        }
    }
}

/// Pass the remembered link to the start page (?open=…), which hands it on to the server
#[cfg(target_os = "macos")]
fn deliver<R: tauri::Runtime>(window: &tauri::WebviewWindow<R>) {
    let link = PENDING.lock().ok().and_then(|mut p| p.take());
    if let Some(url) = link.and_then(|l| start_page(&format!("open={}", encode(&l)))) {
        let _ = window.navigate(url);
    }
}

/// Percent-encoding for a query value
#[cfg(target_os = "macos")]
fn encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len() * 3);
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => out.push(b as char),
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

/// macOS: which app opens the slicer links (Launch Services), system language
#[cfg(target_os = "macos")]
mod mac {
    use std::ffi::{c_char, c_void, CString};

    pub const SCHEMES: [&str; 4] = ["bambustudioopen", "prusaslicer", "orcaslicer", "snapmaker-orca"];

    type CFTypeRef = *const c_void;
    const UTF8: u32 = 0x0800_0100;

    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        fn CFStringCreateWithCString(alloc: CFTypeRef, s: *const c_char, enc: u32) -> CFTypeRef;
        fn CFStringGetCString(s: CFTypeRef, buf: *mut c_char, size: isize, enc: u32) -> u8;
        fn CFArrayGetCount(a: CFTypeRef) -> isize;
        fn CFArrayGetValueAtIndex(a: CFTypeRef, i: isize) -> CFTypeRef;
        fn CFRelease(cf: CFTypeRef);
        fn CFBundleGetMainBundle() -> CFTypeRef;
        fn CFBundleGetIdentifier(bundle: CFTypeRef) -> CFTypeRef;
    }
    #[link(name = "CoreServices", kind = "framework")]
    extern "C" {
        fn LSCopyDefaultHandlerForURLScheme(scheme: CFTypeRef) -> CFTypeRef;
        fn LSCopyAllHandlersForURLScheme(scheme: CFTypeRef) -> CFTypeRef;
        fn LSSetDefaultHandlerForURLScheme(scheme: CFTypeRef, bundle: CFTypeRef) -> i32;
    }
    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        fn CFLocaleCopyPreferredLanguages() -> CFTypeRef;
    }

    /// CF object we own (Create/Copy) and release when it goes out of scope
    struct Owned(CFTypeRef);
    impl Drop for Owned {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe { CFRelease(self.0) }
            }
        }
    }

    fn cf(s: &str) -> Owned {
        let c = CString::new(s).unwrap_or_default();
        Owned(unsafe { CFStringCreateWithCString(std::ptr::null(), c.as_ptr(), UTF8) })
    }

    fn string(s: CFTypeRef) -> Option<String> {
        if s.is_null() {
            return None;
        }
        let mut buf = [0 as c_char; 512];
        if unsafe { CFStringGetCString(s, buf.as_mut_ptr(), buf.len() as isize, UTF8) } == 0 {
            return None;
        }
        let bytes: Vec<u8> = buf.iter().take_while(|&&c| c != 0).map(|&c| c as u8).collect();
        String::from_utf8(bytes).ok()
    }

    /// Bundle id of this app (identifier in tauri.conf.json)
    fn me() -> String {
        let id = unsafe { CFBundleGetIdentifier(CFBundleGetMainBundle()) };
        string(id).unwrap_or_default()
    }

    fn handler(scheme: &str) -> Option<String> {
        let s = cf(scheme);
        let h = Owned(unsafe { LSCopyDefaultHandlerForURLScheme(s.0) });
        string(h.0)
    }

    /// Other apps for the scheme (e.g. Bambu Studio), without Plateful
    fn others(scheme: &str) -> Vec<String> {
        let s = cf(scheme);
        let arr = Owned(unsafe { LSCopyAllHandlersForURLScheme(s.0) });
        if arr.0.is_null() {
            return vec![];
        }
        (0..unsafe { CFArrayGetCount(arr.0) })
            .filter_map(|i| string(unsafe { CFArrayGetValueAtIndex(arr.0, i) }))
            .filter(|id| !id.eq_ignore_ascii_case(&me()))
            .collect()
    }

    /// Is German the preferred system language?
    pub fn prefers_german() -> bool {
        let arr = Owned(unsafe { CFLocaleCopyPreferredLanguages() });
        if arr.0.is_null() || unsafe { CFArrayGetCount(arr.0) } == 0 {
            return false;
        }
        string(unsafe { CFArrayGetValueAtIndex(arr.0, 0) }).is_some_and(|l| l.to_ascii_lowercase().starts_with("de"))
    }

    /// Do the MakerWorld buttons (bambustudioopen://) open Plateful?
    pub fn is_default() -> bool {
        handler(SCHEMES[0]).is_some_and(|h| h.eq_ignore_ascii_case(&me()))
    }

    /// Make Plateful the handler for all slicer links or give them back to the installed slicer
    pub fn set_default(mine: bool) {
        for scheme in SCHEMES {
            let target = if mine { Some(me()) } else { others(scheme).into_iter().next() };
            if let Some(id) = target {
                let (s, b) = (cf(scheme), cf(&id));
                unsafe { LSSetDefaultHandlerForURLScheme(s.0, b.0) };
            }
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = tauri::Builder::default();
    #[cfg(desktop)]
    let builder = builder.invoke_handler(tauri::generate_handler![
        local::local_available,
        local::local_start,
        local::device_slice,
        orca::orca_status,
        orca::orca_install
    ]);
    let app = builder
        .on_page_load(|_webview, _payload| {
            #[cfg(target_os = "macos")]
            {
                use tauri::webview::PageLoadEvent;
                use tauri::Manager;
                // As soon as loading starts: otherwise the start page jumps straight on to the server
                if let Some(window) = _webview.app_handle().get_webview_window("main") {
                    deliver(&window);
                }
                if _payload.event() == PageLoadEvent::Finished {
                    LOADED.store(true, std::sync::atomic::Ordering::SeqCst);
                }
            }
        })
        .setup(|_app| {
            #[cfg(desktop)]
            setup_menu(_app)?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Plateful could not start");
    app.run(|_handle, _event| {
        #[cfg(desktop)]
        if let tauri::RunEvent::Exit = &_event {
            local::stop();
        }
        #[cfg(target_os = "macos")]
        if let tauri::RunEvent::Opened { urls } = &_event {
            if let Some(url) = urls.last() {
                open_slicer_link(_handle, url.as_str());
            }
        }
    });
}
