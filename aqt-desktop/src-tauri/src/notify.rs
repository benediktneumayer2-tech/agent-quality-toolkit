//! Queue attention policy and system notifications. Only designated case metadata enters a notification.

use std::collections::HashMap;
use std::sync::Mutex;
use std::time::Duration;

use chrono::{DateTime, Datelike, Days, Local, Timelike};
use serde_json::{json, Value};
use tauri::{AppHandle, Manager, UserAttentionType};

use crate::{desktop, machines, tray, tray_icons::TrayState};

const SUMMARY_FROM: usize = 4;
const DIGEST_HOUR: u32 = 18;

#[derive(Clone, Copy, Default)]
pub enum Language {
    #[default]
    English,
    German,
}

impl Language {
    pub fn text<'a>(self, en: &'a str, de: &'a str) -> &'a str {
        match self {
            Self::English => en,
            Self::German => de,
        }
    }

    fn from_code(value: &str) -> Self {
        if value == "de" { Self::German } else { Self::English }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Lane {
    Now,
    Later,
    Status,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Fault {
    Recording,
    Integrity,
}

#[derive(Clone)]
struct Case {
    id: String,
    state: String,
    lane: Lane,
    key: String,
    host: Option<String>,
    project: Option<String>,
}

impl Case {
    fn read(value: &Value) -> Option<Self> {
        let id = value["id"].as_str()?.to_owned();
        let key = value["key"].as_str().unwrap_or_default();
        let args = &value["args"];
        let lane = match value["lane"].as_str() {
            Some("now") => Lane::Now,
            Some("later") => Lane::Later,
            Some(_) => Lane::Status,
            None => match key {
                "case_held" | "case_held_tool" | "case_practice" | "action_prepared" | "action_unknown" | "plan_approval"
                | "release" | "finish_unbound" | "trail_broken" | "trail_changed" | "trail_problems"
                | "observation_interrupted" => Lane::Now,
                "case_warned" | "case_warned_tool" if args["suspicion"] == "high" => Lane::Now,
                "case_warned" | "case_warned_tool" => Lane::Later,
                "gate" if args["decision"] == "MANUAL_VERIFY_REQUIRED" => Lane::Now,
                _ => Lane::Status,
            },
        };
        let host = matches!(key, "case_held" | "case_warned").then(|| args["source"].as_str()).flatten()
            .filter(|host| !host.is_empty() && host.len() <= 253 && host.chars().all(|c| {
                c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | ':' | '_')
            })).map(str::to_owned);
        let project = args["project_name"].as_str().filter(|name| {
            !name.is_empty() && name.chars().count() <= 80 && name.chars().all(|c| {
                c.is_alphanumeric() || matches!(c, ' ' | '.' | '-' | '_' | '+' | '(' | ')')
            })
        }).map(str::to_owned);
        Some(Self { id, state: value["state"].as_str().unwrap_or(key).to_owned(),
            lane, key: key.to_owned(), host, project })
    }

    fn fault(&self) -> Option<Fault> {
        if self.lane != Lane::Now {
            return None;
        }
        match self.key.as_str() {
            "writer_down" => Some(Fault::Recording),
            "trail_missing" | "trail_broken" | "trail_changed" | "trail_problems" => Some(Fault::Integrity),
            _ => None,
        }
    }

    fn title(&self, lang: Language) -> String {
        let kind = match self.key.as_str() {
            "case_practice" => lang.text("Practice case", "Übungsfall"),
            "case_held" if self.host.is_some() => lang.text("Held page from", "Zurückgehaltene Seite von"),
            "case_held" => lang.text("Held page", "Zurückgehaltene Seite"),
            "case_held_tool" => lang.text("Held tool result", "Zurückgehaltenes Tool-Ergebnis"),
            "case_warned" if self.host.is_some() => lang.text("Warning for page from", "Warnung für Seite von"),
            "case_warned" | "case_warned_tool" => lang.text("Warned content", "Warnung für Inhalt"),
            "action_prepared" if self.state.starts_with("expired:") =>
                lang.text("Action approval expired", "Freigabe für Aktion abgelaufen"),
            "action_prepared" => lang.text("Action waiting for approval", "Aktion wartet auf Freigabe"),
            "action_unknown" => lang.text("Action outcome unknown", "Ergebnis der Aktion ist unklar"),
            "plan_approval" => lang.text("Plan to approve", "Plan zur Genehmigung"),
            "release" => lang.text("Change ready to release", "Änderung bereit zur Freigabe"),
            "finish_unbound" => lang.text("Finish does not match the change", "Abschluss passt nicht zur Änderung"),
            "git_program" => lang.text("Program in the Git configuration", "Programm in der Git-Konfiguration"),
            "gate" => lang.text("Manual check needed", "Manuelle Prüfung nötig"),
            "trail_missing" | "trail_broken" | "trail_changed" | "trail_problems" =>
                lang.text("The log does not verify", "Das Protokoll lässt sich nicht bestätigen"),
            // "other": the writer answers but serves another trail (or cannot say which); nothing is paused
            "writer_down" if self.state == "other" =>
                lang.text("Recording does not reach this log", "Aufzeichnung erreicht dieses Protokoll nicht"),
            "writer_down" => lang.text("Recording is paused", "Aufzeichnung pausiert"),
            "observation_interrupted" => lang.text("Observation interrupted", "Beobachtung unterbrochen"),
            _ => lang.text("A case needs you", "Ein Fall braucht dich"),
        };
        let mut title = kind.to_owned();
        if let Some(host) = &self.host {
            title.push(' ');
            title.push_str(host);
        }
        if let Some(project) = &self.project {
            title.push_str(" · ");
            title.push_str(project);
        }
        title
    }

    fn path(&self) -> String {
        let path = desktop::link_path(&format!("aqt://case/{}", self.id)).unwrap_or_else(|| "/".into());
        if let Some(session) = path.strip_prefix("/case/activity:") {
            return format!("/activity/{session}");
        }
        path
    }
}

#[derive(Clone)]
enum Notice {
    Case(Case),
    Summary { count: usize, waiting: bool, critical: bool },
    Digest(usize),
}

impl Notice {
    fn practice(&self) -> bool {
        matches!(self, Self::Case(case) if case.key == "case_practice")
    }

    fn critical(&self) -> bool {
        match self {
            Self::Case(case) => case.fault() == Some(Fault::Integrity),
            Self::Summary { critical, .. } => *critical,
            Self::Digest(_) => false,
        }
    }

    fn title(&self, lang: Language) -> String {
        match self {
            Self::Case(case) => case.title(lang),
            Self::Summary { count: 1, waiting: true, .. } =>
                lang.text("1 case has been waiting", "1 Fall hat gewartet").into(),
            Self::Summary { count, waiting: true, .. } =>
                lang.text("{n} cases have been waiting", "{n} Fälle haben gewartet").replace("{n}", &count.to_string()),
            Self::Summary { count, .. } =>
                lang.text("{n} new cases need you", "{n} neue Fälle brauchen dich").replace("{n}", &count.to_string()),
            Self::Digest(1) =>
                lang.text("1 thing to look at when you have time", "1 Punkt für später").into(),
            Self::Digest(count) =>
                lang.text("{n} things to look at when you have time", "{n} Punkte für später").replace("{n}", &count.to_string()),
        }
    }

    fn path(&self) -> String {
        match self {
            Self::Case(case) => case.path(),
            Self::Summary { .. } | Self::Digest(_) => "/".into(),
        }
    }
}

fn summary(count: usize, waiting: bool, cases: &[&Case]) -> Vec<Notice> {
    if count == 0 {
        return Vec::new();
    }
    vec![Notice::Summary {
        count, waiting,
        critical: cases.iter().any(|case| case.fault() == Some(Fault::Integrity)),
    }]
}

#[derive(Default)]
struct Queue {
    started: bool,
    cases: Vec<Case>,
    count: usize,
    seen_later: HashMap<String, String>,
    read_only: bool,
    unreachable: bool,
    hosted: bool,
}

impl Queue {
    fn replace(&mut self, cases: Vec<Case>, count: usize, paused: bool) -> Vec<Notice> {
        let old: HashMap<_, _> = self.cases.iter().map(|case| (&case.id, (&case.state, case.lane))).collect();
        let new: Vec<_> = cases.iter().filter(|case| {
            case.lane == Lane::Now && old.get(&case.id) != Some(&(&case.state, case.lane))
                && (!paused || case.fault() == Some(Fault::Integrity))
        }).collect();
        let notices = if !self.started && !paused {
            summary(count, true, &new)
        } else if new.len() >= SUMMARY_FROM {
            summary(new.len(), false, &new)
        } else {
            new.into_iter().map(|case| Notice::Case(case.clone())).collect()
        };
        self.seen_later.retain(|id, _| cases.iter().any(|case| case.id == *id && case.lane == Lane::Later));
        self.cases = cases;
        self.count = count;
        self.started = true;
        notices
    }

    fn poll(&mut self, body: &Value, paused: bool) -> Vec<Notice> {
        let cases = if let Some(items) = body["items"].as_array() {
            items.iter().filter_map(Case::read).collect()
        } else {
            // Older SSH cores send only the delta, including an empty first delta with the count.
            let removed = body["removed"].as_array();
            let mut cases = self.cases.clone();
            cases.retain(|case| !removed.is_some_and(|items| items.iter().any(|id| id == &case.id)));
            for case in body["new"].as_array().into_iter().flatten().filter_map(Case::read) {
                cases.retain(|old| old.id != case.id);
                cases.push(case);
            }
            cases
        };
        let count = body["count"].as_u64().map(|n| n as usize)
            .unwrap_or_else(|| cases.iter().filter(|case| case.lane == Lane::Now).count());
        self.replace(cases, count, paused)
    }

    fn unseen_later(&self) -> usize {
        self.cases.iter().filter(|case| {
            case.lane == Lane::Later && self.seen_later.get(&case.id) != Some(&case.state)
        }).count()
    }

    fn fault(&self) -> Option<Fault> {
        self.cases.iter().filter_map(Case::fault).max_by_key(|fault| *fault == Fault::Integrity)
    }

    fn icon(&self, paused: bool, read_only: bool) -> TrayState {
        if self.unreachable { TrayState::Unreachable }
        else if self.fault().is_some() { TrayState::Fault }
        else if self.read_only || read_only { TrayState::ReadOnly }
        else if self.count > 0 { TrayState::NeedsYou }
        else if paused { TrayState::Paused }
        else if self.unseen_later() > 0 { TrayState::Later }
        else { TrayState::Quiet }
    }

    fn waiting(&self) -> Vec<Notice> {
        let now: Vec<_> = self.cases.iter().filter(|case| case.lane == Lane::Now).collect();
        summary(self.count, true, &now)
    }
}

#[derive(Default)]
struct Preferences {
    pause_until: i64,
    digest: bool,
    last_digest: Option<i32>,
}

impl Preferences {
    fn paused(&self) -> bool {
        self.pause_until != 0
    }

    fn digest_due(&self, now: DateTime<Local>, count: usize) -> bool {
        self.digest && count > 0 && !self.paused() && now.hour() >= DIGEST_HOUR
            && self.last_digest != Some(now.date_naive().num_days_from_ce())
    }
}

type Machine = Option<String>;

#[derive(Clone, PartialEq, Eq, serde::Deserialize, serde::Serialize)]
pub struct Target {
    machine: Machine,
    path: String,
}

impl Target {
    fn destination(&self, selected: &Machine) -> String {
        if self.machine == *selected {
            return self.path.clone();
        }
        let mut url = tauri::Url::parse("http://localhost/").unwrap();
        url.query_pairs_mut().append_pair("notification-machine", self.machine.as_deref().unwrap_or(""));
        format!("/?{}", url.query().unwrap())
    }

    pub fn open(&self, app: &AppHandle, source: &str) {
        desktop::open_view(app, &self.destination(&machines::remote_name()), source);
    }
}

struct Attention {
    queues: HashMap<Machine, Queue>,
    prefs: Preferences,
    explicit_read_only: bool,
    lang: Language,
    language_ready: bool,
    pending: Vec<(Machine, Vec<Notice>)>,
}

struct State(Mutex<Attention>);

pub struct TrayView {
    pub lang: Language,
    pub machine: Machine,
    pub state: TrayState,
    pub count: usize,
    pub cases: Vec<(String, Target)>,
    pub later: usize,
    pub unseen_later: usize,
    pub pause_until: Option<DateTime<Local>>,
    pub integrity: bool,
    pub hosted: bool,
}

pub fn view(app: &AppHandle) -> TrayView {
    let machine = machines::remote_name();
    let state = app.state::<State>();
    let attention = state.0.lock().unwrap();
    let empty = Queue::default();
    let queue = attention.queues.get(&machine).unwrap_or(&empty);
    let lang = attention.lang;
    let paused = attention.prefs.paused();
    TrayView {
        lang, state: queue.icon(paused, attention.explicit_read_only), count: queue.count,
        cases: queue.cases.iter().filter(|case| case.lane == Lane::Now).take(3)
            .map(|case| (case.title(lang), Target { machine: machine.clone(), path: case.path() })).collect(),
        later: queue.cases.iter().filter(|case| case.lane == Lane::Later).count(),
        unseen_later: queue.unseen_later(),
        pause_until: paused.then(|| DateTime::from_timestamp(attention.prefs.pause_until, 0))
            .flatten().map(|until| until.with_timezone(&Local)),
        integrity: queue.fault() == Some(Fault::Integrity),
        hosted: attention.queues.values().any(|queue| queue.hosted),
        machine,
    }
}

pub fn init(app: &AppHandle, read_only: bool) {
    let saved = desktop::settings(app);
    app.manage(State(Mutex::new(Attention {
        queues: HashMap::new(),
        prefs: Preferences {
            pause_until: saved["notifications_paused_until"].as_i64()
                .filter(|until| *until > Local::now().timestamp()).unwrap_or(0),
            digest: saved["later_digest"].as_bool().unwrap_or(false),
            last_digest: saved["later_digest_day"].as_i64().map(|day| day as i32),
        },
        explicit_read_only: read_only,
        lang: Language::from_code(saved["language"].as_str().unwrap_or("en")),
        language_ready: false,
        pending: Vec::new(),
    })));
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(Duration::from_secs(2)).await;
        on_main(&app, |app| language_ready(app, None));
        loop {
            on_main(&app, tick);
            tokio::time::sleep(Duration::from_secs(10)).await;
        }
    });
}

fn on_main(app: &AppHandle, f: impl FnOnce(&AppHandle) + Send + 'static) {
    let handle = app.clone();
    let _ = app.run_on_main_thread(move || f(&handle));
}

pub fn set_language(app: &AppHandle, code: &str) -> Result<(), String> {
    if matches!(code, "en" | "de") {
        if desktop::settings(app)["language"] != code {
            desktop::save(app, "language", json!(code))?;
        }
        let lang = Language::from_code(code);
        on_main(app, move |app| language_ready(app, Some(lang)));
    }
    Ok(())
}

fn language_ready(app: &AppHandle, lang: Option<Language>) {
    let state = app.state::<State>();
    let pending = {
        let mut attention = state.0.lock().unwrap();
        if let Some(lang) = lang {
            attention.lang = lang;
        }
        attention.language_ready = true;
        std::mem::take(&mut attention.pending)
    };
    tray::refresh(app);
    for (source, notices) in pending {
        dispatch(app, &source, notices);
    }
}

pub fn enabled(app: &AppHandle) -> bool {
    desktop::settings(app)["notifications"].as_bool().unwrap_or(true)
}

pub fn set_enabled(app: &AppHandle, enabled: bool) -> Result<(), String> {
    desktop::save(app, "notifications", json!(enabled))
}

pub fn set_digest(app: &AppHandle, enabled: bool) -> Result<(), String> {
    desktop::save(app, "later_digest", json!(enabled))?;
    on_main(app, move |app| {
        app.state::<State>().0.lock().unwrap().prefs.digest = enabled;
    });
    Ok(())
}

/// Called on the main thread. Keep the local queue current even when the window shows an SSH core.
pub fn core_event(app: &AppHandle, source: Machine, event: &str, body: &Value) {
    let selected = source == machines::remote_name();
    let state = app.state::<State>();
    let notices = {
        let mut attention = state.0.lock().unwrap();
        let paused = attention.prefs.paused();
        let queue = attention.queues.entry(source.clone()).or_default();
        match event {
            "queue" => {
                queue.hosted = body["recorder_hosted"].as_bool().unwrap_or(false);
                queue.poll(body, paused)
            }
            "connection" => {
                // Each ready event belongs to a fresh core, including an explicit reconnect.
                queue.started = false;
                queue.cases.clear();
                queue.count = 0;
                queue.hosted = false;
                queue.unreachable = body["state"] == "failed";
                if body["state"] == "ready" {
                    queue.read_only = body["mode"]["decisions"] == false;
                }
                Vec::new()
            }
            _ => return,
        }
    };
    if selected {
        tray::refresh(app);
        if event == "queue" {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.eval("window.aqtQueue?.()");
            }
        }
        dispatch(app, &source, notices);
    }
}

pub fn machine_changed(app: &AppHandle) {
    on_main(app, |app| {
        app.state::<State>().0.lock().unwrap().queues.retain(|name, _| name.is_none());
        tray::refresh(app);
    });
}

/// Only acknowledge the versions actually rendered by a visible, focused Overview.
#[tauri::command]
pub fn overview_seen(app: AppHandle, machine: Machine, later: Vec<(String, String)>) {
    on_main(&app, move |app| {
        if machine != machines::remote_name() || !focused(app) {
            return;
        }
        let state = app.state::<State>();
        let mut attention = state.0.lock().unwrap();
        let queue = attention.queues.entry(machine).or_default();
        queue.seen_later.extend(later);
        drop(attention);
        tray::refresh(app);
    });
}

pub enum Pause {
    Hour,
    Tomorrow,
    Resume,
}

pub fn pause(app: &AppHandle, change: Pause) {
    let now = Local::now();
    let until = match change {
        Pause::Hour => now.timestamp() + 3600,
        Pause::Tomorrow => {
            let tomorrow = now.date_naive().checked_add_days(Days::new(1)).unwrap();
            tomorrow.and_hms_opt(0, 0, 0).unwrap().and_local_timezone(Local).earliest()
                .map_or(now.timestamp() + 24 * 3600, |date| date.timestamp())
        }
        Pause::Resume => 0,
    };
    set_pause(app, until, until == 0);
}

fn set_pause(app: &AppHandle, until: i64, resume: bool) {
    let machine = machines::remote_name();
    let state = app.state::<State>();
    let notices = {
        let mut attention = state.0.lock().unwrap();
        let was_paused = attention.prefs.paused();
        attention.prefs.pause_until = until;
        if resume && was_paused {
            attention.queues.get(&machine).map_or_else(Vec::new, Queue::waiting)
        } else {
            Vec::new()
        }
    };
    if let Err(error) = desktop::save(app, "notifications_paused_until", json!(until)) {
        eprintln!("[aqt desktop] could not save notification pause: {error}");
    }
    tray::refresh(app);
    dispatch(app, &machine, notices);
}

fn tick(app: &AppHandle) {
    let now = Local::now();
    let state = app.state::<State>();
    let pause_until = state.0.lock().unwrap().prefs.pause_until;
    if pause_until != 0 && pause_until <= now.timestamp() {
        set_pause(app, 0, true);
    }
    let machine = machines::remote_name();
    let unseen = {
        let attention = state.0.lock().unwrap();
        let count = attention.queues.get(&machine).map_or(0, Queue::unseen_later);
        attention.prefs.digest_due(now, count).then_some(count)
    };
    if let Some(count) = unseen.filter(|_| enabled(app) && !focused(app)) {
        let day = now.date_naive().num_days_from_ce();
        state.0.lock().unwrap().prefs.last_digest = Some(day);
        if let Err(error) = desktop::save(app, "later_digest_day", json!(day)) {
            eprintln!("[aqt desktop] could not save the digest date: {error}");
        }
        dispatch(app, &machine, vec![Notice::Digest(count)]);
    }
}

fn focused(app: &AppHandle) -> bool {
    app.get_webview_window("main").is_some_and(|window| {
        window.is_visible().unwrap_or(false) && !window.is_minimized().unwrap_or(false)
            && window.is_focused().unwrap_or(false)
    })
}

fn dispatch(app: &AppHandle, source: &Machine, mut notices: Vec<Notice>) {
    if notices.is_empty() || !enabled(app) {
        return;
    }
    let state = app.state::<State>();
    let lang = {
        let mut attention = state.0.lock().unwrap();
        if attention.prefs.paused() {
            notices.retain(Notice::critical);
        }
        if notices.is_empty() {
            return;
        }
        if !attention.language_ready {
            attention.pending.push((source.clone(), notices));
            return;
        }
        attention.lang
    };
    let urgent = notices.iter().any(|notice| !matches!(notice, Notice::Digest(_)));
    let is_focused = focused(app);
    if let Some(window) = app.get_webview_window("main") {
        if is_focused {
            if urgent {
                let _ = window.eval("window.aqtBlink?.()");
            }
            // A person explicitly requested the practice notification from this window.
            notices.retain(Notice::practice);
        } else if urgent && (!tray::has_tray() || window.is_visible().unwrap_or(false)) {
            let _ = window.request_user_attention(Some(UserAttentionType::Informational));
        }
    }
    if notices.is_empty() {
        return;
    }
    let (app, source) = (app.clone(), source.clone());
    std::thread::spawn(move || {
        for notice in notices {
            let target = Target { machine: source.clone(), path: notice.path() };
            show(&app, lang, &notice, target);
        }
    });
}

fn show(app: &AppHandle, lang: Language, notice: &Notice, target: Target) {
    #[cfg(target_os = "macos")]
    {
        static NAMED: std::sync::Once = std::sync::Once::new();
        NAMED.call_once(|| {
            let _ = notify_rust::set_application(&app.config().identifier);
        });
    }
    let title = notice.title(lang);
    let title = target.machine.as_ref().map_or_else(|| title.clone(), |machine| format!("{machine}: {title}"));
    let mut note = notify_rust::Notification::new();
    note.summary(&title)
        .body(lang.text("Open AQT to review.", "Öffne AQT zum Ansehen."))
        .appname("Agent Quality Toolkit")
        .action("default", lang.text("Show", "Anzeigen"));
    #[cfg(target_os = "linux")]
    note.icon("aqt-desktop");
    #[cfg(target_os = "windows")]
    note.app_id(&app.config().identifier);
    #[cfg(not(target_os = "macos"))]
    if notice.critical() {
        note.urgency(notify_rust::Urgency::Critical);
    }
    match note.show() {
        #[cfg(not(target_os = "macos"))]
        Ok(shown) => {
            let app = app.clone();
            std::thread::spawn(move || {
                shown.wait_for_action(|action| {
                    if action == "default" {
                        on_main(&app, move |app| target.open(app, "notification"));
                    }
                });
            });
        }
        #[cfg(target_os = "macos")]
        Ok(shown) => {
            *RECENT.lock().unwrap() = Some((std::time::Instant::now(), target));
            drop(shown);
        }
        Err(error) => eprintln!("[aqt desktop] could not show a notification: {error}"),
    }
}

// Notification Center may only activate the app. Use the newest route during that short activation window.
#[cfg(target_os = "macos")]
static RECENT: Mutex<Option<(std::time::Instant, Target)>> = Mutex::new(None);

#[cfg(target_os = "macos")]
pub fn activation(app: &AppHandle) -> bool {
    let recent = RECENT.lock().unwrap().take();
    if let Some((_, target)) = recent.filter(|(sent, _)| sent.elapsed() <= Duration::from_secs(5)) {
        target.open(app, "notification");
        true
    } else {
        false
    }
}

#[cfg(target_os = "macos")]
pub fn clear_activation() {
    RECENT.lock().unwrap().take();
}

#[cfg(test)]
mod tests {
    use super::*;

    fn item(id: &str, lane: &str, key: &str, state: &str) -> Case {
        Case::read(&json!({ "id": id, "lane": lane, "key": key, "state": state })).unwrap()
    }

    #[test]
    fn queue_compares_id_state_and_lane() {
        let mut queue = Queue::default();
        let prepared = item("action:1", "now", "action_prepared", "prepared:1");
        let later = item("quarantine:1", "later", "case_warned", "warned");
        let status = item("gate:0:plan", "status", "gate", "no_go");
        assert!(queue.replace(vec![later.clone(), status], 0, false).is_empty());
        assert!(matches!(&queue.replace(vec![prepared.clone(), later.clone()], 1, false)[..],
            [Notice::Case(case)] if case.id == prepared.id));
        assert!(queue.replace(vec![prepared, later.clone()], 1, false).is_empty());
        let unknown = item("action:1", "now", "action_unknown", "unknown:3");
        assert!(matches!(&queue.replace(vec![unknown.clone(), later.clone()], 1, false)[..],
            [Notice::Case(case)] if case.state == "unknown:3"));
        let mut urgent = later;
        urgent.lane = Lane::Now;
        assert!(matches!(&queue.replace(vec![unknown, urgent], 2, false)[..],
            [Notice::Case(case)] if case.id == "quarantine:1"));
    }

    #[test]
    fn startup_and_four_new_cases_have_one_summary_each() {
        let mut queue = Queue::default();
        let cases: Vec<_> = (1..=6).map(|id| item(&format!("quarantine:{id}"), "now", "case_held", "held")).collect();
        assert!(matches!(&queue.replace(cases[..2].to_vec(), 2, false)[..],
            [Notice::Summary { count: 2, waiting: true, critical: false }]));
        assert!(matches!(&queue.replace(cases.clone(), 6, false)[..],
            [Notice::Summary { count: 4, waiting: false, critical: false }]));
        assert!(queue.replace(cases, 6, false).is_empty());
    }

    #[test]
    fn pause_preserves_integrity_and_resume_summarizes_waiting_cases() {
        let mut queue = Queue::default();
        let held = item("quarantine:1", "now", "case_held", "held");
        let down = item("trail:writer_down", "now", "writer_down", "paused");
        assert!(queue.replace(vec![held.clone(), down.clone()], 2, true).is_empty());
        let broken = item("trail:trail_broken", "now", "trail_broken", "broken:1");
        let alerts = queue.replace(vec![held, down, broken], 3, true);
        assert!(matches!(&alerts[..], [Notice::Case(case)] if case.key == "trail_broken"));
        assert!(alerts[0].critical());
        assert!(matches!(&queue.waiting()[..], [Notice::Summary { count: 3, waiting: true, critical: true }]));
    }

    #[test]
    fn a_writer_for_another_log_is_not_called_paused() {
        let other = item("trail:writer_down", "now", "writer_down", "other");
        assert_eq!(other.title(Language::English), "Recording does not reach this log");
        assert_eq!(other.title(Language::German), "Aufzeichnung erreicht dieses Protokoll nicht");
        assert_eq!(item("trail:writer_down", "now", "writer_down", "paused").title(Language::English), "Recording is paused");
    }

    #[test]
    fn digest_is_once_per_local_day_and_respects_disable_pause_and_seen() {
        let time = Local::now().date_naive().and_hms_opt(19, 0, 0).unwrap().and_local_timezone(Local).unwrap();
        let mut prefs = Preferences::default();
        assert!(!prefs.digest_due(time, 3));
        prefs.digest = true;
        assert!(!prefs.digest_due(time.with_hour(17).unwrap(), 3));
        assert!(!prefs.digest_due(time, 0));
        assert!(prefs.digest_due(time, 3));
        prefs.pause_until = time.timestamp() + 3600;
        assert!(!prefs.digest_due(time, 3));
        prefs.pause_until = 0;
        prefs.last_digest = Some(time.date_naive().num_days_from_ce());
        assert!(!prefs.digest_due(time, 3));
        assert!(prefs.digest_due(time.checked_add_days(Days::new(1)).unwrap(), 3));
    }

    #[test]
    fn icon_priority_and_later_acknowledgement() {
        let mut queue = Queue::default();
        assert_eq!(queue.icon(false, false), TrayState::Quiet);
        let later = item("quarantine:1", "later", "case_warned", "warned");
        queue.replace(vec![later.clone()], 0, false);
        assert_eq!(queue.icon(false, false), TrayState::Later);
        assert_eq!(queue.icon(true, false), TrayState::Paused);
        queue.seen_later.insert(later.id.clone(), later.state.clone());
        assert_eq!(queue.unseen_later(), 0);
        assert_eq!(queue.icon(false, false), TrayState::Quiet);
        let down = item("trail:writer_down", "status", "writer_down", "waiting");
        let held = item("quarantine:2", "now", "case_held", "held");
        queue.replace(vec![later, down, held.clone()], 1, true);
        assert_eq!(queue.icon(true, false), TrayState::NeedsYou);
        let down = item("trail:writer_down", "now", "writer_down", "paused");
        queue.replace(vec![down, held], 2, false);
        assert_eq!(queue.icon(true, true), TrayState::Fault);
        queue.unreachable = true;
        assert_eq!(queue.icon(true, true), TrayState::Unreachable);
        assert_eq!(Queue::default().icon(false, true), TrayState::ReadOnly);
    }

    #[test]
    fn notification_opens_overview_if_the_machine_changed() {
        let machine = Some("Test & build".into());
        let target = Target { machine: machine.clone(), path: "/case/quarantine:1".into() };
        assert_eq!(target.destination(&machine), "/case/quarantine:1");
        assert_eq!(target.destination(&None), "/?notification-machine=Test+%26+build");
    }

    #[test]
    fn notification_uses_only_kind_host_and_project() {
        let value = json!({"id": "quarantine:1", "lane": "now", "key": "case_held", "state": "held",
            "title": "private title", "detail": "private text",
            "args": {"source": "news.example", "project_name": "Test project", "text": "held content"}});
        let case = Case::read(&value).unwrap();
        assert_eq!(case.title(Language::English), "Held page from news.example · Test project");
        assert_eq!(case.title(Language::German), "Zurückgehaltene Seite von news.example · Test project");
        let mut unsafe_host = value.clone();
        unsafe_host["args"]["source"] = json!("https://news.example/private?token=SECRET");
        assert_eq!(Case::read(&unsafe_host).unwrap().title(Language::English), "Held page · Test project");
        let practice = item("quarantine:2", "now", "case_practice", "held");
        assert_eq!(practice.title(Language::English), "Practice case");
        assert_eq!(practice.title(Language::German), "Übungsfall");
        assert_eq!(practice.path(), "/case/quarantine:2");
        let lost = item("activity:s-20260101-000000-123456789abc", "now", "observation_interrupted", "lost");
        assert_eq!(lost.path(), "/activity/s-20260101-000000-123456789abc");
    }
}
