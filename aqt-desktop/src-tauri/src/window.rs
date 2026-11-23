//! The main window's two layouts and the state shared by its page and tray menu.

use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{
    AppHandle, Emitter, LogicalSize, Manager, Monitor, PhysicalPosition, PhysicalRect, WebviewWindow,
    WebviewWindowBuilder, Wry,
};

use crate::desktop;

const SETTLE: Duration = Duration::from_millis(350);
const MARGIN: u32 = 16;
const MINIMUM_SIZE: LogicalSize<u32> = LogicalSize::new(360, 480);

#[derive(Clone, Copy, Default, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum WindowMode {
    #[default]
    Slim,
    Wide,
}

impl WindowMode {
    fn default_size(self) -> LogicalSize<u32> {
        match self {
            Self::Slim => LogicalSize::new(420, 680),
            Self::Wide => LogicalSize::new(960, 720),
        }
    }

    pub fn other(self) -> Self {
        match self {
            Self::Slim => Self::Wide,
            Self::Wide => Self::Slim,
        }
    }
}

#[derive(Clone, Copy, Default, Deserialize, PartialEq, Serialize)]
struct Geometry {
    size: Option<LogicalSize<u32>>,
    position: Option<PhysicalPosition<i32>>,
}

#[derive(Clone, Copy, Default, Deserialize, PartialEq, Serialize)]
#[serde(default)]
struct Preferences {
    mode: WindowMode,
    on_top: bool,
    slim: Geometry,
    wide: Geometry,
}

impl Preferences {
    fn geometry(&mut self) -> &mut Geometry {
        match self.mode {
            WindowMode::Slim => &mut self.slim,
            WindowMode::Wide => &mut self.wide,
        }
    }

    fn save(&self, app: &AppHandle) -> Result<(), String> {
        desktop::save(app, "window", serde_json::json!(self))
    }
}

struct Model {
    data: Mutex<Layout>,
    wayland: bool,
    geometry_revision: AtomicU64,
}

struct Layout {
    preferences: Preferences,
    mode_applied: Option<Instant>,
}

#[derive(Clone, Copy, Serialize)]
pub struct WindowState {
    pub mode: WindowMode,
    pub on_top: bool,
    pub can_on_top: bool,
    pub has_tray: bool,
}

#[cfg(target_os = "linux")]
fn is_wayland() -> bool {
    use gtk::gdk::prelude::DisplayExtManual;
    gtk::gdk::Display::default().is_some_and(|display| display.backend().is_wayland())
}

#[cfg(not(target_os = "linux"))]
fn is_wayland() -> bool {
    false
}

fn contains(area: &PhysicalRect<i32, u32>, position: PhysicalPosition<i32>) -> bool {
    let x = i64::from(position.x) - i64::from(area.position.x);
    let y = i64::from(position.y) - i64::from(area.position.y);
    (0..i64::from(area.size.width)).contains(&x) && (0..i64::from(area.size.height)).contains(&y)
}

/// An absent monitor resets both saved coordinates and size. On Wayland only the size is used.
fn layout(
    app: &AppHandle,
    preferences: &mut Preferences,
    wayland: bool,
) -> (LogicalSize<u32>, Option<Monitor>) {
    let mode = preferences.mode;
    let geometry = preferences.geometry();
    let monitor = if wayland {
        None
    } else {
        let saved_monitor = geometry.position.and_then(|position| {
            let monitors = app.available_monitors().ok()?;
            let monitor = monitors.into_iter().find(|m| contains(m.work_area(), position));
            if monitor.is_none() {
                *geometry = Geometry::default();
            }
            monitor
        });
        saved_monitor.or_else(|| app.primary_monitor().ok().flatten())
    };
    let size = geometry.size.unwrap_or_else(|| mode.default_size());
    (LogicalSize::new(size.width.max(MINIMUM_SIZE.width), size.height.max(MINIMUM_SIZE.height)), monitor)
}

fn place(
    window: &WebviewWindow,
    position: Option<PhysicalPosition<i32>>,
    size: LogicalSize<u32>,
    monitor: Option<Monitor>,
) -> tauri::Result<()> {
    let Some(monitor) = monitor else { return Ok(()) };
    let position = position.unwrap_or_else(|| {
        let area = monitor.work_area();
        let scale = monitor.scale_factor();
        let margin = (f64::from(MARGIN) * scale).round() as u32;
        let frame = window.outer_size().ok().zip(window.inner_size().ok())
            .map_or(0, |(outer, inner)| outer.width.saturating_sub(inner.width));
        let width = size.to_physical::<u32>(scale).width.saturating_add(frame);
        let from_left = area.size.width.saturating_sub(width.saturating_add(margin)).max(margin);
        PhysicalPosition::new(area.position.x + from_left as i32, area.position.y + margin as i32)
    });
    // Cocoa converts physical positions using the current window's scale. Use the destination's scale.
    #[cfg(target_os = "macos")]
    let position = position.to_logical::<f64>(monitor.scale_factor());
    window.set_position(position)
}

pub fn build(
    app: &AppHandle,
    builder: WebviewWindowBuilder<'_, Wry, AppHandle>,
    hidden: bool,
) -> tauri::Result<WebviewWindow> {
    let mut preferences: Preferences = desktop::settings(app).get("window")
        .and_then(|value| serde_json::from_value(value.clone()).ok())
        .unwrap_or_default();
    let wayland = is_wayland();
    let saved = preferences;
    let (size, monitor) = layout(app, &mut preferences, wayland);
    let position = preferences.geometry().position;
    if preferences != saved {
        if let Err(error) = preferences.save(app) {
            eprintln!("[aqt desktop] could not reset window placement: {error}");
        }
    }
    app.manage(Model {
        data: Mutex::new(Layout { preferences, mode_applied: Some(Instant::now()) }),
        wayland,
        geometry_revision: AtomicU64::new(0),
    });
    let window = builder.title("AQT")
        .inner_size(size.width.into(), size.height.into())
        .min_inner_size(MINIMUM_SIZE.width.into(), MINIMUM_SIZE.height.into())
        .always_on_top(!wayland && preferences.on_top)
        .visible(false)
        .focused(!hidden)
        .build()?;
    if let Err(error) = place(&window, position, size, monitor) {
        eprintln!("[aqt desktop] could not place the window: {error}");
    }
    Ok(window)
}

fn remember(window: &WebviewWindow, model: &Model, layout: &Layout, preferences: &mut Preferences) {
    // A layout change takes effect asynchronously on some desktops. Leave its saved geometry alone
    // until the new size and position have settled. Fullscreen and maximized sizes aren't layouts.
    if layout.mode_applied.is_none_or(|time| time.elapsed() < SETTLE)
        || !window.is_visible().unwrap_or(false)
        || window.is_minimized().unwrap_or(true)
        || window.is_maximized().unwrap_or(true)
        || window.is_fullscreen().unwrap_or(true)
    {
        return;
    }
    let geometry = preferences.geometry();
    if let Ok((size, scale)) = window.inner_size().and_then(|size| window.scale_factor().map(|scale| (size, scale))) {
        geometry.size = Some(size.to_logical(scale));
    }
    if !model.wayland {
        geometry.position = window.outer_position().ok().or(geometry.position);
    }
}

pub fn save_geometry(window: &WebviewWindow) {
    let model = window.state::<Model>();
    let mut layout = model.data.lock().unwrap();
    let mut preferences = layout.preferences;
    remember(window, &model, &layout, &mut preferences);
    if preferences != layout.preferences {
        match preferences.save(window.app_handle()) {
            Ok(()) => layout.preferences = preferences,
            Err(error) => eprintln!("[aqt desktop] could not remember window placement: {error}"),
        }
    }
}

pub fn geometry_changed(window: WebviewWindow) {
    let model = window.state::<Model>();
    let revision = model.geometry_revision.fetch_add(1, Ordering::Relaxed) + 1;
    let app = window.app_handle().clone();
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(SETTLE).await;
        if app.state::<Model>().geometry_revision.load(Ordering::Relaxed) == revision {
            let _ = app.run_on_main_thread(move || {
                if window.state::<Model>().geometry_revision.load(Ordering::Relaxed) == revision {
                    save_geometry(&window);
                }
            });
        }
    });
}

#[tauri::command]
pub fn window_state(app: AppHandle) -> WindowState {
    let model = app.state::<Model>();
    let preferences = model.data.lock().unwrap().preferences;
    WindowState {
        mode: preferences.mode,
        on_top: !model.wayland && preferences.on_top,
        can_on_top: !model.wayland,
        has_tray: desktop::has_tray(),
    }
}

pub fn publish(app: &AppHandle) {
    let state = window_state(app.clone());
    desktop::update_window_menu(app, state);
    let _ = app.emit("window-state", state);
}

fn apply_layout(
    window: &WebviewWindow,
    position: Option<PhysicalPosition<i32>>,
    size: LogicalSize<u32>,
    monitor: Option<Monitor>,
) -> tauri::Result<()> {
    if window.is_maximized()? {
        window.unmaximize()?;
    }
    place(window, position, size, monitor)?;
    window.set_size(size)
}

/// A tray selection can change the mode while the window is unmapped. Apply it once the window is shown.
pub fn finish_mode_switch(window: &WebviewWindow) {
    let app = window.app_handle();
    let model = app.state::<Model>();
    let Ok(mut current) = model.data.try_lock() else { return };
    if current.mode_applied.is_some() {
        return;
    }
    let mut preferences = current.preferences;
    let (size, monitor) = layout(app, &mut preferences, model.wayland);
    if let Err(error) = apply_layout(window, preferences.geometry().position, size, monitor) {
        eprintln!("[aqt desktop] could not apply the window mode: {error}");
        return;
    }
    if preferences != current.preferences {
        if let Err(error) = preferences.save(app) {
            eprintln!("[aqt desktop] could not reset window placement: {error}");
        }
    }
    *current = Layout { preferences, mode_applied: Some(Instant::now()) };
}

#[tauri::command]
pub fn set_window_mode(window: WebviewWindow, mode: WindowMode) -> Result<(), String> {
    let app = window.app_handle();
    let model = app.state::<Model>();
    let mut current = model.data.lock().unwrap();
    if current.preferences.mode == mode {
        return Ok(());
    }
    let mut preferences = current.preferences;
    remember(&window, &model, &current, &mut preferences);
    preferences.mode = mode;
    let (size, monitor) = layout(app, &mut preferences, model.wayland);
    preferences.save(app)?;
    let visible = window.is_visible().unwrap_or(false) && !window.is_minimized().unwrap_or(false);
    if visible {
        if let Err(error) = apply_layout(&window, preferences.geometry().position, size, monitor) {
            let _ = current.preferences.save(app);
            return Err(error.to_string());
        }
    }
    *current = Layout { preferences, mode_applied: visible.then(Instant::now) };
    drop(current);
    publish(app);
    Ok(())
}

/// The page's Hide: to the tray, or minimised where there is none.
#[tauri::command]
pub fn hide_window(window: WebviewWindow) {
    desktop::hide_or_minimize(&window);
}

#[tauri::command]
pub fn set_keep_on_top(window: WebviewWindow, on: bool) -> Result<(), String> {
    let app = window.app_handle();
    let model = app.state::<Model>();
    if model.wayland {
        return if on { Err("Keep on top is unavailable on Wayland.".into()) } else { Ok(()) };
    }
    let mut current = model.data.lock().unwrap();
    if current.preferences.on_top == on {
        return Ok(());
    }
    let mut preferences = current.preferences;
    preferences.on_top = on;
    preferences.save(app)?;
    if let Err(error) = window.set_always_on_top(on) {
        let _ = current.preferences.save(app);
        return Err(error.to_string());
    }
    current.preferences = preferences;
    drop(current);
    publish(app);
    Ok(())
}
