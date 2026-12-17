# aqt-trail

**A tamper-evident audit trail for AI coding agents, with an ALCOA++ report and an independent audit-trail review.**
Part of the Agent Quality Toolkit (AQT).

> Agent Quality Toolkit supports quality-management practices. You are responsible for validating your own system for its intended use and meeting applicable GMP, GDP, 21 CFR Part 11 and EU Annex 11 requirements.

## The problem

Agent logs are usually files the agent itself can edit, or "signed" logs where the agent process signs its own
entries. Neither shows who really acted (a claimed actor is just a string), neither marks what is missing, and none
supports what a GMP quality manager cares about most: a documented, risk-based, independent **review** of the trail
(EU GMP Annex 11, 2025 draft §12.5, explicitly encourages tools for this).

aqt-trail applies audit-trail practice to agent work on a developer machine:

- **One writer, not the actors.** Tools, hooks and scripts send records to a small writer service over a Unix
  socket. The writer sets the time, the sequence and the **observed** attribution: the socket peer's pid, uid and
  gid from the kernel (`SO_PEERCRED`) and its process chain from `/proc`, for example
  `python3 ← bash ← claude`. A record that *claims* a human but was sent from inside an agent is kept and flagged.
- **Tamper-evident.** Records are hash-chained and signed by the writer. Editing, inserting, deleting or reordering
  anything breaks verification from that record on — unless whoever edits can also read the service key (user
  mode). Keep a head copy or trusted time stamp independently to check the history it covers for a later rewrite.
- **Anchored outside the writer's reach.** Signed head copies (`head --export`) and RFC 3161 time stamps over the
  head make truncation and full rewrites detectable.
- **Queued records.** Clients can spool while the writer is down. When the intended writer accepts those records,
  it writes a `trail.gap` marker and marks them as *not observed*. Queues for an unknown or different trail
  stay available for [manual recovery](../docs/manual.md#recover-held-back-records). Writer starts and stops,
  clock jumps and refused attempts are records too.
- **Importers** for Claude Code hooks and session files, Codex rollouts and pi sessions — hashes and short masked
  excerpts, never full texts; re-importing never duplicates.
- **ALCOA++ report** and an **audit-trail review** whose signer is enforced to be independent of the reviewed work.

## 60-second quick start

```sh
uv venv .venv && uv pip install --python .venv/bin/python -e ../aqt-spec -e .   # Python 3.11+, Linux
source .venv/bin/activate

aqt-trail init                                   # state dir + service key
aqt-trail serve &                                # the writer (Unix socket, 0600); as a service: examples/aqt-trail.service
export AQT_SINK=unix:$XDG_RUNTIME_DIR/aqt/trail.sock   # other AQT tools now write here

aqt-trail event --action release.decided --actor human:alice --reason "plan approved in review"
aqt-trail import claude-code tests/fixtures/claude-session.jsonl   # synthetic example
aqt-trail checkpoint --anchor --tsa test:        # TEST ONLY time-stamp authority, offline
aqt-trail head --export >> /media/usb/trail-heads.jsonl   # head copies out of the agent's reach

aqt-trail verify --test-tsa --heads /media/usb/trail-heads.jsonl   # --test-tsa: TEST ONLY anchors count (demo)
aqt-trail alcoa --test-tsa                       # fails 'attributable' if an agent claimed to be alice
aqt-trail review run --test-tsa                  # writes a worksheet with findings
aqt-trail review sign <worksheet.json> --reviewer human:dora \
    --disposition all=ok --reason "weekly audit-trail review"   # dora enrolled with aqt-signoff init
aqt-trail export --out trail-bundle              # copy with checksums; verify it with your own trust anchors
```

Run it in this folder of a clone of the repository ([manual 1.2](../docs/manual.md#12-get-the-code)); the packages are not on PyPI yet. Or install the whole toolkit ([manual 1.3](../docs/manual.md#13-install-everything-recommended)); it adds the `aqt` command: `aqt trail …` runs this tool, and `aqt setup` sets the trail up step by step.

For Claude Code, merge [`examples/claude-code-hooks.json`](examples/claude-code-hooks.json) into your settings:
every prompt, tool call, tool result, stop and session start/end becomes a `trail.import` record. The hook never
blocks the agent (it always exits 0 and spools when the writer is down).

## How it works

```mermaid
flowchart LR
    subgraph Clients["Clients (you, your agents, AQT tools)"]
        T["AQT tools<br/>AQT_SINK=unix:…"]
        H["Claude Code hook"]
        I["aqt-trail import"]
    end
    SP[("shared spool")]
    subgraph Writer["aqt-trail serve"]
        S["Unix socket<br/>SO_PEERCRED"] --> W["validate → restamp → observe →<br/>chain → sign → fsync"]
    end
    L[("trail.jsonl<br/>checkpoints.jsonl")]
    TSA["RFC 3161 TSA"]
    X["head copies elsewhere"]
    T & H & I --> S
    T & H -. writer down .-> SP -. trail.gap .-> W
    W --> L
    W -- head hash --> TSA -- token --> W
    L -- head --export --> X
    L --> V["verify · alcoa · review · export"]
    X --> V
```

- **Records** follow the AQT evidence envelope (aqt-spec 0.1). Clients never send `sig`, `chain` or `observed`;
  the writer refuses such records (`invalid_record`) and records the attempt as `trail.refused`. The client's time
  moves to `observed.client_time`; `time` is the writer's. Appends are idempotent by record id.
- **Human signatures** (for example a signed review) travel as a detached statement in `data.signature`, so they
  survive chaining and re-signing.
- **Verification** recomputes every hash, checks the service signatures, checkpoints, external heads, RFC 3161
  tokens (imprint = the 32-byte head hash; signature, `timeStamping` usage and a chain of CA certificates to your
  TSA CA) and detached signatures against the shared signer registry (the key must belong to the named signer, be
  backed by the enrolment records in the trail (its own enrolment request, and the first signer or an approval by
  another enrolled signer) and be valid at signing time; a `trail.review` must be signed by its reviewer, who did
  not act in its scope, and counts once). A signer's own enrolment, key rotation or revocation is not activity for
  that rule; approving someone else's enrolment is. The enrolment check uses aqt-signoff's
  rules when aqt-signoff is installed; without it `verify` warns that the keys rest on `signers.json` alone. A token
  can also be checked independently with
  `openssl ts -verify -digest <head hex> -in token.der -token_in -CAfile tsa-ca.pem`.
- **What "intact" covers.** Every line is canonical and chained and signed by the service key you trust. Records
  after the newest head copy you keep elsewhere, or after the newest RFC 3161 anchor verified to your CA, are not
  protected against someone who can read the service key (user mode); `verify` says which seq range that is, and
  how many records follow the newest checkpoint (dropping those would go unnoticed). Only RFC 3161 anchors the
  writer itself wrote count, and anchors from the TEST ONLY authority only in test mode (`--test-tsa` or
  `[anchor] test_tsa = true` for the local trail). Any client may ask the writer for one. With `verify --bundle`,
  pass an independently stored service key and TSA CA with `--pin-key` and `--tsa-ca`. Without a pin, the
  verifier uses bundled service keys and warns. It uses your local signer registry unless you pass `--signers`.
  The bundled ordinary CA and signer registry are reference copies. The bundled TEST ONLY CA requires `--test-tsa`.

Details: [docs/usage.md](docs/usage.md) (commands, records, configuration),
[docs/review.md](docs/review.md) (risk queries and signing), [docs/separate-user.md](docs/separate-user.md).

## QM mapping

Designed along these concepts (clause numbers of the July 2025 drafts may change); "supports", never "meets".

| Feature | Concept and clause | What you still must do |
|---|---|---|
| Separate writer, observed peer attribution, writer time | Annex 11 (2025 draft) §12.1–12.2; 21 CFR 11.10(e); ALCOA++ attributable, contemporaneous | route your tools and hooks to the writer |
| Reason required on human decisions; refused attempts recorded | Annex 11 (2025 draft) §12.2 | give meaningful reasons |
| Append-only chained, signed log; writer start/stop, config hash and clock events | Annex 11 (2025 draft) §12.3; 21 CFR 11.10(c) | use separate-user mode; keep the admin role apart |
| `list`, `report`, `export` | Annex 11 (2025 draft) §12.4, §12.9; 21 CFR 11.10(b) | keep bundles per your retention rules |
| `review run` / `review sign` with enforced independence | Annex 11 (2025 draft) §12.5–12.8 | define review procedure and frequency; investigate findings |
| Session start/end from hooks | Annex 11 (2025 draft) §11.9 (access log) | — |
| Agent identity per session, model per event | EU GMP Ch. 4 (2025 draft) 4.24–4.25; Annex 22 (draft) §10 | keep the accountable human in the record (aqt-signoff) |
| RFC 3161 anchors with a configurable TSA | Annex 11 (2025 draft) §13.2 trusted services | choose a TSA (qualified if needed) |
| Export bundle with manifest checksums | Annex 11 (2025 draft) §16–17 | store and restore-test archives |
| `alcoa` with catalogue IDs `alcoa:*` | EU GMP Ch. 4 (2025 draft) 4.63 ALCOA++ | act on failures |
| Finding disposition `deviation` | ISO 9001:2015 10.2 | run CAPA (aqt-capa or your own) |

## Threat model and limits

Protection is against **agents**, not against the owner or root.

| Attack | User mode (default) | Separate-user mode | Detected by |
|---|---|---|---|
| Edit, insert, delete, reorder records | possible | prevented | `verify` (broken from seq N); in user mode the service key is readable, so a re-signed edit is detected only by head copies or anchors made after it |
| Truncate / roll back the log | possible | prevented | head copies, checkpoints, anchors |
| Rewrite everything under a new key | possible (key readable) | prevented | `--pin-key`, head copies, anchors |
| Append under a human's name | possible | possible | `attribution_mismatch`, a heuristic on the observed process chain: an agent harness in it fails, a chain that could not be read completely is flagged |
| Edit a review worksheet, or append a review | possible | possible | `review sign` recomputes the worksheet from the trail and shows the profile's parameters (differences from the built-in defaults flagged and signed); `verify` checks a review's signature, reviewer key and scope, and a copied review counts once |
| Add a key to `signers.json` (with a self-signed enrolment record) | possible | possible | with aqt-signoff installed: the enrolment waits for an approval by an enrolled signer, so `review sign` refuses the key and `verify` reports its signatures; without aqt-signoff only a warning that keys were not checked |
| Forge spooled records | possible | possible | marked `via: spool`, flagged in review |
| Not calling the writer at all / disabling hooks | possible | possible | not by the trail alone; session imports help |
| Agent with root or `docker` group | anything | anything | only anchors made before the attack |

Limits: tamper-evident, not tamper-proof. Attribution comes from the system: Linux `SO_PEERCRED` and `/proc`,
macOS `LOCAL_PEERCRED` and `sysctl`, Windows the named pipe's client pid and the SID in that process's token.
On Windows a client whose token the writer cannot read (for example one running as administrator while the
writer is not) is refused as `unauthorized`; and Windows does not re-parent a process whose parent has exited,
so every process chain ends at such a parent and is `partial`: human claims show as unconfirmed in the review
there, which is the true state, not an error. No revocation
check for TSA certificates. The agent check before signing a review is a guard against agents deciding for
themselves, not a security boundary. Native session formats are undocumented and change often; Codex's
SQLite history store is not imported yet. Excerpts can still contain personal data (set `excerpt_chars = 0`).
The default socket lives in `$XDG_RUNTIME_DIR`, so one writer per user session (on Windows a named pipe per user
and trail that only that user can open). The writer refuses to continue
a log that no longer links; run `verify` and decide.

## Licence

Apache-2.0 (see `LICENSE`). Derived in part from the author's private Agent Platform Next (see `NOTICE`).
