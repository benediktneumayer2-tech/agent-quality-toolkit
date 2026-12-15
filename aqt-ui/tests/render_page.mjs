// Run the front end's router on one page with JSON responses and a small DOM: what the page shows outside Details,
// which list row is selected, which settings rows say what they do.
// stdin: { path, responses, overview, setup, sessions, lang, platform, projects, features, desktop, steps }
// (platform: what the core runs on; features: GET /api/session's features; desktop: use the Tauri bridge).
// steps, done in order after the page is shown: {set: id prefix, value} types into a field (an input event that bubbles),
// {key: "Enter", on: id prefix} or {key: "Enter", onText: words} presses a key on a field or a button, {click: words} clicks
// the button with these words, {uncheck: id prefix} unticks a box, {press: id prefix} clicks the first button inside that
// element (a switch), {poll: true} runs
// the periodic look at the queue, {route: true} draws the page again, {go: path} moves to another page; {read: id prefix}
// reads a field's value into "reads", {options: id prefix} the values a list offers, {checked: id prefix} whether a box is
// ticked as drawn. Add waitForRequest to a step to wait for that request before inspecting the page. A response with
// __status: n is answered with that HTTP status.
// Fields and keys of an open pad (a dialog) are found like those of the page. skip: ids of elements whose
// words are left out of "words" (a setting that names what it switches on).
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const { path, responses, overview, setup, sessions, lang, platform, projects, features, desktop, steps, skip } = JSON.parse(readFileSync(0, "utf8"));
const moduleUrl = pathToFileURL(process.argv[2]);
const noOp = () => {};

class Element {
  constructor(tag, text = "") {
    this.tag = tag;
    this.text = text;
    this.children = [];
    this.attrs = {};
    this.dataset = {};
    this.listeners = {};
    this.hidden = false;
    this.classList = { add: noOp, remove: noOp, toggle: noOp, contains: () => false };
    this.open = false;
    if (["input", "textarea", "select"].includes(tag)) this.value = "";
  }

  get tagName() { return this.tag.toUpperCase(); }
  showModal() { this.open = true; }
  close() { this.open = false; }
  get className() { return this.attrs.class || ""; }
  set className(value) { this.attrs.class = String(value); }
  setAttribute(name, value) { this.attrs[name] = String(value); if (name === "hidden") this.hidden = true; }
  get checked() { return Object.hasOwn(this.attrs, "checked"); }
  set checked(value) { if (value) this.attrs.checked = ""; else delete this.attrs.checked; }
  getAttribute(name) { return this.attrs[name] ?? null; }
  removeAttribute(name) { delete this.attrs[name]; if (name === "hidden") this.hidden = false; }
  addEventListener(type, handler) { (this.listeners[type] ||= []).push(handler); }
  // an event that bubbles to the ancestors, as input and keydown do; returns whether a handler prevented its default
  dispatch(type, fields = {}) {
    let prevented = false;
    const event = { type, ...fields, target: this, preventDefault: () => { prevented = true; }, get defaultPrevented() { return prevented; } };
    for (let node = this; node; node = node.parentNode) for (const handler of node.listeners[type] || []) handler({ ...event, currentTarget: node });
    return prevented;
  }
  click() { for (const handler of this.listeners.click || []) handler({ preventDefault: noOp, currentTarget: this, target: this }); }
  appendChild(child) { this.children.push(child); child.parentNode = this; return child; }
  append(...children) { children.forEach((child) => this.appendChild(child)); }
  prepend(child) { this.children.unshift(child); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  get firstChild() { return this.children[0]; }
  get lastChild() { return this.children[this.children.length - 1]; }
  get nextElementSibling() { return null; }
  removeChild(child) { this.children.splice(this.children.indexOf(child), 1); }
  get textContent() { return this.text + this.children.map((child) => child.textContent).join(""); }
  set textContent(text) { this.text = String(text); this.children = []; }
  get isConnected() { return true; }
  focus() { document.activeElement = this; }
  scrollIntoView() {}
  matches() { return false; }
  contains(other) { return [...elements(this)].includes(other); }
  closest() { return null; }
  // enough of a selector for the pages: "tag.class", ".class", "tag"; the last part of a descendant selector
  querySelectorAll(selector) {
    const last = selector.trim().split(/\s+/).pop();
    const [, tag, cls] = /^([a-z0-9]*)((?:\.[\w-]+)*)/.exec(last);
    const classes = cls.split(".").filter(Boolean);
    return [...elements(this)].slice(1).filter((node) => (!tag || node.tag === tag)
      && classes.every((c) => node.className.split(/\s+/).includes(c)));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

function* elements(node) {
  yield node;
  for (const child of node.children) yield* elements(child);
}

// What a person sees without opening Details: closed parts, Details and code are left out; a closed <details> shows
// its summary only.
function* visible(node) {
  if (node.hidden || /\bcase-details\b/.test(node.className) || node.tag === "code" || node.tag === "select") return;
  if ((skip || []).includes(node.attrs.id)) return;
  if (node.tag === "details" && !Object.hasOwn(node.attrs, "open")) {
    const summary = node.children.find((child) => child.tag === "summary");
    if (summary) yield summary.textContent;
    return;
  }
  if (node.text) yield node.text;
  for (const child of node.children) yield* visible(child);
}

const main = new Element("main");
const shell = Object.fromEntries(["title", "more", "more-btn", "back", "mark", "back-label", "inspector", "status-pill", "rec-led",
  "rec-word", "rec", "ribbon", "more-pages", "more-latches", "more-themes", "more-foot", "live", "tabs"].map((id) => [id, new Element("div")]));
shell.more.hidden = true;
globalThis.Node = Element;
globalThis.CSS = { escape: (value) => String(value) };
globalThis.window = { addEventListener: noOp, scrollTo: noOp, matchMedia: () => ({ matches: false }) };
globalThis.localStorage = { getItem: () => lang };
globalThis.sessionStorage = { getItem: () => "key", setItem: noOp };
globalThis.location = new URL(path, "https://example.invalid");
const moveTo = (_, __, to) => { globalThis.location = new URL(to, "https://example.invalid"); };
globalThis.history = { replaceState: moveTo, pushState: moveTo };
globalThis.addEventListener = noOp;
globalThis.document = {
  activeElement: null, addEventListener: noOp, title: "",
  createElement: (tag) => new Element(tag),
  createElementNS: (_, tag) => new Element(tag),
  createTextNode: (text) => new Element("#text", text),
  querySelector: (selector) => selector === ".shell" ? new Element("div") : null,
  querySelectorAll: () => [],
  getElementById: (id) => id === "main" ? main : shell[id] || [...elements(main)].find((node) => node.attrs.id === id)
    || [...elements(shell.inspector)].find((node) => node.attrs.id === id) || null,
  body: new Element("body"),
  documentElement: new Element("html"),
};
const requested = [];
const unexpected = [];
const defaults = { "/api/overview": overview, "/api/sessions": { sessions: sessions || [] }, "/api/setup/state": { step: "done", done: [], resume: false },
  "/api/setup": setup || { checks: [], service: true, command: {} } };
const posted = [];
const bodies = [];
const copied = [];
globalThis.navigator ??= {};
navigator.clipboard = { writeText: async (text) => { copied.push(text); } };
globalThis.fetch = async (url, options) => {
  // a slow machine, for tests of the waiting itself: SLOW_MS of busy time per request
  if (process.env.SLOW_MS) { const end = Date.now() + Number(process.env.SLOW_MS); while (Date.now() < end) { /* busy */ } }
  requested.push(url);
  if (options && options.method === "POST") { posted.push(url); bodies.push(JSON.parse(options.body || "null")); }
  const answers = { ...defaults, ...responses };
  if (!Object.hasOwn(answers, url)) { unexpected.push(url); return { ok: false, status: 404, json: async () => ({ message: "not found" }) }; }
  // an answer with __status stands for a refusal or failure with that HTTP status
  const status = typeof answers[url]?.__status === "number" ? answers[url].__status : 200;
  return { ok: status < 400, status, json: async () => answers[url] };
};
if (desktop) {
  window.__TAURI__ = { core: { invoke: async (command, args) => {
    if (command !== "core_request") return { enabled: false };
    const response = await fetch(args.path, { method: args.method, body: JSON.stringify(args.body) });
    return { status: response.status, body: await response.json() };
  } } };
}

moduleUrl.searchParams.set("lang", lang);
const app = await import(moduleUrl.href);
const { S, route } = app;
Object.assign(S, { overview, mode: { decisions: true }, setup, sessions: sessions ?? null, installed: { aqt_signoff: true, aqt_capa: true }, setupState: { step: "done", done: [], resume: false },
  platform: platform ?? null, features: features || {}, ...(projects ? { projects } : {}) });
// Wait until the page is quiet: no new request for three looks in a row (at most 3 s). A fixed wait is not enough on a
// slow machine, where what a step starts (a request, then a redraw in a timer) can take longer than the wait.
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function settle() {
  let seen = -1;
  let quiet = 0;
  for (const end = Date.now() + 3000; quiet < 3 && Date.now() < end;) {
    await sleep(20);
    quiet = requested.length === seen ? quiet + 1 : 0;
    seen = requested.length;
  }
}
await route();
await settle();

const everything = () => [...elements(main), ...document.body.children.flatMap((pad) => [...elements(pad)])];
const byId = (prefix) => everything().find((node) => String(node.attrs.id || "").startsWith(prefix));
const button = (words) => everything().find((node) => node.tag === "button" && node.textContent.trim() === words);
const reads = [];
const prevented = [];
for (const step of steps || []) {
  if (step.set) { const field = byId(step.set); field.value = step.value; field.dispatch("input"); }
  else if (step.key) prevented.push((step.onText ? button(step.onText) : byId(step.on)).dispatch("keydown", { key: step.key }));
  else if (step.click) button(step.click).click();
  else if (step.uncheck) byId(step.uncheck).checked = false;
  else if (step.press) [...elements(byId(step.press))].find((node) => node.tag === "button").click();
  else if (step.poll) await app.refresh();
  else if (step.route) await route(true);
  else if (step.go) { history.pushState(null, "", step.go); await route(); }
  else if (step.options) reads.push({ options: byId(step.options).children.map((option) => option.attrs.value) });
  else if (step.checked) reads.push({ checked: Object.hasOwn(byId(step.checked).attrs, "checked") });
  else if (step.read) { const field = byId(step.read); reads.push(field ? { value: field.value ?? "", hidden: !!field.parentNode && hiddenAbove(field) } : null); }
  if (step.waitForRequest) {
    const deadline = performance.now() + 2000;
    while (!requested.includes(step.waitForRequest) && performance.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 10));
    }
  }
  await settle();
}
function hiddenAbove(node) { for (let at = node; at; at = at.parentNode) if (at.hidden) return true; return false; }

const all = [...elements(main)];
// written out, then the end: a running session's page keeps looking again on a timer
process.stdout.write(JSON.stringify({
  words: [...visible(main)].map((word) => word.trim()).filter(Boolean),
  text: main.textContent,                                  // everything, Details too
  // the row of first-level pages and the pages behind More
  nav: [...visible(shell.tabs), ...visible(shell["more-pages"])].map((word) => word.trim()).filter(Boolean),
  title: shell.title.textContent,
  activityHow: document.getElementById("act-details")?.querySelector("ul.act-how")?.children.map((node) => node.textContent) ?? [],
  selected: all.filter((node) => node.tag === "tr" && node.attrs["aria-selected"] === "true").map((node) => node.attrs["data-id"]),
  sheet: shell.inspector.textContent,
  settings: all.filter((node) => node.tag === "li" && node.className === "setting").map((node) => ({
    label: node.querySelector("span.setting-label")?.textContent || "",
    effect: node.querySelector("p.setting-effect")?.textContent || "" })),
  location: location.pathname + location.search,
  requested, unexpected, posted, bodies, reads, prevented, copied, dialogs: document.body.children.filter((node) => node.tag === "dialog").length,
  // the open pads: their title, their legends in order, what they show outside Details, their keys, and what has the focus
  pads: document.body.children.filter((node) => node.tag === "dialog").map((pad) => ({
    title: pad.querySelector("h2.pad-title")?.textContent || "",
    legends: [...elements(pad)].filter((node) => /\blegend\b/.test(node.className) || node.tag === "summary").map((node) => node.textContent.trim()),
    words: [...visible(pad)].map((word) => word.trim()).filter(Boolean),
    keys: [...elements(pad)].filter((node) => node.tag === "button" && !node.hidden && node.textContent.trim()).map((node) => node.textContent.trim()),
    focused: document.activeElement && pad !== document.activeElement && [...elements(pad)].includes(document.activeElement)
      ? (document.activeElement.attrs.id || document.activeElement.tag) : null })),
  error: all.some((node) => /\berror-box\b/.test(node.className)) ? main.textContent : null,
}) + "\n", () => process.exit(0));
