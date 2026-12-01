//! The desktop tray, with a window title and taskbar fallback when a Linux panel has no tray.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::TrayIconBuilder;
#[cfg(any(windows, target_os = "macos"))]
use tauri::tray::{MouseButton, MouseButtonState, TrayIconEvent};
use tauri::{AppHandle, Manager, Wry};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons};

use crate::notify::{self, Language, Pause, Target, TrayView};
use crate::tray_icons::{TrayState, TEMPLATE};
use crate::{desktop, window};

const TRAY: &str = "main";
const CASE_PREFIX: &str = "tray-case:";
const PAUSE_ID: &str = "tray-pause";
static HAS_TRAY: AtomicBool = AtomicBool::new(false);

pub fn has_tray() -> bool {
    HAS_TRAY.load(Ordering::SeqCst)
}

fn set_tray_host(app: &AppHandle, available: bool) {
    let visible = available && (app.tray_by_id(TRAY).is_some()
        || create_tray(app).map_err(|error| eprintln!("[aqt desktop] no tray: {error}")).is_ok());
    if HAS_TRAY.swap(visible, Ordering::SeqCst) != visible {
        refresh(app);
        window::publish(app);
    }
}

#[cfg(not(target_os = "linux"))]
pub fn start(app: &AppHandle) {
    set_tray_host(app, true);
}

/// The panel can start after a hidden login launch or disappear during the session.
#[cfg(target_os = "linux")]
pub fn start(app: &AppHandle) {
    use gtk::{gio, glib, prelude::*};

    const WATCHER: &str = "org.kde.StatusNotifierWatcher";
    const HOST: &str = "IsStatusNotifierHostRegistered";
    let app = app.clone();
    glib::MainContext::default().spawn_local(async move {
        let Ok(proxy) = gio::DBusProxy::for_bus_future(
            gio::BusType::Session, gio::DBusProxyFlags::DO_NOT_AUTO_START,
            None, WATCHER, "/StatusNotifierWatcher", WATCHER,
        ).await else { return };

        let handle = app.clone();
        let refresh = move |proxy: &gio::DBusProxy| {
            let (app, proxy) = (handle.clone(), proxy.clone());
            glib::MainContext::default().spawn_local(async move {
                let owner = proxy.name_owner();
                let host = if owner.is_some() {
                    // Some watchers send a host signal without updating the cached property.
                    proxy.call_future(
                        "org.freedesktop.DBus.Properties.Get", Some(&(WATCHER, HOST).to_variant()),
                        gio::DBusCallFlags::NO_AUTO_START, 1500,
                    ).await.ok().and_then(|reply| reply.get::<(glib::Variant,)>())
                        .and_then(|(value,)| value.get::<bool>()).unwrap_or(false)
                } else {
                    false
                };
                if proxy.name_owner() == owner {
                    set_tray_host(&app, host);
                }
            });
        };
        proxy.connect_g_name_owner_notify(refresh.clone());
        let properties_changed = refresh.clone();
        proxy.connect_local("g-properties-changed", false, move |args| {
            if let Ok(proxy) = args[0].get::<gio::DBusProxy>() {
                properties_changed(&proxy);
            }
            None
        });
        let host_changed = refresh.clone();
        proxy.connect_g_signal(move |proxy, _, name, _| {
            if matches!(name, "StatusNotifierHostRegistered" | "StatusNotifierHostUnregistered") {
                host_changed(proxy);
            }
        });
        refresh(&proxy);
        app.manage(proxy); // keep the signal subscriptions for the app's lifetime
    });
}

struct Items {
    menu: Menu<Wry>,
    open: MenuItem<Wry>,
    headline: MenuItem<Wry>,
    later: MenuItem<Wry>,
    on_top: CheckMenuItem<Wry>,
    #[cfg(not(target_os = "linux"))]
    pause: Submenu<Wry>,
    hour: MenuItem<Wry>,
    tomorrow: MenuItem<Wry>,
    resume: MenuItem<Wry>,
    quit: MenuItem<Wry>,
    cases: Mutex<Vec<MenuItem<Wry>>>,
    shown: Mutex<Option<TrayView>>,
}

fn create_tray(app: &AppHandle) -> tauri::Result<()> {
    let state = window::window_state(app.clone());
    let view = notify::view(app);
    let item = |id| MenuItem::with_id(app, id, "", true, None::<&str>);
    let open = item("tray-open")?;
    let headline = item("tray-headline")?;
    let later = item("tray-later")?;
    let on_top = CheckMenuItem::with_id(app, "tray-on-top", "", state.can_on_top, state.on_top, None::<&str>)?;
    let hour = item("tray-hour")?;
    let tomorrow = item("tray-tomorrow")?;
    let resume = item("tray-resume")?;
    let pause = Submenu::with_id_and_items(app, PAUSE_ID, pause_label(view.lang), true, &[&hour, &tomorrow, &resume])?;
    let quit = item("tray-quit")?;
    let separator = PredefinedMenuItem::separator(app)?;
    let quit_separator = PredefinedMenuItem::separator(app)?;
    #[cfg(target_os = "linux")]
    let menu = Menu::with_items(app, &[&open, &headline, &later, &separator, &on_top, &pause, &quit_separator, &quit])?;
    #[cfg(not(target_os = "linux"))]
    let menu = Menu::with_items(app, &[&headline, &later, &separator, &open, &on_top, &pause, &quit_separator, &quit])?;
    let builder = TrayIconBuilder::with_id(TRAY)
        .menu(&menu)
        .icon(view.state.icon())
        .icon_as_template(TEMPLATE)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| activate(app, event.id().as_ref()));
    #[cfg(any(windows, target_os = "macos"))]
    let builder = builder.on_tray_icon_event(|tray, event| {
        if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
            desktop::toggle_window(tray.app_handle());
        }
    });
    builder.build(app)?;
    app.manage(Items { menu, open, headline, later, on_top, hour, tomorrow, resume, quit,
        #[cfg(not(target_os = "linux"))]
        pause,
        cases: Mutex::new(Vec::new()), shown: Mutex::new(None) });
    refresh(app);
    Ok(())
}

fn pause_label(language: Language) -> &'static str {
    language.text("Pause notifications", "Benachrichtigungen pausieren")
}

#[cfg(target_os = "linux")]
fn changed_pause_label(current: &str, language: Language) -> Option<&'static str> {
    let label = pause_label(language);
    (current != label).then_some(label)
}

#[cfg(target_os = "linux")]
fn refresh_pause_submenu(app: &AppHandle, items: &Items, language: Language) -> tauri::Result<()> {
    let entries = items.menu.items()?;
    let Some((index, current)) = entries.iter().enumerate().find_map(|(index, item)| {
        item.as_submenu()
            .filter(|submenu| submenu.id().as_ref() == PAUSE_ID)
            .map(|submenu| (index, submenu))
    }) else {
        return Ok(());
    };
    let Some(label) = changed_pause_label(&current.text()?, language) else {
        return Ok(());
    };
    let replacement = Submenu::with_id_and_items(
        app, PAUSE_ID, label, true, &[&items.hour, &items.tomorrow, &items.resume],
    )?;
    // Ayatana's D-Bus menu keeps the old submenu label after set_text. A new GTK item exports the new label.
    items.menu.remove(current)?;
    if let Err(error) = items.menu.insert(&replacement, index) {
        let _ = items.menu.insert(current, index);
        return Err(error);
    }
    Ok(())
}

fn activate(app: &AppHandle, id: &str) {
    match id {
        "tray-open" => {
            #[cfg(target_os = "linux")]
            desktop::toggle_window(app);
            #[cfg(not(target_os = "linux"))]
            desktop::show(app);
        }
        "tray-headline" => desktop::open_view(app, "/", "tray"),
        "tray-later" => desktop::open_view(app, "/?lane=later", "tray"),
        "tray-on-top" => {
            if let Some(main) = app.get_webview_window("main") {
                let state = window::window_state(app.clone());
                if let Err(error) = window::set_keep_on_top(main, !state.on_top) {
                    update_window_menu(app, window::window_state(app.clone()));
                    eprintln!("[aqt desktop] could not change the window setting: {error}");
                }
            }
        }
        "tray-hour" => notify::pause(app, Pause::Hour),
        "tray-tomorrow" => notify::pause(app, Pause::Tomorrow),
        "tray-resume" => notify::pause(app, Pause::Resume),
        "tray-quit" => quit(app),
        _ => {
            if let Some(target) = id.strip_prefix(CASE_PREFIX).and_then(|json| serde_json::from_str::<Target>(json).ok()) {
                target.open(app, "tray");
            }
        }
    }
}

fn quit(app: &AppHandle) {
    let view = notify::view(app);
    if !view.hosted {
        app.exit(0);
        return;
    }
    let app = app.clone();
    let msg = view.lang.text(
        "Recording pauses while AQT is closed. Records wait and are filed at the next start.",
        "Die Aufzeichnung pausiert, solange AQT geschlossen ist. Einträge warten und werden beim nächsten Start aufgezeichnet.",
    );
    let quit = view.lang.text("Quit AQT", "AQT beenden");
    app.dialog().message(msg).title(quit).buttons(MessageDialogButtons::OkCancelCustom(
        quit.into(), view.lang.text("Cancel", "Abbrechen").into(),
    )).show(move |yes| {
        if yes { app.exit(0); }
    });
}

pub fn update_window_menu(app: &AppHandle, state: window::WindowState) {
    if let Some(items) = app.try_state::<Items>() {
        let _ = items.on_top.set_checked(state.on_top);
    }
}

pub fn refresh(app: &AppHandle) {
    let view = notify::view(app);
    if let Some(window) = app.get_webview_window("main") {
        let title = if !has_tray() && view.count > 0 { format!("AQT · {}", view.count) } else { "AQT".into() };
        let _ = window.set_title(&title);
    }
    if let (Some(items), Some(tray)) = (app.try_state::<Items>(), app.tray_by_id(TRAY)) {
        let mut shown = items.shown.lock().unwrap();
        if shown.as_ref().is_none_or(|old| old.state != view.state) {
            let _ = tray.set_icon(Some(view.state.icon()));
            let _ = tray.set_icon_as_template(TEMPLATE);
        }
        let _ = tray.set_title((view.count > 0).then(|| view.count.to_string()));
        let summary = headline(&view);
        let count = if view.count > 0 && view.state != TrayState::NeedsYou {
            format!(" · {}", view.count)
        } else {
            String::new()
        };
        let machine = view.machine.as_ref().map_or_else(String::new, |name| format!("{name}: "));
        let _ = tray.set_tooltip(Some(format!("{machine}{summary}{count}")));
        if shown.as_ref().is_none_or(|old| old.cases != view.cases) {
            let mut cases = items.cases.lock().unwrap();
            for item in cases.drain(..) {
                let _ = items.menu.remove(&item);
            }
            let first = if cfg!(target_os = "linux") { 2 } else { 1 };
            for (i, (title, target)) in view.cases.iter().enumerate() {
                let id = format!("{CASE_PREFIX}{}", serde_json::to_string(target).unwrap());
                if let Ok(item) = MenuItem::with_id(app, id, title, true, None::<&str>) {
                    if items.menu.insert(&item, first + i).is_ok() {
                        cases.push(item);
                    }
                }
            }
        }
        let words = |en, de| view.lang.text(en, de);
        let _ = items.open.set_text(if cfg!(target_os = "linux") {
            words("Show / hide AQT", "AQT ein- / ausblenden")
        } else {
            words("Open AQT", "AQT öffnen")
        });
        let _ = items.headline.set_text(&summary);
        let _ = items.later.set_text(words("For later ({n})", "Für später ({n})").replace("{n}", &view.later.to_string()));
        let _ = items.later.set_enabled(view.later > 0);
        let _ = items.on_top.set_text(words("Keep on top", "Im Vordergrund halten"));
        #[cfg(not(target_os = "linux"))]
        let _ = items.pause.set_text(pause_label(view.lang));
        let _ = items.hour.set_text(words("1 hour", "1 Stunde"));
        let _ = items.tomorrow.set_text(words("Until tomorrow", "Bis morgen"));
        let _ = items.resume.set_text(words("Resume notifications", "Benachrichtigungen fortsetzen"));
        let _ = items.resume.set_enabled(view.pause_until.is_some());
        #[cfg(target_os = "linux")]
        if let Err(error) = refresh_pause_submenu(app, &items, view.lang) {
            eprintln!("[aqt desktop] could not update the tray pause submenu: {error}");
        }
        let _ = items.quit.set_text(words("Quit AQT", "AQT beenden"));
        *shown = Some(view);
    }
}

fn headline(view: &TrayView) -> String {
    let words = |en, de| view.lang.text(en, de);
    match view.state {
        TrayState::Fault if view.integrity => words("The log does not verify — fix", "Protokollprüfung fehlgeschlagen – beheben").into(),
        TrayState::Fault => words("Recording is paused — fix", "Aufzeichnung pausiert – beheben").into(),
        TrayState::NeedsYou if view.count == 1 => words("1 needs you now", "1 Fall braucht dich jetzt").into(),
        TrayState::NeedsYou => words("{n} need you now", "{n} Fälle brauchen dich jetzt").replace("{n}", &view.count.to_string()),
        TrayState::Paused => words("Paused until {time}", "Pausiert bis {time}")
            .replace("{time}", &view.pause_until.unwrap().format("%H:%M").to_string()),
        TrayState::Later => words("{n} for later", "{n} für später").replace("{n}", &view.unseen_later.to_string()),
        TrayState::Quiet => words("Nothing needs you", "Nichts braucht dich").into(),
        TrayState::Unreachable => words("Machine unreachable", "Rechner nicht erreichbar").into(),
        TrayState::ReadOnly => words("Read-only", "Schreibgeschützt").into(),
    }
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;

    #[test]
    fn pause_submenu_label_changes_with_language() {
        let english = "Pause notifications";
        let german = "Benachrichtigungen pausieren";
        assert_eq!(changed_pause_label(english, Language::English), None);
        assert_eq!(changed_pause_label(english, Language::German), Some(german));
        assert_eq!(changed_pause_label(german, Language::German), None);
        assert_eq!(changed_pause_label(german, Language::English), Some(english));
    }
}
