// The one state of the desk. The header readout, the Overview headline with its action, the REC lamp, the status
// rows and the count all come from deskState(), so they cannot disagree. "Quiet" and "You're all caught up" exist
// only while recording works, setup is done, the log is not in doubt and no case waits. No DOM here: the words
// are the English keys of the page's dictionary (i18n.js), and tests run this module on its own.

export const WORDS = {
  checking: "Checking…", readOnly: "Read-only", quiet: "Quiet", oneNow: "1 needs you", manyNow: "{n} need you",
  setupOpen: "Setup open", notRecording: "Not recording", logFault: "Log fault", needsFix: "Needs a fix",
  nothing: "You're all caught up.", setupTitle: "Setup is not finished.", pausedTitle: "Recording is paused.",
  noneTitle: "AQT is not recording.", faultTitle: "The log does not verify.", commandTitle: "Agents can't reach AQT",
  checkTitle: "{what}: needs a fix",
  quietSub: "AQT speaks up as soon as an agent waits for you.",
  setupOff: "AQT is not recording. Finish the setup to start.",
  setupOn: "Recording runs, but you cannot sign decisions yet. Finish the setup.",
  pausedSub: "Records wait in a spool until the recorder runs again.",
  noneSub: "There is no log yet, so nothing is being recorded.",
  faultSub: "Records may have been changed or lost. Do not edit the log; find the cause first.",
  commandSub: "Your agents cannot report to AQT until this is fixed.",
  checkSub: "AQT works only in part until this is fixed.",
  otherLog: "The recorder writes to another log.", unknownLog: "AQT cannot tell which log the recorder writes to.",
  otherLogSub: "The writer serves trail {writer}. This trail is {local}.",
  spoolUnknown: "Spool status unknown", spoolAttention: "Spool needs a look",
  spoolSub: "Review the counts and saved lines in Recording.",
  continueSetup: "Continue setup", seeWhy: "See why", restart: "Restart recording", howToStart: "See how to start it", fix: "Fix",
  recOn: "Rec", recOff: "Rec off", recordingRuns: "Recording runs", recordingPaused: "Recording is paused",
  oneProject: "1 project connected", manyProjects: "{n} projects connected", noProject: "No project connected yet",
  logIntact: "Log intact", logBad: "The log does not verify", noLog: "No log yet", logChecking: "Checking the log…",
  logUnchecked: "Log not checked yet", oneSetting: "1 setting to check", manySettings: "{n} settings to check",
};
const W = WORDS;

// The lane of a queue entry. The core sends item.lane; the table is only for an older core that does not.
const LATER_KEYS = new Set(["case_warned", "case_warned_tool", "capa_candidates", "capa_overdue", "qualification_expired",
  "qualification_expiring", "qualification_triggered", "qualification_waiting", "plan_error", "review_due", "review_params", "unanchored", "test_mode",
  "refusals", "alcoa_fail", "spooled"]);
export function laneOf(item) {
  if (["now", "later", "status"].includes(item.lane)) return item.lane;
  const args = item.args || {};
  if (item.key === "gate") return args.decision === "MANUAL_VERIFY_REQUIRED" ? "now" : "status";
  if ((item.key === "case_warned" || item.key === "case_warned_tool") && args.suspicion === "high") return "now";
  return LATER_KEYS.has(item.key) ? "later" : "now";
}

// on: the writer runs on an existing log; paused: the log exists, the writer does not run; none: no log yet.
export function recordingOf(status) {
  if (!status || status.state === "missing") return "none";
  return status.writer && status.writer.running ? "on" : "paused";
}

const IN_DOUBT = ["broken", "changed", "problems"];

// The observed sessions that run now, newest first: each is a row under In progress that opens its Activity.
// sessions: GET /api/sessions, or null when the core has no sessions (an older core): then nothing can be observed.
export function runningSessions(sessions) {
  return (Array.isArray(sessions) ? sessions : []).filter((s) => s && s.state === "running")
    .sort((a, b) => String(b.started || "").localeCompare(String(a.started || "")));
}

// overview: GET /api/overview. problems: the setup checks that need a look (id, result, can_apply, data).
// Returns kind (checking, fault, setup, paused, none, health, now, quiet), count (cases in lane now, the number
// the desktop app shows), recording, the readout, headline and sub with its one action, the keys the headline
// already speaks for (covered), the status rows, the running sessions (In progress) and whether this core can
// start observed sessions at all (observe). An action leads somewhere: path, apply, install or verify.
export function deskState({ overview, problems = [], decisions = true, projects = 0, app = false, sessions = null }) {
  const running = runningSessions(sessions);
  const observe = Array.isArray(sessions);
  if (!overview) {
    return { kind: "checking", count: 0, recording: "unknown", readout: W.checking, readoutVars: {}, lit: false, headline: null,
      headlineVars: {}, sub: null, action: null, covered: [], rows: [], rec: { word: W.recOn, title: W.checking, on: false },
      sessions: running, observe };
  }
  const status = overview.status || {};
  const count = (overview.needs || []).filter((x) => laneOf(x) === "now").length;
  const recording = recordingOf(status);
  const spool = status.writer?.spool;
  const setupOpen = !!(overview.setup && overview.setup.needed);
  const inDoubt = IN_DOUBT.includes(status.state);
  const writerCheck = problems.find((x) => x.id === "writer");
  // a writer that answers for another trail (or cannot say which) is named as Settings names it, never "paused"
  const issue = status.writer?.problem ? status.writer : null;
  const issueTitle = issue && (issue.identities ? W.otherLog : W.unknownLog);
  const startRecording = status.writer?.problem ? { label: W.seeWhy, path: "/settings#recording" } : recording === "paused"
    ? { label: decisions && writerCheck && writerCheck.can_apply ? W.restart : W.howToStart, path: "/case/trail:writer_down",
      apply: decisions && writerCheck && writerCheck.can_apply ? "writer" : null }
    : { label: W.howToStart, path: "/case/trail:trail_missing" };
  const setupAction = { label: W.continueSetup, path: "/welcome" };
  const faultAction = { label: W.seeWhy, path: `/case/trail:trail_${status.state}` };
  const problem = problems.find((x) => x.result === "fail" && x.id !== "writer") || problems.find((x) => x.id === "command");

  let kind, label, headline, sub, action, covered = [], headlineVars = {}, subVars = {};
  if (inDoubt) {
    [kind, label, headline, sub, action] = ["fault", W.logFault, W.faultTitle, W.faultSub, faultAction];
    covered = ["trail_broken", "trail_changed", "trail_problems"];
  } else if (setupOpen) {
    [kind, label, headline, sub, action] = ["setup", W.setupOpen, W.setupTitle, recording === "on" ? W.setupOn : W.setupOff, setupAction];
    covered = ["trail_missing", "writer_down"];
  } else if (recording === "paused" && issue) {
    [kind, label, headline, action] = ["health", W.needsFix, issueTitle, startRecording];
    [sub, subVars] = issue.identities ? [W.otherLogSub, issue.identities] : [issue.problem, {}];
    covered = ["writer_down"];
  } else if (recording === "paused") {
    [kind, label, headline, sub, action] = ["paused", W.notRecording, W.pausedTitle, W.pausedSub, startRecording];
    covered = ["writer_down"];
  } else if (recording === "none") {
    [kind, label, headline, sub, action] = ["none", W.notRecording, W.noneTitle, W.noneSub, startRecording];
    covered = ["trail_missing"];
  } else if (problem) {
    const command = problem.id === "command";
    [kind, label, headline, sub] = ["health", W.needsFix, command ? W.commandTitle : W.checkTitle, command ? W.commandSub : W.checkSub];
    headlineVars = command ? {} : { what: problem.id };
    action = { label: W.fix, path: `/settings#check-${problem.id}`, apply: problem.can_apply ? problem.id : null,
      install: command && app && !!(problem.data && problem.data.in_app === "aqt_command") };
  } else if (count) {
    [kind, label, headline, sub, action] = ["now", count === 1 ? W.oneNow : W.manyNow, null, null, null];
  } else if (spool?.error || spool?.unreadable || spool?.refused) {
    [kind, label, headline, sub, action] = ["health", W.needsFix, spool.error ? W.spoolUnknown : W.spoolAttention,
      W.spoolSub, { label: W.seeWhy, path: "/settings#recording" }];
  } else {
    [kind, label, headline, sub, action] = ["quiet", W.quiet, W.nothing, W.quietSub, null];
  }
  // a state that is not about cases still shows how many wait: the same number as the desktop app's count
  const withCount = !["now", "quiet"].includes(kind) && count > 0;
  const readout = decisions ? (withCount ? `${label} · {n}` : label) : W.readOnly;

  const fixRecording = setupOpen ? setupAction : startRecording;
  const checked = status.check && status.check.checked_at;
  const rows = [
    recording === "on" ? { id: "recording", tone: "finished", words: W.recordingRuns }
      : { id: "recording", tone: "blocked", words: issueTitle || (recording === "paused" ? W.recordingPaused : W.notRecording), action: fixRecording },
    projects ? { id: "projects", tone: "finished", words: projects === 1 ? W.oneProject : W.manyProjects, vars: { n: projects } }
      : { id: "projects", tone: "later", words: W.noProject, action: { path: "/projects" } },
    status.state === "intact" ? { id: "log", tone: "finished", words: W.logIntact, checked: checked || null }
      : inDoubt ? { id: "log", tone: "blocked", words: W.logBad, checked: checked || null, action: faultAction }
        : status.state === "missing" ? { id: "log", tone: "later", words: W.noLog, action: fixRecording }
          : status.verifying ? { id: "log", tone: "later", words: W.logChecking }
            : { id: "log", tone: "later", words: W.logUnchecked, action: { verify: true } },
  ];
  const toLook = problems.length;                 // the number Settings shows, all of them
  if (toLook) rows.push({ id: "settings", tone: "later", words: toLook === 1 ? W.oneSetting : W.manySettings, vars: { n: toLook }, action: { path: "/settings" } });

  return { kind, count, recording, readout, readoutVars: { n: count }, lit: kind !== "quiet", headline, headlineVars, sub, subVars, action, covered, rows,
    sessions: running, observe,
    rec: { on: recording === "on", word: recording === "on" ? W.recOn : W.recOff,
      title: recording === "on" ? W.recordingRuns : issueTitle || (recording === "paused" ? W.recordingPaused : W.notRecording) } };
}
