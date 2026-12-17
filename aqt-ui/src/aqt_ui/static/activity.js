// What an observed session shows, without the DOM: which words its header may use (never more than AQT
// observed), the state of the session, one row per event and the condensing of bursts. The words are the English
// keys of the page's dictionary (i18n.js); app.js translates and draws them, and tests run this module on its own.
// Shapes: GET /api/sessions[/<id>] (Session) and GET /api/sessions/<id>/events (Event), see the activity contract.

export const WORDS = {
  // the header: how much AQT observed, and what it never shows
  stampFull: "Fully observed", stampPartial: "Partly observed", stampNone: "Not observed", until: "until {time}",
  titleFull: "Observed by AQT, not reported by the agent.",
  titlePartial: "Partly observed by AQT, not reported by the agent.",
  titleNone: "Not observed. Started outside AQT. This is the agent's own account.",
  titleNoneAqt: "Not observed. Started by AQT without its box. This is the agent's own account.",
  whatNone: "AQT saw no programs, connections or file changes of this session. The rows are what the agent's hooks reported.",
  whatFull: "This view shows every program the session started and every connection that left the box.",
  whatFiles: "This view shows every file that differs from the start in the folders the agent could write to.",
  whatPartial: "Only the sources whose lamp says all were recorded completely.",
  notShown: "Not shown: what it read, what happens on other computers and services, the content of encrypted connections, what the files it changed do when you or your tools run them, during or after the session.",
  network: "It ran in a closed box and reached the network only through AQT.",
  filesNote: "File changes include your own edits in those folders.",
  byAqt: "Recorded by AQT from outside the box, not written by the agent.",
  programs: "Programs", connections: "Connections", files: "File changes",
  cov_all: "all", cov_limited: "limited", cov_sampled: "sampled", cov_off: "off",
  programs_sampled: "Programs are sampled: very short ones can be missing.",
  programs_off: "Programs were not recorded.",
  connections_sampled: "Connections are sampled: some can be missing.",
  connections_off: "Connections were not recorded.",
  files_sampled: "File changes are sampled: some can be missing.",
  files_off: "File changes were not recorded.",
  // limited: complete only for a stated part (Windows: proxy-aware programs, the watched folders)
  programs_limited: "Programs are complete only for a stated part.",
  connections_limited: "Connections are complete only for programs that use AQT's recorder. Direct ones appear as AQT saw them.",
  files_limited: "File changes are complete only in the watched folders.",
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
  // a program outside the box opened a socket in a folder the box can reach (the box's own sockets are not counted)
  lateSocket: "A program outside the box opened a local socket in a folder the agent can reach ({path}, since {time}). Requests the agent sent it are not observed.",
  socketCheckOff: "AQT's check for local sockets that programs outside the box open later did not run.",
  "ev_late-socket": "A program outside the box opened a local socket",
  // durations
  ms: "{n} ms", s: "{n} s", min: "{m} min {s} s", h: "{h} h {m} min",
};
const W = WORDS;

export const HARNESSES = { claude: "Claude Code", codex: "Codex", pi: "pi" };
export const START_KEYS = { claude: "Start Claude Code, observed", codex: "Start Codex, observed", pi: "Start pi, observed" };
export const SOURCES = ["program", "connection", "file", "reads", "session"];
const LAMPS = ["programs", "connections", "files"];
const COVERAGE = ["all", "limited", "sampled", "off"];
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

// Each source's coverage; anything the core does not state counts as off, so the page never claims more. Files read
// are a fourth source only where the core recorded them (Linux sessions from 0.4 on): a session without the key has
// three lamps and says that reads were not recorded.
export function coverageOf(session) {
  const given = (session && session.coverage) || {};
  const ids = readsKnown(session) ? [...LAMPS, "reads"] : LAMPS;
  return Object.fromEntries(ids.map((id) => [id, COVERAGE.includes(given[id]) ? given[id] : "off"]));
}
// The core has a reads coverage for this session (it may still be off: switched off for the session).
export function readsKnown(session) { return !!session && !!session.coverage && Object.hasOwn(session.coverage, "reads"); }
// Files read were recorded, completely (all) or in part (partly: a program rearranged its folders, or the tracer stopped).
export function readsRecorded(session) { return readsKnown(session) && ["all", "sampled"].includes(session.coverage.reads); }
// The first own mount of a session's programs: { program (its name), call, t }, or null.
export function ownMount(session) {
  const m = session && session.own_mounts;
  return m && typeof m === "object" ? { program: baseName(m.exe || m.program || "?"), call: String(m.syscall || ""), t: m.t || null } : null;
}
// A session AQT did not observe was started outside AQT, unless the core says AQT started it without its box
// (origin "aqt": the first run's start when the box is not available).
export function startedByAqt(session) { return !!session && session.origin === "aqt"; }
// Sockets that programs outside the box opened during the session in folders the box can reach: [{ path, since }].
export function lateSockets(session) {
  const rows = Array.isArray(session && session.late_sockets) ? session.late_sockets : [];
  return rows.filter((x) => x && x.path).map((x) => ({ path: String(x.path), since: x.since || null }));
}
// full only when the core says full, every source is complete and no outside socket appeared; none when AQT did
// not observe it.
// A session that did not run in a box (Windows: contained false) is never fully observed.
export function observedLevel(session) {
  if (!session || session.observed === "none") return "none";
  const all = Object.values(coverageOf(session)).every((x) => x === "all");
  return session.observed === "full" && all && !lateSockets(session).length && session.contained !== false ? "full" : "partial";
}
const TONE = { all: "finished", limited: "warn", sampled: "warn", off: "off" };
// The header's words: a stamp, one sentence, what was observed, a lamp per source with its count, what each
// incomplete source misses, and the line of what is never shown (always present).
export function observedWords(session) {
  const level = observedLevel(session);
  const coverage = coverageOf(session);
  const counts = (session && session.counts) || {};
  const platform = platformOf(session);
  const lamps = level === "none" ? [] : Object.keys(coverage).map((id) => ({ id, label: W[id], coverage: coverage[id],
    word: id === "reads" && coverage[id] === "sampled" ? W.cov_partly : W[`cov_${coverage[id]}`],
    tone: TONE[coverage[id]], count: coverage[id] === "off" ? null : (Number.isFinite(counts[id]) ? counts[id] : null) }));
  const told = platformWords(session, level, coverage);          // macOS, Windows: what the platform observes, or null
  const mount = level === "none" ? null : ownMount(session);
  // a program that mounted for itself: its own amber line says why reads are partly recorded (it replaces the general one)
  const limits = told && told.usual ? [] : lamps.filter((x) => x.coverage !== "all" && !(x.id === "reads" && mount))
    .map((x) => (told && told.limit[x.id]) || W[`${x.id}_${x.coverage}`]);
  const reads = level !== "none" && readsRecorded(session);
  if (told && told.mismatch && coverage.programs === "all") limits.unshift(told.limit.programs);
  const how = lamps.filter((x) => x.coverage !== "off").map((x) => (x.id === "reads" ? [W.how_reads, { agent: harnessName(session) }]
    : W[`how_${x.id}_${platform}`] || W[`how_${x.id}`]));
  const programDetails = [coverage.programs !== "off" && told?.looks, told?.programCount].filter(Boolean);
  if (programDetails.length) how.splice(coverage.programs === "off" ? 0 : 1, 0, ...programDetails);
  return {
    level, lamps, limits, how, notShown: reads ? W.notShownReads : W.notShown, platform,
    // a Linux session from before 0.4: the files it read were not recorded (said beside the lamps)
    readsNote: level !== "none" && platform === "linux" && !readsKnown(session) ? W.readsNotRecorded : null,
    ownMount: mount,
    notShownMore: told ? told.notShown : null, boxTitle: told ? told.boxTitle : W.boxAllowed, contained: !told || told.contained,
    whatVars: told ? told.vars : {}, watched: told ? told.watched : [], services: told ? told.services : [],
    // amber lines beside the limits: each outside socket, and a check that did not run (never shown as passed)
    lateSockets: level === "none" ? [] : lateSockets(session),
    socketCheckOff: level !== "none" && !!session && session.late_socket_check === "off",
    until: session && session.state === "lost" && session.ended ? session.ended : null,     // observed only until it was lost
    stamp: { full: W.stampFull, partial: W.stampPartial, none: W.stampNone }[level],
    // the lead line stays "Observed by AQT, not reported by the agent." on macOS and Windows (s6 plan, section 3)
    title: level === "none" ? (startedByAqt(session) ? W.titleNoneAqt : W.titleNone)
      : told ? W.titleFull : { full: W.titleFull, partial: W.titlePartial }[level],
    what: told && told.usual ? told.what : level === "full" ? (reads ? W.whatFullReads : W.whatFull) : level === "partial" ? W.whatPartial : W.whatNone,
    // macOS: the programs line closes the paragraph (when it is not among the limits); [key, vars] or null
    programsLine: told && told.usual ? told.programs || null : null,
    // macOS: the session's programs were found by their parent process (the sandbox self-test failed): an amber line
    membershipTree: level !== "none" && !!(told && told.tree) ? W.macTree : null,
    whatFiles: level !== "none" && coverage.files === "all" && !(told && told.usual) && !(level === "full" && reads) ? W.whatFiles : null,
    network: level !== "none" && coverage.connections === "all" && !told ? W.network : null,
    filesNote: level !== "none" && coverage.files !== "off" ? W.filesNote : null,
    byAqt: level === "none" ? null : told && !told.contained ? W.byAqtUnboxed : W.byAqt,
    // files are compared every n seconds: what lived only between two looks is not shown (Details)
    filesChecked: level === "none" ? null : grantNotes(session).find((note) => note.code === "files_checked_every_n") || null,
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
// A program in the background outlived the program that started it. Logs before A2 only have detached, which the
// tracer set on nearly every row; background replaces it where the core sends it.
export function isBackground(event) {
  const e = event || {};
  return e.background === undefined || e.background === null ? !!e.detached : !!e.background;
}
// macOS knows the exit code of the agent's own program only: the others carry exit_known: false.
export function exitUnknown(event) { return !!event && event.exit_known === false && (event.exit === null || event.exit === undefined); }
export function programOutcome(event, session, now = Date.now()) {
  const raw = event || {};
  const e = { ...raw, detached: isBackground(raw) };
  const running = (session && session.state) === "running";
  const endedWithBox = e.detached && e.ended && e.ended_by === "box";
  const duration = span(e.t, e.ended || (running && !e.ended ? new Date(now).toISOString() : null));
  if (!e.ended && (e.exit === null || e.exit === undefined)) {
    if (running) return { tone: "working", word: W.stillRunning, vars: {}, note: e.detached ? W.background : null, duration, live: true };
    return { tone: "later", word: W.noEnd, vars: {}, note: e.detached ? W.background : null, duration: null };
  }
  if (endedWithBox) return { tone: "finished", word: W.ended_, vars: {}, note: W.backgroundEnded, duration };
  if (e.exit === null || e.exit === undefined) return { tone: "finished", word: W.ended_, vars: {}, note: e.detached ? W.background : null, duration,
    noExit: exitUnknown(e) };
  if (e.exit < 0) return { tone: "warn", word: W.signal, vars: { n: -e.exit }, note: e.detached ? W.background : null, duration };
  return { tone: e.exit === 0 ? "finished" : "warn", word: W.exit, vars: { n: e.exit }, note: e.detached ? W.background : null, duration };
}
// A direct connection (Windows) was sampled from the system's connection table: address and port, no result.
export function isDirect(event) { return !!event && event.via === "direct"; }
export function connectionOutcome(event) {
  if (isDirect(event)) return { tone: "info", word: W.direct };
  return event && event.result === "allowed" ? { tone: "finished", word: W.allowed } : { tone: "blocked", word: W.refused };
}
const CHANGE_TONE = { added: "finished", modified: "info", deleted: "blocked" };
export function fileOutcome(event) {
  const change = event && event.change;
  return { tone: CHANGE_TONE[change] || "later", word: W[change] || String(change || "?") };
}
const EVENT_TONE = { started: "working", ended: "finished", stopped: "finished", "tracer-lost": "blocked", "source-off": "warn",
  "late-socket": "warn", "own-mount": "warn" };
export function sessionEventWords(event) {
  const { what, detail_code: code, detail_args: args, detail } = event || {};
  if (code === "late_socket") return { tone: "warn", words: W["ev_late-socket"], detail: String((args && args.path) || ""), translated: false };
  if (code === "own_mount" || what === "own-mount") {
    return { tone: "warn", words: W["ev_own-mount"], detail: [baseName((args && args.program) || event.exe || ""), (args && args.call) || event.syscall || ""]
      .filter(Boolean).join(" · "), translated: false };
  }
  let detailWords = reasonWords(code || detail);
  if (code === "file_snapshot_failed")
    detailWords = W[`snapshot_${args?.phase}`] || W.snapshot_rescan;
  if (code === "network_recorder_lost") detailWords = W.network_recorder_lost;
  if (code === "outside_aqt") detailWords = W.startedOutside;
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
  return a.source === "program" && b.source === "program" && !isBackground(a) && !isBackground(b) && !a.aqt_hook && !b.aqt_hook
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
    if (event.source === "program" && !isBackground(event) && !event.aqt_hook) run = [event];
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
    unknown: events.filter((e) => e.ended && exitUnknown(e)).length,
  };
}
// "all exit 0" only when every exit code is known; runs without one say so (macOS).
function endsWords(unit) {
  if (unit.running) return { tone: "working", word: W.burstRunning, vars: { n: unit.running } };
  if (unit.failed) return { tone: "warn", word: W.burstFailed, vars: { n: unit.failed } };
  if (unit.unknown) return { tone: "finished", word: W.ended_, vars: {}, noExit: unit.unknown === unit.count ? [W.exitsUnknown, {}] : [W.someExitsUnknown, { n: unit.unknown }] };
  return { tone: "finished", word: W.burstZero, vars: {} };
}
export function burstOutcome(burst) { return endsWords(burst); }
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

// A connection's program: the command of the process that opened it, when that process is among the rows. A process
// can run several programs one after another (exec): the one it ran last before the connection (before: its seq).
export function programOf(events, pid, before = Infinity) {
  if (pid === null || pid === undefined) return null;
  let found = null;
  for (const e of events || []) if (e.source === "program" && e.pid === pid && e.seq < before) found = e;
  return found ? baseName((found.argv && found.argv[0]) || found.exe) : null;
}

// One line of a unified diff and its kind: added, removed, hunk header, file header or context.
export function diffLines(diff) {
  return String(diff || "").replace(/\n$/, "").split("\n").map((line) => ({
    text: line,
    kind: /^(\+\+\+|---) /.test(line) ? "head" : line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "same",
  }));
}

// ---- A2: the agent's account beside what AQT saw ---------------------------------------------------------------
// The hook records of a session are the agent's own account: one `tool` row per tool call (call_id, tool, summary,
// result). Observed rows it caused carry tool_call; a call with no observed effect where one is expected carries
// unmatched. The view draws each call (the agent said) heading the rows AQT saw for it, and keeps every other
// observed row visible, marked as not in the agent's account. Rows that only add bulk fold into one row that opens:
// the programs of one process (an exec chain), AQT's own hook runs, connections to one host, and the files in the
// Git data, the agent's own folder, the cache and the temporary folder. Files that run later are pinned on top.
Object.assign(WORDS, {
  // the two lanes and their key
  laneTitle: "Steps and what AQT saw", laneNoneTitle: "The agent's account",
  agentSaid: "Agent said", aqtSaw: "AQT saw",
  keyAgent: "The steps the agent reported itself (its tool calls).",
  keyAqt: "Recorded by AQT from outside the box.",
  unlinked: "Not in the agent's account",
  keyUnlinked: "AQT saw it, but the agent reported no step for it.",
  unsure: "Not tied to one step",
  keyUnsure: "AQT saw it, but a step that failed or more than one step could have caused it.",
  shownApart: "AQT saw something this step may have caused. It is shown apart because it cannot be tied to this step alone.",
  presumed: "Presumed: AQT noticed this change only some time after the step. It may also come from something else.",
  noLane: "The agent reported no steps for this session. Only what AQT saw is shown.",
  noneRows: "Reported by the agent's hooks. AQT did not observe this session.",
  toolOk: "done", toolError: "error", toolNone: "no result", toolRefused: "refused and recorded",
  startedOutside: "Started outside AQT; known only from the agent's hook records.",
  toolFrom: "From the agent's hook records, not observed by AQT.",
  toolPending: "A step of the agent further down the log.",
  unmatchedProgram: "AQT saw no program for this command.",
  unmatchedFile: "AQT saw no file change for this edit.",
  unmatchedOther: "AQT saw nothing for this step.",
  unmatchedSampled: "This source was only sampled in this session, so the row can be missing.",
  nothingRead: "Reading leaves no row: AQT does not record what the agent reads.",
  nothingLinked: "AQT saw nothing linked to this step.",
  // folded rows
  chain: "One process: {chain}", ownProgram: "The agent's own program.",
  hooksTitle: "AQT's own hook runs",
  hostRefused: "{n} refused", changeOne: "1 change", changeMany: "{n} changes",
  place_project: "Project folder", place_allowed: "Folder you allowed", place_worktree_git: "Git data of this worktree",
  place_harness: "{agent}'s own files", place_cache: "Download cache", place_temp: "Temporary folder and home",
  place_other: "Other folder",
  namesOnly: "Names and sizes only.", deletedAtEnd: "Deleted at the end of the session.",
  notStored: "content not stored",
  notStoredWhy: "AQT does not store the content of this file, because files like it can hold keys. Open the file yourself to see what it contains now.",
  secretName: "AQT keeps no content of files whose names usually hold secrets.",
  // files that run later
  runsLater: "Runs later", runsLaterLede: "Git or {agent} runs or follows these files later, outside the box.",
  whyGitHook: "Git runs this file at commits, pushes and similar steps.",
  whyGitConfig: "Git follows this file in every command.",
  whyMcp: "{agent} starts the programs listed in this file.",
  whyHarness: "{agent} follows this file in later sessions.",
  // what the box allowed (names in the header; paths only under Details)
  line_write: "Write", line_write_kept: "Write, kept between sessions", line_write_temp: "Write, deleted at the end",
  line_read: "Read", line_network: "Network", line_hidden: "Hidden",
  g_project: "the project folder", g_worktree_git: "this worktree's Git data in {repo}",
  g_harness_state: "{agent}'s own settings, login and history",
  g_harness_state_mac: "{agent}'s own settings and history",
  // macOS: the box hides the keychain; where the login really is AQT does not check, so the words claim no more
  g_keychain_mac: "the macOS keychain, where Claude Code normally keeps its login",
  g_aqt_cache: "a download cache that only observed sessions use",
  g_box_home_tmp: "a private temporary folder and home folder",
  g_system: "the system and its installed programs", g_harness_program: "{agent}", g_aqt_parts: "AQT's recorder parts",
  g_dev_tools: "your developer tools: {tools}", g_allowed_folder: "{folder} (added by you)",
  g_web_via_recorder: "web connections (HTTP, HTTPS) through AQT's recorder. Everything else is closed, including SSH.",
  g_everything_else: "everything else. That includes the rest of your home folder, SSH keys, password stores, browser profiles, the desktop session, Docker and other local services.",
  devLocalBin: "your own programs",
  n_git_author_passed: "Git author name and e-mail are passed in. Your Git settings and signing key are not.",
  n_local_sockets_inside: "Programs in the box can talk to each other over local sockets. Sockets of outside programs found at the start were blocked. If one appears later in a folder the agent can reach, this header says so.",
  n_no_ssh_or_git_login: "The agent can commit. Pulling from and pushing to remotes that need a login stays with you.",
  n_macos_lan_same_port: "Another program listening at one of this Mac's network addresses on the same port number as AQT's recorder would be reachable from the box.",
  n_claude_box_login: "Claude Code signed in with the token from your Keychain, passed in CLAUDE_CODE_OAUTH_TOKEN. Programs in the box can read it. Where it would appear in this log, AQT writes [hidden].",
  n_files_checked_every_n: "Files are checked every {n} seconds; a file created and removed between two checks is not shown.",
  // Allow folder…: why a folder was refused
  r_home_folder: "This is your whole home folder. Choose a folder inside it.",
  r_ssh_keys: "This folder holds your SSH keys. AQT never gives it to an agent.",
  r_gpg_keys: "This folder holds your GnuPG keys. AQT never gives it to an agent.",
  r_keyring: "This folder holds your passwords (a keyring). AQT never gives it to an agent.",
  r_browser_profile: "This is a browser profile with your logins. AQT never gives it to an agent.",
  r_login_folder: "This holds logins to cloud services or package registries. AQT never gives it to an agent.",
  r_contains_secrets: "This folder contains keys or logins. Choose a folder that does not.",
  r_not_found: "This folder does not exist.", r_not_a_folder: "This is a file, not a folder.",
  r_inside_project: "This folder is inside the project. The agent can already write there.",
  r_already_allowed: "This folder is already allowed.",
  // Observe every start
  obsTitle: "Observe every start",
  obsEffect: "When you type claude or codex in a new terminal, AQT starts it in its box and observes it.",
  obsHow: "AQT puts a folder with one small start program per agent first in your PATH. The files it changes for that are backed up; switching off restores them.",
  obsUpdates: "The agents' own updates keep working.",
  obsOpen: "Terminals that are already open keep the old start until you open a new one.",
});

const FILE_TOOLS = new Set(["Edit", "MultiEdit", "Write", "NotebookEdit", "apply_patch"]);
const PROGRAM_TOOLS = new Set(["Bash", "shell", "exec_command", "local_shell"]);
const READ_TOOLS = new Set(["Read", "Glob", "Grep", "LS", "NotebookRead"]);
const ONE_FILE_TOOLS = new Set(["Read", "NotebookRead"]);
const FOLDED_PLACES = new Set(["worktree_git", "harness", "cache", "temp"]);
export const PLACE_ORDER = ["project", "allowed", "other", "worktree_git", "harness", "cache", "temp"];

// A tool's name as a person reads it: "Bash", "Edit"; an MCP tool "mcp__github__create_issue" -> "github: create_issue".
export function toolName(tool) {
  const name = String(tool || "?");
  const mcp = /^mcp__([^_].*?)__(.+)$/.exec(name);
  return mcp ? `${mcp[1]}: ${mcp[2]}` : name;
}

// The place of a file row. Logs before A2 have none: the project when the row is under the project folder.
export function placeOf(event, session) {
  const e = event || {};
  if (e.place) return String(e.place);
  return !e.root || !session || !session.project || e.root === session.project ? "project" : "other";
}

// The agent's own program (Claude Code, Codex): the core marks it with harness: true; an older log has the first
// program named like the harness.
function ownProgramSeq(events, session) {
  const marked = (events || []).find((e) => e && e.source === "program" && e.harness);
  if (marked) return marked.seq;
  const name = session && session.harness;
  const first = (events || []).find((e) => e && e.source === "program");
  return first && name && baseName((first.argv && first.argv[0]) || first.exe) === name ? first.seq : null;
}

// A program whose process went on as another program (exec): it has no exit of its own.
function replaced(event) { return event.exit === null || event.exit === undefined; }

function newGroup(kind, key, unit) {
  return { type: kind, key, seq: unit.seq, t: unit.t, members: [] };
}
function times(units) {
  const starts = units.map((u) => ms(u.t)).filter((x) => x !== null);
  const ends = units.map((u) => ms((u.event && u.event.ended) || u.t)).filter((x) => x !== null);
  return { first: starts.length ? new Date(Math.min(...starts)).toISOString() : null,
    last: ends.length ? new Date(Math.max(...ends)).toISOString() : null };
}

// The rows of one scope (a whole log, or the rows one tool call caused), oldest first. Unit types:
//   event  one row; a program carries chain (every program of its process, the row shows the last)
//   burst  runs of the same program from the same parent (a loop), as before
//   hooks  AQT's own hook runs, one row          host   connections to one host (two or more)
//   place  file changes in a folded place: Git data, the agent's own files, the cache, the temporary folder
// A file that runs later never folds: it stays a row of its own wherever it is (and is pinned on top as well).
// prefix keeps the keys of a nested scope apart from the page's other keys. Nothing is dropped: every event is
// in exactly one unit.
export function foldRows(events, session, { prefix = "", min = BURST_MIN } = {}) {
  const own = ownProgramSeq(events, session);
  const items = [];
  const chains = new Map();
  for (const e of events || []) {
    if (!e || !Number.isFinite(e.seq)) continue;
    if (e.source === "program") {
      const open = e.pid !== undefined && e.pid !== null ? chains.get(e.pid) : null;
      if (open && replaced(open.event)) {          // the same process became another program
        open.chain.push(e);
        open.event = e;
        open.hook = open.hook || !!e.aqt_hook;
        continue;
      }
      const unit = { type: "event", key: `${prefix}e${e.seq}`, seq: e.seq, t: e.t, event: e, chain: [e], hook: !!e.aqt_hook,
        own: e.seq === own };
      if (e.pid !== undefined && e.pid !== null) chains.set(e.pid, unit);
      items.push(unit);
    } else items.push({ type: "event", key: `${prefix}e${e.seq}`, seq: e.seq, t: e.t, event: e, chain: null });
  }
  // fold: AQT's hook runs, connections by host, files in folded places (each group where its first row was)
  const out = [];
  const groups = new Map();
  for (const unit of items) {
    const e = unit.event;
    let kind = null, id = null;
    if (e.source === "program" && unit.hook) [kind, id] = ["hooks", "hooks"];
    else if (e.source === "connection") [kind, id] = ["host", `host:${isDirect(e) ? "direct:" : ""}${e.host}`];
    else if (e.source === "file" && !e.runs_later && FOLDED_PLACES.has(placeOf(e, session))) [kind, id] = ["place", `place:${placeOf(e, session)}`];
    else if (e.source === "reads" && e.what === "opened" && e.program !== undefined && e.program !== null) [kind, id] = ["reads", `reads:${e.program}`];
    if (!kind) { out.push(unit); continue; }
    let group = groups.get(id);
    if (!group) {
      group = newGroup(kind, `${prefix}g${unit.seq}`, unit);
      if (kind === "host") group.host = e.host;
      if (kind === "place") group.place = placeOf(e, session);
      groups.set(id, group);
      out.push(group);
    }
    group.members.push(unit);
  }
  const folded = out.map((unit) => {
    if ((unit.type === "host" || unit.type === "reads") && unit.members.length === 1) return unit.members[0];
    if (unit.type === "reads") return Object.assign(unit, readsSummary(unit.members));
    if (unit.type === "hooks") return Object.assign(unit, hooksSummary(unit.members));
    if (unit.type === "host") return Object.assign(unit, hostSummary(unit.members, events));
    if (unit.type === "place") return Object.assign(unit, placeSummary(unit.members));
    return unit;
  });
  // bursts: a loop of the same program from the same parent, each its own short process
  const rows = [];
  let run = [];
  const single = (u) => u.type === "event" && u.event.source === "program" && u.chain.length === 1 && !u.hook && !u.own && !isBackground(u.event);
  const flush = () => {
    if (run.length >= min) rows.push({ ...burstOf(run.map((u) => u.event)), key: `${prefix}b${run[0].seq}`, seq: run[0].seq, t: run[0].t });
    else rows.push(...run);
    run = [];
  };
  for (const unit of folded) {
    if (run.length && single(unit) && sameBurst(run[0].event, unit.event)) { run.push(unit); continue; }
    flush();
    if (single(unit)) run = [unit]; else rows.push(unit);
  }
  flush();
  return rows;
}
function endOf(unit) { return unit.event; }
function hooksSummary(members) {
  const last = members.map(endOf);
  return { count: members.length, programs: members.reduce((n, u) => n + u.chain.length, 0), ...times(members),
    running: last.filter((e) => !e.ended && replaced(e)).length,
    failed: last.filter((e) => e.exit !== null && e.exit !== undefined && e.exit !== 0).length,
    unknown: last.filter((e) => e.ended && exitUnknown(e)).length };
}
function hostSummary(members, events) {
  const rows = members.map(endOf);
  const sum = (field) => rows.reduce((n, e) => n + (Number.isFinite(e[field]) ? e[field] : 0), 0);
  const programs = [...new Set(rows.map((e) => programOf(events, e.pid, e.seq)).filter(Boolean))];
  return { count: rows.length, bytes_out: sum("bytes_out"), bytes_in: sum("bytes_in"), ports: [...new Set(rows.map((e) => e.port))],
    refused: rows.filter((e) => !isDirect(e) && e.result !== "allowed").length, direct: rows.filter(isDirect).length, programs, ...times(members) };
}
function readsSummary(members) {
  const rows = members.map(endOf);
  return { count: rows.length, program: baseName(rows[0].exe || "?"), names: rows.slice(0, 3).map((e) => baseName(e.path)),
    keys: rows.filter((e) => e.sensitive).length, ...times(members) };
}
function placeSummary(members) {
  const rows = members.map(endOf);
  const by = (change) => rows.filter((e) => e.change === change).length;
  return { count: rows.length, added: by("added"), modified: by("modified"), deleted: by("deleted"),
    runsLater: rows.filter((e) => e.runs_later).length, ...times(members) };
}
// How a folded group ended, like a burst: hook runs by exit, a host by refusals.
export function groupOutcome(unit) {
  if (unit.type === "hooks") return endsWords(unit);
  if (unit.type === "host") {
    if (unit.direct === unit.count) return { tone: "info", word: W.direct, vars: {} };
    if (unit.refused === unit.count) return { tone: "blocked", word: W.refused, vars: {} };
    if (unit.refused) return { tone: "warn", word: W.hostRefused, vars: { n: unit.refused } };
    return { tone: "finished", word: W.allowed, vars: {} };
  }
  return null;
}

// The steps of a session: each tool call heads the units of the rows it caused, the other units keep their place
// and are marked unlinked (not in the agent's account) when the session has the agent's account at all. Session
// events, AQT's own hook runs and the agent's own program are never marked: they explain themselves. A change the
// core could not tie to one step (maybe_tool_calls: a failed step, or several, also lookalike commands once masked)
// is marked unsure instead, as is a folded group of only such rows, and those steps are marked apart. A step whose
// change the core links only as presumed (tool_call_presumed: noticed well after the step) says so.
const maybeOf = (e) => !!e && Array.isArray(e.maybe_tool_calls) && e.maybe_tool_calls.length > 0;
export function laneRows(events, session) {
  const calls = new Map();
  const caused = new Map();
  const rest = [];
  for (const e of events || []) {
    if (!e || e.source !== "tool") continue;
    const id = e.call_id || `seq${e.seq}`;
    const known = calls.get(id);
    calls.set(id, known ? { ...known, tool: { ...known.tool, ...e, seq: known.tool.seq, t: known.tool.t } } : { tool: e });
  }
  const linkOf = readLinks(events, calls);
  const apart = new Set();
  for (const e of events || []) {
    if (!e || e.source === "tool") continue;
    if (Array.isArray(e.maybe_tool_calls)) for (const id of e.maybe_tool_calls) apart.add(id);
    const call = linkOf(e);
    if (call !== null) {
      if (!caused.has(call)) caused.set(call, []);
      caused.get(call).push(e);
    } else rest.push(e);
  }
  for (const id of caused.keys()) if (!calls.has(id)) calls.set(id, { tool: null });     // its call is on a later page
  const counted = Number((session && session.counts && session.counts.tools) || 0);
  const lane = calls.size > 0 || counted > 0;
  const units = foldRows(rest, session);
  for (const unit of units) {
    const quiet = unit.type === "hooks" || unit.type === "reads" || (unit.type === "event" && (unit.event.source === "session"
      || unit.event.source === "reads" || unit.own));
    unit.unsure = lane && (unit.type === "event" ? maybeOf(unit.event)
      : Array.isArray(unit.members) && unit.members.length > 0 && unit.members.every((m) => maybeOf(m.event)));
    unit.unlinked = lane && !quiet && !unit.unsure;
  }
  for (const [id, call] of calls) {
    const rows = caused.get(id) || [];
    const head = call.tool;
    const firstRow = rows.length ? rows.reduce((a, b) => (a.seq <= b.seq ? a : b)) : null;
    const seq = head ? Math.min(head.seq, firstRow ? firstRow.seq : Infinity) : firstRow.seq;
    const key = head ? `t${head.seq}` : `tp${firstRow.seq}`;
    units.push({ type: "tool", key, seq, t: head ? head.t : firstRow.t, tool: head, call_id: id, count: rows.length,
      caused: foldRows(rows, session, { prefix: `${key}:` }), unmatched: !!(head && head.unmatched) && rows.length === 0,
      apart: apart.has(id), presumed: rows.some((e) => e.tool_call_presumed === true) });
  }
  units.sort((a, b) => a.seq - b.seq);
  return { units, lane };
}

// What a tool call's card says: its name, the result the agent reported, and, when AQT saw nothing for it, why
// (flagged when the core says an effect was expected).
export function toolWords(unit, session) {
  const tool = unit.tool || {};
  const result = tool.result === "ok" ? { word: W.toolOk, tone: "ok" } : tool.result === "error" ? { word: W.toolError, tone: "error" }
    : tool.result === "refused" ? { word: W.toolRefused, tone: "error" }
    : { word: W.toolNone, tone: "none" };
  const none = observedLevel(session) === "none";
  let saw = null;
  if (!none && !unit.count && tool.result !== "refused") {
    const coverage = coverageOf(session);
    const kind = PROGRAM_TOOLS.has(tool.tool) ? "programs" : FILE_TOOLS.has(tool.tool) ? "files" : null;
    // macOS samples programs: a command with no program seen is expected there, not a finding (never the amber flag)
    if (kind === "programs" && platformOf(session) === "macos" && coverage.programs !== "all") saw = { tone: "quiet", words: [W.macNoProgram] };
    else if (unit.apart) saw = { tone: "quiet", words: [W.shownApart] };
    else if (unit.unmatched) {
      saw = { tone: "warn", words: [kind === "programs" ? W.unmatchedProgram : kind === "files" ? W.unmatchedFile : W.unmatchedOther] };
      if (kind && coverage[kind] !== "all") saw.words.push(W.unmatchedSampled);
    } else if (READ_TOOLS.has(tool.tool) && readsRecorded(session)) {
      // reads were recorded: no open of the file within the call (Claude Code can answer a repeated Read without opening it)
      saw = { tone: "quiet", words: [ONE_FILE_TOOLS.has(tool.tool) && tool.path ? W.noOpenSeen : W.nothingLinked] };
    } else saw = { tone: "quiet", words: [READ_TOOLS.has(tool.tool) ? W.nothingRead : W.nothingLinked] };
  }
  return { name: unit.tool ? toolName(tool.tool) : null, summary: tool.summary || "", result, saw, pending: !unit.tool,
    flagged: !!saw && saw.tone === "warn", note: unit.presumed ? W.presumed : null };
}

// Files that Git or the agent will run or obey later, the newest row of each, oldest first: pinned on top.
export function pinnedFiles(events) {
  const latest = new Map();
  for (const e of events || []) if (e && e.source === "file" && e.runs_later) latest.set(`${e.root || ""}\u0000${e.path}`, e);
  return [...latest.values()].sort((a, b) => a.seq - b.seq);
}
// Why a pinned file matters, in one sentence ({agent} is the harness's name).
export function runsLaterWhy(event) {
  const path = String((event && event.path) || "");
  const git = (event && event.place) === "worktree_git" || /(^|\/)\.git\//.test(path);
  if (git && /(^|\/)hooks\//.test(path)) return W.whyGitHook;
  if (git && /(^|\/)config$/.test(path)) return W.whyGitConfig;
  if (/(^|\/)\.mcp\.json$/.test(path)) return W.whyMcp;
  return W.whyHarness;
}

// ---- what the box allowed: lines of names from the core's grant rows (paths go under Details) -------------------
export const GRANT_LINES = [["write", W.line_write, "pencil"], ["write_kept", W.line_write_kept, "pencil"],
  ["write_temp", W.line_write_temp, "pencil"], ["read", W.line_read, "eye"], ["network", W.line_network, "world"],
  ["hidden", W.line_hidden, "lock"]];
const LINE_OF_CODE = { aqt_cache: "write_kept", box_home_tmp: "write_temp" };
const LINE_OF_MODE = { write: "write", write_temp: "write_temp", read: "read", network: "network", hidden: "hidden" };
const GRANT_ORDER = ["project", "worktree_git", "harness_state", "harness_state_mac", "aqt_cache", "box_home_tmp", "system", "harness_program", "aqt_parts",
  "dev_tools", "allowed_folder", "web_via_recorder", "everything_else"];
const DEV_TOOL_NAMES = [[/(^|\/)\.local\/share\/uv(\/|$)/, "uv"], [/(^|\/)\.nvm(\/|$)/, "Node (nvm)"], [/(^|\/)\.(cargo|rustup)(\/|$)/, "Rust"],
  [/(^|\/)\.local\/bin(\/|$)/, W.devLocalBin]];
function repoOf(path) {
  const text = String(path || "");
  const at = text.indexOf("/.git");
  return baseName(at > 0 ? text.slice(0, at) : text);
}
// lines: [{ id, label, glyph, items: [{ code, words, vars, byUser, paths, text }] }], in a fixed order, empty lines
// left out. Logs before A2 send {write: [...], read: [...], hidden: [...]}: their items are the paths as they came.
export function grantLines(session) {
  const given = session && session.grants;
  if ((!given || typeof given !== "object") && platformOf(session) !== "macos") return [];
  const grants = given && typeof given === "object" ? given : [];
  const agent = harnessName(session);
  const lines = new Map(GRANT_LINES.map(([id]) => [id, []]));
  if (!Array.isArray(grants)) {
    for (const id of ["write", "read", "hidden"]) {
      for (const path of Array.isArray(grants[id]) ? grants[id] : []) lines.get(id).push({ code: null, words: null, vars: {}, text: String(path), paths: [], raw: true });
    }
  } else {
    const tools = [];
    for (const row of grants) {
      if (!row || typeof row !== "object") continue;
      const line = LINE_OF_CODE[row.code] || LINE_OF_MODE[row.mode];
      if (!line) continue;
      if (row.code === "dev_tools") { tools.push(row); continue; }
      const words = W[`g_${row.code}`] || null;
      const same = words && row.code !== "allowed_folder" && lines.get(line).find((item) => item.code === row.code);
      if (same) { if (row.path) same.paths.push(String(row.path)); continue; }      // one name, several mounts
      const vars = { agent, repo: row.repo || repoOf(row.path), folder: row.name || baseName(row.path) };
      lines.get(line).push({ code: row.code || null, words, vars, byUser: !!row.by_user, paths: row.path ? [String(row.path)] : [],
        text: words ? null : String(row.label || row.name || baseName(row.path) || row.code || "?"), mode: row.mode });
    }
    if (tools.length) {
      const names = [...new Set(tools.map((row) => row.name || (DEV_TOOL_NAMES.find(([re]) => re.test(String(row.path || ""))) || [])[1]
        || baseName(row.path)))];
      lines.get("read").push({ code: "dev_tools", words: W.g_dev_tools, vars: { agent }, tools: names, paths: tools.map((r) => String(r.path || "")).filter(Boolean),
        byUser: false, text: null, mode: "read" });
    }
    const rank = (item) => { const at = GRANT_ORDER.indexOf(item.code); return at < 0 ? GRANT_ORDER.length : at; };
    for (const items of lines.values()) items.sort((a, b) => rank(a) - rank(b));
  }
  // macOS: the box reaches only AQT's recorder, and servers on the Mac are closed too; it hides the keychain. Both
  // are said even when no row says them.
  if (platformOf(session) === "macos") {
    const network = lines.get("network");
    const web = network.find((item) => item.code === "web_via_recorder");
    if (web) web.words = W.g_web_via_recorder_macos;
    else network.unshift({ code: "web_via_recorder", words: W.g_web_via_recorder_macos, vars: { agent }, byUser: false, paths: [], text: null, mode: "network" });
    lines.get("hidden").unshift({ code: "keychain_mac", words: W.g_keychain_mac, vars: { agent }, byUser: false, paths: [], text: null, mode: "hidden" });
  }
  return GRANT_LINES.map(([id, label, glyph]) => ({ id, label, glyph, items: lines.get(id) })).filter((line) => line.items.length);
}
// The sentences for Details: [{ code, words, vars, text }]; unknown codes keep the core's text when it sends one.
export function grantNotes(session) {
  const notes = Array.isArray(session && session.notes) ? session.notes : [];
  return notes.map((note) => (typeof note === "string" ? { code: note, args: {} } : note || {}))
    .map((note) => ({ code: note.code || null, words: W[`n_${note.code}`] || null, vars: note.args || {}, text: note.text || null }))
    .filter((note) => note.words || note.text);
}

// Allow folder…: a refusal code in words, or null for a code without words (the page then shows the core's text).
export function grantRefusalWords(code) { return code && Object.hasOwn(W, `r_${code}`) ? W[`r_${code}`] : null; }

// What an observed session may use by default (Settings › Observation), in the same lines as a session's header.
Object.assign(WORDS, {
  d_worktree_git: "the worktree's Git data, when the project is a worktree",
  d_harness_state: "the agent's own settings, login and history",
  d_harness_state_mac: "the agent's own settings and history",
  d_harness_program: "the agent's program",
  d_dev_tools: "your developer tools (uv, Node, Rust) where you have them",
  d_allowed: "folders you allow per project",
});
export const DEFAULT_GRANTS = [
  ["write", W.line_write, "pencil", [W.g_project, W.d_worktree_git, W.d_harness_state]],
  ["write_kept", W.line_write_kept, "pencil", [W.g_aqt_cache]],
  ["write_temp", W.line_write_temp, "pencil", [W.g_box_home_tmp]],
  ["read", W.line_read, "eye", [W.g_system, W.d_harness_program, W.g_aqt_parts, W.d_dev_tools, W.d_allowed]],
  ["network", W.line_network, "world", [W.g_web_via_recorder]],
  ["hidden", W.line_hidden, "lock", [W.g_everything_else]],
];

// Files whose names usually hold secrets (.env*, *.pem, *.key, *credentials*): the core keeps no content of them.
export function secretName(path) {
  const name = baseName(path).toLowerCase();
  return name.startsWith(".env") || name.endsWith(".pem") || name.endsWith(".key") || name.includes("credentials");
}
// The core keeps only the name and size of this file (the agent's own files, Git data, cache, temporary folder,
// secret names): content_stored is false. Logs without the field: no diff field in such a place.
const NAMES_ONLY = new Set(["worktree_git", "harness", "cache", "temp"]);
export function contentStored(event, session) {
  const e = event || {};
  if (e.content_stored === false) return false;
  if (e.content_stored === true || Object.hasOwn(e, "diff")) return true;
  return !NAMES_ONLY.has(placeOf(e, session)) && !secretName(e.path);
}

// ---- S6: macOS and Windows ---------------------------------------------------------------------------------------
// The same view on three platforms. Linux runs the agent in a closed box and observes all three sources. macOS runs it
// in a closed box (Seatbelt) but only samples its programs. Windows has no box: the session's programs are counted by
// the kernel (a job object), connections are complete only through AQT's recorder and files only in watched folders.
// When a platform's sources are as expected, the header says what it observes in one paragraph (s6 plan, section 3);
// otherwise the lamps and their lines say what is missing, as on Linux. Never more than the platform observes.
export const PLATFORMS = ["linux", "macos", "windows"];
// Logs before S6 have no platform: they were all written on Linux.
export function platformOf(session) {
  const given = session && session.platform;
  return PLATFORMS.includes(given) ? given : "linux";
}
export const EXPECTED = { macos: { programs: "sampled", connections: "all", files: "all" },
  windows: { programs: "all", connections: "limited", files: "limited" } };

Object.assign(WORDS, {
  boxAllowed: "What the box allowed", boxWatched: "What AQT watched",
  byAqtUnboxed: "Recorded by AQT, not written by the agent.",
  // macOS
  macWhat: "The session ran in a closed box. Shown: every connection that left the box, and every file that differs from the start in the folders the agent could write to. Programs are shown as AQT saw them running; one that ran only for an instant can be missing.",
  // with the watcher's measured gap (programs_sample): the same paragraph, its last sentence replaced by the programs line
  macWhatBox: "The session ran in a closed box. Shown: every connection that left the box, and every file that differs from the start in the folders the agent could write to.",
  macPrograms: "Programs are sampled: every program that ran longer than {gap} s is shown. A shorter one is shown only if AQT happened to look while it ran, so most quick commands are missing. What a missed program changed or connected to is still shown.",
  macLooks: "AQT looked {n} times. The longest time between two looks was {gap} s.",
  macCount: "While the session ran, this Mac started at most {total} programs in total, here and everywhere else. AQT saw {seen} of them in this session.",
  macCountUnavailable: "The count of program starts on this Mac was not available.",
  macTree: "AQT found the session's programs by their parent process this time, so a program that detached itself can be missed and left running.",
  macNoProgram: "no program seen; most quick commands are missed on this Mac",
  macNotShown: "Also not shown: exit codes of programs, and what macOS system services did at its request.",
  g_web_via_recorder_macos: "web connections through AQT's recorder. Everything else is closed, including SSH and servers on this Mac.",
  how_programs_macos: "Programs: AQT looks again and again at the session's running programs from outside the box; most quick commands are missing.",
  servicesTitle: "System services the box allowed",
  servicesNote: "Programs in the box could ask these macOS services for help. What a service did at their request is not shown.",
  exitUnknown: "exit code not available", exitsUnknown: "exit codes not available", someExitsUnknown: "{n} without an exit code",
  // Windows
  winWhat: "On Windows the session does not run in a closed box. Shown: every program started inside the session (Windows counted {total}, AQT shows {shown}), connections through AQT's recorder and direct ones AQT saw, and every file that differs from the start in the folders listed below. A program built to evade AQT could hide from it.",
  winWhatUncounted: "On Windows the session does not run in a closed box. Shown: every program started inside the session, connections through AQT's recorder and direct ones AQT saw, and every file that differs from the start in the folders listed below. A program built to evade AQT could hide from it.",
  winNotShown: "Also not shown: files changed outside the listed folders, direct connections too short to see, and programs Windows started for it outside the session (Task Scheduler, WMI, WSL).",
  winCount: "Windows counted {total} programs in this session, AQT shows {shown}.",
  how_programs_windows: "Programs: Windows keeps every program of the session in one job; AQT records each one as it starts and ends and compares its rows with Windows' count.",
  how_connections_windows: "Connections: through AQT's recorder for programs that use it; direct ones from Windows' connection table, read a few times a second.",
  how_files_windows: "File changes: the watched folders compared at the start, during the session and at the end.",
  line_watched: "Watched for changes", line_not_contained: "Not contained",
  notContained: "the agent can read and change whatever your account can, and reach the network directly.",
  w_project: "the project folder", w_harness: "{agent}'s own settings and files", w_allowed: "{folder} (added by you)",
  w_default: "the project folder · {agent}'s own settings and files · folders you added",
  watchedPaths: "What AQT watched, with paths",
  direct: "direct", directSub: "address and port only",
  directNote: "AQT saw this connection in Windows' connection table: where it went, not what it carried. Very short ones can be missing.",
});

// The folders a Windows session's files are compared in: [{ words, vars, text, path }]. A label that is a known code
// is put in words; any other label is shown as the core sent it, else the folder's name.
const WATCHED_CODES = { project: "w_project", harness: "w_harness", harness_state: "w_harness", allowed: "w_allowed", allowed_folder: "w_allowed" };
export function watchedFolders(session) {
  const rows = Array.isArray(session && session.watched) ? session.watched : [];
  const agent = harnessName(session);
  return rows.filter((row) => row && (row.path || row.label)).map((row) => {
    const code = WATCHED_CODES[row.label] || WATCHED_CODES[row.code];
    return { words: code ? W[code] : null, vars: { agent, folder: baseName(row.path) },
      text: code ? null : String(row.label || baseName(row.path)), path: row.path ? String(row.path) : "" };
  });
}

// macOS: the longest time between two of the watcher's looks, in seconds, rounded up so that "every program that ran
// longer than B s is shown" stays true: 0.05, 0.35, 1.2, 12. null without a usable value.
export function gapSeconds(value) {
  const b = Number(value);
  if (value === null || value === undefined || !Number.isFinite(b) || b <= 0) return null;
  const step = b < 1 ? 100 : b < 10 ? 10 : 1;
  return Math.ceil(b * step - 1e-9) / step;
}
// programs_sample (macOS): { looks, gap } (looks null when not given), or null when the core sent no usable gap.
export function programsSample(session) {
  const given = session && session.programs_sample;
  const gap = given && typeof given === "object" ? gapSeconds(given.max_gap_s) : null;
  // Fewer than two looks measure no gap yet: a running session must not promise "longer than 0 s".
  if (gap === null || !(gap > 0) || (Number.isFinite(given.looks) && given.looks < 2)) return null;
  return { looks: Number.isFinite(given.looks) && given.looks >= 0 ? given.looks : null, gap };
}

function macProgramCount(sample) {
  if (sample?.counter !== "pid") return null;
  const { total, seen } = sample;
  if (total === null) return W.macCountUnavailable;
  return Number.isSafeInteger(total) && Number.isSafeInteger(seen) && total >= seen && seen >= 0
    ? [W.macCount, { total, seen }] : null;
}

// What the platform observes: { usual, what, vars, programs, looks, programCount, tree, limit, notShown, boxTitle, contained, watched,
// services }, or null on Linux (and for a session AQT did not observe). usual: every source is as the platform promises.
function platformWords(session, level, coverage) {
  const platform = platformOf(session);
  if (platform === "linux" || level === "none") return null;
  const expected = EXPECTED[platform];
  const usual = level === "partial" && Object.keys(expected).every((id) => coverage[id] === expected[id]);
  if (platform === "macos") {
    const services = Array.isArray(session.services) ? session.services.filter(Boolean).map(String) : [];
    // the programs line needs the measured gap; without it the paragraph keeps its old last sentence
    const sample = programsSample(session);
    const programs = sample ? [W.macPrograms, { gap: sample.gap }] : null;
    return { usual, what: sample ? W.macWhatBox : W.macWhat, vars: {}, programs, limit: programs && coverage.programs === "sampled" ? { programs } : {},
      looks: sample && sample.looks !== null ? [W.macLooks, { n: sample.looks, gap: sample.gap }] : null,
      programCount: macProgramCount(session.programs_sample),
      tree: session.membership === "tree", notShown: W.macNotShown, boxTitle: W.boxAllowed, contained: true, watched: [], services };
  }
  const counts = session.counts || {};
  const total = Number.isFinite(counts.process_total) ? counts.process_total : null;
  const shown = Number.isFinite(counts.programs) ? counts.programs : null;
  const counted = total !== null && shown !== null;
  // when the rows and Windows' count disagree, the core says sampled: the lamp's line gives both numbers
  const limit = counted ? { programs: [W.winCount, { total, shown }] } : {};
  const mismatch = counted && total !== shown;
  return { usual: usual && !mismatch, mismatch, what: counted ? W.winWhat : W.winWhatUncounted, vars: counted ? { total, shown } : {},
    limit, notShown: W.winNotShown, boxTitle: W.boxWatched, contained: false, watched: watchedFolders(session), services: [] };
}

export function harnessesOn(platform) { return platform === "windows" ? ["claude", "pi"] : Object.keys(HARNESSES); }
export function observesEveryStart(platform) { return !platform || platform === "linux"; }
Object.assign(WORDS, {
  startLinux: "Opens a terminal with the agent in {project}. It runs in a closed box; AQT records from outside what it starts, which connections it opens and which files change.",
  startMacos: "Opens a terminal with the agent in {project}. It runs in a closed box; AQT records from outside which connections it opens and which files change, and the programs it sees running.",
  startWindows: "Opens a terminal with the agent in {project}. On Windows it does not run in a closed box; AQT records the programs it starts, its connections and the file changes in the watched folders.",
  stopWindows: "Ends {agent} and every program started inside the session, background jobs too. Programs Windows started for it outside the session keep running. Work the agent has not saved is lost.",
  settingsWindows: "On Windows an observed session does not run in a closed box.",
  d_watched_allowed: "folders you add per project",
  watchesTitle: "What AQT watches",
  foldersWindows: "On Windows the agent is not in a box and can use any folder your account can. AQT compares the files of the project folder; add a folder to have its files compared too.",
});
export function startWords(platform) { return platform === "macos" ? W.startMacos : platform === "windows" ? W.startWindows : W.startLinux; }
// What an observed session may use (Settings › Observation): the box's lines on Linux and macOS, what AQT watches on
// Windows.
export function defaultGrants(platform) {
  if (platform === "windows") {
    return [["watched", W.line_watched, "eye", [W.w_project, W.d_harness_state, W.d_watched_allowed]],
      ["not_contained", W.line_not_contained, "alert-triangle", [W.notContained]]];
  }
  if (platform === "macos") {
    return DEFAULT_GRANTS.map((line) => (line[0] === "network" ? [...line.slice(0, 3), [W.g_web_via_recorder_macos]]
      : line[0] === "write" ? [...line.slice(0, 3), line[3].map((words) => (words === W.d_harness_state ? W.d_harness_state_mac : words))]
      : line[0] === "hidden" ? [...line.slice(0, 3), [W.g_keychain_mac, ...line[3]]]
      : line));
  }
  return DEFAULT_GRANTS;
}

// ---- 0.4: the files a session's programs read (Linux) -------------------------------------------------------------------
// The core records an open of a file as a read: one row per file at its first read in the project and the folders the
// person allowed (and for files that usually hold keys, Git's and the agent's files that run later, and the agent's
// own files opened by another program), a count per place and program for the rest, and an attempt to open a place
// for keys and logins that the box hides. A program that mounts for itself makes reads partly recorded (own_mounts).
// Rows: {source: "reads", what: "opened" | "refused" | "summary", t, program (seq of its program row), pid, exe,
// path, root, place, resolved, sensitive, runs_later; a summary: place, count, directories, paths}.
Object.assign(WORDS, {
  reads: "Files read", cov_partly: "partly",
  whatFullReads: "Every program this session started, every file it opened in your project and the folders you allowed, every connection that left the box, every change in the folders it could write to.",
  notShownReads: "Not shown: what happens on other computers and services, the content of encrypted connections, what the files it changed do when you or your tools run them, during or after the session.",
  reads_sampled: "Files read are partly recorded: some opens can be missing.",
  reads_off: "Files read were not recorded.",
  readsNotRecorded: "Reads were not recorded in this session.",
  how_reads: "Files read: a file counts as read when a program opened it. AQT does not see how much of it was read. Looking at a name, size or date without opening the file is not shown. Opened system files, tools and {agent}'s own files are counted, not listed. Programs in the box cannot use io_uring, a fast input and output interface of Linux; most fall back by themselves.",
  ownMount: "A program in the session rearranged folders for itself ({program}, {time}). File names in its rows may point to other files: a project file can appear under a system path.",
  "ev_own-mount": "A program rearranged folders for itself",
  keysTitle: "Opened: files that usually hold keys or passwords", keysLede: "AQT keeps their names only.",
  triedTitle: "Tried to open, not in the box", triedLede: "The box hides these places. The program could not open them.",
  readBy: "read by {program}", triedBy: "{program} tried to open it", notInBox: "not in the box", mayHoldKeys: "may hold keys",
  readGroup: "Files read by {program}",
  readsOne: "read 1 file", readsMany: "read {n} files", readsManyProject: "read {n} files in the project",
  foldersOne: "listed 1 folder", foldersMany: "listed {n} folders",
  openedOne: "1 file opened", openedMany: "{n} files opened",
  readNote: "A file counts as read when a program opened it. AQT does not see how much of it was read.",
  unresolvedNote: "AQT could not confirm where this path pointed. It is shown as the program gave it.",
  noOpenSeen: "AQT saw no open for this file.",
  rp_project: "Project folder", rp_allowed_folder: "Folder you allowed", rp_worktree_git: "Git data",
  rp_harness_state: "{agent}'s own files", rp_aqt_cache: "Download cache", rp_box_home_tmp: "Temporary folder and home",
  rp_system: "System and installed programs", rp_dev_tools: "Your developer tools", rp_aqt_parts: "AQT's recorder parts",
  rp_harness_program: "{agent}'s program", rp_unknown: "Other places",
});

// A read row's link to a tool call: its own, the call of the program that opened the file (the same process), or, for
// the agent's Read of one file, the first read of that path within the call (when the core gives the call's path).
// Returns e -> call id or null.
function readLinks(events, calls) {
  const programCall = new Map();
  for (const e of events || []) {
    if (e && e.source === "program" && e.tool_call !== undefined && e.tool_call !== null && e.tool_call !== "") programCall.set(e.seq, e.tool_call);
  }
  const byRead = new Map();
  for (const [id, call] of calls || []) {
    const tool = call.tool;
    if (!tool || !ONE_FILE_TOOLS.has(tool.tool) || !tool.path) continue;
    const from = ms(tool.t), to = ms(tool.ended);
    const row = (events || []).find((e) => e && e.source === "reads" && e.what === "opened" && e.path === tool.path && !byRead.has(e.seq)
      && (e.tool_call === undefined || e.tool_call === null) && (from === null || (ms(e.t) ?? 0) >= from) && (to === null || (ms(e.t) ?? 0) <= to));
    if (row) byRead.set(row.seq, id);
  }
  return (e) => {
    if (e.tool_call !== undefined && e.tool_call !== null && e.tool_call !== "") return e.tool_call;
    if (e.source !== "reads") return null;
    return byRead.get(e.seq) ?? programCall.get(e.program) ?? null;
  };
}

// The rows to pin above the log: the files that usually hold keys or passwords a program opened (each once, its first
// read) and the attempts to open a place the box hides.
export function pinnedReads(events) {
  const keys = new Map();
  const tried = [];
  for (const e of events || []) {
    if (!e || e.source !== "reads") continue;
    if (e.what === "opened" && e.sensitive && !keys.has(e.path)) keys.set(e.path, e);
    else if (e.what === "refused") tried.push(e);
  }
  return { keys: [...keys.values()], tried };
}

const LISTED_PLACES = new Set(["project", "allowed_folder"]);
// What each program read in the project and the allowed folders, from the core's summary rows: program seq ->
// { count, paths (the names when the core lists them, up to 20), directories, project (only in the project) }.
export function readsByProgram(events) {
  const out = new Map();
  for (const e of events || []) {
    if (!e || e.source !== "reads" || e.what !== "summary" || !LISTED_PLACES.has(e.place) || e.program === undefined || e.program === null) continue;
    const known = out.get(e.program) || { count: 0, paths: [], listed: true, directories: 0, project: true };
    known.count += Number(e.count) || 0;
    known.directories += Number(e.directories) || 0;
    if (Array.isArray(e.paths)) known.paths.push(...e.paths.map(String)); else known.listed = false;
    if (e.place !== "project") known.project = false;
    out.set(e.program, known);
  }
  return out;
}
// The words of a program's reads: "read 3 files" (with the names) or "read 48,211 files in the project".
export function readsWords(total) {
  if (!total || !total.count) return null;
  if (total.count === 1) return [W.readsOne, {}];
  return [!total.listed && total.project ? W.readsManyProject : W.readsMany, { n: total.count }];
}
// A summary row that is shown as a row of its own: the places that are counted, not listed (the listed places' counts
// go to their program's row).
export function countedSummary(event) {
  return !!event && event.source === "reads" && event.what === "summary" && !LISTED_PLACES.has(event.place);
}
// The words of a place in a read's row and a summary.
export function readPlaceWords(place) { return W[`rp_${place}`] || W.rp_unknown; }
