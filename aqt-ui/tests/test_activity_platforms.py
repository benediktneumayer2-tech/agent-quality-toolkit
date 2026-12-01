"""The Activity view on macOS and Windows (s6 contract): the header says what each platform observes and never more,
"Fully observed" needs all three sources complete (so never without a box), "limited" has its lamp and words, Mac
program rows without an exit code say so instead of "all exit 0", Windows direct connections are rows of their own,
and Codex and Observe every start stay on Linux. The page parts are rendered by the real router in Node, in English
and German."""

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import pytest
from activity_fixture import build

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")
NOW = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)
LEAD = "Observed by AQT, not reported by the agent."


def act(script: str, value=None):
    source = (f'import * as m from {json.dumps((STATIC / "activity.js").as_uri())};\nconst input = {json.dumps(value)};\n'
              f'console.log(JSON.stringify({script}));')
    done = subprocess.run([NODE, "--input-type=module"], input=source, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def fixture():
    sessions, events = build(NOW)
    return {s["id"]: s for s in sessions}, events


def test_macos_is_partly_observed_with_its_own_paragraph_and_network_line():
    sessions, _ = fixture()
    mac = sessions["s-mac-kl56"]
    w = act("m.observedWords(input)", mac)
    assert (w["level"], w["stamp"], w["title"], w["platform"]) == ("partial", "Partly observed", LEAD, "macos")
    assert w["what"].startswith("The session ran in a closed box. Shown: every connection that left the box")
    assert [(x["id"], x["coverage"], x["word"]) for x in w["lamps"]] == [("programs", "sampled", "sampled"), ("connections", "all", "all"),
                                                                          ("files", "all", "all")]
    assert w["limits"] == [] and w["whatFiles"] is None              # the paragraph says it once
    assert w["notShownMore"] == "Also not shown: exit codes of programs, and what macOS system services did at its request."
    assert w["boxTitle"] == "What the box allowed" and w["contained"] and w["services"] == mac["services"]
    assert w["how"][0].startswith("Programs: AQT looks at the session's running programs")
    network = [line for line in act("m.grantLines(input)", mac) if line["id"] == "network"]
    assert [item["words"] for item in network[0]["items"]] == [
        "web connections through AQT's recorder. Everything else is closed, including SSH and servers on this Mac."]
    # the network line is there even when the core sends no network row
    bare = act("m.grantLines(input).map((l) => l.id)", {**mac, "grants": None})
    assert bare == ["network"]


def test_windows_is_partly_observed_counts_programs_and_names_what_it_watched():
    sessions, _ = fixture()
    win = sessions["s-win-op78"]
    w = act("m.observedWords(input)", win)
    assert (w["level"], w["stamp"], w["title"], w["contained"]) == ("partial", "Partly observed", LEAD, False)
    assert w["what"].startswith("On Windows the session does not run in a closed box.") and "(Windows counted {total}, AQT shows {shown})" in w["what"]
    assert w["whatVars"] == {"total": 209, "shown": 209}
    assert [(x["coverage"], x["word"], x["tone"]) for x in w["lamps"]] == [("all", "all", "finished"), ("limited", "limited", "warn"),
                                                                           ("limited", "limited", "warn")]
    assert w["limits"] == [] and w["network"] is None
    assert w["notShownMore"].startswith("Also not shown: files changed outside the listed folders, direct connections too short to see")
    assert "(Task Scheduler, WMI, WSL)" in w["notShownMore"]
    assert w["boxTitle"] == "What AQT watched" and w["byAqt"] == "Recorded by AQT, not written by the agent."
    assert [(x["words"], x["vars"]["folder"]) for x in w["watched"]] == [("the project folder", "shop-api"), ("{agent}'s own settings and files", ".claude"),
                                                                         ("{folder} (added by you)", "price-lists")]
    # an unknown label is shown as the core sent it, a missing one as the folder's name
    odd = act("m.watchedFolders(input)", {"harness": "claude", "watched": [{"path": "D:\\work\\x", "label": "build output"}, {"path": "D:\\work\\y"}]})
    assert [(x["words"], x["text"]) for x in odd] == [(None, "build output"), (None, "y")]


def test_windows_says_both_counts_when_they_disagree_and_never_full_without_a_box():
    sessions, _ = fixture()
    win = sessions["s-win-op78"]
    apart = {**win, "coverage": {**win["coverage"], "programs": "sampled"}, "counts": {**win["counts"], "process_total": 212}}
    w = act("m.observedWords(input)", apart)
    assert w["what"] == "Only the sources whose lamp says all were recorded completely."
    assert w["limits"][0] == ["Windows counted {total} programs in this session, AQT shows {shown}.", {"total": 212, "shown": 209}]
    assert w["limits"][1:] == ["Connections are complete only for programs that use AQT's recorder. Direct ones appear as AQT saw them.",
                               "File changes are complete only in the watched folders."]
    # the core said all, but the numbers differ: the line is there anyway
    stale = act("m.observedWords(input).limits[0]", {**win, "counts": {**win["counts"], "process_total": 210}})
    assert stale == ["Windows counted {total} programs in this session, AQT shows {shown}.", {"total": 210, "shown": 209}]
    claims = {**win, "observed": "full", "coverage": {"programs": "all", "connections": "all", "files": "all"}}
    assert act("m.observedLevel(input)", claims) == "partial"
    linux_full = {"observed": "full", "coverage": {"programs": "all", "connections": "all", "files": "all"}}
    assert act("[m.observedLevel(input), m.observedWords(input).stamp]", linux_full) == ["full", "Fully observed"]
    for limited in ({"programs": "limited", "connections": "all", "files": "all"}, {"programs": "all", "connections": "all", "files": "limited"}):
        assert act("m.observedWords(input).stamp", {**linux_full, "coverage": limited}) == "Partly observed"


def test_linux_sessions_keep_their_header():
    sessions, _ = fixture()
    w = act("m.observedWords(input)", sessions["s-partial-gh78"])
    assert (w["title"], w["platform"], w["notShownMore"], w["boxTitle"]) == (
        "Partly observed by AQT, not reported by the agent.", "linux", None, "What the box allowed")
    assert w["limits"] == ["Programs are sampled: very short ones can be missing."]


def test_mac_programs_without_an_exit_code_never_read_as_exit_0():
    sessions, events = fixture()
    mac, log = sessions["s-mac-kl56"], events["s-mac-kl56"]
    git = next(e for e in log if e.get("argv") == ["git", "status", "--short"])
    harness = next(e for e in log if e.get("harness"))
    out = act("input.map(([e, s]) => m.programOutcome(e, s))", [[git, mac], [harness, mac]])
    assert (out[0]["word"], out[0]["noExit"]) == ("ended", True)
    assert (out[1]["word"], out[1]["vars"], out[1].get("noExit", False)) == ("exit {n}", {"n": 0}, False)
    rows = act("m.foldRows(input[0], input[1])", [log, mac])
    burst = next(r for r in rows if r["type"] == "burst")
    assert burst["count"] == 37 and burst["unknown"] == 37
    assert act("m.burstOutcome(input)", burst) == {"tone": "finished", "word": "ended", "vars": {}, "noExit": ["exit codes not available", {}]}
    mixed = {**burst, "unknown": 5}
    assert act("m.burstOutcome(input).noExit", mixed) == ["{n} without an exit code", {"n": 5}]


def test_windows_direct_connections_are_rows_of_their_own():
    sessions, events = fixture()
    win, log = sessions["s-win-op78"], events["s-win-op78"]
    direct = next(e for e in log if e.get("via") == "direct")
    assert act("m.connectionOutcome(input)", direct) == {"tone": "info", "word": "direct"}
    two = [direct, {**direct, "seq": direct["seq"] + 1000, "t": direct["t"]}]
    group = act("m.foldRows(input[0], input[1]).find((r) => r.type === 'host')", [two, win])
    assert (group["direct"], group["refused"]) == (2, 0)
    assert act("m.groupOutcome(input)", group) == {"tone": "info", "word": "direct", "vars": {}}
    mixed = [direct, {"seq": 9001, "t": direct["t"], "source": "connection", "host": direct["host"], "port": 443, "result": "allowed", "via": "recorder"}]
    assert sorted(r.get("host") or r["event"]["host"] for r in act("m.foldRows(input[0], input[1])", [mixed, win])) == [direct["host"]] * 2
    # every Windows program row keeps its exit code; 200 runs of one command are one row that says all exit 0
    burst = next(r for r in act("m.foldRows(input[0], input[1])", [log, win]) if r["type"] == "burst")
    assert burst["count"] == 200 and act("m.burstOutcome(input)", burst)["word"] == "all exit 0"


def test_codex_and_observe_every_start_stay_on_linux():
    got = act("['linux', 'macos', 'windows', null].map((p) => [m.harnessesOn(p), m.observesEveryStart(p), m.startWords(p).slice(0, 60)])")
    assert [g[0] for g in got] == [["claude", "codex"], ["claude"], ["claude"], ["claude", "codex"]]
    assert [g[1] for g in got] == [True, False, False, True]
    assert "does not run in a closed box" in act("m.startWords('windows')")
    lines = act("['linux', 'macos', 'windows'].map((p) => m.defaultGrants(p).map(([id, label, glyph, items]) => [id, items]))")
    assert [x[0] for x in lines[2]] == ["watched", "not_contained"]
    assert dict(lines[1])["network"] == ["web connections through AQT's recorder. Everything else is closed, including SSH and servers on this Mac."]
    assert dict(lines[0])["network"] == ["web connections (HTTP, HTTPS) through AQT's recorder. Everything else is closed, including SSH."]


# -- the page, rendered by the real router in Node -----------------------------------------------------------------------
@pytest.fixture(scope="module")
def app_module(tmp_path_factory):
    folder = tmp_path_factory.mktemp("platform-render")
    (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for source in STATIC.glob("*.js"):
        shutil.copyfile(source, folder / source.name)
    app = folder / "app.js"
    code = app.read_text(encoding="utf-8")
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route };\n", encoding="utf-8")
    return app


OVERVIEW = {"status": {"state": "intact", "writer": {"running": True, "spooled": 0}, "records": 3, "head_seq": 2},
            "needs": [], "setup": {"needed": False}, "alcoa": [], "refusals": [], "tools": [], "project_count": 1}


def render(app_module, path, lang, platform, responses, sessions):
    request = {"path": path, "responses": responses, "overview": OVERVIEW, "setup": {"checks": [], "service": True, "command": {}},
               "sessions": sessions, "lang": lang, "platform": platform, "projects": ["/home/you/code/shop-api"]}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True,
                          encoding="utf-8", capture_output=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    page = json.loads(proc.stdout)
    assert not page["error"], page["error"]
    return page


def session_responses(item, log):
    sid = item["id"]
    return {f"/api/sessions/{sid}": item,
            f"/api/sessions/{sid}/events?{urlencode({'after': 0, 'limit': 500})}": {"events": log, "next": None}}


@pytest.mark.parametrize("sid,platform", [("s-mac-kl56", "macos"), ("s-win-op78", "windows")])
def test_the_session_page_says_what_the_platform_observed_in_both_languages(app_module, sid, platform):
    sessions, events = fixture()
    item = sessions[sid]
    shown = {}
    for lang in ("en", "de"):
        page = render(app_module, f"/activity/{sid}", lang, platform, session_responses(item, events[sid]), [item])
        assert not page["unexpected"], page["unexpected"]
        shown[lang] = " ".join(page["words"])
    en, de = shown["en"], shown["de"]
    assert LEAD in en and "Partly observed" in en and "Fully observed" not in en
    assert "Von AQT beobachtet, nicht vom Agenten berichtet." in de and "Teilweise beobachtet" in de
    if platform == "macos":
        assert "The session ran in a closed box." in en and "Also not shown:" in en and "servers on this Mac" in en
        assert "exit code not available" in en and "exit codes not available" in en and "all exit 0" not in en
        assert "What the box allowed" in en and "Was die Box erlaubte" in de and "Exit-Code nicht verfügbar" in de
        assert "Die Sitzung lief in einer geschlossenen Box." in de and "Ebenfalls nicht gezeigt:" in de
    else:
        assert "(Windows counted 209, AQT shows 209)" in en and "(Windows zählte 209, AQT zeigt 209)" in de
        assert "What AQT watched" in en and "What the box allowed" not in en and "Was AQT überwacht hat" in de
        assert "the agent can read and change whatever your account can, and reach the network directly." in en
        assert "the project folder · Claude Code's own settings and files · price-lists (added by you)" in en
        assert "direct" in en and "address and port only" in en and "nur Adresse und Port" in de
        assert "Unter Windows läuft die Sitzung nicht in einer geschlossenen Box." in de
    for sentence in ("Shown:", "Also not shown", "not reported by the agent", "Watched for changes", "Not contained"):
        assert sentence not in de, sentence


@pytest.mark.parametrize("platform", ["linux", "macos", "windows"])
def test_observe_every_start_and_codex_show_on_linux_only(app_module, platform):
    responses = {"/api/settings/observe-every-start": {"on": False, "folder": "/x", "changed": []},
                 "/api/settings/timestamp": {"url": None}, "/api/signatures": {"signers": []},
                 "/api/projects": {"projects": [], "config": "x"}}
    settings = render(app_module, "/settings", "en", platform, responses, [])
    labels = [row["label"] for row in settings["settings"]]
    assert ("Observe every start" in labels) == (platform == "linux"), labels
    assert ("/api/settings/observe-every-start" in settings["requested"]) == (platform == "linux")
    words = " ".join(settings["words"])
    if platform == "windows":
        assert "What AQT watches" in words and "On Windows an observed session does not run in a closed box." in words
    activity = " ".join(render(app_module, "/activity", "en", platform, responses, [])["words"])
    assert "Start Claude Code, observed" in activity
    assert ("Start Codex, observed" in activity) == (platform == "linux")
