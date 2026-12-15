import json

import pytest
from aqt_evidence import bytes_hash, catalogues

from aqt_trail import anchors, cli
from aqt_trail.alcoa import alcoa_report, export_dry_run, render
from aqt_trail.cli import main
from aqt_trail.export import export_bundle, render_html, render_markdown, select, verify_bundle
from aqt_trail.state import open_writer, read_records, service_keys
from aqt_trail.tsa import load_ca
from aqt_trail.verify import verify_trail

from conftest import event, human, observed_stub

ATTRIBUTES = ["attributable", "legible", "contemporaneous", "original", "accurate", "complete", "consistent",
              "enduring", "available", "traceable"]


@pytest.fixture
def anchored(config):
    w = open_writer(config)
    first = w.append(event("one"), observed_stub())[0]
    w.append(event("two", links=[{"rel": "follows", "ref": first["id"]}]), observed_stub())
    anchors.checkpoint(w, tsa_url="test:", test_dir=config.state / "test-tsa")
    w.close()
    return config


def report_for(config, **kw):
    records = read_records(config.trail_path)
    ca = load_ca(config.state / "test-tsa" / "ca.pem") if (config.state / "test-tsa").exists() else None
    report = verify_trail(config.trail_path, keys=service_keys(config), checkpoints=config.checkpoints_path, tsa_ca=ca)
    kw.setdefault("test_tsa", True)      # these trails are anchored by the TEST ONLY authority on purpose
    return alcoa_report(records, report, export_check=lambda: export_dry_run(config), **kw)


def test_clean_anchored_trail_passes_every_attribute(anchored):
    results = report_for(anchored)
    assert [r["attribute"] for r in results] == ATTRIBUTES
    assert all(r["id"] == f"alcoa:{r['attribute']}" for r in results)
    assert all(catalogues.item(ref) for r in results for ref in r["related"])  # cited clauses exist
    assert {r["attribute"]: r["status"] for r in results} == {a: "pass" for a in ATTRIBUTES}, render(results)


def test_problems_show_up(config):
    w = open_writer(config)
    w.append(event("claims-human", who=human("owner")), observed_stub(harness="codex"))
    w.append(event("dangling", links=[{"rel": "x", "ref": "rec_" + "0" * 28}]), observed_stub())
    w.drain([event("late")], source="spool")
    w.close()
    status = {r["attribute"]: r["status"] for r in report_for(config)}
    assert status["attributable"] == "fail" and status["enduring"] == "fail"
    assert status["complete"] == "warn" and status["traceable"] == "warn" and status["original"] == "pass"
    assert "alcoa:enduring" in render(report_for(config), "md")


def test_export_bundle_verifies_and_detects_tampering(anchored, tmp_path):
    bundle = export_bundle(anchored, tmp_path / "bundle")
    manifest = json.loads((bundle / "MANIFEST.json").read_text())
    assert set(manifest["files"]) >= {"trail.jsonl", "checkpoints.jsonl", "keys/service.key.pub", "VERIFY.md",
                                      "tsa-ca.TEST-ONLY.pem"}
    report = verify_bundle(bundle)
    assert report.ok and report.anchors_verified == 0        # the bundle's own TEST ONLY CA is not trusted
    assert verify_bundle(bundle, test_tsa=True).anchors_verified == 1
    trail = bundle / "trail.jsonl"
    trail.write_bytes(trail.read_bytes().replace(b'"one"', b'"ONE"'))
    broken = verify_bundle(bundle)
    assert not broken.ok and "does not match MANIFEST.json" in broken.problems[0]
    archive = export_bundle(anchored, tmp_path / "packed", tar=True)
    assert archive.name == "packed.tar.gz" and archive.exists()


def test_report_rendering_and_filters(anchored):
    records = read_records(anchored.trail_path)
    chosen = select(records, type="trail.event")
    assert [r["action"] for r in chosen] == ["one", "two"]
    assert select(records, type="trail.*") == records
    md = render_markdown(chosen, title="Trail", summary="intact")
    assert md.count("\n| ") == 3 and "human:alice" in md
    page = render_html(records, title="Trail <x>", summary="intact")
    assert "&lt;x&gt;" in page and "prefers-color-scheme" in page


@pytest.mark.parametrize("options", [[], ["--tar"]], ids=["directory", "tar"])
def test_export_cli_requires_a_trail(config, tmp_path, capsys, options):
    assert config.meta_path.exists()
    assert not config.trail_path.exists()
    destination = tmp_path / "bundle"
    assert main(["export", "--out", str(destination), *options]) == 2
    result = capsys.readouterr()
    assert "there is no trail to export yet" in result.err
    assert not result.out
    assert not destination.exists()
    assert not destination.with_suffix(".tar.gz").exists()


@pytest.mark.parametrize("options", [[], ["--tar"]], ids=["directory", "tar"])
def test_export_cli_fails_if_the_trail_disappears_after_the_precheck(config, tmp_path, monkeypatch, capsys, options):
    with open_writer(config) as writer:
        writer.append(event("one"), observed_stub())

    def export_after_removing_trail(source, out, *, tar):
        source.trail_path.unlink()
        return export_bundle(source, out, tar=tar)

    monkeypatch.setattr(cli, "export_bundle", export_after_removing_trail)
    destination = tmp_path / "bundle"
    assert main(["export", "--out", str(destination), *options]) == 2
    result = capsys.readouterr()
    assert "trail.jsonl" in result.err
    assert not result.out
    assert not destination.exists()
    assert not destination.with_suffix(".tar.gz").exists()


def test_export_cli_keeps_dotted_targets_distinct(config, writer, tmp_path):
    writer.append(event("one"), observed_stub())
    assert not config.checkpoints_path.exists()
    for name in ("run.1", "run.2"):
        assert main(["export", "--out", str(tmp_path / name), "--tar"]) == 0
        assert verify_bundle(tmp_path / name).ok
    assert sorted(p.name for p in tmp_path.glob("*.tar.gz")) == ["run.1.tar.gz", "run.2.tar.gz"]


def test_export_does_not_replace_an_existing_archive(writer, tmp_path):
    writer.append(event("one"), observed_stub())
    archive = tmp_path / "run.tar.gz"
    archive.write_bytes(b"existing archive")
    assert main(["export", "--out", str(tmp_path / "run"), "--tar"]) != 0
    assert archive.read_bytes() == b"existing archive"


@pytest.mark.parametrize("filename", ["trail.jsonl", "checkpoints.jsonl"])
def test_export_rejects_an_incomplete_copy(anchored, tmp_path, capsys, filename):
    with (anchored.state / filename).open("ab") as stream:
        stream.write(b'{"unfinished":')
    destination = tmp_path / "bundle"
    assert main(["export", "--out", str(destination), "--tar"]) != 0
    assert filename in capsys.readouterr().err
    assert not (tmp_path / "bundle.tar.gz").exists()
    assert not (destination / "MANIFEST.json").exists()


@pytest.mark.parametrize("kind", ["parent", "absolute", "symlink"])
def test_bundle_verification_rejects_manifest_paths_outside(anchored, tmp_path, kind):
    bundle = export_bundle(anchored, tmp_path / "bundle")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside the bundle")
    name = "../outside.txt" if kind == "parent" else str(outside)
    if kind == "symlink":
        name = "alias.txt"
        try:
            (bundle / name).symlink_to(outside)
        except OSError as error:
            pytest.skip(f"cannot create a symlink: {error}")
    path = bundle / "MANIFEST.json"
    manifest = json.loads(path.read_text())
    manifest["files"][name] = bytes_hash(outside.read_bytes())
    path.write_text(json.dumps(manifest))
    report = verify_bundle(bundle)
    assert not report.ok and any("outside the bundle" in problem for problem in report.problems)
