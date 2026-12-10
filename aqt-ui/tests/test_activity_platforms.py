"""The Activity view on macOS and Windows (s6 contract): the header says what each platform observes and never more,
"Fully observed" needs all three sources complete (so never without a box), "limited" has its lamp and words, Mac
program rows without an exit code say so instead of "all exit 0", Windows direct connections are rows of their own,
and Observe every start stays on Linux. After CP-E (s6 contract addendum): the Mac programs line names the
longest gap between two of the watcher's looks (Details: how often it looked), a Mac command with no program seen is not
a finding, the Mac box lists Claude Code's settings and history and hides the keychain (no claim where the login is),
and a session whose programs were found by the process tree says so. The page parts are rendered by the real router in Node, in English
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
MAC_PROGRAMS = ("Programs are sampled: every program that ran longer than {gap} s is shown. A shorter one is shown only if AQT happened "
                "to look while it ran, so most quick commands are missing. What a missed program changed or connected to is still shown.")
MAC_BOX = ("The session ran in a closed box. Shown: every connection that left the box, and every file that differs from the start in "
           "the folders the agent could write to.")
MAC_OLD = MAC_BOX + " Programs are shown as AQT saw them running; one that ran only for an instant can be missing."
MAC_TREE = ("AQT found the session's programs by their parent process this time, so a program that detached itself can be missed and "
            "left running.")
MAC_NO_PROGRAM = "no program seen; most quick commands are missed on this Mac"
KEYCHAIN = "the macOS keychain, where Claude Code normally keeps its login"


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
    assert w["how"][0].startswith("Programs: AQT looks again and again at the session's running programs")
    network = [line for line in act("m.grantLines(input)", mac) if line["id"] == "network"]
    assert [item["words"] for item in network[0]["items"]] == [
        "web connections through AQT's recorder. Everything else is closed, including SSH and servers on this Mac."]
    # the network line and the hidden keychain are there even when the core sends no row for them
    bare = act("m.grantLines(input).map((l) => [l.id, l.items.map((i) => i.words)])", {**mac, "grants": None})
    assert bare == [["network", ["web connections through AQT's recorder. Everything else is closed, including SSH and servers on this Mac."]],
                    ["hidden", [KEYCHAIN]]]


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


def test_codex_starts_on_linux_and_macos_and_observe_every_start_stays_on_linux():
    got = act("['linux', 'macos', 'windows', null].map((p) => [m.harnessesOn(p), m.observesEveryStart(p), m.startWords(p).slice(0, 60)])")
    assert [g[0] for g in got] == [["claude", "codex", "pi"], ["claude", "codex", "pi"], ["claude", "pi"], ["claude", "codex", "pi"]]
    assert [g[1] for g in got] == [True, False, False, True]
    assert "does not run in a closed box" in act("m.startWords('windows')")
    lines = act("['linux', 'macos', 'windows'].map((p) => m.defaultGrants(p).map(([id, label, glyph, items]) => [id, items]))")
    assert [x[0] for x in lines[2]] == ["watched", "not_contained"]
    assert dict(lines[1])["network"] == ["web connections through AQT's recorder. Everything else is closed, including SSH and servers on this Mac."]
    assert dict(lines[0])["network"] == ["web connections (HTTP, HTTPS) through AQT's recorder. Everything else is closed, including SSH."]
    # Settings › Observation on macOS: settings and history, no login; the keychain is hidden. Linux keeps its words.
    assert "the agent's own settings and history" in dict(lines[1])["write"]
    assert dict(lines[1])["hidden"][0] == KEYCHAIN and len(dict(lines[1])["hidden"]) == 2
    assert "the agent's own settings, login and history" in dict(lines[0])["write"] and KEYCHAIN not in dict(lines[0])["hidden"]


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


def render(app_module, path, lang, platform, responses, sessions, steps=None):
    request = {"path": path, "responses": responses, "overview": OVERVIEW, "setup": {"checks": [], "service": True, "command": {}},
               "sessions": sessions, "lang": lang, "platform": platform, "projects": ["/home/you/code/shop-api"],
               "steps": steps or []}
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
def test_start_keys_and_observe_every_start_match_the_platform(app_module, platform):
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
    assert "Start pi, observed" in activity
    assert ("Start Codex, observed" in activity) == (platform != "windows")


@pytest.mark.parametrize("lang, heading, key", [
    ("en", "AQT's box hides the Keychain.", "Start Codex, observed"),
    ("de", "Die Box von AQT verbirgt den Schlüsselbund.", "Codex beobachtet starten"),
])
def test_macos_shows_the_file_login_hint_before_starting_codex(app_module, lang, heading, key):
    command = "codex -c cli_auth_credentials_store=file login"
    for missing in (True, False):
        response = {"/api/sessions": {"sessions": [], "codex_file_login_missing": missing}}
        words = " ".join(render(app_module, "/sessions", lang, "macos", response, [])["words"])
        if missing:
            assert words.index(heading) < words.index(command) < words.index(key)
        else:
            assert key in words and command not in words


def test_macos_codex_grants_include_its_file_login():
    session = {"platform": "macos", "harness": "codex",
               "grants": [{"mode": "write", "code": "harness_state", "path": "/home/user/.codex"}]}
    item = act("m.grantLines(input).find((line) => line.id === 'write').items[0]", session)
    assert item["words"].replace("{agent}", item["vars"]["agent"]) == "Codex's own settings, login and history"


# -- after CP-E: the Mac programs line, Details, tool calls without a program, the keychain, the process tree -------------
def test_mac_programs_line_promises_only_what_the_longest_gap_allows():
    sessions, _ = fixture()
    mac = sessions["s-mac-kl56"]
    assert mac["programs_sample"] == {"looks": 4380, "max_gap_s": 0.137} and mac["membership"] == "sandbox"
    w = act("m.observedWords(input)", mac)
    # the paragraph ends with the programs line instead of "one that ran only for an instant can be missing"
    assert (w["what"], w["programsLine"], w["limits"]) == (MAC_BOX, [MAC_PROGRAMS, {"gap": 0.14}], [])
    assert w["membershipTree"] is None
    # B is rounded up, never down: a program that lived longer than the number shown was seen
    gaps = act("input.map(m.gapSeconds)", [0.05, 0.054, 0.137, 0.3, 1.2, 1.234, 12.3, 0, -1, None, "x"])
    assert gaps == [0.05, 0.06, 0.14, 0.3, 1.2, 1.3, 13, None, None, None, None]
    # without the field (an older core): the old sentence, and no Details line
    old = act("m.observedWords(input)", {k: v for k, v in mac.items() if k != "programs_sample"})
    assert (old["what"], old["programsLine"]) == (MAC_OLD, None)
    assert not any(isinstance(x, list) for x in old["how"])
    # a session that has not looked twice yet promises no gap ("longer than 0 s")
    for early in ({"looks": 0, "max_gap_s": 0.0}, {"looks": 1, "max_gap_s": 0.12}):
        assert act("m.observedWords(input)", {**mac, "programs_sample": early})["programsLine"] is None
    # a source that is not as the Mac promises: the generic paragraph, and the programs line among the limits
    off = act("m.observedWords(input)", {**mac, "coverage": {**mac["coverage"], "connections": "off"}})
    assert off["programsLine"] is None and off["limits"] == [[MAC_PROGRAMS, {"gap": 0.14}], "Connections were not recorded."]
    # a watcher that stopped: "not recorded", never the promise
    stopped = act("m.observedWords(input)", {**mac, "coverage": {**mac["coverage"], "programs": "off"}})
    assert stopped["limits"] == ["Programs were not recorded."] and not any(isinstance(x, list) for x in stopped["how"])


def test_mac_details_say_how_often_aqt_looked():
    sessions, _ = fixture()
    how = act("m.observedWords(input).how", sessions["s-mac-kl56"])
    assert how[0] == "Programs: AQT looks again and again at the session's running programs from outside the box; most quick commands are missing."
    assert how[1] == ["AQT looked {n} times. The longest time between two looks was {gap} s.", {"n": 4380, "gap": 0.14}]
    no_count = act("m.observedWords(input).how", {**sessions["s-mac-kl56"], "programs_sample": {"max_gap_s": 0.2}})
    assert not any(isinstance(x, list) for x in no_count)


@pytest.mark.parametrize("lang,counted,unavailable", [
    ("en", "While the session ran, this Mac started at most 310 programs in total, here and everywhere else. "
     "AQT saw 58 of them in this session.", "The count of program starts on this Mac was not available."),
    ("de", "Während die Sitzung lief, hat dieser Mac insgesamt höchstens 310 Programme gestartet, hier und überall sonst. "
     "AQT hat 58 davon in dieser Sitzung gesehen.", "Die Anzahl der Programmstarts auf diesem Mac war nicht verfügbar."),
])
def test_mac_pid_count_appears_only_in_details(app_module, lang, counted, unavailable):
    sessions, events = fixture()
    mac = sessions["s-mac-kl56"]
    sid = mac["id"]
    path = f"/activity/{sid}"
    baseline = render(app_module, path, lang, "macos", session_responses(mac, events[sid]), [mac])
    for fields, expected in (({"total": 310}, counted), ({"total": None}, unavailable), ({"total": 12}, None), ({}, None)):
        sample = {**mac["programs_sample"], "counter": "pid", "seen": 58, **fields}
        session = {**mac, "programs_sample": sample}
        page = render(app_module, path, lang, "macos", session_responses(session, events[sid]), [session])
        how = baseline["activityHow"].copy()
        if expected is not None:
            how.insert(2, expected)
        assert page["activityHow"] == how
        assert page["words"] == baseline["words"]


def test_a_mac_command_without_a_seen_program_is_not_a_finding():
    sessions, _ = fixture()
    mac, linux = sessions["s-mac-kl56"], sessions["s-partial-gh78"]
    unit = {"type": "tool", "tool": {"tool": "Bash", "summary": "npm test -s", "result": "ok"}, "count": 0, "unmatched": True}
    said = act("input[1].map((s) => m.toolWords(input[0], s))", [unit, [mac, linux]])
    assert (said[0]["saw"], said[0]["flagged"]) == ({"tone": "quiet", "words": [MAC_NO_PROGRAM]}, False)
    assert said[1]["saw"]["tone"] == "warn" and said[1]["flagged"]            # Linux, sampled: still flagged
    # also when the core did not mark it unmatched; an edit without a file change stays a finding on the Mac
    quiet = act("m.toolWords(input[0], input[1]).saw", [{**unit, "unmatched": False}, mac])
    assert quiet == {"tone": "quiet", "words": [MAC_NO_PROGRAM]}
    edit = act("m.toolWords(input[0], input[1])", [{**unit, "tool": {"tool": "Edit", "summary": "src/app.py"}}, mac])
    assert edit["flagged"] and edit["saw"]["words"] == ["AQT saw no file change for this edit."]


def test_the_mac_box_lists_settings_and_history_and_hides_the_keychain():
    sessions, _ = fixture()
    lines = {line["id"]: [(i["code"], i["words"]) for i in line["items"]] for line in act("m.grantLines(input)", sessions["s-mac-kl56"])}
    assert ("harness_state_mac", "{agent}'s own settings and history") in lines["write"]
    assert lines["hidden"][0] == ("keychain_mac", KEYCHAIN) and lines["hidden"][1][0] == "everything_else"
    words = " ".join(w for items in lines.values() for _, w in items if w)
    assert "login" not in words.replace(KEYCHAIN, "")                          # no claim where the login actually is


def test_a_mac_session_found_by_its_process_tree_says_so():
    sessions, _ = fixture()
    mac = sessions["s-mac-kl56"]
    assert act("m.observedWords(input).membershipTree", {**mac, "membership": "tree"}) == MAC_TREE
    assert act("m.observedWords(input).membershipTree", {**mac, "membership": "sandbox"}) is None
    assert act("m.observedWords(input).membershipTree", {**sessions["s-partial-gh78"], "membership": "tree"}) is None   # Linux


def test_the_mac_page_after_cp_e_in_both_languages(app_module):
    sessions, events = fixture()
    mac = {**sessions["s-mac-kl56"], "membership": "tree", "programs_sample": {"looks": 9000, "max_gap_s": 0.05}}
    log = [*events["s-mac-kl56"], {"seq": 900, "t": events["s-mac-kl56"][-1]["t"], "source": "tool", "tool": "Bash", "call_id": "toolu_q1",
                                   "summary": "npm test -s", "result": "ok", "unmatched": True}]
    mac["counts"] = {**mac["counts"], "tools": 1, "unmatched": 1}
    shown = {}
    for lang in ("en", "de"):
        page = render(app_module, f"/activity/{mac['id']}", lang, "macos", session_responses(mac, log), [mac])
        assert not page["unexpected"], page["unexpected"]
        shown[lang] = " ".join(page["words"])
    en, de = shown["en"], shown["de"]
    assert MAC_PROGRAMS.format(gap="0.05") in en and "one that ran only for an instant" not in en
    assert "Jedes Programm, das länger als 0,05 s lief, wird gezeigt." in de
    assert MAC_TREE in en and "diesmal über ihren Elternprozess gefunden" in de
    assert MAC_NO_PROGRAM in en and "AQT saw no program for this command." not in en
    assert "kein Programm gesehen; die meisten schnellen Befehle werden auf diesem Mac verpasst" in de
    assert "Claude Code's own settings and history" in en and KEYCHAIN in en and "its login stays" not in en
    assert "die eigenen Einstellungen und der Verlauf von Claude Code" in de
    assert "der macOS-Schlüsselbund, in dem Claude Code seine Anmeldung normalerweise aufbewahrt" in de
    for sentence in ("Programs are sampled", "quick commands", "keychain", "parent process"):
        assert sentence not in de, sentence


def test_settings_on_macos_hide_the_keychain(app_module):
    responses = {"/api/settings/timestamp": {"url": None}, "/api/signatures": {"signers": []}, "/api/projects": {"projects": [], "config": "x"}}
    for lang, keychain in (("en", KEYCHAIN), ("de", "der macOS-Schlüsselbund, in dem Claude Code seine Anmeldung normalerweise aufbewahrt")):
        words = " ".join(render(app_module, "/settings", lang, "macos", responses, [])["words"])
        assert keychain in words
    assert KEYCHAIN not in " ".join(render(app_module, "/settings", "en", "linux", {**responses,
                                    "/api/settings/observe-every-start": {"on": False, "folder": "/x", "changed": []}}, [])["words"])


# -- macOS: Claude Code's sign-in for the box (a token from claude setup-token, kept in the Keychain) ---------------------
LOGIN = "/api/settings/claude-login"
TOKEN = "sk-ant-oat01-" + "standin" * 12
START = {"en": "Start Claude Code, observed", "de": "Claude Code beobachtet starten"}


def start_claude(app_module, saved, steps=(), *, lang="en", platform="macos", login=None):
    """The Sessions page; the first step presses Start Claude Code, observed. The fake core answers GET and POST of a
    path alike: /api/sessions has the list and the started session's id, the sign-in route its state."""
    sessions, events = fixture()
    mac = sessions["s-mac-kl56"]
    responses = {"/api/sessions": {"sessions": [], "id": mac["id"]}, **session_responses(mac, events[mac["id"]]),
                 LOGIN: login or {"saved": saved, "command": "claude setup-token"}}
    return render(app_module, "/sessions", lang, platform, responses, [], [{"click": START[lang]}, *steps])


def test_a_mac_without_the_box_sign_in_shows_its_steps_before_claude_code_starts(app_module):
    page = start_claude(app_module, False)
    words = " ".join(page["words"])
    assert LOGIN in page["requested"] and page["posted"] == []
    for sentence in ("First, sign Claude Code in for the box", "The box keeps your Keychain closed, so Claude Code cannot log in there.",
                     "Run this command in Terminal. It opens your browser to sign in, then shows a token. Copy it.",
                     "Open Terminal", "Paste the token here.", "Save and start", "Start without it",
                     "AQT keeps it in your Keychain and gives it only to Claude Code in the box."):
        assert sentence in words, sentence
    assert words.index("Run this command") < words.index("Paste the token here.") < words.index("Start without it")
    # pasted and saved: the token goes once to the sign-in route, then Claude Code starts
    wrapped = f" {TOKEN[:24]}\n{TOKEN[24:60]}\r\n {TOKEN[60:]}\n"           # a terminal may wrap it
    page = start_claude(app_module, False, [{"set": "claude-token-", "value": wrapped}, {"click": "Save and start"}])
    assert page["posted"] == [LOGIN, "/api/sessions"] and page["bodies"][0] == {"token": TOKEN}
    assert page["bodies"][1] == {"project": "/home/you/code/shop-api", "harness": "claude"}
    assert page["location"] == "/activity/s-mac-kl56"
    # or started without it
    page = start_claude(app_module, False, [{"click": "Start without it"}])
    assert page["posted"] == ["/api/sessions"] and page["location"] == "/activity/s-mac-kl56"
    # Open Terminal asks the core to open it with claude setup-token
    page = start_claude(app_module, False, [{"click": "Open Terminal"}])
    assert page["posted"] == [LOGIN + "/terminal"]


def test_a_refused_token_is_not_kept_in_the_field(app_module):
    refusal = {"ok": False, "saved": False, "reason_code": "claude_login_input",
               "message": "Paste the whole token that claude setup-token showed. It starts with sk-ant-."}
    page = start_claude(app_module, False, [{"set": "claude-token-", "value": "sk-ant-oops"}, {"click": "Save and start"},
                                            {"read": "claude-token-"}], login=refusal)
    assert page["posted"] == [LOGIN] and page["reads"] == [{"value": "", "hidden": False}]
    assert "Not saved: Paste the whole token that claude setup-token showed." in " ".join(page["words"])


KEYCHAIN_DOWN = {"__status": 503, "ok": False, "reason_code": "claude_login_keychain", "message_code": "claude_login_keychain",
                 "message": "AQT could not use your Keychain. Unlock it in Keychain Access, then try again.",
                 "message_de": "AQT konnte deinen Schlüsselbund nicht verwenden."}


@pytest.mark.parametrize("saved, platform", [(True, "macos"), (None, "macos"), ("down", "macos"), (False, "linux"),
                                             (False, "windows")])
def test_claude_code_starts_at_once_with_a_saved_sign_in_and_off_the_mac(app_module, saved, platform):
    """Saved, unknown (an older answer) or a Keychain that does not answer: the start goes on, never to the paste step."""
    login = {"command": "x"} if saved is None else KEYCHAIN_DOWN if saved == "down" else None
    page = start_claude(app_module, saved, platform=platform, login=login)
    assert page["posted"] == ["/api/sessions"] and page["location"] == "/activity/s-mac-kl56"
    assert (LOGIN in page["requested"]) == (platform == "macos")
    assert "First, sign Claude Code in for the box" not in " ".join(page["words"])


def test_the_box_sign_in_steps_in_german(app_module):
    words = " ".join(start_claude(app_module, False, lang="de")["words"])
    for sentence in ("Melde Claude Code zuerst für die Box an", "Führe diesen Befehl im Terminal aus.", "Terminal öffnen",
                     "Füge das Token hier ein.", "Speichern und starten", "Ohne starten"):
        assert sentence in words, sentence
    assert "Keychain" not in words and "Paste" not in words


def test_settings_on_macos_save_replace_and_remove_the_box_sign_in(app_module):
    base = {"/api/settings/timestamp": {"url": None}, "/api/signatures": {"signers": []}, "/api/projects": {"projects": [], "config": "x"},
            LOGIN + "/remove": {"ok": True, "saved": False}}
    missing = render(app_module, "/settings", "en", "macos", {**base, LOGIN: {"saved": False}}, [])
    [row] = [row for row in missing["settings"] if row["label"] == "Claude Code sign-in for the box"]
    assert row["effect"].startswith("The box keeps your Keychain closed")
    words = " ".join(missing["words"])
    assert "Not set" in words and "Paste the token here." in words and "Save" in missing["words"]
    when = {"saved": True, "saved_at": "2026-12-05T08:04:26Z"}
    saved = render(app_module, "/settings", "en", "macos", {**base, LOGIN: when}, [])
    words = " ".join(saved["words"])
    assert "Saved in your Keychain" in words and "Replace token…" in words and "Remove token" in words
    assert "Paste the token here." not in words
    assert "Saved on 5 December 2026. A token from claude setup-token lasts one year." in words
    assert "replace it here, then start a new session. /login in the box cannot save a sign-in." in words
    assert "Remote Control and claude.ai connectors are not available in the box." in words
    replacing = render(app_module, "/settings", "en", "macos", {**base, LOGIN: {"saved": True}}, [], [{"click": "Replace token…"}])
    assert "Paste the token here." in " ".join(replacing["words"]) and "Keep the saved token" in " ".join(replacing["words"])
    removed = render(app_module, "/settings", "en", "macos", {**base, LOGIN: {"saved": True}}, [], [{"click": "Remove token"}])
    assert removed["posted"] == [LOGIN + "/remove"]
    assert "Removed from your Keychain." in " ".join(removed["words"]) and "Not set" in " ".join(removed["words"])
    german = " ".join(render(app_module, "/settings", "de", "macos", {**base, LOGIN: when}, [])["words"])
    assert "Anmeldung von Claude Code für die Box" in german and "Im Schlüsselbund gespeichert" in german
    assert "Gespeichert am 5. Dezember 2026." in german and "/login kann in der Box keine Anmeldung speichern." in german
    # a Keychain that does not answer: said so, with Try again, and no paste field as if nothing were saved
    down = render(app_module, "/settings", "en", "macos", {**base, LOGIN: KEYCHAIN_DOWN}, [])
    words = " ".join(down["words"])
    assert "Keychain not available" in words and "Unlock it in Keychain Access" in words and "Try again" in words
    assert "Paste the token here." not in words and "Not set" not in words
    # Linux and Windows have no such row and never ask
    for platform in ("linux", "windows"):
        page = render(app_module, "/settings", "en", platform, {**base, "/api/settings/observe-every-start": {"on": False, "folder": "/x", "changed": []}}, [])
        assert LOGIN not in page["requested"] and "Claude Code sign-in for the box" not in " ".join(page["words"])

