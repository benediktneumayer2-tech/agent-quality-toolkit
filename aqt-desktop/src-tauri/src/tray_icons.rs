//! The tray icon's states, each with its own shape and never colour alone, and their pictures, built in at compile
//! time from `icons/tray/` (masters in `icons-src/tray/`, regenerated with `npm run icons`): a colour PNG at 2×
//! (32 px) on Linux and Windows, a black template (36 px, drawn at 18 pt) that macOS tints to the menu bar.
//! Use `TrayIconBuilder::icon(state.icon())` with `.icon_as_template(TEMPLATE)`, or `TrayIcon::set_icon`.
#![allow(dead_code)] // the tray still shows the app icon; switching between these states comes with the notification work

use tauri::image::Image;

/// The tray's state, highest priority first: the first that applies is shown.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrayState {
    /// Recording paused over 90 s, or the log does not verify: the key shows `!` instead of the tick.
    Fault,
    /// Cases wait in lane Now: the lit LED breaks out of the corner (the count goes in the tray title).
    NeedsYou,
    /// Notifications are paused: pause bars in the LED's corner.
    Paused,
    /// Unseen items in lane Later: a hollow LED.
    Later,
    /// Recording runs and nothing is open: the LED unlit.
    Quiet,
    /// The selected machine cannot be reached: the empty key, slashed.
    Unreachable,
    /// AQT runs read-only: the sign-off tick struck through.
    ReadOnly,
}

/// macOS draws template images in the menu bar's own colour; elsewhere the icon keeps its colours.
pub const TEMPLATE: bool = cfg!(target_os = "macos");

impl TrayState {
    pub const ALL: [TrayState; 7] = [
        TrayState::Fault,
        TrayState::NeedsYou,
        TrayState::Paused,
        TrayState::Later,
        TrayState::Quiet,
        TrayState::Unreachable,
        TrayState::ReadOnly,
    ];

    #[cfg(not(target_os = "macos"))]
    pub fn icon(self) -> Image<'static> {
        match self {
            TrayState::Fault => tauri::include_image!("icons/tray/fault@2x.png"),
            TrayState::NeedsYou => tauri::include_image!("icons/tray/needs-you@2x.png"),
            TrayState::Paused => tauri::include_image!("icons/tray/paused@2x.png"),
            TrayState::Later => tauri::include_image!("icons/tray/later@2x.png"),
            TrayState::Quiet => tauri::include_image!("icons/tray/quiet@2x.png"),
            TrayState::Unreachable => tauri::include_image!("icons/tray/unreachable@2x.png"),
            TrayState::ReadOnly => tauri::include_image!("icons/tray/read-only@2x.png"),
        }
    }

    #[cfg(target_os = "macos")]
    pub fn icon(self) -> Image<'static> {
        match self {
            TrayState::Fault => tauri::include_image!("icons/tray/fault-template@2x.png"),
            TrayState::NeedsYou => tauri::include_image!("icons/tray/needs-you-template@2x.png"),
            TrayState::Paused => tauri::include_image!("icons/tray/paused-template@2x.png"),
            TrayState::Later => tauri::include_image!("icons/tray/later-template@2x.png"),
            TrayState::Quiet => tauri::include_image!("icons/tray/quiet-template@2x.png"),
            TrayState::Unreachable => tauri::include_image!("icons/tray/unreachable-template@2x.png"),
            TrayState::ReadOnly => tauri::include_image!("icons/tray/read-only-template@2x.png"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_state_has_its_own_picture() {
        let side = if TEMPLATE { 36 } else { 32 };
        let icons: Vec<_> = TrayState::ALL.iter().map(|state| state.icon()).collect();
        for (state, icon) in TrayState::ALL.iter().zip(&icons) {
            assert_eq!((icon.width(), icon.height()), (side, side), "{state:?}");
            assert_eq!(icon.rgba().len(), (side * side * 4) as usize, "{state:?}");
        }
        for (i, a) in icons.iter().enumerate() {
            for (j, b) in icons.iter().enumerate().skip(i + 1) {
                assert_ne!(a.rgba(), b.rgba(), "{:?} and {:?} look the same", TrayState::ALL[i], TrayState::ALL[j]);
            }
        }
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn templates_are_black() {
        for state in TrayState::ALL {
            let icon = state.icon();
            assert!(icon.rgba().chunks(4).all(|p| p[3] == 0 || p[..3] == [0, 0, 0]), "{state:?}");
        }
    }
}
