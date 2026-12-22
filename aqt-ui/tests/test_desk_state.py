"""One state for the desk (static/state.js): the header readout, the headline with its action, the REC lamp, the
status rows and the count cannot disagree. "Quiet" and "You're all caught up" exist only while recording works."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_core import core_for

STATIC = Path(__file__).resolve().parents[1] / "src" / "aqt_ui" / "static"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
CHECKED = "2026-11-23T10:00:00Z"


def run(script: str, value):
    source = f'import * as m from {json.dumps((STATIC / "state.js").as_uri())};\nconst input = {json.dumps(value)};\n' \
             f'console.log(JSON.stringify({script}));'
    done = subprocess.run(["node", "--input-type=module", "-e", source], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def desk(**state):
    return run("m.deskState(input)", state)


def overview(trail="intact", running=True, needed=False, needs=(), checked=CHECKED):
    return {"status": {"state": trail, "writer": {"running": running, "spooled": 0},
                       "check": {"checked_at": checked} if checked else None},
            "setup": {"needed": needed}, "needs": list(needs)}


def entry(key, lane, id_=None):
    return {"id": id_ or f"x:{key}", "key": key, "lane": lane, "state": "s", "args": {}}


# the state found in the real app: a fresh home without systemd, setup left at its audit-trail step
LEFT_AT_SETUP = overview("missing", False, True, [entry("trail_missing", "status", "trail:trail_missing")])


def test_setup_unfinished_while_not_recording_never_claims_calm():
    d = desk(overview=LEFT_AT_SETUP, problems=[{"id": "writer", "result": "fail", "can_apply": False}], projects=0)
    assert (d["kind"], d["readout"], d["headline"]) == ("setup", "Setup open", "Setup is not finished.")
    assert d["sub"] == "AQT is not recording. Finish the setup to start."
    assert d["action"] == {"label": "Continue setup", "path": "/welcome"}          # the one primary action
    assert d["recording"] == "none" and d["rec"]["on"] is False and d["rec"]["word"] == "Rec off" and d["lit"] is True
    assert d["count"] == 0                                                         # what the app's title shows


def test_every_problem_row_leads_somewhere_and_no_row_contradicts_itself():
    rows = {row["id"]: row for row in desk(overview=LEFT_AT_SETUP, projects=0)["rows"]}
    assert rows["recording"]["action"]["path"] == "/welcome" and rows["log"]["action"]["path"] == "/welcome"
    assert rows["projects"]["action"]["path"] == "/projects"
    assert rows["log"]["words"] == "No log yet" and "checked" not in rows["log"]   # a failed look at no log is no check
    fine = {row["id"]: row for row in desk(overview=overview(), projects=2)["rows"]}
    assert not any("action" in row for row in fine.values()) and fine["log"]["checked"] == CHECKED


@pytest.mark.parametrize(("view", "kind", "readout", "headline"), [
    (overview(running=False), "paused", "Not recording", "Recording is paused."),
    (overview("missing", False), "none", "Not recording", "AQT is not recording."),
    (overview("broken"), "fault", "Log fault", "The log does not verify."),
    (overview("unverified", False, True), "setup", "Setup open", "Setup is not finished."),
    (overview(needs=[entry("case_held", "now")]), "now", "1 needs you", None),
])
def test_quiet_exists_only_while_recording_works_and_nothing_waits(view, kind, readout, headline):
    d = desk(overview=view)
    assert (d["kind"], d["readout"], d["headline"]) == (kind, readout, headline)
    assert d["lit"] is True and "You're all caught up." not in json.dumps(d)


def test_quiet_when_all_is_well_even_with_cases_for_later():
    d = desk(overview=overview(needs=[entry("review_due", "later"), entry("gate", "status")]), projects=1)
    assert (d["kind"], d["readout"], d["headline"], d["count"]) == ("quiet", "Quiet", "You're all caught up.", 0)
    assert d["rec"] == {"on": True, "word": "Rec", "title": "Recording runs"} and d["lit"] is False


@pytest.mark.parametrize(("spool", "headline"), [
    ({"spooled": None, "waiting": None, "unreadable": None, "refused": None, "error": "could not read spool"},
     "Spool status unknown"),
    ({"spooled": 0, "waiting": 0, "unreadable": 0, "refused": 1}, "Spool needs a look"),
])
def test_spool_attention_opens_recording_settings(spool, headline):
    view = overview()
    view["status"]["writer"]["spool"] = spool
    status = desk(overview=view)
    assert status["headline"] == headline
    assert status["action"] == {"label": "See why", "path": "/settings#recording"}


def test_paused_with_cases_keeps_one_count_and_the_headline_speaks_for_its_own_case():
    d = desk(overview=overview(running=False, needs=[entry("writer_down", "now"), entry("case_held", "now")]),
             problems=[{"id": "writer", "result": "fail", "can_apply": True}])
    assert d["count"] == 2 and d["readout"] == "Not recording · {n}" and d["readoutVars"] == {"n": 2}
    assert d["covered"] == ["writer_down"]
    assert d["action"]["label"] == "Restart recording" and d["action"]["apply"] == "writer"
    assert desk(overview=overview(running=False), decisions=False)["readout"] == "Read-only"
    without = desk(overview=overview(running=False))["action"]
    assert without["path"] == "/case/trail:writer_down" and not without["apply"]


def test_a_writer_for_another_trail_is_named_not_called_paused():
    """Nachprüfung 5881bee, item 3: when the writer answers for another trail (writer.problem), the headline, the REC
    lamp and the recording row say so, as Settings does, and lead to Settings instead of a restart."""
    view = overview(running=False, needs=[entry("writer_down", "now")])
    view["status"]["writer"].update(problem="The writer serves trail log-other. This trail is log-here.",
                                    identities={"local": "log-here", "writer": "log-other"})
    d = desk(overview=view, problems=[{"id": "writer", "result": "fail", "can_apply": False}])
    shown = [d["readout"], d["headline"], d["sub"], d["rows"], d["rec"]]
    assert d["headline"] == "The recorder writes to another log." and "paused" not in json.dumps(shown).lower()
    assert (d["sub"], d["subVars"]) == ("The writer serves trail {writer}. This trail is {local}.",
                                        {"local": "log-here", "writer": "log-other"})
    assert d["action"] == {"label": "See why", "path": "/settings#recording"} and d["covered"] == ["writer_down"]
    rows = {row["id"]: row for row in d["rows"]}
    assert rows["recording"]["words"] == d["rec"]["title"] == "The recorder writes to another log."
    view["status"]["writer"].pop("identities")
    view["status"]["writer"]["problem"] = "the writer did not identify itself for local trail log-here"
    d = desk(overview=view)
    assert d["headline"] == "AQT cannot tell which log the recorder writes to."
    assert (d["sub"], d["subVars"]) == ("the writer did not identify itself for local trail log-here", {})


def test_a_check_that_stops_agents_reporting_is_not_calm():
    d = desk(overview=overview(), problems=[{"id": "command", "result": "warn", "can_apply": False, "data": {"in_app": "aqt_command"}}], app=True)
    assert (d["kind"], d["headline"]) == ("health", "Agents can't reach AQT") and d["action"]["install"] is True
    look = desk(overview=overview(), problems=[{"id": "service", "result": "warn"}])
    assert look["kind"] == "quiet" and look["rows"][-1]["action"] == {"path": "/settings"}     # it can wait, and leads there


def test_every_word_of_the_state_has_german():
    words = run("Object.values(m.WORDS)", None)
    i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
    start = i18n.index("export const DE")
    keys = set(re.findall(r'"((?:[^"\\]|\\.)*)":\s', i18n[start:i18n.index("\n};", start)]))
    assert not set(words) - keys, sorted(set(words) - keys)


def test_the_real_core_on_a_fresh_home_gives_the_same_count_as_the_page(env):
    from aqt_ui.core import QueueWatch
    from aqt_ui.views.overview import build
    core = core_for()
    body = QueueWatch(core).poll()
    d = desk(overview=json.loads(json.dumps(build(core), default=str)))
    assert d["count"] == body["count"] == 0 and d["kind"] == "setup" and d["rec"]["on"] is False
