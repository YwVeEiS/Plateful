fn main() {
    // Own commands with permissions (allow-…): the start page may use all, the web app from the server only device_slice
    // (capabilities/default.json or device.json)
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(tauri_build::AppManifest::new().commands(&[
        "local_available",
        "local_start",
        "orca_status",
        "orca_install",
        "device_slice",
    ])))
    .expect("tauri build");
}
