// A fake AQT core for the Activity view (A1 and A2), for the WebKitGTK test and the screenshots (Chromium). It stands
// in for the desktop app (window.__TAURI__) or, with ACT.browser, for the aqt ui server (fetch), and answers from
// window.ACT_DATA, which activity_fixture.fake_data() writes: the sessions and their events, the Later items, the
// connected projects, the allowed folders and what the core refuses there, and Observe every start. Routes: session,
// overview, setup, projects, sessions (list, one, events with after/limit/source, start, stop), projects/grants
// (list, add, remove), settings/observe-every-start, settings/timestamp, signatures. No network, no real state.
// window.ACT_PRESET (set before this script) changes the state; window.ACT then holds it and records every request
// (ACT.calls) and app command (ACT.invokes) for the checks.
(function () {
  const D = window.ACT_DATA || { sessions: [], events: {}, needs: [], projects: [], allowed: {}, refused: {}, observe: { on: false } };
  const ACT = window.ACT = Object.assign({
    browser: false, readOnly: false, folder: "/home/you/data/price-lists", observeRoute: true, grantsRoute: true,
    calls: [], invokes: [],
  }, window.ACT_PRESET || {});
  const now = () => new Date().toISOString();
  const ok = (body) => ({ status: 200, body });
  const refused = (status, code, message) => ({ status, body: { ok: false, reason_code: code, reason_text: message, message } });
  const copy = (x) => JSON.parse(JSON.stringify(x));

  function counted(s) {
    const log = D.events[s.id] || [];
    const n = (source) => log.filter((e) => e.source === source).length;
    return { ...s.counts, programs: n("program"), connections: n("connection"), files: n("file") };
  }
  function overview() {
    return { status: { state: "intact", writer: { running: true, spooled: 0 }, check: { checked_at: now() }, records: 1204, head_seq: 1204, verifying: false },
      setup: { needed: false }, needs: copy(D.needs || []), alcoa: [], tools: [], refusals: [], checked_at: now(), project_count: D.projects.length };
  }
  function answer(method, url, body) {
    const [path, search] = url.split("?");
    const q = new URLSearchParams(search || "");
    ACT.calls.push([method, path, body || null]);
    if (method === "POST" && ACT.readOnly && path !== "/api/trail/verify") return refused(403, "agent_context", "refused: an agent started this window");
    const parts = path.split("/").filter(Boolean).slice(1);
    if (parts[0] === "projects" && parts[1] === "grants") {
      if (!ACT.grantsRoute) return { status: 404, body: { ok: false, message: "not found" } };
      const project = method === "GET" ? q.get("project") : body && body.project;
      if (!(project in D.allowed)) return refused(404, "not_a_project", "not a connected project");
      const list = D.allowed[project];
      if (method === "GET") return ok({ project, grants: copy(list) });
      const folder = String((body && body.path) || "").replace(/\/+$/, "");
      const known = list.find((g) => g.path === folder);
      if (parts[2] === "remove") {
        if (!known) return refused(404, "not_allowed", "this folder is not allowed");
        list.splice(list.indexOf(known), 1);
        return ok({ ok: true, grants: copy(list) });
      }
      if (!["read", "write"].includes(body && body.mode)) return refused(400, "bad_mode", "mode is read or write");
      const code = D.refused[folder] || (folder === project || folder.startsWith(project + "/") ? "inside_project" : null)
        || (known ? "already_allowed" : null) || (folder.startsWith("/") ? null : "not_found");
      if (code) return refused(400, code, `refused: ${code.replace(/_/g, " ")}`);
      const grant = { path: folder, mode: body.mode };
      list.push(grant);
      return ok({ ok: true, grant, grants: copy(list) });
    }
    if (path === "/api/settings/observe-every-start") {
      if (!ACT.observeRoute) return { status: 404, body: { ok: false, message: "not found" } };
      if (method === "POST") {
        D.observe.on = !!body.on;
        D.observe.changed = D.observe.on ? ["/home/you/.profile", "/home/you/.bashrc"] : [];
        return ok({ ok: true, on: D.observe.on, folder: D.observe.folder, changed: copy(D.observe.changed) });
      }
      return ok(copy(D.observe));
    }
    if (parts[0] === "sessions") {
      if (parts.length === 1 && method === "GET") {
        return ok({ sessions: copy(D.sessions).map((s) => ({ ...s, counts: counted(s) })).sort((a, b) => String(b.started).localeCompare(String(a.started))) });
      }
      if (parts.length === 1 && method === "POST") {
        const id = `s-new-${String(D.sessions.length).padStart(4, "0")}`;
        D.sessions.push({ id, project: body.project, harness: body.harness, started: now(), ended: null, state: "running", observed: body.observe === false ? "none" : "full",
          origin: "aqt", coverage: { programs: "all", connections: "all", files: "all" }, grants: [], notes: [], counts: { programs: 0, connections: 0, files: 0, tools: 0 } });
        D.events[id] = [{ seq: 1, t: now(), source: "session", what: "started" }];
        return ok({ id });
      }
      const s = D.sessions.find((x) => x.id === parts[1]);
      if (!s) return refused(404, "", "no such session");
      if (parts.length === 2 && method === "GET") return ok({ ...copy(s), counts: counted(s) });
      if (parts[2] === "events") {
        const after = Number(q.get("after") || 0);
        const limit = Math.max(1, Math.min(Number(q.get("limit") || 500), 1000));
        const source = q.get("source");
        const rows = (D.events[s.id] || []).filter((e) => e.seq > after && (!source || e.source === source));
        const page = rows.slice(0, limit);
        return ok({ events: copy(page), next: rows.length > limit ? page[page.length - 1].seq : null });
      }
      if (parts[2] === "stop" && method === "POST") {
        if (s.state === "running") Object.assign(s, { state: "ended", ended: now(), end_reason: "stopped" });
        return ok({ ok: true });
      }
    }
    switch (`${method} ${path}`) {
      case "GET /api/session": return ok(session());
      case "GET /api/overview": return ok(overview());
      case "GET /api/setup": return ok({ needed: false, checks: [], service: true, command: {} });
      case "GET /api/setup/state": return ok({ step: "done", done: [], resume: false });
      case "GET /api/projects": return ok({ projects: D.projects.map((root, index) => ({ index, root, missing: false, git: true,
        checks: [{ id: "project", result: "ok" }, { id: "claude.hooks", result: "ok" }, { id: "ui.project", result: "ok" }] })), config: "~/.config/aqt/ui.toml" });
      case "GET /api/settings/timestamp": return ok({ url: null });
      case "GET /api/settings/autostart": return ok({ on: false });
      case "GET /api/signatures": return ok({ signers: [] });
      default: return refused(404, "", `not found: ${method} ${path}`);
    }
  }
  function session() {
    return { mode: ACT.readOnly ? { decisions: false, explicit: false, markers: ["CLAUDECODE"], harness: "claude", reason: "an AI agent started this window (CLAUDECODE)" }
      : { decisions: true, explicit: false, markers: [], reason: "" },
    version: "0.5.0", installed: { aqt_quarantine: true, aqt_signoff: true, aqt_change: true }, install: {}, projects: D.projects };
  }
  ACT.answer = answer;
  ACT.data = D;

  if (ACT.browser) {
    const real = window.fetch;
    window.fetch = async (url, options) => {
      const path = typeof url === "string" ? url : url.url;
      if (!path.startsWith("/api/")) return real(url, options);
      const sent = options && options.body ? JSON.parse(options.body) : null;
      const { status, body } = answer((options && options.method) || "GET", path, sent);
      return { ok: status >= 200 && status < 300, status, headers: new Headers(), json: async () => body, blob: async () => new Blob([JSON.stringify(body)]) };
    };
    return;
  }
  window.__TAURI__ = {
    event: { listen: async () => () => {} },
    core: { invoke: async (command, args) => {
      ACT.invokes.push([command, args || null]);
      if (command === "core_session") return session();
      if (command === "core_request") return answer(args.method, args.path, args.body);
      if (command === "window_state") return { mode: "slim", on_top: false, can_on_top: true, has_tray: true };
      if (command === "desktop_settings") return { autostart: false, close_to_tray: true, later_digest: false, tray: true, notifications: true, links: true };
      if (command === "pick_folder") return ACT.folder;
      if (command === "updates") return { enabled: false };
      return {};
    } },
  };
})();
