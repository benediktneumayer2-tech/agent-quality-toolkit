"""The cheap parts of the accessibility pass (s6, checked against WCAG 2.1 AA), kept in CI: the colour tokens of Mist,
Studio grey and Night shift give text 4.5:1 and control edges, focus rings and lamps 3:1; the text size setting (100, 150,
200 %) is applied before the page is drawn and remembered; Enter never signs; a new case is announced politely.
The full pass (axe-core on every page, the keyboard walk, 200 % text at 420 px) runs in a browser outside CI."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src" / "aqt_ui" / "static"
NODE = shutil.which("node")
THEMES = {"mist": ':root,\n[data-theme="mist"]', "studio-grey": '[data-theme="studio-grey"]', "night-shift": '[data-theme="night-shift"]'}


def tokens(theme: str) -> dict:
    css = (STATIC / "tokens.css").read_text(encoding="utf-8")
    start = css.index(THEMES[theme])
    raw = dict(re.findall(r"--([\w-]+):\s*([^;]+);", css[css.index("{", start) + 1:css.index("}", start)]))

    def colour(name):
        value = raw[name].strip()
        alias = re.fullmatch(r"var\(--([\w-]+)\)", value)
        if alias:
            return colour(alias.group(1))
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", value), (theme, name, value)
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    return {name: colour(name) for name in raw if raw[name].strip().startswith(("#", "var(--"))
            and not raw[name].strip().startswith("var(--font") and _resolves(raw, name)}


def _resolves(raw, name):
    value = raw.get(name, "").strip()
    alias = re.fullmatch(r"var\(--([\w-]+)\)", value)
    return _resolves(raw, alias.group(1)) if alias else bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value))


def ratio(a, b):
    def lum(c):
        def f(x):
            x /= 255
            return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])
    x, y = lum(a), lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


# text (4.5:1) on the body, on cards and in fields; and in the dark screens
TEXT = [(fg, bg) for fg in ("text-1", "text-2", "accent", "warn", "err") for bg in ("bg", "surface-2", "bg-header")] + \
       [("text-1", "surface-3"), ("text-2", "surface-3"), ("attention-text", "attention-bg"), ("screen-attention-text", "screen-attention-bg")] + \
       [(fg, bg) for fg in ("screen-text", "screen-muted", "screen-warn", "screen-err", "screen-accent", "screen-info")
        for bg in ("screen-bg", "screen-raised")]
# what draws a control's edge, a focus ring or a lamp (3:1) against what is behind it
EDGES = [("rule-strong", "bg"), ("screen-line-strong", "screen-bg"), ("accent", "bg"), ("accent", "surface-2"),
         ("screen-accent", "screen-bg"), ("led-finished", "screen-bg"), ("led-working", "screen-bg"), ("led-blocked", "screen-bg")]


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_text_and_edges_reach_their_contrast(theme):
    colours = tokens(theme)
    low = [f"{fg} on {bg}: {ratio(colours[fg], colours[bg]):.2f}" for fg, bg in TEXT if ratio(colours[fg], colours[bg]) < 4.5]
    low += [f"{fg} on {bg}: {ratio(colours[fg], colours[bg]):.2f}" for fg, bg in EDGES if ratio(colours[fg], colours[bg]) < 3]
    assert not low, low


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_a_lit_lamp_stands_out_from_the_body_by_its_core_or_its_dark_rim(theme):
    colours = tokens(theme)
    for led in ("led-finished", "led-working", "led-blocked", "screen-warn", "signal"):
        for bg in ("bg", "surface-2"):
            best = max(ratio(colours[led], colours[bg]), ratio(colours["screen-rim"], colours[bg]))
            assert best >= 3, (theme, led, bg, best)


def test_field_edges_use_the_strong_rule():
    css = (STATIC / "companion.css").read_text(encoding="utf-8")
    field = css[css.index("input, select, textarea {"):]
    assert "border: 1px solid var(--key-edge)" in field[:field.index("}")]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_text_size_is_set_before_the_page_is_drawn_and_remembered():
    script = (STATIC / "theme.js").read_text(encoding="utf-8")
    harness = """
const store = { "aqt-ui-text": process.argv[1] };
const root = { dataset: {}, classList: { add() {} } };
globalThis.document = { documentElement: root };
globalThis.navigator = { userAgent: "test" };
globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
globalThis.window = globalThis;
""" + script + """
const first = root.dataset.text ?? null;
window.aqtText.set("200");
const big = root.dataset.text;
window.aqtText.set("100");
console.log(JSON.stringify([first, big, root.dataset.text ?? null, store["aqt-ui-text"], window.aqtText.get()]));
"""
    def run(kept):
        done = subprocess.run([NODE, "-e", harness, kept], capture_output=True, text=True, timeout=20)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)
    assert run("150") == ["150", "200", None, "100", "100"]
    assert run("999")[0] is None                                       # an unknown size is normal size
    css = (STATIC / "companion.css").read_text(encoding="utf-8")
    assert ':root[data-text="200"] { --text-scale: 2; }' in css and "--density: calc(0.85 * var(--text-scale))" in css


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_auto_is_mist_by_day_and_night_shift_by_night_and_a_chosen_colouring_is_kept():
    script = (STATIC / "theme.js").read_text(encoding="utf-8")
    harness = """
const [kept, dark] = [process.argv[1], process.argv[2] === "dark"];
const store = kept ? { "aqt-ui-theme": kept } : {};
const root = { dataset: {}, classList: { add() {} } };
globalThis.document = { documentElement: root };
globalThis.navigator = { userAgent: "test" };
globalThis.matchMedia = () => ({ matches: dark, addEventListener() {} });
globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
globalThis.window = globalThis;
""" + script + """
console.log(JSON.stringify([window.aqtTheme.get(), root.dataset.theme]));
"""
    def run(kept, scheme):
        done = subprocess.run([NODE, "-e", harness, kept, scheme], capture_output=True, text=True, timeout=20)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)
    assert run("", "light") == ["auto", "mist"]                         # a fresh install
    assert run("auto", "dark") == ["auto", "night-shift"]
    assert run("studio-grey", "light") == ["studio-grey", "studio-grey"]  # a colouring someone chose stays
    assert run("mist", "dark") == ["mist", "mist"]
    assert run("unknown", "light") == ["auto", "mist"]


def test_enter_never_signs_and_new_cases_are_announced_politely():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert re.search(r'sign\.addEventListener\("keydown", \(event\) => \{ if \(event\.key === "Enter"\) event\.preventDefault\(\); \}\)', app)
    assert re.search(r'pass\.addEventListener\("keydown", \(event\) => \{ if \(event\.key === "Enter"\) event\.preventDefault\(\); \}\)', app)
    assert 'announce(t("New case: {title}"' in app and "announceNew(data);" in app
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<div class="sr-only" id="live" aria-live="polite"></div>' in html
    assert "document.documentElement.lang = LANG;" in app
