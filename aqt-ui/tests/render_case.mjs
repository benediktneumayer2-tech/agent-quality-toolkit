// Run the front end's router with JSON responses and a small DOM for observing the case it builds.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

// path: another page with the case anatomy (a deviation's page) instead of the case of item; features: GET /api/session's
// features (the quality process is off unless it says on)
const { item, overview, responses, setup, readOnly, path, features } = JSON.parse(readFileSync(0, "utf8"));
const moduleUrl = pathToFileURL(process.argv[2]);
const noOp = () => {};

class Element {
  constructor(tag, text = "") {
    this.tag = tag;
    this.text = text;
    this.children = [];
    this.attrs = {};
    this.dataset = {};
    this.classList = { add: noOp, remove: noOp, toggle: noOp };
  }

  setAttribute(name, value) { this.attrs[name] = String(value); }
  addEventListener() {}
  appendChild(child) { this.children.push(child); }
  append(...children) { children.forEach((child) => this.appendChild(child)); }
  get firstChild() { return this.children[0]; }
  removeChild(child) { this.children.splice(this.children.indexOf(child), 1); }
  get textContent() { return this.text + this.children.map((child) => child.textContent).join(""); }
  set textContent(text) { this.text = String(text); this.children = []; }
  focus() { document.activeElement = this; document.focused.push(this.attrs.id || this.tag); }
}

function* elements(node) {
  yield node;
  for (const child of node.children) yield* elements(child);
}

function* words(node) {
  // Code and the raw action specification are data. Include Details and text for screen readers.
  if (node.tag === "code" || (node.tag === "pre" && node.className === "spec")) return;
  yield node.text;
  for (const name of ["aria-label", "title", "placeholder"]) {
    if (node.attrs[name]) yield node.attrs[name];
  }
  for (const child of node.children) yield* words(child);
}

async function render(language) {
  const main = new Element("main");
  const shell = Object.fromEntries(["title", "more", "more-btn", "back", "mark", "back-label", "inspector",
    "status-pill", "rec-led", "rec-word", "rec", "ribbon", "more-pages", "more-latches", "more-themes",
    "more-foot", "tabs"].map((id) => [id, new Element("div")]));
  shell.more.hidden = true;
  globalThis.Node = Element;
  globalThis.window = { addEventListener: noOp, scrollTo: noOp };
  globalThis.localStorage = { getItem: () => language };
  globalThis.location = new URL(path || "/case/" + encodeURIComponent(item.id), "https://example.invalid");
  globalThis.document = {
    activeElement: null, focused: [], addEventListener: noOp,
    createElement: (tag) => new Element(tag),
    createElementNS: (_, tag) => new Element(tag),
    createTextNode: (text) => new Element("#text", text),
    querySelector: (selector) => selector === ".shell" ? new Element("div") : null,
    getElementById: (id) => id === "main" ? main : shell[id] || [...elements(main)].find((node) => node.attrs.id === id),
  };
  // where the first run stands (the S4 setup state): finished, so the Overview and the header are the desk's own
  const requests = { "/api/overview": overview, "/api/sessions": { sessions: [] }, "/api/setup/state": { step: "done", done: [], resume: false }, ...responses };
  const unexpected = [];
  globalThis.fetch = async (path) => {
    if (!Object.hasOwn(requests, path)) {
      unexpected.push(path);
      throw new Error("Unexpected request: " + path);
    }
    return { ok: true, json: async () => requests[path] };
  };

  moduleUrl.searchParams.set("lang", language);
  const { S, route } = await import(moduleUrl.href);
  Object.assign(S, { overview, mode: { decisions: !readOnly, explicit: readOnly }, setup, features: features || {} });
  await route();

  const all = [...elements(main)];
  const card = all.find((node) => node.tag === "article" && node.className === "col case-view");
  return {
    error: card ? null : main.textContent,
    unexpected,
    heads: card?.children.flatMap((node) => node.tag === "h1" ? [node.textContent]
      : node.tag === "section" ? [node.firstChild.textContent] : []) || [],
    evidence: all.some((node) => node.attrs.id === "case-evidence" && node.textContent.trim()),
    choices: all.filter((node) => node.className === "decide")
      .flatMap((node) => [...elements(node)].filter((child) => child.tag === "button").map((child) => child.textContent)),
    autofocus: all.filter((node) => Object.hasOwn(node.attrs, "autofocus")).map((node) => node.textContent),
    focused: document.focused,
    words: [...words(main), document.title],
  };
}

console.log(JSON.stringify({ en: await render("en"), de: await render("de") }));
