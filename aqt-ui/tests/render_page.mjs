// Run the front end's router on one page with JSON responses and a small DOM: what the page shows outside Details,
// which list row is selected, which settings rows say what they do.
// stdin: { path, responses, overview, setup, sessions, lang, platform, projects, steps } (platform: what the core runs on).
// steps, done in order after the page is shown: {set: id prefix, value} types into a field (an input event that bubbles),
// {key: "Enter", on: id prefix} presses a key there, {click: words} clicks the button with these words, {poll: true} runs the
// periodic look at the queue, {route: true} draws the page again, {go: path} moves to another page; {read: id prefix} reads
// a field's value into "reads", {options: id prefix} the values a list offers.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const { path, responses, overview, setup, sessions, lang, platform, projects, steps } = JSON.parse(readFileSync(0, "utf8"));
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
  }

  get className() { return this.attrs.class || ""; }
  set className(value) { this.attrs.class = String(value); }
  setAttribute(name, value) { this.attrs[name] = String(value); if (name === "hidden") this.hidden = true; }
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
  "rec-word", "rec", "ribbon", "more-pages", "more-latches", "more-themes", "more-foot", "live"].map((id) => [id, new Element("div")]));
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
globalThis.fetch = async (url, options) => {
  requested.push(url);
  if (options && options.method === "POST") posted.push(url);
  const answers = { ...defaults, ...responses };
  if (!Object.hasOwn(answers, url)) { unexpected.push(url); return { ok: false, status: 404, json: async () => ({ message: "not found" }) }; }
  return { ok: true, status: 200, json: async () => answers[url] };
};

moduleUrl.searchParams.set("lang", lang);
const app = await import(moduleUrl.href);
const { S, route } = app;
Object.assign(S, { overview, mode: { decisions: true }, setup, sessions: sessions ?? null, installed: { aqt_signoff: true, aqt_capa: true }, setupState: { step: "done", done: [], resume: false },
  platform: platform ?? null, ...(projects ? { projects } : {}) });
await route();
await new Promise((resolve) => setTimeout(resolve, 50));

const byId = (prefix) => [...elements(main)].find((node) => String(node.attrs.id || "").startsWith(prefix));
const reads = [];
const prevented = [];
for (const step of steps || []) {
  if (step.set) { const field = byId(step.set); field.value = step.value; field.dispatch("input"); }
  else if (step.key) prevented.push(byId(step.on).dispatch("keydown", { key: step.key }));
  else if (step.click) [...elements(main)].find((node) => node.tag === "button" && node.textContent.trim() === step.click).click();
  else if (step.poll) await app.refresh();
  else if (step.route) await route(true);
  else if (step.go) { history.pushState(null, "", step.go); await route(); }
  else if (step.options) reads.push({ options: byId(step.options).children.map((option) => option.attrs.value) });
  else if (step.read) { const field = byId(step.read); reads.push(field ? { value: field.value ?? "", hidden: !!field.parentNode && hiddenAbove(field) } : null); }
  await new Promise((resolve) => setTimeout(resolve, 20));
}
function hiddenAbove(node) { for (let at = node; at; at = at.parentNode) if (at.hidden) return true; return false; }

const all = [...elements(main)];
console.log(JSON.stringify({
  words: [...visible(main)].map((word) => word.trim()).filter(Boolean),
  activityHow: document.getElementById("act-details")?.querySelector("ul.act-how")?.children.map((node) => node.textContent) ?? [],
  selected: all.filter((node) => node.tag === "tr" && node.attrs["aria-selected"] === "true").map((node) => node.attrs["data-id"]),
  sheet: shell.inspector.textContent,
  settings: all.filter((node) => node.tag === "li" && node.className === "setting").map((node) => ({
    label: node.querySelector("span.setting-label")?.textContent || "",
    effect: node.querySelector("p.setting-effect")?.textContent || "" })),
  location: location.pathname + location.search,
  requested, unexpected, posted, reads, prevented, dialogs: document.body.children.filter((node) => node.tag === "dialog").length,
  error: all.some((node) => /\berror-box\b/.test(node.className)) ? main.textContent : null,
}));
