"""The files a session read (Linux, 0.4): a fourth lamp "Files read" (all · partly · off), the header's claim of every
file opened in the project and the allowed folders, "Not shown" without "what it read"; the rows: one per file at its
first read folded per program, the program's "read N files", a count per counted place, files that usually hold keys
and "Tried to open, not in the box" pinned on top; a program that mounts for itself turns the header amber and says
why. A session from before 0.4 says that reads were not recorded; macOS and Windows keep "Not shown: what it read".
The core's fixture journal is tests/fixtures/activity-linux-reads."""

import copy
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from activity_fixture import build, mac_session, windows_session

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
FIXTURE = HERE / "fixtures" / "activity-linux-reads"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")
NOW = datetime(2026, 11, 29, 14, 30, tzinfo=timezone.utc)
STATUS = {"state": "intact", "records": 40, "writer": {"running": True, "spooled": 0}, "check": {"checked_at": "2026-12-02T09:00:00Z"},
          "review_profile": {}}
OVERVIEW = {"status": STATUS, "needs": [], "setup": {"needed": False}, "alcoa": [], "refusals": [], "tools": [], "checked_at": "2026-12-02T09:00:00Z"}
OWN_MOUNT = {"en": "A program in the session rearranged folders for itself (mount, {time}). File names in its rows may point to other files: "
                   "a project file can appear under a system path.",
             "de": "Ein Programm in der Sitzung hat Ordner für sich umgehängt (mount, {time}). Dateinamen in seinen Zeilen können auf "
                   "andere Dateien zeigen: Eine Projektdatei kann unter einem Systempfad erscheinen."}
NOT_RECORDED = {"en": "Reads were not recorded in this session.", "de": "In dieser Sitzung wurden gelesene Dateien nicht aufgezeichnet."}


def journal():
    session = json.loads((FIXTURE / "session.json").read_text(encoding="utf-8"))
    events = [json.loads(line) for line in (FIXTURE / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return session, events


def fully_observed():
    """The fixture without its own mount: every source complete, reads included."""
    session, events = journal()
    session = {**session, "observed": "full", "coverage": {**session["coverage"], "reads": "all"}, "own_mounts": None}
    events = [e for e in events if e.get("what") != "own-mount"]
    return session, events


def old_session():
    """A Linux session written before 0.4 (the A1 fixture): no reads in its coverage."""
    sessions, events = build(NOW)
    session = next(s for s in sessions if s["id"] == "s-ended-cd34")
    return session, events[session["id"]]


def act(script, value=None):
    source = (f'import * as m from {json.dumps((STATIC / "activity.js").as_uri())};\nconst input = {json.dumps(value)};\n'
              f'console.log(JSON.stringify({script}));')
    done = subprocess.run([NODE, "--input-type=module"], input=source, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def app_module(tmp_path_factory):
    folder = tmp_path_factory.mktemp("reads-render")
    (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for source in STATIC.glob("*.js"):
        shutil.copyfile(source, folder / source.name)
    app = folder / "app.js"
    code = app.read_text(encoding="utf-8")
    assert code.rstrip().endswith("\nstart();")
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route, refresh };\n", encoding="utf-8")
    return app


def page(app_module, session, events, lang="en", steps=None, responses=None):
    sid = session["id"]
    request = {"path": f"/activity/{sid}", "lang": lang, "overview": OVERVIEW, "setup": {"checks": []}, "sessions": [session],
               "platform": session.get("platform", "linux"), "steps": steps or [],
               "responses": {f"/api/sessions/{sid}": session, f"/api/sessions/{sid}/events?after=0&limit=500": {"events": events, "next": None},
                             **(responses or {})}}
    done = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True,
                          encoding="utf-8", capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert not result["error"] and not result["unexpected"], (result["error"], result["unexpected"])
    return result


# -- the header -----------------------------------------------------------------------------------------------------------
def test_an_own_mount_makes_reads_partly_recorded_and_says_why():
    session, _ = journal()
    o = act("m.observedWords(input)", session)
    assert o["level"] == "partial"
    reads = next(lamp for lamp in o["lamps"] if lamp["id"] == "reads")
    assert reads == {"id": "reads", "label": "Files read", "coverage": "sampled", "word": "partly", "tone": "warn", "count": 4}
    assert [lamp["id"] for lamp in o["lamps"]] == ["programs", "connections", "files", "reads"]
    assert o["ownMount"] == {"program": "mount", "call": "mount", "t": "2026-12-02T09:00:00.105+00:00"}
    assert not any("Files read" in str(x) for x in o["limits"])          # the own mount's line says why, not a general one
    assert "what it read" not in o["notShown"] and o["readsNote"] is None
    assert any(isinstance(x, list) and x[0].startswith("Files read: a file counts as read when a program opened it.") and x[1] == {"agent": "Claude Code"}
               for x in o["how"])


def test_every_file_it_opened_is_the_claim_of_a_fully_observed_linux_session():
    session, _ = fully_observed()
    o = act("m.observedWords(input)", session)
    assert o["level"] == "full" and o["whatFiles"] is None and o["ownMount"] is None and o["limits"] == []
    assert o["what"] == ("Every program this session started, every file it opened in your project and the folders you allowed, "
                         "every connection that left the box, every change in the folders it could write to.")
    assert o["notShown"].startswith("Not shown: what happens on other computers")


def test_reads_switched_off_or_not_recorded_keep_what_it_read_in_not_shown():
    session, _ = fully_observed()
    off = act("m.observedWords(input)", {**session, "observed": "partial", "coverage": {**session["coverage"], "reads": "off"}})
    assert next(lamp for lamp in off["lamps"] if lamp["id"] == "reads")["word"] == "off"
    assert "Files read were not recorded." in off["limits"] and off["notShown"].startswith("Not shown: what it read,")
    old, _ = old_session()
    o = act("m.observedWords(input)", old)
    assert [lamp["id"] for lamp in o["lamps"]] == ["programs", "connections", "files"]
    assert o["readsNote"] == NOT_RECORDED["en"] and o["notShown"].startswith("Not shown: what it read,")


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_macos_and_windows_do_not_show_reads(platform):
    start = datetime(2026, 11, 29, 11, 0, tzinfo=timezone.utc)
    item, _ = (mac_session if platform == "macos" else windows_session)(start)
    o = act("m.observedWords(input)", item)
    assert "reads" not in [lamp["id"] for lamp in o["lamps"]] and o["readsNote"] is None
    assert o["notShown"].startswith("Not shown: what it read,")


# -- the rows ---------------------------------------------------------------------------------------------------------------
def test_pins_counts_per_program_and_folding():
    session, events = journal()
    pins = act("m.pinnedReads(input)", events)
    assert [e["path"] for e in pins["keys"]] == ["/workspace/project/.env.local"]
    assert [e["path"] for e in pins["tried"]] == ["/home/agent/.ssh/id_ed25519"]
    sums = act("Object.fromEntries(m.readsByProgram(input))", events)
    assert sums == {"2": {"count": 2, "paths": ["/workspace/project/.env.local", "/workspace/project/src/app.py"], "listed": True, "directories": 1,
                          "project": True},
                    "7": {"count": 1, "paths": ["/workspace/shared/spec.md"], "listed": True, "directories": 0, "project": False}}
    assert act("[m.readsWords(input[0]), m.readsWords(input[1]), m.readsWords(input[2])]",
               [{"count": 1}, {"count": 3, "listed": True}, {"count": 48211, "listed": False, "project": True}]) == \
        [["read 1 file", {}], ["read {n} files", {"n": 3}], ["read {n} files in the project", {"n": 48211}]]
    units = act("m.foldRows(input[0], input[1]).map((u) => [u.type, u.type === 'reads' ? u.count : u.event && u.event.what])", [events, session])
    assert ["reads", 3] in units                                      # claude's three first reads, one row that opens
    assert ["event", "opened"] in units                               # cat's one read stays a row of its own
    assert act("input.map(m.countedSummary)", [e for e in events if e["source"] == "reads" and e["what"] == "summary"]) == [True, False, True, False]


def test_a_read_belongs_to_the_step_of_its_program_and_a_read_tool_to_its_file():
    session, events = journal()
    session = {**session, "counts": {**session["counts"], "tools": 3}}
    cat = next(e for e in events if e.get("argv", [None])[0] == "cat")
    linked = [({**e, "tool_call": "c1"} if e is cat else e) for e in events]
    tools = [{"seq": 100, "source": "tool", "t": "2026-12-02T09:00:00.019+00:00", "tool": "Bash", "call_id": "c1", "summary": "cat spec", "result": "ok"},
             {"seq": 101, "source": "tool", "t": "2026-12-02T09:00:00.009+00:00", "ended": "2026-12-02T09:00:00.015+00:00", "tool": "Read",
              "call_id": "c2", "summary": "app.py", "result": "ok", "path": "/workspace/project/src/app.py"},
             {"seq": 102, "source": "tool", "t": "2026-12-02T09:00:00.500+00:00", "tool": "Read", "call_id": "c3", "summary": "README.md",
              "result": "ok", "path": "/workspace/project/README.md"},
             {"seq": 103, "source": "tool", "t": "2026-12-02T09:00:00.600+00:00", "tool": "Grep", "call_id": "c4", "summary": "TODO", "result": "ok"}]
    got = act("""(() => { const { units } = m.laneRows(input[0], input[1]);
      const calls = Object.fromEntries(units.filter((u) => u.type === 'tool').map((u) => [u.call_id,
        { rows: u.caused.flatMap((c) => c.type === 'event' ? [[c.event.source, c.event.what || null, c.event.path || null]] : [[c.type]]),
          saw: m.toolWords(u, input[1]).saw }]));
      const unlinked = units.filter((u) => u.unlinked).map((u) => u.event ? u.event.source : u.type);
      return { calls, unlinked }; })()""", [linked + tools, session])
    assert ["reads", "opened", "/workspace/shared/spec.md"] in got["calls"]["c1"]["rows"]           # cat's read, under the Bash step
    assert got["calls"]["c2"]["rows"] == [["reads", "opened", "/workspace/project/src/app.py"]]     # the Read and its file's first open
    assert got["calls"]["c3"]["saw"] == {"tone": "quiet", "words": ["AQT saw no open for this file."]}
    assert got["calls"]["c4"]["saw"] == {"tone": "quiet", "words": ["AQT saw nothing linked to this step."]}
    assert "reads" not in got["unlinked"]                             # a read is never "not in the agent's account"
    old, old_events = old_session()
    old = {**old, "counts": {**old["counts"], "tools": 1}}
    said = act("(() => { const { units } = m.laneRows(input[0], input[1]); return m.toolWords(units.find((u) => u.type === 'tool'), input[1]).saw; })()",
               [old_events + [{**tools[2], "seq": 999}], old])
    assert said == {"tone": "quiet", "words": ["Reading leaves no row: AQT does not record what the agent reads."]}


def test_the_own_mount_is_a_row_that_says_which_program():
    _, events = journal()
    row = next(e for e in events if e.get("what") == "own-mount")
    assert act("m.sessionEventWords(input)", row) == {"tone": "warn", "words": "A program rearranged folders for itself", "detail": "mount · mount",
                                                       "translated": False}


# -- the page, in English and German ------------------------------------------------------------------------------------
WORDS = {
    "en": ["Files read", "partly", "Opened: files that usually hold keys or passwords", ".env.local", "Tried to open, not in the box",
           "/home/agent/.ssh/id_ed25519", "not in the box", "Files read by claude", "spec.md", "System and installed programs", "Git data",
           "A program rearranged folders for itself"],
    "de": ["Gelesene Dateien", "teilweise", "Geöffnet: Dateien, die üblicherweise Schlüssel oder Passwörter enthalten", ".env.local",
           "Versucht zu öffnen, in der Box nicht vorhanden", "/home/agent/.ssh/id_ed25519", "nicht in der Box", "Von claude gelesene Dateien",
           "spec.md", "System und installierte Programme", "Git-Daten", "Ein Programm hat Ordner für sich umgehängt"],
}
SUBS = {"en": ["The agent's own program. · /usr/bin/claude · pid 7 · read 2 files", "/usr/bin/cat · pid 8 · read 1 file",
               "read by cat · Folder you allowed", "claude tried to open it", "37 files opened · listed 4 folders", "1 file opened · read by claude"],
        "de": ["/usr/bin/cat · pid 8 · 1 Datei gelesen", "gelesen von cat · Von dir erlaubter Ordner", "claude hat versucht, sie zu öffnen",
               "37 Dateien geöffnet · 4 Ordner aufgelistet", "1 Datei geöffnet · gelesen von claude"]}


@pytest.mark.parametrize("lang", ["en", "de"])
def test_the_session_page_shows_the_reads_and_the_own_mount(app_module, lang):
    session, events = journal()
    result = page(app_module, session, events, lang)
    words = result["words"]
    for word in WORDS[lang]:
        assert word in words, (lang, word)
    for sub in SUBS[lang]:
        assert any(sub in word for word in words), (lang, sub)
    clock = next(w for w in words if w.startswith(OWN_MOUNT[lang].split("(")[0])).split("(mount, ")[1].split(")")[0]
    assert OWN_MOUNT[lang].format(time=clock) in words
    assert ("Not shown:" if lang == "en" else "Nicht gezeigt:") in words
    assert not any("what it read" in w or "was sie gelesen hat" in w for w in words)
    if lang == "de":                                                  # no English word of the reads view on the German page
        english = set(WORDS["en"]) - {".env.local", "/home/agent/.ssh/id_ed25519", "spec.md"}
        assert not english & set(words), english & set(words)


@pytest.mark.parametrize("lang", ["en", "de"])
def test_the_files_read_filter_reads_the_reads_alone(app_module, lang):
    session, events = journal()
    sid = session["id"]
    reads = [e for e in events if e["source"] == "reads"]
    chip = {"en": "Files read4", "de": "Gelesene Dateien4"}[lang]
    result = page(app_module, session, events, lang, steps=[{"click": chip}],
                  responses={f"/api/sessions/{sid}/events?after=0&limit=500&source=reads": {"events": reads, "next": None}})
    assert f"/api/sessions/{sid}/events?after=0&limit=500&source=reads" in result["requested"]
    words = result["words"]
    assert ("Files read by claude" if lang == "en" else "Von claude gelesene Dateien") in words
    assert not any(w.startswith(("cat /workspace", "mount --bind")) for w in words)       # programs are not this filter's rows


@pytest.mark.parametrize("lang", ["en", "de"])
def test_a_session_from_before_reads_says_they_were_not_recorded(app_module, lang):
    session, events = old_session()
    words = page(app_module, session, events, lang)["words"]
    assert NOT_RECORDED[lang] in words
    assert any(w.startswith("what it read," if lang == "en" else "was sie gelesen hat,") for w in words)
    assert ("Files read" if lang == "en" else "Gelesene Dateien") not in words      # no lamp and no filter


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize("lang", ["en", "de"])
def test_macos_and_windows_pages_say_reads_are_not_shown(app_module, platform, lang):
    start = datetime(2026, 11, 29, 11, 0, tzinfo=timezone.utc)
    item, log = (mac_session if platform == "macos" else windows_session)(start)
    words = page(app_module, item, copy.deepcopy(log.events), lang)["words"]
    assert any(w.startswith("what it read," if lang == "en" else "was sie gelesen hat,") for w in words), words
    assert NOT_RECORDED[lang] not in words
    assert ("Files read" if lang == "en" else "Gelesene Dateien") not in words
