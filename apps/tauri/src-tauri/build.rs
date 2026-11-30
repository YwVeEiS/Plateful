fn main() {
    // Eigene Befehle mit Berechtigungen (allow-…): die Startseite darf alle, die WebApp vom Server nur device_slice
    // (capabilities/default.json bzw. device.json)
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(tauri_build::AppManifest::new().commands(&[
        "local_available",
        "local_start",
        "orca_status",
        "orca_install",
        "device_slice",
    ])))
    .expect("tauri build");
}
