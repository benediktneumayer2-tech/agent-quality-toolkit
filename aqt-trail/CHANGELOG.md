# Changelog

## 0.5.1 — 2026-12-22

- Version bump only, to match the other AQT packages.

## 0.5.0 — 2026-12-17

- The bundled pi extension records tool attempts and outcomes, keeps parent call IDs, and marks commands entered by the person. Calls that name AQT's protected paths are refused and recorded.
- pi tool records now keep fractional durations. A tool refusal still takes effect if its report cannot be saved, and AQT names the channel that failed.
- Journal entries, hook excerpts and exports mask more command-line secrets, including quoted credentials, whole assignment values, `curl --user=` credentials in shell text, and password values that start with a dash.
- Signing a trail review refuses token-like secrets in the review text.
- Setup preserves an existing log's identity and files. The writer checks its key pair while holding the trail lock. Socket clients can spool without access to the private key.
- `checkpoint`, `head`, `head --export` and `drain` can work on a populated local trail with the writer offline. When a running writer serves a different trail, `head` and `status` report the mismatch, and `checkpoint` and `drain` stop.
- Live and queued records stay with their intended trail. A different writer leaves the backlog in place. Temporary write failures keep each original record and ID for retry, and replies from a 0.4.0 writer that give only counts keep the batch for later delivery.
- A manual drain can finish when the automatic drain falls due. Refused and unreadable lines are saved privately with their line numbers and reasons. Status shows waiting, unreadable and refused counts separately, with the paths to saved originals.
- Status shows held-back spools and their paths even after a socket change or when trail metadata is missing. A held queue being filed shows an unknown count. Status still waits for the active queue's lock. Backup copies are ignored.
- `aqt-trail drain --adopt PATH` delivers one confirmed held spool to the selected trail and is safe to repeat. Use `--former-address unix:PATH` for a spool tied to a previous socket. Exit 1 signals refused or unreadable lines, and status lists the saved originals under `refused_archives`.
- Exports preserve dotted names and leave existing archives in place. Folder and archive exports fail without leaving a bundle if the log is missing or the trail copy is incomplete. Bundle verification reads files only from within the bundle.

## 0.4.0 — 2026-12-04

- `[review].require_independent_reviewer` defaults to `false`. A person can sign a review of a period in which they acted. Set it to `true` if your review needs a different person.
- The app can start and supervise the recorder. The recorder reads saved time-stamp settings on each request, so changes take effect without restarting it.

## 0.3.1 — 2026-12-01

- Version bump only, to match the other AQT packages.

## 0.3.0 — 2026-11-14

- Packaging: released at 0.3.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.3,<0.4`.
- Windows: Ctrl+C and Ctrl+Break stop the writer with its `service.stop` record (ending the process from outside,
  as the Task Scheduler's "End" does, leaves none).
- Windows: `observed.processes[].start_time` is in microseconds since 1970, as on macOS.
- Windows: the log, lock, spool, checkpoint and TSA key files are opened in binary mode (LF, not CRLF); the IANA
  time zones of the review come from `tzdata` there.
- Runs on Windows: the writer serves its named pipe (`PipeTrailServer`; `TrailServer` is the transport of the
  system); `observed.sid` is the client's SID, with no `uid` or `gid`; `via` stays `socket`. Windows does not re-parent
  orphans, so a chain ends at the first parent that has exited (`chain_status` `partial`). Without a console
  (the logon task) `serve` writes its messages to `writer.log` in the trail folder. `append` reads UTF-8.
- Runs on macOS: the writer reads the peer with `LOCAL_PEERPID`/`LOCAL_PEERCRED` and walks the process chain with
  `sysctl` (through `aqt_evidence.platform`); `start_time` is then in microseconds since 1970, and the pidfd check
  (`SO_PEERPIDFD`) exists only on Linux. Locks, the import's no-follow open and the folders come from the same
  module. Linux behaviour and the `observed` fields are unchanged.

## 0.2.0 — 2026-11-13

- Packaging: released at 0.2.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.2,<0.3`; the licence is an SPDX expression with the licence files in the package (PEP 639).
- Message codes (`aqt_evidence.Text`, English unchanged) on the verification summary, break reasons, problems and
  warnings (`trail.verify.*`), detached-signature details (`trail.signature.*`, `trail.review_check.*`), ALCOA++
  details (`trail.alcoa.*`), `observed.chain_detail` (`trail.observe.*`), review findings (`trail.finding.*`),
  review refusals and errors (`trail.refused.*`, `trail.review.*`). A worksheet adds `finding_codes`
  (`{finding id: {code, args}}`) beside `findings`; it is not part of `worksheet_digest` or of the signed review.
- Security (round 3, with aqt-signoff): registry keys count only as aqt-signoff's counter-signed enrolment
  rules count them (a self-signed enrolment record of a new key waits for an approval by an enrolled signer);
  `check_enrolment` uses them unchanged. Reviewer independence (`scope_actors`) no longer counts a signer's
  records about their own key (enrolment, rotation, revocation) as activity; approving someone else's enrolment
  counts. `verify` still accepts reviews signed with the earlier actor list (`scope_actors(..., legacy=True)`).
- Fix: `verify` reported every signed `signoff.key.revoked` record (and now every enrolment request, which the
  writer stamps just after it is signed) as a signature problem; a key's own enrolment request and revocation are
  judged by their signature only (`verify.own_key_statement`).

- Security (writer): `observed.chain_status` (`complete` | `partial` | `unavailable`, with `chain_detail`) says how
  far the observed process chain goes; `partial` for an ancestor that exited, a reused parent pid or a process
  reparented to init or the systemd user manager (its session leader is not an ancestor), `unavailable` when the
  sender exited (`SO_PEERPIDFD`) or could not be read. `chain_complete` and `process_chain` stay as they were.
- Security (writer): client records in the writer's name (`service:aqt-trail`), of the types `trail.anchor` and
  `trail.gap`, or with the actions `service.start`, `service.stop`, `clock.jump` and `log.repaired` are refused;
  client `trail.review` and `trail.refused` records must have their payload shape (a malformed review could break
  `verify` for good).
- Security (writer): records sent through the `drain` op keep the observation of the sending client
  (`observed.drained_by`); a drain stores each record id once (same content: already stored; other content:
  `duplicate_id`), also within one batch.
- Security (writer): the `checkpoint` op uses only the configured TSA (or the TEST ONLY `test:` authority in the
  writer's state); other client-supplied URLs and `test:<dir>` are refused (`unauthorized`).
- Security (writer): `trail.lock` is created and kept 0600. Short writes are completed; a failed write or fsync is
  cut back to the last acknowledged record, and if that fails too the writer answers `unavailable` until restarted.
- Security (importers): excerpt masking covers prefixed names (`DB_PASSWORD=`, `GITHUB_TOKEN=`,
  `AWS_SECRET_ACCESS_KEY=`), quoted and JSON values, `--password value`, `Authorization:` headers and bearer tokens,
  URL and `curl -u` passwords, PEM private keys and more token formats; long inputs are masked in a bounded window.
- Security (setup): `setup-system-user.sh` refuses an installation that is not root's alone (console script,
  interpreter, virtual environment, standard library, site-packages, `aqt_trail`/`aqt_evidence` and the folders
  above them); `--check` runs only these checks.

Security review fixes, verification side:

- `review sign` (and `build_review`) recomputes the worksheet's scope, actors and findings from the trail and
  refuses an edited worksheet (`worksheet_mismatch`) or a broken trail (`trail_broken`); it never reads the
  `trail` path written in the worksheet. Queries now see the trail up to the end of the scope, so a worksheet is
  reproducible. `worksheet_digest` / `expected_sha256` let a UI bind the worksheet it showed (`worksheet_changed`).
  With a signer registry the reviewer must be registered (`unknown_signer`); a key registered to someone else is
  refused (`key_mismatch`). New review data fields `profile_queries` and `worksheet_sha256`.
- `verify` binds detached signatures to the signer registry (key owner, enrolment and revocation at `signed_at`,
  record type, meaning) and reports a `trail.review` that is unsigned, mis-bound, not about its own content, with
  a wrong head or actors, or signed by an actor of its scope. Malformed anchor and review payloads are problems,
  never crashes. Lines must be canonical AQT JSON (no duplicate keys). Warnings state which records no external
  head or CA-verified anchor covers, how many follow the newest checkpoint, and a missing checkpoints file.
- Only RFC 3161 anchors the writer wrote count (verify, `unanchored_head`, ALCOA `enduring`, `status`).
- `verify --bundle` no longer trusts the bundle's TSA CA, TEST ONLY CA (only with `--test-tsa`) or `signers.json`;
  `--tsa-ca`, `--test-tsa` and the new `--signers` apply to bundles.
- RFC 3161: issuers on the TSA's path must be CA certificates (`cA`, `keyCertSign`, path length); the TSA
  certificate needs `timeStamping` as its only, critical EKU; the `signingCertificate` attribute must name it.
- ALCOA++: `original` and `complete` fail on verification problems (truncation, rewrite, bad anchors); filtering
  with `--since/--until` no longer fails them; `alcoa` takes the trust options of `verify`. `attributable` warns on
  human claims whose process chain was incomplete (`observed.chain_status`).
- `list`, the Markdown report, the worksheet and the ALCOA table escape control characters and markup that clients
  wrote. `review run --out DIR`, and a fallback folder when the state is not writable (separate-user mode).
  `review list` shows each review's signature state.

Security review fixes, round 2:

- Registry keys count only when their `signoff.key.enrolled` record in the trail backs them, judged with
  aqt-signoff's rules (`check_enrolment`, `load_registry(records=...)`; aqt-trail still does not depend on
  aqt-signoff). `verify` reports a review signed with a key that is only in `signers.json` (and warns for other
  signatures), `review sign` refuses it (`unenrolled_key`), and revocation records apply even when the file says
  active. Without aqt-signoff the keys are left unchecked and `verify` warns that they rest on `signers.json`
  alone (ALCOA++ `accurate` warns). A registry key id that does not belong to its public key is unusable.
- TEST ONLY anchors (any client may ask the writer for one) count only in test mode: `--test-tsa` on `verify`,
  `alcoa`, `status` and `review run`, or `[anchor] test_tsa = true`. Otherwise they are a `verify` warning, never a
  problem (a configured real `tsa_ca` no longer turns them into a permanent failure), and `unanchored_head`,
  ALCOA++ `enduring`, `status` and `anchored_seq(record)` ignore them. An exported-head note no longer turns
  `enduring` from fail into warn; head copies matched with `verify --heads` do.
- A review profile's parameters are shown on the worksheet and before signing, those that differ from the built-in
  defaults flagged, and signed (`profile_params`, `profile_differs`; `verify` checks them against
  `profile_sha256`). A profile file named `default` may not change parameters.
- A signed `trail.review` copied into a later record counts once: `verify` reports the copy, `review list` shows
  it `invalid`, `status` shows the last valid review (`verify.review_statuses`).
- A human claim pushed through the `drain` op is judged by `observed.drained_by`: an agent harness is an
  `attribution_mismatch` (major, ALCOA++ `attributable` fails), an incomplete chain an unconfirmed one; the gap
  finding names the drainer instead of saying nothing was observed.

- Fix: Claude Code hook fields `source` (SessionStart) and `reason` (SessionEnd) are stored as
  `session_source` and `end_reason`; they overwrote `data.source` and broke payload conformance.
- Tests remove their temporary HOME at the end of the run.
- Fix: the signer registry and key directory honour `AQT_SIGNERS` and `AQT_KEYS_DIR`, as in aqt-signoff and
  aqt-quarantine (review signing, `verify`, `export`).
- Fix: the separate-user unit (now `examples/aqt-trail-system.service`) runs with `Group=aqt-trail-clients`,
  so clients can reach `/run/aqt-trail/trail.sock` and read the log; `setup-system-user.sh` refuses an
  `aqt-trail` installed in a home folder (`ProtectHome=true`), and `docs/separate-user.md` states the requirement.
- New `examples/aqt-trail.service`: a systemd user unit for user mode.

## 0.1.0 — 2026-10-21

First MVP.

- Writer service `aqt-trail serve` on a Unix socket: writer time, observed attribution
  (`SO_PEERCRED` + `/proc` process chain), hash chain, Ed25519 service signature, fsync,
  single-writer lock, idempotent appends by id, refusals recorded as `trail.refused`,
  `service.start`/`stop`, `clock.jump` and `log.repaired` events.
- Spool and gap markers: the shared spool (`$XDG_STATE_HOME/aqt/spool/spool.jsonl`) is drained
  at start, periodically and by `aqt-trail drain`, after one `trail.gap` record.
- Checkpoints, exported heads and RFC 3161 anchors (own DER code, verified against `openssl ts`),
  with a TEST ONLY local authority for offline use.
- `verify` (chain, signatures, pinned key, checkpoints, external heads, TSA tokens, detached
  signatures), `export` bundles with manifest, Markdown/HTML `report`, `list`/`show`.
- Importers: Claude Code hooks and transcripts, Codex rollout JSONL, pi v3 sessions; hashes and
  masked excerpts only; idempotent.
- `alcoa` report citing `alcoa:*` catalogue IDs.
- Audit-trail review: ten risk queries, worksheet, signed `trail.review` with enforced reviewer
  independence, agent-session refusal and shared signer registry support.
- Separate-user setup script and systemd unit (not run by tests).
