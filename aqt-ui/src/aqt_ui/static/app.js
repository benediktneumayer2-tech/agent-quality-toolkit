// aqt-ui front end: plain ES module, no build step.
// Every piece of data is put into the page with textContent or attributes, never as markup,
// because evidence (quarantined pages, reasons, excerpts) is untrusted. All text goes through
// vis(), which shows hidden characters (bidi controls, zero-width characters, ...) as <U+XXXX>.
import { DE, GLOSSARY, NEEDS, REASONS_DE, REFUSALS_DE, STEPS_DE } from "./i18n.js";
import { initMachines, machineLine, machineName, machinesPart, onMachine, pageLoaded, relabelMachines, remoteFolderLabel,
  setupPicker, unknownBox, unknownText } from "./machines.js";
import { MESSAGES } from "./messages.js";
import { deskState, laneOf } from "./state.js";
import { HARNESSES, SESSION_ID, START_KEYS, WORDS as AW, baseName, burstOutcome, burstWords, commandText, connectionOutcome, contentStored, countedSummary,
  defaultGrants, depths, diffLines, durationWords, exitUnknown, fileOutcome, foldRows, grantLines, grantNotes, grantRefusalWords, groupOutcome,
  harnessName, harnessesOn, isBackground, isDirect, laneRows, mergeEvents, observedLevel, observedWords, observesEveryStart, pinnedFiles, pinnedReads,
  placeOf, platformOf, programOf, programOutcome, readPlaceWords, readsByProgram, readsKnown, readsRecorded, readsWords, runsLaterWhy, secretName,
  sessionEventWords, startWords, startedByAqt, stateWords, toolWords } from "./activity.js";
import { vis } from "./text.js";

// ---- language: English by default, German on request; the choice stays in this browser ------------
let LANG = "en";
// the stored choice; without one, the system's language (German or English)
try { const kept = localStorage.getItem("aqt-ui-lang"); if (kept === "de" || (kept === null && /^de\b/i.test(navigator.language || ""))) LANG = "de"; } catch (e) { /* storage blocked: stay English */ }
// t('English words {n}', { n: 3 }): the German entry when German is chosen, else the English words.
function t(text, vars) {
  const out = (LANG === "de" && DE[text]) || text;
  return vars ? out.replace(/\{(\w+)\}/g, (all, key) => (vars[key] === undefined || vars[key] === null ? all : String(vars[key]))) : out;
}
// ---- sentences of the tools: the server sends the English text and, next to it, its message code and
// parameters (aqt_evidence.Text). msg() shows the German from messages.js; it falls back to the English
// it was sent when the code is unknown, or when the English template filled with the parameters is not
// exactly that text (then the code does not describe it). A stored sentence comes without parameters:
// its code is then a family (a code prefix) and the entry whose English template it matches is used.
function pyText(value) {          // a parameter as Python's str() wrote it into the English sentence
  return value === null || value === undefined ? "None" : value === true ? "True" : value === false ? "False" : String(value);
}
function isCoded(value) { return !!value && typeof value === "object" && typeof value.code === "string"; }
function render(code, args, lang) {
  const values = args || {};
  if (code === "aqt.join") {
    const parts = (values.items || []).map((item) => (isCoded(item) ? render(item.code, item.args, lang) : pyText(item)));
    return parts.includes(null) ? null : parts.join(values.sep ?? ", ");
  }
  const entry = MESSAGES[code];
  if (!entry) return null;
  let failed = false;
  const out = entry[lang].replace(/\{(\w+)\}/g, (all, name) => {
    const value = values[name];
    if (!(name in values) || Array.isArray(value)) { failed = true; return all; }
    if (!isCoded(value)) return pyText(value);
    const inner = render(value.code, value.args, lang);
    if (inner === null) failed = true;
    return inner || "";
  });
  return failed ? null : out;
}
function recognise(family, english) {
  const group = family.split(".").slice(0, 2).join(".") + ".";
  const plain = (value) => {        // a parameter that is itself a fixed sentence of the group ("unknown source")
    const found = Object.keys(MESSAGES).find((c) => c.startsWith(group) && MESSAGES[c].en === value && !/\{\w+\}/.test(value));
    return found ? { code: found, args: {} } : value;
  };
  for (const [code, entry] of Object.entries(MESSAGES)) {
    if (!code.startsWith(family)) continue;
    const names = [];
    const pattern = entry.en.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\\\{(\w+)\\\}/g, (all, name) => { names.push(name); return "(.*?)"; });
    const found = new RegExp(`^${pattern}$`, "s").exec(english);
    if (found) return { code, args: Object.fromEntries(names.map((name, i) => [name, plain(found[i + 1])])) };
  }
  return null;
}
function msg(code, args, english) {
  const text = english === null || english === undefined ? "" : String(english);
  if (LANG !== "de" || !code || !text) return text;
  let found = { code, args };
  if (args === null || args === undefined) {
    found = MESSAGES[code] && !/\{\w+\}/.test(MESSAGES[code].en) ? { code, args: {} } : recognise(code, text);
    if (!found) return text;
  }
  if (render(found.code, found.args, "en") !== text) return text;
  return render(found.code, found.args, "de") ?? text;
}
// obj[name] in the chosen language, with its code and parameters from obj[name + "_code" / "_args"].
function msgOf(obj, name) {
  if (!obj) return "";
  return (LANG === "de" && obj[`${name}_de`]) || msg(obj[`${name}_code`], obj[`${name}_args`], obj[name]);
}
// A list of sentences with their codes (the {name}_codes field beside it).
function msgList(list, codes) { return (list || []).map((text, i) => (codes && codes[i] ? msg(codes[i].code, codes[i].args, text) : text)); }
// A code word of a tool (validate kinds, chain status ...) in German, else the code itself.
function codeWord(prefix, value) {
  const entry = LANG === "de" && value ? MESSAGES[`${prefix}${value}`] : null;
  return entry ? entry.de : value;
}

function setLang(lang) {
  LANG = lang === "de" ? "de" : "en";
  try { localStorage.setItem("aqt-ui-lang", LANG); } catch (e) { /* not remembered; works for this page */ }
  shellLabels();
  renderTopbar();
  desktopLanguage();
  route();
}

// Navigation: three first-level pages in a row under the header (Overview, Sessions, Log), and behind More the rare pages
// (Projects, Settings, Help). Case pages (/case/<id>), change pages (/change/<project>/<plan>), a project (/projects/<n>),
// a session (/activity/<id>) and one part of the Log (/log/<part>) are pushed pages with a back key. The first-run setup
// is /welcome.
const AREAS = [
  { id: "home", path: "/", label: "Overview" },
  { id: "sessions", path: "/sessions", label: "Sessions" },
  { id: "log", path: "/log", label: "Log" },
];
const PROJECTS = { id: "projects", path: "/projects", label: "Projects" };
const SETTINGS = { id: "settings", path: "/settings", label: "Settings" };
const WELCOME = { id: "welcome", path: "/welcome", label: "Set up AQT" };
const HELP = { id: "help", path: "/help", label: "Help" };
// The views of 0.2, 0.3 and 0.3's Records and Activity, and where they are now: old bookmarks and links keep working
// (with their query). Every other /records/<part> address goes to /log/<part> (see route).
const MOVED = { "/health": "/settings", "/trail": "/log/trail", "/quarantine": "/log/held",
  "/signatures": "/log/signatures", "/capa": "/log/deviations", "/qualifications": "/log/qualifications",
  "/evidence": "/log", "/evidence/trail": "/log/trail", "/evidence/quarantine": "/log/held",
  "/evidence/signatures": "/log/signatures", "/evidence/capa": "/log/deviations",
  "/evidence/qualifications": "/log/qualifications", "/evidence/export": "/log", "/changes": "/projects",
  "/records": "/log", "/records/sessions": "/sessions", "/activity": "/sessions" };
const S = { csrf: "", mode: null, overview: null, view: "home", installed: {}, install: {}, setup: null, features: {} };
// The optional quality process (deviations, corrective actions, qualification, the signed log review): off unless the
// core says it is on (GET /api/session: features.quality_module). Off, none of its cases, pages or words show.
function moduleOn() { return !!(S.features && S.features.quality_module); }
const MODULE_KEYS = /^(capa_|qualification_|review_due$|review_params$)/;
const MODULE_CASES = /^(capa|qualification):|^trail:review_(due|params)$/;
function moduleItem(item) { return MODULE_KEYS.test(String(item.key || "")) || MODULE_CASES.test(String(item.id || "")); }
// The queue of the Overview without the module's cases while it is off (the core leaves them out too).
function needsOf(data) { const all = (data && data.needs) || []; return moduleOn() ? all : all.filter((x) => !moduleItem(x)); }
// the command that adds a package to this installation (the server knows how it was installed)
function installOf(pkg) { return S.install[pkg] || `pip install ${pkg}`; }
const TEXT_ATTRS = new Set(["title", "aria-label", "placeholder"]);
const $ = (id) => document.getElementById(id);

// ---- DOM helper: text and attributes only ---------------------------------------------------
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = vis(value);
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : TEXT_ATTRS.has(key) ? vis(value) : String(value));
  }
  append(el, children);
  return el;
}
function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.appendChild(child instanceof Node ? child : document.createTextNode(vis(child)));
  }
  return el;
}
// Native Element.append() would turn null into the text "null"; put() skips empty children.
function put(el, ...children) { return append(el, children); }
function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
function announce(text) { const live = $("live"); clear(live); setTimeout(() => { live.textContent = vis(text); }, 30); }

// A role by its label ("quality-manager" -> "Quality manager"); a role typed in your own words stays as it is.
const ROLE_WORDS = { developer: "Developer", "quality-manager": "Quality manager", reviewer: "Reviewer" };
function roleWord(role) { return role ? t(ROLE_WORDS[role] || role) : t("no role"); }
// The singular or the plural sentence, by n.
function tn(n, one, many, vars) { return t(n === 1 ? one : many, { n, ...(vars || {}) }); }
// Why decisions are off, in words a person reads first; the technical reason goes under "Details".
function readOnlyWords(mode) {
  if (!mode) return "";
  if (mode.explicit) return t("This window was started read-only on purpose.");
  if ((mode.markers || []).length || mode.harness) return t("AQT was opened by an AI agent. So that no agent can ever sign in your name, this window is read-only.");
  return t("AQT could not confirm that a person opened it, so this window is read-only.");
}
function readOnlyNotice(mode, then) {
  return h("div", { class: "off" }, h("p", {}, h("strong", { text: `${t("Read-only")}. ` }), readOnlyWords(mode), then ? ` ${then}` : ""),
    mode && mode.reason ? h("details", { class: "tech" }, h("summary", { text: t("Details") }), h("p", { class: "small muted break", text: mode.reason })) : null);
}

// ---- formatting --------------------------------------------------------------------------------
function fmtTime(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  if (isNaN(d)) return String(iso);
  const date = d.toLocaleDateString("sv-SE");
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const tz = new Intl.DateTimeFormat("en-GB", { timeZoneName: "short" }).formatToParts(d).find((p) => p.type === "timeZoneName");
  return `${date} ${time} ${tz ? tz.value : ""}`.trim();
}
function ago(iso) {
  if (!iso) return t("never");
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (isNaN(s)) return String(iso);
  if (s < 90) return t("just now");
  if (s < 5400) return t("{n} min ago", { n: Math.round(s / 60) });
  if (s < 172800) return t("{n} h ago", { n: Math.round(s / 3600) });
  return t("{n} days ago", { n: Math.round(s / 86400) });
}
function short(hash, n = 12) {
  if (!hash) return "–";
  const value = String(hash).replace(/^sha256:/, "");
  return value.length > n ? value.slice(0, n) + "…" : value;
}
function num(n) { return n === null || n === undefined ? "–" : Number(n).toLocaleString(LANG === "de" ? "de-DE" : "en-US"); }
// Test counts of a receipt in words: "2 of 2 passed (pytest)".
function countsText(c) {
  if (!c || typeof c !== "object") return "";
  const parts = [];
  if (c.total !== undefined && c.passed !== undefined) parts.push(t("{passed} of {total} passed", c));
  else if (c.passed !== undefined) parts.push(t("{passed} passed", c));
  if (c.failed) parts.push(t("{n} failed", { n: c.failed }));
  if (c.errors) parts.push(t("{n} errors", { n: c.errors }));
  if (c.skipped) parts.push(t("{n} skipped", { n: c.skipped }));
  return parts.join(", ") + (c.source ? ` (${c.source})` : "");
}

const ICON = { pass: "✓", warn: "!", fail: "✕", info: "●", neutral: "○" };
function st(kind, word) {
  return h("span", { class: `st ${kind}` }, h("span", { class: "ico", "aria-hidden": "true", text: ICON[kind] || "○" }), word);
}
const STATUS_KIND = {
  pass: "pass", intact: "pass", valid: "pass", go: "pass", released: "pass", effective: "pass", succeeded: "pass",
  approved: "pass", running: "pass", closed: "neutral",
  warn: "warn", warned: "warn", expiring: "warn", manual_verify_required: "warn", prepared: "warn", pending: "info",
  unverified: "info", problems: "warn", missing: "warn", unknown: "warn", expired: "fail", open: "warn", changed: "fail",
  fail: "fail", broken: "fail", held: "fail", threat: "fail", "no-go": "fail", invalid: "fail", invalidated: "fail",
  revoked: "fail", "unknown-signer": "warn", "unknown-key": "warn", unbound: "warn", unconfirmed: "warn", triggered: "fail", rejected: "neutral", "not-effective": "fail",
  failed: "fail", stale: "warn", ok: "pass", fresh: "pass", signed: "pass", "signed-verified": "pass", implemented: "info",
  "awaiting-approval": "warn", unsigned: "warn", planned: "info", cancelled: "neutral", critical: "fail", major: "warn", minor: "info",
};
// A refusal code in words (the server sends the English words), or "" for a code without words.
function refusalWords(code, english) {
  return (LANG === "de" && (REFUSALS_DE[code] || (MESSAGES[`refusal.${code}`] || {}).de)) || english || "";
}
// A status word: its colour comes from the English key, the word shown from the chosen language.
function stWord(word, label) {
  const key = String(word || "").toLowerCase();
  return st(STATUS_KIND[key] || "neutral", label || t(String(word || "–")));
}
function hashButton(value, n) {
  if (!value) return h("span", { class: "muted", text: "–" });
  return h("button", {
    class: "hash", type: "button", title: `${value} (${t("click to copy")})`,
    onclick: () => { navigator.clipboard?.writeText(String(value)).then(() => announce(t("Copied")), () => {}); },
  }, short(value, n));
}
// A block of stored text (JSON, a prompt) that can scroll by itself: reachable with Tab, named for screen readers.
function textBlock(cls, label, text) { return h("pre", { class: cls, tabindex: "0", role: "region", "aria-label": label, text }); }
function kv(pairs) {
  return h("dl", { class: "kv" }, pairs.filter(Boolean).map(([k, v]) => [h("dt", { text: k }), h("dd", {}, v ?? "–")]));
}
function inspSection(title, ...children) { return h("section", { class: "insp-section" }, title ? h("h3", { text: title }) : null, children); }
function empty(title, text) { return h("div", { class: "empty" }, h("strong", { text: title }), text ? h("span", { text }) : null); }
function errorBox(error) {
  const box = h("div", { class: "error-box", role: "alert" }, (error.data && error.data.message_code ? msgOf(error.data, "message") : error.message) || String(error));
  if (error.data && error.data.install) put(box, h("div", { class: "small" }, t("Install:"), " ", h("code", { text: error.data.install })));
  return box;
}

// ---- API ----------------------------------------------------------------------------------------
// Two ways to the same API. In the desktop app (aqt-desktop) there is no web server: the page hands each
// request to the app, which passes it to the AQT core over stdin/stdout and returns the core's answer
// (status, content type and body), so no session key or cookie is needed. In a browser the page asks the
// aqt ui server with fetch.
const APP = window.__TAURI__ ? window.__TAURI__.core : null;
async function core(method, path, body) {
  try {   // /api/session: what the core said when it started (its ready event)
    if (path === "/api/session") return { status: 200, body: await APP.invoke("core_session") };
    return await APP.invoke("core_request", { method, path, body: body === undefined ? null : body });
  } catch (reason) {
    // {message, sent}: a request that reached the core (or its SSH connection) and got no answer may have been
    // carried out; the app never sends it again, and the page says so (machines.js)
    const unknown = !!(reason && reason.sent) && method === "POST";
    const said = t("The AQT core does not answer: {reason}", { reason: (reason && reason.message) || String(reason) });
    throw Object.assign(new Error(unknown ? `${said}. ${unknownText()}` : said), { unknown });
  }
}
function answered(answer) { return answer.status >= 200 && answer.status < 300; }
// The session key: handed over once by the login page (a meta tag), then kept in this tab's
// sessionStorage, which other ports of 127.0.0.1 cannot read. Every API request carries it.
function sessionKey() {
  const meta = document.querySelector('meta[name="aqt-csrf"]');
  if (meta && meta.content) {
    const key = meta.content;
    meta.remove();
    try { sessionStorage.setItem("aqt-ui-key", key); } catch (e) { /* storage blocked: kept for this page only */ }
    if (location.pathname === "/login") history.replaceState(null, "", "/");
    return key;
  }
  try { return sessionStorage.getItem("aqt-ui-key") || ""; } catch (e) { return ""; }
}
async function api(path) {
  if (APP) {
    const answer = await core("GET", path);
    const data = answer.body ?? { message: answer.text || `HTTP ${answer.status}` };
    if (!answered(answer)) throw Object.assign(new Error(msgOf(data, "message") || `HTTP ${answer.status}`), { status: answer.status, data });
    return data;
  }
  const response = await fetch(path, { headers: { Accept: "application/json", "X-AQT-CSRF": S.csrf }, credentials: "same-origin" });
  const data = await response.json().catch(() => ({ message: `HTTP ${response.status}` }));
  if (!response.ok) throw Object.assign(new Error(msgOf(data, "message") || `HTTP ${response.status}`), { status: response.status, data });
  return data;
}
async function post(path, body) {
  if (APP) {
    const answer = await core("POST", path, body || {});
    return { status: answer.status, data: answer.body ?? { ok: false, message: answer.text || `HTTP ${answer.status}` } };
  }
  const response = await fetch(path, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-AQT-CSRF": S.csrf, Accept: "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await response.json().catch(() => ({ ok: false, message: `HTTP ${response.status}` }));
  return { status: response.status, data };
}
// A file from the API, saved through a blob link (a plain link would lack the session key); in the app,
// through the system's save dialog.
async function download(path, fallbackName) {
  if (APP) {
    const answer = await core("GET", path);
    if (!answered(answer)) throw new Error((answer.body && answer.body.message) || answer.text || `HTTP ${answer.status}`);
    const text = answer.text ?? (answer.base64 === undefined ? JSON.stringify(answer.body, null, 2) : null);
    try {
      await APP.invoke("save_file", { name: answer.filename || fallbackName, text, base64: answer.base64 ?? null });
    } catch (reason) { throw new Error(String(reason)); }
    return;
  }
  const response = await fetch(path, { headers: { "X-AQT-CSRF": S.csrf }, credentials: "same-origin" });
  if (!response.ok) {
    const data = await response.json().catch(() => ({ message: `HTTP ${response.status}` }));
    throw new Error(data.message || `HTTP ${response.status}`);
  }
  const named = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "");
  const url = URL.createObjectURL(await response.blob());
  const link = h("a", { href: url, download: (named && named[1]) || fallbackName, hidden: true });
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
function downloadButton(path, name, label, cls) {
  const out = h("span", { class: "small", "aria-live": "polite" });
  const button = h("button", { class: cls || "btn small", type: "button", text: label, onclick: async () => {
    clear(out);
    button.disabled = true;
    try { await download(path, name); } catch (error) { put(out, " ", h("span", { class: "result refused", text: String(error.message || error) })); }
    finally { button.disabled = false; }
  } });
  return h("span", {}, button, out);
}

// ---- shell: one header (back key or the AQT mark, one status readout, the REC lamp, More) ----------
// No rail and no top-level tabs: the rare pages sit behind More, each with one sentence saying when you
// would go there. Icons come from the sprite that icons.js puts into the page (<use href="#i-name">).
const SVG_NS = "http://www.w3.org/2000/svg";
function icon(name, cls) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", cls ? `ic ${cls}` : "ic");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.appendChild(use);
  return svg;
}
function shellLabels() {
  document.documentElement.lang = LANG;
  $("skip").textContent = vis(t("Skip to content"));
  $("mark").setAttribute("aria-label", t("AQT: Overview"));
  $("more-btn").setAttribute("aria-label", t("More"));
  $("more").setAttribute("aria-label", t("More"));
  $("tabs").setAttribute("aria-label", t("Pages"));
  relabelMachines();
  $("status-pill").setAttribute("aria-label", t("Status"));
  inspector().setAttribute("aria-label", t("Details"));
  $("lang-label").textContent = vis(t("Language"));
  const lang = $("lang");
  lang.value = LANG;
  lang.setAttribute("aria-label", t("Language"));
  renderBack();
  renderTabs();
  renderMore();
}
// The three first-level pages, in a row under the header: the one shown is pressed. Hidden during the first run.
function renderTabs() {
  const bar = clear($("tabs"));
  bar.hidden = S.view === "welcome";
  for (const area of AREAS) {
    const here = S.view === area.id;
    put(bar, h("a", { class: "nav-key", href: area.path, "aria-current": here ? "page" : null, "data-area": area.id,
      onclick: (event) => { event.preventDefault(); go(area.path); } },
    h("span", { class: `led ${here ? "lit" : "off"}`, "aria-hidden": "true" }), h("span", { text: t(area.label) })));
  }
}

// The pages behind More: [path, label, icon, the sentence saying when you would go there].
const MORE_PAGES = [
  ["/projects", "Projects", "folder", "Connect a folder, or check that an agent is wired."],
  ["/settings", "Settings", "adjustments-horizontal", "Change how AQT behaves on this computer."],
  ["/help", "Help", "help-circle", "What a word means; which keys work."],
];
const THEME_NAMES = { auto: null, mist: "Mist", "studio-grey": "Studio grey", "night-shift": "Night shift", lagoon: "Lagoon", "cold-steel": "Cold steel" };
// The desktop app's window state (window_state): Slim or Wide, kept on top; null in a browser or when the
// app does not offer it yet.
const SHELL = { state: null };
function moreOpen(open) {
  const menu = $("more");
  const button = $("more-btn");
  if (open === menu.hidden) {
    menu.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    if (open) { renderMore(); menu.querySelector("a, button, select")?.focus(); }
  }
}
function renderMore() {
  const pages = clear($("more-pages"));
  const problems = setupProblems().length;
  const update = S.update && S.update.available && !S.update.ready;
  for (const [path, label, name, when] of MORE_PAGES) {
    const flag = path === "/settings" && (problems || update)
      ? h("span", { class: "led blocked", role: "img", "aria-label": update ? t("Update available") : t("{n} need attention", { n: problems }) }) : null;
    put(pages, h("li", {}, h("a", { class: "more-page", href: path, "aria-current": location.pathname === path ? "page" : null,
      onclick: (event) => { event.preventDefault(); moreOpen(false); go(path); } },
    icon(name), h("span", { class: "more-words" }, h("span", { class: "more-label" }, t(label), flag), h("span", { class: "more-when", text: t(when) })))));
  }
  // the latches of the desktop app's window; hidden in a browser and while the app does not offer them
  const latches = clear($("more-latches"));
  const w = SHELL.state;
  if (APP && w) {
    put(latches, latch(t("Keep on top"), !!w.on_top, w.can_on_top !== false, () => setWindow("set_keep_on_top", { on: !w.on_top })),
      w.can_on_top === false ? h("p", { class: "more-note", text: t("This desktop cannot keep a window on top.") }) : null,
      latch(t("Wide view"), w.mode === "wide", true, () => setWindow("set_window_mode", { mode: w.mode === "wide" ? "slim" : "wide" })));
  }
  const themes = clear($("more-themes"));
  put(themes, h("p", { class: "more-legend", id: "theme-legend", text: t("Appearance") }),
    themeKeys((id) => { renderMore(); $("more").querySelector(`[data-theme-id="${id}"]`)?.focus(); }));
  const foot = clear($("more-foot"));
  put(foot, machineLine() || null, S.overview ? h("span", { text: t("Checked {time}", { time: fmtTime(S.overview.checked_at) }) }) : null);
}
function latch(label, on, enabled, onPick) {
  return h("button", { class: "latch", type: "button", role: "switch", "aria-checked": String(on), disabled: !enabled, onclick: onPick },
    h("span", { class: `led ${on ? "lit" : "off"}` }), h("span", { text: label }));
}
async function setWindow(command, args) {
  try {
    await APP.invoke(command, args);
    SHELL.state = await APP.invoke("window_state");
  } catch (error) { announce(`${t("Not done:")} ${String((error && error.message) || error)}`); }
  renderMore();
}
async function loadWindowState() {
  if (!APP) return;
  try { SHELL.state = await APP.invoke("window_state"); } catch (error) { SHELL.state = null; }
  renderMore();
}
// The back key: up one level (a case or a pushed page goes to the Overview, a change page to its project, a session
// to where it was opened from, else to Sessions; a part of the Log to the Log). The three first-level pages have none.
function backTarget() {
  if (S.page === "change") return S.changeFrom || "/projects";
  if (S.page === "session") return S.activityFrom || "/sessions";
  if (S.page === "record") return "/log";
  if (S.page === "deviation") return moduleOn() ? "/log/deviations" : "/log";
  if (S.page === "project") return "/projects";
  return "/";
}
const BACK_WORDS = { "/sessions": "Sessions", "/projects": "Projects", "/log": "Log", "/log/deviations": "Deviations", "/welcome": "Setup" };
function renderBack() {
  const home = AREAS.some((area) => area.id === S.view) && !S.page;
  $("back").hidden = home;
  $("mark").hidden = !home;
  const target = backTarget();
  $("back-label").textContent = vis(t(BACK_WORDS[target] || (target.startsWith("/projects/") ? "Project" : "Overview")));
}
// The one state behind the readout, the headline, the REC lamp and the status rows (state.js).
function desk() {
  const open = S.overview && S.setupState && setupOpen() && !(S.overview.setup && S.overview.setup.needed);
  const shown = S.overview ? { ...S.overview, needs: needsOf(S.overview) } : S.overview;
  const overview = open ? { ...shown, setup: { ...(shown.setup || {}), needed: true } } : shown;
  return deskState({ overview, problems: setupProblems(), decisions: !!(S.mode && S.mode.decisions),
    projects: S.overview?.project_count ?? (S.projects || []).length, app: !!APP, sessions: S.sessions });
}
// The REC lamp: lit green with "Rec" while recording runs, red with "Rec off" while it does not.
function renderRec(d) {
  const words = t(d.rec.title);
  const known = d.kind !== "checking";
  $("rec-led").className = `led ${!known ? "off" : d.rec.on ? "finished" : "blocked"}`;
  $("rec-word").textContent = vis(t(d.rec.word));
  $("rec").classList.toggle("off", known && !d.rec.on);
  $("rec").setAttribute("title", words);
  $("rec").setAttribute("aria-label", words);
}

// The header's readout, the REC lamp and the read-only note under the header. A broken trail or a stopped
// writer shows as the one notice card on the Overview and as the red REC lamp, not as banners.
function renderTopbar() {
  const d = desk();
  renderReadout(d);
  renderRec(d);
  const ribbon = clear($("ribbon"));
  if (S.mode) {
    ribbon.hidden = S.mode.decisions;
    if (!S.mode.decisions) put(ribbon, h("strong", { text: `${t("Read-only")}. ` }), readOnlyWords(S.mode), " ", t("Open AQT yourself to decide."),
      S.mode.reason ? h("details", { class: "tech inline" }, h("summary", { text: t("Details") }), h("span", { class: "small", text: S.mode.reason })) : null);
  }
}

// ---- the status pill: "Everything in order", or the most important problem with its one fix ---------
// Setup checks that need a look (from GET /api/setup; aqt status's own list).
function setupProblems() {
  const rows = ((S.setup && S.setup.checks) || []).filter((c) => visibleCheck(c, S.setup.checks));
  return rows.filter((c) => c.result === "fail").concat(rows.filter((c) => c.result === "warn" && c.id !== "egress"));
}
// "Where records go" says the writer is down when it is: one cause appears once.
function visibleCheck(row, rows) {
  if (row.id !== "sink" || row.result !== "warn") return true;
  return !(rows || []).some((c) => c.id === "writer" && c.result === "fail");
}
function spoolState(writer) {
  const waiting = writer.spooled ?? 0;
  return writer.spool || { spooled: waiting, waiting, unreadable: 0, refused: 0 };
}
function spoolCount(value) { return value == null ? t("Unknown") : num(value); }
// The spool as Settings counts it: only waiting lines can be filed; unreadable and refused ones are named apart.
function spoolReadings(writer) {
  const spool = spoolState(writer);
  if (spool.error || spool.unreadable || spool.refused) {
    return [[t("Spool"), t("Waiting {waiting} · Unreadable {unreadable} · Refused {refused}", { waiting: spoolCount(spool.waiting),
      unreadable: spoolCount(spool.unreadable), refused: spoolCount(spool.refused) }), "hot"]];
  }
  return [[t("Waiting records"), spoolCount(spool.waiting)]];
}
function writerProblem(writer) {
  return writer.identities ? t("The writer serves trail {writer}. This trail is {local}.", writer.identities)
    : writer.problem || writer.error || "";
}
function pillState() {
  const ov = S.overview;
  if (!ov) return { kind: "info", text: t("Checking…") };
  const setup = ov.setup || {};
  const status = ov.status || {};
  const writer = status.writer;
  const spool = spoolState(writer || {});
  if (setup.needed) return { kind: "warn", text: t("Setup not finished"), fix: t("Continue setup"), path: "/welcome" };
  if (["broken", "changed", "problems"].includes(status.state)) return { kind: "fail", text: t("The log does not verify"), fix: t("See why"), path: `/case/trail:trail_${status.state}` };
  if (writer?.problem) return { kind: "fail", text: writerProblem(writer), fix: t("See details"), path: "/settings#recording" };
  if (status.state !== "missing" && writer && !writer.running) return { kind: "fail", text: t("Recording is paused: the background service (writer) stopped"),
    ...(S.mode?.decisions ? { fix: t("Restart the writer"), apply: "writer" } : {}) };
  if (spool.error || spool.unreadable || spool.refused) return { kind: "warn", text: t(spool.error ? "Spool status unknown" : "Spool needs a look"),
    fix: t("See details"), path: "/settings#recording" };
  if (spool.waiting) return { kind: "warn", text: tn(spool.waiting, "1 record waits outside the log", "{n} records wait outside the log"), fix: t("Move them in"), apply: "spool", path: "/settings" };
  const problem = setupProblems()[0];
  if (problem && problem.id === "command") return { kind: "warn", text: t("Agents can't reach AQT"), fix: t("Fix"),
    install: APP && problem.data && problem.data.in_app === "aqt_command", path: "/settings#check-command" };
  if (problem) return { kind: problem.result === "fail" ? "fail" : "warn", text: `${t(CHECK_WORDS[problem.id] || problem.id)}: ${problem.result === "fail" ? t("needs a fix") : t("needs a look")}`,
    fix: t("Fix"), apply: problem.can_apply ? problem.id : null, path: `/settings#check-${problem.id}` };
  if (status.test_mode) return { kind: "warn", text: t("Test mode is on"), fix: t("See why"), path: "/case/trail:test_mode" };
  return { kind: "pass", text: t("Everything in order") };
}
// The one readout of the header, from the desk state; on a case page its place in the queue ("1 of 2").
function renderReadout(d = desk()) {
  const box = clear($("status-pill"));
  const list = S.overview && S.page === "case" ? caseQueue() : [];
  const at = list.findIndex((x) => x.id === S.caseId);
  // a label with a count is translated without it, so "Not recording · 2" needs one dictionary entry
  const [label, more] = d.readout.split(" · ");
  const setupStepShown = S.view === "welcome" && !S.page && W.step && W.step !== "done" ? stepNumber(W.step) : null;
  const words = at >= 0 ? t("{n} of {total}", { n: at + 1, total: list.length })
    : setupStepShown !== null ? (setupStepShown ? t("Setup {n}/5", { n: setupStepShown }) : t("Setup"))
      : `${t(label, d.readoutVars)}${more ? ` · ${d.count}` : ""}`;
  put(box, h("span", { class: `led ${d.lit && setupStepShown === null ? "blocked" : "off"}` }), h("span", { text: words }));
}
function recorderProblem(data) {
  if (data.reason_code === "recorder_identity") return writerProblem(data);
  return data.reason_code === "recorder_locked" ? t("The log is locked and AQT cannot reach its recorder.") : t("AQT could not start the recorder.");
}
// Apply one setup step and show what happened; returns the answer.
async function applyStep(id) {
  const { status, data } = await post("/api/setup/apply", { check: id });
  const ok = status === 200 && data.ok;
  announce(ok ? t("Done: {what}", { what: t(CHECK_WORDS[id] || id) }) : id === "writer" ? recorderProblem(data)
    : `${t("Not done:")} ${data.error || (data.check && data.check.explanation) || data.message || ""}`);
  await Promise.all([refresh().catch(() => null), loadSetup().catch(() => null)]);
  if (!ok && id !== "writer" && location.pathname !== "/settings") go(`/settings#check-${id}`);
  else if (S.view === "settings") route();
  return { status, data };
}
function commandProblem(data) {
  return msgOf(data, "error") || refusalWords(data.reason_code, data.reason_text) || t("AQT could not install its launcher.");
}
// Use the same guarded setup step from Overview, Settings and the wizard.
async function installCommand() {
  try {
    const { status, data } = await post("/api/setup/apply", { check: "command" });
    S.commandFailure = status === 200 && data.ok ? null : data;
  } catch (error) {
    S.commandFailure = {};
  }
  if (!S.commandFailure) {
    toast(t("The AQT launcher is ready."));
    await loadSetup().catch(() => null);
  } else if (S.homeShown) drawHome();
  if (S.view === "settings") route();
}
// The setup checks (aqt status). Kept in S.setup for the pill and Settings.
async function loadSetup() {
  try { S.setup = await api("/api/setup"); } catch (error) { S.setup = null; throw error; }
  if ($("more").hidden) renderMore();
  renderTopbar();
  if (S.homeShown) drawHome();          // the notice card uses the checks
  return S.setup;
}

const inspector = () => $("inspector");
function setInspector(...children) {
  const el = clear(inspector());
  el.append(h("div", { class: "sheet-head" }, h("strong", { text: t("Details") }),
    h("button", { class: "btn small", type: "button", onclick: closeSheet, text: t("Close") })));
  append(el, children);
  el.classList.remove("closed");
  el.scrollTop = 0;
}
function placeholder(text) {
  const el = clear(inspector());
  el.append(h("div", { class: "placeholder", text }));
  el.classList.add("closed");
}
function closeSheet() { inspector().classList.add("closed"); }

// ---- keyboard: j/k move through the queue, Enter opens a case, n goes to the next case. Escape closes the
// More menu or the details sheet, else goes back one level. Keys never act while a field has the focus.
function typing(el) { return !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)); }
function queueButtons() { return [...document.querySelectorAll(".queue button.case-line")]; }
function moveQueue(step) {
  const list = queueButtons();
  if (!list.length) return false;
  const at = list.indexOf(document.activeElement);
  const next = list[at < 0 ? (step > 0 ? 0 : list.length - 1) : Math.min(list.length - 1, Math.max(0, at + step))];
  next.focus();
  next.scrollIntoView({ block: "nearest" });
  return true;
}
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (document.querySelector("dialog[open]")) return;                 // the signing sheet closes itself
    if (!$("more").hidden) { moreOpen(false); $("more-btn").focus(); return; }
    if (!inspector().classList.contains("closed")) { closeSheet(); return; }
    if (!typing(event.target) && S.view !== "welcome" && (S.view !== "home" || S.page)) { event.preventDefault(); go(backTarget()); }
    return;
  }
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || typing(event.target) || document.querySelector("dialog[open]")) return;
  if ((event.key === "j" || event.key === "k") && S.view === "home" && !S.page) {
    if (moveQueue(event.key === "j" ? 1 : -1)) event.preventDefault();
  } else if (event.key === "n" && (S.view === "home" || S.caseId)) {
    event.preventDefault();
    nextCase();
  }
});

function rowKeys(event) {
  const row = event.currentTarget;
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); row.click(); }
  else if (event.key === "ArrowDown" && row.nextElementSibling) { event.preventDefault(); row.nextElementSibling.focus(); }
  else if (event.key === "ArrowUp" && row.previousElementSibling) { event.preventDefault(); row.previousElementSibling.focus(); }
}
// A table to read, without row selection.
function plainTable(headers, rows) {
  return h("table", { class: "list plain" }, h("thead", {}, h("tr", {}, headers.map((x) => h("th", { scope: "col", text: x })))),
    h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((cell) => (cell instanceof Node && cell.tagName === "TD" ? cell : h("td", {}, cell)))))));
}

// ---- glossary: the everyday word first, the GMP term beside it, two sentences when the pointer rests ----
function gloss(key) {
  const entry = GLOSSARY[key];
  if (!entry) return null;
  return (LANG === "de" && entry.de) || entry.en;
}
let termCount = 0;
// The noun of a term (e.g. "Release" / "Freigabe") with its explanation as a tooltip and as the description a
// screen reader reads on focus.
function termNode(key, text) {
  const g = gloss(key);
  if (!g) return h("span", { text: text || key });
  const id = `term-${++termCount}`;
  return h("span", { class: "term-wrap" }, h("span", { class: "term", tabindex: "0", "data-tip": g.tip, "aria-describedby": id, text: text || g.noun }),
    h("span", { class: "sr-only", id, text: g.tip }));
}
// A value as a shell word: plain when it is safe, else in single quotes.
function sq(value) {
  const text = String(value ?? "");
  return /^[A-Za-z0-9._:/@%+=,-]+$/.test(text) ? text : `'${text.replace(/'/g, "'\\''")}'`;
}

// ---- decision panel ----------------------------------------------------------------------------------
// One component for every human-only action: the choices, each with the one sentence of what it does, and
// a button with a verb and an object. The button opens the signing sheet, the same for every signature.
// command(action) gives the equivalent aqt command ("Show as command"), where one exists.
// onDone(result, action) replaces the default reload after a recorded decision (case pages).
let panelCount = 0;
// Each action: { id, label (its key), icon, consequence, reversible: [icon, words], blocked (why the key is off),
// and either meaning, button, signs (what the person signs, for the pad) or prompt() (copies a request for the
// agent and records nothing) }. bare: the keys and their sentences only, for block 4 of a case page; commands
// then go under the case's Details.
function decisionPanel({ actions, subject, signers, submit, note, fields, noSigners, title, onDone, command, bare }) {
  const box = h("section", { class: bare ? "decision bare" : "decision", "aria-label": title || t("Decision") });
  if (!bare) put(box, h("h3", { text: title || t("Decision") }));
  if (!S.mode || !S.mode.decisions) {
    put(box, readOnlyNotice(S.mode, t("Open AQT yourself to decide.")));
    return box;
  }
  if (actions.some((a) => !a.prompt) && (!signers || !signers.length)) {
    put(box, h("div", { class: "off" }, noSigners || [t("No signing identity is set up yet."), " ", link(t("Set up your identity"), "/welcome")]));
    return box;
  }
  // Nothing is chosen in advance and nothing has the focus: every allowed decision is an equal key with its
  // consequence and whether it can be undone. The key opens the sign pad, the same for every signature.
  const result = h("div", { "aria-live": "polite" });
  const shown = h("div", { class: "as-command", hidden: true });
  const toggle = command && !bare ? h("button", { class: "btn small ghost", type: "button", "aria-expanded": "false", text: t("Show as command") }) : null;
  const showCommands = () => {
    if (!toggle || shown.hidden) return;
    put(clear(shown), h("p", { class: "small muted", text: t("The same decision in a terminal; it asks for your passphrase there.") }),
      actions.filter((a) => !a.prompt).map((a) => { const text = command(a); return text ? [actions.length > 1 ? h("p", { class: "small", text: a.label }) : null, commandLine(text)] : null; }));
  };
  if (toggle) toggle.addEventListener("click", () => {
    shown.hidden = !shown.hidden;
    toggle.setAttribute("aria-expanded", String(!shown.hidden));
    toggle.textContent = vis(shown.hidden ? t("Show as command") : t("Hide the command"));
    showCommands();
  });
  if (fields) fields.addEventListener("input", showCommands);
  const module = h("div", { class: "module" });
  const keys = [];
  for (const a of actions) {
    const key = h("button", { class: "key wide", type: "button", disabled: !!a.blocked }, a.icon ? icon(a.icon) : null, h("span", { class: "key-words", text: a.label }));
    keys.push(key);
    put(module, h("div", { class: "option" }, key,
      a.blocked ? h("p", { class: "blocked-line", text: a.blocked }) : null,
      a.consequence ? h("p", { class: "conseq", text: a.consequence }) : null,
      a.reversible ? h("p", { class: "rev" }, icon(a.reversible[0], "s"), h("span", { text: a.reversible[1] })) : null));
    key.addEventListener("click", async () => {
      if (a.prompt) { await copyText(a.prompt(), t("Copied. Paste it into the agent's session and add what to change; nothing was recorded.")); return; }
      clear(result);
      for (const other of keys) other.disabled = true;
      const answer = await signSheet({ action: a, subject, signers, submit, note });
      keys.forEach((other, i) => { other.disabled = !!actions[i].blocked; });
      if (!answer) { key.focus(); return; }
      const { data } = answer;
      const text = `${t("Recorded as {record}", { record: data.record_id || "a record" })}${data.time ? " · " + fmtTime(data.time) : ""}. ${msgOf(data, "message")}`;
      put(result, h("div", { class: "result ok", role: "status", text }));
      announce(text);
      module.remove();                     // the decision is made; show what was recorded
      if (toggle) toggle.remove();
      shown.remove();
      if (fields) fields.remove();
      if (onDone) onDone(data, a);
      else setTimeout(async () => { await refresh(); route(true); }, 600);
      result.scrollIntoView({ block: "nearest" });
    });
  }
  put(box, fields || null, note ? h("p", { class: "rev", text: note }) : null, module, toggle ? h("div", { class: "actions" }, toggle) : null, shown, result);
  return box;
}

// ---- the signing sheet: one dialog for every signature -------------------------------------------------
// It says in one sentence what is signed (the meaning, the subject and a short summary), shows the ID and
// asks for a reason and the passphrase. "What exactly is signed?" opens the content and its hash. A wrong
// passphrase leaves the sheet open with a calm message; the failed attempt is recorded as before. Resolves
// with the answer of a recorded decision, or null when the person cancels. The signer's role stands under
// "What exactly is signed?" only. action.passLabel names the passphrase field ("Current passphrase"), action.newPass
// adds a new passphrase typed twice (sent as new_passphrase), action.extra goes into the screen below the subject.
function signSheet({ action, subject, signers, submit, note }) {
  return new Promise((resolve) => {
    const n = ++panelCount;
    const label = subject.label instanceof Node ? subject.label.textContent : String(subject.label ?? "");
    const select = signers.length > 1 ? h("select", { id: `ss-signer-${n}` }, signers.map((x) => h("option", { value: x.id, text: `${x.name || x.id} · ${x.id}` }))) : null;
    const who = () => signers.find((x) => x.id === (select ? select.value : "")) || signers[0];
    const optional = action.reason === "optional";       // the command's --reason is optional (the investigation)
    const none = action.reason === "none";               // the command has no reason (an action's plan)
    const reason = h("textarea", { id: `ss-reason-${n}`, class: "well", required: !optional, "aria-required": optional ? null : "true", maxlength: "2000", rows: "2" });
    const pass = h("input", { id: `ss-pass-${n}`, class: "well", type: "password", autocomplete: "off", spellcheck: "false", "aria-required": "true", "aria-describedby": `ss-pass-hint-${n} ss-pass-msg-${n}` });
    const eye = h("button", { class: "eye", type: "button", "aria-pressed": "false", "aria-controls": pass.id, "aria-label": t("Show the passphrase") }, icon("eye"));
    eye.addEventListener("click", () => {   // the same field, only its type changes: what was typed stays
      const show = pass.type === "password";
      pass.type = show ? "text" : "password";
      eye.setAttribute("aria-pressed", String(show));
      eye.setAttribute("aria-label", show ? t("Hide the passphrase") : t("Show the passphrase"));
      put(clear(eye), icon(show ? "eye-off" : "eye"));
    });
    const passMessage = h("p", { id: `ss-pass-msg-${n}`, class: "field-message", "aria-live": "assertive" });
    const message = h("div", { "aria-live": "polite" });
    // a record that carries no signature (a confirmation, a CAPA decision) is not called signed
    const signed = !action.unsigned;
    const sign = h("button", { class: "key signal", type: "button" }, icon(signed ? "signature" : "check"), h("span", { class: "key-words", text: action.button }));
    const cancel = h("button", { class: "tbtn", type: "button", text: t("Cancel") });
    const whoLine = h("p", { class: "who" });
    const signerCell = h("dd");
    const reasonCell = h("dd", { class: "keep-lines" });
    const fill = () => {
      const x = who();
      put(clear(whoLine), h("b", { text: x.name || "?" }), h("code", { text: x.id }));
      put(clear(signerCell), `${x.name || "?"} · ${x.id} · ${roleWord(x.role)}`);
      put(clear(reasonCell), reason.value.trim() || "–");
    };
    if (select) select.addEventListener("change", fill);
    reason.addEventListener("input", () => { put(clear(reasonCell), reason.value.trim() || "–"); });
    fill();
    // a new passphrase, typed twice (Replace my key): never kept beyond the pad, like the passphrase
    const minimum = (S.setup && S.setup.passphrase_min) || 12;
    const fresh = action.newPass ? [1, 2].map((i) => h("input", { id: `ss-new${i}-${n}`, class: "well", type: "password", autocomplete: "new-password", spellcheck: "false",
      "aria-required": "true", "aria-describedby": i === 1 ? `ss-new-hint-${n}` : null })) : [];
    const freshFields = fresh.length ? [
      h("div", { class: "field" }, h("label", { class: "legend", for: fresh[0].id, text: t("New passphrase") }), fresh[0],
        h("span", { class: "hint", id: `ss-new-hint-${n}`, text: t("At least {n} characters. Several words work well.", { n: minimum }) })),
      h("div", { class: "field" }, h("label", { class: "legend", for: fresh[1].id, text: t("Type it again") }), fresh[1])] : null;
    const g = gloss(action.meaning);
    const dlg = h("dialog", { class: "sign-pad", "aria-labelledby": `ss-title-${n}`, "aria-describedby": `ss-what-${n}` },
      h("h2", { class: "pad-title", id: `ss-title-${n}`, text: action.label }),
      h("div", { class: "screen au-screen signs", id: `ss-what-${n}` }, h("p", { class: "legend", text: action.legend || (signed ? t("You sign") : t("You confirm")) }),
        h("p", { class: "signs-what" }, action.signs ? action.signs : [g ? termNode(action.meaning) : h("strong", { text: t(action.meaning) }), " ", t("of"), " ", label]),
        h("p", { class: "subject", text: [label, subject.summary].filter(Boolean).join(" · ") }),
        action.facts ? readings(action.facts) : null, action.extra || null),
      select ? h("div", { class: "field" }, h("label", { class: "legend", for: select.id, text: t("Who signs") }), select)
        : h("div", { class: "signer" }, icon("key"), whoLine),
      none ? null : h("div", { class: "field" }, h("label", { class: "legend", for: reason.id, text: t("Reason") }), reason,
        h("span", { class: "hint", text: optional ? t("Optional. Recorded with it.") : signed ? t("Recorded with your signature.") : t("Required. Recorded with your confirmation.") })),
      h("div", { class: "field" }, h("label", { class: "legend", for: pass.id, text: action.passLabel || t("Passphrase") }), h("span", { class: "pass" }, pass, eye),
        h("span", { class: "hint", id: `ss-pass-hint-${n}`, text: t("Used once, never stored.") }), passMessage),
      freshFields,
      h("details", { class: "what-signed" }, h("summary", { class: "tbtn" }, icon("chevron-right", "s"), h("span", { text: signed ? t("What exactly is signed?") : t("What exactly is recorded?") })),
        h("dl", { class: "manifest" },
          h("dt", { text: signed ? t("Signer") : t("Recorded under") }), signerCell,
          action.meaning ? [h("dt", { text: t("Meaning") }), h("dd", {}, g ? `${g.noun} · ` : "", h("code", { text: action.meaning }))]
            : action.record ? [h("dt", { text: t("Record") }), h("dd", {}, h("code", { text: action.record }))] : null,
          h("dt", { text: t("Subject") }), h("dd", { text: label }),
          signed ? [h("dt", { text: t("Content hash") }), h("dd", {}, subject.hash ? h("code", { class: "full-hash", text: subject.hash }) : t("none: the record itself is signed"))] : null,
          none ? null : [h("dt", { text: t("Reason") }), reasonCell],
          h("dt", { text: t("Time") }), h("dd", { text: t("when you press the button, in your time zone") })),
        note ? (typeof note === "string" ? h("p", { class: "small muted", text: note }) : note) : null),
      message,
      h("div", { class: "pad-actions" }, cancel, sign));
    let done = false;
    const finish = (answer) => {
      if (done) return;
      done = true;
      pass.value = "";
      fresh.forEach((field) => { field.value = ""; });
      if (dlg.open) dlg.close();
      dlg.remove();
      resolve(answer);
    };
    const say = (kind, text) => { put(clear(message), h("div", { class: `result ${kind}`, role: "status", text })); message.scrollIntoView({ block: "nearest" }); };
    const wrongPass = (text) => {
      pass.classList.add("invalid");
      pass.setAttribute("aria-invalid", "true");
      put(clear(passMessage), text);
      pass.scrollIntoView({ block: "center" });
      pass.focus();
    };
    pass.addEventListener("input", () => { pass.classList.remove("invalid"); pass.removeAttribute("aria-invalid"); clear(passMessage); });
    sign.addEventListener("click", async () => {
      if (!optional && !none && !reason.value.trim()) { say("stale", t("A reason is required.")); reason.focus(); return; }
      if (!pass.value) { wrongPass(t("Enter your passphrase.")); return; }
      if (fresh.length && fresh[0].value.length < minimum) { say("stale", t("Too short: at least {n} characters ({m} so far).", { n: minimum, m: fresh[0].value.length })); fresh[0].focus(); return; }
      if (fresh.length && fresh[0].value !== fresh[1].value) { say("stale", t("The two entries differ.")); fresh[1].focus(); return; }
      sign.disabled = true;
      const passphrase = pass.value;
      const newPassphrase = fresh.length ? fresh[0].value : null;
      pass.value = "";
      try {
        const { status, data } = await submit(action, { ...(none ? {} : { reason: reason.value.trim() }), passphrase, signer_id: who().id,
          ...(newPassphrase !== null ? { new_passphrase: newPassphrase } : {}) });
        if (data.ok) { finish({ status, data }); return; }
        const said = msgOf(data, "message");
        if (data.reason_code === "auth_failed") { clear(message); wrongPass(t("Wrong passphrase: your key did not unlock. Type it again. This attempt is recorded.")); return; }
        if (status === 409 && action.onStale) { finish(null); action.onStale(said); return; }
        if (status === 400 && data.field && action.onField) { finish(null); action.onField(data.field, said); return; }
        if (status === 409) say("stale", `${t("This changed while you were reading.")} ${said}`);
        else say("refused", `${t("Refused:")} ${refusalWords(data.reason_code, data.reason_text) ? refusalWords(data.reason_code, data.reason_text) + ". " : ""}${said}${data.record_id ? ` (${t("refusal recorded as {record}", { record: data.record_id })})` : ""}`);
      } catch (error) {
        // the decision was sent and no answer came: its outcome is unknown, never retried; a reload shows it
        if (error.unknown) { put(clear(message), unknownBox()); sign.hidden = true; return; }
        say("refused", String(error.message || error));
      } finally {
        sign.disabled = false;
      }
    });
    // A signature is never a side effect of a key in the passphrase field: the signer moves to the button. Enter
    // decides nothing there either; Space or a click signs.
    pass.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
    fresh.forEach((field) => field.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); }));
    sign.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
    cancel.addEventListener("click", () => finish(null));
    dlg.addEventListener("cancel", (event) => { event.preventDefault(); finish(null); });
    document.body.appendChild(dlg);
    dlg.showModal();
    (none ? pass : reason).focus();                       // a field to type into; never the key that records
  });
}

// ---- router ----------------------------------------------------------------------------------------
function go(path, replace) {
  if (replace) history.replaceState(null, "", path); else history.pushState(null, "", path);
  route();
}
window.addEventListener("popstate", () => route());
function query() { return new URLSearchParams(location.search); }
function setQuery(params) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  const text = q.toString();
  history.replaceState(null, "", location.pathname + (text ? "?" + text : ""));
}

function setTitle(text) {
  $("title").textContent = vis(text);
  document.title = vis(`${text} · ${machineName() ? `${machineName()} · ` : ""}${t("AQT quality desk")}`);
}
let currentAddress, renderedLanguage;
async function route(keepInspector) {
  // a prepared action of 0.3's Changes now lives under Log › Approvals; 0.3's Records are the Log
  const moved = location.pathname === "/changes" && new URLSearchParams(location.search).get("tab") === "actions" ? "/log/actions"
    : MOVED[location.pathname] || (location.pathname.startsWith("/records/") ? `/log/${location.pathname.slice("/records/".length)}` : null);
  if (moved) history.replaceState(null, "", moved + location.search + location.hash);
  const path = location.pathname;
  const query = new URLSearchParams(location.search);
  const otherMachine = query.get("notification-machine");
  const forLater = path === "/" && query.get("lane") === "later";
  if (otherMachine !== null) {
    query.delete("notification-machine");
    history.replaceState(null, "", path + (query.size ? `?${query}` : "") + location.hash);
  }
  if (forLater) S.laterOpen = true;
  const part = path.startsWith("/log/") ? RECORDS.find((x) => x.id === path.slice("/log/".length)) : null;
  const page = path.startsWith("/case/") ? "case" : path.startsWith("/change/") ? "change" : path.startsWith("/activity/") ? "session"
    : part ? "record" : DEVIATION_PAGE.test(path) ? "deviation" : /^\/projects\/[0-9]{1,4}$/.test(path) ? "project" : null;
  const area = page === "case" ? AREAS[0] : page === "change" || page === "project" ? PROJECTS : page === "session" ? AREAS[1]
    : page === "record" || page === "deviation" ? AREAS[2]
    : [WELCOME, SETTINGS, HELP, PROJECTS].find((v) => v.path === path) || AREAS.find((v) => v.path === path) || AREAS[0];
  // a part, case or page of the quality process while it is off: one page that says so, with its switch
  let caseOf = "";
  try { caseOf = page === "case" ? decodeURIComponent(path.slice("/case/".length)) : ""; } catch (e) { caseOf = ""; }
  const off = !moduleOn() && ((part && part.module) || page === "deviation" || MODULE_CASES.test(caseOf));
  const address = path + location.search + location.hash;
  const active = document.activeElement;
  const editing = active?.matches("input, textarea, select") || active?.isContentEditable;
  // Background refreshes already update the status and data. Preserve the first run and focused forms
  // until navigation; a new language redraws them.
  const changeLanguage = LANG !== renderedLanguage && (area === WELCOME || active?.id === "lang");
  if (address === currentAddress && (area === WELCOME || editing) && !changeLanguage) return;
  currentAddress = address;
  renderedLanguage = LANG;
  const changed = S.path !== path;
  S.view = area.id;
  S.page = page;
  S.path = path;
  S.homeShown = false;
  if (page !== "case") S.caseId = null;
  if (page !== "change") S.changeFrom = null;
  if (page !== "session") S.activityFrom = null;
  setTitle(off ? t("Switched off") : page === "change" ? t("Change") : page === "session" ? t("Session") : page === "project" ? t("Project")
    : page === "deviation" ? t("Deviation") : part ? t(part.label) : t(area.label));
  const shell = document.querySelector(".shell");
  shell.dataset.page = off ? "off" : page || area.id;
  shell.classList.toggle("no-insp", off || page !== "record");   // a record's details open in a sheet
  moreOpen(false);
  renderBack();
  renderTabs();
  if (S.overview) renderReadout();          // the setup's step leaves the header with the page
  const main = clear($("main"));
  put(main, h("div", { class: "empty", text: t("Loading…") }));
  if (keepInspector !== true) placeholder(t("Select an item to see its details."));
  if (changed) { main.scrollTop = 0; window.scrollTo(0, 0); }
  try {
    await (off ? renderSwitchedOff(main) : page === "case" ? renderCase(main) : page === "change" ? renderChangeRoute(main) : page === "session" ? renderSession(main)
      : page === "deviation" ? renderDeviation(main)
      : page === "record" ? RECORD_RENDER[part.id](main, part) : page === "project" ? renderProject(main) : RENDER[area.id](main));
    if (forLater) main.querySelector(".later-block")?.scrollIntoView({ block: "nearest" });
    if (otherMachine !== null) toast(otherMachine
      ? t("This case is on {machine}. Select it under More to open the case.", { machine: otherMachine })
      : t("This case is on this computer. Select it under More to open the case."));
    if (page && changed && !location.hash) (document.getElementById("case-sentence") || main).focus({ preventScroll: true });
    if (location.hash.startsWith("#check-")) document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: "center" });
    else if (/^#(timestamps|observation|you|recording|notifications|diagnostics)$/.test(location.hash)) document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: "start" });
  } catch (error) {
    put(clear(main), errorBox(error));
  }
}

// ---- Home: the queue --------------------------------------------------------------------------------
const SEVERITY_KIND = { critical: "fail", high: "warn", medium: "info", low: "neutral" };
// Title and detail of a "Needs you" entry in the chosen language (English comes from the server; a session's detail names
// the page by its name in this version, Sessions).
const SESSION_DETAILS = { observation_interrupted: "Open the session to see where observation stopped.",
  session_unobserved: "Under Sessions are the steps the agent reported." };
function needText(item) {
  // a failed log check in plain words; the core's title names the GMP term (ALCOA++), which stays under Details
  if (item.key === "alcoa_fail") return [t("Log check failed: {attribute}", { attribute: t(String((item.args && item.args.attribute) || item.code || "")) }), msgOf(item, "detail")];
  const key = item.key === "session_unobserved" && item.origin === "aqt" ? "session_unobserved_aqt" : item.key;
  if (LANG !== "de" && SESSION_DETAILS[item.key]) return [item.title, SESSION_DETAILS[item.key]];
  const entry = LANG === "de" && NEEDS[key];
  const de = typeof entry === "function" ? entry(item.args || {}) : entry;
  if (!de) return [item.title, msgOf(item, "detail")];
  // Only enumerated words are translated (ALCOA++ attributes, validate kinds and triggers); ids, sources and
  // names are data and stay as they are.
  const word = (key, value) => (key === "kind" ? codeWord("validate.kind.", value)
    : key === "triggers" ? String(value).split(", ").map((x) => codeWord("validate.trigger.", x)).join(", ")
      : key === "attribute" ? t(String(value)) : key === "suspicion" ? t(String(value)) : typeof value === "number" ? num(value) : String(value));
  const fill = (text) => text.replace(/\{(\w+)\}/g, (all, key) => (item.args[key] === undefined ? all : word(key, item.args[key])));
  const detail = de[1] === null ? msgOf(item, "detail") : de[1] === "@reason" ? (REASONS_DE[item.args.reason_code] || item.detail) : fill(de[1]);
  return [fill(de[0]), detail];
}
// The shell applies notification policy. The page refreshes the queue and signals attention in place.
function desktopLanguage() {
  if (APP) APP.invoke("desktop_settings", { change: { language: LANG } }).catch(() => {});
}
if (APP) {
  let queueRefresh = Promise.resolve();
  window.aqtQueue = () => { queueRefresh = refresh().catch(() => {}); };
  window.aqtBlink = () => queueRefresh.then(() => {
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      $("status-pill").querySelector(".led")?.animate([{ opacity: 1 }, { opacity: .2 }, { opacity: 1 }],
        { duration: 420, iterations: 3 });
    }
  });
  desktopLanguage();
}
// ... and whether the app has an update (updates): at start, and from the app when a check finds one.
if (APP) {
  window.aqtUpdate = (status) => { S.update = status; renderMore(); };
  APP.invoke("updates").then(window.aqtUpdate, () => {});
}
// The page of a case: /case/<id> (the id is readable: "quarantine:Q7SEGGW", "plan:0:s01" ...).
function casePath(item) {
  const session = item.id.startsWith("activity:") && item.id.slice("activity:".length);
  if (session && SESSION_ID.test(session)) return `/activity/${session}`;
  return `/case/${encodeURIComponent(item.id).replace(/%3A/gi, ":")}`;
}
// How long a case has been waiting ("waiting for 3 h"), or "" when its start is unknown.
function sinceText(item) {
  const moment = item.since ? new Date(item.since) : null;
  if (!moment || isNaN(moment) || moment.getTime() > Date.now() + 60000) return "";
  const s = Math.max(0, (Date.now() - moment.getTime()) / 1000);
  const length = s < 60 ? t("less than a minute") : s < 5400 ? t("{n} min", { n: Math.round(s / 60) })
    : s < 172800 ? t("{n} h", { n: Math.round(s / 3600) }) : t("{n} days", { n: Math.round(s / 86400) });
  return t("waiting for {length}", { length });
}
// ---- Overview: what needs you now, what can wait, what your agents are doing ---------------------------
// Each queue entry belongs to one lane: now (an agent or the evidence waits for a person), later (it can
// wait) or status (work in progress, nothing to decide); see laneOf in state.js.
function lanes(data) {
  const out = { now: [], later: [], status: [] };
  needsOf(data).forEach((item, index) => {
    const lane = laneOf(item);
    // status: only changes in progress are rows; a short writer or spool pause shows as the REC lamp
    if (lane === "status" && item.key !== "gate") return;
    out[lane].push({ item, index });
  });
  return out;
}
// Where a change in progress stands on Plan, Checks, Review, Gate, Release; the gate's first reason decides.
function stageOf(code) {
  const c = String(code || "");
  if (/^(plan_|approval_|scope_)/.test(c)) return 0;
  if (/^review_/.test(c)) return 2;
  return c === "not_finished" ? 3 : 1;
}
function meter(stage) {
  return h("span", { class: "meter", role: "img", "aria-label": t("Step {n} of 5", { n: stage + 1 }) },
    [0, 1, 2, 3, 4].map((i) => h("i", { class: i < stage ? "on" : i === stage ? "now" : null })));
}
// How long a case has waited, short ("4 min"), or "" when its start is unknown.
function ageShort(item) {
  const moment = item.since ? new Date(item.since) : null;
  if (!moment || isNaN(moment) || moment.getTime() > Date.now() + 60000) return "";
  const s = Math.max(0, (Date.now() - moment.getTime()) / 1000);
  return s < 60 ? t("now") : s < 5400 ? t("{n} min", { n: Math.round(s / 60) })
    : s < 172800 ? t("{n} h", { n: Math.round(s / 3600) }) : t("{n} d", { n: Math.round(s / 86400) });
}
// A light and a glyph, never colour alone: waits for you (hand), later (clock), working (dotted circle), fine (tick).
const STATE_GLYPH = { blocked: "hand-stop", later: "clock", working: "circle-dot", finished: "circle-check" };
function stateMark(kind) {
  return h("span", { class: `state ${kind}`, "aria-hidden": "true" }, h("span", { class: "led" }), icon(STATE_GLYPH[kind]));
}
function caseRow({ item }, lane) {
  const status = lane === "status";
  const subject = status ? "" : subjectOf(item);
  const [title, detail] = status ? [(item.args && item.args.plan) || needText(item)[0], needText(item)[1]] : rowWords(item);
  const age = status ? "" : ageShort(item);
  const row = h("button", { class: "row case-line", type: "button", "data-id": item.id },
    stateMark(lane === "now" ? "blocked" : lane === "later" ? "later" : "working"),
    h("span", { class: "row-main" }, h("span", { class: "row-title" }, subject ? [`${kindName(item)} · `, h("span", { class: "subject", text: subject })] : title),
      detail ? h("span", { class: "row-sub", text: detail }) : null),
    h("span", { class: "row-end" }, age ? h("span", { class: "age", text: age }) : null,
      status ? meter(stageOf(item.args && item.args.reason_code)) : icon("chevron-right")));
  // a change in progress opens its change page; every other row opens its case
  const [, project, ...plan] = item.id.split(":");
  row.addEventListener("click", () => { S.lastRow = item.id; if (status) { S.changeFrom = "/"; go(changePath(project, plan.join(":"))); } else go(casePath(item)); });
  return h("li", {}, row);
}
function laterBlock(entries) {
  const words = [...new Set(entries.map(({ item }) => kindName(item)))].join(" · ");
  const toggle = h("button", { class: "row later", type: "button", "aria-expanded": String(!!S.laterOpen), "aria-controls": "later-list", "data-id": "later" },
    stateMark("later"),
    h("span", { class: "row-main" }, h("span", { class: "row-title" }, t("For later"), " ", h("span", { class: "count-key", text: String(entries.length) })),
      h("span", { class: "row-sub", text: words })),
    h("span", { class: "row-end" }, icon(S.laterOpen ? "chevron-down" : "chevron-right")));
  toggle.addEventListener("click", () => { S.laterOpen = !S.laterOpen; drawHome(); });
  return h("section", { class: "later-block" }, toggle,
    h("ul", { class: "queue later-list", id: "later-list", hidden: !S.laterOpen }, entries.map((e) => caseRow(e, "later"))));
}
// What a desk action does: its fix in place, or the page that has it.
async function runDeskAction(action, key) {
  const can = S.mode && S.mode.decisions;
  if (key) key.disabled = true;
  try {
    if ((action.install || action.apply === "command") && can) await installCommand();
    else if (action.apply && can) await applyStep(action.apply);
    else if (action.verify) { await post("/api/trail/verify"); pollVerify(); toast(t("Verifying the log…")); await refresh().catch(() => null); }
    else if (action.path) go(action.path);
  } finally { if (key && key.isConnected) key.disabled = false; }
}
// When something other than a case is the state of the desk: what is true, and the one thing to do about it.
function deskHero(d) {
  const vars = d.headlineVars.what ? { what: t(CHECK_WORDS[d.headlineVars.what] || d.headlineVars.what) } : {};
  const failedInstall = S.commandFailure && (d.action?.install || d.action?.apply === "command");
  const key = d.action ? h("button", { class: "key signal wide", type: "button" }, h("span", { class: "key-words", text: t(d.action.label) }), icon("chevron-right")) : null;
  if (key) key.addEventListener("click", () => runDeskAction(d.action, key));
  return h("section", { class: `hero ${d.kind}`, role: "status" },
    h("p", { class: "hero-head" }, stateMark("blocked"), h("span", { class: "sentence", text: t(d.headline, vars) })),
    h("p", { class: "calm-sub", text: failedInstall ? commandProblem(S.commandFailure) : t(d.sub, d.subVars || {}) }), key);
}
// The status rows. A row with a problem is a key that opens its fix; a row that only informs is not a key.
function statusRows(d) {
  return h("ul", { class: "plate calm-rows" }, d.rows.map((row) => {
    const parts = [stateMark(row.tone), h("span", { class: "row-main" }, h("span", { class: "row-title", text: t(row.words, row.vars) })),
      h("span", { class: "row-end" }, row.checked ? h("span", { class: "age", text: t("checked {ago}", { ago: ago(row.checked) }) }) : null,
        row.action ? icon("chevron-right") : null)];
    if (!row.action) return h("li", {}, h("div", { class: "row" }, parts));
    const key = h("button", { class: "row", type: "button", "data-id": `status:${row.id}` }, parts);
    key.addEventListener("click", () => runDeskAction(row.action, key));
    return h("li", {}, key);
  }));
}
function homeView(data) {
  if (setupOpen()) return h("div", { class: "col overview" }, resumeCard());
  const d = desk();
  const L = lanes(data);
  const now = L.now.filter((e) => !d.covered.includes(e.item.key));      // the headline already speaks for these
  const out = h("div", { class: "col overview" });
  if (d.kind === "quiet") put(out, h("div", { class: "calm" }, h("p", { class: "sentence", text: t(d.headline) }), h("p", { class: "calm-sub", text: t(d.sub) })));
  else if (d.headline) put(out, deskHero(d));
  if (now.length) {
    put(out, h("h2", { class: "legend", text: t("Needs you now") }),
      h("ul", { class: "plate queue", "aria-label": t("Needs you now") }, now.map((e) => caseRow(e, "now"))));
  } else put(out, statusRows(d));
  if (L.later.length) put(out, laterBlock(L.later));
  if (L.status.length || d.sessions.length) put(out, h("section", { class: "group" }, h("h2", { class: "legend", text: t("In progress") }),
    h("ul", { class: "queue", "aria-label": t("In progress") }, d.sessions.map((s) => sessionRow(s, "/")), L.status.map((e) => caseRow(e, "status")))));
  if (d.observe && connectedProjects().length) put(out, h("section", { class: "group act-start-group" },
    h("h2", { class: "legend", text: t("Start an agent, observed") }), startModule()));
  put(out, h("div", { class: "foot", "aria-hidden": "true" }, h("div", { class: "grille" })));
  return out;
}
// Draw the Overview from S.overview, in place: the scroll position and the focused row stay.
let shownKey = "";
function drawHome(target) {
  const main = target || $("main");
  const active = document.activeElement;
  const focused = active && main.contains(active) ? active.dataset.id : null;
  const top = main.scrollTop;
  put(clear(main), homeView(S.overview));
  main.scrollTop = top;
  if (focused) [...main.querySelectorAll("[data-id]")].find((el) => el.dataset.id === focused)?.focus({ preventScroll: true });
  shownKey = overviewKey(S.overview);
  S.homeShown = true;
  overviewSeen();
}

function overviewSeen() {
  if (!APP || !S.homeShown || location.pathname !== "/" || !document.hasFocus()
      || document.visibilityState !== "visible") return;
  const later = lanes(S.overview).later.map(({ item }) => [item.id, item.state || item.key || ""]);
  if (later.length) APP.invoke("overview_seen", { machine: machineName(), later }).catch(() => {});
}
// What the Overview shows, as one string: a redraw only when it changed (ages count by the minute).
function overviewKey(data) {
  if (!data) return "";
  const s = data.status || {};
  return JSON.stringify([(data.needs || []).map((n) => [n.id, n.key, n.lane, n.state, n.severity, n.detail, n.args]), s.state, s.verifying,
    s.writer?.running, s.writer?.problem, s.writer?.spool, s.check && s.check.checked_at, data.setup && data.setup.needed, data.project_count,
    S.sessions === null ? null : (S.sessions || []).map((x) => [x.id, x.state, x.counts]), setupStep(), Math.floor(Date.now() / 60000)]);
}
async function renderHome(main) {
  if (!S.overview) await refresh();
  drawHome(main);
  // back from a case: the focus returns to its row (or the row that took its place)
  if (S.lastRow) [...main.querySelectorAll("button.case-line")].find((b) => b.dataset.id === S.lastRow)?.focus({ preventScroll: false });
}

// ---- Health (in Settings): trail status, ALCOA++, tool health, refusals -----------------------------------
// The log's health, the evidence checks, the tools and recent refusals (Settings › Diagnostics). Everything shows in
// place: an evidence check opens no sheet (inventory problem 6).
function healthSections(data) {
  const status = data.status;
  const check = status.check || {};
  const writer = status.writer;
  const spool = spoolState(writer);
  const words = { intact: t("Intact"), broken: t("Broken from seq {seq}", { seq: num(check.first_bad_seq) }), problems: t("Problems found"), changed: t("Changed since the last check"),
    unverified: status.verifying ? t("Verifying…") : t("Not verified yet"), missing: t("No trail yet") };
  const verify = h("button", { class: "key small", type: "button", disabled: !!status.verifying }, icon("refresh"), h("span", { text: status.verifying ? t("Verifying…") : t("Verify now") }));
  verify.addEventListener("click", async () => { verify.disabled = true; await post("/api/trail/verify"); pollVerify(); toast(t("Verifying the log…")); });
  const out = [h("section", { class: "detail-part" }, h("h3", { text: t("Audit trail") }),
    kv([[t("Audit trail"), [stWord(status.state, words[status.state]), trailScope(status)]], [t("Entries"), num(status.records)],
      [t("Last full check"), check.checked_at ? `${ago(check.checked_at)}${status.appended_since_check ? ` · ${t("{n} newer not yet verified", { n: num(status.appended_since_check) })}` : ""}` : t("not yet")],
      [t("Background service (writer)"), stWord(writer.running ? "running" : "missing", writerProblem(writer) || (writer.running ? t("Running") : t("Not running")))],
      [t("Waiting records"), spoolCount(spool.waiting)], [t("Unreadable spool lines"), spoolCount(spool.unreadable)],
      [t("Refused spool lines"), spoolCount(spool.refused)],
      moduleOn() ? [t("Last audit-trail review"), status.last_review ? ago(status.last_review) : t("none")] : null,
      [t("Last external time stamp"), status.last_anchor ? ago(status.last_anchor) : t("none")],
      moduleOn() ? [t("Review parameters"), profileWord(status.review_profile)] : null]),
    status.state === "broken" ? detailText(`${t("Verifier:")} ${msgOf(check, "summary")}`) : null, h("p", {}, verify)),
  h("section", { class: "detail-part" }, h("h3", { text: t("Log checks (ALCOA++)") }),
    data.alcoa.length ? h("ul", { class: "alcoa-list" }, data.alcoa.map((a) => h("li", {}, stWord(a.status, `${t(a.attribute)} · ${t(a.status)}`),
      h("span", { class: "small muted", text: ` ${msgOf(a, "detail")}` }))))
      : detailText(status.verifying ? t("Computed after the verification finishes…") : t("Not computed yet: run Verify now.")),
    detailText(t("pass means the check found nothing; it says nothing about the process as a whole."))),
  h("section", { class: "detail-part" }, h("h3", { text: t("Tool health") }), h("ul", { class: "tool-list" }, data.tools.map((x) => h("li", {},
    h("strong", { text: x.package }), " ", x.installed ? stWord(x.problem ? "warn" : "pass", x.problem ? t("problem") : t("installed")) : stWord("neutral", t("not installed")),
    h("span", { class: "small muted break", text: ` ${x.installed ? (x.problem || t("last record {ago}", { ago: x.last_record ? ago(x.last_record) : t("none") })) : x.install}` })))))];
  if (data.refusals.length) out.push(h("section", { class: "detail-part" }, h("h3", { text: t("Refusals in the last 24 h") }),
    h("ul", { class: "tool-list" }, data.refusals.slice().reverse().map((r) => h("li", {}, link(fmtTime(r.time), `/log/trail?type=*.refused#${r.id}`),
      h("span", { class: "small", text: ` ${r.actor.id} · ${refusalWords(r.reason_code, r.reason_text) || r.reason_code || r.type}` }))))));
  return out;
}

// The overview again: the header, and the Overview itself when it is on screen and something changed. Runs
// every 15 s, on each queue event of the desktop app and when the window becomes visible.
async function refresh(force) {
  const sessions = sessionListKey(S.sessions);
  const [data] = await Promise.all([api("/api/overview"), loadSessions()]);
  S.overview = data;
  announceNew(data);
  if (!S.setupState || setupOpen()) await loadSetupState().catch(() => null);
  if ($("more").hidden) renderMore();          // an open menu keeps its keys (and the focus on them)
  renderTopbar();
  if (S.homeShown && (force || overviewKey(data) !== shownKey)) drawHome();
  else if (S.path === "/sessions" && sessions !== sessionListKey(S.sessions)) renderSessions($("main"), false);
  else if (force && S.view === "settings" && !S.page) route();
  if (data.status.verifying) pollVerify();
  return data;
}
// A case that was not there at the last look is announced in the polite live region (screen readers say it when
// they are free); the focus never moves for it. The first look after the start announces nothing.
function announceNew(data) {
  const L = lanes(data);
  const items = [...L.now, ...L.later].map((entry) => entry.item);
  if (S.knownNeeds) {
    const fresh = items.filter((item) => !S.knownNeeds.has(item.id));
    if (fresh.length === 1) announce(t("New case: {title}", { title: needText(fresh[0])[0] }));
    else if (fresh.length > 1) announce(t("{n} new cases", { n: num(fresh.length) }));
  }
  S.knownNeeds = new Set(items.map((item) => item.id));
}
let verifyTimer = null;
function pollVerify() {
  if (verifyTimer) return;
  const check = async () => {
    const data = await refresh().catch(() => null);
    if (data && !data.status.verifying) {
      verifyTimer = null;
      announce(t("Verification finished: {state}", { state: t(data.status.state) }));
      route();
    } else {
      verifyTimer = setTimeout(check, 1000);
    }
  };
  verifyTimer = setTimeout(check, 1000);
}

// ---- Case pages: one anatomy for every case ---------------------------------------------------------------
// Every case reads the same way: its kind, subject and age; one sentence of what happened; why it matters; the
// evidence in a screen; and your options, each with its consequence and whether it can be undone. A case
// without a decision in the app says what to do instead ("Copy for the agent", "Check again"). IDs, hashes and
// terminal commands sit under Details. When a case opens, its title has the focus: Enter and Space do nothing,
// and no key decides.

// The cases to work through, in the Overview's order: now, then later.
function caseQueue() {
  if (!S.overview) return [];
  const L = lanes(S.overview);
  return [...L.now, ...L.later].map((e) => e.item);
}
function nextCaseItem(currentId) {
  const list = caseQueue();
  if (!list.length) return null;
  const at = list.findIndex((n) => n.id === currentId);
  if (at >= 0) return list[at + 1] || (list[0].id !== currentId ? list[0] : null);
  return list[Math.min(S.queuePos || 0, list.length - 1)];          // the case was decided: the one that took its place
}
function nextCase() {
  if (!S.caseId) {                      // on the Overview: the case row with the focus, else the first case
    const id = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.id : null;
    const item = caseQueue().find((n) => n.id === id) || caseQueue()[0];
    if (item) go(casePath(item));
    return;
  }
  const next = nextCaseItem(S.caseId);
  go(next ? casePath(next) : "/");
}
function link(text, path) {
  return h("a", { href: path, onclick: (e) => { e.preventDefault(); go(path); }, text });
}
function stopMark(kind) {
  return kind === "person" ? h("span", { class: "octagon", "aria-hidden": "true", text: "STOP" })
    : h("span", { class: `wait-mark ${kind}`, "aria-hidden": "true" });
}

// The kind of a case in a few words (the legend above its sentence, the title of its Overview row).
const KIND_NAMES = { case_held: "Held page", case_held_tool: "Held tool result", case_warned: "Warned content",
  case_warned_tool: "Warned content", action_prepared: "Action waiting for approval", action_unknown: "Did this action run?",
  plan_approval: "Plan to approve", release: "Change ready to release", finish_unbound: "Finish does not match the change",
  observation_interrupted: "Observation interrupted", session_unobserved: "Session not observed",
  git_program: "Program in the Git configuration", plan_error: "Change cannot be shown", trail_missing: "No log yet", trail_broken: "The log does not verify",
  trail_changed: "The log does not verify", trail_problems: "The log does not verify", writer_down: "Recording is paused",
  spooled: "Records waiting to be filed", alcoa_fail: "Log check failed", capa_candidates: "Possible deviations",
  capa_overdue: "Investigation overdue", qualification_expired: "Qualification expired", qualification_expiring: "Qualification expiring",
  qualification_triggered: "Requalification triggered", qualification_waiting: "Qualification run waiting", review_due: "Log review due", review_params: "Review settings differ",
  unanchored: "Time stamp is old", test_mode: "Test mode is on", refusals: "Refused decision attempts" };
function kindName(item) {
  if (!item) return "";
  if (item.key === "gate") return item.args && item.args.decision === "MANUAL_VERIFY_REQUIRED" ? t("Manual check needed") : t("Change in progress");
  if (item.key === "writer_down" && item.args && item.args.problem) return t("Recorder for another log");
  return t(KIND_NAMES[item.key] || "Other");
}
// What a case is about: the source of a page, the plan, the action, the subject, or how many.
function subjectOf(item) {
  const a = (item && item.args) || {};
  return String(a.source || a.plan || a.action || a.subject || a.project_name || (a.n !== undefined ? a.n : ""));
}
// An Overview row: the kind and the subject, then the case's own detail (or its title when it has none).
function rowWords(item) {
  const subject = subjectOf(item);
  const [title, detail] = needText(item);
  return [subject ? `${kindName(item)} · ${subject}` : kindName(item), detail || title];
}

function block(legend, ...children) {
  return h("section", { class: "block" }, h("h2", { class: "legend", text: legend }), children);
}
// Readings on a screen: [label, value, class]; values are text or nodes.
function readings(pairs) {
  return h("dl", { class: "readings" }, pairs.filter(Boolean).map(([k, v, cls]) => [h("dt", { text: k }), h("dd", { class: cls || null }, v ?? "–")]));
}
// The frame of a case page. spec: kind, subject, sentence, why, evidence (nodes inside the screen), screenKeys,
// details (nodes), notice (a recorded decision), settled (the case is closed). Returns decide(legend, ...nodes)
// for block 4.
function caseAnatomy(main, item, spec) {
  clear(main);
  const lane = item ? laneOf(item) : "later";
  const legend = [spec.kind || kindName(item), spec.subject ?? subjectOf(item), item && item.since ? ago(item.since) : null].filter(Boolean).join(" · ");
  const decideLegend = h("h2", { class: "legend", text: spec.notice ? t("Recorded") : t("Your options") });
  const decide = h("div", { class: "decide" });
  const details = h("div", { class: "case-details", id: "case-details", hidden: true });
  const detailsKey = h("button", { class: "tbtn", type: "button", "aria-expanded": "false", "aria-controls": "case-details" },
    icon("chevron-down", "s"), h("span", { text: t("Details") }));
  detailsKey.addEventListener("click", () => {
    details.hidden = !details.hidden;
    detailsKey.setAttribute("aria-expanded", String(!details.hidden));
  });
  const closed = spec.settled || spec.notice;
  const keys = (spec.screenKeys || []).filter(Boolean);
  put(main, h("article", { class: "col case-view", "aria-labelledby": "case-sentence" },
    h("p", { class: "kind" }, stateMark(spec.mark || (closed ? "finished" : lane === "now" ? "blocked" : "later")), h("span", { text: legend }),
      spec.practice ? h("span", { class: "tag practice-tag", text: t("Practice") }) : null),
    h("h1", { class: "sentence", id: "case-sentence", tabindex: "-1", text: spec.sentence }),
    spec.practice ? h("p", { class: "practice-note" }, icon("info-circle"), h("span", { text: closed
      ? t("Practice case: your decision is recorded with a practice label.")
      : t("Practice case: no agent waits for this page. Both options are safe and only record your decision.") })) : null,
    spec.why ? block(t("Why it matters"), h("p", { class: "prose", text: spec.why })) : null,
    spec.stand ? block(t("Where it stands"), spec.stand) : null,
    spec.evidence ? block(t("Evidence"), h("div", { class: "screen au-screen", id: "case-evidence" }, spec.evidence,
      keys.length ? h("div", { class: "screen-keys" }, keys) : null)) : null,
    h("section", { class: "block" }, decideLegend, decide),
    h("div", { class: "after" }, closed ? null : h("button", { class: "tbtn", type: "button", text: t("Not now"), onclick: () => go(spec.back || "/") }), detailsKey),
    details));
  put(details, spec.details || null);
  document.title = vis(`${spec.sentence} · ${t("AQT quality desk")}`);
  if (spec.notice) put(decide, recordedModule({ ...spec.notice, practice: spec.practice }));
  return {
    // a read-only window says so where the options would be
    decide: (legendWords, ...nodes) => {
      decideLegend.textContent = vis(legendWords === t("Your options") && !(S.mode && S.mode.decisions) ? t("Read-only") : legendWords);
      put(clear(decide), ...nodes);
    },
    details: (...nodes) => put(details, ...nodes),
  };
}
// Block 4 of a case without a decision in the app: up to three keys, each with what it does.
function todo(...rows) {
  return h("div", { class: "module" }, rows.filter(Boolean).map(([key, words]) => h("div", { class: "option" }, key, words ? h("p", { class: "conseq", text: words }) : null)));
}
function wideKey(label, iconName, onPick) {
  const key = h("button", { class: "key wide", type: "button" }, icon(iconName), h("span", { text: label }));
  key.addEventListener("click", async () => { key.disabled = true; try { await onPick(); } finally { if (key.isConnected) key.disabled = false; } });
  return key;
}
// The Wide view key on an evidence screen (desktop app in its Slim size only).
function wideViewKey() {
  if (!APP || !SHELL.state || SHELL.state.mode === "wide") return null;
  return h("button", { class: "skey icon", type: "button", "aria-label": t("Wide view"), title: t("Wide view"),
    onclick: () => setWindow("set_window_mode", { mode: "wide" }) }, icon("arrows-maximize"));
}
// "Copy for the agent": a request the person pastes into the agent's session. Nothing is recorded.
function agentRow(prompt) {
  return [wideKey(t("Copy for the agent"), "copy", () => copyText(prompt, t("Copied. Paste it into the agent's session; nothing was recorded."))),
    t("Copies a request you can paste into the agent's session. Nothing is recorded.")];
}
function againRow(onAgain) {
  return [wideKey(t("Check again"), "refresh", onAgain), t("Looks at the case again now.")];
}
// Details: the request for the agent as text, the terminal commands, links to the full views.
function promptPart(prompt) {
  return h("section", { class: "detail-part" }, h("h3", { text: t("Text for the agent") }), textBlock("text plain", t("Text for the agent"), prompt));
}
function commandsPart(steps) {
  const rows = (steps || []).filter(Boolean);
  return rows.length ? h("section", { class: "detail-part" }, h("h3", { text: t("In a terminal") }), resolveSteps(rows)) : null;
}
function linksPart(pairs) {
  return h("p", { class: "detail-links" }, pairs.filter(Boolean).map(([words, path]) => [link(words, path), " "]));
}

// The clipboard: the browser's, else (some webviews) a hidden field and the copy command; the focus comes back.
async function copyText(text, done) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (error) { ok = false; }
  if (!ok) {
    const back = document.activeElement;
    const area = h("textarea", { class: "copy-buffer", readonly: true, "aria-hidden": "true", tabindex: "-1" });
    area.value = text;
    document.body.appendChild(area);
    area.select();
    try { ok = document.execCommand("copy"); } catch (error) { ok = false; }
    area.remove();
    if (back && back.focus) back.focus({ preventScroll: true });
  }
  toast(ok ? done || t("Copied") : t("Could not copy. Open Details and copy the text yourself."));
  return ok;
}
let toastTimer = null;
function toast(text) {
  let el = $("toast");
  if (!el) { el = h("div", { id: "toast", class: "toast", role: "status" }); document.body.appendChild(el); }
  el.textContent = vis(text);
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
}

// After a decision: what was recorded, what happens next, and one signal key (the next case, or Hide).
function recordedModule({ data, chosen, practice, nextItem, extra }) {
  const next = practice || nextItem ? null : S.caseId ? nextCaseItem(S.caseId) : null;
  const key = h("button", { class: "key signal wide", type: "button" });
  if (nextItem) {
    put(key, h("span", { class: "key-words", text: nextItem.label }), icon("chevron-right"));
    key.addEventListener("click", nextItem.open);
  } else if (practice && setupOpen()) {
    put(key, h("span", { class: "key-words", text: t("Continue setup") }), icon("chevron-right"));
    key.addEventListener("click", async () => {
      key.disabled = true;
      if (await markStep("try")) go(WELCOME.path);
      else key.disabled = false;
    });
  } else if (next) {
    put(key, h("span", { class: "key-words", text: t("Next: {case}", { case: rowWords(next)[0] }) }), icon("chevron-right"));
    key.addEventListener("click", nextCase);
  } else {
    put(key, h("span", { text: APP ? t("Hide") : t("Back to the Overview") }));
    key.addEventListener("click", hideWindow);
  }
  setTimeout(() => { if (key.isConnected) key.focus({ preventScroll: true }); }, 0);
  return h("div", { class: "recorded", role: "status" },
    h("p", { class: "recorded-title" }, stateMark("finished"), h("span", { text: t("Recorded: {decision}", { decision: chosen.label }) })),
    h("div", { class: "screen au-screen" }, readings([[t("Record"), data.record_id || "–", "mono"], [t("Time"), fmtTime(data.time)]])),
    practice ? h("p", { class: "conseq", text: t("Recorded with a practice label. No agent received anything.") })
      : chosen.consequence ? h("p", { class: "conseq", text: chosen.consequence }) : null,
    data.message ? h("p", { class: "rev", text: msgOf(data, "message") }) : null,
    key, next || practice || nextItem ? null : h("p", { class: "rev", text: t("That was the last one. You're all caught up.") }), extra || null);
}
// Hide the window (the desktop app's hide_window), and leave it on the Overview for the next time.
async function hideWindow() {
  go("/");
  if (APP) { try { await APP.invoke("hide_window"); } catch (error) { /* the app does not offer it: the Overview stays */ } }
}
// After a decision on a case page: reload the queue, show the case again with what was recorded.
function caseDone(main) {
  return async (data, chosen) => {
    const path = location.pathname;
    await refresh().catch(() => null);
    if (location.pathname === path) await renderCase(main, { data, chosen });
  };
}
// How to resolve something in a terminal: a sentence and the exact command(s).
function commandLine(command) {
  const copy = h("button", { class: "btn small ghost", type: "button", text: t("Copy"), onclick: () => copyText(command) });
  return h("div", { class: "command" }, h("code", { text: command }), copy);
}
function resolveSteps(steps) {
  return h("ol", { class: "resolve" }, steps.filter(Boolean).map(([words, ...commands]) =>
    h("li", {}, h("p", { text: words }), commands.filter(Boolean).map(commandLine))));
}

// A project is named by its position in ui.toml, a plan by its id; a case id never holds a query, a
// fragment, a backslash, control characters or a ".." part. Every part that goes into an API address is
// checked and encoded on its own.
const PROJECT_PART = /^[0-9]{1,4}$/;
const PLAN_PART = /^(?!\.\.?$)[A-Za-z0-9._-]{1,200}$/;
const UNSAFE_CASE_ID = /[?#\\\u0000-\u001f\u007f]|(^|[:/])\.\.?([:/]|$)/;
function changeApi(project, planId, tail) {
  if (!PROJECT_PART.test(String(project)) || !PLAN_PART.test(String(planId))) throw new Error(t("Unknown case"));
  return `/api/change/${encodeURIComponent(project)}/${encodeURIComponent(planId)}${tail || ""}`;
}
function changePath(project, planId) {
  return PROJECT_PART.test(String(project)) && PLAN_PART.test(String(planId)) ? `/change/${encodeURIComponent(project)}/${encodeURIComponent(planId)}` : "/changes";
}
async function renderCase(main, notice) {
  let id;
  try { id = decodeURIComponent(location.pathname.slice("/case/".length)); } catch (e) { id = ""; }
  let data = S.overview || (await refresh());
  if (!notice && !data.needs.some((n) => n.id === id)) data = await refresh();   // a case newer than the last check
  const item = data.needs.find((n) => n.id === id) || null;
  S.caseId = id;
  const pos = caseQueue().findIndex((n) => n.id === id);
  if (pos >= 0) S.queuePos = pos;
  renderReadout();
  const [kind, ...rest] = id.split(":");
  if (!Object.hasOwn(CASES, kind) || UNSAFE_CASE_ID.test(id)) { clear(main); put(main, empty(t("Unknown case"), id)); return; }
  await CASES[kind]({ main, id, item, rest, notice, done: caseDone(main) });
}
// "Check again": the same case page, evaluated afresh where the tool can (?fresh=1).
function checkAgain(fresh) {
  if (fresh) setQuery({ fresh: "1" });
  return route(true);
}

const CASES = {
  async quarantine({ main, item, rest, notice, done }) {
    const q = query();
    const full = q.get("full") === "1";
    const page = parseInt(q.get("page") || "0", 10) || 0;
    const c = await quarantineCase(rest.join(":"), full, page);
    const open = (f, pg) => { setQuery({ full: f ? "1" : "", page: f && pg ? String(pg) : "" }); route(true).then(() => $("case-evidence")?.scrollIntoView({ block: "start" })); };
    const parts = quarantineParts(c, { full, open, onDone: done, bare: true });
    const tool = !c.domain;
    const source = c.domain || c.tool || "?";
    const sentence = {
      held: tool ? t("A tool result from {source} was held back before it reached the agent.", { source }) : t("A web page from {source} was held back before it reached the agent.", { source }),
      warned: tool ? t("A tool result from {source} reached the agent with a warning.", { source }) : t("A web page from {source} reached the agent with a warning.", { source }),
      threat: t("This content was declared a threat."), released: t("This content was handed over to the agent."),
    }[c.state] || t("This case is closed.");
    const why = c.state === "held" ? t("It contains text that tries to steer the agent. The agent cannot use it until you decide.")
      : c.state === "warned" ? t("It contains text that may try to steer the agent. The agent already has it, marked as untrusted; record your judgement.") : null;
    const word = suspicionWord(c.score_ppm);
    const practice = isPractice(`quarantine:${c.case_id}`, item, c);
    const shown = !!(c.content && (full || c.content.complete));
    const unread = c.content && (!shown || c.needs_full_view);
    const f = caseAnatomy(main, item, {
      kind: item ? null : t(KIND_NAMES[`case_${c.state === "warned" ? "warned" : "held"}${tool ? "_tool" : ""}`]), subject: source, sentence, notice, practice,
      why: practice && c.state === "held" ? t("It contains text that tries to steer an agent. This is how a real held page looks.") : why,
      settled: !["held", "warned"].includes(c.state),
      evidence: [readings([[t("Source"), c.ref || source, "mono"],
        c.evidence.length && !shown ? [t("Found"), c.evidence.slice(0, 2).map((e) => h("span", { class: "found-line" }, h("mark", { class: "marked", text: e.excerpt }), " ",
          h("span", { class: "muted", text: SPAN_WORDS[e.label] ? t(SPAN_WORDS[e.label]) : e.label })))] : null,
        [t("Suspicion"), h("span", { class: word === "high" ? "hot" : null, text: t(word) })],
        [t("Reached the model"), c.reached_model ? t("yes") : t("no")]]),
      shown ? parts.content : null],
      screenKeys: [unread ? h("button", { class: "skey", type: "button", onclick: () => open(true, (c.unseen_pages || [])[0] || 0) }, icon("file-text"),
        h("span", { text: c.content.pages > 1 ? t("Read the whole page ({n} parts)", { n: c.content.pages }) : t("Read the whole page") })) : null,
      wideViewKey()],
      details: [parts.summary, parts.evidence, parts.history, parts.journal, commandsPart(parts.commands),
        linksPart([[t("Open in {view}", { view: t("Held pages") }), `/log/held?item=${encodeURIComponent(c.case_id)}`]])],
    });
    if (notice) return;
    if (parts.decision) f.decide(t("Your options"), parts.decision);
    else f.decide(t("What to do"), todo(againRow(() => checkAgain())));
  },

  async action({ main, item, rest, notice, done }) {
    const a = await api(`/api/changes/actions/${encodeURIComponent(rest.join(":"))}`);
    const unknown = a.status === "unknown";
    const x = actionParts(a, a.signers, { onDone: done, bare: true });
    const specText = JSON.stringify(a.spec, null, 2);
    const what = (a.spec && a.spec.description) || "";
    const f = caseAnatomy(main, item, {
      kind: unknown ? t("Did this action run?") : t("Action waiting for approval"), subject: a.id, notice,
      sentence: unknown ? t("Action {id} started, but no result came back.", { id: a.id })
        : a.status === "expired" ? t("The approvals of action {id} expired; it waits for approval again.", { id: a.id })
          : t("An agent prepared action {id} and waits for your approval.", { id: a.id }),
      why: unknown ? t("AQT cannot tell whether it ran. Look at the system it acts on, then record what you found.")
        : t("It runs only with enough approvals of exactly this version. Read what will run before you decide."),
      settled: !unknown && !x.decision,
      evidence: [readings([what ? [t("What"), what] : null, [t("Version"), `v${a.version}`, "mono"], [t("Prepared by"), (a.preparer && a.preparer.id) || "–", "mono"],
        [t("Approvals"), a.approvals.length ? a.approvals.map((y) => y.signer).join(", ") : t("none yet")]]),
      a.spec_ok ? null : h("p", { class: "flag", role: "alert", text: `${t("Not decidable here:")} ${msgOf(a, "spec_error")}` }),
      vis(specText) !== specText ? h("p", { class: "flag", text: t("The specification contains hidden characters, shown as <U+XXXX>. Check exactly what will run.") }) : null,
      textBlock("spec", t("What will run (text)"), specText)],
      screenKeys: [wideViewKey()],
      details: [x.summary, commandsPart(unknown ? [[t("The same decision in a terminal; it asks for your passphrase there."), `aqt signoff resolve ${sq(a.id)} --as succeeded --reason "…"`]] : x.commands),
        linksPart([[t("Open in {view}", { view: t("Approvals") }), `/log/actions?item=${encodeURIComponent(a.id)}`]])],
    });
    if (notice) return;
    if (unknown) {
      f.decide(t("Your options"), decisionPanel({ bare: true,
        actions: [{ id: "succeeded", label: t("It ran"), icon: "check", meaning: "verified", button: t("Sign: the action ran"),
          consequence: t("The action counts as done. Your signature confirms that you checked the result."),
          reversible: ["lock", t("Records what you observed; it neither runs nor undoes anything.")] },
        { id: "not-applied", label: t("It did not run"), icon: "x", meaning: "verified", button: t("Sign: the action did not run"),
          consequence: t("The action counts as not applied; to try again, the agent prepares a new version."),
          reversible: ["lock", t("Records what you observed; it neither runs nor undoes anything.")] }],
        signers: a.signers, subject: { label: t("action {id} v{version}", { id: a.id, version: a.version }), hash: a.action_sha256 }, onDone: done,
        submit: (choice, values) => post(`/api/changes/actions/${encodeURIComponent(a.id)}/resolve`, { ...values, outcome: choice.id, expected_hash: a.action_sha256 }) }));
    } else if (x.decision) f.decide(t("Your options"), x.decision);
    else f.decide(t("What to do"), todo(againRow(() => checkAgain())));
  },

  async plan(args) { await planCase(args, "plan"); },
  async gate(args) { await planCase(args, "gate"); },
  async release(args) { await releaseCase(args); },

  async capa({ main, item, rest, notice, done }) {
    const data = await api("/api/capa");
    if (rest[0] === "overdue") {
      // one overdue deviation at a time: its evidence, the form, the pad; then the next one
      const overdue = data.deviations.filter((d) => d.overdue);
      const recorded = notice && notice.data && notice.data.dev_id;
      const wanted = recorded || query().get("deviation");
      const pick = overdue.find((d) => d.dev_id === wanted) || (recorded ? { dev_id: recorded } : overdue[0]);
      if (!pick) {
        const f = caseAnatomy(main, item, { kind: t("Investigation overdue"), subject: "", settled: true,
          sentence: t("No deviation is overdue."), why: t("A deviation needs its investigation by the due date: why it happened, and what contributed."),
          evidence: h("p", { text: t("No deviation is overdue.") }), details: [linksPart([[t("Open in {view}", { view: t("Deviations") }), "/log/deviations?tab=deviations"]])] });
        f.decide(t("What to do"), todo(againRow(() => checkAgain())));
        return;
      }
      const d = await api(`/api/capa/${encodeURIComponent(pick.dev_id)}`);
      const others = overdue.filter((x) => x.dev_id !== pick.dev_id);
      const open = (dev) => { setQuery({ deviation: dev }); renderCase(main); };
      const next = notice ? { ...notice, nextItem: others.length ? { label: t("Next: investigate {dev}", { dev: others[0].dev_id }), open: () => open(others[0].dev_id) } : null,
        extra: h("p", { class: "rev" }, link(t("Open the deviation {dev}", { dev: pick.dev_id }), deviationPath(pick.dev_id))) } : null;
      const prompt = investigationPrompt(d);
      const f = caseAnatomy(main, item, { kind: t("Investigation overdue"), subject: overdue.length > 1 ? t("{n} overdue", { n: overdue.length }) : pick.dev_id, notice: next,
        sentence: notice ? t("The investigation of {dev} is recorded.", { dev: pick.dev_id }) : t("The investigation of {dev} is overdue: {title}.", { dev: pick.dev_id, title: d.deviation.title }),
        why: t("A deviation needs its investigation by the due date: why it happened, and what contributed."),
        evidence: [eventPart(d), others.length && !notice ? [h("p", { class: "screen-note", text: t("Also overdue:") }), h("ul", { class: "screen-list" }, others.slice(0, 5).map((x) =>
          h("li", {}, h("a", { href: "#", onclick: (e) => { e.preventDefault(); open(x.dev_id); }, text: `${x.dev_id} ${x.title}` }))))] : null],
        details: [promptPart(prompt), commandsPart([[t("Record the investigation in a terminal:"), `aqt capa investigate ${sq(pick.dev_id)} --why "…" --root-cause "…" --root-category …`]]),
          linksPart([[t("Open the deviation {dev}", { dev: pick.dev_id }), deviationPath(pick.dev_id)], [t("Open in {view}", { view: t("Deviations") }), "/log/deviations?tab=deviations"]])] });
      if (notice) return;
      f.decide(t("Your options"), investigationOptions(d, { onDone: done,
        onStale: () => { toast(t("This changed while you were reading. The case is shown again.")); renderCase(main); } }));
      return;
    }
    const wanted = query().get("candidate");
    const candidate = data.candidates.find((c) => c.candidate_id === wanted) || data.candidates[0];
    // an accepted candidate opened a deviation: the record links to it, where its investigation is recorded
    const opened = notice && notice.data && notice.data.dev_id;
    if (opened) notice = { ...notice, extra: h("p", { class: "rev" }, link(t("Open the deviation {dev}", { dev: opened }), deviationPath(opened))) };
    if (!candidate) {
      const f = caseAnatomy(main, item, { kind: t("Possible deviations"), subject: "", sentence: t("No candidate is open."), settled: !notice, notice,
        details: [linksPart([[t("Open in {view}", { view: t("Deviations") }), "/log/deviations?tab=candidates"]])] });
      if (!notice) f.decide(t("What to do"), todo(againRow(() => checkAgain())));
      return;
    }
    const x = candidateParts(candidate, data.signers, { onDone: done, bare: true });
    const others = data.candidates.filter((c) => c !== candidate);
    const f = caseAnatomy(main, item, { kind: t("Possible deviations"), subject: tn(data.candidates.length, "1 open", "{n} open"), notice,
      sentence: t("AQT found a possible deviation: {title}.", { title: candidateTitle(candidate) }),
      why: t("Accept it if it is a real deviation that needs an investigation; dismiss it with your reason if not."),
      evidence: [readings([[t("Rule"), candidate.rule, "mono"], [t("Source"), `${candidate.source_type}: ${candidate.source_ref}`, "mono"],
        [t("Severity"), candidate.severity ? t(candidate.severity) : "–"], [t("Time"), fmtTime(candidate.time)]]),
      others.length ? [h("p", { class: "screen-note", text: t("Also open:") }), h("ul", { class: "screen-list" }, others.slice(0, 5).map((c) =>
        h("li", {}, h("a", { href: "#", onclick: (e) => { e.preventDefault(); setQuery({ candidate: c.candidate_id }); route(true); }, text: candidateTitle(c) }))))] : null],
      details: [x.summary, commandsPart(x.commands), linksPart([[t("Open in {view}", { view: t("Deviations") }), `/log/deviations?item=${encodeURIComponent(candidate.candidate_id)}`]])] });
    if (!notice) f.decide(t("Your options"), x.decision);
  },

  // A project whose own Git configuration names a program: AQT neither runs it nor checks the project.
  async git({ main, item }) {
    if (!item) {
      const f = caseAnatomy(main, null, { kind: t("Program in the Git configuration"), subject: "", settled: true,
        sentence: t("AQT checks this project again."), details: [] });
      f.decide(t("What to do"), todo([wideKey(t("Back to the Overview"), "chevron-right", () => go("/"))]));
      return;
    }
    const f = caseAnatomy(main, item, {
      sentence: t("The Git configuration of {project} names a program that Git would start.", { project: item.args.project_name }),
      why: t("An agent can write this setting. AQT did not start the program, and it does not check this project while the setting is there."),
      evidence: readings([[t("Setting"), item.args.keys, "mono"]]),
      details: [h("section", { class: "detail-part" }, h("h3", { text: t("If you did not set it") }),
        h("p", { class: "small", text: t("Look at the program before you run Git in this project yourself: git status in a terminal would start it. Then remove the setting from .git/config with a text editor.") })),
      h("section", { class: "detail-part" }, h("h3", { text: t("If you trust the program") }),
        h("p", { class: "small", text: t("Set the same value in your own Git configuration (git config --global). AQT then checks the project again and uses it.") }))] });
    f.decide(t("What to do"), todo(againRow(() => checkAgain())));
  },

  async trail({ main, item, rest, notice, done }) {
    await refresh().catch(() => null);
    const ov = S.overview;
    const status = ov.status;
    const check = status.check || {};
    const code = rest[0];
    const can = S.mode && S.mode.decisions;
    const trailLink = [t("Open in {view}", { view: t("All records") }), "/log/trail"];
    const integrity = () => readings([[t("Log"), stWord(status.state)], [t("Entries"), num(status.records)], [t("Checked"), check.checked_at ? fmtTime(check.checked_at) : t("not yet")],
      check.first_bad_seq != null ? [t("Broken from seq"), num(check.first_bad_seq), "hot"] : null, check.reason ? [t("Reason"), msgOf(check, "reason")] : null,
      status.changed ? [t("Changed"), msgOf(status, "changed")] : null]);
    const verifyRow = () => [wideKey(t("Verify again"), "refresh", async () => { await post("/api/trail/verify"); pollVerify(); toast(t("Verifying the log…")); }),
      t("Checks every record of the log again. Nothing is signed.")];
    const fixRow = (step, label) => (can && S.setup && (S.setup.checks || []).some((c) => c.id === step && c.can_apply))
      ? [wideKey(label, "refresh", async () => { await applyStep(step); await checkAgain(); }), t(FIX_WORDS[step][1])] : null;
    const base = { kind: null, subject: "", notice, details: [] };
    if (["trail_broken", "trail_changed", "trail_problems", "trail_missing"].includes(code)) {
      if (status.state === "intact" || status.state === "unverified") {
        const intact = status.state === "intact";
        const f = caseAnatomy(main, null, { ...base, kind: t("Log"), settled: intact,
          sentence: intact ? t("Log intact") : status.verifying ? t("Verifying the log…") : t("Not verified yet."),
          evidence: integrity(), details: linksPart([trailLink]) });
        f.decide(t("What to do"), todo(intact ? [wideKey(t("Back to the Overview"), "chevron-right", () => go("/"))] : verifyRow()));
        return;
      }
      const missing = status.state === "missing";
      const f = caseAnatomy(main, item, { ...base,
        sentence: missing ? t("There is no log on this computer yet.") : t("The log does not verify."),
        why: missing ? t("Without it, nothing your agents or you do is recorded.") : t("Records may have been changed or lost since the last check. Do not edit the log; find the cause first."),
        evidence: [integrity(), msgList(check.problems, check.problem_codes).slice(0, 3).map((p) => h("p", { class: "screen-note", text: p }))],
        details: [h("section", { class: "detail-part" }, h("h3", { text: t("If it does not verify again") }),
          h("p", { class: "small", text: t("Do not edit the log. Compare it with your last export, find the cause, then press Verify again.") })),
          msgList(check.warnings, check.warning_codes).map((w) => h("p", { class: "small muted break", text: `${t("Warning:")} ${w}` })), linksPart([trailLink])] });
      f.decide(t("What to do"), missing ? todo(can ? [wideKey(t("Open the setup"), "chevron-right", () => go("/welcome")), t("Creates the log and your signing key, step by step.")] : null)
        : todo(verifyRow()));
      return;
    }
    if (code === "writer_down" && status.writer.problem) {
      // the writer answers for another trail, or AQT cannot tell which: name it as Settings does; a restart does not help
      const f = caseAnatomy(main, item, { ...base, sentence: writerProblem(status.writer),
        why: t("The recorder that answers does not write to this log, or AQT cannot tell. A restart does not change which log it writes to."),
        evidence: readings([[t("Writer"), t(status.writer.identities ? "Writes to another log" : "Log not known"), "hot"], ...spoolReadings(status.writer)]),
        details: linksPart([[t("Settings"), "/settings#recording"]]) });
      f.decide(t("What to do"), todo([wideKey(t("Open Recording in Settings"), "chevron-right", () => go("/settings#recording")),
        t("Settings show which log the recorder writes to.")], againRow(() => checkAgain())));
      return;
    }
    if (code === "writer_down" || code === "spooled") {
      const down = code === "writer_down";
      const spool = spoolState(status.writer);
      const f = caseAnatomy(main, item, { ...base,
        sentence: down ? t("Recording is paused: the background service (writer) does not run.") : tn(spool.waiting || 0, "1 record waits to be filed in the log.", "{n} records wait to be filed in the log."),
        why: t("Records wait in a spool and are filed when the writer runs again; until then the log is not complete."),
        evidence: readings([[t("Writer"), status.writer.running ? t("Running") : t("Not running"), status.writer.running ? null : "hot"], ...spoolReadings(status.writer)]),
        details: [commandsPart([down ? [t("Start the writer in a terminal:"), "aqt-trail serve"] : [t("Append the spooled records to the trail:"), "aqt-trail drain"]]), linksPart([[t("Settings"), "/settings"]])] });
      const prompt = t("Please start the AQT recorder: run aqt-trail serve, keep it running, and tell me when it is up.");
      if (down && can) {
        const outcome = h("p", { class: "small", "aria-live": "polite" });
        const retry = wideKey(t("Try again"), "refresh", async () => {
          const { data } = await applyStep("writer");
          if (data.ok) await checkAgain();
          else outcome.textContent = vis(recorderProblem(data));
        });
        f.decide(t("What to do"), todo([retry]), outcome);
      } else {
        f.decide(t("What to do"), todo(down ? agentRow(prompt) : fixRow("spool", t("File them now")), againRow(() => checkAgain())));
        if (down) f.details(promptPart(prompt));
      }
      return;
    }
    if (code === "alcoa") {
      const result = (ov.alcoa || []).find((a) => a.id === rest.slice(1).join(":"));
      const f = caseAnatomy(main, item, { ...base,
        sentence: result ? t("A check of the log failed: {attribute}.", { attribute: t(result.attribute) }) : t("A check of the log failed."),
        why: t("The log checks ask whether the records say who did what and when, are complete, and are still the original. A failure points at records to look at."),
        evidence: result ? [readings([[t("Check"), `${t(result.attribute)} · ${t(result.status)}`]]), h("p", { class: "screen-note", text: msgOf(result, "detail") })]
          : h("p", { text: t("Not computed yet: run Verify now.") }),
        details: [commandsPart([[t("Read the full report with the records it names:"), "aqt-trail alcoa"]]),
          h("p", { class: "small muted", text: t("GMP calls these properties of records ALCOA++.") }),
          result ? kv([[t("Catalogue"), h("code", { text: result.id })]]) : null,
          h("p", { class: "small muted", text: t("pass means the check found nothing; it says nothing about the process as a whole.") }), linksPart([trailLink])] });
      f.decide(t("What to do"), todo([wideKey(t("Open the log"), "archive", () => go("/log/trail")), t("Shows the records and the full report.")], verifyRow()));
      return;
    }
    if (code === "refusals") {
      const rows = ov.refusals.slice().reverse();
      const f = caseAnatomy(main, item, { ...base,
        sentence: tn(rows.length, "An agent or another process tried to decide once in the last 24 h.", "Agents or other processes tried to decide {n} times in the last 24 h."),
        why: t("Each attempt was refused and recorded; only a person signs decisions. Repeated attempts point at an agent's instructions."),
        evidence: readings(rows.slice(0, 6).map((r) => [fmtTime(r.time), `${r.actor.id} · ${refusalWords(r.reason_code, r.reason_text) || r.reason_code || r.type}`])),
        details: [linksPart([[t("Open in {view}", { view: t("All records") }), "/log/trail?type=*.refused"]])] });
      f.decide(t("What to do"), todo([wideKey(t("Open the log"), "archive", () => go("/log/trail?type=*.refused")),
        moduleOn() ? t("Nothing to sign: each attempt is already recorded. If an agent tried to decide, check its instructions; repeated attempts become CAPA candidates.")
          : t("Nothing to sign: each attempt is already recorded. If an agent tried to decide, check its instructions.")]));
      return;
    }
    if (code === "review_due") {
      const profile = status.review_profile || {};
      const f = caseAnatomy(main, item, { ...base, sentence: t("The regular review of the audit trail is due."),
        why: t("A person looks over what happened in a period and signs the review; it shows that the log is watched."),
        evidence: readings([[t("Last review"), status.last_review ? `${fmtTime(status.last_review)} (${ago(status.last_review)})` : t("none")],
          [t("Entries"), num(status.records)], [t("Profile"), `${profile.name || "?"} · ${profileWord(profile)}`]]),
        details: [profileNotes(profile, status.test_mode), linksPart([[t("Open in {view}", { view: t("All records") }), "/log/trail?panel=review"]])] });
      if (notice) return;
      const out = h("div", { "aria-live": "polite" });
      f.decide(t("Your options"), todo([wideKey(t("Prepare worksheet"), "file-text", async () => {
        const { status: code2, data } = await post("/api/trail/review/run", {});
        if (code2 !== 200 || !data.ok) { put(clear(out), h("div", { class: "result refused", text: msgOf(data, "message") || `HTTP ${code2}` })); return; }
        f.decide(t("Your options"), ...reviewPanel(data, { onDone: done }));
      }), t("Runs the risk queries over a period and lists the findings. Preparing writes a worksheet file, no evidence; the signed review is recorded in the trail.")]), out);
      return;
    }
    if (code === "unanchored" || code === "test_mode" || code === "review_params") {
      const sentence = { unanchored: t("The log has had no external time stamp for a day."), test_mode: t("Test mode is on: test time stamps count."),
        review_params: t("The settings of the log review differ from the built-in ones.") }[code];
      const why = { unanchored: t("An external time stamp proves when the log had its state, so a later rewrite of the whole log would show."),
        test_mode: t("Time stamps from a test service are not proof; never leave this on for real use."),
        review_params: t("A review prepared here uses and signs these values. Check that you set them on purpose.") }[code];
      const f = caseAnatomy(main, item, { ...base, sentence, why,
        evidence: code === "unanchored" ? readings([[t("Last external time stamp"), status.last_anchor ? ago(status.last_anchor) : t("none")]]) : profileNotes(status.review_profile, status.test_mode),
        details: [commandsPart([code === "test_mode" ? [t("Switching test mode off removes the line test_tsa = true from the [anchor] section of trail.toml.")]
          : code === "review_params" ? [t("Using the built-in values removes these lines from the [review] section of trail.toml.")]
            : null]),
        code === "unanchored" && !status.time_stamps ? h("p", { class: "small", text: t("Choose a time-stamp service under Settings. Only the hash of the log's newest record is sent to it.") }) : null,
        linksPart([[t("Settings"), "/settings"]])] });
      const out = h("div", { "aria-live": "polite" });
      const act = (label, iconName, path, body, ok) => [wideKey(label, iconName, async () => {
        const { status: code2, data } = await post(path, body);
        if (code2 === 200 && data.ok) { put(clear(out), h("div", { class: "result ok", role: "status", text: ok(data) })); await refresh().catch(() => null); }
        else put(clear(out), h("div", { class: "result refused", text: `${t("Not done:")} ${msgOf(data, "message") || data.message || ""}` }));
      }), null];
      if (code === "unanchored" && status.time_stamps && can) f.decide(t("What to do"), todo(act(t("Add time stamp now"), "check", "/api/trail/anchor", {}, (d) => t("Time stamp added ({record}).", { record: d.record_id || "–" }))), out);
      else if (code === "unanchored" && can) f.decide(t("What to do"), todo([wideKey(t("Choose a time-stamp service"), "adjustments-horizontal", () => go("/settings#timestamps")),
        t("Opens the setting. Your organisation chooses the service; AQT does not pick one.")], againRow(() => checkAgain())));
      else if (code === "review_params" && can) {
        const differs = (status.review_profile || {}).differs_from_builtin || {};
        f.decide(t("Your options"), todo([act(t("Keep my values"), "check", "/api/trail/review-params/keep", { params: differs },
          () => t("Kept. This case comes back only when the values change."))[0],
        t("Keeps these values as yours: the case closes until they change. Every review still shows and signs them.")],
        [act(t("Use the built-in values"), "arrow-back-up", "/api/trail/review-params/reset", { params: differs }, () => t("The built-in values apply from now on."))[0],
          t("Removes your values from the review settings; the built-in ones apply from the next review. Recorded under your ID.")]), out);
      } else if (code === "test_mode" && can) f.decide(t("What to do"), todo([act(t("Switch test mode off"), "x", "/api/settings/test-mode", { on: false },
        () => t("Test mode is off. Test time stamps no longer count."))[0],
      t("Test time stamps stop counting. Recorded under your ID; switching it on again stays a change to the recorder's settings file.")]), out);
      else f.decide(t("What to do"), todo(againRow(() => checkAgain())), h("p", { class: "rev", text: t("Open Details for the change to make.") }));
      return;
    }
    const f = caseAnatomy(main, item, { ...base, sentence: t("The log needs a look."), evidence: integrity(), details: [linksPart([trailLink, [t("Settings"), "/settings"]])] });
    f.decide(t("What to do"), todo(againRow(() => checkAgain())));
  },

  async qualification({ main, item, rest, notice, done }) {
    const data = await api("/api/qualifications");
    const subject = rest.join(":");
    const q = data.qualifications.find((x) => x.subject_id === subject);
    const w = (data.waiting || []).find((x) => x.subject_id === subject);
    const kind = (w && w.kind) || (q && q.kind) || "detector";
    const prompt = q ? msgOf(q, "prompt") : "";
    const links = linksPart([[t("Open in {view}", { view: t("Qualifications") }), `/log/qualifications?item=${encodeURIComponent(subject)}`]]);
    const commands = commandsPart([[t("Run the validation again under the locked protocol, into AQT's runs folder (agent or you):"), `aqt-validate ${kind === "reviewer" ? "reviewer" : "detector"} run protocol.toml`],
      w ? [t("The same decision in a terminal; it asks for your passphrase there."), `aqt-validate qualify ${sq(w.folder)} --approve --reason "…"`] : null]);
    if (notice) {
      const approved = notice.data && notice.data.decision === "approve";
      caseAnatomy(main, item, { subject, kind: t("Qualification"), notice,
        sentence: approved ? t("The qualification of {subject} is approved until {date}.", { subject, date: String(notice.data.valid_until || "").slice(0, 10) })
          : t("The run of {subject} is rejected.", { subject }),
        why: t("A qualification says that the {kind} works as its locked protocol requires. Its results count only while it is valid.", { kind: codeWord("validate.kind.", kind) }),
        evidence: q ? qualificationReadings(q) : h("p", { text: t("Not found.") }), details: [links] });
      return;
    }
    const decidable = w && (w.can_approve || w.can_reject);
    const f = caseAnatomy(main, item, { subject, kind: w ? t("Qualification run waiting") : null,
      sentence: decidable ? t("A new run of {subject} waits for your decision.", { subject })
        : w ? t("A new run of {subject} cannot be decided here.", { subject })
          : q && q.state === "expired" ? t("The qualification of {subject} has expired.", { subject })
            : q && q.state === "triggered" ? t("Something changed that requires {subject} to be qualified again.", { subject }) : t("The qualification of {subject} expires soon.", { subject }),
      why: w ? t("A qualification says that the {kind} works as its locked protocol requires. Read the run's report before you decide.", { kind: codeWord("validate.kind.", kind) })
        : t("Its results count only while it is qualified. A new run under the locked protocol renews it."),
      evidence: w ? runEvidence(w, q, data.thresholds) : q ? qualificationReadings(q) : h("p", { text: t("Not found.") }),
      details: [q && q.record ? kv([[t("Decision"), t(q.decision)], [t("Conclusion"), codeWord("validate.conclusion.", q.conclusion)], [t("Record"), h("code", { text: q.record })]]) : null,
        w ? kv([[t("Run"), h("code", { text: w.run_id })], [t("Folder"), h("code", { text: w.folder })], [t("Report"), hashButton(w.report_sha256, 20)]]) : null,
        prompt ? promptPart(prompt) : null, commands, links] });
    if (decidable) {
      f.decide(t("Your options"), runDecision(w, data.signers, { onDone: done,
        onStale: () => { toast(t("This changed while you were reading. The case is shown again.")); checkAgain(); } }),
      w.can_approve ? null : h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("This run does not meet its protocol, so it can only be rejected here.") })));
      return;
    }
    f.decide(t("What to do"), w ? h("p", { class: "result refused", text: msgOf(w, "problem") }) : null,
      todo(prompt ? agentRow(prompt) : null, againRow(() => checkAgain())));
  },
};

// ---- a qualification run that waits for a person: AQT's records of the run, the protocol, the conclusion with the
// protocol's limits beside the measured numbers, the thresholds, the triggers and the previous approval; the report
// itself (written by the agent's command: data, hidden characters shown) under "Read the report".
const BOUND_WORDS = { lower: "lower bound", upper: "upper bound", point: "measured rate" };
function pct(ppm) { return ppm == null ? "–" : `${num(Math.round(ppm / 100) / 100)} %`; }
const OP_SIGNS = { ">=": "≥", "<=": "≤", ">": ">", "<": "<", "==": "=" };
function criterionRow(c) {
  const op = OP_SIGNS[c.op] || c.op;
  const limit = c.target_ppm != null ? `${op} ${pct(c.target_ppm)}` : `${op} ${c.target ?? "–"}`;
  let measured = "–";
  if (c.observed && typeof c.observed === "object") {
    const key = { lower: "lower1_ppm", upper: "upper1_ppm", point: "rate_ppm" }[c.bound] || "rate_ppm";
    measured = `${pct(c.observed[key])} (${t(BOUND_WORDS[c.bound] || "measured rate")}, ${c.observed.k ?? "–"}/${c.observed.n ?? "–"})`;
  } else if (c.observed_ppm != null) measured = pct(c.observed_ppm);
  else if (c.observed != null) measured = String(c.observed);
  const status = { pass: ["pass", t("met")], fail: ["fail", t("not met")], inconclusive: ["warn", t("inconclusive")] }[c.status] || ["neutral", c.status || "–"];
  return [`${c.id} · ${c.metric}${c.band ? ` · ${c.band}` : ""}`, h("span", {}, st(status[0], status[1]), ` ${t("limit {limit}, measured {measured}", { limit, measured })}`)];
}
function qualificationReadings(q) {
  return readings([[t("Kind"), codeWord("validate.kind.", q.kind)], q.valid_until ? [t("Valid until"), fmtTime(q.valid_until)] : null,
    [t("Approved by"), `${q.approver_name || ""} ${q.approver || ""}`.trim() || "–"], [t("Triggers"), triggerWords(q.triggers) || t("none recorded")]]);
}
function runEvidence(w, q, thresholds) {
  const protocol = w.protocol || {};
  const locked = w.locked || null;
  const matches = locked && locked.sha256 === protocol.sha256;
  const inUse = thresholds && !thresholds.error && thresholds.sha256 && w.thresholds_sha256 ? thresholds.sha256 === w.thresholds_sha256 : null;
  const who = w.started_by || {};
  return [readings([[t("Subject"), w.subject_id], [t("Kind"), codeWord("validate.kind.", w.kind)],
    [t("Run"), fmtTime(w.run_time)], [t("Started by"), h("span", { class: "mono", text: who.id || "–" })],
    [t("Validation protocol"), h("span", {}, h("span", { class: "mono", text: `${protocol.id || "–"} · ${short(protocol.sha256, 12)}` }), " ",
      locked ? (matches ? st("pass", t("the locked one")) : st("fail", t("not the locked one ({id})", { id: locked.id }))) : st("warn", t("no lock found for this subject")))],
    [t("Conclusion"), stWord(w.conclusion === "meets" ? "pass" : "warn", codeWord("validate.conclusion.", w.conclusion))]]),
  w.criteria.length ? h("section", { class: "step-part" }, h("h3", { class: "screen-legend" }, h("span", { text: t("The protocol's criteria") })), readings(w.criteria.map(criterionRow))) : null,
  readings([w.kind === "detector" ? [t("Thresholds"), h("span", {}, h("span", { class: "mono", text: short(w.thresholds_sha256, 12) }), " ",
      inUse === null ? "" : inUse ? st("pass", t("the file in use")) : st("warn", t("not the file in use"))), ] : null,
    [t("Triggers"), q && (q.triggers || []).length ? triggerWords(q.triggers) : t("none recorded")],
    [t("Previous approval"), q && q.record ? `${t(q.decision || "–")} · ${fmtTime(q.time)} · ${q.approver || "–"}` : t("none")]]),
  w.report ? h("details", { class: "read-report" }, h("summary", { class: "tbtn" }, icon("file-text", "s"), h("span", { text: t("Read the report") })),
    h("p", { class: "screen-note", text: t("The report is the run's own text, written by the agent's command; hidden characters show as <U+XXXX>.") }),
    textBlock("text plain report", t("The run's report"), w.report),
    w.report_cut ? h("p", { class: "screen-note", text: t("The report is longer; the rest is in the run's folder (see Details).") }) : null) : null];
}
function runDecision(w, signers, { onDone, onStale }) {
  const date = fmtTime(w.run_time);
  const until = String(w.valid_until || "").slice(0, 10);
  const kindWords = codeWord("validate.kind.", w.kind);
  return decisionPanel({ bare: true, signers, onDone, note: t(CAPA_NOTE),
    actions: [w.can_approve ? { id: "approve", label: t("Approve this run"), icon: "check", meaning: "approved", unsigned: true, legend: t("You approve"), onStale,
      signs: t("the qualification of {subject} from the run of {date}. Valid until {until}.", { subject: w.subject_id, date, until }),
      button: t("APPROVE QUALIFICATION"),
      consequence: t("The {kind} counts as qualified until {until}. From then on AQT watches the triggers of its protocol.", { kind: kindWords, until }),
      reversible: ["lock", t("Stays on record; a later run is decided anew.")] } : null,
    { id: "reject", label: t("Reject this run"), icon: "x", danger: true, meaning: "rejected", unsigned: true, legend: t("You reject"), onStale,
      signs: t("the qualification of {subject} from the run of {date}.", { subject: w.subject_id, date }),
      button: t("REJECT QUALIFICATION"),
      consequence: t("The run does not qualify the {kind}. Your reason is recorded with the decision.", { kind: kindWords }),
      reversible: ["lock", t("Stays on record; a new run can be decided later.")] }].filter(Boolean),
    subject: { label: t("run {run} of {subject}", { run: w.run_id, subject: w.subject_id }), summary: codeWord("validate.conclusion.", w.conclusion) },
    submit: (a, values) => post("/api/qualifications/decide", { ...values, run: w.run_id, decision: a.id, report_sha256: w.report_sha256 }) });
}

// The gate's decision in words (GO and NO-GO stay as they are).
function gateWord(decision) { return decision === "MANUAL_VERIFY_REQUIRED" ? t("manual check needed") : decision || "–"; }
// A request to the agent from a change's gate reasons: what the gate says, and what to do about it.
function gatePrompt(p) {
  const reasons = (p.reasons || []).slice(0, 6).map((r) => `- ${reasonText(r)} (${r.code})`);
  const steps = gateFixes(p).filter(Boolean).map(([words, command]) => `- ${words} ${command}`);
  return [t("Please bring the change {plan} ({path}) to GO. The gate says:", { plan: p.plan_id, path: p.path }), ...reasons, "", t("What to do:"), ...steps].join("\n");
}
// Gate reasons that no record clears: the change edits the project settings (.aqt/change.toml), or weakens a test or
// check. The way out is undoing the edit. Whether a person may accept them instead is not decided, so nothing here does.
const UNDO_REASONS = new Set(["project_settings_changed", "anti_gaming_warning"]);
function undoReasons(p) { return (p.reasons || []).filter((r) => UNDO_REASONS.has(r.code)); }
// The request for the agent: undo each such edit, then everything else the gate says.
function undoPrompt(p) {
  const found = undoReasons(p);
  const lines = [t("Please undo these edits in the change {plan} ({path}). No record clears them, so do not try to get past them another way:", { plan: p.plan_id, path: p.path })];
  if (found.some((r) => r.code === "project_settings_changed")) {
    lines.push(`- ${t("Undo your edit of the project settings (.aqt/change.toml). If you already committed it during the plan, undoing it does not clear the reason: tell me instead.")}`);
  }
  for (const r of found.filter((x) => x.code === "anti_gaming_warning").slice(0, 6)) {
    lines.push(`- ${t("Undo the weakened test or check ({detail}). Do not skip, mark or loosen tests instead.", { detail: r.detail || "?" })}`);
  }
  return [...lines, "", gatePrompt(p)].join("\n");
}
// Block 4 when the gate has such a reason: that only undoing the edit clears it, the request for the agent to undo it,
// and Check again (where the page offers it). It never ends at Check again alone.
function undoPart(p, prompt, onAgain) {
  const codes = new Set(undoReasons(p).map((r) => r.code));
  const said = [
    codes.has("project_settings_changed") ? t("The change edits the project settings. No record clears that: the way out is to undo the edit. If the edit was already committed during the plan, undoing it does not clear the reason.") : null,
    codes.has("anti_gaming_warning") ? t("The change weakens a test or check. No record clears that: the way out is to undo the edit.") : null,
  ].filter(Boolean);
  return [h("div", { class: "undo-says" }, said.map((x) => h("p", { class: "conseq", text: x }))),
    todo([wideKey(t("Copy for the agent"), "copy", () => copyText(prompt, t("Copied. Paste it into the agent's session; nothing was recorded."))),
      t("Copies a request to undo the edit, to paste into the agent's session. Nothing is recorded.")], onAgain ? againRow(onAgain) : null)];
}
// A plan version to approve, a gate that is not GO, or a plan that cannot be evaluated.
async function planCase({ main, item, rest, notice, done }, kind) {
  const [project, ...plan] = rest;
  const planId = plan.join(":");
  const fresh = query().get("fresh") === "1";
  let d = null;
  let problem = null;
  try { d = await api(changeApi(project, planId, fresh ? "?fresh=1" : "")); } catch (error) { problem = String(error.message || error); }
  if (fresh) setQuery({});
  const p = d ? d.plan : null;
  if (!p || p.error) {
    const why = problem || (p && p.error) || "";
    const prompt = t("AQT cannot evaluate the change {plan}: {problem}. Please check its plan file and ledger, then run aqt-change gate for it.", { plan: planId, problem: why });
    const f = caseAnatomy(main, item, { kind: t("Change cannot be shown"), subject: planId, sentence: t("The change {plan} cannot be evaluated.", { plan: planId }),
      why: t("Until it can, AQT cannot tell whether it may go on."), evidence: h("p", { class: "screen-note", text: why }),
      details: [promptPart(prompt), linksPart([[t("Change page"), changePath(project, planId)]])] });
    f.decide(t("What to do"), todo(agentRow(prompt), againRow(() => checkAgain(true))));
    return;
  }
  const g = gateParts(p, d.root, d.signers, { onDone: done, bare: true });
  const a = p.approval || {};
  const reasons = (p.reasons || []).map(reasonText);
  const fresh2 = (p.receipts || []).filter((r) => r.state === "ok").length;
  const facts = readings([[t("Plan"), p.path, "mono"], a.record ? [t("Version"), a.record, "mono"] : null, [t("Gate now"), gateWord(p.decision)],
    (p.receipts || []).length ? [t("Checks"), t("{n} of {total} fresh", { n: fresh2, total: p.receipts.length })] : null]);
  const list = reasons.length ? h("ul", { class: "screen-list" }, reasons.slice(0, 5).map((r) => h("li", { text: r }))) : null;
  const details = [g.reasons, g.receipts, g.approval, commandsPart([...gateFixes(p), g.commands ? g.commands[0] : null]), linksPart([[t("Change page"), changePath(project, planId)]])];
  if (kind === "plan" && (g.decision || notice)) {
    const f = caseAnatomy(main, item, { kind: t("Plan to approve"), subject: planId, notice,
      sentence: t("The agent wrote the plan {plan} and waits for your approval of this version.", { plan: planId }),
      why: t("The agent works only within an approved plan. Read its scope and checks in the plan file before you approve."),
      evidence: [facts, list], details });
    if (!notice) f.decide(t("Your options"), g.decision);
    return;
  }
  const manual = p.decision === "MANUAL_VERIFY_REQUIRED";
  const undo = undoReasons(p);
  const prompt = undo.length ? undoPrompt(p) : gatePrompt(p);
  // a manual check that only a person can confirm: one at a time, then the next (inventory: attest in the app)
  const checks = manual ? attestItems(p) : [];
  const next = notice && checks.length ? { ...notice, nextItem: { label: t("Next: confirm {item}", { item: checks[0].item }), open: () => renderCase(main) } } : notice;
  const f = caseAnatomy(main, item, { kind: manual ? t("Manual check needed") : p.decision === "GO" ? t("Change passes its gate") : t("Change in progress"), subject: planId, notice: next,
    settled: p.decision === "GO",
    sentence: manual ? t("The change {plan} needs a check by a person before it can go on.", { plan: planId })
      : p.decision === "GO" ? t("The change {plan} passes its gate.", { plan: planId }) : t("The change {plan} waits for checks, a review or its finish.", { plan: planId }),
    why: undo.length && undo.length === p.reasons.length ? t("The change edits what the gate relies on: its project settings, or a test or check. No record clears that; only undoing the edit does.")
      : manual ? t("Some evidence was confirmed by an agent, waived, or questioned by a review. A person has to look before the change can be released.")
        : t("The agent can fix this itself; AQT records each step it takes."),
    evidence: [facts, list, checks.length && !notice ? attestEvidence(checks[0], p, checks.length) : null], details: [promptPart(prompt), ...details] });
  if (notice) return;
  if (checks.length) {
    f.decide(t("Your options"), attestDecision({ p, project, planId, check: checks[0], signers: d.signers, onDone: done,
      onStale: () => { toast(t("This changed while you were reading. The case is shown again.")); checkAgain(true); } }),
    undo.length ? undoPart(p, prompt, null) : agentClears(p, checks) ? todo(agentRow(prompt)) : null);
    return;
  }
  f.decide(g.decision ? t("Your options") : t("What to do"), g.decision || null,
    undo.length ? undoPart(p, prompt, () => checkAgain(true)) : todo(agentRow(prompt), againRow(() => checkAgain(true))),
    manual ? humanReviewNote(p) : null);
}
// A review by a person (a policy that asks for the independence "human"): no agent can give it, and the app does not
// record reviews yet. One sentence says so; the command is under Details.
function humanReviewNote(p) {
  const human = (p.reasons || []).some((r) => r.code === "review_independence_below_policy"
    && (String(r.detail || "").includes("human") || (r.detail_args && r.detail_args.wanted === "human")));
  return human ? h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("This change needs a review by a person, which needs a terminal for now; the command is under Details.") })) : null;
}
// ---- a manual check confirmed by a person, in the app as with aqt-change attest: one item at a time ---------------
// The manual checks (an item without a command) that wait for a person: nobody confirmed it, the agent confirmed it
// itself, it was waived at the finish, or the confirmation is older than the change.
function attestItems(p) {
  return (p.receipts || []).filter((r) => r.manual && (r.state !== "ok" || r.attested_by !== "human"));
}
// Whether the gate has reasons besides the manual checks that the agent can clear itself (checks, reviews, scope).
const PERSON_REASONS = new Set(["manual_item_agent_attested", "waiver_present", "receipt_missing", "receipt_stale", "receipt_unverified"]);
function agentClears(p, checks) {
  const items = new Set(checks.map((c) => c.item));
  return (p.reasons || []).some((r) => !(PERSON_REASONS.has(r.code) && items.has(r.item)) && !String(r.code).startsWith("approval_"));
}
const ATTEST_NOTE = "AQT records this confirmation under your signer ID once your passphrase has unlocked your key; the record itself carries no signature, as on the command line.";
function attestState(r, p) {
  if ((p.waivers || []).some((w) => w.item === r.item)) return t("waived when the change was finished");
  if (r.state === "missing") return t("nobody confirmed it yet");
  if (r.state === "stale") return t("confirmed before the last change");
  if (r.attested_by && r.attested_by !== "human") return t("confirmed by the agent itself");
  return t("the log does not confirm the earlier confirmation");
}
// The evidence of one manual check: what the plan says, where it stands, what the agent wrote. That text is the
// agent's: shown as data with hidden characters visible, never in a field or a notification.
function attestEvidence(r, p, total) {
  const waiver = (p.waivers || []).find((w) => w.item === r.item);
  return h("section", { class: "step-part attest-item" },
    h("h3", { class: "screen-legend" }, h("span", { class: "led blocked", "aria-hidden": "true" }),
      h("span", { text: total > 1 ? t("Manual check, 1 of {n} to confirm", { n: total }) : t("Manual check to confirm") })),
    readings([[t("Check"), r.item, "mono"], [t("The plan says"), r.text || "–"], [t("Now"), attestState(r, p)],
      r.attested_by && r.attested_by !== "human" && r.attest_reason ? [t("The agent wrote"), r.attest_reason] : null,
      waiver && waiver.reason ? [t("Reason for the waiver"), waiver.reason] : null]),
    h("p", { class: "screen-note", text: t("The plan and these notes are the agent's words; hidden characters show as <U+XXXX>.") }));
}
// Block 4 for one manual check: confirm it (the pad), or say it does not hold (a request for the agent; nothing recorded).
function attestDecision({ p, project, planId, check, signers, onDone, onStale }) {
  return decisionPanel({ bare: true, signers, onDone,
    actions: [{ id: "confirm", label: t("I checked it: confirm"), icon: "check", meaning: "verified", unsigned: true, onStale,
      button: t("Confirm the check"),
      signs: t("that you checked {item} of the change {plan} yourself", { item: check.item, plan: planId }),
      consequence: t("The check counts as done by a person, and the gate is evaluated again. An agent cannot confirm it in your place."),
      reversible: ["lock", t("Stays on record. A later change of the plan or the code needs a new confirmation.")] },
    { id: "ask", label: t("It does not hold: ask for changes"), icon: "copy",
      prompt: () => t("The manual check {item} of the change {plan} does not hold. Please change the following: ", { item: check.item, plan: planId }),
      consequence: t("Copies a request for the agent to paste into its session; you add what is wrong."),
      reversible: ["arrow-back-up", t("Records nothing.")] }],
    subject: { label: t("check {item} of plan {plan}", { item: check.item, plan: planId }) },
    note: t(ATTEST_NOTE),
    submit: (a, values) => post(changeApi(project, planId, "/attest"), { ...values, item: check.item, basis: p.basis }),
  });
}
// A finished change to release, or a finish that does not match the change.
async function releaseCase({ main, item, rest, notice, done }) {
  const [project, ...plan] = rest;
  const planId = plan.join(":");
  const fresh = query().get("fresh") === "1";
  const d = await api(changeApi(project, planId, fresh ? "?fresh=1" : ""));
  if (fresh) setQuery({});
  const p = d.plan;
  const release = p.release || {};
  const fin = p.finish_record || {};
  const links = linksPart([[t("Change page"), changePath(project, planId)]]);
  if (p.finish_problem || release.state === "unbound") {
    const problem = msgOf(p, "finish_problem");
    const prompt = t("Please finish the change {plan} ({path}) again with aqt-change finish: its finish record does not match the current change ({problem}).", { plan: planId, path: p.path, problem });
    const f = caseAnatomy(main, item, { kind: t("Finish does not match the change"), subject: planId, notice,
      sentence: t("The finish record of {plan} does not match the change.", { plan: planId }),
      why: t("Only the latest finish of exactly what the gate checks can be released. The agent has to finish the change again."),
      evidence: [readings([[t("Finish record"), p.finish || "–", "mono"], [t("HEAD now"), p.head ? short(p.head, 12) : "–", "mono"]]), h("p", { class: "screen-note hot", text: problem })],
      details: [promptPart(prompt), links] });
    f.decide(t("What to do"), todo(agentRow(prompt), againRow(() => checkAgain(true))));
    return;
  }
  const checks = (p.receipts || []);
  const fresh2 = checks.filter((r) => r.state === "ok").length;
  const reviews = (p.review_records || []).filter((r) => r.counts).length;
  const tasks = p.open_tasks || [];
  const f = caseAnatomy(main, item, { kind: t("Change ready to release"), subject: planId, notice,
    settled: release.state === "released",
    sentence: release.state === "released" ? t("The change {plan} is released.", { plan: planId }) : t("The change {plan} is finished and waits for your release.", { plan: planId }),
    why: t("A release is your signature on exactly this finished change. AQT checks the gate again before it signs."),
    evidence: [readings([[t("Finish record"), p.finish || "–", "mono"], fin.commit ? [t("Commit"), short(fin.commit, 12), "mono"] : null, [t("Gate"), gateWord(p.decision)],
      checks.length ? [t("Checks"), t("{n} of {total} fresh", { n: fresh2, total: checks.length })] : null, [t("Reviews that count"), num(reviews)],
      tasks.length ? [t("Open tasks"), tn(tasks.length, "1 open task in the plan", "{n} open tasks in the plan"), "hot"] : null]),
    tasks.length ? h("ul", { class: "screen-list" }, tasks.slice(0, 4).map((x) => h("li", { text: `${x.id || "–"} ${x.text}` }))) : null],
    details: [releaseFacts(d, p), links] });
  if (notice) return;
  const decision = releaseDecision(d, p, { onDone: done, bare: true });
  f.decide(decision ? t("Your options") : t("What to do"), decision || todo(againRow(() => checkAgain(true))),
    decision ? null : h("p", { class: "rev", text: p.decision !== "GO" ? t("Sign released is offered when the gate is GO.") : msgOf(release, "detail") || t("Open Details for the change to make.") }));
}
function gateFixes(p) {
  const codes = new Set((p.reasons || []).map((r) => r.code));
  const any = (...names) => [...codes].some((c) => names.some((n) => (n.endsWith("_") ? c.startsWith(n) : c === n)));
  return [
    any("receipt_", "junit_", "command_modified_worktree") ? [t("Run the declared checks again on the current code (agent or you):"), `aqt-change run --plan ${p.path} --all`] : null,
    any("review_fail", "review_concerns", "review_waived", "review_independence_below_policy", "review_unverified") ? [t("Add a review of the current diff that meets the policy:"), `aqt-change review add ${p.path} --reviewer … --independence … --verdict PASS --reason "…"`] : null,
    any("manual_item_agent_attested", "waiver_present") ? [t("Attest the manual check yourself, with its evidence:"), `aqt-change attest ${p.path} --item … --reason "…"`] : null,
    any("unapproved_change", "scope_undeclared") ? [t("Compare the changed files with the approved scope; undo what is outside it or reconcile the plan:"), `aqt-change reconcile-diff ${p.path}`] : null,
    any("not_finished") ? [t("Finish the change when the work is done (agent or you):"), `aqt-change finish ${p.path} --key … --summary "…" --path …`] : null,
    [t("See every reason in your terminal:"), `aqt-change gate ${p.path}`],
  ];
}

// ---- Change page: the case anatomy, with the change's five steps as a meter ---------------------------------------
// Plan · Checks · Review · Gate · Release: a segment per step (done, waits for you, waits for evidence, open); a click
// on a segment goes to its evidence. Below, the evidence per step in one screen, then the options (approve the plan
// version, sign the release, or a request for the agent and Evaluate again). Paths, hashes and commands under Details.
const STEP_LABELS = { plan: "Plan", checks: "Checks", review: "Review", gate: "Gate", release: "Release" };
const stepLabel = (id) => (LANG === "de" && STEPS_DE[id]) || STEP_LABELS[id];
const STEP_STATES = { done: "Done", person: "Waits for you", other: "Waits for another person", evidence: "Waits for evidence", open: "Open", skipped: "not needed" };
const STEP_TONE = { done: "finished", person: "blocked", other: "blocked", evidence: "working", open: "off", skipped: "off" };
function stepLine(step, p) {
  const a = p.approval || {};
  const release = p.release || {};
  if (step.id === "plan") return a.state ? t(APPROVAL_WORDS[a.state] || a.state) : t("not begun");
  if (step.id === "checks") {
    const fresh = p.receipts.filter((r) => r.state === "ok").length;
    return p.receipts.length ? t("{n} of {total} fresh", { n: fresh, total: p.receipts.length }) : t("No verification items.");
  }
  if (step.id === "review") {
    const counting = (p.review_records || []).filter((r) => r.counts).length;
    return step.codes.length ? reasonText(p.reasons.find((r) => r.code === step.codes[0]) || { code: step.codes[0], text: step.codes[0] })
      : counting ? t("Reviews that count: {n}", { n: counting }) : t("none needed");
  }
  if (step.id === "gate") return gateWord(p.decision) === "–" ? t("not evaluated") : gateWord(p.decision);
  if (release.state === "released") return t("released");
  if (release.state === "unbound") return t("not tied to this change");
  if (!p.finish) return t("not finished");
  return p.decision === "GO" ? t("ready to sign") : t("waits for GO");
}
// The five steps as one meter: a segment, the step's name and its state; never colour alone.
function stepMeter(steps, onPick, name = stepLabel, label = t("Steps of the change")) {
  return h("ol", { class: "step-meter", "aria-label": label }, steps.map((s) =>
    h("li", { class: `seg ${STEP_TONE[s.state] || "off"}${s.state === "skipped" ? " skipped" : ""}${s.current ? " current" : ""}`, "aria-current": s.current ? "step" : null },
      h("button", { type: "button", onclick: () => onPick(s.id) },
        h("span", { class: "seg-bar", "aria-hidden": "true" }),
        h("span", { class: "seg-name" }, name(s.id)),
        h("span", { class: "seg-state" }, h("span", { class: `led ${ledOf(STEP_TONE[s.state])}`, "aria-hidden": "true" }),
          h("span", { text: s.current && s.state === "person" ? t("Waits for you") : t(STEP_STATES[s.state]) }))))));
}
const STEP_STOPS = {
  person: { plan: "Waits for you: approve this plan version", checks: "Waits for you: attest the manual checks", review: "Waits for you: look at the review's concerns",
    gate: "Waits for a person: the gate needs a manual check", release: "Waits for you: sign the finished change as released" },
  evidence: { plan: "Waits for evidence: the plan was not begun", checks: "Waits for evidence: the declared checks must pass on the current code",
    review: "Waits for evidence: a review that counts", gate: "Waits for evidence: the gate is NO-GO", release: "Waits for evidence: the change is not finished, or its gate is not GO" },
};
function stopWords(step) {
  return step.id === "release" && step.unbound ? t("Waits for you: the finish record is not tied to this change; nothing can be signed")
    : t(STEP_STOPS[step.state][step.id]);
}
async function renderChangeRoute(main) {
  const [, , project, plan] = location.pathname.split("/");
  let planId = "";
  try { planId = decodeURIComponent(plan || ""); } catch (e) { /* not a plan id: refused below */ }
  if (!S.changeFrom) { S.changeFrom = `/projects/${project}`; renderBack(); }
  await renderChange(main, { project, planId });
}
// The evidence of one step, for the screen: [legend, nodes].
function stepEvidence(id, d, p) {
  const a = p.approval || {};
  const release = p.release || {};
  if (id === "plan") return readings([[t("Version"), a.record || "–", "mono"], [t("State"), approvalChip(p.approval)], [t("Since"), p.approval_time ? fmtTime(p.approval_time) : "–"]]);
  // a manual check the agent confirmed itself is not shown as fresh: it waits for a person
  const word = (r) => r.manual && r.state === "ok" && r.attested_by && r.attested_by !== "human" ? stWord("warn", t("confirmed by the agent itself"))
    : stWord(r.state === "ok" ? "fresh" : r.state, r.state === "ok" ? t("fresh") : t(r.state));
  if (id === "checks") return p.receipts.length ? readings(p.receipts.map((r) => [r.item, h("span", {}, word(r), r.text ? ` ${r.text}` : "")]))
    : h("p", { class: "screen-note", text: t("No verification items.") });
  if (id === "review") {
    const reviews = p.review_records || [];
    return reviews.length ? readings(reviews.map((r) => [r.verdict || "–", `${r.reviewer || "–"} · ${t(r.independence || "–")} · ${r.counts ? t("counts") : t("does not count")}`]))
      : h("p", { class: "screen-note", text: t("No reviews recorded.") });
  }
  if (id === "gate") return [readings([[t("Gate"), gateWord(p.decision)], [t("Evaluated"), fmtTime(p.evaluated_at)]]),
    p.reasons.length ? h("ul", { class: "screen-list" }, p.reasons.slice(0, 8).map((r) => h("li", { text: reasonText(r) }))) : h("p", { class: "screen-note", text: t("No reasons: the gate is GO.") })];
  const tasks = p.open_tasks || [];
  const signatures = release.signatures || [];
  return [readings([[stepLabel("release"), stepLine({ id: "release" }, p)], p.finish ? [t("Finish record"), p.finish, "mono"] : null,
    signatures.length ? [t("Signed by"), signatures.map((x) => `${x.name} (${t(x.status)})`).join(", ")] : null,
    tasks.length ? [t("Open tasks"), tn(tasks.length, "1 open task in the plan", "{n} open tasks in the plan"), "hot"] : null]),
  tasks.length ? h("ul", { class: "screen-list" }, tasks.slice(0, 4).map((x) => h("li", { text: `${x.id || "–"} ${x.text}` }))) : null];
}
async function renderChange(main, { project, planId, notice, done, fresh }) {
  const d = await api(changeApi(project, planId, fresh ? "?fresh=1" : ""));
  const p = d.plan;
  const onDone = done || (async (data, chosen) => { await refresh().catch(() => null); await renderChange(main, { project, planId, notice: { data, chosen } }); });
  const current = d.steps.find((s) => s.current);
  const name = baseName(d.root);
  const g = gateParts(p, d.root, d.signers, { onDone, bare: true });
  const manual = p.decision === "MANUAL_VERIFY_REQUIRED";
  const sections = {};
  const pick = (id) => sections[id] && sections[id].scrollIntoView({ block: "start", behavior: "smooth" });
  const evidence = h("div", { class: "step-evidence" }, d.steps.map((s) => {
    const box = h("section", { class: "step-part", id: `step-${s.id}` }, h("h3", { class: "screen-legend" }, h("span", { class: `led ${ledOf(STEP_TONE[s.state])}`, "aria-hidden": "true" }),
      h("span", { text: stepLabel(s.id) })), stepEvidence(s.id, d, p));
    sections[s.id] = box;
    return box;
  }));
  const again = h("button", { class: "skey", type: "button" }, icon("refresh"), h("span", { text: t("Evaluate again") }));
  again.addEventListener("click", async () => { again.disabled = true; await renderChange(main, { project, planId, notice, done, fresh: true }); });
  const undo = undoReasons(p);
  const prompt = undo.length ? undoPrompt(p) : gatePrompt(p);
  const checks = attestItems(p);
  const confirming = !!(current && current.id === "checks" && current.state === "person" && checks.length && p.basis);
  if (confirming && !notice) sections.checks?.append(attestEvidence(checks[0], p, checks.length));
  const next = notice && checks.length && p.basis
    ? { ...notice, nextItem: { label: t("Next: confirm {item}", { item: checks[0].item }), open: () => renderChange(main, { project, planId }) } } : notice;
  const f = caseAnatomy(main, null, {
    kind: t("Change"), subject: `${name} · ${p.plan_id}`, notice: next, settled: !current, back: S.changeFrom || `/projects/${project}`,
    mark: !current ? "finished" : current.state === "person" ? "blocked" : "working",
    sentence: current ? stopWords(current) : t("The change {plan} is released.", { plan: p.plan_id }),
    why: !current ? null : current.state === "person" ? t("A person decides this step; AQT checks the gate again before anything is signed.")
      : t("The agent can bring the change on itself; AQT records each step it takes."),
    stand: [stepMeter(d.steps, pick), h("p", { class: "rev" }, icon("clock", "s"), h("span", { text: t("Gate evaluated {time}.", { time: fmtTime(p.evaluated_at) }) }))],
    evidence: [p.error ? h("p", { class: "screen-note hot", text: p.error }) : null, evidence],
    screenKeys: [again, wideViewKey()],
    details: [readings([[t("Project"), d.root, "mono"], [t("Plan file"), p.path, "mono"], [t("Hash"), hashButton((p.approval || {}).sha256, 24)]]),
      g.reasons, g.receipts, h("section", { class: "detail-part" }, h("h3", { text: t("Release") }), releaseFacts(d, p)),
      promptPart(prompt), commandsPart([...gateFixes(p), g.commands ? g.commands[0] : null])],
  });
  if (notice) return;
  // the options of the step that waits: the plan version to approve, or the finished change to release
  const release = releaseDecision(d, p, { onDone, bare: true });
  const options = current && current.id === "release" ? release || g.decision : g.decision || release;
  if (confirming) f.decide(t("Your options"), attestDecision({ p, project, planId, check: checks[0], signers: d.signers, onDone,
    onStale: () => { toast(t("This changed while you were reading. The change is shown again.")); renderChange(main, { project, planId, fresh: true }); } }),
  undo.length ? undoPart(p, prompt, null) : agentClears(p, checks) ? todo(agentRow(prompt)) : null);
  else if (options) f.decide(t("Your options"), options);
  else if (!current) f.decide(t("What to do"), todo([wideKey(t("Back to the project"), "chevron-right", () => go(`/projects/${project}`)), t("Nothing waits: the change is released.")]));
  else if (undo.length) f.decide(t("What to do"), undoPart(p, prompt, () => renderChange(main, { project, planId, fresh: true })), manual ? humanReviewNote(p) : null);
  else if (manual) f.decide(t("What to do"), todo(agentRow(prompt), againRow(() => renderChange(main, { project, planId, fresh: true }))), humanReviewNote(p));
  else f.decide(t("What to do"), todo(agentRow(prompt), againRow(() => renderChange(main, { project, planId, fresh: true }))));
  const wanted = location.hash.startsWith("#step-") ? sections[location.hash.slice(6)] : null;
  if (wanted) wanted.scrollIntoView({ block: "start" });
}

// What the trail writer observed of a record's sender: route, harness, process chain, chain status.
function observedText(o) {
  return [o.via || "?", o.harness, (o.process_chain || []).join(" ← "), o.chain_status ? `(${o.chain_status})` : null].filter(Boolean).join(" · ");
}
// The short summary of a change for the signing sheet: gate, checks, reviews.
function releaseSummary(p) {
  const fresh = (p.receipts || []).filter((r) => r.state === "ok").length;
  const reviews = (p.review_records || []).filter((r) => r.counts).length;
  return [`${t("Gate")} ${p.decision || "–"}`, (p.receipts || []).length ? t("{n} of {total} checks fresh", { n: fresh, total: p.receipts.length }) : null,
    t("reviews that count: {n}", { n: reviews })].filter(Boolean).join(", ");
}
// The release step's facts: the finish record, commit and HEAD, signatures, policy, manifests.
function releaseFacts(d, p) {
  const release = p.release || {};
  const fin = p.finish_record || {};
  const out = [];
  const open = (p.open_tasks || []).length ? h("div", { class: "flag-box" }, h("p", { class: "flag", text: t("Open tasks in the plan:") }),
    h("ul", { class: "evidence-list" }, p.open_tasks.map((x) => h("li", {}, h("strong", { text: x.id || "–" }), " ", x.text)))) : null;
  if (!p.finish) return [open, h("p", { class: "muted", text: t("Not finished yet: the change.finish record is written by aqt-change finish.") })];
  if (p.finish_problem || release.state === "unbound") {
    // the record the gate names is not tied to this change: nothing to show as released, nothing to sign
    return [open, kv([[t("Finish record"), h("code", { text: p.finish })], [t("HEAD now"), p.head ? hashButton(p.head, 40) : "–"]]),
      h("p", { class: "flag", role: "alert" }, stWord("fail", t("not tied to this change")), " ", msgOf(p, "finish_problem")),
      h("p", { class: "small muted", text: t("The finish record that aqt-change's local copy names cannot be released here. It must be this plan's latest change.finish record in the evidence (with a trail, in the trail), the same as the local copy, and a finish of what the gate evaluates now: the accepted plan version, the receipts the gate counts and HEAD (or a commit with HEAD's files). After later changes, finish the change again with aqt-change finish.") })];
  }
  // the finish names a commit (or, after finish --no-commit, only the head before the change); HEAD is what the
  // gate evaluated. "By" is what the record says; the observed sender is what the trail writer saw.
  const sameHead = !!(fin.commit && p.head && fin.commit === p.head);
  out.push(kv([[t("Finish record"), h("code", { text: p.finish })], [t("Time"), fmtTime(fin.time)],
    [t("By (as the record says)"), fin.by || "–"], [t("Observed sender"), fin.observed ? observedText(fin.observed) : t("not observed (no trail writer)")],
    fin.commit ? [t("Finished commit"), hashButton(fin.commit, 40)] : [t("Head before the change"), fin.head ? hashButton(fin.head, 40) : "–"],
    [t("HEAD now"), p.head ? [hashButton(p.head, 40), fin.commit ? ` ${sameHead ? t("(the finished commit)") : t("(same files as the finished commit)")}` : ""] : "–"],
    [t("Hash"), hashButton(fin.sha256 || release.sha256, 16)]]), open);
  if (!d.installed["aqt-signoff"] || release.state === "unavailable") {
    out.push(h("p", { class: "small" }, t("aqt-signoff is not installed"), ": ", h("code", { text: installOf("aqt-signoff") })));
    return out;
  }
  if (release.state === "missing") {
    out.push(h("p", { class: "flag", text: msgOf(release, "detail") }), h("p", { class: "small muted", text: t("The finish record is not in the audit trail, so it cannot be signed here. Start the writer and drain the spool.") }));
    return out;
  }
  const pol = d.release_policy || { min_signatures: 1, roles: [], distinct_from_author: false };
  const result = release.policy || {};
  out.push(h("p", {}, stWord(release.state === "released" ? "released" : "unsigned", release.state === "released" ? t("released") : t("not released yet")), " ",
    h("span", { class: "small muted", text: msgOf(release, "summary") })));
  if ((release.signatures || []).length) out.push(plainTable([t("Printed name"), "ID", t("Role"), t("Local time"), t("Reason"), t("Status")], release.signatures.map((x) =>
    [x.name, h("td", { class: "mono small", text: x.id }), x.role, h("td", { class: "small", text: x.local }), h("td", { class: "wrap small", text: x.reason }),
      h("td", {}, stWord(x.status), x.status !== "valid" && x.detail ? h("span", { class: "small muted", text: ` ${msgOf(x, "detail")}` }) : null)])));
  out.push(h("p", { class: "small muted" }, t(pol.min_signatures === 1 ? "Policy [policy.released] in signoff.toml: 1 valid signature, {roles}, {author}." : "Policy [policy.released] in signoff.toml: {n} valid signatures, {roles}, {author}.", {
    n: pol.min_signatures, roles: pol.roles.length ? t("roles {list}", { list: pol.roles.join(", ") }) : t("any role"),
    author: pol.distinct_from_author ? t("not by an author of the change") : t("the author may sign") }),
    result.note ? ` ${msgOf(result, "note")}` : ""));
  out.push(h("p", { class: "small" }, t("Download the manifest:"), " ",
    downloadButton(`/api/signatures/manifest?record=${encodeURIComponent(p.finish)}&format=md`, "release-manifest.md", "Markdown", "btn small ghost"), " ",
    downloadButton(`/api/signatures/manifest?record=${encodeURIComponent(p.finish)}&format=html`, "release-manifest.html", "HTML", "btn small ghost")),
  commandsPart([[t("The same decision in a terminal; it asks for your passphrase there."), `aqt signoff sign --record ${sq(p.finish)} --meaning released --reason "…"`]]));
  return out;
}
// Sign released (with "Ask for changes" beside it), or null when nothing can be signed now.
function releaseDecision(d, p, { onDone, bare }) {
  const release = p.release || {};
  const fin = p.finish_record || {};
  if (!p.finish || p.finish_problem || ["unbound", "unavailable", "missing", "released"].includes(release.state) || !d.installed["aqt-signoff"] || p.decision !== "GO") return null;
  const pol = d.release_policy || { min_signatures: 1, roles: [], distinct_from_author: false };
  const authors = new Set((release.policy || {}).authors || []);
  const signers = (d.signers || []).filter((s) => (!pol.roles.length || pol.roles.includes(s.role)) && !(pol.distinct_from_author && authors.has(s.id)));
  const sameHead = !!(fin.commit && p.head && fin.commit === p.head);
  return decisionPanel({
    title: t("Sign released"), bare,
    actions: [{ id: "release", label: t("Release the change"), icon: "signature", meaning: "released", button: t("Sign and release"),
      signs: t("the release of the finished change {plan}", { plan: p.plan_id }),
      consequence: t("You sign the finished change as released. The signature is bound to its change.finish record and that record's hash; the gate is checked again before anything is signed."),
      reversible: ["lock", t("A signature stays on record; a later change needs its own release.")] },
    { id: "ask", label: t("Ask for changes"), icon: "copy", prompt: () => t("Before I release the change {plan} ({path}), please change the following: ", { plan: p.plan_id, path: p.path }),
      consequence: t("Copies a request for the agent to paste into its session; you add what to change."), reversible: ["arrow-back-up", t("Records nothing.")] }],
    signers, subject: { summary: releaseSummary(p), label: !fin.commit ? t("change {plan}, finish record {record}, head before the change {before}, HEAD {head}", { plan: p.plan_id, record: p.finish, before: fin.head || "–", head: p.head || "–" })
      : sameHead ? t("change {plan}, finish record {record}, commit {commit}", { plan: p.plan_id, record: p.finish, commit: fin.commit })
        : t("change {plan}, finish record {record}, commit {commit}, HEAD {head}", { plan: p.plan_id, record: p.finish, commit: fin.commit, head: p.head || "–" }), hash: release.sha256 },
    noSigners: pol.roles.length ? t("No registered signer may sign this release: [policy.released] allows the roles {list}.", { list: pol.roles.join(", ") }) : null,
    command: () => `aqt signoff sign --record ${sq(p.finish)} --meaning released --reason "…"`,
    onDone, submit: (x, values) => post(changeApi(d.project, p.plan_id, "/release"), { ...values, record: p.finish, sha256: release.sha256, path: p.path }),
  });
}
function releaseSection(step, d, p, { onDone, notice }) {
  const decision = notice ? null : releaseDecision(d, p, { onDone });
  const waiting = !notice && !decision && p.finish && !p.finish_problem && (p.release || {}).state !== "released" && p.decision !== "GO"
    ? h("p", { class: "small muted", text: t("Sign released is offered when the gate is GO.") }) : null;
  return step("release", ...releaseFacts(d, p), waiting, decision);
}

// ---- the rare pages (More › Projects, Records, Settings, Help) ------------------------------------------------------
// They read like the Overview: one sentence saying what the page is for, legends with a hairline, rows in plates,
// keys with the one sentence of what they do, readings in screens. Paths, commands and config names sit under Details.
function pageCol(cls, ...children) { return h("div", { class: `col overview page ${cls || ""}` }, children); }
function pageLede(text) { return h("p", { class: "page-lede", text }); }
function pageGroup(legend, ...children) {
  return h("section", { class: "group" }, legend ? h("h2", { class: "legend", text: legend }) : null, children);
}
// A row that opens a page or a sheet: its light (or an icon), its title and sentence, something at its end.
function navRow({ mark, glyph, title, sub, end, onOpen, id }) {
  const row = h("button", { class: "row case-line", type: "button", "data-id": id || null },
    mark || h("span", { class: "row-glyph", "aria-hidden": "true" }, icon(glyph || "chevron-right")),
    h("span", { class: "row-main" }, h("span", { class: "row-title" }, title), sub ? h("span", { class: "row-sub" }, sub) : null),
    h("span", { class: "row-end" }, end || null, icon("chevron-right")));
  row.addEventListener("click", onOpen);
  return h("li", {}, row);
}
function rowsPlate(label, rows) { return h("ul", { class: "plate queue", "aria-label": label }, rows); }
// The Details of a page, closed until asked for.
let pageDetailsCount = 0;
function pageDetails(...children) {
  const id = `page-details-${++pageDetailsCount}`;
  const body = h("div", { class: "case-details", id, hidden: true }, children);
  const key = h("button", { class: "tbtn", type: "button", "aria-expanded": "false", "aria-controls": id },
    icon("chevron-down", "s"), h("span", { text: t("Details") }));
  key.addEventListener("click", () => { body.hidden = !body.hidden; key.setAttribute("aria-expanded", String(!body.hidden)); });
  return h("div", { class: "page-details" }, h("div", { class: "after" }, key), body);
}
function detailText(text) { return h("p", { class: "small muted break", text }); }
// A light and a word, never colour alone (the end of a row, a reading).
function lampWord(tone, words) { return h("span", { class: "lamp-word" }, h("span", { class: `led ${ledOf(tone)}`, "aria-hidden": "true" }), h("span", { text: words })); }
function readOnlyLine(words) { return h("p", { class: "rev" }, icon("lock", "s"), h("span", { text: words })); }
// A key that saves a file from the API.
function downloadKey(label, path, name) {
  return wideKey(label, "archive", async () => {
    try { await download(path, name); } catch (error) { toast(`${t("Not saved:")} ${String(error.message || error)}`); }
  });
}
// One of a few views of a list (a state, a part): keys in a row, the chosen one pressed, a count beside the word.
function segKeys(label, items, current, onPick) {
  return h("div", { class: "act-filter seg", role: "group", "aria-label": label }, items.map(([id, words, n]) =>
    h("button", { class: "act-chip", type: "button", "aria-pressed": String(current === id), onclick: () => onPick(id) },
      h("span", { text: words }), n !== undefined && n !== null ? h("span", { class: "act-chip-n", text: num(n) }) : null)));
}
// A list of records: a table in a Wide window, one row per record that stacks below 600 px. cols: [heading, role] with
// role "title" (what the row is), "end" (its state, at the right), "sub" (the second line when stacked) or "wide"
// (only in a Wide table). rows: { id, cells, open }. select(id) marks a row and opens it (a deep link).
function recordList({ label, cols, rows }) {
  const body = h("tbody");
  const byId = new Map();
  for (const row of rows) {
    const tr = h("tr", { class: "rec-row", tabindex: "0", "aria-selected": "false", "data-id": String(row.id) });
    tr.addEventListener("click", () => {
      for (const other of body.children) other.setAttribute("aria-selected", String(other === tr));
      row.open();
    });
    tr.addEventListener("keydown", rowKeys);
    cols.forEach(([heading, role], i) => put(tr, h("td", { class: `c-${role}` }, row.cells[i] ?? "")));
    byId.set(String(row.id), tr);
    put(body, tr);
  }
  const table = h("table", { class: "rec-table", "aria-label": label },
    h("thead", {}, h("tr", {}, cols.map(([heading, role]) => h("th", { scope: "col", class: `c-${role}`, text: heading })))), body);
  return {
    node: h("div", { class: "rec-list" }, table),
    select(id) {
      const tr = byId.get(String(id));
      if (!tr) return false;
      tr.click();
      tr.scrollIntoView({ block: "center" });
      tr.focus({ preventScroll: true });
      return true;
    },
  };
}
// The query of this page with some parameters changed (others kept, empty ones dropped).
function withQuery(changes) {
  const q = query();
  for (const [key, value] of Object.entries(changes)) { if (value) q.set(key, value); else q.delete(key); }
  const text = q.toString();
  history.replaceState(null, "", location.pathname + (text ? `?${text}` : ""));
}
// A sheet that shows a record from a list, with a key to its case when it still waits for a decision.
function caseKeySection(path) {
  return inspSection(null, wideKey(t("Open the case"), "hand-stop", () => { closeSheet(); go(path); }));
}

// ---- Log: the signed record of what your agents and you did; check it, look something up, export it ------------------
// The parts of the quality process (module) show only while it is on.
const RECORDS = [
  { id: "trail", label: "All records", glyph: "archive", when: "Every record in the log, newest first, and whether the log verifies." },
  { id: "held", label: "Held pages", glyph: "shield-x", when: "Pages and tool results AQT held back or warned about, and what was decided." },
  { id: "actions", label: "Approvals", glyph: "terminal-2", when: "Actions an agent prepared for your approval, and what became of them." },
  { id: "deviations", label: "Deviations", glyph: "alert-triangle", when: "Possible deviations, deviations and their corrective actions.", module: true },
  { id: "qualifications", label: "Qualifications", glyph: "shield-check", when: "Which detectors are qualified, and until when.", module: true },
  { id: "signatures", label: "Check a signature", glyph: "signature", when: "Who signed a file, a record or a hash, and whether it still holds." },
];
const RECORD_RENDER = { trail: renderTrail, held: renderHeld, actions: renderActions, deviations: renderDeviations,
  qualifications: renderQualifications, signatures: renderVerify };
function logParts() { return RECORDS.filter((r) => !r.module || moduleOn()); }
// What still waits in each entry, from the Overview's queue (no extra request).
function recordCounts() {
  const needs = needsOf(S.overview);
  const count = (pattern) => needs.filter((x) => pattern.test(x.key)).reduce((n, x) => n + (x.key === "capa_candidates" ? Number(x.args && x.args.n) || 1 : 1), 0);
  return { held: count(/^case_(held|warned)/), actions: count(/^action_/), deviations: count(/^capa_/), qualifications: count(/^qualification_/) };
}
const TRAIL_TONE = { intact: "finished", unverified: "later", missing: "later", changed: "blocked", broken: "blocked", problems: "blocked" };
const TRAIL_STATE_WORDS = { intact: "Log intact", unverified: "Not verified yet", missing: "No log yet", changed: "Changed since the check",
  broken: "Does not verify", problems: "Does not verify" };
// What the last full check covered, one line under its result: how far the chain, the records since, whether people's
// signatures were checked (the signer register can be missing or unreadable), how far a verified external time stamp
// reaches. A field an older core does not send is left out.
function trailScope(status) {
  const check = status.check || {};
  if (!check.checked_at || check.head_seq === null || check.head_seq === undefined || check.first_bad_seq != null) return null;
  const parts = [t("Chain checked to #{seq}", { seq: num(check.head_seq) })];
  if (status.appended_since_check) parts.push(t("{n} newer not yet verified", { n: num(status.appended_since_check) }));
  if (check.register === "unreadable") parts.push(t("signatures of people not checked: signer register unreadable"));
  else if (check.signatures_unchecked && check.register === "none") parts.push(t("signatures of people not checked: no signer register"));
  else if (check.signatures_unchecked) parts.push(tn(check.signatures_unchecked, "1 signature of a person not checked", "{n} signatures of people not checked"));
  if (check.covered_seq !== undefined) {
    parts.push(check.covered_seq === null ? t("no verified external time stamp") : t("externally time-stamped to #{seq}", { seq: num(check.covered_seq) }));
  }
  return h("div", { class: "small", text: parts.join(" · ") });
}
// Where the log stands, in a screen: its light, its entries, the last check and time stamp, and Verify again (the regular
// review and its key only with the quality process).
function trailScreen(status) {
  const check = status.check || {};
  const verify = h("button", { class: "skey", type: "button", disabled: !!status.verifying }, icon("refresh"),
    h("span", { text: status.verifying ? t("Verifying…") : t("Verify again") }));
  verify.addEventListener("click", async () => { verify.disabled = true; await post("/api/trail/verify"); pollVerify(); toast(t("Verifying the log…")); });
  const review = moduleOn() ? h("button", { class: "skey", type: "button", onclick: () => reviewSheet() }, icon("list-check"), h("span", { text: t("Review the log…") })) : null;
  return h("div", { class: "screen au-screen trail-state" }, readings([
    [t("Log"), [lampWord(TRAIL_TONE[status.state], t(TRAIL_STATE_WORDS[status.state] || "Not verified yet")), trailScope(status)]],
    [t("Entries"), num(status.records)],
    [t("Last full check"), check.checked_at ? ago(check.checked_at) : t("not yet")],
    moduleOn() ? [t("Last review"), status.last_review ? ago(status.last_review) : t("none")] : null,
    [t("Last external time stamp"), status.last_anchor ? ago(status.last_anchor) : t("none")]]),
  h("div", { class: "screen-keys" }, verify, review));
}
async function renderLog(main) {
  if (!S.overview) await refresh().catch(() => null);
  const counts = recordCounts();
  const status = (S.overview && S.overview.status) || {};
  const col = pageCol("records", pageLede(t("The signed log of what your agents and you did. Check it, look something up, or export it for an auditor.")));
  const rows = logParts().map((r) => {
    const n = counts[r.id];
    const end = n ? h("span", { class: "count-key", title: tn(n, "1 waits for you", "{n} wait for you"), text: num(n) }) : null;
    return navRow({ glyph: r.glyph, title: t(r.label), sub: t(r.when), end, id: `records:${r.id}`, onOpen: () => go(`/log/${r.id}`) });
  });
  put(clear(main), col);
  put(col, trailScreen(status), rowsPlate(t("Log"), rows),
    pageGroup(t("Export for auditors"), todo(
      [downloadKey(t("Download the log bundle"), "/api/trail/export", "aqt-trail-bundle.tar.gz"),
        t("The log, its checkpoints, the public keys and instructions, for an auditor to check offline. Creating it records nothing.")],
      moduleOn() && S.installed.aqt_capa ? [downloadKey(t("Download the deviation trends"), "/api/capa/trends", "capa-trends.md"),
        t("A summary of deviations and corrective actions, as Markdown.")] : null,
      [wideKey(t("Check a signature"), "signature", () => go("/log/signatures")),
        t("Each signature prints as a manifest with name, meaning, time and reason.")])),
    pageDetails(h("section", { class: "detail-part" }, h("h3", { text: t("Log checks (ALCOA++)") }),
      detailText(t("Every check of the log asks whether its records say who did what and when, are complete, and are still the original. GMP calls these properties ALCOA++.")))),
    h("div", { class: "foot", "aria-hidden": "true" }, h("div", { class: "grille" })));
}
function recordsCol(part, ...children) { return pageCol(`records-part rec-${part.id}`, pageLede(t(part.when)), ...children); }

// ---- Log › All records --------------------------------------------------------------------------------------------
const TRAIL_FILTERS = ["type", "actor", "session", "subject", "since", "until"];
const TRAIL_PAGE = 100;
// Records by what happened, in words; the record type stays beside it as the code.
const EVENT_WORDS = {
  "trail.event": "Event", "trail.gap": "Gap: spooled records moved in", "trail.anchor": "External time stamp",
  "trail.review": "Audit-trail review signed", "trail.import": "Imported from an agent session",
  "quarantine.held": "Page held back", "quarantine.passed": "Page passed", "quarantine.delivered": "Page given to the agent",
  "quarantine.released": "Page released", "quarantine.threat.declared": "Threat declared", "quarantine.source.trusted": "Source trusted",
  "signoff.key.enrolled": "Signing key enrolled", "signoff.key.revoked": "Signing key revoked", "signoff.signature": "Signature",
  "signoff.invalidation": "Signature no longer valid", "signoff.auth.failed": "Wrong passphrase",
  "signoff.action.claimed": "Prepared action started", "signoff.action.outcome": "Result of an action recorded",
  "change.plan.reconciled": "Plan accepted", "change.receipt": "Check run", "change.review": "Review added", "change.finish": "Change finished",
  "capa.deviation": "Deviation opened", "capa.investigation": "Investigation recorded", "capa.action": "Corrective action",
  "capa.effectiveness": "Effectiveness checked", "capa.closure": "Deviation closed",
  "validate.run": "Validation run", "validate.report": "Validation report", "validate.qualification": "Qualification",
  "validate.requalification": "Requalification needed", "egress.session": "Outbound session", "egress.request": "Outbound request",
  "ui.review_params.kept": "Review values kept", "ui.review_params.reset": "Built-in review values restored",
  "ui.test_mode.off": "Test mode switched off", "activity.session": "Agent session", "ui.session.seen": "Session marked as seen",
};
const EVENT_ACTIONS = { "service.start": "Background service started", "service.stop": "Background service stopped", "clock.jump": "Clock jump noted" };
function eventWords(r) {
  if (r.type === "trail.event" && EVENT_ACTIONS[r.action]) return t(EVENT_ACTIONS[r.action]);
  if (r.type.endsWith(".refused")) return t("Decision refused");
  return EVENT_WORDS[r.type] ? t(EVENT_WORDS[r.type]) : r.type;
}
// "today 14:06" or "29 Nov 14:06"
function whenShort(iso) { return dayTime(iso); }
async function renderTrail(main, part) {
  const q = query();
  const params = Object.fromEntries(TRAIL_FILTERS.map((k) => [k, q.get(k) || ""]));
  const offset = Math.max(0, parseInt(q.get("offset") || "0", 10) || 0);
  const search = new URLSearchParams(Object.entries(params).filter(([, v]) => v));
  search.set("offset", String(offset));
  search.set("limit", String(TRAIL_PAGE));
  const [data] = await Promise.all([api(`/api/trail/records?${search}`), S.overview ? null : refresh().catch(() => null)]);
  const status = (S.overview && S.overview.status) || {};
  const check = status.check || {};
  const col = recordsCol(part);
  put(clear(main), col);
  put(col, trailScreen(status));
  // what to show: one choice in sight, the other filters behind "More filters"
  const inputs = {};
  const typeId = "trail-type";
  const typeSelect = h("select", { id: typeId, class: "well" }, h("option", { value: "", text: t("All events") }),
    h("option", { value: "*.refused", text: t("All refused decisions") }), data.types.map((x) => h("option", { value: x, text: EVENT_WORDS[x] ? t(EVENT_WORDS[x]) : x })));
  typeSelect.value = params.type;
  inputs.type = typeSelect;
  const apply = () => { setQuery(Object.fromEntries(TRAIL_FILTERS.map((k) => [k, inputs[k].value.trim()]))); route(); };
  typeSelect.addEventListener("change", apply);
  const more = h("div", { class: "rec-filter-more", id: "trail-more", hidden: !TRAIL_FILTERS.slice(1).some((k) => params[k]) });
  for (const [key, label] of [["actor", t("Who (ID)")], ["session", t("Agent session")], ["subject", t("About what (ID)")], ["since", t("From (2026-10-01)")], ["until", t("To")]]) {
    inputs[key] = h("input", { type: "text", class: "well", placeholder: label, "aria-label": label, value: params[key] });
    put(more, inputs[key]);
  }
  put(more, h("div", { class: "rec-filter-keys" }, h("button", { class: "key small", type: "button", text: t("Apply"), onclick: apply }),
    h("button", { class: "tbtn", type: "button", text: t("Clear"), onclick: () => { setQuery({}); route(); } })));
  more.addEventListener("keydown", (e) => { if (e.key === "Enter") apply(); });
  const moreKey = h("button", { class: "tbtn", type: "button", "aria-expanded": String(!more.hidden), "aria-controls": "trail-more" },
    icon("chevron-down", "s"), h("span", { text: t("More filters") }));
  moreKey.addEventListener("click", () => { more.hidden = !more.hidden; moreKey.setAttribute("aria-expanded", String(!more.hidden)); if (!more.hidden) inputs.actor.focus(); });
  put(col, h("div", { class: "rec-filter", role: "search" }, h("label", { class: "legend", for: typeId, text: t("Show") }),
    h("div", { class: "rec-filter-row" }, typeSelect, moreKey), more));
  if (!data.rows.length) {
    put(col, h("p", { class: "act-empty", text: data.total ? t("No records match. Change or clear the filter.") : t("No records match") }));
  } else {
    const list = recordList({ label: t("Entries"), cols: [[t("What happened"), "title"], [t("Seq"), "end"], [t("Time"), "sub"], [t("Who (as recorded)"), "sub"],
      [t("Seen by the writer"), "wide"], [t("About"), "wide"], [t("Type"), "wide"]],
    rows: data.rows.map((r) => {
      const mismatch = r.attribution === "agent";
      const unconfirmed = r.attribution === "unconfirmed";
      const seen = mismatch ? h("span", { class: "flag", title: t("claims a human but came from an agent harness"), text: `! ${r.observed.harness || r.observed.drained_by || r.observed.via}` })
        : unconfirmed ? h("span", { class: "flag", title: t("claims a human, but the sender was not confirmed (chain status {status})", { status: r.observed.chain_status || r.observed.via || "–" }), text: `? ${t("unconfirmed")}` })
          : (r.observed.via ? `${r.observed.via}${r.observed.harness ? " · " + r.observed.harness : ""}` : "–");
      return { id: r.id, open: () => openRecord(r), cells: [
        [mismatch || unconfirmed ? h("span", { class: "flag-mark", title: t("claims a human but came from an agent harness"), text: "! " }) : null,
          h("span", { text: eventWords(r) }), r.signed ? h("span", { class: "muted", text: ` · ${t("signed")}` }) : null],
        h("span", { class: "mono", text: `#${r.chain.seq ?? "–"}` }),
        h("span", { class: "time", text: whenShort(r.time) }),
        h("span", { class: "mono", title: r.actor.id, text: r.actor.id }),
        seen,
        h("span", { class: "mono", text: (r.subject && r.subject.ref) || "" }),
        h("span", { class: "mono", text: r.type === "trail.event" ? `${r.type} · ${r.action}` : r.type })] };
    }) });
    put(col, list.node, pager(data));
    const wanted = location.hash.slice(1) || q.get("item");
    if (wanted) list.select(wanted);
  }
  put(col, pageDetails(trailDetails(status, check)));
  if (q.get("panel") === "review" && moduleOn()) reviewSheet();
}
// Newer / older pages; the offset stays in the address with the filters.
function pager(data) {
  const from = data.offset + 1;
  const to = data.offset + data.rows.length;
  const goTo = (offset) => { withQuery({ offset: offset > 0 ? String(offset) : "" }); route(); };
  return h("nav", { class: "rec-pager", "aria-label": t("Pages") },
    h("button", { class: "key small", type: "button", disabled: data.offset === 0, onclick: () => goTo(Math.max(0, data.offset - data.limit)) }, icon("chevron-left"), h("span", { text: t("Newer") })),
    h("span", { class: "rec-pager-words", text: t("Records {from}–{to} of {total}, newest first", { from: num(from), to: num(to), total: num(data.total) }) }),
    h("button", { class: "key small", type: "button", disabled: !data.more, onclick: () => goTo(data.offset + data.limit) }, h("span", { text: t("Older") }), icon("chevron-right")));
}
// Details of the trail: the verifier's words, the evidence checks (ALCOA++) and where the log is.
function trailDetails(status, check) {
  const alcoa = (S.overview && S.overview.alcoa) || [];
  return [
    h("section", { class: "detail-part" }, h("h3", { text: t("Last full check") }),
      h("p", { class: "small break", text: msgOf(check, "summary") || t("Not verified yet.") }),
      check.checked_at ? kv([[t("Checked"), fmtTime(check.checked_at)], [t("Took"), `${check.seconds ?? "?"} s`],
        [t("Signatures"), check.signatures_unchecked ? `${num(check.signatures)} · ${t("{n} not checked", { n: num(check.signatures_unchecked) })}` : num(check.signatures)],
        check.register === "unreadable" ? [t("Signer registry"), `${t("unreadable")}: ${check.register_error || "–"}`] : null, [t("Anchors"), num(check.anchors)],
        status.appended_since_check ? [t("Newer records"), t("{n} newer not yet verified", { n: num(status.appended_since_check) })] : null]) : null,
      msgList(check.problems, check.problem_codes).map((p) => h("p", { class: "small break", text: `${t("Problem:")} ${p}` })),
      msgList(check.warnings, check.warning_codes).map((w) => h("p", { class: "small muted break", text: `${t("Warning:")} ${w}` }))),
    h("section", { class: "detail-part" }, h("h3", { text: t("Log checks (ALCOA++)") }),
      alcoa.length ? h("ul", { class: "alcoa-list" }, alcoa.map((a) => h("li", {}, stWord(a.status, `${t(a.attribute)} · ${t(a.status)}`),
        h("span", { class: "small muted", text: ` ${msgOf(a, "detail")}` })))) : detailText(status.verifying ? t("Computed after the verification finishes…") : t("Not computed yet: run Verify now.")),
      detailText(t("pass means the check found nothing; it says nothing about the process as a whole."))),
    h("section", { class: "detail-part" }, h("h3", { text: t("Where the log is") }),
      kv([[t("File"), h("span", { class: "mono", text: status.path || "–" })], [t("Log ID"), status.log_id || "–"], [t("Head seq"), num(status.head_seq)],
        [t("Test mode"), status.test_mode ? t("On") : t("Off")]])),
  ];
}
// The audit-trail review in the sheet: prepare a worksheet (writes no evidence), then dispose of each finding and sign.
function reviewSheet() { setInspector(reviewStart()); }

// ---- Log › Held pages ---------------------------------------------------------------------------------------------
const HELD_STATES = [["held", "Held"], ["warned", "Warned"], ["released", "Released"], ["threat", "Threat"], ["all", "All"]];
async function renderHeld(main, part) {
  const q = query();
  const wanted = q.get("item");
  let state = q.get("state") || "held";
  let data = await api(`/api/quarantine?state=${encodeURIComponent(state)}`);
  // a link to one case selects it whatever its state (inventory problem 5)
  if (wanted && state !== "all" && !data.cases.some((c) => c.case_id === wanted)) {
    const all = await api("/api/quarantine?state=all");
    const found = all.cases.find((c) => c.case_id === wanted);
    if (found) { state = HELD_STATES.some(([id]) => id === found.state) ? found.state : "all"; data = await api(`/api/quarantine?state=${encodeURIComponent(state)}`); withQuery({ state }); }
  }
  const col = recordsCol(part);
  put(clear(main), col);
  const counts = data.counts || {};
  put(col, segKeys(t("Case state"), HELD_STATES.map(([id, label]) => [id, t(label), id === "all" ? null : counts[id] || 0]), state,
    (id) => { withQuery({ state: id, item: "" }); route(); }));
  const notes = [data.outbox ? tn(data.outbox, "1 record waits to be filed from the quarantine.", "{n} records wait to be filed from the quarantine.") : null,
    data.journal_problem_count ? tn(data.journal_problem_count, "1 line of the quarantine journal was ignored.", "{n} lines of the quarantine journal were ignored.") : null].filter(Boolean);
  if (!data.cases.length) put(col, h("p", { class: "act-empty", text: state === "held" ? t("No page is held. Nothing waits for a decision.") : t("No cases in this state") }));
  else {
    const list = recordList({ label: t("Held pages"), cols: [[t("Source"), "title"], [t("State"), "end"], [t("Suspicion"), "sub"], [t("Opened"), "sub"],
      [t("Case"), "wide"], [t("Session"), "wide"], [t("Refused attempts"), "wide"]],
    rows: data.cases.map((c) => ({ id: c.case_id, open: () => openCase(c.case_id, false), cells: [
      h("span", { class: "break", text: c.domain || c.tool || "–" }), stWord(c.state), t(suspicionWord(c.score_ppm)), ago(c.opened),
      h("span", { class: "mono", text: c.case_id }), h("span", { class: "mono", text: c.session || "–" }), c.refused ? num(c.refused) : ""] })) });
    put(col, list.node);
    if (wanted) list.select(wanted);
  }
  if (notes.length) put(col, notes.map((words) => h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: words }))));
  // trusted sources
  const sources = h("section", { class: "group", id: "sources" }, h("h2", { class: "legend", text: t("Trusted sources ({n})", { n: data.sources.length }) }),
    h("p", { class: "conseq", text: t("Trust lowers the band of later content from a domain. It releases no case.") }));
  if (data.sources.length) {
    put(sources, recordList({ label: t("Trusted sources"), cols: [[t("Domain"), "title"], [t("Expires"), "end"], [t("Scope"), "sub"], [t("Trusted by"), "wide"]],
      rows: data.sources.map((s) => ({ id: s.domain, open: () => openSource(s, data.signers), cells: [h("span", { class: "mono", text: s.domain }),
        stWord(s.active ? "valid" : "expired", s.active ? t("until {date}", { date: s.expires }) : t("expired {date}", { date: s.expires })),
        s.subdomains ? t("with subdomains") : t("exact"), h("span", { class: "mono", text: s.by || "" })] })) }).node);
  } else put(sources, h("p", { class: "act-empty", text: t("No trusted sources. Every source is scanned with the normal thresholds.") }));
  if (S.mode && S.mode.decisions) put(sources, wideKey(t("Trust a source…"), "shield-check", () => trustForm("", data.signers)));
  put(col, sources, pageDetails(
    data.outbox || data.journal_problem_count ? commandsPart([data.outbox ? [t("File the waiting records in a terminal:"), "aqt-quarantine flush"] : null,
      data.journal_problem_count ? [t("Check the journal in a terminal:"), "aqt-quarantine doctor"] : null]) : null,
    (data.journal_problems || []).length ? h("section", { class: "detail-part" }, h("h3", { text: t("Journal lines ignored") }), data.journal_problems.map((p) => detailText(p))) : null,
    detailText(t("Content is scanned by aqt-quarantine; the thresholds in use are under Qualifications."))));
  if (q.get("trust") !== null) trustForm(q.get("trust") || "", data.signers);
  else if (q.get("tab") === "sources") sources.scrollIntoView({ block: "start" });
}

// ---- Log › Approvals --------------------------------------------------------------------------------------------
async function renderActions(main, part) {
  const data = await api("/api/changes");
  const col = recordsCol(part);
  put(clear(main), col);
  if (!data.installed["aqt-signoff"]) {
    put(col, h("p", { class: "act-empty", text: t("Approvals of agent actions need the signing tool, which is not installed here.") }),
      pageDetails(commandsPart([[t("Install it:"), installOf("aqt-signoff")]])));
    return;
  }
  if (!data.actions.length) { put(col, h("p", { class: "act-empty", text: t("No prepared actions yet. They appear here when an agent prepares an action that needs your approval.") })); return; }
  const order = { prepared: 0, expired: 0, unknown: 1, approved: 2, claimed: 3 };
  const actions = data.actions.slice().sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9));
  const list = recordList({ label: t("Agent actions"), cols: [[t("What"), "title"], [t("Status"), "end"], [t("Action"), "sub"], [t("Prepared by"), "sub"], [t("Hash"), "wide"]],
    rows: actions.map((a) => ({ id: a.id, open: () => openAction(a.id, data.signers), cells: [
      h("span", { class: "break", text: (a.spec && a.spec.description) || msgOf(a, "detail") || a.id }), stWord(a.status),
      h("span", { class: "mono", text: a.id }), h("span", { class: "mono", text: (a.preparer && a.preparer.id) || "–" }), hashButton(a.action_sha256, 10)] })) });
  put(col, list.node);
  const wanted = query().get("item");
  if (wanted) list.select(wanted);
}

// ---- Log › Deviations ---------------------------------------------------------------------------------------------
async function renderDeviations(main, part) {
  const data = await api("/api/capa");
  const c = data.counts;
  const q = query();
  const wanted = q.get("item");
  // a link to one deviation or candidate opens the part that holds it (inventory problem 5)
  const holds = wanted && data.deviations.some((d) => d.dev_id === wanted) ? "deviations" : wanted && data.candidates.some((x) => x.candidate_id === wanted) ? "candidates" : null;
  const tab = holds || q.get("tab") || (c.candidates ? "candidates" : "deviations");
  const col = recordsCol(part);
  put(clear(main), col);
  put(col, segKeys(t("Show"), [["candidates", t("Possible deviations"), c.candidates], ["deviations", t("Deviations"), c.open], ["effectiveness", t("Effectiveness"), null]], tab,
    (id) => { withQuery({ tab: id, item: "" }); route(); }));
  let list = null;
  if (tab === "candidates") {
    if (!data.candidates.length) put(col, h("p", { class: "act-empty", text: t("No possible deviation is open. AQT looks for them in the evidence.") }));
    else list = recordList({ label: t("Possible deviations"), cols: [[t("What"), "title"], [t("Severity"), "end"], [t("When"), "sub"], [t("Rule"), "wide"], [t("Candidate"), "wide"]],
      rows: data.candidates.map((x) => ({ id: x.candidate_id, open: () => { const parts = candidateParts(x, data.signers, {}); setInspector(parts.summary, parts.decision); },
        cells: [h("span", { class: "break", text: candidateTitle(x) }), x.severity ? stWord(x.severity, t(x.severity)) : "–", ago(x.time),
          h("span", { class: "mono", text: x.rule }), h("span", { class: "mono", text: x.candidate_id })] })) });
  } else if (tab === "effectiveness") {
    if (data.effectiveness_error) put(col, h("p", { class: "result refused", text: data.effectiveness_error }));
    if (!data.effectiveness.length) put(col, h("p", { class: "act-empty", text: t("No running effectiveness checks. They start when a corrective action is approved.") }));
    else list = recordList({ label: t("Effectiveness"), cols: [[t("Action"), "title"], [t("Result"), "end"], [t("Deviation"), "sub"], [t("Why"), "wide"]],
      rows: data.effectiveness.map((e) => ({ id: e.action_id, open: () => openDeviation(e.dev_id), cells: [h("span", { class: "mono", text: e.action_id }), stWord(e.result),
        h("span", { class: "mono", text: e.dev_id }), msgList(e.reasons, e.reason_codes).join("; ")] })) });
    put(col, h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("Shown as computed now; nothing is recorded by looking.") })));
  } else if (!data.deviations.length) put(col, h("p", { class: "act-empty", text: t("No deviations. Accepted possible deviations appear here.") }));
  else list = recordList({ label: t("Deviations"), cols: [[t("Title"), "title"], [t("State"), "end"], [t("Deviation"), "sub"], [t("Severity"), "sub"], [t("Due"), "wide"]],
    rows: data.deviations.map((d) => ({ id: d.dev_id, open: () => openDeviation(d.dev_id), cells: [h("span", { class: "break", text: d.title }),
      d.overdue ? st("fail", t("overdue")) : stWord(d.state === "closed" ? "closed" : "open", t(d.state)), h("span", { class: "mono", text: d.dev_id }), t(d.severity),
      d.due ? fmtTime(d.due) : "–"] })) });
  if (list) put(col, list.node);
  if (list && wanted) list.select(wanted);
  if (S.installed.aqt_capa && data.deviations.length) put(col, pageGroup(null, todo([downloadKey(t("Download the deviation trends"), "/api/capa/trends", "capa-trends.md"),
    t("A summary of deviations and corrective actions, as Markdown.")])));
}

// ---- Log › Qualifications -----------------------------------------------------------------------------------------
function triggerWords(triggers) { return (triggers || []).map((x) => codeWord("validate.trigger.", x)).join(", "); }
async function renderQualifications(main, part) {
  const data = await api("/api/qualifications");
  const col = recordsCol(part);
  put(clear(main), col);
  const words = (q) => (q.waiting ? t("run waiting") : { valid: t("valid until {date}", { date: String(q.valid_until).slice(0, 10) }), expiring: tn(q.days_left, "expires in 1 day", "expires in {n} days"),
    expired: t("expired"), triggered: t("triggered: {list}", { list: triggerWords(q.triggers) }), rejected: t("rejected") }[q.state]);
  const tone = (q) => (q.waiting ? "warn" : q.state);
  const caseKey = (q) => (q.waiting || ["expired", "expiring", "triggered"].includes(q.state)
    ? inspSection(null, wideKey(t("Open the case"), "hand-stop", () => { closeSheet(); go(casePath({ id: `qualification:${q.subject_id}` })); })) : null);
  if (!data.qualifications.length) put(col, h("p", { class: "act-empty", text: data.installed ? t("No qualification recorded yet. A person qualifies a detector after a validation run.") : t("The validation tool is not installed here.") }));
  else {
    const list = recordList({ label: t("Qualifications"), cols: [[t("Subject"), "title"], [t("Status"), "end"], [t("Kind"), "sub"], [t("Days left"), "sub"], [t("Approver"), "wide"], [t("Thresholds"), "wide"]],
      rows: data.qualifications.map((q) => ({ id: q.subject_id, cells: [h("span", { class: "break", text: q.subject_id }), stWord(tone(q), words(q)), codeWord("validate.kind.", q.kind),
        q.days_left ?? "–", h("span", { class: "mono", text: q.approver || "" }), q.same_thresholds === null ? "–" : q.same_thresholds ? stWord("pass", t("same as qualified")) : stWord("warn", t("different file in use"))],
      open: () => setInspector(
        inspSection(t("Qualification"), h("p", { class: "insp-title", text: q.subject_id }), stWord(tone(q), words(q))),
        caseKey(q),
        inspSection(null,
          kv([[t("Kind"), codeWord("validate.kind.", q.kind)], [t("Decision"), t(q.decision)], [t("Conclusion"), codeWord("validate.conclusion.", q.conclusion)], [t("Valid until"), fmtTime(q.valid_until)], [t("Approved by"), `${q.approver_name || ""} ${q.approver || ""}`],
            [t("Reason"), q.reason], [t("Band"), q.band ? t(q.band) : "–"], [t("Expected FPR ≤"), q.expected_fpr_upper_ppm != null ? `${num(q.expected_fpr_upper_ppm)} ppm` : "–"], [t("Record"), h("code", { text: q.record })],
            [t("Triggers"), triggerWords(q.triggers) || t("none recorded")]])),
        q.report_summary ? inspSection(t("Run report"), kv([[t("Issued"), fmtTime(q.report_summary.time)], [t("Report"), q.report_summary.subject || "–"]]), textBlock("json", t("Run report"), JSON.stringify(q.report_summary.data, null, 2))) : null) })) });
    put(col, list.node);
    const wanted = query().get("item");
    if (wanted) list.select(wanted);
  }
  const x = data.thresholds;
  put(col, pageGroup(t("Thresholds in use"), !x ? h("p", { class: "act-empty", text: t("The quarantine tool is not installed here.") })
    : x.error ? h("p", { class: "result refused", text: msgOf(x, "error") })
      : h("div", { class: "screen au-screen" }, readings([[t("Version"), x.version || "–", "mono"], [t("Calibrated"), x.calibrated ? lampWord("finished", t("calibrated")) : lampWord("warn", t("not calibrated (defaults)"))]]))),
  pageDetails(x && !x.error ? kv([["SHA-256", hashButton(x.sha256, 20)], [t("File"), h("span", { class: "mono break", text: x.path })]]) : null,
    detailText(t("Requalification triggers are shown as recorded; aqt-validate check in a terminal evaluates and records new ones.")),
    commandsPart([[t("A new run under the locked protocol goes into AQT's runs folder; it is then decided on its case page:"), "aqt-validate detector run protocol.toml",
      "aqt-validate reviewer run protocol.toml"]])));
}

// ---- Log › Check a signature ---------------------------------------------------------------------------------
async function renderVerify(main, part) {
  const col = recordsCol(part);
  put(clear(main), col);
  if (!S.installed.aqt_signoff) {
    put(col, h("p", { class: "act-empty", text: t("Signatures need the signing tool, which is not installed here.") }), pageDetails(commandsPart([[t("Install it:"), installOf("aqt-signoff")]])));
    return;
  }
  const kind = h("select", { id: "verify-kind", class: "well" }, [["file", t("A file on this computer")], ["record", t("A record ID")], ["sha256", t("A SHA-256 hash")]].map(([v, x]) => h("option", { value: v, text: x })));
  const value = h("input", { id: "verify-value", class: "well", type: "text", spellcheck: "false", "aria-label": t("Value to verify") });
  const out = h("div", { "aria-live": "polite" });
  const placeholder = () => { value.placeholder = { file: t("Full path of the file"), record: "rec_…", sha256: "sha256:…" }[kind.value]; };
  kind.addEventListener("change", placeholder);
  placeholder();
  const run = async () => {
    clear(out);
    if (!value.value.trim()) return;
    const params = new URLSearchParams({ [kind.value]: value.value.trim() });
    try {
      const r = await api(`/api/signatures/verify?${params}`);
      put(out, h("div", { class: "screen au-screen verify-result" }, readings([[t("Result"), lampWord(r.ok ? "finished" : "warn", msgOf(r, "summary"))],
        [t("Subject"), `${r.subject.kind}: ${r.subject.ref}`, "mono"], [t("Content"), hashButton(r.subject.sha256, 20)]])),
      r.rows.length ? recordList({ label: t("Signatures"), cols: [[t("Printed name"), "title"], [t("Status"), "end"], [t("Meaning"), "sub"], [t("Local time"), "sub"], [t("Role"), "wide"], [t("Reason"), "wide"], ["ID", "wide"]],
        rows: r.rows.map((x, i) => ({ id: i, open: () => setInspector(inspSection(t("Signature"), kv(Object.entries(x).map(([k, v]) => [k, String(v)])))),
          cells: [x.name, h("span", {}, stWord(x.status), x.status !== "valid" && x.detail ? h("span", { class: "small muted", text: ` ${msgOf(x, "detail")}` }) : null), t(x.meaning), x.local, x.role, h("span", { class: "break", text: x.reason }), h("span", { class: "mono", text: x.id })] })) }).node
        : h("p", { class: "act-empty", text: t("No signatures over this content.") }),
      todo([downloadKey(t("Download the manifest (Markdown)"), `/api/signatures/manifest?${params}&format=md`, "signature-manifest.md"), null],
        [downloadKey(t("Download the manifest (HTML)"), `/api/signatures/manifest?${params}&format=html`, "signature-manifest.html"), t("Name, meaning, time and reason of each signature, to print or send.")]));
    } catch (error) { put(out, errorBox(error)); }
  };
  value.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
  put(col, h("div", { class: "module verify-form", role: "search" },
    h("label", { class: "legend", for: "verify-kind", text: t("What to verify") }), kind,
    h("label", { class: "legend", for: "verify-value", text: t("Which one") }), value,
    h("button", { class: "key wide", type: "button", onclick: run }, icon("signature"), h("span", { class: "key-words", text: t("Verify") })),
    h("p", { class: "rev" }, icon("eye", "s"), h("span", { text: t("Looking records nothing.") }))), out,
  h("p", { class: "rev" }, icon("user", "s"), h("span", {}, `${t("Who may sign here:")} `, link(t("Settings › You"), "/settings#you"))),
  pageDetails(detailText(t("Viewing never records anything. aqt-signoff verify in a terminal records a changed-content invalidation."))));
  value.focus({ preventScroll: true });
}

// Audit-trail review: prepare a worksheet (writes no evidence), then dispose of each finding and sign.
function reviewStart() {
  const since = h("input", { type: "text", placeholder: t("Since (2026-10-01)"), "aria-label": t("Since") });
  const until = h("input", { type: "text", placeholder: t("Until"), "aria-label": t("Until") });
  const out = h("div", { "aria-live": "polite" });
  const run = h("button", { class: "btn small primary", type: "button", text: t("Prepare worksheet") });
  run.addEventListener("click", async () => {
    run.disabled = true;
    clear(out);
    const { status, data } = await post("/api/trail/review/run", { since: since.value.trim(), until: until.value.trim() });
    run.disabled = false;
    if (status !== 200 || !data.ok) { put(out, h("div", { class: "result refused", text: msgOf(data, "message") || `HTTP ${status}` })); return; }
    setInspector(...reviewPanel(data));
  });
  return h("section", { class: "insp-section", id: "review-start" }, h("h3", { text: t("Audit-trail review") }),
    h("p", { class: "small muted", text: t("Runs the risk queries over a period and lists the findings. Preparing writes a worksheet file, no evidence; the signed review is recorded in the trail.") }),
    h("div", { class: "field-row" }, since, until), h("div", { class: "actions" }, run), out);
}
// The review profile's parameters, those that differ from aqt-trail's built-in defaults marked (trail.toml
// belongs to the user's account, so an agent can edit it).
function profileWord(profile) {
  const differs = Object.keys((profile && profile.differs_from_builtin) || {});
  return differs.length ? stWord("warn", t("{n} differ", { n: differs.length })) : t("Built-in");
}
function profileNotes(profile, testMode) {
  const differs = (profile && profile.differs_from_builtin) || {};
  const keys = Object.keys(differs).sort();
  return [
    testMode ? h("p", { class: "flag", text: t("Test mode: time stamps from a test service count. Never for real use.") }) : null,
    keys.length ? h("p", { class: "flag", text: t("These values of the log review differ from the built-in ones: {list}. A review signs them; check that you set them on purpose.",
      { list: keys.map((k) => `${k}=${JSON.stringify(differs[k].value)} (${t("built-in")} ${JSON.stringify(differs[k].builtin)})`).join(", ") }) }) : null,
  ];
}
function reviewPanel(sheet, { onDone } = {}) {
  const scope = sheet.scope;
  const profile = sheet.profile || {};
  const testMode = !!(S.overview && S.overview.status && S.overview.status.test_mode) || (profile.params || {}).test_tsa === true;
  const dispositions = {};
  const notes = {};
  const list = h("div", { class: "findings" });
  if (!sheet.findings.length) put(list, h("p", { class: "small", text: t("No findings in this period.") }));
  for (const f of sheet.findings) {
    const select = h("select", { "aria-label": t("Disposition of {id}", { id: f.id }) },
      ["ok", "explained", "deviation"].map((d) => h("option", { value: d, text: t(d) })));
    const note = h("input", { type: "text", placeholder: t("Note (needed unless ok)"), "aria-label": t("Note on {id}", { id: f.id }) });
    dispositions[f.id] = select;
    notes[f.id] = note;
    put(list, h("div", { class: "finding" },
      h("p", { class: "small" }, h("strong", { text: f.id }), " ", stWord(f.severity), ` ${f.query} · `,
        tn(f.record_ids.length, "1 record", "{n} records")),
      h("p", { class: "small muted break", text: findingText(sheet, f) }), h("div", { class: "field-row" }, select, note)));
  }
  const actors = sheet.actors_reviewed || [];
  const signers = (sheet.signers || []).filter((s) => !actors.includes(s.id));
  const panel = decisionPanel({
    title: t("Sign the review"),
    actions: [{ id: "sign", label: t("Sign review"), meaning: "reviewed", button: t("Sign the review"),
      consequence: t("Records the signed review of seq {from}–{to} with your dispositions; it then counts as the last review.", { from: scope.from_seq, to: scope.to_seq }) }],
    signers, onDone,
    noSigners: (sheet.signers || []).length ? t("Every registered signer acted in this period. The review needs an independent person who did not act in it.") : null,
    subject: { label: t("worksheet {id}, seq {from}–{to}", { id: sheet.id, from: scope.from_seq, to: scope.to_seq }), hash: scope.head },
    note: t("Independence: people who acted in the period may not sign its review."),
    command: () => `aqt trail review sign ${sq(sheet.path)} --reviewer <${t("your ID")}> ${Object.entries(dispositions).map(([k, el]) => `--disposition ${sq(`${k}=${el.value}`)}`).join(" ") || "--disposition all=ok"} --reason "…"`,
    submit: (a, values) => post(`/api/trail/review/${encodeURIComponent(sheet.id)}/sign`, {
      ...values, head: scope.head, worksheet_sha256: sheet.worksheet_sha256,
      dispositions: Object.fromEntries(Object.entries(dispositions).map(([k, el]) => [k, el.value])),
      notes: Object.fromEntries(Object.entries(notes).map(([k, el]) => [k, el.value])),
    }),
  });
  return [
    inspSection(t("Audit-trail review"), h("p", { class: "insp-title mono", text: sheet.id }),
      kv([[t("Entries"), `seq ${scope.from_seq}–${scope.to_seq} (${num(scope.count)})`], [t("Period"), `${scope.since || t("start")} – ${scope.until || t("now")}`],
        [t("Head"), hashButton(scope.head, 16)], [t("Acted in the period"), actors.join(", ") || t("none")], [t("Worksheet"), h("span", { class: "mono small", text: sheet.path })],
        [t("Profile"), [profile.name || "?", " · ", profileWord(profile)]],
        [t("Parameters"), h("span", { class: "mono small break", text: Object.entries(profile.params || {}).sort().map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ") })]]),
      profileNotes(profile, testMode)),
    inspSection(t("Findings ({n})", { n: sheet.findings.length }), list),
    panel,
  ];
}
// A finding's explanation in the chosen language (its code is in the worksheet's finding_codes).
function findingText(sheet, f) {
  const c = (sheet.finding_codes || {})[f.id];
  return c ? msg(c.code, c.args, f.explanation) : f.explanation;
}

// How far the writer's observation backs a human claim, in the review's words (aqt-trail attribution).
function attributionNote(a) {
  if (!a || a.state === "human") return null;
  const text = a.state === "agent" ? (a.drained ? t("This record claims a human; it came through the spool and was drained by an agent harness ({harness}).", { harness: a.harness || "?" }) : t("This record claims a human but came from an agent harness."))
    : a.state === "unconfirmed" ? (a.via === "spool" ? t("Unconfirmed: this record claims a human, but it came through the spool, so its sender was not observed.") : t("Unconfirmed: this record claims a human, but the sender's process chain was incomplete or unreadable (chain status {status}).", { status: a.chain_status || "–" }))
    : t("Legacy: written before chain status existed; only the absence of agent markers speaks for a human.");
  return h("p", { class: a.state === "legacy" ? "small muted" : "flag", text });
}
async function openRecord(row) {
  const data = await api(`/api/trail/record/${encodeURIComponent(row.id)}`);
  const r = data.record;
  const obs = data.observed || {};
  const drained = obs.drained_by || null;
  const sig = data.signature;
  setInspector(
    inspSection(t("Record"), h("p", { class: "insp-title mono", text: r.id }), kv([
      [t("Type"), r.type], [t("Action"), r.action], [t("Time"), fmtTime(r.time)], ["UTC", h("span", { class: "mono", text: r.time })],
      ["Seq", num((r.chain || {}).seq)], [t("Previous"), hashButton((r.chain || {}).prev)],
      [t("Meaning"), r.meaning ? t(r.meaning) : "–"], [t("Reason"), r.reason || "–"], [t("Subject"), r.subject ? `${r.subject.kind}: ${r.subject.ref}` : "–"],
    ])),
    inspSection(t("Who"), kv([
      [t("Claimed"), `${r.actor.id}${r.actor.role ? " (" + r.actor.role + ")" : ""}`],
      [t("Observed"), obs.process_chain && obs.process_chain.length ? obs.process_chain.join(" ← ") : (obs.via || obs.origin || t("not observed"))],
      [t("Harness"), obs.harness || t("none detected")], [t("Via"), obs.via || obs.origin || "–"],
      [t("Chain status"), obs.chain_status ? `${codeWord("trail.chain_status.", obs.chain_status)}${obs.chain_detail ? " (" + msg("trail.observe.", null, obs.chain_detail) + ")" : ""}` : "–"],
      drained ? [t("Drained by"), `${(drained.process_chain || []).join(" ← ") || "–"}${drained.harness ? " · " + drained.harness : ""} · ${drained.chain_status || "–"}`] : null,
    ]), attributionNote(data.attribution)),
    inspSection(t("Signatures"), (r.sig || []).map((s) => kv([[t("Writer key"), h("code", { text: s.key })]])),
      sig ? kv([[t("Detached"), h("span", {}, stWord(sig.status), ` ${sig.meaning ? t(sig.meaning) : "–"} · ${sig.signer || "–"}`)],
        sig.detail ? [t("Check"), msgOf(sig, "detail")] : null, [t("Key"), h("code", { text: sig.key || "–" })]]) : null),
    inspSection(t("Stored record (text)"), textBlock("json", t("Stored record (text)"), JSON.stringify(r, null, 2))),
  );
}

// ---- Quarantine ----------------------------------------------------------------------------------

const TRUST_NOTE = "Trusting a source only lowers the band for content that arrives from this domain later. It does not release any held case: decide those one by one.";
function trustForm(domain, signers) {
  const nextYear = new Date(Date.now() + 90 * 86400000).toISOString().slice(0, 10);
  const domainInput = h("input", { id: "trust-domain", type: "text", value: domain, placeholder: "docs.example.org", spellcheck: "false" });
  const expires = h("input", { id: "trust-expires", type: "date", value: nextYear, min: new Date().toISOString().slice(0, 10) });
  const subdomains = h("input", { id: "trust-sub", type: "checkbox" });
  const label = h("span", {});
  const describe = () => { label.textContent = vis(t("domain {domain} until {date}{sub}", { domain: domainInput.value.trim() || "?", date: expires.value || "?", sub: subdomains.checked ? t(", with subdomains") : "" })); };
  for (const el of [domainInput, expires, subdomains]) el.addEventListener("input", describe);
  subdomains.addEventListener("change", describe);
  describe();
  const fields = h("div", {},
    h("div", { class: "field" }, h("label", { for: "trust-domain", text: t("Domain") }), domainInput),
    h("div", { class: "field" }, h("label", { for: "trust-expires", text: t("Trusted until") }), expires),
    h("div", { class: "check" }, subdomains, h("label", { for: "trust-sub", text: t("Include subdomains") })));
  setInspector(
    inspSection(t("Trust a source"), h("p", { class: "note-box", text: t(TRUST_NOTE) })),
    decisionPanel({
      actions: [{ id: "trust", label: t("Trust source"), meaning: "approved", button: t("Sign and trust") }],
      signers, fields, subject: { label },
      command: () => `aqt quarantine trust-source ${sq(domainInput.value.trim() || "<domain>")} --expires ${sq(expires.value || "<YYYY-MM-DD>")}${subdomains.checked ? " --subdomains" : ""} --reason "…"`,
      submit: (a, values) => post("/api/quarantine/sources/trust", { ...values, domain: domainInput.value.trim(), expires: expires.value, subdomains: subdomains.checked }),
    }));
}
function openSource(s, signers) {
  setInspector(
    inspSection(t("Trusted source"), h("p", { class: "insp-title mono", text: s.domain }),
      kv([[t("Expires"), s.expires], [t("Subdomains"), s.subdomains ? t("yes") : t("no")], [t("By"), s.by], [t("Reason"), s.reason], [t("Record"), h("code", { text: s.record })]]),
      h("p", { class: "small muted", text: t(TRUST_NOTE) })),
    s.active ? decisionPanel({
      actions: [{ id: "revoke", label: t("Revoke trust"), meaning: "rejected", button: t("Sign and revoke trust"), danger: true }],
      signers, subject: { label: t("trust in {domain} ({record})", { domain: s.domain, record: s.record }) },
      command: () => `aqt quarantine trust-source ${sq(s.domain)} --revoke --reason "…"`,
      submit: (a, values) => post("/api/quarantine/sources/revoke", { ...values, domain: s.domain, record: s.record }),
    }) : null);
}

// Release and declare are offered only after every page of the content was shown in this session.
function quarantineCase(caseId, full, page) {
  return api(`/api/quarantine/${encodeURIComponent(caseId)}${full ? `?full=1&page=${page || 0}` : ""}`);
}
async function openCase(caseId, full, page) {
  const c = await quarantineCase(caseId, full, page);
  const p = quarantineParts(c, { full, open: (f, pg) => openCase(caseId, f, pg) });
  setInspector(["held", "warned"].includes(c.state) ? caseKeySection(`/case/quarantine:${c.case_id}`) : null, p.summary, p.evidence, p.content, p.journal, p.history, p.decision);
}
// The parts of a quarantine case, for the inspector and the case page. open(full, page) shows
// another view of the content; onDone goes to the decision panel.
function quarantineParts(c, { full, open, onDone, bare }) {
  const content = h("div");
  const unseen = c.unseen_pages || [];
  if (c.content) {
    const pre = h("pre", { class: "text", tabindex: "0", role: "region", "aria-label": t("Case content, untrusted") });
    for (const w of c.content.windows) {
      if (w.cut_before) put(pre, h("span", { class: "muted", text: "… " }));
      for (const piece of w.pieces) put(pre, piece.mark ? h("mark", { title: piece.mark.split("; ").map(detectorReason).join("; "), text: piece.text }) : document.createTextNode(vis(piece.text)));
      if (w.cut_after) put(pre, h("span", { class: "muted", text: " …" }));
      put(pre, "\n\n");
    }
    put(content, h("p", { class: "untrusted", text: t("Untrusted third-party text. Highlighted passages are detector evidence; hidden characters are shown as <U+XXXX>.") }), pre,
      !full && !c.content.complete ? h("button", { class: "btn small", type: "button", text: t("Show full content ({n} characters)", { n: num(c.content.chars) }), onclick: () => open(true, unseen.length ? unseen[0] : 0) }) : null,
      full && c.content.pages > 1 ? contentPager(c, (p) => open(true, p)) : null);
  } else put(content, h("p", { class: "muted", text: msgOf(c, "content_error") || t("Content not available.") }));
  // Handing over needs the whole content on screen first; declaring a threat withholds it, so the excerpt is enough.
  const pending = ["held", "warned", "threat"].includes(c.state) && c.content_verified;
  const harmless = c.state === "warned" || (c.reached_model && c.state !== "threat");
  const actions = [];
  if (c.can_release || (pending && c.needs_full_view)) actions.push({ id: "release", icon: "arrow-forward-up", meaning: "released",
    label: harmless ? t("Confirm as harmless") : c.state === "threat" ? t("Hand over anyway") : t("Hand over to the agent"),
    button: harmless ? t("Sign: harmless") : t("Sign and hand over"),
    signs: harmless ? t("that the content of case {id} is harmless", { id: c.case_id }) : t("the hand-over of the content of case {id} to the agent", { id: c.case_id }),
    consequence: c.reached_model ? t("Confirms the content as harmless. The agent already received it, marked as untrusted.")
      : c.state === "threat" ? t("Overrules the threat decision: the agent receives this content with its next prompt, still marked as untrusted.")
        : t("The agent receives this content with its next prompt, still marked as untrusted."),
    reversible: c.reached_model ? ["arrow-back-up", t("A threat can still be declared later.")] : ["lock", t("Cannot be taken back: the agent then has the content. A threat can still be declared later.")],
    blocked: c.can_release ? null : t("Read the whole page first; then this key works.") });
  if (c.can_declare) actions.push({ id: "threat", icon: "shield-x", label: t("Declare a threat"), meaning: "rejected", button: t("Sign and declare threat"), danger: true,
    signs: t("that the content of case {id} is a threat", { id: c.case_id }),
    consequence: c.reached_model ? t("Records the case as a threat. The agent already received the content; that cannot be taken back.")
      : t("The content stays withheld from the agent, and the case is recorded as a threat."),
    reversible: c.reached_model ? ["lock", t("The agent already has the content; that cannot be taken back.")] : ["arrow-back-up", t("A signed hand-over can overrule it later.")] });
  const command = (a) => a.id === "release" ? `aqt quarantine release ${sq(c.case_id)}${c.state === "threat" ? " --overrule-threat" : ""} --reason "…"` : `aqt quarantine declare-threat ${sq(c.case_id)} --reason "…"`;
  const panel = actions.length ? decisionPanel({
    actions, signers: c.signers, bare, subject: { label: t("case {id}, content", { id: c.case_id }), hash: c.content_sha256,
      summary: [c.domain || c.tool || null, t("suspicion: {level}", { level: t(suspicionWord(c.score_ppm)) })].filter(Boolean).join(", ") },
    note: c.state === "threat" ? t("This case was declared a threat; releasing it overrules that decision.") : null, onDone, command,
    submit: (a, values) => post(`/api/quarantine/${encodeURIComponent(c.case_id)}/${a.id}`, { ...values, content_sha256: c.content_sha256, overrule_threat: c.state === "threat" }),
  }) : null;
  return {
    summary: inspSection(t("Quarantine case"), h("p", { class: "insp-title mono", text: c.case_id }), stWord(c.state), " ", h("span", { class: "muted small", text: `${t("band")} ${t(c.band)}` }),
      kv([[t("Source"), c.ref || c.domain || "–"], [t("Tool"), c.tool], [t("Session"), c.session || "–"], [t("Score"), `${num(c.score_ppm)} ppm`],
        [t("Detectors"), c.detectors.map((d) => `${d.id} ${d.version}: ${num(d.score_ppm)} ppm`).join("; ") || "–"],
        [t("Thresholds"), `${c.thresholds.version || "?"} ${c.thresholds.calibrated ? t("calibrated") : t("NOT calibrated (defaults)")}`],
        [t("Opened"), fmtTime(c.opened)], [t("Reached model"), c.reached_model ? t("yes") : t("no")], [t("Content"), hashButton(c.content_sha256)], [t("Record"), h("code", { text: c.opened_record })]]),
      c.domain ? h("p", { class: "small" }, link(t("Trust {domain} for later content…", { domain: c.domain }), `/log/held?tab=sources&trust=${encodeURIComponent(c.domain)}`)) : null),
    evidence: c.evidence.length ? inspSection(t("Detector findings"), h("ul", { class: "evidence-list" }, c.evidence.map((e) => h("li", {}, h("strong", { text: SPAN_WORDS[e.label] ? t(SPAN_WORDS[e.label]) : e.label }), ` (${DETECTOR_WORDS[e.detector] ? t(DETECTOR_WORDS[e.detector]) : e.detector}): ${detectorReason(e.reason)} `, h("code", { text: e.excerpt }))))) : null,
    content: inspSection(t("Content"), content),
    journal: c.journal_problems && c.journal_problems.length ? inspSection(t("Journal lines ignored for this case"),
      c.journal_problems.map((p) => h("p", { class: "small flag break", text: p }))) : null,
    history: c.decisions.length || c.refusals.length ? inspSection(t("History"),
      c.decisions.map((d) => h("p", { class: "small" }, `${fmtTime(d.time)} ${t(HISTORY_WORDS[d.action] || d.action || "–")} · ${d.display || ""} ${d.by} · ${t("signature")} `, stWord(d.status), d.honoured ? "" : ` (${t("not honoured")})`, d.note ? ` ${msgOf(d, "note")}` : "", h("br"), h("span", { class: "muted", text: `${t("Reason")}: ${d.reason}` }))),
      c.refusals.map((r) => h("p", { class: "small" }, stWord("fail", t("refused")), ` ${fmtTime(r.time)} ${t(ATTEMPT_WORDS[r.attempted] || r.attempted || "–")}${refusalWords(r.reason_code) ? ": " + refusalWords(r.reason_code) : ""} `,
        h("span", { class: "muted", text: `(${r.reason_code}${r.markers.length ? "; " + r.markers.join(", ") : ""})` })))) : null,
    decision: panel,
    commands: actions.map((a) => [`${a.label}:`, command(a)]),
  };
}
// How suspicious the detectors found a page, in a word (as the Needs-you entry says it).
function suspicionWord(ppm) { return ppm >= 800000 ? "high" : ppm >= 400000 ? "medium" : "low"; }
// A detector's span reason (records keep the English): the catalogue entry it matches.
function detectorReason(reason) { return msg("quarantine.detector.", null, reason); }
const ATTEMPT_WORDS = { release: "tried to release", "declare-threat": "tried to declare a threat", "trust-source": "tried to trust a source" };
const HISTORY_WORDS = { release: "released", declare: "declared a threat", "declare-threat": "declared a threat", trust: "trusted the source",
  revoke: "revoked trust" };
const DETECTOR_WORDS = { heuristics: "heuristics", onnx: "model" };
const SPAN_WORDS = { override: "override", addressed: "addresses the agent", framing: "framing", toolcall: "tool call", exfil: "sends data out",
  secret: "secret", encoded: "encoded", hidden: "hidden" };
function contentPager(c, open) {
  const w = c.content.windows[0];
  const page = c.content.page;
  return h("nav", { class: "pager", "aria-label": t("Pages") },
    h("button", { class: "btn small", type: "button", text: t("Previous page"), disabled: page === 0, onclick: () => open(page - 1) }),
    h("span", { class: "small muted", text: t("Page {page} of {pages}, characters {from}–{to} of {n}", { page: page + 1, pages: c.content.pages, from: num(w.from + 1), to: num(w.to), n: num(c.content.chars) }) }),
    h("button", { class: "btn small", type: "button", text: t("Next page"), disabled: page + 1 >= c.content.pages, onclick: () => open(page + 1) }));
}

// ---- Changes ------------------------------------------------------------------------------------------
function reasonText(r) { return (LANG === "de" && REASONS_DE[r.code]) || r.text; }
function gateChip(decision) {
  if (!decision) return stWord("neutral", t("not evaluated"));
  return decision === "GO" ? st("pass", "GO") : decision === "NO-GO" ? st("fail", "NO-GO") : st("warn", "MANUAL");
}
const APPROVAL_WORDS = { signed: "approved", unsigned: "not approved", stale: "approval stale", invalid: "approval invalid", unverified: "approval not verified" };
function approvalChip(a) {
  if (!a) return "–";
  return stWord(a.state, t(APPROVAL_WORDS[a.state] || a.state));
}
function reasonList(reasons) {
  return h("ul", { class: "evidence-list" }, reasons.map((r) => h("li", {}, reasonText(r), " ", h("code", { class: "muted", text: r.code }), r.item ? ` · ${t("check item")} ${r.item}` : "", r.detail ? ` · ${msgOf(r, "detail")}` : "")));
}
function receiptList(receipts) {
  return receipts.length ? receipts.map((r) => h("div", { class: "receipt small" }, h("strong", { text: r.item }), " ", stWord(r.state === "ok" ? "fresh" : r.state, r.state === "ok" ? t("fresh") : t(r.state)), " ", r.text || "",
    r.commands.map((c) => h("div", { class: "muted" }, h("code", { text: c.command }), ` · ${t(c.state || "")}${c.counts ? " · " + countsText(c.counts) : ""}`)))) : h("p", { class: "muted", text: t("No verification items.") });
}
// The parts of a gate, for the inspector, the case pages and the change page.
function gateParts(p, root, signers, { onDone, bare }) {
  const a = p.approval || {};
  const canApprove = a.record && a.sha256 && a.state !== "signed";
  return {
    gate: inspSection(t("Gate"), h("p", { class: "insp-title mono", text: p.plan_id }), gateChip(p.decision), kv([[t("File"), p.path], [t("Evaluated"), fmtTime(p.evaluated_at)], [t("Finish"), p.finish ? h("code", { text: p.finish }) : t("not finished")]])),
    reasons: p.error ? inspSection(t("Not evaluated"), h("p", { class: "small", text: p.error })) : inspSection(t("Reasons"), p.reasons.length ? reasonList(p.reasons) : h("p", { text: t("No reasons: the gate is GO.") })),
    receipts: inspSection(t("Receipts"), receiptList(p.receipts)),
    approval: inspSection(t("Approval"), kv([[t("State"), approvalChip(p.approval)], [t("Version"), a.record ? h("code", { text: a.record }) : "–"], [t("Hash"), hashButton(a.sha256, 16)], [t("Reviews"), (p.reviews || []).join(", ") || t("none fresh")]])),
    decision: canApprove ? decisionPanel({
      title: t("Approve this plan version"), onDone, bare,
      actions: [{ id: "approve", label: t("Approve this version"), icon: "check", meaning: "approved", button: t("Sign and approve plan"),
        signs: t("your approval of plan {plan}, version {record}", { plan: p.plan_id, record: a.record }),
        consequence: t("You sign this version of the plan. The agent works within its scope; a later change of its scope or checks makes the approval stale."),
        reversible: ["arrow-back-up", t("Becomes stale by itself when the plan's scope or checks change.")] },
      { id: "ask", label: t("Ask for changes"), icon: "copy", prompt: () => t("Before I approve the plan {plan} ({path}), please change the following: ", { plan: p.plan_id, path: p.path }),
        consequence: t("Copies a request for the agent to paste into its session; you add what to change."), reversible: ["arrow-back-up", t("Records nothing.")] }],
      signers, subject: { label: t("plan {plan}, version {record}", { plan: p.plan_id, record: a.record }), hash: a.sha256 },
      command: () => `aqt signoff sign --record ${sq(a.record)} --meaning approved --reason "…"`,
      submit: (x, values) => post("/api/changes/plans/approve", { ...values, root, plan_id: p.plan_id, record: a.record, sha256: a.sha256 }),
    }) : null,
    commands: canApprove ? [[t("Approve the plan in a terminal:"), `aqt signoff sign --record ${sq(a.record)} --meaning approved --reason "…"`]] : null,
  };
}
async function openAction(id, signers) {
  const a = await api(`/api/changes/actions/${encodeURIComponent(id)}`);
  const x = actionParts(a, signers || a.signers, {});
  setInspector(["prepared", "expired", "unknown"].includes(a.status) ? caseKeySection(`/case/action:${a.id}`) : null, x.summary, x.spec, x.decision);
}
// The parts of a prepared action, for the inspector and the case page.
function actionParts(a, signers, { onDone, bare }) {
  const open = a.spec_ok && ["prepared", "approved", "expired"].includes(a.status);
  const specText = JSON.stringify(a.spec, null, 2);
  return {
    summary: inspSection(t("Prepared action"), h("p", { class: "insp-title mono", text: a.id }), stWord(a.status), a.detail ? h("span", { class: "muted small", text: ` ${msgOf(a, "detail")}` }) : null,
      kv([[t("Version"), a.version], [t("Prepared by"), (a.preparer && a.preparer.id) || "–"], ["Hash", hashButton(a.action_sha256, 16)], [t("Updated"), fmtTime(a.updated_at)],
        [t("Approvals"), a.approvals.length ? a.approvals.map((x) => `${x.signer} (${x.role})`).join(", ") : t("none")]])),
    spec: inspSection(t("What will run (text)"),
      a.spec_ok ? null : h("p", { class: "flag", role: "alert", text: `${t("Not decidable here:")} ${msgOf(a, "spec_error")}` }),
      vis(specText) !== specText ? h("p", { class: "flag", text: t("The specification contains hidden characters, shown as <U+XXXX>. Check exactly what will run.") }) : null,
      textBlock("json", t("What will run (text)"), specText)),
    decision: open ? decisionPanel({ bare,
      actions: [{ id: "approve", label: t("Approve"), icon: "check", meaning: "approved", button: t("Sign and approve"),
        signs: t("your approval of action {id}, version {version}", { id: a.id, version: a.version }),
        consequence: t("Counts as an approval of this exact version (its hash); with enough approvals it may run once. A changed version needs a new approval."),
        reversible: ["lock", t("Counts for this version only; it cannot be withdrawn here.")] },
      { id: "reject", label: t("Reject"), icon: "x", meaning: "rejected", button: t("Sign and reject"), danger: true,
        signs: t("your rejection of action {id}, version {version}", { id: a.id, version: a.version }),
        consequence: t("This version will not run. The agent has to prepare a new version."),
        reversible: ["lock", t("Final for this version; the agent can prepare a new one.")] }],
      signers, subject: { label: t("action {id} v{version}", { id: a.id, version: a.version }), hash: a.action_sha256 }, onDone,
      command: (choice) => `aqt signoff ${choice.id} ${sq(a.id)} --hash ${sq(a.action_sha256)} --reason "…"`,
      submit: (choice, values) => post(`/api/changes/actions/${encodeURIComponent(a.id)}/${choice.id}`, { ...values, expected_hash: a.action_sha256 }),
    }) : null,
    commands: open ? [[t("Approve:"), `aqt signoff approve ${sq(a.id)} --hash ${sq(a.action_sha256)} --reason "…"`], [t("Reject:"), `aqt signoff reject ${sq(a.id)} --hash ${sq(a.action_sha256)} --reason "…"`]] : [],
  };
}


// ---- CAPA --------------------------------------------------------------------------------------------
const CAPA_NOTE = "AQT records this decision under your signer ID once your passphrase has unlocked your key; the record itself carries no signature, as on the command line.";
// A candidate's title (stored English): the catalogue entry of its rule that it matches.
function candidateTitle(x) { return msg(`capa.candidate.${String(x.rule || "").replace(/-/g, "_")}`, null, x.title); }
// The parts of a CAPA candidate, for the inspector and the case page.
function candidateParts(x, signers, { onDone, bare }) {
  return {
    summary: inspSection(t("Candidate"), h("p", { class: "insp-title", text: candidateTitle(x) }),
      kv([["ID", h("code", { text: x.candidate_id })], [t("Rule"), x.rule], [t("Source"), `${x.source_type}: ${x.source_ref}`], [t("Severity"), x.severity ? t(x.severity) : "–"], [t("Session"), x.session || "–"], [t("Time"), fmtTime(x.time)]])),
    decision: decisionPanel({ bare,
      actions: [{ id: "accept", label: t("Accept as deviation"), icon: "alert-triangle", meaning: "accepted", button: t("Accept as deviation"), unsigned: true,
        consequence: t("Opens a deviation that needs an investigation and, where needed, a corrective action."),
        reversible: ["lock", t("The deviation stays on record; it closes after its investigation.")] },
      { id: "dismiss", label: t("Dismiss"), icon: "x", meaning: "dismissed", button: t("Dismiss candidate"), danger: true, unsigned: true,
        consequence: t("Closes the candidate with your reason; no deviation is opened."),
        reversible: ["lock", t("The candidate stays closed; a new finding opens a new one.")] }],
      signers, subject: { label: t("candidate {id}", { id: x.candidate_id }) }, note: t(CAPA_NOTE), onDone,
      command: (a) => `aqt capa candidate ${a.id} ${sq(x.candidate_id)} --reason "…"`,
      submit: (a, values) => post(`/api/capa/candidates/${encodeURIComponent(x.candidate_id)}/${a.id}`, values),
    }),
    commands: [[t("Accept as deviation:"), `aqt capa candidate accept ${sq(x.candidate_id)} --reason "…"`], [t("Dismiss:"), `aqt capa candidate dismiss ${sq(x.candidate_id)} --reason "…"`]],
  };
}
// A deviation in the Records list: what it is and where it stands; its page holds the next step.
async function openDeviation(devId) {
  const d = await api(`/api/capa/${encodeURIComponent(devId)}`);
  const dev = d.deviation;
  const current = (d.steps || []).find((s) => s.current);
  setInspector(
    inspSection(t("Deviation"), h("p", { class: "insp-title", text: `${dev.dev_id} ${dev.title}` }), stWord(dev.state === "closed" ? "closed" : "open", t(dev.state)),
      kv([[t("Severity"), t(dev.severity)], [t("Category"), rootWord(dev.category)], [t("Opened"), fmtTime(dev.opened_at)], [t("Due"), dev.due ? fmtTime(dev.due) : "–"],
        current ? [t("Now"), `${devStepLabel(current.id)}: ${t(STEP_STATES[current.state])}`] : null])),
    inspSection(null, wideKey(t("Open the deviation"), "chevron-right", () => { closeSheet(); go(deviationPath(dev.dev_id)); })),
    d.investigation ? inspSection(t("Investigation"), kv([[t("Root cause"), d.investigation.root_cause || "–"], [t("Category"), rootWord(d.investigation.root_category)],
      [t("Why chain"), (d.investigation.whys || []).join(" → ") || "–"], [t("Factors"), (d.investigation.factors || []).map((f) => `${factorWord(f.category)}: ${f.text}`).join("; ") || "–"]])) : null,
    inspSection(t("Timeline"), d.timeline.map((x) => h("p", { class: "small" }, h("span", { class: "mono", text: fmtTime(x.time) }), ` ${x.type} ${x.action} · ${x.actor}`, x.reason ? h("span", { class: "muted", text: ` · ${x.reason}` }) : null))),
  );
}

// ---- Log › Deviations › one deviation: Investigation · Action · Approval · Effect · Closed, the evidence of the event
// (AQT's own records), and one next-step block. The investigation is recorded here as with aqt capa investigate.
const DEVIATION_PAGE = /^\/log\/deviations\/(?!\.\.?$)[A-Za-z0-9._-]{1,64}$/;
const DEV_PART = /^(?!\.\.?$)[A-Za-z0-9._-]{1,64}$/;
function deviationPath(id) { return DEV_PART.test(String(id)) ? `/log/deviations/${encodeURIComponent(id)}` : "/log/deviations"; }
const DEV_STEP_LABELS = { investigation: "Investigation", action: "Action", approval: "Approval", effect: "Effect", closed: "Closed" };
function devStepLabel(id) { return t(DEV_STEP_LABELS[id] || id); }
// The core's categories in words; the list itself always comes from the core (an unknown one shows as it is).
const ROOT_WORDS = { instructions: "Agent instructions", "missing-context": "Missing context", tool: "Tool", model: "Model", "task-specification": "Task specification",
  environment: "Environment", security: "Security", unclassified: "Unclassified" };
const FACTOR_WORDS = { method: "Method", machine: "Machine", material: "Material", measurement: "Measurement", people: "People", environment: "Surroundings" };
const KIND_WORDS = { corrective: "Corrective", preventive: "Preventive" };
function kindWord(k) { return k ? (KIND_WORDS[k] ? t(KIND_WORDS[k]) : k) : "–"; }
// A step's name on the meter, with soft hyphens where a long word may break in a narrow window (our own words, so
// the text node is made here and not through vis(), which would show the soft hyphen as <U+00AD>).
const BREAKS = { Investigation: "Investi|gation", Untersuchung: "Unter|suchung", Genehmigung: "Geneh|migung", Wirksamkeit: "Wirksam|keit",
  Abgeschlossen: "Abge|schlossen", "Maßnahme": "Maß|nahme" };
function devStepName(id) { const word = devStepLabel(id); return document.createTextNode((BREAKS[word] || word).replace(/\|/g, "\u00AD")); }
function rootWord(c) { return c ? (ROOT_WORDS[c] ? t(ROOT_WORDS[c]) : c) : "–"; }
function factorWord(c) { return c ? (FACTOR_WORDS[c] ? t(FACTOR_WORDS[c]) : c) : "–"; }
function liveActions(d) { return (d.actions || []).filter((a) => a.state !== "cancelled"); }
function overdueNow(dev) { return dev.state === "open" && dev.due && new Date(dev.due).getTime() < Date.now(); }

// What AQT itself recorded about the event: the rule and record that raised it, the session, the time. The person checks
// the agent's account against these.
function eventPart(d) {
  const e = d.event || {};
  const dev = d.deviation;
  const what = e.rule ? candidateTitle({ rule: e.rule, title: e.title || dev.title }) : dev.title;
  const known = e.session && SESSION_ID.test(e.session) && (S.sessions || []).some((x) => x.id === e.session);
  return h("section", { class: "step-part", id: "dev-event" },
    h("h3", { class: "screen-legend" }, h("span", { text: t("What AQT recorded") })),
    readings([[t("What"), what], e.rule ? [t("Rule"), e.rule, "mono"] : null,
      e.source_record ? [t("Source record"), `${e.source_type ? `${e.source_type}: ` : ""}${e.source_record}`, "mono"] : null,
      [t("Session"), !e.session ? t("none recorded") : known ? link(e.session, sessionPath(e.session)) : h("span", { class: "mono", text: e.session })],
      [t("Time"), fmtTime(e.time)],
      [t("Opened"), h("span", {}, fmtTime(dev.opened_at), " · ", h("span", { class: "mono", text: e.opened_by || dev.opened_by || "–" }))],
      [t("Severity"), t(dev.severity)], [t("Category"), rootWord(dev.category)],
      dev.state !== "closed" ? [t("Investigation due"), overdueNow(dev) ? h("span", { class: "hot", text: `${fmtTime(dev.due)} · ${t("overdue")}` }) : fmtTime(dev.due)] : null]),
    h("p", { class: "screen-note", text: t("Check the agent's account against AQT's own records of the event.") }));
}
function recordedInvestigation(inv) {
  return h("section", { class: "step-part", id: "dev-investigation" },
    h("h3", { class: "screen-legend" }, h("span", { class: "led finished", "aria-hidden": "true" }), h("span", { text: t("Investigation") })),
    readings([[t("Why chain"), h("ol", { class: "screen-list whys" }, (inv.whys || []).map((w) => h("li", { text: w })))],
      [t("Root cause"), inv.root_cause || "–"], [t("Category"), rootWord(inv.root_category)],
      (inv.factors || []).length ? [t("Factors"), h("ul", { class: "screen-list" }, inv.factors.map((f) => h("li", { text: `${factorWord(f.category)}: ${f.text}` })))] : null,
      inv.impact ? [t("Impact"), inv.impact] : null]));
}
// An action's approval in words (aqt-capa's status codes).
const APPROVAL_STATUS = { "not-implemented": "not implemented yet", "awaiting-approval": "waits for approval", "recorded-unsigned": "approved (recorded, unsigned)",
  "signed-verified": "approved (signature verified)", "signed-unverified": "signed, not verified", "signature-not-valid": "signature not valid" };
// The file's content now against what was planned or recorded: what "I did it myself" would record.
function contentWord(a) {
  if (!a.current_sha256) return t("the file is missing");
  if (a.after_sha256) return a.current_sha256 === a.after_sha256 ? t("as recorded") : t("changed since it was recorded");
  return a.current_sha256 === a.before_sha256 ? t("unchanged since the plan") : t("changed since the plan");
}
function actionsPart(d) {
  const acts = d.actions || [];
  if (!acts.length) return null;
  return h("section", { class: "step-part", id: "dev-actions" },
    h("h3", { class: "screen-legend" }, h("span", { text: t("Corrective actions") })),
    acts.map((a) => readings([[t("Action"), `${a.action_id} · ${kindWord(a.kind)}`, "mono"], [t("What"), a.description], [t("File"), a.path, "mono"],
      [t("State"), stWord(a.state, t(a.state))],
      a.state !== "cancelled" ? [t("Content now"), h("span", {}, h("span", { class: "mono", text: short(a.current_sha256, 16) }), ` · ${contentWord(a)}`)] : null,
      a.implementer ? [t("Implemented by"), a.implementer, "mono"] : null,
      [t("Approval"), t(APPROVAL_STATUS[(a.approval && a.approval.status) || ""] || (a.approval && a.approval.status) || "none")],
      a.effect ? [t("Effect"), h("span", {}, stWord(a.effect.result, t(a.effect.result)), " ", msgList(a.effect.reasons, a.effect.reason_codes).join("; "))] : null])));
}

// Requests for the agent (Copy for the agent): plain text to paste; the investigation is recorded by the person.
function investigationPrompt(d) {
  const dev = d.deviation;
  const c = d.choices;
  const e = d.event || {};
  return t("Please help me investigate deviation {dev} ({title}). AQT's record of the event: {record}. Answer in plain text only, for me to check and enter myself: what happened; the why chain ({min} to {max} whys, one per line, each answering the one before); the root cause in one sentence; its category (one of: {categories}); and what contributed, each as category: text (the categories: {factors}). Run no aqt capa command and record nothing; I record the investigation myself.",
    { dev: dev.dev_id, title: dev.title, record: e.source_record || "–", min: c.whys.min, max: c.whys.max, categories: c.root_categories.join(", "), factors: c.factor_categories.join(", ") });
}
function actionPrompt(d, further) {
  const dev = d.deviation;
  const inv = d.investigation || {};
  return t(further ? "The corrective action for deviation {dev} ({title}) was not effective. Please propose a further one for the root cause \"{cause}\": plan it with aqt capa action plan {dev} --kind corrective --target <file> --description \"…\", change that agent control file (for example AGENTS.md), then record the change with aqt capa action implement <action>. A person approves it in AQT."
    : "Please propose a corrective action for deviation {dev} ({title}), root cause \"{cause}\": plan it with aqt capa action plan {dev} --kind corrective --target <file> --description \"…\", change that agent control file (for example AGENTS.md), then record the change with aqt capa action implement <action>. A person approves it in AQT.",
  { dev: dev.dev_id, title: dev.title, cause: inv.root_cause || "–" });
}
function implementPrompt(a) {
  return t("Please make the corrective action {action}: {what}, in {path}. Then record the change with aqt capa action implement {action}. A person approves it in AQT.",
    { action: a.action_id, what: a.description, path: a.path });
}

// The text a person typed into the form, per deviation, until it is recorded or discarded: it survives a new rendering
// of the page, the periodic look at the queue and a hidden window. It stays in this page's memory only, as the
// passphrase does; nothing is written to the browser's storage.
const DRAFTS = new Map();
function draftOf(id) { return DRAFTS.get(id) || null; }
function keepDraft(id, draft) { DRAFTS.set(id, draft); }
function dropDraft(id) { DRAFTS.delete(id); }
const whyLines = (text) => String(text || "").split(/\r?\n/).map((x) => x.trim()).filter(Boolean);

// The investigation's fields are the command's flags, all empty at first: the why chain (one per line), the root cause,
// its category and the contributing factors from the core's lists, the impact and evidence records. Enter adds a line in
// the why box and does nothing in a one-line field. "Review and record" opens the pad.
let formCount = 0;
// The pieces of a form in block 4: labelled fields with a hint and a message for an error at the field (also aqt-capa's own),
// one-line fields where Enter decides nothing, and lists with nothing chosen in advance.
function formKit(n, prefix) {
  const errors = {};
  const field = (key, label, control, hint, optional) => {
    const message = h("p", { class: "field-message", id: `${prefix}-${key}-msg-${n}`, "aria-live": "polite" });
    errors[key] = { control, message };
    control.setAttribute("aria-describedby", `${prefix}-${key}-hint-${n} ${prefix}-${key}-msg-${n}`);
    return h("div", { class: "field" }, h("label", { class: "legend", for: control.id, text: optional ? t("{field} (optional)", { field: label }) : label }), control,
      h("span", { class: "hint", id: `${prefix}-${key}-hint-${n}`, text: hint }), message);
  };
  const oneLine = (key, value, attrs) => {
    const el = h("input", { id: `${prefix}-${key}-${n}`, class: "well", type: "text", autocomplete: "off", maxlength: "2000", ...(attrs || {}) });
    el.value = value ?? "";
    el.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });     // Enter decides nothing
    return el;
  };
  const choice = (key, list, words, value, empty) => {
    const el = h("select", { id: key, class: "well" }, h("option", { value: "", text: empty }), list.map((x) => h("option", { value: x, text: words(x) })));
    el.value = list.includes(value) ? value : "";
    return el;
  };
  const setError = (key, text) => {
    const target = errors[key];
    if (!target) return false;
    put(clear(target.message), text);
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(target.control.tagName)) {     // a list carries no invalid state; its message says what
      target.control.classList.add("invalid");
      target.control.setAttribute("aria-invalid", "true");
    }
    return true;
  };
  const clearErrors = () => Object.values(errors).forEach(({ control, message }) => { clear(message); control.classList.remove("invalid"); control.removeAttribute("aria-invalid"); });
  return { errors, field, oneLine, choice, setError, clearErrors };
}
const staleBanner = (stale) => h("div", { "aria-live": "polite" }, stale ? h("p", { class: "result stale", role: "status",
  text: `${t("This changed while you were reading.")} ${t("Your text is kept; look at the deviation again, then record.")}` }) : null);
// The investigation's fields are the command's flags, all empty at first: the why chain (one per line), the root cause,
// its category and the contributing factors from the core's lists, the impact and evidence records. Enter adds a line in
// the why box and does nothing in a one-line field. "Review and record" opens the pad.
function investigationForm(d, { onDone, onStale, stale }) {
  const dev = d.deviation;
  const id = dev.dev_id;
  const c = d.choices;
  const n = ++formCount;
  const draft = draftOf(id) || {};
  const { errors, field, oneLine, choice, setError, clearErrors } = formKit(n, "inv");
  const whys = h("textarea", { id: `inv-whys-${n}`, class: "well", rows: "5", maxlength: "10000", spellcheck: "true" });
  whys.value = draft.whys || "";
  const cause = oneLine("root_cause", draft.root_cause);
  const category = choice(`inv-root_category-${n}`, c.root_categories, rootWord, draft.root_category, t("Choose a category"));
  const impact = oneLine("impact", draft.impact);
  const evidence = oneLine("evidence", draft.evidence);
  const rows = h("ul", { class: "factor-rows", id: `inv-factors-${n}` });
  const factorsBox = h("div", { class: "factors" }, rows);
  let rowCount = 0;
  const addRow = (value, focus) => {
    const k = ++rowCount;
    const cat = choice(`inv-factor-cat-${n}-${k}`, c.factor_categories, factorWord, value && value.category, t("Choose…"));
    const text = oneLine(`factor-text-${k}`, value && value.text);
    cat.setAttribute("aria-label", t("Factor {n}: category", { n: k }));
    text.setAttribute("aria-label", t("Factor {n}: what contributed", { n: k }));
    const remove = h("button", { class: "tbtn", type: "button", "aria-label": t("Remove factor {n}", { n: k }) }, icon("x", "s"), h("span", { text: t("Remove") }));
    const row = h("li", { class: "factor-row" }, cat, text, remove);
    remove.addEventListener("click", () => { row.remove(); save(); addKey.focus(); });
    put(rows, row);
    if (focus) cat.focus();
  };
  const addKey = h("button", { class: "tbtn", type: "button", text: t("Add a factor") });
  addKey.addEventListener("click", () => { addRow(null, true); save(); });
  (draft.factors || []).forEach((x) => addRow(x, false));
  const factorValues = () => [...rows.querySelectorAll("li.factor-row")].map((row) => ({ category: row.querySelector("select").value, text: row.querySelector("input").value }));
  const read = () => ({ open: true, whys: whys.value, root_cause: cause.value, root_category: category.value, factors: factorValues(), impact: impact.value, evidence: evidence.value });
  const save = () => keepDraft(id, read());
  const banner = staleBanner(stale);
  const review = h("button", { class: "key wide", type: "button" }, icon("list-check"), h("span", { class: "key-words", text: t("Review and record") }));
  const discard = h("button", { class: "tbtn", type: "button", text: t("Discard my text") });
  const node = h("div", { class: "inv-form", id: `inv-form-${n}`, hidden: !draft.open && !stale },
    banner,
    field("whys", t("Why chain"), whys, t("One why per line, each answering the one before; {min} to {max}. Several lines can be pasted at once.", { min: c.whys.min, max: c.whys.max })),
    field("root_cause", t("Root cause"), cause, t("One sentence.")),
    field("root_category", t("Category of the root cause"), category, t("From AQT's list of causes.")),
    h("div", { class: "field" }, h("p", { class: "legend", id: `inv-factors-label-${n}`, text: t("{field} (optional)", { field: t("Contributing factors") }) }),
      factorsBox, h("span", { class: "hint", id: `inv-factors-hint-${n}`, text: t("Each with its category and what it was.") }),
      (() => { const m = h("p", { class: "field-message", id: `inv-factors-msg-${n}`, "aria-live": "polite" }); errors.factors = { control: rows, message: m }; return m; })(), addKey),
    field("impact", t("Impact"), impact, t("What the deviation affected."), true),
    field("evidence", t("Evidence records"), evidence, t("IDs of records in the audit trail, separated by spaces."), true),
    h("div", { class: "form-keys" }, review, discard));
  rows.setAttribute("aria-labelledby", `inv-factors-label-${n}`);
  node.addEventListener("input", () => { save(); });
  node.addEventListener("change", () => { save(); });
  discard.addEventListener("click", () => {
    dropDraft(id);
    whys.value = ""; cause.value = ""; category.value = ""; impact.value = ""; evidence.value = "";
    clear(rows); clearErrors(); clear(banner);
    node.hidden = true;
    form.onHide();
    toast(t("Your text was discarded; nothing was recorded."));
  });
  review.addEventListener("click", async () => {
    clearErrors();
    const value = read();
    const list = whyLines(value.whys);
    const factors = value.factors.filter((x) => x.category || x.text.trim());
    let first = null;
    const fail = (key, text) => { if (setError(key, text) && !first) first = key; };
    if (list.length < c.whys.min || list.length > c.whys.max) fail("whys", t("Give {min} to {max} whys, one per line.", { min: c.whys.min, max: c.whys.max }));
    if (!value.root_cause.trim()) fail("root_cause", t("Write the root cause in one sentence."));
    if (!value.root_category) fail("root_category", t("Choose the category of the root cause."));
    if (factors.some((x) => !x.category || !x.text.trim())) fail("factors", t("Give each factor a category and a text, or remove it."));
    if (first) { (first === "factors" ? rows.querySelector("select, input") || addKey : errors[first].control).focus(); return; }
    review.disabled = true;
    let handled = false;
    const answer = await signSheet({ action: {
      id: "investigate", label: t("Record the investigation"), legend: t("You record"), unsigned: true, reason: "optional", record: "capa.investigation",
      signs: t("the investigation of {dev}", { dev: id }), button: t("RECORD THE INVESTIGATION"),
      facts: [[t("Root cause"), value.root_cause.trim()], [t("Category"), rootWord(value.root_category)],
        [t("Counted"), `${tn(list.length, "1 why", "{n} whys")} · ${tn(factors.length, "1 factor", "{n} factors")}`]],
      onStale: () => { handled = true; save(); onStale(); },
      onField: (key, said) => {           // aqt-capa's own error, at its field (else above the form)
        handled = true;
        if (!setError(key, said)) { put(clear(banner), h("p", { class: "result refused", role: "status", text: said })); review.focus(); return; }
        (key === "factors" ? rows.querySelector("select, input") || addKey : errors[key].control).focus();
      },
    }, subject: { label: t("deviation {id}", { id }), summary: dev.title }, signers: d.signers, note: t(CAPA_NOTE),
    submit: (a, values) => post(`/api/capa/${encodeURIComponent(id)}/investigate`, { ...values, version: d.version, whys: list,
      factors: factors.map((x) => ({ category: x.category, text: x.text.trim() })), root_cause: value.root_cause.trim(), root_category: value.root_category,
      impact: value.impact.trim(), evidence: value.evidence.split(/[\s,]+/).filter(Boolean) }) });
    if (review.isConnected) review.disabled = false;
    if (!answer) { if (!handled && review.isConnected) review.focus(); return; }
    dropDraft(id);
    onDone(answer.data, { label: t("Record the investigation"), consequence: t("The investigation is on record; the next step is a corrective action, or closing a noncritical deviation without one.") });
  });
  const form = {
    node, onHide: () => {},
    show() { node.hidden = false; if (!draftOf(id)) save(); whys.focus(); },
  };
  return form;
}
// A key that opens a form in block 4 (its consequence and whether it can be undone beside it), other options after it,
// then the form. Read-only and without a signer the existing sentences stand in.
function formOptions(d, { form, label, iconName, consequence, reversible, others }) {
  if (!S.mode || !S.mode.decisions) return readOnlyNotice(S.mode, t("Open AQT yourself to decide."));
  if (!d.signers || !d.signers.length) return h("div", { class: "off" }, t("No signing identity is set up yet."), " ", link(t("Set up your identity"), "/welcome"));
  const open = h("button", { class: "key wide", type: "button", "aria-expanded": String(!form.node.hidden), "aria-controls": form.node.id },
    icon(iconName), h("span", { class: "key-words", text: label }));
  open.addEventListener("click", () => { form.show(); open.setAttribute("aria-expanded", "true"); });
  form.onHide = () => { open.setAttribute("aria-expanded", "false"); open.focus(); };
  return h("div", { class: "investigation" },
    h("div", { class: "module" },
      h("div", { class: "option" }, open, h("p", { class: "conseq", text: consequence }), h("p", { class: "rev" }, icon("lock", "s"), h("span", { text: reversible }))),
      (others || []).filter(Boolean).map(([key, words, rev]) => h("div", { class: "option" }, key, h("p", { class: "conseq", text: words }),
        rev ? h("p", { class: "rev" }, icon(rev[0], "s"), h("span", { text: rev[1] })) : null))),
    form.node);
}
// "Copy for the agent" as an option beside a form: the request, and that it records nothing.
function copyOption(prompt, words) {
  return [agentRow(prompt)[0], words, ["arrow-back-up", t("Records nothing.")]];
}
// Block 4 while the investigation waits: "Record the investigation" opens the form, "Copy for the agent" asks for a
// draft in plain text.
function investigationOptions(d, { onDone, onStale, stale }) {
  return formOptions(d, { form: investigationForm(d, { onDone, onStale, stale }), label: t("Record the investigation"), iconName: "pencil",
    consequence: t("Opens the form: the why chain, the root cause and its category, what contributed. You record it with your passphrase."),
    reversible: t("Stays on record; a later revision is a new record beside it."),
    others: [copyOption(investigationPrompt(d), t("Copies a request for a draft in plain text. You check it against the evidence and type or paste it into the form."))] });
}
// Close the deviation: without a corrective action (a noncritical one, the justification as the reason), or on an
// effective action. Bound to the version shown, as on the command line.
function closePanel(d, { noAction, onDone, onStale }) {
  const dev = d.deviation;
  return decisionPanel({ bare: true, signers: d.signers, onDone,
    actions: [{ id: "close", label: noAction ? t("Close without a corrective action") : t("Close the deviation"), icon: "check", meaning: "closed", unsigned: true, onStale,
      button: t("Close deviation"),
      consequence: noAction ? t("Closes the deviation with your reason as the justification; no corrective action is planned.")
        : t("Closes the deviation on the effective corrective action. AQT checks the effect again before it records the closure."),
      reversible: ["lock", t("Final: a recurrence opens a new deviation.")] }],
    subject: { label: t("deviation {id} as of record {record}", { id: dev.dev_id, record: d.version || "–" }) }, note: t(CAPA_NOTE),
    submit: (x, values) => post(`/api/capa/${encodeURIComponent(dev.dev_id)}/close`, { ...values, version: d.version, no_action: !!noAction }) });
}
function approvalPanel(d, a, { onDone }) {
  return decisionPanel({ bare: true, onDone,
    actions: [{ id: "approve", label: t("Approve corrective action {id}", { id: a.action_id }), icon: "signature", meaning: "approved", button: t("Sign and approve action"),
      consequence: t("Signs the implementation record (aqt-signoff, meaning approved). The effectiveness check starts with this approval."),
      reversible: ["lock", t("Stays on record; a later change of the file needs a new implementation record.")] }],
    signers: d.signers.filter((s) => s.id !== a.implementer),
    noSigners: t("Only the person who implemented the action is registered; approval needs another person."),
    subject: { label: t("implementation of {id} ({path})", { id: a.action_id, path: a.path }), hash: a.implemented_hash },
    submit: (x, values) => post(`/api/capa/actions/${encodeURIComponent(a.action_id)}/approve`, { ...values, expected_hash: a.implemented_hash }) });
}
// The plan of a corrective (or preventive) action: the kind from the core's list, the target file (typed, or chosen in the
// desktop app's file dialog), what changes, and the effectiveness window (empty: the core's default). Kept per deviation
// in the page's memory until recorded or discarded, as the investigation is.
function planForm(d, { onDone, onStale, stale }) {
  const dev = d.deviation;
  const id = dev.dev_id;
  const key = `${id}:plan`;
  const c = d.choices;
  const n = ++formCount;
  const draft = draftOf(key) || {};
  const { errors, field, oneLine, choice, setError, clearErrors } = formKit(n, "plan");
  const kind = choice(`plan-kind-${n}`, c.kinds, kindWord, draft.kind, t("Choose a kind"));
  const target = oneLine("target", draft.target, { spellcheck: "false" });
  const what = h("textarea", { id: `plan-description-${n}`, class: "well", rows: "3", maxlength: "4000" });
  what.value = draft.description || "";
  const sessions = oneLine("window_sessions", draft.window_sessions, { inputmode: "numeric" });
  const days = oneLine("window_days", draft.window_days, { inputmode: "numeric" });
  const choose = APP ? h("button", { class: "tbtn", type: "button", text: t("Choose…"), "aria-describedby": `plan-target-hint-${n}` }) : null;
  const banner = staleBanner(stale);
  if (choose) choose.addEventListener("click", async () => {
    let picked = null;
    try { picked = await APP.invoke("pick_file", { start: d.project_root || null }); } catch (error) { setError("target", String(error.message || error)); return; }
    if (picked) { target.value = picked; save(); target.focus(); }
  });
  const window = c.window || {};
  const fallback = [window.sessions ? tn(window.sessions, "1 agent session", "{n} agent sessions") : null, window.days ? tn(window.days, "1 day", "{n} days") : null].filter(Boolean).join(" · ");
  const review = h("button", { class: "key wide", type: "button" }, icon("list-check"), h("span", { class: "key-words", text: t("Review and record") }));
  const discard = h("button", { class: "tbtn", type: "button", text: t("Discard my text") });
  // the window: two numbers in one field, each named by its unit
  const windowMessage = h("p", { class: "field-message", id: `plan-window-msg-${n}`, "aria-live": "polite" });
  errors.window_sessions = { control: sessions, message: windowMessage };
  errors.window_days = { control: days, message: windowMessage };
  for (const el of [sessions, days]) el.setAttribute("aria-describedby", `plan-window-hint-${n} plan-window-msg-${n}`);
  const windowField = h("div", { class: "field" }, h("p", { class: "legend", id: `plan-window-label-${n}`, text: t("{field} (optional)", { field: t("Effectiveness window") }) }),
    h("div", { class: "window-pair", role: "group", "aria-labelledby": `plan-window-label-${n}` },
      h("label", { class: "pair" }, sessions, h("span", { class: "unit", text: t("agent sessions") })),
      h("label", { class: "pair" }, days, h("span", { class: "unit", text: t("days") }))),
    h("span", { class: "hint", id: `plan-window-hint-${n}`, text: t("Without a recurrence for this many agent sessions and days. Empty: {window}.", { window: fallback }) }),
    windowMessage);
  const node = h("div", { class: "inv-form", id: `plan-form-${n}`, hidden: !draft.open && !stale },
    banner,
    field("kind", t("Kind of action"), kind, t("Corrective removes the cause of this deviation; preventive keeps a similar one from happening.")),
    field("target", t("Target file"), target, t("The agent control file to change, inside the project folder (see Details), for example AGENTS.md.")),
    choose ? h("div", { class: "field-key" }, choose) : null,
    field("description", t("What changes"), what, t("One or two sentences: what the file will say.")),
    windowField,
    h("div", { class: "form-keys" }, review, discard));
  const read = () => ({ open: true, kind: kind.value, target: target.value, description: what.value, window_sessions: sessions.value, window_days: days.value });
  const save = () => keepDraft(key, read());
  node.addEventListener("input", save);
  node.addEventListener("change", save);
  discard.addEventListener("click", () => {
    dropDraft(key);
    kind.value = ""; target.value = ""; what.value = ""; sessions.value = ""; days.value = "";
    clearErrors(); clear(banner);
    node.hidden = true;
    form.onHide();
    toast(t("Your text was discarded; nothing was recorded."));
  });
  const count = (text) => (String(text).trim() === "" ? null : /^\d+$/.test(String(text).trim()) ? Number(String(text).trim()) : NaN);
  review.addEventListener("click", async () => {
    clearErrors();
    const value = read();
    const win = { sessions: count(value.window_sessions), days: count(value.window_days) };
    let first = null;
    const fail = (k, text) => { if (setError(k, text) && !first) first = k; };
    if (!value.kind) fail("kind", t("Choose the kind of action."));
    if (!value.target.trim()) fail("target", t("Name the file to change."));
    if (!value.description.trim()) fail("description", t("Say in a sentence what changes."));
    if (Number.isNaN(win.sessions) || Number.isNaN(win.days)) fail("window_sessions", t("Give whole numbers, or leave them empty."));
    if (first) { errors[first].control.focus(); return; }
    const chosen = [win.sessions ? tn(win.sessions, "1 agent session", "{n} agent sessions") : null, win.days ? tn(win.days, "1 day", "{n} days") : null].filter(Boolean).join(" · ") || fallback;
    review.disabled = true;
    let handled = false;
    const answer = await signSheet({ action: {
      id: "plan", label: t("Record the plan"), legend: t("You record"), unsigned: true, reason: "none", record: "capa.action",
      signs: value.kind === "preventive" ? t("the plan of a preventive action for {dev}", { dev: id }) : t("the plan of a corrective action for {dev}", { dev: id }),
      button: t("RECORD THE PLAN"),
      facts: [[t("Kind"), kindWord(value.kind)], [t("File"), value.target.trim(), "mono"], [t("What changes"), value.description.trim()],
        [t("Effective after"), t("{window} without a recurrence", { window: chosen })]],
      onStale: () => { handled = true; save(); onStale(); },
      onField: (k, said) => {
        handled = true;
        if (!setError(k, said)) { put(clear(banner), h("p", { class: "result refused", role: "status", text: said })); review.focus(); return; }
        errors[k].control.focus();
      },
    }, subject: { label: t("deviation {id}", { id }), summary: dev.title }, signers: d.signers, note: t(CAPA_NOTE),
    submit: (a, values) => post(`/api/capa/${encodeURIComponent(id)}/actions`, { ...values, version: d.version, kind: value.kind,
      target: value.target.trim(), description: value.description.trim(), window_sessions: win.sessions, window_days: win.days }) });
    if (review.isConnected) review.disabled = false;
    if (!answer) { if (!handled && review.isConnected) review.focus(); return; }
    dropDraft(key);
    onDone(answer.data, { label: t("Record the plan"), consequence: t("The plan is on record. The change is made next, by the agent or by you, and recorded with its content.") });
  });
  const form = { node, onHide: () => {}, show() { node.hidden = false; if (!draftOf(key)) save(); kind.focus(); } };
  return form;
}
function planOptions(d, { onDone, onStale, stale, further }) {
  return formOptions(d, { form: planForm(d, { onDone, onStale, stale }), iconName: "pencil",
    label: further ? t("Plan a further action") : t("Plan a corrective action"),
    consequence: t("Opens the form: the kind, the file to change, what changes and how long AQT watches for a recurrence. You record the plan with your passphrase."),
    reversible: t("Stays on record; an action that is not needed is cancelled with a reason."),
    others: [copyOption(actionPrompt(d, further), t("Copies a request for the agent to propose, plan and make the change with its own commands. A person approves it after."))] });
}
function reimplementPrompt(a) {
  return t("The file {path} of corrective action {action} changed after its implementation was recorded. Please check that the change is intended, then record it again with aqt capa action implement {action}. A person approves it in AQT.",
    { path: a.path, action: a.action_id });
}
// A planned action (or one whose file changed after its implementation): the agent makes the change and records it, or a
// person who made it records it ("I did it myself", bound to the content the core computes now), or cancels it.
function actionOptions(d, a, { onDone, onStale, again }) {
  const unchanged = !a.current_sha256 || a.current_sha256 === (a.after_sha256 || a.before_sha256);
  const prompt = again ? reimplementPrompt(a) : implementPrompt(a);
  return decisionPanel({ bare: true, signers: d.signers, onDone, note: t(CAPA_NOTE),
    actions: [{ id: "copy", label: t("Copy for the agent"), icon: "copy", prompt: () => prompt,
      consequence: again ? t("Copies a request: check the changed file, then record it again with its own command. A person approves it after.")
        : t("Copies a request: make this change in {path}, then record it with its own command. A person approves it after.", { path: a.path }),
      reversible: ["arrow-back-up", t("Records nothing.")] },
    { id: "implement", label: t("I did it myself: record"), icon: "pencil", unsigned: true, legend: t("You record"), meaning: "authored", onStale,
      signs: t("the implementation of {action} at {path}, content {hash}", { action: a.action_id, path: a.path, hash: short(a.current_sha256, 16) }),
      facts: [[t("File"), a.path, "mono"], [t("Content"), a.current_sha256 || t("the file is missing"), "mono"]],
      blocked: unchanged ? t("The file is unchanged. Change it first, or let the agent do it.") : null,
      button: t("RECORD THE IMPLEMENTATION"),
      consequence: t("You are recorded as the one who implemented it. Another person must approve it."),
      reversible: ["lock", t("Stays on record; a later change of the file is recorded again.")] },
    { id: "cancel", label: t("Cancel this action"), icon: "x", danger: true, unsigned: true, legend: t("You record"), meaning: null, record: "capa.action", onStale,
      signs: t("the cancellation of {action}", { action: a.action_id }), button: t("CANCEL THE ACTION"),
      consequence: t("The action is cancelled with your reason; the deviation waits for another plan, or for closing without one."),
      reversible: ["lock", t("Final for this action; a new plan is a new action.")] }],
    subject: { label: t("action {id} ({path})", { id: a.action_id, path: a.path }), summary: a.description },
    submit: (choice, values) => post(`/api/capa/actions/${encodeURIComponent(a.action_id)}/${choice.id}`,
      { ...values, version: d.version, ...(choice.id === "implement" ? { expected_sha256: a.current_sha256 } : {}) }) });
}
function cancelPanel(d, a, { onDone, onStale }) {
  return decisionPanel({ bare: true, signers: d.signers, onDone, note: t(CAPA_NOTE),
    actions: [{ id: "cancel", label: t("Cancel this action"), icon: "x", danger: true, unsigned: true, legend: t("You record"), meaning: null, record: "capa.action", onStale,
      signs: t("the cancellation of {action}", { action: a.action_id }), button: t("CANCEL THE ACTION"),
      consequence: t("The action is cancelled with your reason; the deviation waits for another plan, or for closing without one."),
      reversible: ["lock", t("Final for this action; a new plan is a new action.")] }],
    subject: { label: t("action {id} ({path})", { id: a.action_id, path: a.path }), summary: a.description },
    submit: (choice, values) => post(`/api/capa/actions/${encodeURIComponent(a.action_id)}/cancel`, { ...values, version: d.version }) });
}
function redoPrompt(d, a) {
  return t("I cancel the corrective action {action} of deviation {dev}: I made its change in {path} myself, and nobody else can approve it. Please undo that change, plan it again with aqt capa action plan {dev} --kind corrective --target {path} --description \"{what}\", make the change and record it with aqt capa action implement <action>. I approve it in AQT.",
    { action: a.action_id, dev: d.deviation.dev_id, path: a.path, what: a.description });
}
// The sentence, why it matters, block 4 and the terminal commands for the step that waits.
function deviationStep(d, { onDone, onStale, stale, again }) {
  const dev = d.deviation;
  const current = (d.steps || []).find((s) => s.current);
  const last = liveActions(d).slice(-1)[0];
  const id = dev.dev_id;
  const words = { dev: id, action: last ? last.action_id : "–" };
  if (dev.state === "closed" || !current) {
    return { sentence: t("The deviation {dev} is closed.", words), mark: "finished", legend: t("What to do"),
      options: [todo([wideKey(t("Back to the deviations"), "chevron-right", () => go("/log/deviations")), t("Nothing waits: the deviation is closed.")])], commands: [] };
  }
  if (current.id === "investigation") {
    return { sentence: t("The deviation {dev} waits for its investigation.", words), why: t("A deviation needs its investigation by the due date: why it happened, and what contributed."),
      legend: t("Your options"), options: [investigationOptions(d, { onDone, onStale, stale })], prompt: investigationPrompt(d),
      commands: [[t("Record the investigation in a terminal:"), `aqt capa investigate ${sq(id)} --why "…" --root-cause "…" --root-category …`]] };
  }
  if (current.id === "action" && current.state === "person" && last) {
    // the file changed after the implementation was recorded: record it again (the agent, or the person who changed it)
    return { sentence: t("The file of {action} changed after its implementation was recorded: record the implementation again.", words),
      why: t("An approval and the effectiveness check hold only for the content that was recorded."),
      legend: t("Your options"), prompt: reimplementPrompt(last), options: [actionOptions(d, last, { onDone, onStale, again: true })],
      commands: [[t("Record the change again:"), `aqt capa action implement ${sq(last.action_id)}`]] };
  }
  if (current.id === "action" && current.state === "person") {
    const prompt = actionPrompt(d);
    return { sentence: d.can_close_without_action ? t("The investigation of {dev} is recorded: plan a corrective action, or close the deviation without one.", words)
      : t("The investigation of {dev} is recorded: a corrective action is needed.", words),
    why: t("A corrective action changes what the agent works by, such as a rule in its instructions, so that the deviation does not happen again."),
    legend: t("Your options"), prompt,
    options: [planOptions(d, { onDone, onStale, stale }), d.can_close_without_action ? closePanel(d, { noAction: true, onDone, onStale }) : null],
    commands: [[t("Plan a corrective action:"), `aqt capa action plan ${sq(id)} --kind corrective --target … --description "…"`],
      d.can_close_without_action ? [t("Close without a corrective action:"), `aqt capa close ${sq(id)} --no-action --reason "…"`] : null] };
  }
  if (current.id === "action") {
    const prompt = implementPrompt(last);
    return { sentence: t("Corrective action {action} waits for the change to its file.", words), why: t("The agent changes the file and records the change; a person approves it after."),
      legend: t("Your options"), prompt, options: [actionOptions(d, last, { onDone, onStale }), todo(againRow(again))],
      commands: [[t("Record the change after editing the file:"), `aqt capa action implement ${sq(last.action_id)}`],
        [t("Cancel the action:"), `aqt capa action cancel ${sq(last.action_id)} --reason "…"`]] };
  }
  if (current.id === "approval") {
    const others = (d.signers || []).some((x) => x.id !== last.implementer);
    if (!others && String(last.implementer || "").startsWith("human:")) {
      // the only registered person implemented it: nobody can approve; the way out is cancelling it and letting the agent redo it
      const prompt = redoPrompt(d, last);
      return { sentence: t("Corrective action {action} waits for the approval of a person other than its implementer.", words),
        why: t("Another person than the one who made the change approves it; its effect is checked from then on."),
        legend: t("Your options"), prompt,
        options: [h("p", { class: "off", text: t("Only the person who implemented the action is registered; approval needs another person.") }),
          h("p", { class: "conseq", text: t("The way out: cancel this action, then let the agent redo the change and record it. You approve the agent's change.") }),
          cancelPanel(d, last, { onDone, onStale }), todo(agentRow(prompt))],
        commands: [[t("Cancel the action:"), `aqt capa action cancel ${sq(last.action_id)} --reason "…"`]] };
    }
    return { sentence: others ? t("Corrective action {action} waits for your approval.", words)
      : t("Corrective action {action} waits for the approval of a person other than its implementer.", words),
    why: t("Another person than the one who made the change approves it; its effect is checked from then on."),
    legend: t("Your options"), options: [approvalPanel(d, last, { onDone })], commands: [[t("Approve:"), `aqt capa action approve ${sq(last.action_id)} --reason "…"`]] };
  }
  if (current.id === "effect" && current.state === "person") {
    const prompt = actionPrompt(d, true);
    return { sentence: t("Corrective action {action} was not effective: a further action is needed.", words), why: t("The deviation came back after the change was approved."),
      legend: t("Your options"), prompt, options: [planOptions(d, { onDone, onStale, stale, further: true })],
      commands: [[t("Plan a further corrective action:"), `aqt capa action plan ${sq(id)} --kind corrective --target … --description "…"`]] };
  }
  if (current.id === "effect") {
    const reasons = last && last.effect ? msgList(last.effect.reasons, last.effect.reason_codes) : [];
    return { sentence: t("The effectiveness check of {action} is running.", words), why: t("AQT watches the following sessions and days for a recurrence; there is nothing to do meanwhile."),
      legend: t("What to do"), options: [reasons.length ? h("p", { class: "rev" }, icon("clock", "s"), h("span", { text: reasons.join("; ") })) : null, todo(againRow(again))],
      commands: [[t("Look at the effectiveness check:"), `aqt capa effectiveness ${sq(id)}`]] };
  }
  return { sentence: t("Corrective action {action} was effective: the deviation can be closed.", words), why: t("Closing ends the deviation; it stays on record."),
    legend: t("Your options"), options: [closePanel(d, { noAction: false, onDone, onStale })], commands: [[t("Close the deviation:"), `aqt capa close ${sq(id)} --reason "…"`]] };
}
async function renderDeviation(main, { notice, stale } = {}) {
  let id = "";
  try { id = decodeURIComponent(location.pathname.slice("/log/deviations/".length)); } catch (e) { id = ""; }
  if (!DEV_PART.test(id)) { clear(main); put(main, empty(t("Unknown deviation"), id)); return; }
  const d = await api(`/api/capa/${encodeURIComponent(id)}`);
  const dev = d.deviation;
  const again = () => renderDeviation(main);
  const onDone = async (data, chosen) => { await refresh().catch(() => null); if (location.pathname === deviationPath(id)) await renderDeviation(main, { notice: { data, chosen } }); };
  const onStale = () => { toast(t("This changed while you were reading. The deviation is shown again.")); renderDeviation(main, { stale: true }); };
  const step = deviationStep(d, { onDone, onStale, stale, again });
  const sections = {};
  const parts = [eventPart(d), d.investigation ? recordedInvestigation(d.investigation) : null, actionsPart(d)];
  parts.forEach((x) => { if (x) sections[x.id] = x; });
  const evidence = h("div", { class: "step-evidence" }, parts);
  const pick = (step) => { const at = sections[{ investigation: "dev-investigation", closed: "dev-event" }[step] || "dev-actions"] || sections["dev-event"]; at.scrollIntoView({ block: "start", behavior: "smooth" }); };
  const next = notice ? { ...notice, nextItem: dev.state === "closed" ? { label: t("Back to the deviations"), open: () => go("/log/deviations") }
    : { label: t("Next step for {dev}", { dev: id }), open: () => renderDeviation(main) } } : null;
  const f = caseAnatomy(main, null, {
    kind: t("Deviation"), subject: `${id} · ${dev.title}`, notice: next, settled: dev.state === "closed", back: "/log/deviations",
    mark: step.mark || ((d.steps.find((s) => s.current) || {}).state === "person" ? "blocked" : "working"),
    sentence: step.sentence, why: notice ? null : step.why,
    stand: stepMeter(d.steps, pick, devStepName, t("Steps of the deviation")),
    evidence,
    details: [step.prompt ? promptPart(step.prompt) : null, commandsPart(step.commands),
      inspSection(t("Timeline"), d.timeline.map((x) => h("p", { class: "small" }, h("span", { class: "mono", text: fmtTime(x.time) }), ` ${x.type} ${x.action} · ${x.actor}`,
        x.reason ? h("span", { class: "muted", text: ` · ${x.reason}` }) : null))),
      linksPart([[t("Open in {view}", { view: t("Deviations") }), `/log/deviations?item=${encodeURIComponent(id)}`]])],
  });
  if (notice) return;
  f.decide(step.legend, ...step.options);
}

// ---- Settings › Diagnostics: the checks of aqt status in everyday words, each problem with its one fix ----------
// The checks of aqt status in everyday words (the explanation beside them is the tool's own sentence).
const CHECK_WORDS = { packages: "Toolkit packages", command: "Agents can reach AQT", "trail.init": "Audit trail",
  service: "Background service at login", writer: "Background service (writer)",
  spool: "Waiting records", sink: "Where records go", signer: "Your signing identity", "signoff.config": "Signing settings",
  "trail.config": "Settings for the audit-trail review", "trail.intact": "Trail integrity", vectors: "Self-test", egress: "Outbound checkpoint (optional)" };
// The fix of each step the app can apply: [button, what it does].
const FIX_WORDS = {
  "trail.init": ["Create the trail", "Creates the trail folder and its service key. Nothing else changes."],
  service: ["Install and start the background service", "Writes a user service that starts the background service (writer) at login, and starts it now."],
  writer: ["Restart the background service", "Starts the background service (writer) that writes the audit trail."],
  spool: ["Move the records into the trail", "Appends the records that waited in the spool, after a gap marker."],
  "signoff.config": ["Write the signing settings", "Writes signoff.toml with your default signer and time zone. An existing file is never replaced."],
  "trail.config": ["Write the settings for the audit-trail review", "Writes trail.toml with your time zone and working hours for the audit-trail review. An existing file is never replaced."],
};
const RESULT_KIND = { ok: "pass", warn: "warn", fail: "fail", skip: "neutral", info: "info" };
const RESULT_WORDS = { ok: "in order", warn: "needs attention", fail: "needs a fix", skip: "not used here", info: "good to know" };
// Project items that are git work: for the developer, not an open point of the quality desk.
const DEVELOPER_ITEMS = new Set(["committed", "git.hook"]);
function checkRow(row, { words, fixes, onFix, onAdd, root } = {}) {
  const title = t((words || CHECK_WORDS)[row.id] || row.id);
  const problem = row.result === "warn" || row.result === "fail";
  const fix = (fixes || FIX_WORDS)[row.id];
  const out = h("div", { "aria-live": "polite" });
  const instructions = row.details?.fix ?? row.fix;
  const install = row.id === "command" && problem && row.can_apply && S.mode?.decisions;
  const explanation = install && S.commandFailure ? commandProblem(S.commandFailure)
    : row.id === "writer" && row.explanation_code === "cli.check.writer.down" && S.mode?.decisions
      ? t("The recorder is stopped.") : msgOf(row, "explanation");
  const developer = words === PROJECT_WORDS && DEVELOPER_ITEMS.has(row.id);
  let action = null;
  if (install) {
    const button = h("button", { class: "btn small primary", type: "button", text: S.commandFailure ? t("Try again") : t("Install the aqt command") });
    button.addEventListener("click", async () => { button.disabled = true; await installCommand(); button.disabled = false; });
    action = h("div", { class: "fix" }, button);
  } else if (row.id === "command" && problem) {
    action = h("p", { class: "small fix-words", text: t("Agents report to AQT through the aqt command. Without it, your projects' hooks can't reach AQT.") });
  } else if (row.id === "project" && words === PROJECT_WORDS && problem && root && S.mode?.decisions) {
    const button = h("button", { class: "btn small", type: "button", text: t("Create a Git repository here") });
    button.addEventListener("click", async () => {
      button.disabled = true;
      const { status, data } = await post("/api/projects/git-init", { project: root });
      if (status === 200 && data.ok) { toast(t("Git repository created.")); route(); return; }
      button.disabled = false;
      put(clear(out), h("div", { class: "result refused", text: `${t("Not created:")} ${refusalWords(data.reason_code, data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
    });
    action = h("div", { class: "fix" }, button, h("span", { class: "small muted", text: t("Or leave it: change control stays off.") }));
  } else if (developer && problem) {
    action = h("p", { class: "small muted", text: t("A step in git for whoever develops in this folder.") });
  } else if (problem && row.can_apply && onAdd && S.mode && S.mode.decisions) {
    action = h("div", { class: "fix" }, h("button", { class: "btn small primary", type: "button", text: t("Add what is missing…"), onclick: (e) => onAdd(row, e.target) }));
  } else if (problem && row.can_apply && fix && S.mode && S.mode.decisions && onFix) {
    const button = h("button", { class: "btn small primary", type: "button", text: t(fix[0]) });
    button.addEventListener("click", async () => { button.disabled = true; await onFix(row, out); button.disabled = false; });
    action = h("div", { class: "fix" }, button, h("span", { class: "small muted", text: t(fix[1]) }));
  } else if (problem && row.id === "signer" && S.mode && S.mode.decisions && !(S.setup && S.setup.signer)) {
    action = h("div", { class: "fix" }, h("button", { class: "btn small primary", type: "button", text: t("Set up your identity"), onclick: () => go("/welcome") }));
  }
  const details = problem && (instructions || row.details?.explanation) ? h("details", { class: "tech fr-added" },
    h("summary", { text: t("Details") }),
    row.details?.explanation ? h("p", { class: "small", text: row.details.explanation }) : null,
    instructions ? commandLine(instructions) : null) : null;
  return h("li", { class: `check-row ${row.result}`, id: `check-${row.id}` },
    developer && problem ? st("neutral", t("For your developer")) : st(RESULT_KIND[row.result] || "neutral", t(RESULT_WORDS[row.result] || row.result)),
    h("div", { class: "check-what" }, h("strong", { text: title }), h("span", { class: "small muted break", text: explanation }), action, details, out));
}
// ---- Settings: how AQT behaves on this computer --------------------------------------------------------------------
// You · Recording · Notifications · Appearance and language · Observation · Machines · App and updates, and the
// Diagnostics (closed). Every row: its name, one sentence of what it does, its control. The checks of aqt status sit
// under Diagnostics; a problem among them shows as one notice at the top with the key that opens them.
let settingCount = 0;
function settingRow({ label, effect, control, more, id }) {
  const labelId = `setting-${++settingCount}`;
  const ctl = typeof control === "function" ? control(labelId) : control;
  return h("li", { class: "setting", id: id || null },
    h("div", { class: "setting-head" }, h("span", { class: "setting-label", id: labelId, text: label }), ctl ? h("span", { class: "setting-control" }, ctl) : null),
    effect ? h("p", { class: "setting-effect", text: effect }) : null, more || null);
}
// The switch of the optional quality process: a plain setting, no passphrase; the core records the change.
// after(on): what the page does once it switched (the switched-off page shows what it switched on).
function qualityModuleRow(after) {
  const can = !!(S.mode && S.mode.decisions);
  return settingRow({ id: "quality-module", label: t("Quality process (deviations, corrective actions, qualification)"),
    effect: t("When on, the Overview and the Log also show deviations with their corrective actions, the qualification of detectors and the signed log review. Records made earlier stay in the log either way."),
    control: (id) => onOff({ on: moduleOn(), enabled: can, labelledBy: id, onChange: async (on) => {
      const { status, data } = await post("/api/settings/quality-module", { on });
      if (status !== 200 || !data || data.ok === false) throw new Error(refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`);
      S.features = { ...S.features, quality_module: typeof data.on === "boolean" ? data.on : on };
      await refresh().catch(() => null);
      renderMore();
      if (after) setTimeout(() => after(S.features.quality_module), 0);
      return S.features.quality_module;
    } }) });
}
// A part, case or page of the quality process while it is off (an old link, a bookmark): what it belongs to, and the switch.
async function renderSwitchedOff(main) {
  const can = !!(S.mode && S.mode.decisions);
  put(clear(main), pageCol("switched-off",
    h("p", { class: "kind" }, stateMark("later"), h("span", { text: t("Quality process · off") })),
    h("h1", { class: "sentence", id: "case-sentence", tabindex: "-1", text: t("This part is switched off.") }),
    h("p", { class: "prose", text: t("Deviations, corrective actions, the qualification of detectors and the signed log review belong to the optional quality process. It is off on this computer. Records made earlier stay in the log and still verify.") }),
    settingsPlate(t("Quality process"), qualityModuleRow((on) => { if (on) route(); })),
    can ? null : readOnlyLine(t("Read-only: these settings cannot be changed here.")),
    h("p", { class: "act-start-link" }, link(t("Back to the Overview"), "/"))));
}
function settingsPlate(label, ...rows) { return h("ul", { class: "plate settings-plate", "aria-label": label }, rows.flat().filter(Boolean)); }
// An on/off switch: a latch with its LED and the word On or Off. onChange(on) returns the new state (or throws), or null
// when nothing changed (a pad that asked for the passphrase was cancelled): then the focus comes back to the switch.
function onOff({ on, enabled = true, labelledBy, onChange }) {
  const key = h("button", { class: "latch", type: "button", role: "switch", "aria-labelledby": labelledBy, disabled: !enabled });
  const draw = (value) => { key.setAttribute("aria-checked", String(value)); put(clear(key), h("span", { class: `led ${value ? "lit" : "off"}` }), h("span", { "aria-hidden": "true", text: value ? t("On") : t("Off") })); };
  draw(!!on);
  key.addEventListener("click", async () => {
    const want = key.getAttribute("aria-checked") !== "true";
    key.disabled = true;
    try {
      const got = await onChange(want);
      if (got === null) { draw(!want); key.disabled = !enabled; key.focus(); return; }
      draw(got === undefined ? want : !!got);
      announce(t("Saved"));
    }
    catch (error) { draw(!want); announce(`${t("Not done:")} ${String((error && error.message) || error)}`); }
    finally { key.disabled = !enabled; }
  });
  return key;
}
async function renderSettings(main) {
  const data = S.overview || (await refresh());
  let setup = null;
  let problem = null;
  try { setup = await loadSetup(); } catch (error) { problem = error; }
  const can = !!(S.mode && S.mode.decisions);
  const col = pageCol("settings", pageLede(t("Change how AQT behaves on this computer.")));
  put(clear(main), col);
  const diagnostics = diagnosticsPart(setup, problem, data);
  const open = setupProblems().length;
  if (open) {
    put(col, h("div", { class: "notice" }, icon("alert-triangle"),
      h("p", { text: tn(open, "1 thing needs attention. It has its fix.", "{n} things need attention. Each has its fix.") }),
      h("button", { class: "key small", type: "button", onclick: () => { diagnostics.open = true; diagnostics.scrollIntoView({ block: "start" }); } }, h("span", { text: t("Show them") }))));
  }
  if (!can) put(col, readOnlyLine(t("Read-only: these settings cannot be changed here.")));
  put(col, await youPart(setup), recordingPart(data, setup),
    h("section", { class: "group", id: "optional" }, h("h2", { class: "legend", text: t("Optional parts") }), settingsPlate(t("Optional parts"), qualityModuleRow())),
    APP ? await desktopParts() : null, appearancePart(),
    Array.isArray(S.sessions) ? await observationSection() : null, diagnostics);
}
// The people who can sign here, with an active key; me: the one AQT records a change of its own settings under (the
// default signer, as the core picks it).
async function signersHere() {
  let reg = null;
  try { reg = S.installed.aqt_signoff ? await api("/api/signatures") : null; } catch (error) { reg = null; }
  const people = reg ? reg.signers : ((S.overview && S.overview.setup && S.overview.setup.signers) || []).map((id) => ({ id, name: id, active_key: true }));
  const active = people.filter((x) => x.active_key);
  const me = active.find((x) => S.setup && S.setup.signer && x.id === S.setup.signer) || active[0] || null;
  return { reg, people, active, me };
}
// A pad for a change to AQT itself (a control switched off, a key replaced, AQT removed from a folder): the same sign pad
// as every decision, recorded under the default signer. Resolves with the core's answer, or null when cancelled.
async function controlPad(action, subject, send, note) {
  const { me } = await signersHere();
  if (!me) { toast(t("No signing identity is set up yet.")); return null; }
  const answer = await signSheet({ action: { unsigned: true, legend: t("You confirm"), ...action }, subject, signers: [me],
    submit: (_, body) => send(body), note });
  return answer ? answer.data : null;
}
// You: the person who signs here, a new key for them, and who else may.
async function youPart(setup) {
  const box = h("section", { class: "group", id: "you" }, h("h2", { class: "legend", text: t("You") }));
  const { reg, people, active, me } = await signersHere();
  if (!active.length) {
    put(box, todo([S.mode && S.mode.decisions ? wideKey(t("Set up your identity"), "user", () => go("/welcome")) : null,
      t("No signing identity is set up yet. You need one to sign decisions.")]));
    return box;
  }
  const can = !!(S.mode && S.mode.decisions);
  const out = h("div", { "aria-live": "polite" });
  const replace = wideKey(t("Replace my key…"), "key", async () => {
    const done = await controlPad({ label: t("Replace my key"), button: t("Replace my key"), reason: "none", passLabel: t("Current passphrase"), newPass: true,
      record: "signoff.key.enrolled",
      signs: t("Your current key approves a new key for {name}. From then on only the new passphrase unlocks it; signatures made earlier stay valid.", { name: me.name || me.id }),
      extra: h("p", { class: "screen-note", text: t("Forgot your passphrase? Then the old key cannot approve a new one: you set up a new identity instead.") }) },
    { label: me.id }, (body) => post("/api/signers/replace-key", { passphrase: body.passphrase, new_passphrase: body.new_passphrase }));
    if (!done) { replace.focus(); return; }
    put(clear(out), h("p", { class: "result ok", role: "status", text: `${t("Your new key is in use.")} ${done.record_id ? t("Recorded as {record}", { record: done.record_id }) : ""}`.trim() }));
    announce(t("Your new key is in use."));
  });
  replace.disabled = !can;
  put(box, h("div", { class: "screen au-screen" }, readings([[t("Name"), me.name], [t("Your ID"), me.id, "mono"]])),
    h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("Your ID stands in every signature you make and is never reused.") })),
    h("div", { class: "module" }, replace,
      h("p", { class: "conseq", text: t("Your current passphrase approves a new key. From then on only the new passphrase unlocks it. No second person is needed.") }),
      h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("Forgot your passphrase? Then the old key cannot approve a new one: you set up a new identity instead.") })),
      can ? null : readOnlyLine(t("Read-only: these settings cannot be changed here."))), out);
  const others = people.filter((x) => x !== me);
  if (others.length) put(box, h("h3", { class: "legend sub-legend", text: t("Others who can sign here") }),
    rowsPlate(t("Others who can sign here"), others.map((x) => h("li", {}, h("div", { class: "row" }, stateMark(x.active_key ? "finished" : "later"),
      h("span", { class: "row-main" }, h("span", { class: "row-title", text: x.name }), h("span", { class: "row-sub", text: x.id })),
      h("span", { class: "row-end" }, h("span", { class: "age", text: x.active_key ? t("active key") : t("no active key") })))))));
  put(box, pageDetails(
    kv([[t("Role"), roleWord(me.role)], [t("Key"), h("span", { class: "mono", text: me.active_key || "–" })],
      ...others.map((x) => [x.name || x.id, roleWord(x.role)])]),
    h("section", { class: "detail-part" }, h("h3", { text: t("Add a person") }),
      detailText(t("Another person enrols in their own terminal, with their own passphrase.")),
      commandLine("aqt signoff init --id human:<id> --name \"<Name>\" --role <role>")),
    h("section", { class: "detail-part" }, h("h3", { text: t("Replace my key in a terminal") }), commandLine(`aqt signoff init --id ${sq(me.id)} --add-key`)),
    reg ? detailText(t("Signer register: {file}", { file: reg.path })) : null));
  return box;
}
// Recording: the recorder, waiting records, external time stamps, test mode and, with the quality process, the regular review.
function recordingPart(data, setup) {
  const status = data.status;
  const can = !!(S.mode && S.mode.decisions);
  const writerCheck = setup && (setup.checks || []).find((c) => c.id === "writer");
  const out = h("div", { "aria-live": "polite" });
  const say = (ok, words) => put(clear(out), h("p", { class: `result ${ok ? "ok" : "refused"}`, role: "status", text: words }));
  const { running } = status.writer;
  const recorder = settingRow({ label: t("Recording"), effect: writerProblem(status.writer) || t("A small recorder writes what your agents and you do to the log, in the background."),
    control: lampWord(running ? "finished" : "blocked", running ? t("Running") : t("Paused")),
    more: !running && can && writerCheck && writerCheck.can_apply ? h("div", { class: "setting-keys" }, wideKey(t("Restart recording"), "refresh", async () => {
      const { data: answer } = await applyStep("writer");
      if (answer.ok) { await refresh().catch(() => null); route(); } else say(false, recorderProblem(answer));
    })) : null });
  const spool = spoolState(status.writer);
  const savedPaths = spool.refused_archives?.map((entry) => entry.path) ?? (spool.refused_path ? [spool.refused_path] : []);
  const spoolActions = h("div", {},
    can && running && spool.spooled > 0 && !spool.error ? h("div", { class: "setting-keys" }, wideKey(t("File them now"), "archive", async () => {
      await applyStep("spool"); await refresh().catch(() => null); route();
    })) : null,
    savedPaths.length ? h("details", { class: "tech" }, h("summary", { text: t("Review saved lines") }),
      ...savedPaths.map((file) => h("p", { class: "small break", text: t("Original lines saved in {file}", { file }) }))) : null);
  const spooled = spool.spooled || spool.error || spool.unreadable || spool.refused ? settingRow({ label: t("Spool"),
    effect: spool.error ? t("Spool status unknown") : null,
    control: h("span", { class: "age", text: t("Waiting {waiting} · Unreadable {unreadable} · Refused {refused}", {
      waiting: spoolCount(spool.waiting), unreadable: spoolCount(spool.unreadable), refused: spoolCount(spool.refused),
    }) }), more: spoolActions }) : null;
  const held = spool.held_back || [];
  const heldCount = held.some((entry) => entry.records == null) ? null : held.reduce((sum, entry) => sum + entry.records, 0);
  const recovery = held.length ? settingRow({ label: t("Spool recovery"),
    effect: t("Confirm which trail these records belong to before filing them."),
    control: h("span", { class: "age", text: t("Held back {n}", { n: spoolCount(heldCount) }) }),
    more: h("details", { class: "tech" }, h("summary", { text: t("Review held files") }),
      ...held.map((entry) => h("p", { class: "small break", text: `${spoolCount(entry.records)} · ${entry.path}` })),
      commandLine(APP ? 'aqt trail drain --adopt "PATH"' : "aqt-trail drain --adopt PATH"),
      h("p", { class: "small", text: t("For a former socket, add --former-address unix:PATH.") })) }) : null;
  const testMode = settingRow({ id: "test-mode", label: t("Test mode"),
    effect: status.test_mode ? t("Time stamps from a test service count. They are no proof; never leave this on for real use.")
      : t("When on, time stamps from a test service count. Only for trying AQT out; switching it on asks for your passphrase."),
    control: (id) => onOff({ on: !!status.test_mode, enabled: can, labelledBy: id, onChange: async (on) => {
      if (!on) {
        const { status: code, data: answer } = await post("/api/settings/test-mode", { on: false });
        if (code !== 200 || !answer || answer.ok === false) throw new Error(refusalWords(answer && answer.reason_code, answer && answer.reason_text) || msgOf(answer, "message") || `HTTP ${code}`);
        say(true, t("Test mode is off. Test time stamps no longer count."));
        await refresh().catch(() => null);
        return false;
      }
      const done = await controlPad({ label: t("Switch test mode on"), button: t("Switch it on"), reason: "none",
        signs: t("Test mode on: time stamps from a test service count as time stamps until you switch it off.") },
      { label: t("Test mode") }, (body) => post("/api/settings/test-mode", { on: true, passphrase: body.passphrase }));
      if (!done) return null;
      say(true, t("Test mode is on. Switch it off before real use."));
      await refresh().catch(() => null);
      return true;
    } }),
    more: can ? h("p", { class: "rev", text: t("Both are recorded under your ID. Switching it on switches a control off, so it asks for your passphrase.") }) : null });
  const last = status.last_review;
  const regular = moduleOn() ? settingRow({ label: t("Regular log review"), effect: t("A person looks over a period of the log and signs it. AQT reminds you when it is due."),
    control: h("span", { class: "age", text: last ? ago(last) : t("none") }),
    more: h("div", { class: "setting-keys" }, wideKey(t("Review the log…"), "list-check", () => go("/log/trail?panel=review"))) }) : null;
  return h("section", { class: "group", id: "recording" }, h("h2", { class: "legend", text: t("Recording") }),
    settingsPlate(t("Recording"), recorder, spooled, recovery, timestampRow(), testMode, regular), out);
}
// External time stamps (RFC 3161): the address of the service, as a setting (GET/POST /api/settings/timestamp).
function timestampRow() {
  const can = !!(S.mode && S.mode.decisions);
  const input = h("input", { id: "tsa-url", class: "well", type: "url", inputmode: "url", spellcheck: "false", disabled: !can, "aria-describedby": "tsa-hint" });
  const hint = h("span", { class: "hint", id: "tsa-hint" });
  const word = h("span", { class: "age" });
  const out = h("div", { "aria-live": "polite" });
  const keys = h("div", { class: "setting-keys" });
  const draw = (url) => {
    input.value = url || "";
    word.textContent = vis(url ? t("In use") : t("None set"));
    hint.textContent = vis(url ? t("Only the hash of the log's newest record is sent.") : t("Until one is set, the evidence check Enduring stays not met."));
    put(clear(keys), can ? wideKey(t("Save the address"), "check", () => save(input.value.trim() || null)) : null,
      can && url ? wideKey(t("Stop using it"), "x", () => save(null)) : null);
  };
  const save = async (value) => {
    const { status, data } = await post("/api/settings/timestamp", { url: value });
    if (status === 200 && data.ok !== false) {
      draw(data.url);
      put(clear(out), h("p", { class: "result ok", role: "status", text: value ? t("Saved. AQT asks this service for its time stamps from now on.") : t("Removed. AQT takes no external time stamps.") }));
      await refresh().catch(() => null);
      return;
    }
    put(clear(out), h("p", { class: "result refused", text: `${t("Not saved:")} ${refusalWords(data.reason_code, data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
  };
  draw(null);
  api("/api/settings/timestamp").then((current) => draw(current && current.url)).catch(() => draw(null));
  return settingRow({ id: "timestamps", label: t("External time stamps"), control: word,
    effect: t("An outside service confirms when the log had a given state, so a later rewrite of the whole log would show. Your organisation chooses it."),
    more: [h("div", { class: "ts-field" }, h("label", { class: "legend", for: "tsa-url", text: t("Address of the time-stamp service") }), input, hint), keys, out] });
}
// The desktop app's own settings (desktop_settings): notifications, start at login, the tray, the command and links;
// the machines; the app's updates.
async function desktopParts() {
  let d;
  try { d = await desktopSettings(); } catch (error) { return pageGroup(t("This app"), errorBox(error)); }
  const can = !!(S.mode && S.mode.decisions);
  const latchRow = (key, label, effect) => settingRow({ label, effect, control: (id) => onOff({ on: !!d[key], enabled: can, labelledBy: id,
    onChange: async (on) => { d = await desktopSettings({ [key]: on }); return d[key]; } }) });
  const notifications = h("section", { class: "group", id: "notifications" }, h("h2", { class: "legend", text: t("Notifications") }), settingsPlate(t("Notifications"),
    d.notifications !== undefined ? latchRow("notifications", t("Notifications"), t("AQT tells you once when an agent waits for you. Pause them for a while from the tray menu.")) : null,
    latchRow("later_digest", t("Daily digest"), t("At most one message a day, after 18:00, about things that can wait."))));
  const install = (key, done, label, effect) => {
    const offered = key === "aqt_command" ? d.aqt_command != null : !!d.appimage;
    if (!offered) return null;
    return settingRow({ label, effect, control: d[key] ? lampWord("finished", done) : null,
      more: d[key] || !can ? null : h("div", { class: "setting-keys" }, wideKey(key === "links" ? t("Register the links") : t("Install the command"), "check",
        async () => { d = await desktopSettings({ [key]: true }); route(); })) });
  };
  const updates = await updatePart();
  const app = h("section", { class: "group", id: "app" }, h("h2", { class: "legend", text: t("App and updates") }),
    settingsPlate(t("App and updates"),
      updates ? settingRow({ label: t("Updates"), effect: t("AQT looks for a new version after it starts. You decide when it is installed."), more: updates }) : null,
      latchRow("autostart", t("Start with your computer"), t("AQT starts hidden in the tray when you log in.")),
      latchRow("close_to_tray", t("Keep running when closed"), d.tray ? t("Closing the window hides AQT to the tray; it keeps watching.") : t("This desktop has no tray: closing minimises AQT instead.")),
      d.aqt_command_folder === "/usr/local/bin" ? install("aqt_command", t("Installed"), t("Install the aqt command"), t("Agents report to AQT through the aqt command. macOS asks for an administrator's password.")) : null,
      install("links", t("Registered"), t("Open aqt:// links in this app"), t("Links in notifications and in the terminal then open the matching page here."))));
  const machines = machinesPart();
  return [notifications, machines ? h("section", { class: "group", id: "machines" }, h("h2", { class: "legend", text: t("Machines") }), machines) : null, app];
}
// Appearance and language: the colouring and the words of this window.
function appearancePart() {
  const radios = segKeys(t("Language"), [["en", "English"], ["de", "Deutsch"]], LANG, (value) => setLang(value));
  return h("section", { class: "group", id: "appearance" }, h("h2", { class: "legend", text: t("Appearance and language") }), settingsPlate(t("Appearance and language"),
    settingRow({ label: t("Language"), effect: t("Labels change at once. Records and the tools' own messages keep the words they were written in."), more: radios }),
    settingRow({ label: t("Colouring"), effect: t("Auto follows your system: Mist by day, Night shift by night."), more: themeKeys(() => route()) }),
    settingRow({ label: t("Text size"), effect: t("Makes every text in this window larger. Kept in this window on this computer."),
      more: segKeys(t("Text size"), [["100", t("Normal")], ["150", "150 %"], ["200", "200 %"]], window.aqtText ? window.aqtText.get() : "100",
        (value) => { window.aqtText?.set(value); route(); }) })));
}
// The colourings as small device previews (More and Settings).
function themeKeys(after) {
  const current = window.aqtTheme ? window.aqtTheme.get() : "auto";
  return h("div", { class: "theme-keys", role: "group", "aria-label": t("Appearance") }, Object.entries(THEME_NAMES).map(([id, name]) =>
    h("button", { class: "theme-key", type: "button", "aria-pressed": String(current === id), "data-theme-id": id,
      onclick: () => { window.aqtTheme?.set(id); after(id); } },
    id === "auto" ? h("span", { class: "swatch auto" }, h("span", { "data-theme": "mist" }), h("span", { "data-theme": "night-shift" }))
      : h("span", { class: "swatch", "data-theme": id }, h("span", { class: "swatch-screen" }), h("span", { class: "swatch-signal" })),
    h("span", { class: "theme-name" }, h("span", { class: `led ${current === id ? "lit" : "off"}` }), name || t("Auto")))));
}
// Diagnostics: the checks of aqt status with their fixes, the log's health, the tools, recent refusals, the command.
function diagnosticsPart(setup, problem, data) {
  const counted = setupProblems();
  const box = h("details", { class: "group diagnostics", id: "diagnostics", open: location.hash.startsWith("#check-") });
  put(box, h("summary", { class: "legend" }, icon("chevron-right", "s"), h("span", { text: t("Diagnostics") }),
    counted.length ? h("span", { class: "count-key", title: tn(counted.length, "1 thing needs attention.", "{n} things need attention."), text: num(counted.length) }) : null));
  if (setup) {
    const order = { fail: 0, warn: 1, info: 2, ok: 3, skip: 4 };
    const rows = setup.checks.filter((r) => visibleCheck(r, setup.checks)).sort((a, b) => order[a.result] - order[b.result]);
    const onFix = async (row, out) => {
      const { data: answer } = await applyStep(row.id);
      if (!answer.ok) put(clear(out), h("div", { class: "result refused", text: row.id === "writer" ? recorderProblem(answer)
        : `${t("Not done:")} ${answer.error || (answer.check && msgOf(answer.check, "explanation")) || answer.message || ""}` }));
    };
    put(box, h("p", { class: "conseq", text: counted.length ? tn(counted.length, "1 thing needs attention. It has its fix.", "{n} things need attention. Each has its fix.") : t("Everything in order.") }),
      h("ul", { class: "checks" }, rows.map((row) => checkRow(row, { onFix }))));
  } else put(box, errorBox(problem));
  put(box, healthSections(data), h("section", { class: "detail-part" }, h("h3", { text: t("The aqt command in a terminal") }), commandSection(setup)));
  return box;
}

function commandSection(setup) {
  const where = (setup && setup.command) || {};
  return [h("p", { class: "lede", text: t("Everything the app does, the aqt command does too, for agents, scripts and anyone who likes the terminal. Both write to the same log.") }),
    kv([[t("On your PATH"), where.on_path ? h("code", { text: where.on_path }) : t("not yet")], where.this ? [t("This app's command"), h("code", { text: where.this })] : null]),
    commandLine("aqt status"), commandLine("aqt project init <folder>"), commandLine("aqt --help")];
}
// ---- the app's own settings, kept by the desktop shell (desktop_settings): start at login, the tray, the aqt
// command (macOS) and aqt:// links (AppImage). They act at once and can be switched back.
async function desktopSettings(change) {
  return APP.invoke("desktop_settings", change ? { change } : {});
}
// ---- updates of the app itself (updates), only in a build that has the updater's key: a newer version shows here
// and as a dot at Settings. Agreeing downloads it and checks its signature; it installs when the app next starts.
async function updatePart() {
  try { S.update = await APP.invoke("updates"); } catch (error) { return null; }
  if (!S.update.enabled) return null;
  const box = h("div", { class: "update-part", "aria-live": "polite" });
  const can = !!(S.mode && S.mode.decisions);
  const change = async (button, busyWords, what) => {
    button.disabled = true;
    button.textContent = vis(busyWords);
    try { S.update = await APP.invoke("updates", { change: what }); renderMore(); draw(); }
    catch (error) { draw(); put(box, h("div", { class: "result refused", text: `${t("Not done:")} ${error.message || error}` })); }
  };
  const draw = () => {
    const u = S.update;
    clear(box);
    if (u.failed) put(box, h("div", { class: "result refused", text: t("The update to version {version} could not be installed: {reason}", u.failed) }));
    if (u.ready) {
      const undo = h("button", { class: "btn small ghost", type: "button", text: t("Don't install"), disabled: !can });
      undo.addEventListener("click", () => change(undo, t("Don't install"), { cancel: true }));
      put(box, h("p", {}, st("pass", t("Version {version} is installed when the app next starts.", { version: u.ready })), " ", undo));
    } else if (u.available) {
      const v = u.available.version;
      const agree = h("button", { class: "btn small primary", type: "button", text: t("Install at next start"), disabled: !can || u.busy });
      agree.addEventListener("click", () => change(agree, t("Downloading…"), { install: v }));
      put(box, h("p", {}, h("strong", { text: t("Update available: version {version}", { version: v }) }), " ",
        h("span", { class: "small muted", text: t("(you have {version})", { version: u.current }) }),
        u.available.notes ? [" ", h("a", { href: u.available.notes, target: "_blank", rel: "noopener noreferrer", text: t("What's new") })] : null),
      h("p", { class: "small" }, agree),
      h("p", { class: "small muted consequence-line", text: t("The app downloads it now and checks its signature. It is installed when the app next starts, not before.") }));
    } else {
      put(box, h("p", { class: "small muted", title: u.error || "", text: u.error ? t("Could not reach the update server. AQT tries again later.")
        : u.checked ? t("Up to date: version {version}.", { version: u.current }) : t("Version {version}. The app looks for updates a minute after it starts.", { version: u.current }) }));
    }
  };
  draw();
  return box;
}
// The glossary's words; those of the quality process only while it is on. The GMP term behind each word sits under Details.
const MODULE_WORDS = new Set(["accepted", "dismissed", "closed", "capa", "qualification", "reviewed"]);
function glossaryKeys() { return Object.keys(GLOSSARY).filter((key) => moduleOn() || !MODULE_WORDS.has(key)); }
function glossaryList() {
  return h("dl", { class: "glossary" }, glossaryKeys().map((key) => {
    const g = gloss(key);
    return [h("dt", { text: g.noun }), h("dd", { text: g.tip })];
  }));
}
function glossaryTerms() {
  return h("section", { class: "detail-part" }, h("h3", { text: t("The terms of GMP record-keeping behind these words") }),
    kv(glossaryKeys().map((key) => [gloss(key).noun, gloss(key).term])),
    detailText(t("AQT borrows these ideas from GMP record-keeping. It is not a GMP system and claims no compliance.")));
}

// ---- Projects: the folders AQT watches; one page per project ----------------------------------------------------
// /projects lists the connected folders with their light and opens Connect; /projects/<n> (the position in ui.toml)
// shows what the agents get there, the project's changes, its observed sessions and Disconnect.
const PROJECT_WORDS = { project: "Git repository", "claude.hooks": "Agent hooks", "claude.deny": "Blocked decision commands",
  "codex.hooks": "Codex hooks", "pi.extension": "pi extension",
  instructions: "Agent instructions", "change.settings": "Change checks", "ui.project": "Listed in AQT",
  "git.hook": "Commit message check (optional)", committed: "Committed to git" };
const PROJECT_DOES = {
  "claude.hooks": "Claude Code reports each step to the log. Web pages it fetches are checked first.",
  "codex.hooks": "Codex reports shell commands, file edits, MCP and other local tools after you trust AQT's hooks.",
  "pi.extension": "Record tool steps from pi in this folder, however you start pi.",
  "claude.deny": "The agent may not sign decisions or change AQT's own files.",
  instructions: "A short note tells the agent how to work with AQT.",
  "change.settings": "A plan needs your signed approval before the work, and the finished change your signed release. Checks count only when the log confirms them.",
  "ui.project": "AQT shows this project's plans and changes. This connects the folder.",
  "git.hook": "Git checks AQT's lines in commit messages. Off unless you switch it on.",
  project: "Change checks keep their history in Git.",
  committed: "AQT's files in the folder are part of the project's history.",
};
// The page of a connected project by its folder (its position in ui.toml comes from the core); grants: its folders
// for observed sessions get the focus.
async function openProjectOf(root, grants) {
  let entry = (S.projects || []).find((p) => p && typeof p === "object" && p.root === root && p.index !== undefined);
  if (!entry) {
    try { entry = (await api("/api/projects")).projects.find((p) => p.root === root); } catch (error) { entry = null; }
  }
  if (grants) S.grantsFocus = root;
  go(entry && entry.index !== undefined ? `/projects/${entry.index}` : "/projects");
}
// Change checks (plan approval, release signing) are an option per project, off for a newly connected folder; a project
// an older core lists without the field keeps them. Off, their items, cases and changes do not show.
const CHANGE_ITEMS = new Set(["change.settings", "git.hook", "project", "committed"]);
function changeChecksOn(project) { return !!project && project.change_checks !== false; }
function itemsOf(project) { return (project.checks || []).filter((c) => changeChecksOn(project) || !CHANGE_ITEMS.has(c.id)); }
// A project's light and its words: set up, things to do, or the folder is gone.
function projectState(project) {
  if (project.missing) return { tone: "blocked", words: t("Folder not found") };
  const problems = itemsOf(project).filter((c) => (c.result === "warn" || c.result === "fail") && !DEVELOPER_ITEMS.has(c.id));
  if (problems.length) return { tone: problems.some((c) => c.result === "fail") ? "blocked" : "later", words: tn(problems.length, "1 thing to do", "{n} things to do") };
  return { tone: "finished", words: t("Ready") };
}
const PROJECT_MARK = { blocked: "blocked", later: "later", finished: "finished" };
// The plans of the changes view for one project (its position in ui.toml).
function plansOf(changes, index, root) {
  const entry = changes && (changes.projects || []).find((p) => p.project === index || p.root === root);
  return entry ? { plans: entry.plans || [], error: entry.error } : { plans: [], error: null };
}
function changesWords(plans) {
  if (!plans.length) return t("no change yet");
  const waiting = plans.filter((p) => p.decision === "MANUAL_VERIFY_REQUIRED" || (p.approval && p.approval.state === "unsigned") || (p.decision === "GO" && p.finish)).length;
  return [tn(plans.length, "1 change", "{n} changes"), waiting ? tn(waiting, "1 waits for you", "{n} wait for you") : null].filter(Boolean).join(" · ");
}
function codexReportingWords(report) {
  if (report?.state === "waiting") return t("Codex has not reported yet. Open Codex in this folder and trust AQT's hooks with /hooks.");
  if (report?.state === "reported") return t("Codex has reported here.");
  return t("No Codex reporting hooks.");
}
function codexMissedWords(report) {
  if (!report?.unreported_at) return null;
  const date = new Date(report.unreported_at).toLocaleDateString(LANG === "de" ? "de-DE" : "en-GB", { dateStyle: "medium" });
  return t("Codex ran here without reporting on {date} (from its session file).", { date });
}
async function renderProjects(main) {
  const [data, changes] = await Promise.all([api("/api/projects"), api("/api/changes").catch(() => null)]);
  S.projects = data.projects.filter((x) => !x.missing);     // the Overview counts the connected folders
  const can = !!(S.mode && S.mode.decisions);
  const col = pageCol("projects", pageLede(t("Connect a folder, or check that an agent is wired.")));
  put(clear(main), col);
  const flow = h("div", { class: "connect-box" });
  const start = can ? wideKey(t("Connect a project…"), "folder-plus", () => {
    start.hidden = true;
    connectFlow(flow, { onDone: () => route(), onLater: () => { clear(flow); start.hidden = false; start.focus(); } });
  }) : null;
  put(col, start || readOnlyLine(t("Read-only: connecting a project is not possible here.")), flow);
  for (const pending of data.pending_removals || []) put(col, removePart(pending, can));
  if (!data.projects.length) {
    put(col, h("p", { class: "act-empty", text: t("No project connected yet. AQT shows what it will add, file by file, before anything is written.") }));
  } else {
    put(col, pageGroup(t("Connected folders"), rowsPlate(t("Connected folders"), data.projects.map((p) => {
      const state = projectState(p);
      const { plans } = plansOf(changes, p.index, p.root);
      const summary = [state.words, p.missing || !changeChecksOn(p) ? null : changesWords(plans)].filter(Boolean).join(" · ");
      const missed = codexMissedWords(p.codex_reporting);
      return navRow({ mark: stateMark(PROJECT_MARK[state.tone]), title: baseName(p.root), id: `project:${p.index}`,
        sub: [summary, p.codex_reporting && !p.missing ? [h("br"), codexReportingWords(p.codex_reporting)] : null,
          missed ? [h("br"), missed] : null],
        onOpen: () => { S.lastRow = `project:${p.index}`; go(`/projects/${p.index}`); } });
    }))));
  }
  put(col, pageDetails(detailText(t("The list of connected folders: {file}", { file: data.config })),
    commandsPart([[t("For developers: connect a folder in a terminal."), "aqt project init <folder>"]])));
  if (S.lastRow) col.querySelector(`button[data-id="${CSS.escape(S.lastRow)}"]`)?.focus({ preventScroll: false });
}
async function renderProject(main) {
  const n = location.pathname.split("/")[2];
  const [data, changes] = await Promise.all([api("/api/projects"), api("/api/changes").catch(() => null)]);
  S.projects = data.projects.filter((x) => !x.missing);
  const project = data.projects.find((p) => String(p.index) === n);
  if (!project) { put(clear(main), pageCol("project", h("p", { class: "act-empty", text: t("This project is not connected (any more).") }), link(t("Projects"), "/projects"))); return; }
  const name = baseName(project.root);
  const can = !!(S.mode && S.mode.decisions);
  const state = projectState(project);
  setTitle(name);
  const col = pageCol("project");
  put(clear(main), col);
  put(col, h("p", { class: "kind" }, stateMark(PROJECT_MARK[state.tone]), h("span", { text: `${t("Project")} · ${state.words}` })),
    h("h1", { class: "sentence", id: "case-sentence", tabindex: "-1", text: name }));
  const pending = (data.pending_removals || []).find((entry) => entry.root === project.root);
  if (pending) { put(col, removePart(pending, can)); return; }
  if (project.missing) {
    put(col, h("p", { class: "prose", text: project.error || t("The folder does not exist any more. Disconnect it, or move it back.") }), disconnectPart(project, can));
    return;
  }
  // what the agents get here: one row per item, in plain words; the tools' own words under Details
  const checksOn = changeChecksOn(project);
  const items = itemsOf(project).filter((c) => c.result !== "skip");
  const again = h("div", { class: "connect-box" });
  const missing = items.some((c) => c.can_apply && (c.result === "warn" || c.result === "fail") && !DEVELOPER_ITEMS.has(c.id));
  const add = can && missing ? wideKey(t("Add what is missing…"), "folder-plus", () => {
    add.hidden = true;
    connectFlow(again, { path: project.root, onDone: () => route(), onLater: () => { clear(again); add.hidden = false; } });
    again.scrollIntoView({ block: "nearest" });
  }) : null;
  const noGit = items.find((c) => c.id === "project" && (c.result === "warn" || c.result === "fail"));
  const codex = project.codex_reporting;
  const missed = codexMissedWords(codex);
  put(col, pageGroup(t("What the agents get here"),
    noGit && can ? gitNotice(project.root, true, () => route()) : null,
    rowsPlate(t("What the agents get here"), items.filter((c) => c.id !== "project" || !noGit).map((c) => {
      const developer = DEVELOPER_ITEMS.has(c.id);
      const ok = c.result === "ok";
      const [purpose] = PROJECT_PURPOSE[c.id] || [PROJECT_WORDS[c.id] || c.id];
      const codexRow = c.id === "codex.hooks" && codex;
      const waiting = codexRow && codex?.state === "waiting";
      return h("li", {}, h("div", { class: "row" }, stateMark(waiting ? "later" : ok ? "finished" : developer ? "later" : "blocked"),
        h("span", { class: "row-main" }, h("span", { class: "row-title", text: t(purpose) }),
          h("span", { class: "row-sub", text: codexRow ? codexReportingWords(codex) : t(PROJECT_DOES[c.id] || "") }),
          codexRow && missed ? h("span", { class: "row-sub", text: missed }) : null),
        h("span", { class: "row-end" }, h("span", { class: "age", text: waiting ? t("Waiting") : codexRow && codex.state === "reported" ? t("Reported")
          : ok ? t("in place") : developer ? t("for your developer") : t("missing") }))));
    })),
    add, again));
  // change checks: the option, and with it on the project's changes (each opens its change page with the meter)
  const { plans, error } = plansOf(changes, project.index, project.root);
  put(col, pageGroup(t("Change checks"), settingsPlate(t("Change checks"), changeChecksRow(project, can)),
    !checksOn ? null : error ? h("p", { class: "result refused", text: error }) : null,
    !checksOn ? null : plans.length ? rowsPlate(t("Changes"), plans.map((p) => {
      const first = (p.reasons || [])[0];
      const tone = p.error ? "later" : p.decision === "GO" ? "finished" : p.decision === "MANUAL_VERIFY_REQUIRED" || (p.approval && p.approval.state === "unsigned") ? "blocked" : "working";
      return navRow({ mark: stateMark(tone), title: p.plan_id, id: `plan:${project.index}:${p.plan_id}`,
        sub: p.error ? p.error : first ? reasonText(first) : t("All checks passed"), end: meter(p.decision === "GO" ? (p.finish ? 4 : 3) : stageOf(first && first.code)),
        onOpen: () => { S.changeFrom = `/projects/${project.index}`; go(changePath(project.index, p.plan_id)); } });
    })) : h("p", { class: "act-empty", text: t("No change yet. A change appears when an agent begins a plan here.") })));
  if (Array.isArray(S.sessions)) put(col, pageGroup(t("Observed sessions"), startModule({ project: project.root }), grantsModule(project.root)));
  put(col, removePart(project, can), pageDetails(
    detailText(t("Folder: {path}", { path: project.root })),
    h("section", { class: "detail-part" }, h("h3", { text: t("What the tools say") }), h("ul", { class: "checks compact" },
      items.map((row) => checkRow(row, { words: PROJECT_WORDS, fixes: {}, root: project.root })))),
    commandsPart([[t("For developers: the same in a terminal."), `aqt project init ${sq(project.root)}`]]),
    h("section", { class: "detail-part" }, h("h3", { text: t("What Remove AQT takes out of the folder") }), removedFiles())));
}
// What Remove AQT takes out of a folder, file by file (Details and the pad's Details), and what stays.
function removedFiles() {
  return [h("ul", { class: "evidence-list" }, [
    t("In .claude/settings.json and settings.local.json: the hooks whose command runs aqt, and the deny rules AQT added."),
    t("AQT's hooks in .codex/hooks.json and this folder's registration in pi."),
    t("In CLAUDE.md and AGENTS.md: the part between <!-- aqt:begin --> and <!-- aqt:end -->."),
    t("The Git commit-msg hook AQT installed, if there is one.")].map((line) => h("li", { text: line }))),
  detailText(t("The folder .aqt stays, with the change history and the project's settings, and so does everything else."))];
}
// Change checks of one project: on needs no passphrase; off switches a control off, so it asks for the passphrase and a reason.
function changeChecksRow(project, can) {
  const send = (body) => post("/api/projects/change-checks", { project: project.root, ...body });
  return settingRow({ id: "change-checks", label: t("Change checks (plan approval, release signing)"),
    effect: t("A plan needs your signed approval before the agent starts, and the finished change your signed release. Off, AQT still records the agent, holds pages and asks you to approve actions."),
    control: (id) => onOff({ on: changeChecksOn(project), enabled: can, labelledBy: id, onChange: async (on) => {
      if (on) {
        const { status, data } = await send({ on: true });
        if (status !== 200 || !data || data.ok === false) throw new Error(refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`);
      } else {
        const done = await controlPad({ label: t("Switch change checks off"), button: t("Switch them off"),
          signs: t("Change checks off in {project}: plans and releases there no longer wait for your signature.", { project: baseName(project.root) }) },
        { label: baseName(project.root) }, (body) => send({ on: false, passphrase: body.passphrase, reason: body.reason }));
        if (!done) return null;
      }
      await refresh().catch(() => null);
      setTimeout(() => route(), 0);
      return on;
    } }) });
}
// Remove AQT from this folder: its hooks, rules, instructions and Git hook leave the folder and AQT stops listing it;
// .aqt stays. It replaces 0.3's Disconnect, which only stopped listing a folder (kept for a folder that is gone).
const REMOVAL_STEP = { cleanup: "Clean up AQT's project files and hooks", unregister: "Take the folder off the project list",
  record: "Write the removal record" };
function removePart(project, can) {
  const name = baseName(project.root);
  const pending = project.steps;
  const decision = project.decision;
  const title = pending ? t("Removal pending for {project}", { project: name }) : t("Remove AQT");
  const steps = pending ? h("ul", { class: "evidence-list" }, pending.map((step) => h("li", { text: t(REMOVAL_STEP[step]) }))) : null;
  const out = h("div", { "aria-live": "polite" });
  if (!can) return pageGroup(title, steps, readOnlyLine(t("Read-only: open AQT yourself to remove AQT from a folder.")));
  if (pending && !decision) return pageGroup(title, steps, detailText(t("Open Projects again to see the original removal decision.")));
  const key = wideKey(t(pending ? "Finish removing AQT…" : "Remove AQT from this folder…"), "link-off", async () => {
    const label = t("Remove AQT from {project}", { project: name });
    const onStale = (said) => { toast(said); route(); };
    let done;
    if (pending) {
      const { id, actor, reason } = decision;
      const answer = await signSheet({ action: { label, onStale, unsigned: true, reason: "none", button: t("Finish removal"),
        legend: t("Original removal decision"), signs: t("Finish this removal using the original decision."),
        facts: [[t("Original reason"), reason, "keep-lines"]], passLabel: t("Passphrase of your current key") },
      subject: { label: name }, signers: [{ ...actor, name: actor.display || actor.id }],
      submit: (_, body) => post("/api/projects/remove", { project: project.root, decision_id: id, passphrase: body.passphrase }) });
      done = answer?.data;
    } else {
      done = await controlPad({ label, onStale, button: t("Remove AQT"),
        signs: t("Remove AQT's project hooks, rules and instructions from {project}, then take the folder off the list.", { project: name }),
        extra: h("div", { class: "removed" },
          h("p", { class: "legend", text: t("To remove") }),
          h("ul", { class: "evidence-list" }, [t("AQT's hooks and rules in the agent's settings"), t("The AQT part of the agent instructions"),
            t("AQT's Git hook, if there is one")].map((line) => h("li", { text: line }))),
          h("p", { class: "legend", text: t("Stays") }),
          h("ul", { class: "evidence-list" }, h("li", { text: t("The folder .aqt with the change history, and everything else") }))) },
      { label: name }, (body) => post("/api/projects/remove", { project: project.root, reason: body.reason, passphrase: body.passphrase }), removedFiles());
    }
    if (!done) { key.focus(); return; }
    if (done.unlisted !== true || !done.record_id) {
      put(clear(out), h("p", { class: "result refused", text: t("AQT could not confirm the removal.") }));
      return;
    }
    S.projects = (S.projects || []).filter((p) => (typeof p === "string" ? p : p.root) !== project.root);
    toast(t("AQT was removed from {project}.", { project: name }));
    await refresh().catch(() => null);
    go("/projects");
  });
  return pageGroup(title, h("div", { class: "module" }, steps, key,
    pending ? null : h("p", { class: "conseq", text: t("Takes AQT's hooks, rules and instructions out of the folder and stops listing it. The folder .aqt with the change history stays.") }),
    pending ? null : h("p", { class: "rev" }, icon("arrow-back-up", "s"), h("span", { text: t("The passphrase unlocks your key. AQT records your reason and the affected files. Connect the folder again at any time.") })), out));
}
// Disconnect a folder that is gone: AQT stops listing it; it can be connected again.
function disconnectPart(project, can) {
  const name = baseName(project.root);
  const out = h("div", { "aria-live": "polite" });
  const box = h("div", { class: "module" });
  const draw = (asking) => {
    put(clear(box), asking ? [h("p", { class: "act-ask", text: t("Disconnect {project}?", { project: name }) }),
      h("div", { class: "setting-keys" }, wideKey(t("Disconnect"), "link-off", async () => {
        const { status, data } = await post("/api/projects/disconnect", { project: project.root });
        if (status === 200 && data.ok) {
          S.projects = (S.projects || []).filter((p) => (typeof p === "string" ? p : p.root) !== project.root);
          toast(t("Disconnected: {project}", { project: name }));
          await refresh().catch(() => null);
          go("/projects");
          return;
        }
        put(clear(out), h("p", { class: "result refused", text: `${t("Not done:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
      }), h("button", { class: "tbtn", type: "button", text: t("Cancel"), onclick: () => draw(false) }))]
      : [wideKey(t("Disconnect this folder…"), "link-off", () => draw(true))],
    h("p", { class: "conseq", text: t("AQT stops listing the folder. Existing Claude or Codex hooks can still report when the folder returns.") }),
    h("p", { class: "rev" }, icon("arrow-back-up", "s"), h("span", { text: t("Connect it again at any time, once the folder is back.") })), out);
  };
  if (!can) return pageGroup(t("Disconnect"), readOnlyLine(t("Read-only: open AQT yourself to disconnect a folder.")));
  draw(false);
  return pageGroup(t("Disconnect"), box);
}


// The connect flow (Projects and the first-run setup): choose a folder, see what connecting adds there, grouped by
// purpose, leave out what you do not want, connect. Every changed file is backed up first; nothing is committed.
// Plain words first: the files, the backup folder and the command sit under "Show what is added" and Details.
// setup: the first run's keys; onConnected(done) then takes over instead of the result page.
const PROJECT_PURPOSE = { "claude.hooks": ["Recording", "hooks"], "claude.deny": ["Protect your keys", "deny rules"],
  "codex.hooks": ["Codex recording", "hooks"], "pi.extension": ["pi recording", "pi extension"],
  instructions: ["Rules for the agent", "instructions"], "change.settings": ["Change checks", "plan approval, release signing"],
  "git.hook": ["Commit check", "Git hook"], "ui.project": ["Listed in AQT", null] };
function connectFlow(box, { path, onDone, onLater, laterLabel, setup, onConnected }) {
  clear(box);
  const out = h("div", { class: "preview" });
  const local = APP && !machineName();      // the folder dialog shows this computer; another machine takes a typed path
  const pathInput = h("input", { id: "project-path", type: "text", class: "well grow", spellcheck: "false", value: path || "" });
  let pick = null;
  let look = null;
  const show = async (value) => {
    clear(out);
    if (!value) return;
    pathInput.value = value;
    if (pick) pick.classList.remove("signal");       // from here the screen's one signal key is Connect
    if (look) look.classList.remove("signal");
    put(out, frLine("running", t("Looking at the folder…")));
    try { previewList(out, await api(`/api/projects/preview?path=${encodeURIComponent(value)}`), { onDone, onLater, laterLabel, setup, onConnected, again: () => show(value) }); }
    catch (error) { put(clear(out), errorBox(error)); }
  };
  if (local) {
    pick = h("button", { class: "key wide signal", type: "button" }, icon("folder"), h("span", { class: "key-words", text: t("Choose the folder…") }));
    pick.addEventListener("click", async () => {
      let picked = null;
      try { picked = await APP.invoke("pick_folder"); } catch (error) { put(clear(out), h("div", { class: "result refused", text: String(error) })); return; }
      if (picked) show(picked);
    });
  }
  look = h("button", { class: `key small${local || !setup ? "" : " signal"}`, type: "button", text: t("Show what AQT adds"), onclick: () => show(pathInput.value.trim()) });
  pathInput.addEventListener("keydown", (e) => { if (e.key === "Enter") show(pathInput.value.trim()); });
  const typed = h("div", { class: "field folder-row", hidden: local && !path },
    h("label", { class: "legend", for: "project-path", text: local ? t("Folder path") : remoteFolderLabel() || t("Project folder (full path)") }),
    h("div", { class: "fr-path" }, pathInput, look));
  const typeInstead = local ? h("button", { class: "tbtn", type: "button", "aria-expanded": String(!typed.hidden), "aria-controls": "project-path", text: t("Type the path instead") }) : null;
  if (typeInstead) typeInstead.addEventListener("click", () => {
    typed.hidden = !typed.hidden;
    typeInstead.setAttribute("aria-expanded", String(!typed.hidden));
    if (!typed.hidden) pathInput.focus();
  });
  const choose = h("div", { class: "fr-choose" }, pick, typed,
    typeInstead || onLater ? h("div", { class: "after" }, typeInstead, onLater ? h("button", { class: "tbtn", type: "button", text: laterLabel || t("Later"), onclick: onLater }) : null) : null);
  out.connected = () => choose.remove();          // after connecting: only the result stays
  put(box, choose, out);
  if (path) show(path);
  else (pick || pathInput).focus();
}
// No Git repository in the folder: one key creates it (an existing repository is never touched), or leave it.
function gitNotice(root, connected, onDone) {
  const out = h("div", { "aria-live": "polite" });
  return h("div", { class: "notice fr-git" }, icon("git-branch"),
    h("div", {}, h("p", { text: t("This folder has no version history (Git repository) yet. Change checks need one.") }),
      wideKey(t("Create a Git repository here"), "git-branch", async () => {
        let answer;
        if (!connected) {
          answer = await post("/api/projects/connect", { path: root, items: ["ui.project"] });
          connected = answer.status === 200 && answer.data.ok;
          if (connected) rememberProject(root);
        }
        if (connected) answer = await post("/api/projects/git-init", { project: root });
        const { status, data } = answer;
        if (status === 200 && data.ok) { toast(t("Git repository created.")); await onDone(); return; }
        put(clear(out), h("p", { class: "result refused", text: `${t("Not created:")} ${refusalWords(data.reason_code, data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
      }),
      !connected ? h("p", { class: "conseq", text: t("This connects the folder to AQT first.") }) : null,
      h("p", { class: "conseq", text: t("Or leave it: change checks stay off.") }), out));
}
function previewList(out, data, { onDone, onLater, laterLabel, setup, onConnected, again }) {
  clear(out);
  const boxes = {};
  const name = baseName(data.root);
  const items = data.items.map((item) => {
    const todo = item.can_apply;
    const locked = item.id === "ui.project";
    const developer = DEVELOPER_ITEMS.has(item.id);         // the commit-msg hook: optional, git work
    const optional = item.id === "change.settings";          // change checks: offered, not ticked
    const [purpose, term] = PROJECT_PURPOSE[item.id] || [PROJECT_WORDS[item.id] || item.id, null];
    const box = h("input", { type: "checkbox", id: `pi-${item.id}`, checked: todo && !developer && !optional, disabled: !todo || locked });
    if (todo) boxes[item.id] = box;
    const state = todo ? (developer ? h("span", { class: "tag", text: t("For developers") }) : optional ? h("span", { class: "tag", text: t("Optional") }) : null)
      : item.result === "ok" ? st("pass", t("already in place")) : item.result === "skip" ? st("neutral", t("not used here")) : st("warn", t("yours to do"));
    return h("li", { class: `item${todo ? "" : " done"}` }, box,
      h("div", { class: "item-words" }, h("label", { for: box.id }, h("strong", { text: t(purpose) }), term ? h("span", { class: "muted", text: ` (${t(term)})` }) : null, state ? [" ", state] : null),
        h("p", { class: "small", text: t(PROJECT_DOES[item.id] || "") }),
        !todo && item.result !== "ok" && item.result !== "skip" ? h("p", { class: "small muted break", text: msgOf(item, "explanation") }) : null,
        locked && todo ? h("p", { class: "small muted", text: t("Always part of connecting.") }) : null,
        todo && item.backup ? h("p", { class: "small muted", text: t("The file exists: AQT saves a backup copy first.") }) : null,
        todo && (item.file || item.preview) ? h("details", { class: "fr-added" }, h("summary", { text: t("Show what is added") }),
          item.file ? h("p", { class: "small muted break" }, `${t("File:")} `, h("code", { text: item.file })) : null,
          item.preview ? textBlock("json", t("Preview"), item.preview) : null) : null));
  });
  const result = h("div", { "aria-live": "polite" });
  const nothing = data.connected && !Object.keys(boxes).length;
  const connect = h("button", { class: "key signal wide", type: "button", disabled: nothing && !setup ? true : !Object.keys(boxes).length && !nothing },
    h("span", { class: "key-words", text: nothing ? (setup ? t("Use this folder") : t("Nothing to add")) : setup ? t("Connect this folder") : t("Connect project") }), icon("chevron-right"));
  connect.addEventListener("click", async () => {
    if (nothing && setup) { await onConnected({ root: data.root, done: [], errors: {}, checks: data.items }); return; }
    const chosen = Object.entries(boxes).filter(([, el]) => el.checked).map(([id]) => id);
    if (!chosen.length) { put(clear(result), h("div", { class: "result stale", text: t("Choose at least one item.") })); return; }
    connect.disabled = true;
    const { status, data: done } = await post("/api/projects/connect", { path: data.root, items: chosen, change_checks: chosen.includes("change.settings") });
    connect.disabled = false;
    if (status !== 200) { put(clear(result), h("div", { class: "result refused", text: `${t("Not connected:")} ${refusalWords(done.reason_code, done.reason_text) || ""} ${msgOf(done, "message")}` })); return; }
    rememberProject(done.root);
    const errors = Object.entries(done.errors || {});
    announce(errors.length ? t("Connected with problems") : t("Connected: {project}", { project: name }));
    await refresh().catch(() => null);
    if (setup && !errors.length) { await onConnected(done); return; }
    const added = (done.done || []).filter((id) => id !== "ui.project").map((id) => t((PROJECT_PURPOSE[id] || [PROJECT_WORDS[id] || id])[0]));
    if (out.connected) out.connected();
    const next = onConnected || onDone;
    put(clear(out), h("div", { class: `result ${errors.length ? "stale" : "ok"}`, role: "status" },
      h("p", { class: "recorded-title" }, st(errors.length ? "warn" : "pass", errors.length ? t("Connected with problems") : t("Connected: {project}", { project: name }))),
      added.length ? h("p", {}, `${t("Added:")} ${added.join(", ")}${done.backups ? ` ${t("(backup saved)")}` : ""}.`) : null,
      errors.length ? h("ul", { class: "evidence-list" }, errors.map(([id, error]) => h("li", {}, h("strong", { text: t((PROJECT_PURPOSE[id] || [PROJECT_WORDS[id] || id])[0]) }), `: ${error}`))) : null,
      h("p", { text: t("Your developer should commit these files to Git.") }),
      done.backups ? h("details", { class: "fr-added" }, h("summary", { text: t("Where the backups are") }),
        h("p", { class: "small muted break", text: t("Backup copies of the changed files are in {dir}.", { dir: done.backup_dir }) })) : null),
    next ? h("div", { class: "fr-keys" }, frKey(t("Continue"), () => next(done))) : null);
  });
  const details = h("div", { class: "fr-details case-details", id: "fr-preview-details", hidden: true },
    h("p", { class: "small muted break", text: t("Folder: {path}", { path: data.root }) }),
    h("p", { class: "small muted break", text: t("Backup copies go to {dir}.", { dir: data.backup_dir }) }),
    frDetailPart(t("For developers: the same in a terminal"), commandLine(`aqt project init ${sq(data.root)}`)));
  const toggle = h("button", { class: "tbtn", type: "button", "aria-expanded": "false", "aria-controls": "fr-preview-details" }, icon("chevron-down", "s"), h("span", { text: t("Details") }));
  toggle.addEventListener("click", () => { details.hidden = !details.hidden; toggle.setAttribute("aria-expanded", String(!details.hidden)); });
  const scope = h("p", { class: "rev fr-scope" }, icon("info-circle", "s"), h("span", {},
    t("Works however you start Claude Code in this folder: Terminal, VS Code or another app.")));
  put(out, h("h2", { class: "legend", text: t("What AQT adds to {project}", { project: name }) }),
    data.git === false ? gitNotice(data.root, data.connected, again || (() => route())) : null,
    h("ul", { class: "items module" }, items), scope,
    setup ? null : h("p", { class: "small muted", text: t("AQT saves a backup copy of each file before it changes it. Nothing is committed.") }),
    h("div", { class: "fr-keys" }, connect), result,
    h("div", { class: "after" }, onLater ? h("button", { class: "tbtn", type: "button", text: laterLabel || t("Later"), onclick: onLater }) : null, toggle), details);
}

// ---- First run (/welcome): five steps that do the work themselves ------------------------------------------
// 0 Cover · 1 Recording · 2 You · 3 Project · 4 Practice · 5 Tray. One question per screen and one signal key; each
// screen says what this is, why, what AQT does now and what you do. The plain word comes first, the technical term
// once in brackets; paths, commands and config names sit under Details only. The core says where the setup stands
// (GET /api/setup/state); an interrupted setup shows only the resume card on the Overview. The recorder comes
// first, so the signing key is made the moment the passphrase is confirmed and no passphrase is held across steps.
// A window opened by an agent is read-only: the cover explains why and offers a look around.
const FIRST_RUN = ["cover", "recorder", "you", "project", "try", "tray", "done"];
const STEP_WORDS = { recorder: "Recording", you: "You", project: "Project", try: "Practice", tray: "Tray" };
const RESUME_NEXT = { cover: "Five steps, about three minutes.", recorder: "Next: start recording.", you: "Next: create your signing key.",
  project: "Next: connect your project.", try: "Next: one decision for practice.", tray: "Next: meet the tray icon." };
const WIZARD_HINT_DELAY = 150;
const PRACTICE_WAIT_MS = 10000;
// The page's memory of the setup: the screen shown (step, sub), the steps it finished (marked), what was typed for the
// name and ID, and what the steps found out. Never the passphrase: it lives in its field until the key is made.
const W = { step: null, sub: "", reached: null, marked: new Set(), name: "", role: "", other: "", custom: "", customOpen: false,
  id: "", check: null, idProblem: "", recorder: null, project: null, connected: [], box: null, session: null, problem: "",
  sent: 0, autostart: true, notifications: true };
const ROLES = [["developer", "Developer"], ["quality-manager", "Quality manager"]];
const RECORDER_PARTS = [["writer", "Create the log and start the recorder", "audit trail and recorder (writer)"],
  ["spool", "File the records that waited", "spool"], ["trail.config", "Save the settings for the log review", "trail.toml"]];
// The five states of the tray icon, as the tray draws them (tray-<id>.svg is aqt-desktop's icons-src/tray/<id>.svg).
const TRAY_STATES = [["quiet", "Quiet", "Recording runs and you're all caught up."],
  ["needs-you", "Needs you", "A case waits for your decision. The count stands beside the icon."],
  ["later", "For later", "Something to look at when you have time."],
  ["paused", "Paused", "You paused notifications for a while."],
  ["fault", "Fault", "Recording stopped, or the log does not verify."]];

// Where the setup stands: the core's answer, or for an older core without /api/setup/state what the Overview
// knows (a log and a signer); then this page carries the later steps in its own memory.
async function loadSetupState() {
  let state;
  try { state = await api("/api/setup/state"); }
  catch (error) {
    if (error.status !== 404 && error.status !== 501) { if (!S.setupState) S.setupState = fallbackState(); return S.setupState; }
    state = null;
  }
  S.setupState = state && FIRST_RUN.includes(state.step) ? state : fallbackState();
  if (S.setupState.practice_case) S.practiceCase = caseIdOf(S.setupState.practice_case);
  return S.setupState;
}
function fallbackState() {
  const ov = S.overview || {};
  const setup = ov.setup || {};
  const writer = !!(ov.status && ov.status.writer && ov.status.writer.running);
  if (!ov.setup || !setup.needed) return { step: "done", done: [], resume: false, derived: true };
  const step = !setup.trail && !writer ? "cover" : !writer ? "recorder" : "you";
  return { step, done: [], resume: step !== "cover", derived: true };
}
// The step to show: the core's, moved past the steps this page finished in this session.
function setupStep() {
  const state = S.setupState;
  if (!state) return "done";
  let i = Math.max(0, FIRST_RUN.indexOf(state.step));
  if (state.derived && state.step === "done" && W.reached) i = FIRST_RUN.indexOf(W.reached);
  while (i < FIRST_RUN.length - 1 && W.marked.has(FIRST_RUN[i])) i++;
  return FIRST_RUN[i];
}
function setupOpen() { return setupStep() !== "done"; }
// A finished step, told to the core (an older core does not know the route: the page remembers it).
async function markStep(step, options) {
  if (S.setupState?.done?.includes(step)) return true;
  const declined = t("AQT could not save your setup progress.");
  try {
    const { status, data } = await post("/api/setup/state", { step, ...options });
    if (status === 200 && data.done?.includes(step)) {
      S.setupState = data;
      return true;
    }
    if (status === 404 || status === 501) {
      W.marked.add(step);
      await loadSetupState();
      return true;
    }
    toast(msgOf(data, "message") || declined);
  } catch (error) {
    toast(declined);
  }
  return false;
}
function stepNumber(step) { return Math.max(0, Math.min(5, FIRST_RUN.indexOf(step))); }
function caseIdOf(value) { const id = String(value || ""); return id.includes(":") ? id : `quarantine:${id}`; }
function isPractice(id, item, data) {
  return !!((item && (item.practice || (item.args && item.args.practice))) || (data && data.practice) || (id && S.practiceCase === id));
}

// The Overview while the setup is open: this card and nothing else.
function resumeCard() {
  const step = setupStep();
  const n = stepNumber(step);
  const can = !!(S.mode && S.mode.decisions);
  const key = can ? h("button", { class: "key signal wide", type: "button", "data-id": "resume" },
    h("span", { class: "key-words", text: n ? t("Continue setup") : t("Start the setup") }), icon("chevron-right")) : null;
  if (key) key.addEventListener("click", () => go(WELCOME.path));
  return h("section", { class: "hero setup resume-card", role: "status", "aria-labelledby": "resume-title" },
    h("p", { class: "kind" }, h("span", { text: n ? t("Setup · step {n} of 5", { n }) : t("Setup") }), frMeter(n, false)),
    h("p", { class: "sentence", id: "resume-title", text: t("Setup is not finished.") }),
    h("p", { class: "calm-sub", text: can ? t(RESUME_NEXT[step]) : `${readOnlyWords(S.mode)} ${t("Open AQT yourself to continue the setup.")}` }),
    key);
}
// The five segments of the setup: done, the one now, still to come.
function frMeter(n, current) {
  return h("span", { class: "meter fr-meter", role: "img", "aria-label": n ? t("Step {n} of 5", { n }) : t("Not started") },
    [1, 2, 3, 4, 5].map((i) => h("i", { class: i < n || (i === n && !current) ? "on" : i === n ? "now" : null })));
}

// Pieces of a setup screen. key(): the one signal key; quiet(): a text key after it; raised(): a secondary key.
function frKey(label, onPick, iconName = "chevron-right") {
  const key = h("button", { class: "key signal wide fr-go", type: "button" }, h("span", { class: "key-words", text: label }), iconName ? icon(iconName) : null);
  key.addEventListener("click", async () => {
    if (key.getAttribute("aria-disabled") === "true" || key.dataset.busy) return;
    key.dataset.busy = "1";
    key.disabled = true;
    try { await onPick(key); } finally { delete key.dataset.busy; if (key.isConnected) key.disabled = key.getAttribute("aria-disabled") === "true"; }
  });
  return key;
}
function frReady(key, ready) { key.setAttribute("aria-disabled", String(!ready)); if (!key.dataset.busy) key.disabled = !ready; }
function frQuiet(label, onPick) { return h("button", { class: "tbtn", type: "button", text: label, onclick: onPick }); }
function frRaised(label, iconName, onPick) { return wideKey(label, iconName, onPick); }
function frLine(kind, words) {   // a state line: a light and a sentence, never colour alone
  return h("p", { class: `fr-state ${kind}` }, stateMark(kind === "running" ? "working" : kind === "failed" ? "blocked" : kind === "done" ? "finished" : "later"),
    h("span", { text: words }));
}
// legend, title (what this is), lede (why), body (the one question), does (what AQT does now), key (what you do),
// after (quiet keys), details (the technical part: terms, paths, commands).
function frScreen({ step, title, lede, body, does, doesFirst, key, after, details }) {
  const n = stepNumber(step);
  const doesPart = does ? h("section", { class: "block fr-does" }, h("h2", { class: "legend", text: t("What AQT does") }),
    (Array.isArray(does) ? does : [does]).filter(Boolean).map((words) => h("p", { class: "prose", text: words }))) : null;
  const box = details ? h("div", { class: "fr-details case-details", id: "fr-details", hidden: true }, details) : null;
  const toggle = details ? h("button", { class: "tbtn", type: "button", "aria-expanded": "false", "aria-controls": "fr-details" },
    icon("chevron-down", "s"), h("span", { text: t("Details") })) : null;
  if (toggle) toggle.addEventListener("click", () => { box.hidden = !box.hidden; toggle.setAttribute("aria-expanded", String(!box.hidden)); });
  return [
    h("p", { class: "kind fr-kind" }, h("span", { text: n ? `${t("Step {n} of 5", { n })} · ${t(STEP_WORDS[step])}` : t("Setup") }), n ? frMeter(n, true) : null),
    h("h1", { class: "sentence", id: "step-title", tabindex: "-1", text: title }),
    (Array.isArray(lede) ? lede : [lede]).filter(Boolean).map((words) => h("p", { class: "prose fr-lede", text: words })),
    doesFirst ? doesPart : null,
    body ? h("div", { class: "fr-question" }, body) : null,
    doesFirst ? null : doesPart,
    key ? h("div", { class: "fr-keys" }, key) : null,
    after || toggle ? h("div", { class: "after" }, after, toggle) : null,
    box];
}
function frDetailPart(title, ...children) { return h("section", { class: "detail-part" }, h("h3", { text: title }), children); }

// The hint under a field: one region whose words change in place (never rebuilt while you type).
function wizardHint(region) {
  const symbol = document.createTextNode("");
  const text = document.createTextNode("");
  const mark = h("span", { class: "ico", "aria-hidden": "true" }, symbol);
  const status = h("span", {}, mark, text);
  put(region, status);
  return (kind, words) => {
    const glyph = ICON[kind] || "";
    const classes = glyph ? `st ${kind}` : kind;
    if (status.className !== classes) status.className = classes;
    if (mark.hidden !== !glyph) mark.hidden = !glyph;
    if (symbol.data !== glyph) symbol.data = glyph;
    const value = vis(words);
    if (text.data !== value) text.data = value;
  };
}

async function renderWelcome(main) {
  try {
    await Promise.all([loadSetup(), S.overview ? null : refresh()]);
    await loadSetupState();
  } catch (error) {        // e.g. aqt-cli is not installed: say so, and a way out
    put(clear(main), h("div", { class: "col fr" }, errorBox(error), h("div", { class: "fr-keys" }, frRaised(t("Open the Overview"), "chevron-right", () => go("/")))));
    return;
  }
  const step = setupStep();
  if (W.step !== step) { W.step = step; W.sub = ""; }
  await loadCoverage();
  const readOnly = !S.mode || !S.mode.decisions;
  const body = h("section", { class: "col fr", "aria-labelledby": "step-title" });
  put(clear(main), body);
  const draw = (focus = true) => {
    W.reached = W.step;
    put(clear(body), readOnly ? readOnlyScreen() : (SCREENS[W.step] || SCREENS.done)());
    renderReadout();
    main.scrollTop = 0;
    if (focus) (body.querySelector("#ob-name") || body.querySelector("#ob-pass") || body.querySelector("#step-title"))?.focus({ preventScroll: true });
  };
  // the next step the core reports (a finished step is never shown again)
  const advance = async () => {
    await Promise.all([loadSetup().catch(() => null), refresh().catch(() => null)]);
    await loadSetupState().catch(() => null);
    W.step = setupStep();
    W.sub = "";
    W.problem = "";
    await loadCoverage();
    draw();
  };
  const machine = machineName();

  async function loadCoverage() {
    if (!["tray", "done"].includes(W.step) || !S.mode?.decisions) return;
    if (!W.box) W.box = await api("/api/setup/box").catch(() => null);
    if (!connectedProjects().length) return;
    const data = await api("/api/projects").catch(() => null);
    if (data) S.projects = data.projects.filter((p) => !p.missing);
  }

  function readOnlyScreen() {
    return frScreen({ step: "cover", title: t("AQT cannot be set up from this window."),
      lede: [readOnlyWords(S.mode), t("Open AQT yourself from your apps to set it up.")],
      does: t("Nothing. A read-only window shows what is there and changes nothing."),
      key: frKey(t("Look around read-only"), () => go("/")),
      details: S.mode && S.mode.reason ? h("p", { class: "small muted break", text: S.mode.reason }) : null });
  }

  const SCREENS = {
    cover: () => frScreen({ step: "cover",
      title: t("AQT shows what your coding agent does on this computer, lets you stop and approve it, and keeps a signed log."),
      lede: [t("When AQT starts your agent, it watches from outside: the programs it starts, the files it changes, the connections it makes."),
        t("When an agent needs your decision, AQT asks you once, and you sign."),
        machine ? t("Your records stay on {machine}. This window shows them over SSH.", { machine }) : t("Your records stay on this computer.")],
      body: [h("p", { class: "fr-length" }, frMeter(0, false), h("span", { text: t("Five steps, about three minutes.") })),
        h("div", { class: "fr-lang", role: "group", "aria-labelledby": "fr-lang-legend" }, h("span", { class: "legend", id: "fr-lang-legend", text: t("Language") }),
          h("span", { class: "fr-lang-keys" }, [["en", "English"], ["de", "Deutsch"]].map(([value, words]) =>
            h("button", { class: "latch", type: "button", lang: value, "aria-pressed": String(LANG === value), onclick: () => { if (LANG !== value) setLang(value); } },
              h("span", { class: `led ${LANG === value ? "lit" : "off"}` }), h("span", { text: words }))))),
        setupPicker()],
      does: t("Nothing yet. Each step says what it does before it does it."),
      key: frKey(t("Start the setup"), async () => { if (await markStep("cover")) await advance(); }),
      after: frQuiet(t("Not now"), () => go("/")),
      details: [h("p", { class: "small", text: t("What is set up: the log with its recorder (aqt-trail), your signing key (aqt-signoff), and hooks in the projects you choose.") }),
        h("p", { class: "small muted", text: t("Every step can also be done with the aqt command; Settings shows it for developers.") })] }),
    recorder: recorderScreen,
    you: () => (S.setup && S.setup.signer ? enrolledScreen() : W.sub === "pass" ? passScreen() : whoScreen()),
    project: () => (W.sub === "admin" ? adminScreen() : W.sub === "start" ? startScreen() : W.sub === "started" ? startedScreen() : pickScreen()),
    try: () => (W.sub === "wait" ? waitScreen() : practiceScreen()),
    tray: trayScreen,
    done: () => frScreen({ step: "cover", title: t("AQT is set up."),
      lede: t("It records in the background and speaks up when an agent waits for you."), body: [coversPart(), placesPart()],
      key: frKey(t("Open the Overview"), () => go("/")), details: coversDetails(),
      after: frQuiet(t("Send me a practice case"), async () => { W.marked.delete("try"); W.step = "try"; W.sub = ""; draw(); }) }),
  };

  // The three places of AQT, named on the last screen: Sessions, the decisions in the Overview, the Log.
  function placesPart() {
    const place = (glyph, label, words) => h("li", { class: "fr-tray-row" }, h("span", { class: "row-glyph", "aria-hidden": "true" }, icon(glyph)),
      h("span", { class: "row-main" }, h("span", { class: "row-title", text: label }), h("span", { class: "row-sub", text: words })));
    return h("div", { class: "fr-places" }, h("p", { class: "legend", text: t("Where you find things") }), h("ul", { class: "plate fr-tray" },
      place("activity", t("Sessions"), t("What your agents did: the programs, files and connections AQT observed.")),
      place("hand-stop", t("Overview"), t("The decisions that wait for you: held pages and approvals.")),
      place("archive", t("Log"), t("The signed log of it all: check it, and export it for an auditor."))));
  }

  // The final screen shows observed starts and reporting from connected folders.
  function coversPart() {
    const codex = harnessesOn(S.platform).includes("codex");
    const projects = connectedProjects();
    const codexProjects = (S.projects || []).filter((p) => ["waiting", "reported"].includes(p?.codex_reporting?.state));
    // Claude Code reports only where AQT's hooks for its steps are (they can be unticked at Connect); a folder whose
    // hooks were not checked is not counted as reporting
    const hooks = projects.map((root) => [root, claudeHooksIn((S.projects || []).find((p) => p && p.root === root))]);
    const hooked = hooks.filter(([, missing]) => reportsSteps(missing)).map(([root]) => root);
    const pages = hooks.some(([, missing]) => Array.isArray(missing) && !hookGaps(missing).includes("pages"));
    const unchecked = hooks.some(([, missing]) => missing === null);
    const gaps = hookGapWords(hooks);
    const names = (roots) => roots.map(baseName).join(", ");
    const boxAvailable = W.box?.unknown ? undefined : W.box?.available;
    const canObserve = S.platform === "windows" || boxAvailable === true;
    const observation = canObserve ? t("AQT watches from outside: programs, connections, file changes.")
      : boxAvailable === false ? t("This computer cannot observe yet.") : t("AQT could not check whether this computer can observe sessions.");
    const level = (glyph, label, who, words) => h("div", { class: "fr-grant" }, icon(glyph), h("dt", { text: label }),
      h("dd", {}, h("strong", { text: who }), " ", words));
    return [h("div", { class: "screen au-screen fr-grants fr-covers" }, h("p", { class: "legend", text: t("What AQT covers now") }),
      h("dl", {},
        level(canObserve ? "eye" : "eye-off", t(canObserve ? "Observed" : "Observation"),
          codex ? t("Claude Code, Codex or pi, started from AQT.") : t("Claude Code or pi, started from AQT."), observation),
        level("message-2", t("Reported"), !projects.length ? t("No folder is connected yet.")
          : !hooked.length ? t(unchecked ? "Claude Code not checked yet." : "Not Claude Code yet.")
          : hooked.length === projects.length && projects.length > 1 ? t("Claude Code in your connected folders, however you start it.")
          : t("Claude Code in {project}, however you start it.", { project: names(hooked) }),
          projects.length ? [pages ? t("AQT checks pages that Claude Code fetches. With AQT's extension enabled, pi reports its tool steps in connected folders.")
            : t("With AQT's extension enabled, pi reports its tool steps in connected folders."),
            gaps ? [h("br"), gaps] : null,
            codexProjects.map((p) => {
              const report = p.codex_reporting;
              const missed = codexMissedWords(report);
              return [h("br"), h("strong", { text: t("Codex in {project}.", { project: baseName(p.root) }) }), " ",
                report.state === "waiting" ? codexReportingWords(report) : t("Shell commands, file edits, MCP and other local tools."),
                missed ? [h("br"), missed] : null];
            })] : t("Connect one under More › Projects.")),
        level("eye-off", t("Not recorded"), t("Self-started sessions without AQT's hooks or pi extension."),
          t("AQT neither sees nor controls them.")))),
    S.platform === "windows" && W.box?.pi_git_bash_missing ? h("p", { class: "rev", text: t("Install Git for Windows to give pi Git Bash.") }) : null,
    canObserve ? h("p", { class: "rev" }, icon("player-play", "s"),
      h("span", { text: t("Choose a Start option on the Overview or under Sessions.") })) : null];
  }
  // The technical part of coversPart, for Details.
  function coversDetails() {
    return [h("p", { class: "small muted", text: t("Reported: AQT's hooks and deny rules sit in the folder's Claude Code settings (.claude/settings.json), whichever app starts Claude Code.") }),
      h("p", { class: "small muted", text: t("Connect can enable AQT's extension for pi.") }),
      h("p", { class: "small muted", text: t("Review AQT's hooks in /hooks again when they change. Reported tool calls that name AQT's protected files are refused and recorded.") }),
      h("p", { class: "small muted", text: t("Codex's web search runs on OpenAI's servers. AQT records the connection to OpenAI in observed sessions.") })];
  }

  // 1 Recording: create the log, start the recorder (hosted by the app where there is no service manager), file
  // what waited, write the review settings. One progress line while it runs; the sub-steps under Details.
  function recorderScreen() {
    const rows = Object.fromEntries(((S.setup && S.setup.checks) || []).map((c) => [c.id, c]));
    const r = W.recorder || (W.recorder = { state: "todo", hosted: false, message: "",
      parts: RECORDER_PARTS.filter(([id]) => id === "writer" || (rows[id] && rows[id].result !== "ok" && rows[id].can_apply !== false))
        .map(([id, label, term]) => ({ id, label, term, state: "todo", detail: "" })) });
    const now = r.parts.find((p) => p.state === "running");
    const run = async () => {
      if (r.state === "done") { if (await markStep("recorder")) await advance(); return; }
      r.state = "running";
      r.message = "";
      for (const part of r.parts) {
        if (part.state === "done") continue;
        Object.assign(part, { state: "running", detail: "" });
        draw(false);
        let answer;
        try { answer = await post("/api/setup/apply", { check: part.id }); }
        catch (error) { answer = { status: 0, data: { error: String(error.message || error) } }; }
        const { status, data } = answer;
        if (status === 200 && data.ok) {
          part.state = "done";
          if (part.id === "writer") r.hosted = !!data.hosted;
          continue;
        }
        part.state = "failed";
        part.detail = part.id === "writer" ? [data.socket, data.error].filter(Boolean).join(" · ")
          : [msgOf(data, "error"), (data.check && msgOf(data.check, "explanation")) || msgOf(data, "message")].filter(Boolean).join(" · ");
        r.state = "failed";
        r.message = status === 403 ? refusalWords(data.reason_code, data.reason_text) || t("AQT refused this step.")
          : part.id === "writer" ? recorderProblem(data) : t("AQT could not finish this step.");
        draw(false);
        $("main").querySelector(".fr-go")?.focus();
        return;
      }
      r.state = "done";
      await Promise.all([loadSetup().catch(() => null), refresh().catch(() => null)]);
      draw(false);
      $("main").querySelector(".fr-go")?.focus();
    };
    const hosted = machine ? t("AQT records on {machine} while this app is connected.", { machine })
      : APP ? t("This computer has no service manager. AQT runs the recorder itself while it is in the tray.")
        : t("This computer has no service manager. AQT records while its browser page server runs.");
    const line = r.state === "running" ? frLine("running", `${t(now ? now.label : "Starting the recorder")}…`)
      : r.state === "failed" ? frLine("failed", r.message)
        : r.state === "done" ? frLine("done", t("Log created, recorder running.")) : frLine("todo", t("Not recording yet."));
    const key = frKey(r.state === "done" ? t("Continue") : r.state === "failed" ? t("Try again") : t("Start recording"), run);
    if (r.state === "running") frReady(key, false);
    return frScreen({ step: "recorder",
      title: r.state === "done" ? t("Recording runs.") : t("First, AQT starts its recorder."),
      lede: [t("AQT keeps a tamper-evident log (audit trail) of what your agents and you do."), t("A small recorder writes it in the background.")],
      body: h("div", { class: "screen au-screen fr-progress", "aria-live": "polite" }, line,
        h("span", { class: "meter fr-parts", "aria-hidden": "true" }, r.parts.map((p) => h("i", { class: p.state === "done" ? "on" : p.state === "running" ? "now" : p.state === "failed" ? "bad" : null })))),
      does: r.state === "done" && r.hosted ? [hosted, t("Recording pauses while AQT is closed. Records wait and are filed at the next start.")]
        : r.state === "done" ? t("The recorder now starts with your computer, also when AQT is closed.")
          : t("Creates the log, starts the recorder and keeps it running from now on."),
      key,
      details: frDetailPart(t("Sub-steps"), h("ol", { class: "substeps" }, r.parts.map((x) => h("li", { class: `sub ${x.state}` },
        h("span", { class: "sub-mark", "aria-hidden": "true", text: { done: "✓", failed: "✕", running: "…", todo: "○" }[x.state] }),
        h("div", {}, h("strong", { text: t(x.label) }), h("span", { class: "small muted", text: ` (${x.term})` }),
        h("span", { class: "sr-only", text: ` ${t({ done: "done", failed: "failed", running: "running", todo: "to do" }[x.state])}` }),
        x.detail ? h("p", { class: "small muted break", text: x.detail }) : null))))) });
  }

  // 2 You (a): who signs. The ID is made from the name and checked against the register as you type.
  function whoScreen() {
    const name = h("input", { id: "ob-name", class: "well", type: "text", autocomplete: "name", value: W.name, "aria-describedby": "ob-name-hint" });
    const other = h("input", { id: "ob-role-other", class: "well", type: "text", value: W.other, "aria-label": t("Your role, in your words"), placeholder: t("for example Reviewer") });
    const roleRadios = [...ROLES, ["", "Other"]].map(([value, words]) => {
      const checked = value ? W.role === value : !!W.role && !ROLES.some(([v]) => v === W.role);
      return h("label", { class: "fr-choice" }, h("input", { type: "radio", name: "ob-role", value, checked,
        onchange: () => { W.role = value || other.value.trim(); otherBox.hidden = !!value; if (!value) other.focus(); update(); } }), h("span", { text: value ? roleWord(value) : t(words) }));
    });
    if (!W.role) W.role = ROLES[0][0];                    // the role keeps a default; it can be changed under Details
    const otherBox = h("div", { class: "field", hidden: !(W.role && !ROLES.some(([v]) => v === W.role)) }, other);
    other.addEventListener("input", () => { W.other = other.value; roleRadios[2].querySelector("input").checked = true; W.role = other.value.trim(); update(); });
    const idText = document.createTextNode(vis(W.id || "human:…"));
    const custom = h("input", { id: "ob-custom", class: "well", type: "text", spellcheck: "false", value: W.custom, "aria-describedby": "ob-id-msg" });
    const customBox = h("div", { class: "field", hidden: !W.customOpen }, h("label", { class: "legend", for: "ob-custom", text: t("Your ID: lower case letters, digits, . _ or -") }), custom);
    const customize = h("button", { class: "tbtn", type: "button", "aria-expanded": String(W.customOpen), text: t("Change the ID") });
    const message = h("p", { id: "ob-id-msg", class: "small fr-hint", "aria-live": "polite" });
    const showHint = wizardHint(message);
    showHint(W.idProblem ? "fail" : "muted", W.idProblem || t("Type your name: the ID is made from it."));
    const next = frKey(t("Next: your passphrase"), () => { W.idProblem = ""; W.sub = "pass"; draw(); });
    frReady(next, false);
    customize.addEventListener("click", () => {
      W.customOpen = !W.customOpen;
      customBox.hidden = !W.customOpen;
      customize.setAttribute("aria-expanded", String(W.customOpen));
      if (W.customOpen) { custom.value = W.id.replace(/^human:/, ""); custom.focus(); }
      update();
    });
    let timer = null;
    let asked = 0;
    async function check() {
      const ticket = ++asked;
      const q = new URLSearchParams({ name: W.name, id: W.customOpen ? W.custom : "" });
      let answer;
      try { answer = await api(`/api/setup/signer-id?${q}`); }
      catch (error) { if (ticket === asked && message.isConnected) showHint("flag", String(error.message || error)); return; }
      if (ticket !== asked || !message.isConnected) return;
      W.check = answer;
      W.id = answer.id;
      const idWords = vis(answer.id || "human:…");
      if (idText.data !== idWords) idText.data = idWords;
      if (!answer.id) showHint("muted", t("Type your name: the ID is made from it."));
      else if (answer.taken) showHint("fail", t("This ID is already used. IDs are never reused: change it."));
      else if (!answer.valid) showHint("warn", t("Only lower case letters, digits, . _ and - after human:. For example {id}.", { id: answer.suggestion || "human:alice" }));
      else showHint("pass", t("This ID can be used."));
      frReady(next, !!(answer.valid && W.name.trim() && W.role.trim()));
    }
    function update() {
      W.idProblem = "";
      W.name = name.value;
      W.custom = W.customOpen ? custom.value : "";
      frReady(next, false);
      ++asked;            // an answer in flight is stale as soon as a field changes
      clearTimeout(timer);
      timer = setTimeout(() => { if (message.isConnected) check(); }, WIZARD_HINT_DELAY);
    }
    name.addEventListener("input", update);
    custom.addEventListener("input", update);
    name.addEventListener("keydown", (e) => { if (e.key === "Enter" && next.getAttribute("aria-disabled") === "false") next.click(); });
    if ((W.name || W.custom) && !W.idProblem) update();
    return frScreen({ step: "you", title: t("Who signs your decisions?"),
      lede: t("Your name appears on every decision you sign."),
      body: [h("div", { class: "field" }, h("label", { class: "legend", for: "ob-name", text: t("Your name") }), name,
        h("span", { id: "ob-name-hint", class: "hint", text: t("As it should appear on signatures, for example Alice Example.") })),
      h("div", { class: "screen au-screen fr-id" }, h("p", { class: "fr-id-line" }, h("span", { class: "legend", text: t("Your ID (signer ID)") }), h("code", { class: "id-big" }, idText), customize),
        customBox, message)],
      does: t("Makes your ID from your name. An ID is never given to anyone else, also not later."),
      key: next,
      details: [h("fieldset", { class: "fr-roles" }, h("legend", { class: "legend", text: t("Your role") }), h("div", { class: "fr-choices" }, roleRadios), otherBox,
        h("p", { class: "small muted", text: t("Stands beside your name in each signature. One person can do everything here, whatever the role.") })),
      h("p", { class: "small muted", text: t("The ID and the name go into the signer register of aqt-signoff. Rule for IDs: human: followed by lower case letters, digits, . _ or -.") })] });
  }

  // 2 You (b): the passphrase. The key is created at once; the typed text never leaves these two fields otherwise.
  function passScreen() {
    const minimum = (S.setup && S.setup.passphrase_min) || 12;
    const one = h("input", { id: "ob-pass", class: "well", type: "password", autocomplete: "new-password", spellcheck: "false", "aria-describedby": "ob-pass-hint" });
    const two = h("input", { id: "ob-pass2", class: "well", type: "password", autocomplete: "new-password", spellcheck: "false" });
    const hint = h("p", { id: "ob-pass-hint", class: "small fr-hint", "aria-live": "polite" });
    const showHint = wizardHint(hint);
    const out = h("div", { class: "fr-out", "aria-live": "polite" });
    const updateHint = () => {
      const a = one.value;
      if (!a) showHint("muted", t("At least {n} characters. Several words work well.", { n: minimum }));
      else if (a.length < minimum) showHint("warn", t("Too short: at least {n} characters ({m} so far).", { n: minimum, m: a.length }));
      else if (two.value && two.value !== a) showHint("fail", t("The two entries differ."));
      else {
        const strength = a.length >= 20 || /\S+\s+\S+\s+\S+/.test(a) ? t("Strong.") : t("Long enough. Longer is stronger.");
        showHint("pass", two.value ? strength : `${strength} ${t("Now type it again.")}`);
      }
    };
    const create = frKey(t("Create my signing key"), async () => {
      if (one.value.length < minimum || one.value !== two.value) return;
      const passphrase = one.value;
      one.value = "";
      two.value = "";
      updateHint();
      put(clear(out), frLine("running", t("Creating your signing key…")));
      let answer;
      try { answer = await post("/api/setup/enrol", { name: W.name.trim(), role: W.role.trim(), signer_id: W.id, passphrase }); }
      catch (error) { answer = { status: 0, data: { message: String(error.message || error) } }; }
      const { status, data } = answer;
      if (status === 200 && data.ok) { if (await markStep("you")) await advance(); return; }
      if (status === 400) { W.idProblem = msgOf(data, "message") || t("This ID cannot be used. Change it."); W.sub = ""; draw(); return; }
      put(clear(out), frLine("failed", `${t("Not created:")} ${refusalWords(data.reason_code, data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}`));
      one.focus();
    }, "key");
    frReady(create, false);
    let timer;
    const judge = () => {
      frReady(create, one.value.length >= minimum && one.value === two.value);
      clearTimeout(timer);
      timer = setTimeout(() => { if (hint.isConnected) updateHint(); }, WIZARD_HINT_DELAY);
    };
    one.addEventListener("input", judge);
    two.addEventListener("input", judge);
    two.addEventListener("keydown", (e) => { if (e.key === "Enter") create.click(); });
    updateHint();
    return frScreen({ step: "you", title: t("Choose your passphrase."),
      lede: [t("Your passphrase unlocks your signing key. AQT asks for it at every signature."),
        t("If you lose it, you set up a new identity. Earlier signatures stay valid.")],
      body: [h("div", { class: "field" }, h("label", { class: "legend", for: "ob-pass", text: t("Passphrase") }), one),
        h("div", { class: "field" }, h("label", { class: "legend", for: "ob-pass2", text: t("Type it again") }), two), hint, out],
      does: t("Creates your signing key the moment you confirm. AQT never stores the passphrase."),
      key: create,
      after: frQuiet(t("Back"), () => { W.sub = ""; draw(); }),
      details: h("p", { class: "small muted", text: t("The key pair is created by aqt-signoff and its private half is encrypted with your passphrase (scrypt). Your default signer goes into signoff.toml.") }) });
  }
  function enrolledScreen() {
    const signers = (S.setup && S.setup.signers) || [];
    return frScreen({ step: "you", title: t("You already have a signing key."),
      lede: t("Your decisions are signed as {ids}. Your passphrase stays as it is.", { ids: signers.join(", ") || "–" }),
      does: t("Nothing: this step is in order."),
      key: frKey(t("Continue"), async () => { if (await markStep("you")) await advance(); }) });
  }

  // 3 Project (a): the folder, what connecting adds there, then Connect. "Later" is allowed.
  function pickScreen() {
    const box = h("div", { class: "connect-box fr-connect" });
    setTimeout(() => connectFlow(box, { setup: true, onConnected: afterConnect }), 0);
    return frScreen({ step: "project", title: t("Which folder does your agent work in?"),
      lede: t("Choose your project folder. AQT shows what it adds before it writes anything."),
      body: [W.problem ? frLine("failed", W.problem) : null, box],
      does: t("Saves a backup of each file before it changes it. Nothing is committed."), doesFirst: true,
      after: frQuiet(t("Connect a project later"), async () => { if (await markStep("project")) await advance(); }) });
  }
  async function afterConnect(done) {
    W.project = done.root;
    W.connected = (done.done || []).filter((id) => id !== "ui.project");
    W.hooks = claudeHooksIn(done);           // unticked at Connect: missing
    W.problem = "";
    // the hooks reach AQT through the aqt command: AQT installs its launcher where it can
    const command = ((S.setup && S.setup.checks) || []).find((c) => c.id === "command");
    if (command && command.result !== "ok" && command.can_apply) {
      try {
        const { status, data } = await post("/api/setup/apply", { check: "command" });
        W.commandProblem = status === 200 && data.ok ? null : commandProblem(data);
      } catch (error) { W.commandProblem = commandProblem({}); }
    }
    await checkBox();
  }
  // Can an observed session start here (GET /api/setup/box)? An older core without the route: assume yes and let
  // the start say what is missing.
  async function checkBox() {
    try { W.box = await api("/api/setup/box"); } catch (error) { W.box = { available: true, unknown: true }; }
    W.sub = !W.box.available && W.box.fix === "admin_prompt" ? "admin" : "start";
    draw();
  }

  // 3 Project (b): the admin step, explained first; one password dialog of the system follows.
  function adminScreen() {
    const out = h("div", { class: "fr-out", "aria-live": "polite" });
    const files = W.box.files || [];
    const tracer = files.find((file) => file.package === "strace");
    const helper = files.some((file) => file.path) || W.box.reason_code === "apparmor_userns";
    const install = frKey(t("Allow"), async () => {
      put(clear(out), frLine("running", t("Waiting for your password in the system dialog…")));
      let answer;
      try { answer = await post("/api/setup/box/fix", { allow: true }); }
      catch (error) { answer = { status: 0, data: { ok: false, message: String(error.message || error) } }; }
      const { status, data } = answer;
      W.box = status === 200 && data.ok ? { available: true, fixed: true }
        : { available: false, declined: true, fix: "admin_prompt", reason_code: data.reason_code || "", message: msgOf(data, "message") || data.details };
      W.sub = "start";
      draw();
    }, "lock");
    return frScreen({ step: "project", title: t("Allow AQT to set up session observation."),
      lede: [t("AQT runs your agent in a closed box (sandbox) and watches it from outside."),
        t("Your computer asks for your password once.")],
      body: out,
      does: [tracer ? t("Installs the tracer AQT uses to observe sessions.") : null,
        helper ? t("Installs a helper that lets AQT create the closed box.") : null],
      key: install,
      after: frQuiet(t("Skip: do not observe"), () => { W.box = { available: false, declined: true, fix: "admin_prompt", skipped: true }; W.sub = "start"; draw(); }),
      details: [tracer ? h("p", { class: "small", text: t("Installs the {package} package from your system’s package repositories.", { package: tracer.package }) }) : null,
        helper ? h("p", { class: "small", text: t("The helper is a copy of bubblewrap (bwrap) owned by root, with its own AppArmor rule that allows user namespaces.") }) : null,
        h("p", { class: "small", text: t("The dialog comes from polkit.") }),
        W.box && W.box.reason_code ? h("p", { class: "small muted break", text: `${t("Reason")}: ${W.box.reason_code}` }) : null] });
  }

  // 3 Project (c): what the agent may read, write and reach, then "Start Claude Code" (an observed session). Windows
  // observes without the closed box, as Sessions does; macOS and Windows use the words of Sessions and Settings.
  function startScreen() {
    const name = baseName(W.project);
    const platform = S.platform === "macos" || S.platform === "windows" ? S.platform : "linux";
    const observed = platform === "windows" || !W.box || W.box.available;
    const error = W.problem || (W.box?.declined && W.box.message);
    const out = h("div", { class: "fr-out break", "aria-live": "polite" }, error ? frLine("failed", error) : null);
    const login = h("div", { class: "cl-slot" });
    const start = async (observe) => {
      clear(login);
      put(clear(out), frLine("running", t("Opening a terminal…")));
      let answer;
      try { answer = await post("/api/sessions", observe ? { project: W.project, harness: "claude" } : { project: W.project, harness: "claude", observe: false }); }
      catch (error) { answer = { status: 0, data: { message: String(error.message || error) } }; }
      const { status, data } = answer;
      if (status >= 200 && status < 300 && data && SESSION_ID.test(String(data.id || ""))) {
        W.session = { id: data.id, observed: observe };
        W.problem = "";
        W.sub = "started";
        draw();
        return;
      }
      W.problem = `${t("Not started:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}`;
      put(clear(out), frLine("failed", W.problem));
    };
    const connected = h("p", { class: "fr-done-line" }, stateMark("finished"), h("span", { text: t("Connected: {project}.", { project: name }) }));
    const command = W.commandProblem ? h("div", { class: "fr-warn" }, frLine("failed", `${t("Agents can't reach AQT yet.")} ${W.commandProblem}`),
      frRaised(t("Try again"), "refresh", async () => {
        const { status, data } = await post("/api/setup/apply", { check: "command" });
        W.commandProblem = status === 200 && data.ok ? null : commandProblem(data);
        draw(false);
      })) : null;
    const reports = reportsSteps(W.hooks);
    const restart = noteLine([reports ? t("Already running Claude Code in this folder? Close it: a new start loads AQT's hooks.") : null,
      hookGapWords([[W.project, W.hooks]])].filter(Boolean).join(" "));
    const codex = harnessesOn(S.platform).includes("codex") ? h("p", { class: "rev" }, icon("info-circle", "s"),
      h("span", { text: t("Codex is observed too when AQT starts it. Held pages and change checks work for Claude Code only.") })) : null;
    if (!observed) {
      return frScreen({ step: "project", title: t("AQT records what Claude Code reports."),
        lede: [W.box.declined ? t("AQT needs this setup step to observe sessions.")
          : t("This computer cannot run the closed box that AQT watches agents in."),
        reports ? t("Its hooks still report each step. Such sessions show as “Not observed”.") : null],
        body: [connected, command, h("div", { class: "fr-alt" }, frRaised(t("Start Claude Code"), "player-play", () => start(false)),
          h("p", { class: "conseq", text: t("Opens a terminal with Claude Code in this folder, without the closed box.") })), restart, out],
        does: t("Programs, connections and file changes of such sessions are not recorded."),
        key: frKey(t("Continue"), async () => { if (await markStep("project")) await advance(); }),
        after: W.box.declined ? frQuiet(t("Try observation setup again"), checkBox) : null,
        details: [W.box.reason_code ? h("p", { class: "small muted break", text: `${t("Reason")}: ${W.box.reason_code}` }) : null,
          !W.box.declined && W.box.message ? h("p", { class: "small muted break", text: msgOf(W.box, "message") }) : null,
          h("p", { class: "small muted break", text: t("Project folder: {path}", { path: W.project }) })] });
    }
    const grant = (glyph, label, words) => h("div", { class: "fr-grant" }, icon(glyph), h("dt", { text: label }), h("dd", { text: words }));
    const linux = platform === "linux";
    const grants = linux ? h("div", { class: "screen au-screen fr-grants" }, h("p", { class: "legend", text: t("What Claude Code may do there") }),
      h("dl", {}, grant("pencil", t("Write"), t("This project and its linked Git data, Claude Code's own state, a download cache and temporary files.")),
        grant("eye", t("Read"), t("System programs, Claude Code, AQT's recorder and installed developer tools.")),
        grant("lock", t("Cannot see"), t("The rest of your home folder, SSH keys, passwords, browser data and local services.")),
        grant("world", t("Reach"), t("The internet, only through AQT. AQT notes every connection."))))
      : h("div", { class: "screen au-screen fr-grants" }, h("p", { class: "legend", text: t(platform === "windows" ? AW.watchesTitle : "What an observed session may use") }),
        h("dl", {}, defaultGrants(platform).map(([, label, glyph, items]) => grant(glyph, t(label), items.map((x) => t(x)).join(" · ")))));
    return frScreen({ step: "project", title: t("Start Claude Code in {project}, observed.", { project: name }),
      lede: linux ? [t("AQT opens a terminal with Claude Code in a closed box."), t("AQT records from outside what happens there.")]
        : t(startWords(platform), { project: name }),
      body: [connected, W.box && W.box.fixed ? h("p", { class: "fr-done-line" }, stateMark("finished"), h("span", { text: t("AQT can observe your agent now.") })) : null,
        command, grants, noteLine(t(JOURNAL_NOTE)), restart, codex, login, out],
      does: linux ? t("Records every program, connection and file change of the session. You find them under Sessions.")
        : t("Records the session until you close Claude Code. Closing AQT does not end it."),
      key: frKey(t("Start Claude Code"), async () => { if (await claudeLoginFirst("claude", login, () => start(true))) await start(true); }, "player-play"),
      after: frQuiet(t("Start it later"), async () => { if (await markStep("project")) await advance(); }),
      details: [h("p", { class: "small muted break", text: t("Project folder: {path}", { path: W.project }) }),
        linux ? h("p", { class: "small muted break", text: t("The box gives Claude Code write access to the project, linked Git worktree data, its own state, a download cache kept between observed sessions, and a temporary home and /tmp. It gives read access to /usr, /etc, /opt, Claude Code's installation, AQT's recorder and developer tools such as uv, Node and Rust. Extra folders use the access you chose for the project. The rest of your home folder, SSH and GnuPG keys, password stores, browser profiles, the desktop session and the Docker socket stay hidden.") }) : null,
        linux ? h("p", { class: "small muted break", text: t("The box uses bubblewrap (bwrap) and a private network. AQT's proxy records web connections and strace records programs.") })
          : platform === "windows" ? h("p", { class: "small muted break", text: t(AW.foldersWindows) }) : null] });
  }
  function startedScreen() {
    const observed = !W.session || W.session.observed;
    return frScreen({ step: "project", title: t("Claude Code opens in a terminal."),
      lede: observed ? [t("Work there as usual. AQT watches the session from outside."), t("Under Sessions you see what it did.")]
        : t("Work there as usual. AQT records what Claude Code reports."),
      does: observed ? t("Records the session until you close Claude Code. Closing AQT does not end it.") : t("Records what the hooks report."),
      key: frKey(t("Continue"), async () => { if (await markStep("project")) await advance(); }),
      after: W.session && SESSION_ID.test(String(W.session.id)) ? frQuiet(t("See what it does"), () => { S.activityFrom = WELCOME.path; go(sessionPath(W.session.id)); }) : null });
  }

  // 4 Practice: a labelled practice case through the same decision flow as a real hold.
  function practiceScreen() {
    const out = h("div", { class: "fr-out", "aria-live": "polite" }, W.problem ? frLine("failed", W.problem) : null);
    const send = frKey(t("Send me a practice case"), async () => {
      let answer;
      try { answer = await post("/api/setup/practice", {}); }
      catch (error) { answer = { status: 0, data: { message: String(error.message || error) } }; }
      const { status, data } = answer;
      if (status !== 200 || !data || !data.case_id) {
        W.problem = status === 404 ? t("This AQT core cannot send a practice case yet.")
          : `${t("Not sent:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}`;
        put(clear(out), frLine("failed", W.problem));
        return;
      }
      W.problem = "";
      S.practiceCase = caseIdOf(data.case_id);
      W.sent = Date.now();
      if (!APP) { go(casePath({ id: S.practiceCase })); return; }
      // A fast notification may already have opened the case.
      if (location.pathname === WELCOME.path) {
        W.sub = "wait";
        draw(false);
        try { await APP.invoke("hide_window"); } catch (error) { /* a case can still be opened from this screen */ }
      }
    }, "hand-stop");
    if (S.setupState?.practice_case) {
      return frScreen({ step: "try", title: t("Let's do one decision for practice."),
        lede: t("Choose either option and sign with your passphrase. Both are safe."),
        key: frKey(t("Open the practice case"), () => go(casePath({ id: S.practiceCase })), "hand-stop") });
    }
    return frScreen({ step: "try", title: t("Let's do one decision for practice."),
      lede: t("Nothing real is at stake. AQT holds back a sample web page, as it would a real one."),
      body: [h("div", { class: "screen au-screen fr-steps" }, h("ol", {},
        h("li", { text: APP ? t("AQT hides this window and sends you a notification.") : t("AQT opens the practice case on this page.") }),
        h("li", { text: APP ? t("Click the notification. The case opens with what happened.") : t("Read what happened and why it matters.") }),
        h("li", { text: t("Choose either option and sign with your passphrase. Both are safe.") }))), out],
      does: t("Records your signed decision with a practice label. It never counts as a real problem."),
      key: send,
      after: frQuiet(t("Skip the practice"), async () => { if (await markStep("try", { skip: true })) await advance(); }),
      details: h("p", { class: "small muted", text: t("The practice case is a held page (quarantine hold) with a practice marker. Nothing that looks for problems in the log counts records with this marker.") }) });
  }
  function waitScreen() {
    const late = Date.now() - W.sent >= PRACTICE_WAIT_MS;
    if (!late) setTimeout(() => { if (W.step === "try" && W.sub === "wait" && body.isConnected) draw(false); }, PRACTICE_WAIT_MS - (Date.now() - W.sent) + 50);
    return frScreen({ step: "try", title: t("Watch for the notification."),
      lede: t("The notification says Practice case. Click it to open the case."),
      body: [frLine(late ? "todo" : "running", late ? t("No notification? Then the tray icon is your signal.") : t("Waiting for you to open the case…")),
        late ? h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("The icon lights up when something needs you. Check that your system allows notifications from AQT.") })) : null],
      does: t("Waits for your decision. Nothing happens until you sign."),
      key: late ? frKey(t("Open the practice case"), () => go(casePath({ id: S.practiceCase })), "hand-stop") : null,
      details: S.practiceCase ? h("p", { class: "small muted break", text: t("Case {id}", { id: S.practiceCase }) }) : null });
  }

  // 5 Tray: the five icon states, two pre-set toggles, applied on the last key; then the window hides.
  function trayScreen() {
    const legend = h("ul", { class: "plate fr-tray" }, TRAY_STATES.map(([id, label, words]) => h("li", { class: "fr-tray-row" },
      h("span", { class: "fr-tray-icon" }, h("img", { src: `/static/tray-${id}.svg`, alt: "", width: "32", height: "32" })),
      h("span", { class: "row-main" }, h("span", { class: "row-title", text: t(label) }), h("span", { class: "row-sub", text: t(words) })))));
    const switches = h("div", { class: "fr-switches" });
    const out = h("div", { class: "fr-out", "aria-live": "polite" });
    // what the app offers (desktop_settings) or, in a browser, the core's autostart setting; read once, then drawn again
    if (W.desk === undefined) {
      W.desk = null;
      (APP ? desktopSettings() : api("/api/settings/autostart").then((x) => ({ core_autostart: x })))
        .then((x) => { W.desk = x || {}; }, () => { W.desk = {}; })
        .then(() => { if (W.step === "tray" && body.isConnected) draw(false); });
    }
    const d = W.desk;
    const coreAutostart = !APP && d?.core_autostart && d.core_autostart.available !== false;
    const rows = [];
    if (APP || coreAutostart) rows.push(["autostart", t("Start with your computer"), t("AQT starts hidden in the tray when you log in.")]);
    if (APP && d && "notifications" in d) rows.push(["notifications", t("Notifications"), t("AQT tells you once when an agent waits for you.")]);
    const drawSwitches = (focus) => {
      put(clear(switches), rows.map(([key, label, words]) => {
        const button = latch(label, W[key], true, () => { W[key] = !W[key]; drawSwitches(key); });
        button.dataset.key = key;
        return h("div", { class: "fr-switch" }, button, h("p", { class: "conseq", text: words }));
      }), APP && d && !("notifications" in d) ? h("p", { class: "rev" }, icon("bell", "s"), h("span", { text: t("Notifications are on. You can pause them from the tray menu.") })) : null);
      if (focus) switches.querySelector(`[data-key="${focus}"]`)?.focus();
    };
    drawSwitches();
    const tray = !APP || !d || d.tray !== false;
    const finish = frKey(APP ? (tray ? t("Hide to tray") : t("Finish and minimise")) : t("Open the Overview"), async () => {
      try {
        if (APP) await desktopSettings({ autostart: W.autostart, ...(d && "notifications" in d ? { notifications: W.notifications } : {}) });
        else if (coreAutostart) {
          const { status, data } = await post("/api/settings/autostart", { on: W.autostart });
          if (status !== 200) throw new Error(refusalWords(data.reason_code, data.reason_text) || msgOf(data, "message") || `HTTP ${status}`);
        }
      } catch (error) { put(clear(out), frLine("failed", `${t("Not saved:")} ${String(error.message || error)}`)); return; }
      if (!await markStep("tray")) return;
      go("/", true);
      if (APP) {
        toast(tray ? t("AQT keeps watching from the tray.") : t("AQT keeps watching from the taskbar."));
        setTimeout(() => { APP.invoke("hide_window").catch(() => {}); }, 1400);
      }
    }, null);
    if (!APP) {
      return frScreen({ step: "tray", title: t("You are set up."),
        lede: t("AQT records in the background. Open this page whenever you want to look."),
        body: [coversPart(), placesPart(), switches, out], does: t("Nothing more. When an agent waits for you, the Overview shows it."), key: finish,
        details: coversDetails() });
    }
    return frScreen({ step: "tray", title: tray ? t("AQT now waits in the tray.") : t("AQT now waits in the taskbar."),
      lede: tray ? t("Its small icon shows at a glance whether anything needs you. Each state has its own shape.")
        : t("This desktop shows no tray icons. AQT minimises instead and shows the count in its title."),
      body: [coversPart(), placesPart(), legend, switches, out],
      does: t("Saves both settings and hides this window. Click the icon to open AQT again."),
      key: finish,
      details: [h("p", { class: "small muted", text: t("Start with your computer uses your desktop's login items (autostart) and starts AQT with --hidden. Notifications respect your system's Do Not Disturb.") }),
        coversDetails()] });
  }

  draw();
}

// ---- Activity: what an agent did in a session AQT started and observed ----------------------------------------
// AQT starts Claude Code or Codex in a closed box and records from outside what runs in it: programs, connections,
// and changes in the folders it may write to. The header says how much was observed and what never is; below, the
// rows are the evidence, oldest first, read page by page and followed live while the session runs. The routes
// (activity contract): GET /api/sessions, /api/sessions/<id>, /api/sessions/<id>/events?after=&limit=&source=,
// POST /api/sessions {project, harness}, POST /api/sessions/<id>/stop. The words come from activity.js.
const EVENT_PAGE = 500;              // rows per request; more come with "Show the next"
const LIVE_MS = 2000;                // a running session is looked at again this often while its page is open
const LEVEL_WORDS = { full: "Full", partial: "Partly", none: "Not observed" };
const SOURCE_KEYS = [["", "All", null], ["program", "Programs", "programs"], ["connection", "Connections", "connections"],
  ["file", "File changes", "files"], ["reads", "Files read", "reads"], ["session", "Session", null]];
const SOURCE_GLYPH = { program: "terminal-2", connection: "world", file: "file-diff", reads: "file-text", session: "flag" };
const SOURCE_NAME = { program: "Program", connection: "Connection", file: "File change", reads: "File read", session: "Session" };
const ACT = { token: 0, id: null, source: "", events: [], next: null, loaded: false, session: null, open: new Set(), confirm: false,
  details: false, timer: null, nodes: {}, pins: [], pinsFor: null, reads: { keys: [], tried: [] }, readSums: new Map() };

function sessionApi(id, tail) {
  if (!SESSION_ID.test(String(id))) throw new Error(t("Unknown session"));
  return `/api/sessions/${encodeURIComponent(id)}${tail || ""}`;
}
function sessionPath(id) { return `/activity/${encodeURIComponent(id)}`; }
// The sessions of this core (S.sessions); null when the core has no session routes (an older core).
async function loadSessions() {
  try {
    const data = await api("/api/sessions");
    S.sessions = Array.isArray(data.sessions) ? data.sessions : [];
    S.codexFileLoginMissing = data.codex_file_login_missing === true;
    for (const hint of document.querySelectorAll(".act-codex-login")) hint.hidden = !S.codexFileLoginMissing;
  } catch (error) {
    if (error.status === 404 || error.status === 501) S.sessions = null;     // unreachable: keep what was known
  }
  return S.sessions;
}
function connectedProjects() { return (S.projects || []).map((p) => (typeof p === "string" ? p : p && !p.missing ? p.root : null)).filter(Boolean); }
// AQT's Claude Code hooks in a folder, from its claude.hooks check: the missing ones ([] when all are set), or null
// when the check did not run or could not say which are missing (shown as not checked, never as set up).
function claudeHooksIn(project) {
  const row = project && Array.isArray(project.checks) ? project.checks.find((c) => c && c.id === "claude.hooks") : null;
  if (row && row.result === "ok") return [];
  const missing = row && row.result === "fail" && row.data ? row.data.missing : null;
  return Array.isArray(missing) && missing.length ? missing : null;
}
// What the missing hooks stop, by tool: aqt-trail reports Claude Code's steps (both step hooks gone: none), aqt-quarantine
// checks the pages it fetches, aqt-change runs the change check when it finishes.
const HOOK_GAPS = {
  unchecked: "AQT has not checked its hooks for Claude Code in {project}.",
  steps: "AQT's hooks for Claude Code's steps are missing in {project}, so it reports no steps there.",
  part: "Some of AQT's hooks for Claude Code are missing in {project}, so the log misses part of each session there.",
  pages: "AQT's page check for Claude Code is missing in {project}, so pages it fetches there are not checked.",
  changes: "AQT's change check for Claude Code is missing in {project}, so it does not run when Claude Code finishes there.",
};
const HOOKS_ADD = "You can check and add them under More › Projects.";
function hookGaps(missing) {
  if (!Array.isArray(missing)) return ["unchecked"];
  const trail = missing.filter((m) => m && m.tool === "aqt-trail").map((m) => m.event);
  return [trail.includes("PreToolUse") && trail.includes("PostToolUse") ? "steps" : trail.length ? "part" : null,
    missing.some((m) => m && m.tool === "aqt-quarantine") ? "pages" : null,
    missing.some((m) => m && m.tool === "aqt-change") ? "changes" : null].filter(Boolean);
}
function reportsSteps(missing) { const gaps = hookGaps(missing); return !gaps.includes("unchecked") && !gaps.includes("steps"); }
// The gaps of some folders ([root, missing] pairs), one sentence per gap naming its folders, and where to fix them.
function hookGapWords(folders) {
  const lines = Object.keys(HOOK_GAPS).map((gap) => {
    const roots = folders.filter(([, missing]) => hookGaps(missing).includes(gap)).map(([root]) => baseName(root));
    return roots.length ? t(HOOK_GAPS[gap], { project: roots.join(", ") }) : null;
  }).filter(Boolean);
  return lines.length ? [...lines, t(HOOKS_ADD)].join(" ") : null;
}
const JOURNAL_NOTE = "AQT keeps a journal of each observed session on this computer, with program arguments and, depending on the file, its changes. It is not in the log export, and excerpt_chars = 0 limits excerpts in the log only, not this journal.";
function noteLine(words) { return h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: words })); }
// A folder connected from setup or Projects counts at once (Activity and Overview start keys), not only after a reload.
function rememberProject(root) { if (root && !connectedProjects().includes(root)) S.projects = [...(S.projects || []), root]; }
function sessionListKey(sessions) { return JSON.stringify(sessions?.map((s) => [s.id, s.state, s.counts, s.end_proof])); }

// numbers in the reader's language ("2,4 s", "0,05 s"), and the words of a [key, values] pair from activity.js (which
// rounds its numbers itself: durations to tenths, the Mac watcher's gap up to hundredths)
function fmtNum(value) { return typeof value === "number" ? value.toLocaleString(LANG === "de" ? "de-DE" : "en-US", { maximumFractionDigits: 2 }) : value; }
function tv(key, vars) { return t(key, Object.fromEntries(Object.entries(vars || {}).map(([k, v]) => [k, fmtNum(v)]))); }
function durationText(millis) { const words = durationWords(millis); return words ? tv(words[0], words[1]) : ""; }
function clock(iso, millis) {
  const d = new Date(iso);
  if (!iso || isNaN(d)) return "–";
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", ...(millis ? { fractionalSecondDigits: 3 } : {}) });
}
function dayTime(iso) {
  const d = new Date(iso);
  if (!iso || isNaN(d)) return "–";
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return t("today {time}", { time });
  return `${d.toLocaleDateString(LANG === "de" ? "de-DE" : "en-GB", { day: "numeric", month: "short" })} ${time}`;
}
function bytesText(n) {
  if (!Number.isFinite(n)) return "–";
  if (n < 1024) return `${fmtNum(n)} B`;
  return n < 1048576 ? `${fmtNum(Math.round(n / 102.4) / 10)} KB` : `${fmtNum(Math.round(n / 104857.6) / 10)} MB`;
}
function sessionTitle(s) { return t("{agent} in {project}", { agent: harnessName(s), project: baseName(s.project) }); }
function countsWords(c) {
  const counts = c || {};
  return [tn(counts.programs || 0, "1 program", "{n} programs", { n: num(counts.programs || 0) }),
    tn(counts.connections || 0, "1 connection", "{n} connections", { n: num(counts.connections || 0) }),
    tn(counts.files || 0, "1 file change", "{n} file changes", { n: num(counts.files || 0) }),
    Number.isFinite(counts.reads) ? tn(counts.reads, "1 file read", "{n} files read", { n: num(counts.reads) }) : null].filter(Boolean).join(" · ");
}
function stepsWords(c) {
  const n = (c && c.tools) || 0;
  return tn(n, "1 step reported", "{n} steps reported", { n: num(n) });
}
const LED_OF = { working: "working", finished: "finished", blocked: "blocked", warn: "warn", info: "info" };
function ledOf(tone) { return LED_OF[tone] || "off"; }
const MARK_OF = { working: "working", blocked: "blocked", finished: "finished" };

// A session as a row (Overview › In progress, Activity): its state, agent and project, how long, what it did.
function sessionRow(s, from) {
  const state = stateWords(s);
  const level = observedLevel(s);
  const when = state.state === "running" ? t(level === "none" ? "running for {duration}" : "observed for {duration}", { duration: durationText(state.duration) })
    : state.state === "lost" ? `${dayTime(s.started)} · ${t("observation lost")}` : `${dayTime(s.started)} · ${durationText(state.duration)}`;
  const row = h("button", { class: "row case-line", type: "button", "data-id": `session:${s.id}` },
    stateMark(MARK_OF[state.tone] || "later"),
    h("span", { class: "row-main" }, h("span", { class: "row-title", text: sessionTitle(s) }),
      h("span", { class: "row-sub", text: `${when} · ${level === "none" ? stepsWords(s.counts) : countsWords(s.counts)}` })),
    h("span", { class: "row-end" }, h("span", { class: `act-level ${level}`, title: t(observedWords(s).stamp), text: t(LEVEL_WORDS[level]) }), icon("chevron-right")));
  row.addEventListener("click", () => { S.lastRow = `session:${s.id}`; S.activityFrom = from; go(sessionPath(s.id)); });
  return h("li", {}, row);
}

// The start keys: one per agent, for one project (Projects) or the connected projects (a chooser when several).
// Starting needs a person: a read-only window says why the keys are off.
let startCount = 0;
function startModule({ project } = {}) {
  const can = !!(S.mode && S.mode.decisions);
  const projects = project ? [project] : connectedProjects();
  const box = h("div", { class: "module act-start" });
  if (!projects.length) {
    return put(box, h("p", { class: "conseq", text: t("Connect a project first: AQT starts the agent in a project folder.") }),
      h("p", { class: "act-start-link" }, link(t("Projects"), "/projects")));
  }
  let chosen = projects[0];
  const conseq = h("p", { class: "conseq" });
  const say = () => { conseq.textContent = vis(t(startWords(S.platform), { project: baseName(chosen) })); };
  say();
  const out = h("div", { class: "act-start-out", "aria-live": "polite" });
  const login = h("div", { class: "cl-slot" });
  const keys = harnessesOn(S.platform).map((harness) => {
    const key = h("button", { class: "key wide", type: "button", disabled: !can },
      icon("player-play"), h("span", { class: "key-words", text: t(START_KEYS[harness]) }));
    key.addEventListener("click", async () => {
      key.disabled = true;
      clear(login);
      const now = await claudeLoginFirst(harness, login, () => startSession(chosen, harness, key, out));
      if (key.isConnected) key.disabled = !can;
      if (now) await startSession(chosen, harness, key, out);
    });
    return key;
  });
  let pick = null;
  if (projects.length > 1) {
    const id = `act-project-${++startCount}`;
    // the folder's name; the whole path only where two folders share a name
    const named = (p) => projects.filter((x) => baseName(x) === baseName(p)).length > 1 ? p : baseName(p);
    const select = h("select", { id, class: "act-select" }, projects.map((p) => h("option", { value: p, text: named(p), title: p })));
    select.addEventListener("change", () => { chosen = select.value; say(); });
    pick = h("div", { class: "act-pick" }, h("label", { for: id, text: t("Project") }), select);
  }
  const codexLogin = S.platform === "macos" && can ? h("p", { class: "conseq act-codex-login", hidden: !S.codexFileLoginMissing,
    text: t("AQT's box hides the Keychain. For a file-based Codex sign-in, run {command} in Terminal.",
      { command: "codex -c cli_auth_credentials_store=file login" }) }) : null;
  const observedOnce = (S.sessions || []).some((x) => x && x.observed && x.observed !== "none");
  return put(box, pick, codexLogin, h("div", { class: "act-start-keys" }, keys), conseq, observedOnce ? null : noteLine(t(JOURNAL_NOTE)),
    can ? null : h("p", { class: "rev" }, icon("lock"), h("span", {}, `${t("Read-only")}. `, t("Open AQT yourself to start a session."))),
    login, out);
}
async function startSession(project, harness, key, out) {
  key.disabled = true;
  clear(out);
  try {
    const { status, data } = await post("/api/sessions", { project, harness });
    if (status >= 200 && status < 300 && data && SESSION_ID.test(String(data.id || ""))) {
      toast(t("{agent} opens in a terminal. AQT observes it.", { agent: HARNESSES[harness] }));
      await refresh().catch(() => null);
      S.activityFrom = location.pathname === "/" ? "/" : location.pathname === "/projects" ? "/projects" : "/sessions";
      go(sessionPath(data.id));
      return;
    }
    const why = refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`;
    put(out, h("p", { class: "result refused", text: `${t("Not started:")} ${why}` }));
  } catch (error) {
    put(out, errorBox(error));
  } finally { if (key.isConnected) key.disabled = !(S.mode && S.mode.decisions); }
}

// macOS: Claude Code's sign-in for AQT's box (GET /api/settings/claude-login {saved}; POST it with {token}, POST …/remove,
// POST …/terminal). The box keeps the Keychain closed, and Claude Code saves a /login only there, so /login fails in the
// box. A token from `claude setup-token`, run once outside the box, signs it in instead; the core keeps it in the
// Keychain. The page sends the token once and keeps no copy: the field is emptied at once, and no answer contains it.
const SETUP_TOKEN = "claude setup-token";
// true or false; null when it is not known (an older core, or the Keychain did not answer)
async function claudeLoginSaved() {
  try { const data = await api("/api/settings/claude-login"); return typeof data.saved === "boolean" ? data.saved : null; }
  catch (error) { return null; }
}
function answerWhy(status, data) { return refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`; }
let loginCount = 0;
// The two steps: run claude setup-token in Terminal (a key opens it there, outside the box; the command to copy is
// beside it), then paste the token. onSaved runs once the core has saved it.
function claudeLoginSteps({ saveLabel, onSaved }) {
  const can = !!(S.mode && S.mode.decisions);
  const n = ++loginCount;
  const out = h("div", { class: "cl-out", "aria-live": "polite" });
  const refused = (words) => put(clear(out), h("p", { class: "result refused", text: words }));
  const terminal = h("button", { class: "key", type: "button", disabled: !can }, icon("terminal-2"), h("span", { text: t("Open Terminal") }));
  terminal.addEventListener("click", async () => {
    terminal.disabled = true;
    try {
      const { status, data } = await post("/api/settings/claude-login/terminal", {});
      if (status === 200 && data && data.ok !== false) put(clear(out), h("p", { class: "result ok", role: "status", text: t("Terminal opens. Sign in in your browser, then copy the token.") }));
      else refused(`${t("Terminal did not open:")} ${answerWhy(status, data)} ${t("Copy the command and run it yourself.")}`);
    } catch (error) { refused(String(error.message || error)); }
    finally { if (terminal.isConnected) terminal.disabled = !can; }
  });
  const fieldId = `claude-token-${n}`;
  const field = h("input", { id: fieldId, class: "cl-token", type: "password", autocomplete: "off", spellcheck: "false", autocapitalize: "off",
    "aria-describedby": `claude-token-hint-${n}`, disabled: !can });
  const save = h("button", { class: "key", type: "button", disabled: !can }, icon("key"), h("span", { text: saveLabel }));
  const send = async () => {
    const token = field.value.replace(/\s+/g, "");      // a terminal may wrap the token across lines
    field.value = "";                         // the page keeps no copy, whatever the answer
    if (!token) { refused(t("Paste the token first.")); field.focus(); return; }
    save.disabled = true;
    let answer;
    try { answer = await post("/api/settings/claude-login", { token }); }
    catch (error) { answer = { status: 0, data: { message: String(error.message || error) } }; }
    finally { if (save.isConnected) save.disabled = !can; }
    if (answer.status === 200 && answer.data && answer.data.ok !== false) { clear(out); await onSaved(); return; }
    refused(`${t("Not saved:")} ${answerWhy(answer.status, answer.data)}`);
    field.focus();
  };
  save.addEventListener("click", send);
  field.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); send(); } });
  return h("div", { class: "cl-steps-box" },
    h("ol", { class: "cl-steps" },
      h("li", {}, h("p", { class: "cl-step", text: t("Run this command in Terminal. It opens your browser to sign in, then shows a token. Copy it.") }),
        h("div", { class: "cl-row" }, terminal, commandLine(SETUP_TOKEN))),
      h("li", {}, h("label", { class: "cl-step", for: fieldId, text: t("Paste the token here.") }),
        h("div", { class: "cl-row" }, field, save),
        h("p", { class: "cl-hint", id: `claude-token-hint-${n}`, text: t("AQT keeps it in your Keychain and gives it only to Claude Code in the box. Your login outside the box stays as it is.") }))),
    out);
}
// Before an observed Claude Code start on a Mac: without the box sign-in, its steps come first, with a way to start
// anyway. Resolves true when the caller starts now; otherwise the steps stand in `slot` (not a live region: the focus
// moves to their heading) and start from there.
async function claudeLoginFirst(harness, slot, start) {
  if (S.platform !== "macos" || harness !== "claude" || (await claudeLoginSaved()) !== false) return true;
  const go = () => { clear(slot); return start(); };
  const titleId = `claude-login-${++loginCount}`;
  const title = h("h3", { class: "cl-title", id: titleId, tabindex: "-1", text: t("First, sign Claude Code in for the box") });
  const anyway = h("button", { class: "tbtn", type: "button", text: t("Start without it") });
  anyway.addEventListener("click", go);
  put(clear(slot), h("section", { class: "cl-panel", "aria-labelledby": titleId },
    h("div", { class: "cl-head" }, icon("key"), title),
    h("p", { class: "cl-why", text: t("The box keeps your Keychain closed, so Claude Code cannot log in there. Give it a sign-in token once. AQT keeps it in your Keychain.") }),
    claudeLoginSteps({ saveLabel: t("Save and start"), onSaved: async () => { toast(t("Saved in your Keychain.")); await go(); } }),
    h("div", { class: "cl-anyway" }, anyway, h("span", { class: "cl-hint", text: t("Claude Code then asks you to log in. In the box that login cannot be saved.") }))));
  title.focus();
  return false;
}
// Settings › Observation on a Mac: the box sign-in, saved (since when) or not, with Replace and Remove. An older core
// without the route shows no row; a Keychain that does not answer says so and offers no paste field, as if nothing
// were saved.
async function claudeLoginSetting() {
  const can = !!(S.mode && S.mode.decisions);
  let state = null;           // {saved, saved_at} or the error
  const load = async () => { state = await api("/api/settings/claude-login").catch((error) => error); };
  await load();
  if (state instanceof Error && (state.status === 404 || state.status === 501)) return null;
  const control = h("span");
  const body = h("div", { class: "cl-setting" });
  const out = h("div", { "aria-live": "polite" });
  const said = (ok, words) => put(clear(out), h("p", { class: `result ${ok ? "ok" : "refused"}`, role: ok ? "status" : null, text: words }));
  const savedOn = (iso) => {
    const d = new Date(iso || "");
    return isNaN(d) ? null : d.toLocaleDateString(LANG === "de" ? "de-DE" : "en-GB", { day: "numeric", month: "long", year: "numeric" });
  };
  const draw = (replacing) => {
    if (state instanceof Error) {
      put(clear(control), lampWord("blocked", t("Keychain not available")));
      const again = wideKey(t("Try again"), "refresh", async () => { await load(); clear(out); draw(false); });
      put(clear(body), h("p", { class: "result refused", text: msgOf(state.data, "message") || state.message }), h("div", { class: "setting-keys cl-keys" }, again));
      return;
    }
    const saved = state.saved === true;
    const date = saved ? savedOn(state.saved_at) : null;
    put(clear(control), lampWord(saved ? "finished" : "off", saved ? t("Saved in your Keychain") : t("Not set")));
    if (saved && !replacing) {
      put(clear(body), h("p", { class: "setting-effect", text: t("Claude Code in the box signs in with the token in your Keychain. Your login outside the box stays as it is.") }),
        h("p", { class: "cl-hint", text: date ? t("Saved on {date}. A token from claude setup-token lasts one year.", { date }) : t("A token from claude setup-token lasts one year.") }),
        h("p", { class: "cl-hint", text: t("To renew it, run claude setup-token again and replace it here, then start a new session. /login in the box cannot save a sign-in.") }),
        h("p", { class: "cl-hint", text: t("With this token, Remote Control and claude.ai connectors are not available in the box.") }));
      const replace = wideKey(t("Replace token…"), "refresh", () => { clear(out); draw(true); body.querySelector("button.key")?.focus(); });
      const remove = wideKey(t("Remove token"), "x", async () => {
        const { status, data } = await post("/api/settings/claude-login/remove", {});
        if (status !== 200 || !data || data.ok === false) { said(false, `${t("Not removed:")} ${answerWhy(status, data)}`); return; }
        state = { saved: false, saved_at: null };
        draw(false);
        said(true, t("Removed from your Keychain. The next observed start asks for a token again."));
      });
      replace.disabled = remove.disabled = !can;
      put(body, h("div", { class: "setting-keys cl-keys" }, replace, remove));
      return;
    }
    put(clear(body), h("p", { class: "setting-effect", text: t("The box keeps your Keychain closed, so Claude Code cannot log in there. Give it a sign-in token once.") }),
      claudeLoginSteps({ saveLabel: t("Save"), onSaved: async () => {
        await load();
        if (state instanceof Error) state = { saved: true, saved_at: null };
        draw(false);
        said(true, t("Saved in your Keychain. Claude Code in the box signs in with it from the next start."));
      } }),
      replacing ? h("p", { class: "cl-anyway" }, frQuiet(t("Keep the saved token"), () => { draw(false); body.querySelector("button.key")?.focus(); })) : null);
  };
  draw(false);
  return settingsPlate(t("Claude Code sign-in for the box"), settingRow({ id: "claude-login", label: t("Claude Code sign-in for the box"), control, more: [body, out] }));
}

// /sessions: what your agents did. Start a session, the running ones, the past ones (newest first) with the log check:
// AQT writes the hash of each session log to the log when the session ends, and the check compares the two now.
const CHECK_WORDS_LOG = { match: ["finished", "Log matches the record"], differs: ["blocked", "Log changed after AQT recorded it"],
  running: ["working", "Checked when it ends"], pending: ["later", "Waiting for acceptance"],
  not_recorded: ["later", "Not in the log yet"], no_log: ["off", "No session log: started outside AQT"] };
async function renderSessions(main, reload = true) {
  if (reload) await loadSessions();
  const out = h("div", { class: "col overview act-list" });
  put(clear(main), out);
  put(out, h("p", { class: "act-lede", text: t("What your agents did. Observed sessions show programs, connections and file changes; the others only what the agent reported.") }));
  if (S.sessions === null) {
    put(out, empty(t("This AQT core cannot observe sessions."), t("Update AQT on this computer to start observed sessions.")));
    return;
  }
  put(out, h("h2", { class: "legend", text: t("Start an agent, observed") }), startModule());
  const running = S.sessions.filter((s) => s.state === "running");
  const past = S.sessions.filter((s) => s.state !== "running");
  if (running.length) put(out, h("section", { class: "group" }, h("h2", { class: "legend", text: t("In progress") }),
    h("ul", { class: "plate queue", "aria-label": t("In progress") }, running.map((s) => sessionRow(s, "/sessions")))));
  const list = past.length ? h("ul", { class: "plate queue", "aria-label": t("Past sessions") }, past.map((s) => sessionRow(s, "/sessions"))) : null;
  put(out, h("section", { class: "group" }, h("h2", { class: "legend", text: t("Past sessions") }),
    list || h("p", { class: "act-empty", text: t("No session yet.") }),
    list ? h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("AQT writes the hash of each session log to the log. The log check compares the two now.") })) : null));
  if (list) {
    const rows = [...list.querySelectorAll("button.case-line")];
    past.forEach((s, i) => {
      const line = h("span", { class: "row-check" }, lampWord("off", t("Checking the log…")));
      rows[i]?.querySelector(".row-main")?.appendChild(line);
      api(sessionApi(s.id, "/check")).then((c) => {
        const [tone, words] = CHECK_WORDS_LOG[c.state] || ["off", c.state];
        put(clear(line), lampWord(tone, t(words)));
      }).catch(() => put(clear(line), lampWord("off", t("The log check did not run."))));
    });
  }
  put(out, h("div", { class: "foot", "aria-hidden": "true" }, h("div", { class: "grille" })));
  if (S.lastRow) [...out.querySelectorAll("button.case-line")].find((b) => b.dataset.id === S.lastRow)?.focus({ preventScroll: false });
}

// /activity/<id>: one session. The summary (state, what was observed, what the box allowed) and the rows.
async function renderSession(main) {
  let id;
  try { id = decodeURIComponent(location.pathname.slice("/activity/".length)); } catch (e) { id = ""; }
  if (!SESSION_ID.test(id)) { put(clear(main), empty(t("Unknown session"), id)); return; }
  const token = ++ACT.token;
  clearTimeout(ACT.timer);
  if (ACT.id !== id) Object.assign(ACT, { id, source: "", events: [], next: null, loaded: false, session: null, open: new Set(), confirm: false, details: false, pins: [] });
  const session = await api(sessionApi(id));
  if (token !== ACT.token) return;
  if (!ACT.loaded) await loadEvents(token, 0);
  else if (ACT.session?.log_hash !== session.log_hash || session.observed === "none") await reloadEvents(token);
  if (token !== ACT.token) return;
  ACT.session = session;
  await loadPins(token).catch(() => { ACT.pins = []; });
  if (token !== ACT.token) return;
  drawSession(main);
  document.title = vis(`${sessionTitle(session)} · ${t("AQT quality desk")}`);
  livePoll(token);
}
function eventPage(after) {
  const q = new URLSearchParams({ after: String(after || 0), limit: String(EVENT_PAGE) });
  if (ACT.source) q.set("source", ACT.source);
  return api(sessionApi(ACT.id, `/events?${q}`));
}
async function loadEvents(token, after) {
  const data = await eventPage(after);
  if (token !== ACT.token) return 0;
  const before = ACT.events.length;
  ACT.events = mergeEvents(ACT.events, data.events);
  ACT.next = data.next === undefined || data.next === null ? null : data.next;
  ACT.loaded = true;
  return ACT.events.length - before;
}
// Existing rows can gain an exit code or revert to the starting file state.
async function reloadEvents(token) {
  const pages = Math.max(1, Math.ceil(ACT.events.length / EVENT_PAGE));
  const events = [];
  let next = 0;
  for (let i = 0; i < pages && next !== null; i++) {
    const data = await eventPage(next);
    if (token !== ACT.token) return;
    events.push(...(data.events || []));
    next = data.next ?? null;
  }
  ACT.events = events;
  ACT.next = next;
}
// Look again while the session runs or its end proof is pending and the window is visible.
function livePoll(token) {
  clearTimeout(ACT.timer);
  if (!ACT.session || (ACT.session.state !== "running" && ACT.session.end_proof !== "pending")) return;
  ACT.timer = setTimeout(async () => {
    if (token !== ACT.token || !location.pathname.startsWith("/activity/")) return;
    if (document.visibilityState !== "hidden") await pollOnce(token).catch(() => null);
    livePoll(token);
  }, LIVE_MS);
}
const coreOf = (s) => JSON.stringify([s.state, s.ended, s.end_reason, s.observed, s.coverage, s.grants, s.notes, s.origin, s.own_mounts, s.end_proof]);
async function pollOnce(token) {
  if (ACT.polling === token) return;
  ACT.polling = token;
  try {
    await refreshSession(token);
  } finally {
    if (ACT.polling === token) ACT.polling = null;
  }
}
async function refreshSession(token) {
  const before = ACT.session;
  const session = await api(sessionApi(ACT.id));
  if (token !== ACT.token) return;
  let journalChanged = before.log_hash !== session.log_hash;
  if (journalChanged) await reloadEvents(token);
  else if (session.observed === "none") {
    // The agent's account comes from the trail. Its updates do not change the session journal hash.
    const previous = ACT.events;
    await reloadEvents(token);
    journalChanged = JSON.stringify(previous) !== JSON.stringify(ACT.events);
  }
  if (token !== ACT.token) return;
  ACT.session = session;
  if (journalChanged) await loadPins(token).catch(() => null);
  if (token !== ACT.token) return;
  const changed = coreOf(before) !== coreOf(session);
  const counted = JSON.stringify(before.counts) !== JSON.stringify(session.counts);
  if (changed) drawSummary();
  else {
    if (ACT.nodes.duration) ACT.nodes.duration.textContent = vis(durationText(stateWords(session).duration));
    for (const lamp of observedWords(session).lamps) {
      const node = ACT.nodes.counts && ACT.nodes.counts[lamp.id];
      if (node) node.textContent = vis(lamp.count === null ? "–" : num(lamp.count));
    }
  }
  if (journalChanged || changed || counted) drawLog();
}
if (APP) window.aqtSessions = () => {        // the desktop app: a session started, ended or was lost
  refresh().catch(() => {});
  if (S.page === "session" && ACT.session) pollOnce(ACT.token).catch(() => {});
};

function drawSession(main) {
  const summary = h("div", { class: "act-summary" });
  const log = h("section", { class: "act-log", "aria-labelledby": "act-log-legend" });
  ACT.nodes = { main, summary, log, counts: {} };
  put(clear(main), h("article", { class: "col act-view", "aria-labelledby": "case-sentence" }, h("div", { class: "act-grid" }, summary, log)));
  drawSummary();
  drawLog();
}
function drawSummary() {
  const s = ACT.session;
  const box = ACT.nodes.summary;
  if (!s || !box) return;
  const active = document.activeElement;
  const focus = active && box.contains(active) ? active.dataset.focus : null;
  const state = stateWords(s);
  const o = observedWords(s);
  put(clear(box),
    h("p", { class: "kind" }, stateMark(MARK_OF[state.tone] || "later"),
      h("span", { text: `${o.level === "none" ? t("Agent session") : t("Observed session")} · ${dayTime(s.started)}` })),
    h("h1", { class: "sentence", id: "case-sentence", tabindex: "-1", text: sessionTitle(s) }),
    statePart(s, state),
    seenPart(s),
    observedScreen(s, o),
    o.level === "none" ? null : boxPart(s, o),
    detailsPart(s, o));
  if (focus) box.querySelector(`[data-focus="${focus}"]`)?.focus({ preventScroll: true });
}
// A lost observation (Needs you) or a session that was not observed (For later) leaves the queue once a person marked it
// as seen; it stays under Sessions, and the mark is recorded under the person's ID.
function seenPart(s) {
  if (!(S.overview && S.overview.needs || []).some((n) => n.id === `activity:${s.id}`)) return null;
  const can = !!(S.mode && S.mode.decisions);
  const out = h("div", { "aria-live": "polite" });
  const key = wideKey(t("Mark as seen"), "check", async () => {
    const { status, data } = await post(sessionApi(s.id, "/seen"), {});
    if (status >= 200 && status < 300 && data && data.ok !== false) {
      toast(t("Marked as seen. The session stays under Sessions."));
      await refresh().catch(() => null);
      drawSummary();
      return;
    }
    put(clear(out), h("p", { class: "result refused", text: `${t("Not done:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
  });
  key.dataset.focus = "seen";
  key.disabled = !can;
  return h("div", { class: "module act-seen" }, key,
    h("p", { class: "conseq", text: t("It leaves Needs you; the session stays under Sessions. Recorded under your ID.") }),
    can ? null : h("p", { class: "rev" }, icon("lock", "s"), h("span", { text: t("Read-only: open AQT yourself to mark it.") })), out);
}
// The state: running since, ended, or lost, with how long and why; a running session can be stopped.
function statePart(s, state) {
  const duration = h("span", { class: "act-dur", text: durationText(state.duration) });
  if (state.state === "running") ACT.nodes.duration = duration;
  const reason = state.reason ? (state.reason.words ? t(state.reason.words) : state.reason.raw) : null;
  return h("div", { class: `act-state ${state.state}` },
    h("p", { class: "act-state-line" }, h("span", { class: `led ${ledOf(state.tone)}` }),
      h("span", { class: "act-state-words", text: t(state.words, { time: clock(state.time) }) }), duration),
    reason ? h("p", { class: "act-reason", text: reason }) : null,
    state.note ? h("p", { class: "act-reason", text: t(state.note) }) : null,
    s.end_proof === "pending" ? h("p", { class: "act-reason", text: t("Waiting for acceptance") }) : null,
    state.state === "running" && (observedLevel(s) !== "none" || startedByAqt(s)) ? stopPart(s) : null);
}
function stopPart(s) {
  const can = !!(S.mode && S.mode.decisions);
  const out = h("div", { "aria-live": "polite" });
  const agent = harnessName(s);
  if (!ACT.confirm) {
    const key = h("button", { class: "key wide", type: "button", disabled: !can, "data-focus": "stop" }, icon("player-stop"),
      h("span", { class: "key-words", text: t("Stop this session") }));
    key.addEventListener("click", () => { ACT.confirm = true; drawSummary(); ACT.nodes.summary.querySelector(".act-ask")?.focus(); });
    return h("div", { class: "act-stop" }, key,
      h("p", { class: "conseq", text: t(observedLevel(s) === "none" ? "Ends {agent}. Work the agent has not saved is lost."
        : platformOf(s) === "windows" ? AW.stopWindows : "Ends {agent} and every program it started, background jobs too. Work the agent has not saved is lost.", { agent }) }),
      can ? null : h("p", { class: "rev" }, icon("lock"), h("span", {}, `${t("Read-only")}. `, t("Open AQT yourself to stop it."))), out);
  }
  // the second step: a question, the key that stops, and Cancel; nothing has the focus but the question
  const yes = h("button", { class: "key wide act-danger", type: "button", "data-focus": "stop-now" }, icon("player-stop"),
    h("span", { class: "key-words", text: t("Stop now") }));
  yes.addEventListener("click", () => stopSession(s, yes, out));
  const no = h("button", { class: "tbtn", type: "button", text: t("Cancel"), "data-focus": "stop-cancel" });
  no.addEventListener("click", () => { ACT.confirm = false; drawSummary(); ACT.nodes.summary.querySelector('[data-focus="stop"]')?.focus(); });
  return h("div", { class: "act-stop act-confirm" },
    h("p", { class: "act-ask", tabindex: "-1", text: t("Stop {agent} and everything it started?", { agent }) }), yes, h("div", { class: "after" }, no), out);
}
async function stopSession(s, key, out) {
  key.disabled = true;
  try {
    const { status, data } = await post(sessionApi(s.id, "/stop"), {});
    if (status >= 200 && status < 300) {
      ACT.confirm = false;
      toast(t("The session was stopped."));
      await pollOnce(ACT.token);
      refresh().catch(() => null);
      return;
    }
    put(clear(out), h("p", { class: "result refused", text: `${t("Not stopped:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
  } catch (error) {
    put(clear(out), errorBox(error));
  } finally { if (key.isConnected) key.disabled = false; }
}
// What was observed, in a screen: the stamp, the sentence, a lamp per source, what is missing, what is never shown.
// A session AQT did not observe says so first, what its rows are, and how the next start can be observed.
function observedScreen(s, o) {
  const lamps = o.lamps.map((lamp) => {
    const count = h("span", { class: "act-lamp-count", text: lamp.count === null ? "–" : num(lamp.count) });
    ACT.nodes.counts[lamp.id] = count;
    return h("li", { class: "act-lamp" }, h("span", { class: `led ${ledOf(lamp.tone)}` }), h("span", { class: "act-lamp-label", text: t(lamp.label) }),
      h("span", { class: `act-lamp-cov ${lamp.coverage}`, text: t(lamp.word) }), count);
  });
  const [head, ...rest] = t(o.notShown).split(": ");
  const next = o.level === "none" && !startedByAqt(s) && observesEveryStart(S.platform)
    ? h("p", { class: "act-none-next" }, h("button", { class: "tbtn", type: "button", "data-focus": "observe-every",
      onclick: () => go("/settings#observation") }, icon("eye"), h("span", { text: t("Observe every start…") }))) : null;
  return h("div", { class: `screen au-screen act-observed ${o.level}` },
    h("p", { class: "act-stamp" }, icon(o.level === "none" ? "eye-off" : "eye"),
      h("span", { text: o.until ? `${t(o.stamp)} · ${t("until {time}", { time: clock(o.until) })}` : t(o.stamp) }),
      h("span", { class: `led ${o.level === "full" ? "finished" : o.level === "partial" ? "warn" : "off"}` })),
    h("p", { class: "act-title", text: t(o.title) }),
    o.what ? h("p", { class: "act-what-all", text: [tv(o.what, o.whatVars), o.programsLine ? tv(o.programsLine[0], o.programsLine[1]) : null,
      o.whatFiles ? t(o.whatFiles) : null].filter(Boolean).join(" ") }) : null,
    lamps.length ? h("ul", { class: "act-lamps", "aria-label": t("What AQT recorded") }, lamps) : null,
    o.readsNote ? h("p", { class: "act-reads-note" }, icon("info-circle", "s"), h("span", { text: t(o.readsNote) })) : null,
    limitsList(o),
    h("p", { class: "act-not-shown" }, rest.length ? [h("strong", { text: `${head}:` }), ` ${rest.join(": ")}`] : head),
    o.notShownMore ? headed("act-not-shown act-not-shown-more", t(o.notShownMore)) : null,
    next);
}
// The amber lines: what each incomplete source misses, each socket an outside program opened where the agent could
// reach it, and a socket check that did not run.
// "Also not shown: …" with its head in bold, like "Not shown".
function headed(cls, text) {
  const [head, ...rest] = text.split(": ");
  return h("p", { class: cls }, rest.length ? [h("strong", { text: `${head}:` }), ` ${rest.join(": ")}`] : head);
}
function limitsList(o) {
  const lines = [o.ownMount ? t(AW.ownMount, { program: o.ownMount.program, time: o.ownMount.t ? clock(o.ownMount.t) : "–" }) : null,
    ...o.limits.map((x) => (Array.isArray(x) ? tv(x[0], x[1]) : t(x))),
    ...o.lateSockets.map((x) => t(AW.lateSocket, { path: x.path, time: x.since ? clock(x.since) : "–" })),
    o.socketCheckOff ? t(AW.socketCheckOff) : null, o.membershipTree ? t(o.membershipTree) : null].filter(Boolean);
  return lines.length ? h("ul", { class: "act-limits" }, lines.map((x) => h("li", {}, icon("alert-triangle"), h("span", { text: x })))) : null;
}
// A grant in words: the names of what the box allowed (paths only under Details); a log before A2 has paths.
function grantText(item) {
  if (item.raw) return t(item.text);
  if (!item.words) return item.text;
  return t(item.words, { ...item.vars, tools: (item.tools || []).map((x) => t(x)).join(", ") });
}
// What the box allowed: one line per kind of access, names only; "Allow a folder…" leads to the project's folders.
function boxPart(s, o) {
  if (!o.contained) return watchedPart(s, o);
  const lines = grantLines(s);
  if (!lines.length) return null;
  const legacy = lines.some((line) => line.items.some((item) => item.raw));
  const allow = s.project && !legacy ? h("div", { class: "act-allow" },
    h("button", { class: "tbtn", type: "button", "data-focus": "allow", onclick: () => openProjectOf(s.project, true) },
      icon("folder-plus"), h("span", { text: t("Allow a folder…") })),
    h("span", { class: "act-allow-when", text: t("For the next session in {project}.", { project: baseName(s.project) }) })) : null;
  return h("section", { class: "block act-box" }, h("h2", { class: "legend", text: t(o.boxTitle) }),
    h("dl", { class: `act-grants${legacy ? " legacy" : ""}` }, lines.map((line) => [
      h("dt", {}, icon(line.glyph), h("span", { text: t(line.label) })),
      h("dd", {}, line.items.map((item, i) => [i ? " · " : "", item.byUser
        ? h("span", { class: "act-by-you", text: grantText(item) }) : grantText(item)]))])),
    legacy && o.network ? h("p", { class: "rev" }, icon("world"), h("span", { text: t(o.network) })) : null,
    o.filesNote ? h("p", { class: "rev" }, icon("file-diff"), h("span", { text: t(o.filesNote) })) : null,
    allow);
}
// Windows: no box. The folders whose files AQT compares, and plainly what the agent can do beyond them.
function watchedPart(s, o) {
  const agent = harnessName(s);
  const items = o.watched.length ? o.watched.map((item) => (item.words ? t(item.words, item.vars) : item.text)).join(" · ")
    : t(AW.w_default, { agent });
  return h("section", { class: "block act-box watched" }, h("h2", { class: "legend", text: t(o.boxTitle) }),
    h("dl", { class: "act-grants" },
      h("dt", {}, icon("eye"), h("span", { text: t(AW.line_watched) })), h("dd", { text: items }),
      h("dt", {}, icon("alert-triangle"), h("span", { text: t(AW.line_not_contained) })), h("dd", { class: "act-not-contained", text: t(AW.notContained) })),
    o.filesNote ? h("p", { class: "rev" }, icon("file-diff"), h("span", { text: t(o.filesNote) })) : null);
}
function detailsPart(s, o) {
  const lines = grantLines(s).filter((line) => line.items.some((item) => item.paths && item.paths.length));
  const notes = grantNotes(s).filter((note) => note.code !== "files_checked_every_n");
  const how = [...o.how.map((x) => (Array.isArray(x) ? tv(x[0], x[1]) : t(x))), o.filesChecked ? tv(o.filesChecked.words, o.filesChecked.vars) : null].filter(Boolean);
  const body = h("div", { class: "case-details", id: "act-details", hidden: !ACT.details },
    h("section", { class: "detail-part" }, readings([
      [t("Session"), s.id, "mono"],
      [t("Agent"), [harnessName(s), s.harness_version].filter(Boolean).join(" ")],
      [t("Project"), s.project || "–", "mono"],
      [t("Started"), fmtTime(s.started)],
      s.ended ? [t("Ended"), fmtTime(s.ended)] : null,
      s.log_hash ? [t("Session log"), hashButton(s.log_hash, 24)] : null,
    ]), s.log_hash && s.end_proof === "delivered"
      ? h("p", { class: "rev", text: t("The hash of the session log is also written to the audit trail.") }) : null),
    how.length ? h("section", { class: "detail-part" }, h("h3", { text: t("How AQT observed") }),
      h("ul", { class: "act-how" }, how.map((x) => h("li", { text: x })))) : null,
    lines.length || notes.length ? h("section", { class: "detail-part" }, h("h3", { text: t("What the box allowed, with paths") }),
      lines.length ? h("dl", { class: "act-paths" }, lines.map((line) => line.items.filter((item) => item.paths.length).map((item) => [
        h("dt", { text: `${t(line.label)} · ${grantText(item)}` }),
        h("dd", {}, item.paths.map((path) => h("code", { text: path })))]))) : null,
      notes.length ? h("ul", { class: "act-how" }, notes.map((note) => h("li", { text: note.words ? tv(note.words, note.vars) : note.text }))) : null) : null,
    o.watched.some((item) => item.path) ? h("section", { class: "detail-part" }, h("h3", { text: t(AW.watchedPaths) }),
      h("dl", { class: "act-paths" }, o.watched.filter((item) => item.path).map((item) => [
        h("dt", { text: item.words ? t(item.words, item.vars) : item.text }), h("dd", {}, h("code", { text: item.path }))]))) : null,
    o.services.length ? h("section", { class: "detail-part" }, h("h3", { text: t(AW.servicesTitle) }),
      h("p", { class: "rev", text: t(AW.servicesNote) }),
      h("ul", { class: "act-services" }, o.services.map((name) => h("li", {}, h("code", { text: name }))))) : null);
  const key = h("button", { class: "tbtn", type: "button", "aria-expanded": String(ACT.details), "aria-controls": "act-details", "data-focus": "details" },
    icon(ACT.details ? "chevron-down" : "chevron-right", "s"), h("span", { text: t("Details") }));
  key.addEventListener("click", () => {
    ACT.details = !ACT.details;
    body.hidden = !ACT.details;
    key.setAttribute("aria-expanded", String(ACT.details));
  });
  return h("div", { class: "act-details" }, h("div", { class: "after" }, key), body);
}

// The rows. All: the steps, where each step the agent reported (its tool call, a dashed card: "Agent said") heads
// the rows AQT saw for it (solid, under "AQT saw"); observed rows without a step keep their place under "Not in the
// agent's account". The other filters show one source, folded the same way. Files that run later are pinned on top.
function drawLog() {
  const box = ACT.nodes.log;
  const s = ACT.session;
  if (!box || !s) return;
  const main = ACT.nodes.main;
  const running = s.state === "running";
  const follow = running && main.scrollHeight - main.scrollTop - main.clientHeight < 48;
  const active = document.activeElement;
  const focus = active && box.contains(active) ? active.dataset.key || null : null;
  const o = observedWords(s);
  const none = o.level === "none";
  const lanes = ACT.source === "" ? laneRows(ACT.events, s) : null;
  put(clear(box), h("h2", { class: "legend", id: "act-log-legend", text: t(none ? AW.laneNoneTitle : lanes && lanes.lane ? AW.laneTitle : "Observed activity") }),
    laneKey(s, o, lanes),
    none || !(ACT.source === "" || ACT.source === "file") ? null : pinnedPart(s),
    none || !(ACT.source === "" || ACT.source === "reads") ? null : pinnedReadsPart(),
    none ? null : filterBar(s), rowsList(lanes), footPart(s));
  if (focus) box.querySelector(`[data-key="${focus}"]`)?.focus({ preventScroll: true });
  if (follow) main.scrollTop = main.scrollHeight;
}
// The key to the two lanes: what is the agent's account, what AQT saw, and what neither links.
function laneKey(s, o, lanes) {
  if (o.level === "none") return h("p", { class: "act-by" }, icon("message-2"), h("span", { text: t(AW.noneRows) }));
  if (!lanes || !lanes.lane) {
    const counted = !!(s.counts && "tools" in s.counts);          // an A2 core counted the steps and found none
    return [o.byAqt ? h("p", { class: "act-by" }, icon("eye"), h("span", { text: t(o.byAqt) })) : null,
      lanes && counted && ACT.loaded && ACT.events.length ? h("p", { class: "act-by" }, icon("info-circle"), h("span", { text: t(AW.noLane) })) : null];
  }
  const unlinked = lanes.units.some((u) => u.unlinked);
  const unsure = lanes.units.some((u) => u.unsure);
  return h("ul", { class: "act-key", "aria-label": t("How to read the rows") },
    h("li", { class: "said" }, h("span", { class: "act-swatch said", "aria-hidden": "true" }, icon("message-2")),
      h("span", {}, h("strong", { text: t(AW.agentSaid) }), " ", t(AW.keyAgent))),
    h("li", { class: "saw" }, h("span", { class: "act-swatch saw", "aria-hidden": "true" }, icon("eye")),
      h("span", {}, h("strong", { text: t(AW.aqtSaw) }), " ", t(AW.keyAqt))),
    unlinked ? h("li", { class: "unlinked" }, h("span", { class: "act-swatch unlinked", "aria-hidden": "true" }, icon("link-off")),
      h("span", {}, h("strong", { text: t(AW.unlinked) }), " ", t(AW.keyUnlinked))) : null,
    unsure ? h("li", { class: "unlinked" }, h("span", { class: "act-swatch unlinked", "aria-hidden": "true" }, icon("link-off")),
      h("span", {}, h("strong", { text: t(AW.unsure) }), " ", t(AW.keyUnsure))) : null);
}
function filterBar(s) {
  const counts = s.counts || {};
  return h("div", { class: "act-filter", role: "group", "aria-label": t("Show") }, SOURCE_KEYS.filter(([id]) => id !== "reads" || readsKnown(s)).map(([id, label, count]) => {
    const chip = h("button", { class: "act-chip", type: "button", "aria-pressed": String(ACT.source === id), "data-key": `filter:${id}` },
      h("span", { text: t(label) }), count && Number.isFinite(counts[count]) ? h("span", { class: "act-chip-n", text: num(counts[count]) }) : null);
    chip.addEventListener("click", async () => {
      if (ACT.source === id) return;
      Object.assign(ACT, { source: id, events: [], next: null, loaded: false });
      drawLog();
      try { await loadEvents(ACT.token, 0); } catch (error) { announce(String(error.message || error)); }
      drawLog();
    });
    return chip;
  }));
}
function rowsList(lanes) {
  ACT.depth = depths(ACT.events);
  const units = lanes ? lanes.units : foldRows(ACT.events, ACT.session);
  if (!units.length) return h("p", { class: "act-empty", text: ACT.loaded ? t("Nothing of this kind yet.") : t("Loading…") });
  const items = [];
  let gap = null;
  for (const unit of units) {
    const node = unitNode(unit);
    if (!node) continue;
    const mark = unit.unsure ? AW.unsure : unit.unlinked ? AW.unlinked : null;
    if (mark && mark !== gap) items.push(h("li", { class: "act-divider" }, icon("link-off"), h("span", { text: t(mark) })));
    gap = mark;
    items.push(node);
  }
  return h("ol", { class: "act-rows" }, items);
}
function unitNode(unit) {
  if (unit.type === "tool") return toolNode(unit);
  if (unit.type === "burst") return burstNode(unit);
  if (unit.type === "hooks" || unit.type === "host" || unit.type === "place" || unit.type === "reads") return groupNode(unit);
  return eventNode(unit.event, null, { key: unit.key, chain: unit.chain, own: unit.own });
}
// Files that Git or the agent runs or follows later, pinned above the rows with their change open (up to three); the
// reads to pin (files that usually hold keys, attempts to open a place the box hides) and each program's count of reads.
async function loadPins(token) {
  const s = ACT.session;
  await loadReads(token, s).catch(() => { ACT.reads = { keys: [], tried: [] }; ACT.readSums = new Map(); });
  if (!s || observedLevel(s) === "none") { ACT.pins = []; return; }
  if (s.counts && s.counts.runs_later === 0) { ACT.pins = []; return; }
  let rows = ACT.events;
  if (ACT.source !== "" || ACT.next !== null) {          // not every file row is here: read the file rows alone
    rows = [];
    let next = 0;
    for (let i = 0; i < 10 && next !== null; i++) {
      const q = new URLSearchParams({ after: String(next), limit: String(EVENT_PAGE), source: "file" });
      const data = await api(sessionApi(ACT.id, `/events?${q}`));
      if (token !== ACT.token) return;
      rows.push(...(data.events || []));
      next = data.next ?? null;
    }
  }
  ACT.pins = pinnedFiles(rows);
  if (ACT.pinsFor !== ACT.id) {
    ACT.pinsFor = ACT.id;
    if (ACT.pins.length <= 3) for (const e of ACT.pins) ACT.open.add(`p${e.seq}`);
  }
}
// The reads rows, from the rows shown when they are all here, else read alone (source=reads, at most 10 pages).
async function loadReads(token, s) {
  if (!s || observedLevel(s) === "none" || !readsRecorded(s)) { ACT.reads = { keys: [], tried: [] }; ACT.readSums = new Map(); return; }
  let rows = ACT.events;
  if (ACT.source !== "" || ACT.next !== null) {
    rows = [];
    let next = 0;
    for (let i = 0; i < 10 && next !== null; i++) {
      const q = new URLSearchParams({ after: String(next), limit: String(EVENT_PAGE), source: "reads" });
      const data = await api(sessionApi(ACT.id, `/events?${q}`));
      if (token !== ACT.token) return;
      rows.push(...(data.events || []));
      next = data.next ?? null;
    }
  }
  ACT.reads = pinnedReads(rows);
  ACT.readSums = readsByProgram(rows);
}
function pinnedReadsPart() {
  const { keys, tried } = ACT.reads || { keys: [], tried: [] };
  const group = (id, glyph, title, lede, rows) => (rows.length ? h("section", { class: "act-pinned reads", "aria-labelledby": id },
    h("h3", { class: "act-pinned-head", id }, icon(glyph), h("span", { text: t(title) }), h("span", { class: "count-key", text: num(rows.length) })),
    h("p", { class: "act-pinned-lede", text: t(lede) }),
    h("ol", { class: "act-rows pinned" }, rows.map((e) => eventNode(e, null, { key: `r${e.seq}`, pinned: true })))) : null);
  return [group("act-keys-legend", "key", AW.keysTitle, AW.keysLede, keys), group("act-tried-legend", "lock", AW.triedTitle, AW.triedLede, tried)];
}
function pinnedPart(s) {
  const pins = ACT.pins || [];
  if (!pins.length) return null;
  return h("section", { class: "act-pinned", "aria-labelledby": "act-pinned-legend" },
    h("h3", { class: "act-pinned-head", id: "act-pinned-legend" }, icon("pinned"), h("span", { text: t(AW.runsLater) }),
      h("span", { class: "count-key", text: num(pins.length) })),
    h("p", { class: "act-pinned-lede", text: t(AW.runsLaterLede, { agent: harnessName(s) }) }),
    h("ol", { class: "act-rows pinned" }, pins.map((e) => eventNode(e, null, { key: `p${e.seq}`, pinned: true }))));
}
function footPart(s) {
  if (ACT.next !== null) {
    const key = h("button", { class: "key small", type: "button", "data-key": "more" }, icon("chevron-down"), h("span", { text: t("Show the next {n}", { n: num(EVENT_PAGE) }) }));
    key.addEventListener("click", async () => {
      key.disabled = true;
      try { await loadEvents(ACT.token, ACT.next); } catch (error) { announce(String(error.message || error)); }
      drawLog();
      if (ACT.session.state === "running") livePoll(ACT.token);
    });
    return h("div", { class: "act-foot" }, h("span", { class: "act-loaded", text: t("{n} rows shown", { n: num(ACT.events.length) }) }), key);
  }
  if (s.state === "running") return h("p", { class: "act-foot live" }, h("span", { class: "led working" }), h("span", { text: t("Live: new rows appear here.") }));
  if (s.state === "lost") return h("p", { class: "act-foot" }, h("span", { class: "led blocked" }), h("span", { text: t("Nothing after {time} was observed.", { time: clock(s.ended) }) }));
  return h("p", { class: "act-foot" }, h("span", { class: "led finished" }), h("span", { text: t("End of the session.") }));
}
// A row that opens: its key, and the node that redraws it in place (the focus stays on it).
function openable(key, build) {
  const li = build();
  li.querySelector("button.act-line").addEventListener("click", () => {
    if (ACT.open.has(key)) ACT.open.delete(key); else ACT.open.add(key);
    const fresh = openable(key, build);
    li.replaceWith(fresh);
    fresh.querySelector("button.act-line")?.focus({ preventScroll: true });
  });
  return li;
}
function outcomeNode(outcome) {
  return outcome ? h("span", { class: `act-out ${outcome.tone}` }, h("span", { class: `led ${ledOf(outcome.tone)}` }), h("span", { text: outcome.words })) : null;
}
function lineNode({ key, open, source, time, title, mono, sub, outcome, duration, count, depth, tag }) {
  return h("button", { class: `act-line ${source}${depth ? ` d${depth}` : ""}`, type: "button", "aria-expanded": String(open), "data-key": key },
    h("span", { class: "act-time", text: clock(time) }),
    h("span", { class: "act-glyph", role: "img", "aria-label": t(SOURCE_NAME[source]) }, icon(SOURCE_GLYPH[source])),
    h("span", { class: "act-main" }, h("span", { class: `act-what${mono ? " mono" : ""}` }, count ? [h("span", { class: "count-key", text: count }), " "] : null, title),
      sub ? h("span", { class: "act-sub" }, tag || null, sub) : tag ? h("span", { class: "act-sub" }, tag) : null),
    h("span", { class: "act-end" }, outcomeNode(outcome), duration ? h("span", { class: "act-dur", text: duration }) : null),
    icon(open ? "chevron-down" : "chevron-right", "act-chev"));
}
// A step the agent reported: a dashed card (its own account; no lamp, it was not observed) with the rows AQT saw
// for it beneath, or what it means that AQT saw nothing.
function toolNode(u) {
  return openable(u.key, () => {
    const s = ACT.session;
    const open = ACT.open.has(u.key);
    const w = toolWords(u, s);
    const tool = u.tool || {};
    const who = tool.tool_origin === "user" ? t("Your command") : t(AW.agentSaid);
    const line = h("button", { class: "act-line tool", type: "button", "aria-expanded": String(open), "data-key": u.key },
      h("span", { class: "act-time", text: clock(u.t) }),
      h("span", { class: "act-glyph", role: "img", "aria-label": who }, icon("message-2")),
      h("span", { class: "act-main" },
        h("span", { class: "act-said" }, h("span", { class: "act-said-who", text: who }),
          w.name ? [h("span", { class: "act-said-dot", "aria-hidden": "true", text: "·" }), h("span", { class: "act-said-tool", text: w.name })] : null),
        h("span", { class: `act-what${w.pending ? "" : " mono"}`, text: w.pending ? t(AW.toolPending) : w.summary || "–" })),
      h("span", { class: "act-end" }, w.pending ? null : h("span", { class: `act-said-result ${w.result.tone}`, text: t(w.result.word) })),
      icon(open ? "chevron-down" : "chevron-right", "act-chev"));
    const details = open && !w.pending ? h("div", { class: "act-open act-said-open" }, readings([
      [t("Tool"), w.name || "–"],
      [t("What it said"), h("span", { class: "act-said-text", text: w.summary || "–" })],
      [t("Result it reported"), t(w.result.word)],
      [t("Time"), clock(tool.t, true)],
      tool.call_id ? [t("Call"), tool.call_id, "mono"] : null,
      tool.parent_call_id ? [t("Parent call"), tool.parent_call_id, "mono"] : null,
    ]), h("p", { class: "act-said-note" }, icon("message-2"), h("span", { text: tool.tool_origin === "user" ? t("pi reports this command as yours.") : t(AW.toolFrom) }))) : null;
    const saw = u.caused.length ? h("div", { class: "act-saw" },
      h("p", { class: "act-saw-head" }, icon("eye"), h("span", { text: t(AW.aqtSaw) })),
      h("ol", { class: "act-rows caused", "aria-label": t(AW.aqtSaw) }, u.caused.map(unitNode)),
      w.note ? h("p", { class: "act-saw-none quiet" }, icon("info-circle"), h("span", { text: t(w.note) })) : null)
      : w.saw ? h("p", { class: `act-saw-none ${w.saw.tone}` }, icon(w.saw.tone === "warn" ? "alert-triangle" : "eye-off"),
        h("span", { text: w.saw.words.map((x) => t(x)).join(" ") })) : null;
    return h("li", { class: `act-row tool${w.flagged ? " unmatched" : ""}${open ? " open" : ""}${saw ? "" : " alone"}` },
      h("div", { class: "act-said-card" }, line, details), saw);
  });
}
// A folded group: AQT's own hook runs, connections to one host, or file changes in one place. It opens to its rows.
function groupNode(u) {
  return openable(u.key, () => {
    const s = ACT.session;
    const open = ACT.open.has(u.key);
    const range = u.first ? `${clock(u.first)}–${clock(u.last || u.first)}` : null;
    const o = groupOutcome(u);
    let spec;
    if (u.type === "hooks") {
      spec = { source: "program", title: t(AW.hooksTitle), count: `${num(u.count)} ×`,
        sub: [tn(u.programs, "1 program", "{n} programs", { n: num(u.programs) }), o && o.noExit ? tv(o.noExit[0], o.noExit[1]) : null, range] };
    } else if (u.type === "host") {
      const ports = u.ports.length === 1 ? `:${u.ports[0]}` : "";
      spec = { source: "connection", title: [u.host, ports ? h("span", { class: "nowrap", text: ports }) : null], mono: true, count: `${num(u.count)} ×`,
        sub: [t("{out} sent · {in} received", { out: bytesText(u.bytes_out), in: bytesText(u.bytes_in) }),
          u.programs.length ? t("probably {program}", { program: u.programs.join(", ") }) : null, range] };
    } else if (u.type === "reads") {
      spec = { source: "reads", title: t(AW.readGroup, { program: u.program }), count: `${num(u.count)} ×`,
        sub: [u.names.join(", ") + (u.count > u.names.length ? ", …" : ""), u.keys ? t(AW.mayHoldKeys) : null, range] };
    } else {
      const quiet = u.place === "temp" ? AW.deletedAtEnd : ["harness", "cache"].includes(u.place) ? AW.namesOnly : null;
      spec = { source: "file", title: t(AW[`place_${u.place}`] || AW.place_other, { agent: harnessName(s) }),
        sub: [tn(u.count, AW.changeOne, AW.changeMany, { n: num(u.count) }), quiet ? t(quiet) : null, range] };
    }
    const start = Date.parse(u.first || u.t);
    const end = Date.parse(u.last || u.first || u.t);
    return h("li", { class: `act-row group ${u.type}${open ? " open" : ""}` },
      lineNode({ key: u.key, open, source: spec.source, time: u.first || u.t, title: spec.title, mono: spec.mono, count: spec.count,
        sub: spec.sub.filter(Boolean).join(" · "), outcome: o ? { tone: o.tone, words: tv(o.word, o.vars) } : null,
        duration: u.type === "hooks" && Number.isFinite(end - start) ? durationText(end - start) : "" }),
      open ? h("ol", { class: "act-rows nested", "aria-label": typeof spec.title === "string" ? spec.title : u.host }, u.members.map((m) => eventNode(m.event, null, { key: m.key, chain: m.chain }))) : null);
  });
}
// member: the burst this run belongs to; its rows are short (the command is the burst's, unless arguments differ).
// opts: key (default e<seq>), chain (the programs of its process), own (the agent's own program), pinned.
function eventNode(e, member, opts = {}) {
  if (e.source === "session") return sessionEventNode(e);
  if (countedSummary(e)) return readCountNode(e);
  if (e.source === "reads" && e.what === "summary") return null;          // a listed place's count is on its program's row
  const key = opts.key || `e${e.seq}`;
  return openable(key, () => {
    const open = ACT.open.has(key);
    const parts = e.source === "program" ? programParts(e, member, opts) : e.source === "connection" ? connectionParts(e)
      : e.source === "reads" ? readParts(e, opts) : fileParts(e, opts);
    const depth = member || opts.pinned || !ACT.depth ? 0 : ACT.depth.get((opts.chain && opts.chain[0] ? opts.chain[0] : e).seq) || 0;
    const tag = e.source === "file" && e.runs_later && !opts.pinned ? h("span", { class: "act-tag later" }, icon("pinned"), h("span", { text: t("runs later") })) : null;
    return h("li", { class: `act-row ${e.source}${member ? " member" : ""}${open ? " open" : ""}` },
      lineNode({ key, open, source: e.source, time: e.t, depth, tag, ...parts }), open ? h("div", { class: "act-open" }, parts.details()) : null);
  });
}
function programParts(e, member, opts = {}) {
  const s = ACT.session;
  const o = programOutcome(e, s);
  const chain = opts.chain && opts.chain.length > 1 ? opts.chain : null;
  const argv0 = (e.argv || [])[0];
  const first = chain ? chain[0] : e;
  const chainWords = chain ? t(AW.chain, { chain: chain.map((x) => baseName((x.argv && x.argv[0]) || x.exe)).join(" → ") }) : null;
  const sub = [opts.own ? t(AW.ownProgram) : null, chainWords, !chain && e.exe && e.exe !== argv0 ? e.exe : null, e.pid !== undefined ? `pid ${e.pid}` : null,
    e.cwd && e.cwd !== s.project ? t("in {folder}", { folder: e.cwd }) : null, o.note ? t(o.note) : null, o.noExit ? t(AW.exitUnknown) : null]
    .filter(Boolean).join(" · ");
  const duration = chain && first.t ? span2(first.t, e.ended) : o.duration;
  const reads = readsOfProgram(chain || [e]);
  const readWords = reads ? readsWords(reads) : null;
  const fullSub = [sub, readWords ? tv(readWords[0], readWords[1]) : null].filter(Boolean).join(" · ");
  return {
    title: member && member.same ? `pid ${e.pid ?? "–"}` : commandText(e), mono: true, sub: member ? (o.noExit ? t(AW.exitUnknown) : null) : fullSub,
    outcome: { tone: o.tone, words: tv(o.word, o.vars) }, duration: durationText(duration),
    details: () => h("div", { class: "screen au-screen" }, readings([
      [t("Program"), e.exe || argv0 || "–", "mono"],
      [t("Arguments"), h("ol", { class: "act-argv" }, (e.argv || []).map((arg) => h("li", { text: String(arg) })))],
      chain ? [t("In this process"), h("ol", { class: "act-argv act-chain" }, chain.map((x) => h("li", { text: commandText(x) })))] : null,
      [t("Folder"), e.cwd || "–", "mono"],
      [t("Process"), `pid ${e.pid ?? "–"} · ${t("parent")} ${e.ppid ?? "–"}`, "mono"],
      [t("Started"), clock(first.t, true)],
      [t("Ended"), e.ended ? clock(e.ended, true) : "–"],
      [t(e.exit < 0 ? "Signal" : "Exit code"), exitUnknown(e) ? t(AW.exitUnknown) : e.exit == null ? "–" : String(Math.abs(e.exit)), exitUnknown(e) ? null : "mono"],
      isBackground(e) ? [t("Background"), t("It outlived the program that started it.")] : null,
      e.aqt_hook ? [t("Started by"), t("AQT's own hook, not the agent's work.")] : null,
      readWords ? [t("Files read"), reads.listed && reads.paths.length
        ? h("ol", { class: "act-argv act-read-names" }, reads.paths.map((path) => h("li", { text: path }))) : tv(readWords[0], readWords[1])] : null,
      reads && reads.directories ? [t("Folders listed"), num(reads.directories)] : null,
    ])),
  };
}
// The reads of a program in the project and the allowed folders (summed over the programs of one process), or null.
function readsOfProgram(chain) {
  const sums = ACT.readSums;
  if (!sums || !sums.size) return null;
  const found = chain.map((x) => sums.get(x.seq)).filter(Boolean);
  if (!found.length) return null;
  return found.reduce((a, b) => ({ count: a.count + b.count, paths: [...a.paths, ...b.paths], listed: a.listed && b.listed,
    directories: a.directories + b.directories, project: a.project && b.project }));
}
// A read: the file (its path in the project or the allowed folder), which program opened it and when; a try to open a
// place the box hides. AQT knows that a program opened the file, not how much of it was read.
function readParts(e, opts = {}) {
  const s = ACT.session;
  const program = baseName(e.exe || "?");
  const tried = e.what === "refused";
  const rel = e.root && String(e.path || "").startsWith(`${e.root}/`) ? e.path.slice(e.root.length + 1) : e.path;
  const listed = e.place === "project" || e.place === "allowed_folder";
  const sub = [tried ? t(AW.triedBy, { program }) : t(AW.readBy, { program }),
    !tried && e.place !== "project" ? t(readPlaceWords(e.place), { agent: harnessName(s) }) : null,
    !tried && e.sensitive && !opts.pinned ? t(AW.mayHoldKeys) : null,
    !tried && e.resolved === false ? t("path as the program gave it") : null].filter(Boolean).join(" · ");
  return {
    title: (listed ? rel : e.path) || "–", mono: true, sub, outcome: tried ? { tone: "blocked", words: t(AW.notInBox) } : null,
    details: () => h("div", { class: "screen au-screen" }, readings([
      [t("File"), e.path || "–", "mono"],
      [t("Program"), `${e.exe || "–"} · pid ${e.pid ?? "–"}`, "mono"],
      [t("Time"), clock(e.t, true)],
      tried ? null : [t("Place"), t(readPlaceWords(e.place), { agent: harnessName(s) })],
    ]), h("p", { class: "screen-note", text: tried ? t(AW.triedLede) : t(AW.readNote) }),
    e.resolved === false ? h("p", { class: "screen-note", text: t(AW.unresolvedNote) }) : null),
  };
}
// A counted place: how many files a program (or all of them) opened there, and how many folders were listed.
function readCountNode(e) {
  const s = ACT.session;
  const program = e.exe ? baseName(e.exe) : null;
  const sub = [tn(Number(e.count) || 0, AW.openedOne, AW.openedMany, { n: num(Number(e.count) || 0) }),
    e.directories ? tn(e.directories, AW.foldersOne, AW.foldersMany, { n: num(e.directories) }) : null,
    program ? t(AW.readBy, { program }) : null].filter(Boolean).join(" · ");
  return h("li", { class: "act-row reads counted" }, h("div", { class: "act-line reads" },
    h("span", { class: "act-time", text: clock(e.t) }),
    h("span", { class: "act-glyph", role: "img", "aria-label": t("File read") }, icon("file-text")),
    h("span", { class: "act-main" }, h("span", { class: "act-what", text: t(readPlaceWords(e.place), { agent: harnessName(s) }) }),
      h("span", { class: "act-sub", text: sub }))));
}
function span2(from, to) { const a = Date.parse(from), b = Date.parse(to); return Number.isFinite(a) && Number.isFinite(b) ? Math.max(0, b - a) : null; }
function connectionParts(e) {
  const o = connectionOutcome(e);
  const direct = isDirect(e);
  const program = programOf(ACT.events, e.pid, e.seq);
  const sub = [e.proto, program ? t("probably {program}", { program }) : null, direct ? t(AW.directSub) : null,
    !direct && (Number.isFinite(e.bytes_out) || Number.isFinite(e.bytes_in)) ? t("{out} sent · {in} received", { out: bytesText(e.bytes_out), in: bytesText(e.bytes_in) }) : null]
    .filter(Boolean).join(" · ");
  const boxed = platformOf(ACT.session) !== "windows";
  return {
    title: [e.host, h("span", { class: "nowrap", text: `:${e.port}` })], mono: true, sub, outcome: { tone: o.tone, words: t(o.word) },
    details: () => h("div", { class: "screen au-screen" }, readings([
      [t("Host"), e.host || "–", "mono"], [t("Port"), String(e.port ?? "–"), "mono"], [t("Protocol"), e.proto || "–", "mono"],
      [t("Process"), program ? `${program} · pid ${e.pid}` : `pid ${e.pid ?? "–"}`, "mono"],
      direct ? null : [t("Sent"), bytesText(e.bytes_out)], direct ? null : [t("Received"), bytesText(e.bytes_in)], [t("Time"), clock(e.t, true)],
      [t("Result"), t(o.word)],
    ]), h("p", { class: "screen-note", text: direct ? t(AW.directNote) : t("AQT sees where a connection goes and how much it carries, not what an encrypted connection says.") }),
    e.pid !== undefined && boxed ? h("p", { class: "screen-note", text: t("The process number comes from inside the box; take it as a hint.") }) : null),
  };
}
const PLACE_NOTE = { harness: AW.namesOnly, cache: AW.namesOnly, temp: AW.namesOnly };
function fileParts(e, opts = {}) {
  const s = ACT.session;
  const o = fileOutcome(e);
  const place = placeOf(e, s);
  const later = opts.pinned || e.runs_later;
  // A file that runs later but whose content AQT does not keep: say so plainly instead of an empty change.
  const unstored = later && e.change !== "deleted" && !contentStored(e, s);
  const sub = [later ? t(runsLaterWhy(e), { agent: harnessName(s) }) : null, unstored ? t(AW.notStored) : null,
    e.root && e.root !== s.project ? t("in {folder}", { folder: e.root }) : null, Number.isFinite(e.size) && e.change !== "deleted" ? bytesText(e.size) : null]
    .filter(Boolean).join(" · ");
  const seen = () => h("p", { class: "screen-note", text: `${e.root || s.project || ""}${e.root || s.project ? " · " : ""}${t("seen at {time}", { time: clock(e.t) })}` });
  return {
    title: e.path || "–", mono: true, sub, outcome: { tone: o.tone, words: t(o.word) },
    details: () => unstored ? h("div", { class: "screen au-screen act-unstored" },
      h("p", { class: "act-unstored-text" }, icon("lock"), h("span", { text: t(AW.notStoredWhy) })), seen())
      : h("div", { class: "screen au-screen act-diff" },
      e.diff == null ? h("p", { class: "screen-note", text: e.change === "deleted" ? t("The file was deleted.")
        : PLACE_NOTE[place] ? t(PLACE_NOTE[place]) : secretName(e.path) ? t(AW.secretName) : t("Text preview unavailable.") })
        : h("pre", { class: "act-diff-text" }, e.change === "added" ? e.diff
          : diffLines(e.diff).map((line) => h("span", { class: `dl ${line.kind}`, text: line.text }))),
      e.diff_truncated ? h("p", { class: "screen-note", text: t("Shortened: the change is longer than shown.") }) : null,
      seen()),
  };
}
function sessionEventNode(e) {
  const w = sessionEventWords(e);
  return h("li", { class: `act-row session ${w.tone}` }, h("div", { class: "act-line session" },
    h("span", { class: "act-time", text: clock(e.t) }),
    h("span", { class: "act-glyph", role: "img", "aria-label": t("Session") }, icon(w.tone === "blocked" ? "alert-triangle" : "flag")),
    h("span", { class: "act-main" }, h("span", { class: "act-what", text: t(w.words) }),
      w.detail ? h("span", { class: "act-sub", text: w.translated ? t(w.detail) : w.detail }) : null)));
}
function burstNode(b) {
  return openable(b.key, () => {
    const open = ACT.open.has(b.key);
    const o = burstOutcome(b);
    const [subKey, subVars] = burstWords(b);
    const first = b.events[0];
    const sub = [b.same && b.exe !== (first.argv || [])[0] ? b.exe : null, tv(subKey, subVars), o.noExit ? tv(o.noExit[0], o.noExit[1]) : null,
      `${clock(b.first)}–${clock(b.last || b.first)}`].filter(Boolean).join(" · ");
    const start = Date.parse(b.first);
    const end = Date.parse(b.last || b.first);
    return h("li", { class: `act-row program burst${open ? " open" : ""}` },
      lineNode({ key: b.key, open, source: "program", time: b.first, title: b.command, mono: true, sub, count: `${num(b.count)} ×`,
        depth: ACT.depth ? ACT.depth.get(first.seq) || 0 : 0,
        outcome: { tone: o.tone, words: tv(o.word, o.vars) }, duration: Number.isFinite(end - start) ? durationText(end - start) : "" }),
      open ? h("ol", { class: "act-rows nested", "aria-label": tv(subKey, subVars) }, b.events.map((e) => eventNode(e, b, { key: `${b.key}:${e.seq}` }))) : null);
  });
}

// ---- Allow folder…: more folders an observed session of one project may use ------------------------------------
// GET /api/projects/grants?project=, POST /api/projects/grants {project, path, mode: read|write},
// POST /api/projects/grants/remove {project, path}. The core refuses the home folder and folders with keys or logins
// and says why with a code; a change applies from the next session (the box's mounts are fixed when it starts).
let allowCount = 0;
function grantsModule(root) {
  const box = h("div", { class: "module act-folders", "data-project": root });
  fillGrants(box, root);
  return box;
}
function grantRefusal(data, status) {
  const code = data && data.reason_code;
  const words = grantRefusalWords(code);
  return words ? t(words) : refusalWords(code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`;
}
const MODE_WORDS = { read: "read only", write: "read and write" };
async function fillGrants(box, root, flash) {
  const can = !!(S.mode && S.mode.decisions);
  let data;
  try { data = await api(`/api/projects/grants?project=${encodeURIComponent(root)}`); } catch (error) {
    if ((error.status === 404 || error.status === 501) && !(error.data && error.data.reason_code)) { box.remove(); return; }   // an older core
    put(clear(box), errorBox(error));
    return;
  }
  const list = Array.isArray(data.grants) ? data.grants : [];
  const out = h("div", { "aria-live": "polite" }, flash || null);
  const flow = h("div", { class: "act-allow-flow" });
  const add = can ? h("button", { class: "key wide", type: "button", "data-focus": "allow" }, icon("folder-plus"),
    h("span", { class: "key-words", text: t("Allow a folder…") })) : null;
  if (add) add.addEventListener("click", () => {
    add.hidden = true;
    clear(out);
    allowFlow(flow, root, { done: (message) => fillGrants(box, root, message), cancel: () => { clear(flow); add.hidden = false; add.focus(); } });
  });
  const row = (grant) => {
    const write = grant.mode === "write";
    const remove = can ? h("button", { class: "tbtn act-remove", type: "button", text: t("Remove"),
      "aria-label": t("Remove {folder}", { folder: baseName(grant.path) }) }) : null;
    if (remove) remove.addEventListener("click", async () => {
      remove.disabled = true;
      const { status, data: answer } = await post("/api/projects/grants/remove", { project: root, path: grant.path });
      if (status >= 200 && status < 300 && answer.ok !== false) {
        fillGrants(box, root, h("p", { class: "result ok", role: "status", text: t("{folder} removed. The next session cannot use it.", { folder: baseName(grant.path) }) }));
        return;
      }
      remove.disabled = false;
      put(clear(out), h("p", { class: "result refused", text: `${t("Not removed:")} ${grantRefusal(answer, status)}` }));
    });
    return h("li", { class: "act-folder" }, icon(write ? "pencil" : "eye"),
      h("span", { class: "act-folder-main" }, h("span", { class: "act-folder-name", text: baseName(grant.path) }),
        h("span", { class: "act-folder-path", text: grant.path })),
      h("span", { class: `act-folder-mode ${write ? "write" : "read"}`, text: t(MODE_WORDS[grant.mode] || String(grant.mode)) }), remove);
  };
  put(clear(box),
    h("h3", { class: "legend", text: t("Extra folders for observed sessions") }),
    h("p", { class: "conseq", text: t(S.platform === "windows" ? AW.foldersWindows : "In its box the agent may use the project folder. Allow another folder when it needs one.") }),
    list.length ? h("ul", { class: "act-folder-list", "aria-label": t("Extra folders for observed sessions") }, list.map(row))
      : h("p", { class: "act-empty", text: t("No extra folder yet.") }),
    add, flow,
    can ? null : h("p", { class: "rev" }, icon("lock"), h("span", {}, `${t("Read-only")}. `, t("Open AQT yourself to change this."))),
    h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("Changes apply from the next session. A running session keeps what it had.") })),
    out);
  if (S.grantsFocus === root) {
    S.grantsFocus = null;
    box.scrollIntoView({ block: "center" });
    (add || box).focus({ preventScroll: true });
  }
}
// Choose the folder (the system's folder dialog in the app, a typed path elsewhere), then read only or read and
// write, then Allow. A refusal says why and the flow stays open to choose another folder.
function allowFlow(flow, root, { done, cancel }) {
  const n = ++allowCount;
  const local = APP && !machineName();
  const out = h("div", { "aria-live": "polite" });
  const choice = h("div", { class: "act-allow-choice" });
  const input = h("input", { id: `allow-path-${n}`, type: "text", class: "well grow", spellcheck: "false" });
  let mode = "read";
  const choose = (path) => {
    const folder = String(path || "").trim();
    clear(out);
    if (!folder) return;
    input.value = folder;
    const radios = Object.entries({ read: ["eye", "Read only", "The agent can read it, not change it."],
      write: ["pencil", "Read and write", "The agent can change files there. AQT records each change."] }).map(([value, [glyph, label, words]]) => {
      const id = `allow-${n}-${value}`;
      const radio = h("input", { type: "radio", name: `allow-mode-${n}`, id, value, checked: mode === value });
      radio.addEventListener("change", () => { mode = value; allow.querySelector(".key-words").textContent = vis(t("Allow {folder}", { folder: baseName(folder) })); });
      return h("label", { class: "act-mode", for: id }, radio, icon(glyph), h("span", { class: "act-mode-words" },
        h("strong", { text: t(label) }), h("span", { text: t(words) })));
    });
    const allow = h("button", { class: "key wide", type: "button", "data-focus": "allow-confirm" }, icon("check"), h("span", { class: "key-words", text: t("Allow {folder}", { folder: baseName(folder) }) }));
    allow.addEventListener("click", async () => {
      allow.disabled = true;
      try {
        const { status, data } = await post("/api/projects/grants", { project: root, path: folder, mode });
        if (status >= 200 && status < 300 && data && data.ok !== false) {
          toast(t("{folder} allowed. The next session can use it.", { folder: baseName(folder) }));
          clear(flow);
          done(h("p", { class: "result ok", role: "status", text: t(mode === "write" ? "{folder}: read and write, from the next session." : "{folder}: read only, from the next session.", { folder: baseName(folder) }) }));
          return;
        }
        put(clear(out), h("p", { class: "result refused", role: "alert" }, h("strong", { text: `${t("Not allowed:")} ` }), grantRefusal(data, status)));
      } catch (error) {
        put(clear(out), errorBox(error));
      } finally { if (allow.isConnected) allow.disabled = false; }
    });
    put(clear(choice), h("p", { class: "act-chosen" }, icon("folder"), h("span", { class: "act-folder-name", text: baseName(folder) }),
      h("span", { class: "act-folder-path", text: folder })),
    h("fieldset", { class: "act-modes" }, h("legend", { class: "legend", text: t("What may the agent do there?") }), radios), allow);
  };
  let pick = null;
  if (local) {
    pick = h("button", { class: "key wide", type: "button" }, icon("folder"), h("span", { class: "key-words", text: t("Choose the folder…") }));
    pick.addEventListener("click", async () => {
      let picked = null;
      try { picked = await APP.invoke("pick_folder"); } catch (error) { put(clear(out), h("p", { class: "result refused", text: String(error) })); return; }
      if (picked) choose(picked);
    });
  }
  const next = h("button", { class: "key small", type: "button", text: t("Next"), onclick: () => choose(input.value) });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") choose(input.value); });
  const typed = h("div", { class: "field folder-row", hidden: local },
    h("label", { class: "legend", for: input.id, text: local ? t("Folder path") : remoteFolderLabel() || t("Folder (full path)") }),
    h("div", { class: "fr-path" }, input, next));
  const typeInstead = local ? h("button", { class: "tbtn", type: "button", "aria-expanded": "false", "aria-controls": input.id, text: t("Type the path instead") }) : null;
  if (typeInstead) typeInstead.addEventListener("click", () => {
    typed.hidden = !typed.hidden;
    typeInstead.setAttribute("aria-expanded", String(!typed.hidden));
    if (!typed.hidden) input.focus();
  });
  put(clear(flow), pick, typed, choice, out,
    h("div", { class: "after" }, typeInstead, h("button", { class: "tbtn", type: "button", text: t("Cancel"), onclick: cancel })));
  (pick || input).focus();
}

// ---- Settings › Observation: Observe every start, and what an observed session may use ---------------------------
// GET/POST /api/settings/observe-every-start {on}: a folder with one small start program per agent goes first in
// PATH, so claude or codex typed in a new terminal starts observed; the changed files are backed up, off restores.
async function observationSection() {
  const box = h("section", { class: "group", id: "observation" }, h("h2", { class: "legend", text: t("Observation") }));
  const can = !!(S.mode && S.mode.decisions);
  let state = null;
  let problem = null;
  const linux = observesEveryStart(S.platform);
  if (linux) try { state = await api("/api/settings/observe-every-start"); } catch (error) { problem = error; }
  if (!linux) {
    if (S.platform === "windows") put(box, h("p", { class: "conseq", text: t(AW.settingsWindows) }));
    if (S.platform === "macos") put(box, await claudeLoginSetting());
  } else if (state) {
    const out = h("div", { "aria-live": "polite" });
    const tech = h("div");
    const fillTech = () => put(clear(tech), pageDetails(
      h("p", { class: "small muted", text: `${t(AW.obsHow)} ${t(AW.obsUpdates)}` }),
      h("p", { class: "small muted", text: t(AW.obsOpen) }),
      state.folder ? h("p", { class: "small muted break" }, `${t("Start programs:")} `, h("code", { text: state.folder })) : null,
      Array.isArray(state.changed) && state.changed.length ? h("p", { class: "small muted break" }, `${t("Changed and backed up:")} `,
        state.changed.map((path, i) => [i ? ", " : "", h("code", { text: path })])) : null));
    fillTech();
    const change = async (want) => {
      let answer;
      try { answer = await post("/api/settings/observe-every-start", { on: want }); } catch (error) { put(clear(out), errorBox(error)); throw error; }
      const { status, data } = answer;
      if (status >= 200 && status < 300 && data && data.ok !== false) {
        state = { ...state, ...data };
        put(clear(out), h("p", { class: "result ok", role: "status", text: state.on ? t("On. Agents you start in a new terminal are observed.")
          : t("Off. Your terminals start the agents as before.") }));
        fillTech();
        return !!state.on;
      }
      const why = `${t("Not changed:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}`;
      put(clear(out), h("p", { class: "result refused", text: why }));
      throw new Error(why);
    };
    put(box, settingsPlate(t("Observation"), settingRow({ label: t(AW.obsTitle), effect: t(AW.obsEffect),
      control: (id) => { const key = onOff({ on: !!state.on, enabled: can, labelledBy: id, onChange: change }); key.id = "observe-every"; return key; },
      more: [noteLine(t(JOURNAL_NOTE)), out, tech] })));
  } else if (problem && (problem.status === 404 || problem.status === 501)) {
    put(box, h("p", { class: "small muted", text: t("This AQT core cannot observe agents started in a terminal yet.") }));
  } else put(box, errorBox(problem));
  put(box, h("h3", { class: "legend act-sub-legend", text: t(S.platform === "windows" ? AW.watchesTitle : "What an observed session may use") }),
    h("dl", { class: "act-grants" }, defaultGrants(S.platform).map(([, label, glyph, items]) => [h("dt", {}, icon(glyph), h("span", { text: t(label) })),
      h("dd", { text: items.map((x) => t(x)).join(" · ") })])),
    h("h3", { class: "legend act-sub-legend", text: t("Folders you allowed") }), allowedOverview());
  return box;
}
function allowedOverview() {
  const projects = connectedProjects();
  if (!projects.length) return h("p", { class: "small muted", text: t("No project connected yet") });
  return h("ul", { class: "act-allowed-all" }, projects.map((root) => {
    const li = h("li", {}, h("strong", { class: "act-folder-name", text: baseName(root) }), h("span", { class: "muted", text: t("Loading…") }));
    api(`/api/projects/grants?project=${encodeURIComponent(root)}`).then((data) => {
      const list = Array.isArray(data.grants) ? data.grants : [];
      const change = h("button", { class: "tbtn", type: "button", text: t("Change…"), "aria-label": t("Change the folders of {project}", { project: baseName(root) }),
        onclick: () => openProjectOf(root, true) });
      put(clear(li), h("strong", { class: "act-folder-name", text: baseName(root) }),
        h("span", { class: "act-allowed-words", text: list.length ? list.map((g) => `${baseName(g.path)} (${t(MODE_WORDS[g.mode] || String(g.mode))})`).join(" · ") : t("no extra folder") }),
        change);
    }).catch(() => li.remove());
    return li;
  }));
}

// ---- Help: practise a decision, the keys, the words used here, the terminal -------------------------------------
async function renderHelp(main) {
  const can = !!(S.mode && S.mode.decisions);
  const out = h("div", { "aria-live": "polite" });
  const practice = wideKey(t("Run the practice case again"), "hand-stop", async () => {
    clear(out);
    let answer;
    try { answer = await post("/api/setup/practice", {}); } catch (error) { answer = { status: 0, data: { message: String(error.message || error) } }; }
    const { status, data } = answer;
    if (status === 200 && data && data.case_id) {
      S.practiceCase = caseIdOf(data.case_id);
      await refresh().catch(() => null);
      go(casePath({ id: S.practiceCase }));
      return;
    }
    put(out, h("p", { class: "result refused", text: `${t("Not sent:")} ${refusalWords(data && data.reason_code, data && data.reason_text) || msgOf(data, "message") || `HTTP ${status}`}` }));
  });
  practice.disabled = !can;
  const keys = [["Esc", t("Closes a menu or sheet, else goes back one level.")], ["j / k", t("Move through the list on the Overview.")],
    ["Enter", t("Opens the case under the focus.")], ["n", t("Opens the next case.")]];
  put(clear(main), pageCol("help", pageLede(t("What a word means, which keys work, and how to practise a decision.")),
    pageGroup(t("Practice"), todo([practice, t("AQT holds back a sample page. Decide it as you would a real one; it is recorded with a practice label and never counts as a real problem.")]),
      can ? null : readOnlyLine(t("Read-only: open AQT yourself to practise.")), out),
    pageGroup(t("Keys"), h("dl", { class: "glossary keys-list" }, keys.map(([key, words]) => [h("dt", {}, h("kbd", { text: key })), h("dd", { text: words })])),
      h("p", { class: "rev" }, icon("info-circle", "s"), h("span", { text: t("Enter never decides. A decision needs your passphrase and the Sign key: a click, or Space after you moved to it with Tab.") }))),
    pageGroup(t("Words used here"), glossaryList(), pageDetails(glossaryTerms())),
    pageGroup(t("In a terminal"), h("p", { class: "conseq", text: t("Everything the app does, the aqt command does too, for agents, scripts and anyone who likes the terminal. Both write to the same log.") }),
      h("p", { class: "conseq", text: moduleOn()
        ? t("A few rare tasks still need the terminal: adding another person, the rarer steps of the quality process (opening or reclassifying a deviation by hand, extending an effectiveness check, writing or locking a validation protocol), policies, signing a file, Sensei and the outbound checkpoint.")
        : t("A few rare tasks still need the terminal: adding another person, policies, signing a file, Sensei and the outbound checkpoint.") }),
      pageDetails(commandSection(S.setup)))));
}

const RENDER = { home: renderHome, sessions: renderSessions, log: renderLog, projects: renderProjects, settings: renderSettings,
  welcome: renderWelcome, help: renderHelp };

// ---- start ---------------------------------------------------------------------------------------------
async function start() {
  // the desktop app: which machine the window is on, its indicator and the state of the connection
  await initMachines({ APP, DE, h, t, put, clear, st, announce, commandLine, onBack: () => refresh().catch(() => {}) });
  shellLabels();
  $("lang").addEventListener("change", (event) => setLang(event.target.value));
  $("more-btn").addEventListener("click", () => moreOpen($("more").hidden));
  // a click outside the open menu closes it
  document.addEventListener("pointerdown", (event) => {
    if (!$("more").hidden && !$("more").contains(event.target) && !$("more-btn").contains(event.target)) moreOpen(false);
  });
  $("back").addEventListener("click", () => go(backTarget()));
  $("mark").addEventListener("click", (event) => { event.preventDefault(); go("/"); });
  // the list goes stale while the window is hidden: look again when it shows
  const refreshVisible = () => { if (document.visibilityState === "visible") refresh().then(overviewSeen, () => {}); };
  document.addEventListener("visibilitychange", refreshVisible);
  window.addEventListener("focus", refreshVisible);
  if (APP) {
    loadWindowState();
    try { window.__TAURI__.event.listen("window-state", (event) => { SHELL.state = event.payload; if ($("more").hidden) renderMore(); }); }
    catch (error) { /* an app without the window commands: no latches */ }
  }
  S.csrf = APP ? "" : sessionKey();
  try {
    const session = await api("/api/session");
    S.mode = session.mode;
    S.installed = session.installed;
    S.install = session.install || {};
    S.projects = session.projects || [];
    S.platform = session.platform || null;          // linux | macos | windows; an older core says nothing (Linux)
    S.features = session.features || {};            // the optional quality process; an older core says nothing (off)
    renderTopbar();
    await refresh();
    pageLoaded(true);
  } catch (error) {
    put(clear($("main")), errorBox(error));
    pageLoaded(false);
    return;
  }
  // not set up yet: a fresh setup opens on its cover; an interrupted one opens on the Overview's resume card.
  // Deep links still open their page.
  if (!S.setupState) await loadSetupState().catch(() => null);
  if (setupOpen() && !(S.setupState && S.setupState.resume) && location.pathname === "/") history.replaceState(null, "", WELCOME.path);
  route();
  loadSetup().catch(() => null);
  setInterval(() => { loadSetup().catch(() => null); }, 300000);
  setInterval(() => { refresh().catch(() => {}); }, 15000);
}
start();
