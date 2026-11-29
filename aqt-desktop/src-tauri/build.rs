fn main() {
    // The page may call only these app commands, and only as the capabilities in capabilities/ allow.
    let manifest = tauri_build::AppManifest::new().commands(&[
        "core_session",
        "core_request",
        "save_file",
        "desktop_settings",
        "show_notifications",
        "window_state",
        "set_window_mode",
        "set_keep_on_top",
        "hide_window",
        "pick_folder",
        "machines",
        "updates",
    ]);
    println!("cargo:rerun-if-changed=icons/tray"); // built into the app by src/tray_icons.rs
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest)).expect("tauri-build failed");
}
