//! Desktop window routing, app preferences, and the installed app's command and deep links.
//! Links open a view for the person to review.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

use serde_json::{json, Value};
use tauri::{AppHandle, Manager, State, WebviewWindow};
use tauri_plugin_autostart::ManagerExt;

use crate::{core::RequestError, machines::Machines, notify, tray, window};

#[cfg(not(target_os = "macos"))]
pub const SCHEME: &str = "aqt"; // macOS: the app bundle declares the scheme
#[cfg(unix)]
pub const COMMAND_NAMES: [&str; 2] = ["aqt", "aqt-toolkit"]; // the toolkit's command and its second name
static PAGE_READY: AtomicBool = AtomicBool::new(false);
static PENDING: Mutex<Option<String>> = Mutex::new(None); // a view to open once the page has loaded

// -- views ------------------------------------------------------------------------------------------------

/// The page path of an `aqt://` link: `aqt://case/<id>` and `aqt://change/<project>/<plan>`, with the
/// character rules of the page itself (`app.js`); anything else is None.
pub fn link_path(link: &str) -> Option<String> {
    let rest = link.strip_prefix("aqt://")?;
    let rest = rest.strip_suffix('/').unwrap_or(rest);
    let (kind, rest) = rest.split_once('/')?;
    let word = |text: &str, extra: &str, max: usize| {
        (1..=max).contains(&text.len())
            && text.chars().all(|c| c.is_ascii_alphanumeric() || extra.contains(c))
            && text != "."
            && text != ".."
    };
    match kind {
        "case" if word(rest, "._:@+-", 200) && !rest.split(':').any(|part| part == "." || part == "..") => {
            Some(format!("/case/{rest}"))
        }
        "change" => {
            let (project, plan) = rest.split_once('/')?;
            let project_ok = (1..=4).contains(&project.len()) && project.chars().all(|c| c.is_ascii_digit());
            (project_ok && word(plan, "._-", 200)).then(|| format!("/change/{project}/{plan}"))
        }
        _ => None,
    }
}

/// An `aqt://` link from the system (a click, `aqt open`, a second start of the app).
pub fn open_link(app: &AppHandle, link: &str) {
    match link_path(link) {
        Some(path) => open_view(app, &path, "link"),
        None => eprintln!("[aqt desktop] ignored the link {link:.120}: not a case or change view"),
    }
}

/// Bring the window to the front.
pub fn show(app: &AppHandle) {
    #[cfg(target_os = "macos")]
    notify::clear_activation();
    let handle = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Some(window) = handle.get_webview_window("main") {
            #[cfg(target_os = "linux")]
            let _ = window.set_focusable(true);
            let _ = window.show();
            let _ = window.unminimize();
            window::finish_mode_switch(&window);
            let _ = window.set_focus();
        }
    });
}

pub fn toggle_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        if window.is_visible().unwrap_or(false) && !window.is_minimized().unwrap_or(false) {
            hide_or_minimize(&window);
        } else {
            show(app);
        }
    }
}

pub fn hide_or_minimize(window: &WebviewWindow) {
    window::save_geometry(window);
    if tray::has_tray() {
        let _ = window.hide();
    } else {
        let _ = window.minimize();
    }
}

/// Show the window at `path` through the page's own router (history and popstate): the page keeps its
/// state and no request is made for it. Before the page has loaded, the path waits for it.
pub fn open_view(app: &AppHandle, path: &str, source: &str) {
    eprintln!("[aqt desktop] open {path} ({source})");
    show(app);
    if !PAGE_READY.load(Ordering::SeqCst) {
        *PENDING.lock().unwrap() = Some(path.to_string());
        return;
    }
    if let Some(window) = app.get_webview_window("main") {
        route(&window, path);
    }
}

/// The window's page has loaded: open the view that waited for it.
pub fn page_loaded(window: &WebviewWindow) {
    PAGE_READY.store(true, Ordering::SeqCst);
    if let Some(path) = PENDING.lock().unwrap().take() {
        route(window, &path);
    }
}

fn route(window: &WebviewWindow, path: &str) {
    let path = Value::String(path.to_string()); // a JSON string is a JavaScript string literal
    let script = format!("history.pushState(null, '', {path}); dispatchEvent(new PopStateEvent('popstate'));");
    if let Err(error) = window.eval(script) {
        eprintln!("[aqt desktop] could not open {path}: {error}");
    }
}

// -- settings ---------------------------------------------------------------------------------------------

fn settings_file(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("desktop.json"))
}

static AUTOSTART_IO: Mutex<()> = Mutex::new(());

pub(crate) fn settings(app: &AppHandle) -> Value {
    settings_file(app)
        .and_then(|file| preferences::read(&file).ok())
        .unwrap_or_else(|| json!({}))
}

pub fn close_to_tray(app: &AppHandle) -> bool {
    settings(app).get("close_to_tray").and_then(Value::as_bool).unwrap_or(true)
}

pub(crate) fn save(app: &AppHandle, key: &str, value: Value) -> Result<(), String> {
    edit_setting(app, key, |_| Some(value)).map(|_| ())
}

/// Change one setting while holding the same lock used by all settings writers.
pub(crate) fn edit_setting(app: &AppHandle, key: &str, change: impl FnOnce(&Value) -> Option<Value>) -> Result<bool, String> {
    let file = settings_file(app).ok_or("no folder for the app's settings")?;
    preferences::edit(&file, key, change).map_err(|e| format!("{}: {e}", file.display()))
}

mod preferences {
    use std::{fs, io::{self, ErrorKind}, path::Path};

    use serde_json::{json, Value};

    pub(super) fn read(file: &Path) -> io::Result<Value> {
        let text = match fs::read_to_string(file) {
            Ok(text) => text,
            Err(error) if error.kind() == ErrorKind::NotFound => {
                return match fs::symlink_metadata(file) {
                    Err(missing) if missing.kind() == ErrorKind::NotFound => Ok(json!({})),
                    _ => Err(error),
                };
            }
            Err(error) => return Err(error),
        };
        let settings: Value = serde_json::from_str(&text)?;
        if !settings.is_object() {
            return Err(io::Error::new(ErrorKind::InvalidData, "settings must be a JSON object"));
        }
        Ok(settings)
    }

    pub(super) fn edit(file: &Path, key: &str, change: impl FnOnce(&Value) -> Option<Value>) -> io::Result<bool> {
        let folder = file.parent().unwrap();
        fs::create_dir_all(folder)?;
        // All writers lock the sibling file, whose identity survives replacing desktop.json.
        let lock = fs::OpenOptions::new().read(true).write(true).create(true).truncate(false)
            .open(file.with_extension("json.lock"))?;
        lock.lock()?;
        let mut all = read(file)?;
        let Some(value) = change(&all[key]) else { return Ok(false); };
        all[key] = value;
        let mut temporary = tempfile::NamedTempFile::new_in(folder)?;
        serde_json::to_writer_pretty(&mut temporary, &all)?;
        temporary.as_file().sync_all()?;
        temporary.persist(file).map_err(|e| e.error)?;
        Ok(true)
    }

    #[test]
    fn parallel_machine_additions_keep_both() {
        use std::{sync::mpsc::channel, thread, time::Duration};

        let folder = tempfile::tempdir().unwrap();
        let file = folder.path().join("desktop.json");
        let existing = json!({"name": "existing", "destination": "me@existing"});
        let first = json!({"name": "first", "destination": "me@first"});
        let second = json!({"name": "second", "destination": "me@second"});
        edit(&file, "machines", |_| Some(json!([existing]))).unwrap();
        let lock = fs::OpenOptions::new().read(true).write(true).open(file.with_extension("json.lock")).unwrap();
        lock.lock().unwrap();

        let (started, wait_for_start) = channel();
        let (observed, wait_for_read) = channel();
        let path = file.clone();
        let addition = second.clone();
        let writer = thread::spawn(move || {
            started.send(()).unwrap();
            edit(&path, "machines", |current| {
                observed.send(()).unwrap();
                let mut machines = current.as_array().unwrap().clone();
                machines.push(addition);
                Some(Value::Array(machines))
            }).unwrap()
        });
        wait_for_start.recv_timeout(Duration::from_secs(10)).unwrap();
        // The first writer is still holding the lock while the second starts its update.
        let _ = wait_for_read.recv_timeout(Duration::from_millis(500));
        fs::write(&file, json!({"machines": [existing, first]}).to_string()).unwrap();
        drop(lock);
        assert!(writer.join().unwrap());
        assert_eq!(read(&file).unwrap()["machines"], json!([existing, first, second]));
    }

    #[test]
    fn saving_desktop_settings_preserves_an_unreadable_file() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("desktop.json");
        for original in [b"{\"machines\":".as_slice(), b"[]", b"\xff"] {
            fs::write(&file, original).unwrap();
            assert!(edit(&file, "close_to_tray", |_| Some(json!(false))).is_err());
            assert_eq!(fs::read(&file).unwrap(), original);
        }
        fs::remove_file(&file).unwrap();
        edit(&file, "machines", |_| Some(json!(["test-machine"]))).unwrap();
        edit(&file, "close_to_tray", |_| Some(json!(false))).unwrap();
        assert_eq!(read(&file).unwrap(), json!({"machines": ["test-machine"], "close_to_tray": false}));
    }
}

pub(crate) const AUTOSTART_ROUTE: &str = "/api/settings/autostart";

fn apply_autostart(app: &AppHandle, on: bool) -> Result<(), String> {
    let _io = AUTOSTART_IO.lock().unwrap();
    let launcher = app.autolaunch();
    if launcher.is_enabled().unwrap_or(!on) == on {
        return Ok(());
    }
    if on { launcher.enable() } else { launcher.disable() }.map_err(|error| error.to_string())
}

pub(crate) async fn autostart_route(app: &AppHandle, machines: &Machines, method: &str, body: Value)
    -> Result<Value, RequestError>
{
    if method == "GET" {
        return Ok(autostart_reply(200, json!({"on": app.autolaunch().is_enabled().unwrap_or(false)})));
    }
    let checked = machines.local_core().request("POST", "/api/settings/autostart/authorize", body).await
        .map_err(|error| RequestError { message: error.message, sent: false })?;
    Ok(autostart_write(checked, |on| apply_autostart(app, on)))
}

fn autostart_reply(status: u16, body: Value) -> Value {
    json!({"status": status, "content_type": "application/json; charset=utf-8", "body": body})
}

fn autostart_write(checked: Value, apply: impl FnOnce(bool) -> Result<(), String>) -> Value {
    if checked["status"].as_u64() != Some(200) {
        return checked;
    }
    let changed = checked["body"]["on"].as_bool().ok_or("missing setting in the core's answer".to_string())
        .and_then(|on| apply(on).map(|()| on));
    match changed {
        Ok(on) => autostart_reply(200, json!({"on": on})),
        Err(error) => autostart_reply(500, json!({
            "ok": false, "message_code": "ui.autostart.save_failed", "message_args": {},
            "message": "AQT could not change when it starts. Open Details.", "details": error
        })),
    }
}

/// The app's own settings and what it set up in the system, for the page's Settings. `change` may set
/// `close_to_tray`, `autostart` and `notifications`, ask for `aqt_command: true` (macOS's
/// `/usr/local/bin/aqt`) or `links: true` (register `aqt://` for the AppImage),
/// and set the page's language and whether to send a daily digest. On Linux, the guarded core setup
/// handles the AppImage's command. Async, so that the D-Bus
/// and `xdg-mime` calls run off the main thread.
#[tauri::command]
pub async fn desktop_settings(app: AppHandle, machines: State<'_, Machines>, change: Option<Value>) -> Result<Value, String> {
    let change = change.unwrap_or(Value::Null);
    if let Some(on) = change.get("close_to_tray").and_then(Value::as_bool) {
        save(&app, "close_to_tray", on.into())?;
    }
    if let Some(language) = change["language"].as_str() {
        notify::set_language(&app, language)?;
    }
    if let Some(on) = change["later_digest"].as_bool() {
        notify::set_digest(&app, on)?;
    }
    if let Some(on) = change.get("autostart").and_then(Value::as_bool) {
        let answer = autostart_route(&app, &machines, "POST", json!({"on": on})).await.map_err(|error| error.message)?;
        if answer["status"].as_u64() != Some(200) {
            return Err(answer["body"]["message"].as_str().unwrap_or("start at login failed").into());
        }
    }
    if let Some(on) = change["notifications"].as_bool() {
        notify::set_enabled(&app, on)?;
    }
    #[cfg(target_os = "macos")]
    if change.get("aqt_command") == Some(&Value::Bool(true)) {
        install_command(&app)?;
    }
    if change.get("links") == Some(&Value::Bool(true)) {
        register_links(&app)?;
    }
    let appimage = std::env::var("APPIMAGE").ok();
    #[cfg(target_os = "macos")]
    let aqt_command = command_links(&app).map(|links| links.iter().any(|(_, ours)| *ours));
    #[cfg(not(target_os = "macos"))]
    let aqt_command: Option<bool> = None;
    Ok(json!({
        "close_to_tray": close_to_tray(&app),
        "tray": tray::has_tray(),
        "notifications": notify::enabled(&app),
        "later_digest": settings(&app)["later_digest"].as_bool().unwrap_or(false),
        "autostart": app.autolaunch().is_enabled().unwrap_or(false),
        "appimage": appimage,
        "aqt_command": aqt_command,
        "aqt_command_folder": COMMAND_FOLDER,
        "links": appimage.is_none() || links_registered(&app),
    }))
}

/// Where the `aqt` command's links go: `~/.local/bin` for the AppImage, `/usr/local/bin` for the macOS app (on
/// the PATH of every macOS shell, so agents' hooks find it there).
#[cfg(not(target_os = "macos"))]
const COMMAND_FOLDER: &str = "~/.local/bin";
#[cfg(target_os = "macos")]
const COMMAND_FOLDER: &str = "/usr/local/bin";

// -- macOS: the aqt command in /usr/local/bin, as an editor installs its command ---------------------------------

/// The runtime inside the app bundle (`Contents/Resources/runtime/aqt/aqt`), which the links name.
#[cfg(target_os = "macos")]
fn bundled_runtime(app: &AppHandle) -> Option<PathBuf> {
    let runtime = app.path().resource_dir().ok()?.join("runtime").join("aqt").join("aqt");
    runtime.is_file().then_some(runtime)
}

/// `/usr/local/bin/aqt` and `/usr/local/bin/aqt-toolkit`, each with whether it is a link to this app's runtime.
#[cfg(target_os = "macos")]
fn command_links(app: &AppHandle) -> Option<Vec<(PathBuf, bool)>> {
    let runtime = bundled_runtime(app)?;
    Some(
        COMMAND_NAMES
            .iter()
            .map(|name| {
                let link = PathBuf::from(COMMAND_FOLDER).join(name);
                let ours = std::fs::read_link(&link).is_ok_and(|target| target == runtime);
                (link, ours)
            })
            .collect(),
    )
}

/// A link to the runtime of an AQT app bundle that is no longer this one (an older copy, or the app moved):
/// it may be replaced. Anything else under the name (another program, an aqt from pip or uv) never is.
#[cfg(target_os = "macos")]
fn stale_app_link(link: &std::path::Path) -> bool {
    std::fs::read_link(link).is_ok_and(|target| target.ends_with("Contents/Resources/runtime/aqt/aqt"))
}

/// The shell command (run as administrator) that links each name to `runtime`: `ln -s` for a free name, which
/// fails rather than replace something that appeared since; `ln -sfn` only for a stale link to an AQT app.
#[cfg(any(target_os = "macos", test))]
fn link_script(folder: &str, runtime: &str, free: &[String], stale: &[String]) -> String {
    let quote = |text: &str| format!("'{}'", text.replace('\'', "'\\''"));
    let mut parts = vec![format!("mkdir -p {}", quote(folder))];
    parts.extend(free.iter().map(|link| format!("ln -s {} {}", quote(runtime), quote(link))));
    parts.extend(stale.iter().map(|link| format!("ln -sfn {} {}", quote(runtime), quote(link))));
    parts.join(" && ")
}

/// A string literal of AppleScript.
#[cfg(any(target_os = "macos", test))]
fn applescript_string(text: &str) -> String {
    format!("\"{}\"", text.replace('\\', "\\\\").replace('"', "\\\""))
}

/// The macOS app's `aqt` command: links `/usr/local/bin/aqt` and `/usr/local/bin/aqt-toolkit` to the runtime in
/// the app, through macOS's administrator prompt (`/usr/local/bin` belongs to an administrator). A name taken by
/// another program is never replaced; it fails only when neither name can be linked.
#[cfg(target_os = "macos")]
fn install_command(app: &AppHandle) -> Result<(), String> {
    let runtime = bundled_runtime(app).ok_or("this app has no bundled aqt runtime")?;
    let (mut free, mut stale, mut taken) = (Vec::new(), Vec::new(), Vec::new());
    for (link, ours) in command_links(app).unwrap_or_default() {
        let text = link.display().to_string();
        if ours {
            continue;
        } else if link.symlink_metadata().is_err() {
            free.push(text);
        } else if stale_app_link(&link) {
            stale.push(text);
        } else {
            taken.push(text);
        }
    }
    if taken.len() == COMMAND_NAMES.len() {
        return Err(format!(
            "{} exist already (other programs); remove one first if agents should run this app's aqt",
            taken.join(" and ")
        ));
    }
    if free.is_empty() && stale.is_empty() {
        return Ok(());
    }
    let script = format!(
        "do shell script {} with prompt {} with administrator privileges",
        applescript_string(&link_script(COMMAND_FOLDER, &runtime.display().to_string(), &free, &stale)),
        applescript_string("Agent Quality Toolkit wants to link its aqt command into /usr/local/bin, so that agents and terminals find it.")
    );
    let done = std::process::Command::new("/usr/bin/osascript").arg("-e").arg(&script).output().map_err(|e| e.to_string())?;
    if done.status.success() {
        return Ok(());
    }
    let why = String::from_utf8_lossy(&done.stderr);
    Err(if why.contains("-128") {
        "not installed: the administrator prompt was cancelled".into()
    } else {
        format!("could not link the aqt command: {}", why.trim())
    })
}

#[cfg(any(target_os = "linux", windows))]
fn register_links(app: &AppHandle) -> Result<(), String> {
    use tauri_plugin_deep_link::DeepLinkExt;
    app.deep_link().register(SCHEME).map_err(|e| format!("could not register {SCHEME}:// links: {e}"))
}

#[cfg(not(any(target_os = "linux", windows)))]
fn register_links(_app: &AppHandle) -> Result<(), String> {
    Ok(()) // macOS: the app bundle declares the scheme
}

#[cfg(any(target_os = "linux", windows))]
fn links_registered(app: &AppHandle) -> bool {
    use tauri_plugin_deep_link::DeepLinkExt;
    app.deep_link().is_registered(SCHEME).unwrap_or(false)
}

#[cfg(not(any(target_os = "linux", windows)))]
fn links_registered(_app: &AppHandle) -> bool {
    true
}

#[cfg(test)]
mod tests {
    use super::{applescript_string, autostart_reply, autostart_write, link_path, link_script};
    use serde_json::json;

    #[test]
    fn autostart_uses_the_guarded_value_and_preserves_refusals() {
        for on in [true, false] {
            let expected = autostart_reply(200, json!({"on": on}));
            let answer = autostart_write(expected.clone(), |checked| {
                assert_eq!(checked, on);
                Ok(())
            });
            assert_eq!(answer, expected);
        }
        let refused = autostart_reply(403, json!({"ok": false, "reason_code": "agent_context"}));
        assert_eq!(autostart_write(refused.clone(), |_| panic!("setting changed before authorization")), refused);
        let failed = autostart_write(autostart_reply(200, json!({"on": true})), |_| Err("test failure".into()));
        assert_eq!(failed["status"], 500);
        assert_eq!(failed["body"]["details"], "test failure");
    }

    #[test]
    fn the_macos_link_script_quotes_paths_and_replaces_only_stale_links() {
        let runtime = "/Applications/Agent Quality Toolkit.app/Contents/Resources/runtime/aqt/aqt";
        let script = link_script("/usr/local/bin", runtime, &["/usr/local/bin/aqt".into()], &["/usr/local/bin/it's".into()]);
        assert_eq!(
            script,
            "mkdir -p '/usr/local/bin' && ln -s '/Applications/Agent Quality Toolkit.app/Contents/Resources/runtime/aqt/aqt' \
             '/usr/local/bin/aqt' && ln -sfn '/Applications/Agent Quality Toolkit.app/Contents/Resources/runtime/aqt/aqt' \
             '/usr/local/bin/it'\\''s'"
        );
        assert_eq!(applescript_string(r#"say "hi" \ there"#), r#""say \"hi\" \\ there""#);
    }

    #[test]
    fn links_open_case_and_change_views_only() {
        assert_eq!(link_path("aqt://case/quarantine:Q7SEGGW").as_deref(), Some("/case/quarantine:Q7SEGGW"));
        assert_eq!(link_path("aqt://case/plan:0:s01/").as_deref(), Some("/case/plan:0:s01"));
        assert_eq!(link_path("aqt://change/0/api-v2").as_deref(), Some("/change/0/api-v2"));
        for bad in [
            "aqt://case/../x", "aqt://case/a:..:b", "aqt://case/a?x=1", "aqt://case/", "aqt://case/a/b",
            "aqt://change/x/a", "aqt://change/0/..", "aqt://change/0/a/b", "aqt://other/x", "https://x/case/a",
            "aqt://case/<script>", "aqt://case/a%2Fb",
        ] {
            assert_eq!(link_path(bad), None, "{bad}");
        }
    }
}
