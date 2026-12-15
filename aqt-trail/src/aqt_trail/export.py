"""Export bundles (archive copy with checksums) and legible reports."""

from __future__ import annotations

import html
import json
import os
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from aqt_evidence import bytes_hash, load_public_key, record_hash, utc_now

from .config import Config
from .signers import SignerInfo, registry_path
from .state import service_keys
from .text import md
from .tsa import load_ca
from .verify import TrailReport, load_lines, verify_trail

VERIFY_TEXT = """# Verifying this bundle

This bundle is a complete copy of an aqt-trail audit trail.

1. Check the files against `MANIFEST.json` (SHA-256 of each file), then run
   `aqt-trail verify --bundle . --pin-key <service key you kept>` (needs `aqt-trail`), or with only
   `aqt-spec`: `aqt-evidence verify trail.jsonl --key <service key> --require-signature`.
2. Compare the head in `MANIFEST.json` with head copies you stored elsewhere
   (`aqt-trail verify --bundle . --heads my-heads.jsonl`).
3. RFC 3161 tokens are in the `trail.anchor` records (`data.tsa.token_b64`); each covers
   the 32-byte head hash. Check them against the TSA CA you trust: `--tsa-ca <your copy>`, or
   `openssl ts -verify -digest <head hex> -in token.der -token_in -CAfile <TSA CA>`.

Nothing in this bundle is trusted just because it is in it: `MANIFEST.json` is not signed, and the
keys, `signers.json` and CA files here are copies for convenience. Pin the service key, pass the TSA
CA (`--tsa-ca`) and the signer registry (`--signers`) you trust. A file named `*.TEST-ONLY.pem`
belongs to the built-in test time-stamp authority, is used only with `--test-tsa` and proves
nothing about real time.
"""


def export_bundle(config: Config, out: str | os.PathLike, *, tar: bool = False) -> Path:
    out = Path(out)
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise FileExistsError(f"{out} exists and is not empty")
    out.parent.mkdir(parents=True, exist_ok=True)
    records = []
    with TemporaryDirectory(prefix=".aqt-export-", dir=out.parent) as staging:
        copies = {}
        # A checkpoint can already refer to the current head while the writer is still appending.
        # Copy checkpoints first so they cannot refer to a head newer than the trail copy.
        for source in (config.checkpoints_path, config.trail_path):
            if source == config.trail_path or source.exists():
                snapshot = Path(staging) / source.name
                shutil.copyfile(source, snapshot)
                lines, bad_line = load_lines(snapshot)
                if bad_line:
                    number, reason = bad_line
                    raise ValueError(f"{source.name} copy: line {number}: {reason}")
                copies[source.name] = snapshot
                if source == config.trail_path:
                    records = lines
        (out / "keys").mkdir(parents=True)
        for name, snapshot in copies.items():
            snapshot.rename(out / name)
    files = {}
    for pub in sorted((config.state / "keys").glob("*.pub")):
        files[f"keys/{pub.name}"] = pub
    if registry_path().exists():
        files["signers.json"] = registry_path()
    ca = config.section("anchor").get("tsa_ca")
    if ca and Path(ca).exists():
        files["tsa-ca.pem"] = Path(ca)
    test_ca = config.state / "test-tsa" / "ca.pem"
    if test_ca.exists():
        files["tsa-ca.TEST-ONLY.pem"] = test_ca
    digests = {name: bytes_hash((out / name).read_bytes()) for name in copies}
    for name, source in files.items():
        if source.exists():
            shutil.copyfile(source, out / name)
            digests[name] = bytes_hash((out / name).read_bytes())
    (out / "VERIFY.md").write_text(VERIFY_TEXT)
    digests["VERIFY.md"] = bytes_hash((out / "VERIFY.md").read_bytes())
    meta = config.meta()
    manifest = {"aqt_bundle": "0.1", "log_id": meta["log_id"], "created": utc_now(),
                "head_seq": records[-1]["chain"]["seq"] if records else None,
                "head": record_hash(records[-1]) if records else None,
                "key_ids": sorted(service_keys(config)), "files": digests}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    if tar:
        archive = out.with_name(out.name + ".tar.gz")
        stream = archive.open("xb")
        try:
            with stream, tarfile.open(fileobj=stream, mode="w:gz") as handle:
                handle.add(out, arcname=out.name)
        except BaseException:
            archive.unlink(missing_ok=True)
            raise
        return archive
    return out


def _bundle_path(directory: Path, name: str) -> Path:
    relative = Path(name)
    if relative.anchor or ".." in relative.parts:
        raise ValueError(f"{name} points outside the bundle")
    try:
        path = (directory / relative).resolve()
    except RuntimeError as error:
        raise ValueError(f"cannot resolve bundle path {name}: {error}") from error
    if not path.is_relative_to(directory):
        raise ValueError(f"{name} points outside the bundle")
    return path


def verify_bundle(directory: str | os.PathLike, *, heads=None, pin_key=None, tsa_ca: list | None = None,
                  signers: dict[str, SignerInfo] | None = None, test_tsa: bool = False) -> TrailReport:
    """Verify an export bundle. Trust comes from the caller, never from the bundle: ``pin_key`` (else the
    bundle's own service keys, with a warning), ``tsa_ca`` (the bundle's ``tsa-ca.pem`` is not used; its
    ``tsa-ca.TEST-ONLY.pem`` only with ``test_tsa``) and ``signers`` (the bundle's ``signers.json`` is not used)."""
    directory = Path(directory).resolve()
    manifest = json.loads(_bundle_path(directory, "MANIFEST.json").read_text())
    problems, warnings = [], []
    for name, digest in manifest["files"].items():
        try:
            path = _bundle_path(directory, name)
        except ValueError as error:
            problems.append(str(error))
            continue
        if not path.is_file():
            problems.append(f"{name} listed in MANIFEST.json is missing")
        elif bytes_hash(path.read_bytes()) != digest:
            problems.append(f"{name} does not match MANIFEST.json")
    if pin_key:
        keys = dict([load_public_key(pin_key)])
    else:
        keys = dict(load_public_key(_bundle_path(directory, f"keys/{p.name}"))
                    for p in sorted(_bundle_path(directory, "keys").glob("*.pub")))
        warnings.append("service keys taken from the bundle itself (pass --pin-key with the key you kept)")
    ca = list(tsa_ca or [])
    if test_tsa:
        test_ca = _bundle_path(directory, "tsa-ca.TEST-ONLY.pem")
        if test_ca.exists():
            ca += load_ca(test_ca)
            warnings.append("anchors checked against the bundle's TEST ONLY time-stamp authority: no evidence of time")
    if not tsa_ca and (directory / "tsa-ca.pem").exists():
        warnings.append("the bundle's tsa-ca.pem is not trusted automatically; pass --tsa-ca with a TSA CA you trust")
    if not signers and (directory / "signers.json").exists():
        warnings.append("the bundle's signers.json is not trusted automatically; pass --signers with a signer "
                        "registry you trust")
    report = verify_trail(_bundle_path(directory, "trail.jsonl"), keys=keys,
                          checkpoints=_bundle_path(directory, "checkpoints.jsonl"), heads=heads, tsa_ca=ca or None,
                          signers=signers or None, log_id=manifest.get("log_id"), pinned=bool(pin_key))
    if manifest.get("head") and report.head != manifest["head"]:
        problems.append("the trail head differs from MANIFEST.json")
    report.warnings = warnings + report.warnings
    if problems:
        report.problems = problems + report.problems
        report.ok = False
    return report


# -- legible views ---------------------------------------------------------------------
def select(records, *, since=None, until=None, actor=None, type=None, action=None, subject=None, session=None):
    out = []
    for record in records:
        moment = str(record.get("time", ""))
        who = record.get("actor") if isinstance(record.get("actor"), dict) else {}
        kind = str(record.get("type", ""))
        if since and moment < since or until and moment > until:
            continue
        if actor and who.get("id") != actor:
            continue
        if type and not (kind == type or kind.startswith(type.rstrip("*")) and type.endswith("*")):
            continue
        if action and record.get("action") != action:
            continue
        if subject and (record.get("subject") if isinstance(record.get("subject"), dict) else {}).get("ref") != subject:
            continue
        if session and ((who.get("agent") if isinstance(who.get("agent"), dict) else {}).get("session") != session):
            continue
        out.append(record)
    return out


COLUMNS = ("seq", "time", "type", "action", "actor", "observed", "subject", "meaning", "reason")


def row(record) -> dict:
    def part(name) -> dict:
        return record.get(name) if isinstance(record.get(name), dict) else {}
    observed = part("observed")
    steps = observed.get("process_chain") if isinstance(observed.get("process_chain"), list) else []
    chain = " ← ".join(str(step) for step in steps[:5])
    via = str(observed.get("via", ""))
    values = {"seq": part("chain").get("seq", ""), "time": record.get("time", ""), "type": record.get("type", ""),
              "action": record.get("action", ""), "actor": part("actor").get("id", ""),
              "observed": f"{via}: {chain}" if chain else via, "subject": part("subject").get("ref", ""),
              "meaning": record.get("meaning", ""), "reason": record.get("reason", "")}
    return {key: str(value) for key, value in values.items()}


def render_markdown(records, *, title: str, summary: str) -> str:
    lines = [f"# {md(title)}", "", f"Verification: **{md(summary)}**", "", f"{len(records)} record(s).", "",
             "| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for record in records:
        values = row(record)
        lines.append("| " + " | ".join(md(values[c]) for c in COLUMNS) + " |")
    return "\n".join(lines) + "\n"


def render_html(records, *, title: str, summary: str) -> str:
    head = "".join(f"<th>{c}</th>" for c in COLUMNS)
    body = "\n".join("<tr>" + "".join(f"<td>{html.escape(row(r)[c])}</td>" for c in COLUMNS) + "</tr>"
                     for r in records)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{ --bg: #fff; --fg: #1d1d1f; --line: #d8d8dc; --muted: #6b6b72; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg: #141416; --fg: #ececf0; --line: #3a3a40; --muted: #a0a0a8; }} }}
body {{ background: var(--bg); color: var(--fg); font: 14px/1.45 system-ui, sans-serif; margin: 16px; }}
table {{ border-collapse: collapse; width: 100%; }} th, td {{ border-bottom: 1px solid var(--line);
padding: 4px 6px; text-align: left; vertical-align: top; }} th {{ color: var(--muted); }}
.wrap {{ overflow-x: auto; }}
</style></head><body>
<h1>{html.escape(title)}</h1><p>Verification: <strong>{html.escape(summary)}</strong></p>
<p>{len(records)} record(s).</p>
<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>
{body}
</tbody></table></div></body></html>
"""
