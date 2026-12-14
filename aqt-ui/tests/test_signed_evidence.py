import pytest
from conftest import PASSPHRASE, SIGNER, trail_records
from test_decisions import case_detail
from test_more_decisions import run_review
from test_release import body as release_body
from test_release import change_of, finished  # noqa: F401 - fixture

from aqt_evidence import verify_statement
from aqt_trail.signers import load_registry, registry_keys
from aqt_trail.state import service_keys
from aqt_trail.verify import verify_trail
from aqt_ui.config import UiConfig


@pytest.mark.parametrize("flow", ["signoff", "trail-review", "quarantine"])
@pytest.mark.parametrize("token_like", [False, True], ids=["plain", "token-like"])
def test_signed_evidence_rejects_token_like_text(flow, token_like, request, trail, signer, ui_factory):
    project = request.getfixturevalue("finished") if flow == "signoff" else None
    client = ui_factory(config=UiConfig(projects=[project] if project else [], quality_module=True))
    client.login()
    token = "sk-ant-oat01-" + "Ab3_x-" * 15
    text = f"Reviewed the evidence. {token}" if token_like else "Reviewed the evidence."
    body = {"passphrase": PASSPHRASE, "signer_id": SIGNER, "reason": text}
    if flow == "signoff":
        path = "/api/change/0/s01/release"
        body = release_body(change_of(client), **body)
    elif flow == "trail-review":
        sheet = run_review(client)
        path = f"/api/trail/review/{sheet['id']}/sign"
        body.update(head=sheet["scope"]["head"], worksheet_sha256=sheet["worksheet_sha256"],
                    dispositions={"all": "ok"}, reason="Periodic review", conclusion=text)
    else:
        case_id = request.getfixturevalue("held_case")
        path = f"/api/quarantine/{case_id}/release"
        body["content_sha256"] = case_detail(client, case_id)["content_sha256"]

    before = len(trail_records(trail))
    status, result, raw = client.post(path, body)
    if status == 200 and result["ok"]:
        keys = registry_keys(load_registry())
        if flow == "quarantine":
            record = next(r for r in trail_records(trail) if r["id"] == result["record_id"])
            assert verify_statement(record["data"]["signature"], keys) is True, "decision signature does not verify"
        else:
            report = verify_trail(trail.trail_path, keys=service_keys(trail), signer_keys=keys)
            assert report.ok, report.problems

    if token_like:
        assert status == 400 and not result["ok"], result
        assert "Remove the secret-looking text" in result["message"]
        assert token.encode() not in raw
        assert len(trail_records(trail)) == before
    else:
        assert status == 200 and result["ok"], result
        assert len(trail_records(trail)) == before + 1
