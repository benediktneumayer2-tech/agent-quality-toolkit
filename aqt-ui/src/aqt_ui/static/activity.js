// What an observed session shows, without the DOM: which words its header may use (never more than AQT
// observed), the state of the session, one row per event and the condensing of bursts. The words are the English
// keys of the page's dictionary (i18n.js); app.js translates and draws them, and tests run this module on its own.
// Shapes: GET /api/sessions[/<id>] (Session) and GET /api/sessions/<id>/events (Event), see the activity contract.

export const WORDS = {
  // the header: how much AQT observed, and what it never shows
  stampFull: "Fully observed", stampPartial: "Partly observed", stampNone: "Not observed", until: "until {time}",
  titleFull: "Observed by AQT, not reported by the agent.",
  titlePartial: "Partly observed by AQT, not reported by the agent.",
  titleNone: "Not observed. This is the agent's own account.",
  whatFull: "This view shows every program the session started and every connection it opened outside the box.",
  whatFiles: "This view shows every file that differs from the start in the folders the agent could write to.",
  whatPartial: "Only the sources whose lamp says all were recorded completely.",
  notShown: "Not shown: what it read, what happens on other computers and services, the content of encrypted connections.",
  network: "It ran in a closed box and reached the network only through AQT.",
  filesNote: "File changes include your own edits in those folders.",
  byAqt: "Recorded by AQT from outside the box, not written by the agent.",
  programs: "Programs", connections: "Connections", files: "File changes",
  cov_all: "all", cov_sampled: "sampled", cov_off: "off",
  programs_sampled: "Programs are sampled: very short ones can be missing.",
  programs_off: "Programs were not recorded.",
  connections_sampled: "Connections are sampled: some can be missing.",
  connections_off: "Connections were not recorded.",
  files_sampled: "File changes are sampled: some can be missing.",
  files_off: "File changes were not recorded.",
  how_programs: "Programs: recorded from outside the box as each one starts and ends.",
  how_connections: "Connections: recorded at the box's only way to the network.",
  how_files: "File changes: the writable folders compared at the start, during the session and at the end.",
  // the state of the session
  running: "Running since {time}", ended: "Ended {time}", lost: "Observation lost at {time}", unknownState: "State unknown",
  lostNote: "Nothing after this moment was observed.",
  reason_harness: "The agent exited.", reason_you: "You stopped it.", reason_aqt: "AQT was closed.", reason_tracer: "AQT's tracer stopped.",
  // programs
  exit: "exit {n}", signal: "signal {n}", stillRunning: "running", ended_: "ended", noEnd: "no end seen",
  background: "In the background.", backgroundEnded: "In the background; ended with the session.",
  burstSame: "{n} runs of the same command", burstMixed: "{n} runs with different arguments",
  burstZero: "all exit 0", burstFailed: "{n} not exit 0", burstRunning: "{n} running",
  // connections and files
  allowed: "allowed", refused: "refused", added: "added", modified: "modified", deleted: "deleted",
  // session events
  ev_started: "Session started", ev_ended: "Session ended", ev_stopped: "You stopped the session",
  "ev_tracer-lost": "Observation lost", "ev_source-off": "A source stopped recording", ev_other: "Session event",
  snapshot_start: "The file comparison had no complete starting snapshot.",
  snapshot_rescan: "A file snapshot during the session was incomplete.",
  snapshot_end: "The final file snapshot was incomplete.",
  network_recorder_lost: "AQT's network recorder stopped.",
  // durations
  ms: "{n} ms", s: "{n} s", min: "{m} min {s} s", h: "{h} h {m} min",
};
const W = WORDS;

export const HARNESSES = { claude: "Claude Code", codex: "Codex" };
export const SOURCES = ["program", "connection", "file", "session"];
const LAMPS = ["programs", "connections", "files"];
const COVERAGE = ["all", "sampled", "off"];
export const BURST_MIN = 4;           // this many runs of one program in a row, from one parent, become one row

// A session id is one path segment: letters, digits, dot, dash, underscore; it never starts with a dot.
export const SESSION_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;

export function harnessName(session) {
  const harness = session && session.harness;
  return HARNESSES[harness] || String(harness || "?");
}
// The last part of a path ("/home/you/code/shop-api/" -> "shop-api").
export function baseName(path) {
  const parts = String(path || "").split(/[\\/]+/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : String(path || "");
}

// Each source's coverage; anything the core does not state counts as off, so the page never claims more.
export function coverageOf(session) {
  const given = (session && session.coverage) || {};
  return Object.fromEntries(LAMPS.map((id) => [id, COVERAGE.includes(given[id]) ? given[id] : "off"]));
}
// full only when the core says full and every source is complete; none when AQT did not start it.
export function observedLevel(session) {
  if (!session || session.observed === "none") return "none";
  const all = Object.values(coverageOf(session)).every((x) => x === "all");
  return session.observed === "full" && all ? "full" : "partial";
}
const TONE = { all: "finished", sampled: "warn", off: "off" };
// The header's words: a stamp, one sentence, what was observed, a lamp per source with its count, what each
// incomplete source misses, and the line of what is never shown (always present).
export function observedWords(session) {
  const level = observedLevel(session);
  const coverage = coverageOf(session);
  const counts = (session && session.counts) || {};
  const lamps = level === "none" ? [] : LAMPS.map((id) => ({ id, label: W[id], coverage: coverage[id], word: W[`cov_${coverage[id]}`],
    tone: TONE[coverage[id]], count: coverage[id] === "off" ? null : (Number.isFinite(counts[id]) ? counts[id] : null) }));
  const limits = lamps.filter((x) => x.coverage !== "all").map((x) => W[`${x.id}_${x.coverage}`]);
  const how = lamps.filter((x) => x.coverage !== "off").map((x) => W[`how_${x.id}`]);
  return {
    level, lamps, limits, how, notShown: W.notShown,
    until: session && session.state === "lost" && session.ended ? session.ended : null,     // observed only until it was lost
    stamp: { full: W.stampFull, partial: W.stampPartial, none: W.stampNone }[level],
    title: { full: W.titleFull, partial: W.titlePartial, none: W.titleNone }[level],
    what: level === "full" ? W.whatFull : level === "partial" ? W.whatPartial : null,
    whatFiles: level !== "none" && coverage.files === "all" ? W.whatFiles : null,
    network: level !== "none" && coverage.connections === "all" ? W.network : null,
    filesNote: level !== "none" && coverage.files !== "off" ? W.filesNote : null,
    byAqt: level === "none" ? null : W.byAqt,
  };
}

function ms(iso) { const at = iso ? Date.parse(iso) : NaN; return Number.isFinite(at) ? at : null; }
function span(from, to) { const a = ms(from), b = ms(to); return a === null || b === null ? null : Math.max(0, b - a); }

// Why a session ended, in words; an unknown reason comes back as null and the page shows it as it came.
const REASONS = {
  harness_exited: W.reason_harness, stopped: W.reason_you, aqt_quit: W.reason_aqt, tracer_lost: W.reason_tracer,
  launcher_closed: "The session launcher closed.",
  "harness exited": W.reason_harness, "stopped by you": W.reason_you, "AQT quit": W.reason_aqt, "tracer lost": W.reason_tracer,
  "launcher lost": W.reason_tracer, "network recorder lost": W.network_recorder_lost,
};
export function reasonWords(reason) { return Object.hasOwn(REASONS, reason) ? REASONS[reason] : null; }

// running: since when and for how long; ended: when, how long it ran, why; lost: when AQT lost sight of it.
export function stateWords(session, now = Date.now()) {
  const s = session || {};
  const nowIso = new Date(now).toISOString();
  const reason = s.end_reason ? { words: reasonWords(s.end_reason), raw: String(s.end_reason) } : null;
  if (s.state === "running") return { state: "running", tone: "working", words: W.running, time: s.started, duration: span(s.started, nowIso), reason: null, note: null };
  if (s.state === "ended") return { state: "ended", tone: "finished", words: W.ended, time: s.ended, duration: span(s.started, s.ended), reason, note: null };
  if (s.state === "lost") return { state: "lost", tone: "blocked", words: W.lost, time: s.ended, duration: span(s.started, s.ended), reason, note: W.lostNote };
  return { state: String(s.state || "unknown"), tone: "later", words: W.unknownState, time: null, duration: null, reason, note: null };
}

// [dictionary key, values]: "450 ms", "2.4 s", "3 min 4 s", "1 h 12 min".
export function durationWords(millis) {
  if (millis === null || millis === undefined || !Number.isFinite(millis)) return null;
  const m = Math.max(0, millis);
  if (m < 1000) return [W.ms, { n: Math.round(m) }];
  if (m < 10000) return [W.s, { n: Math.round(m / 100) / 10 }];
  if (m < 60000) return [W.s, { n: Math.round(m / 1000) }];
  const total = Math.round(m / 1000);
  if (total < 3600) return [W.min, { m: Math.floor(total / 60), s: total % 60 }];
  return [W.h, { h: Math.floor(total / 3600), m: Math.floor((total % 3600) / 60) }];
}

// A command line as a person would type it: arguments with spaces or shell characters in single quotes.
export function commandText(event) {
  const argv = Array.isArray(event && event.argv) && event.argv.length ? event.argv : [event && event.exe ? event.exe : "?"];
  return argv.map((arg) => {
    const text = String(arg);
    return /^[A-Za-z0-9._:/@%+=,^-]+$/.test(text) ? text : `'${text.replace(/'/g, "'\\''")}'`;
  }).join(" ");
}

// The end of a program: its exit code, a signal, still running, or ended with the session (a detached job the box
// ended). word is short (the row's end), note is a sentence for the row's second line.
export function programOutcome(event, session, now = Date.now()) {
  const e = event || {};
  const running = (session && session.state) === "running";
  const endedWithBox = e.detached && e.ended && e.ended_by === "box";
  const duration = span(e.t, e.ended || (running && !e.ended ? new Date(now).toISOString() : null));
  if (!e.ended && (e.exit === null || e.exit === undefined)) {
    if (running) return { tone: "working", word: W.stillRunning, vars: {}, note: e.detached ? W.background : null, duration, live: true };
    return { tone: "later", word: W.noEnd, vars: {}, note: e.detached ? W.background : null, duration: null };
  }
  if (endedWithBox) return { tone: "finished", word: W.ended_, vars: {}, note: W.backgroundEnded, duration };
  if (e.exit === null || e.exit === undefined) return { tone: "finished", word: W.ended_, vars: {}, note: e.detached ? W.background : null, duration };
  if (e.exit < 0) return { tone: "warn", word: W.signal, vars: { n: -e.exit }, note: e.detached ? W.background : null, duration };
  return { tone: e.exit === 0 ? "finished" : "warn", word: W.exit, vars: { n: e.exit }, note: e.detached ? W.background : null, duration };
}
export function connectionOutcome(event) {
  return event && event.result === "allowed" ? { tone: "finished", word: W.allowed } : { tone: "blocked", word: W.refused };
}
const CHANGE_TONE = { added: "finished", modified: "info", deleted: "blocked" };
export function fileOutcome(event) {
  const change = event && event.change;
  return { tone: CHANGE_TONE[change] || "later", word: W[change] || String(change || "?") };
}
const EVENT_TONE = { started: "working", ended: "finished", stopped: "finished", "tracer-lost": "blocked", "source-off": "warn" };
export function sessionEventWords(event) {
  const { what, detail_code: code, detail_args: args, detail } = event || {};
  let detailWords = reasonWords(code || detail);
  if (code === "file_snapshot_failed")
    detailWords = W[`snapshot_${args?.phase}`] || W.snapshot_rescan;
  if (code === "network_recorder_lost") detailWords = W.network_recorder_lost;
  if (!code && detail === "files") detailWords = W.snapshot_rescan;
  return { tone: EVENT_TONE[what] || "later", words: W[`ev_${what}`] || W.ev_other, detail: detailWords || (detail ? String(detail) : ""),
    translated: !!detailWords };
}

// The events in order of seq, each once (a page and a live poll can overlap).
export function mergeEvents(list, incoming) {
  const bySeq = new Map((list || []).map((e) => [e.seq, e]));
  for (const e of incoming || []) if (e && Number.isFinite(e.seq)) bySeq.set(e.seq, e);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}
export function lastSeq(list) { return (list || []).reduce((top, e) => Math.max(top, e.seq), 0); }

// Rows to draw: one per event, except runs of the same program from the same parent (a loop), which become one
// burst row that keeps every run and says how they ended. A detached job is never folded into a burst.
function sameBurst(a, b) {
  return a.source === "program" && b.source === "program" && !a.detached && !b.detached
    && (a.exe || "") === (b.exe || "") && a.ppid === b.ppid && a.ppid !== undefined;
}
export function groupRows(events, min = BURST_MIN) {
  const out = [];
  let run = [];
  const flush = () => {
    if (run.length >= min) out.push(burstOf(run));
    else for (const event of run) out.push({ type: "event", key: `e${event.seq}`, event });
    run = [];
  };
  for (const event of events || []) {
    if (run.length && sameBurst(run[0], event)) { run.push(event); continue; }
    flush();
    if (event.source === "program" && !event.detached) run = [event];
    else out.push({ type: "event", key: `e${event.seq}`, event });
  }
  flush();
  return out;
}
function burstOf(events) {
  const first = events[0];
  const same = events.every((e) => commandText(e) === commandText(first));
  const ends = events.map((e) => ms(e.ended)).filter((x) => x !== null);
  const running = events.filter((e) => !e.ended && (e.exit === null || e.exit === undefined)).length;
  const failed = events.filter((e) => e.exit !== null && e.exit !== undefined && e.exit !== 0).length;
  return {
    type: "burst", key: `b${first.seq}`, events, count: events.length, same, exe: first.exe || (first.argv || [])[0] || "?",
    command: same ? commandText(first) : baseName(first.exe || (first.argv || [])[0]),
    first: first.t, last: ends.length ? new Date(Math.max(...ends)).toISOString() : null, running, failed,
  };
}
export function burstOutcome(burst) {
  if (burst.running) return { tone: "working", word: W.burstRunning, vars: { n: burst.running } };
  if (burst.failed) return { tone: "warn", word: W.burstFailed, vars: { n: burst.failed } };
  return { tone: "finished", word: W.burstZero, vars: {} };
}
export function burstWords(burst) { return [burst.same ? W.burstSame : W.burstMixed, { n: burst.count }]; }

// How deep each program sits under a shell the agent started (bash -c 'curl …' -> curl): seq -> 0, 1, 2 (at most 3).
// The agent's own process and its direct children are 0; other rows are 0.
export function depths(events) {
  const byPid = new Map();
  for (const e of events || []) if (e.source === "program" && e.pid !== undefined && !byPid.has(e.pid)) byPid.set(e.pid, e);
  const out = new Map();
  const depth = (e, guard = 0) => {
    if (out.has(e.seq)) return out.get(e.seq);
    const parent = byPid.get(e.ppid);
    const grand = parent ? byPid.get(parent.ppid) : null;
    const d = !parent || !grand || guard > 3 ? 0 : Math.min(3, depth(parent, guard + 1) + 1);
    out.set(e.seq, d);
    return d;
  };
  for (const e of events || []) if (e.source === "program") depth(e);
  return out;
}

// A connection's program: the command of the process that opened it, when that process is among the rows.
export function programOf(events, pid) {
  if (pid === null || pid === undefined) return null;
  const found = (events || []).find((e) => e.source === "program" && e.pid === pid);
  return found ? baseName((found.argv && found.argv[0]) || found.exe) : null;
}

// One line of a unified diff and its kind: added, removed, hunk header, file header or context.
export function diffLines(diff) {
  return String(diff || "").replace(/\n$/, "").split("\n").map((line) => ({
    text: line,
    kind: /^(\+\+\+|---) /.test(line) ? "head" : line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "same",
  }));
}
