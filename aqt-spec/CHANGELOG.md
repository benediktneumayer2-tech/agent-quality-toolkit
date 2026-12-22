# Changelog

## 0.5.1 — 2026-12-22

- **Security.** New module `aqt_evidence.gitsafe`: `GitReader` runs Git commands that only read a project without starting a program named in the project's own Git configuration. Git gets a private copy of the harmless settings, so a configuration changed while a command runs has no effect on it either. Programs in the user's or system configuration still work (Git LFS, for example). Needs Git 2.31 or newer.

## 0.5.0 — 2026-12-17

- `new_record()` writes Claude Code OAuth tokens (`sk-ant-oat01-…`, `sk-ant-ort01-…`) in any field as `[hidden]`, so no record holds one even when an agent prints its token (`hide_secrets()`, `SECRET_TOKEN`).
- Signoff, trail review and quarantine decisions reject token-like text before signing it. Records without a bound signature are masked on a copy.
- When session recovery finds the end record already written in the JSONL journal, it reuses that record.
- Evidence sent to the writer stays with the intended trail. A temporary writer error keeps the original record and ID in the spool. Evidence with no known trail stays available for review.

## 0.4.0 — 2026-12-04

- The shared Seatbelt profile builder supports the minimal profile used by observed macOS sessions.

## 0.3.1 — 2026-12-01

- Version bump only, to match the other AQT packages.

## 0.3.0 — 2026-11-14

- Packaging: released at 0.3.0, the version of every AQT package.
- `seatbelt.ancestors()` ends at any root: on Windows (where tests build profiles) it waited for `/` and never ended.
- `platform.change_time_ns()`: `st_ctime_ns` on POSIX, the last write time on Windows (where `st_ctime` is the
  creation time).
- `observed.sid` (optional, additive; the record format stays 0.1): on Windows the writer records the peer's user
  SID there and leaves out `uid` and `gid`, which Windows does not have. Records written on Linux and macOS are
  unchanged. Two vectors (89, was 87): a valid Windows `observed`, and a `sid` that is not a SID.
- Windows: process start times are microseconds since 1970, as on macOS (Windows' 100 ns since 1601 would exceed
  the integers of canonical JSON).
- `platform.open_fd()` (`os.open` in binary mode), `platform.fchmod()` and `platform.environ_bytes()`: on Windows
  a descriptor from `os.open` is in text mode (CRLF for LF, reads stop at Ctrl-Z), and `os.fchmod` and
  `os.environb` do not exist. The packages use them for their record, spool, key and lock files.
- Windows: the aqt-trail writer is reached over a named pipe (`aqt_evidence.pipes`, `\\.\pipe\aqt-trail-<hash>`
  per user and trail, `platform.trail_socket()`): only the user's SID may open it, remote clients are refused, a
  client sends nothing to a pipe owned by someone else, and the writer learns the client's pid and SID
  (`platform.peer_credentials`). `writer_request()` is the one client for sockets and pipes.
- Windows: process names drop `.exe` (`claude.exe` is the agent marker `claude`), a chain ends where a parent's pid
  was reused, and `NUL` is no longer taken for a terminal (`platform.is_terminal`), so the human check refuses
  `< NUL` as it refuses `/dev/null`. The vector index and the generators write `/` and LF on every system.
- `aqt_evidence.seatbelt`: the shared parts of the macOS Seatbelt profiles (`sandbox-exec`) of aqt-sensei and aqt-egress: closed by default, the system services and devices a command-line program needs, path rules that cannot be bypassed by renaming a folder above them.
- `aqt_command()`: the name of the toolkit's command for the commands that messages to agents name: `aqt-toolkit` when the process was started under that name, else `aqt`.
- `aqt_evidence.platform`: one module for what differs between Linux, macOS and Windows (folders, file locks,
  no-follow opens, private modes, user and socket-peer identity, process information). Linux behaviour and
  folders are unchanged; on macOS the folders are `~/Library/Application Support/AQT/config` and `…/state`,
  sockets go to the per-user cache folder, and the agent check reads the process ancestry with `sysctl`
  instead of `/proc` (it found none on macOS before). The `XDG_*` variables win on every system.
- `AQT_EVIDENCE` separates paths with `os.pathsep` (a colon as before; a semicolon on Windows).
- Without Unix sockets (Windows) `SocketSink` reports the writer as unavailable instead of failing with an
  `AttributeError`, so discovery falls back to the evidence file. Record and key files are opened in binary mode,
  so Windows writes LF, not CRLF.

## 0.2.0 — 2026-11-13

### Packaging
- Released at 0.2.0, the version of every AQT package; the licence is an SPDX expression with the licence files in the package (PEP 639): `Apache-2.0 AND CC-BY-4.0`, both texts included.

### Added
- Record types for aqt-egress (additive, spec §11): `egress.session` (`started`, `ended`), `egress.request`
  (`observed`; required `session`, `destination` `{host, port}`, `mode`, `decision`), `egress.lookup`,
  `egress.pruned` and `egress.refused`, with payload schemas.
- `egress.request` gets the action `opened` (written when the upstream connection opens, before data flows) and
  `destination.host_header` (what the client claimed, when it differs from where the proxy connected).
- §3.5 clarified (additive): masked excerpts of what an agent sent to a non-LLM destination are evidence of
  outbound data, not stored prompts; LLM API requests are recorded by structure only.
- Message codes (`aqt_evidence.messages`): `Text(code, template, **args)` is a `str` that is exactly the English
  sentence (printed, in JSON or in a record) and carries `.code` and `.args`; `text_join(sep, parts)` keeps the
  parts (code `aqt.join`); `coded(value)` gives `{code, args}` as plain JSON for a `Text` or an exception whose
  message is one. Chain break reasons, `ChainResult.summary()` and the human-check refusals carry codes
  (`evidence.chain.*`, `evidence.human.*`); their English is unchanged.
- Sink discovery (spec §10.1): without `AQT_SINK`, `open_sink()` finds the aqt-trail writer socket at its
  default place (`[writer] socket` in `trail.toml`, `$XDG_RUNTIME_DIR/aqt/trail.sock`). An initialised trail
  whose writer is down gets the records through the spool; the fallback file is used only when no trail is
  found. `resolve_sink()` reports the route (`kind`, `target`, `source`, `writer`, `warning`).
- Tamper corpus in the vectors (87 vectors, was 57): wrong member types, `null` members, trailing newlines,
  non-ASCII digits, impossible dates; stripped, moved, re-signed and `null` signatures, duplicated and unchained
  records, signatures required without a key; checkpoints of the wrong shape; and the new vector kind `log`
  (a stored JSON-lines log, parsed strictly before the chain is verified).
- `read_jsonl(path, strict=True)` and `parse_canonical_line(line)` for log verifiers; `RecordLineError`
  (a `SinkError` with `path`, `line`, `reason`) for unreadable lines; `checkpoint_problems(cp)`.
- `iter_evidence(paths, conflicts=list)` collects id conflicts between files.
- `ConformanceResult.anchored_seq` and `.unanchored`: how far the newest checkpoint reaches at L3, and how many
  records follow it (also in the summary line).
- Property tests with Hypothesis (in the `[test]` extra) for canonical JSON, record hashing, chain and
  signature verification. CI audits the third-party dependencies of all packages with pip-audit.

### Changed
- `SocketSink` prints one warning per process on stderr when it spools.
- `evidence_sources()` also reads the spool, and finds the trail log under `AQT_TRAIL_STATE` or `[trail] state`.
  It lists the trail log first.

### Security
- A side file could shadow the trail: `iter_evidence` kept the first copy of an id and read the agent-writable
  sink file before the trail log, so a same-id line there hid or replaced a chained, writer-signed record for
  every consumer. Trail logs (`trail.jsonl`) are now read first whatever the order of `paths`; a later copy
  with other content is not used and is reported (`conflicts`, else one stderr warning).
- `aqt-evidence verify` parsed leniently, so a line with a duplicate key (one copy for Python, another for
  first-wins readers) still verified. It now reads every line strictly and requires the canonical form;
  `validate` parses strictly, and `conform` reads checkpoint files strictly.
- `--require-signature` without `--key` checked nothing and reported an unsigned chain intact. The CLI now
  refuses it (usage error); `verify_chain(require_signature=True)` without keys fails.
- `validate_record` did not check member types, so L1 conformance (up to L3) accepted envelopes that the
  envelope schema rejects (e.g. a list as `actor.id`, `tz` 5, `before` a string, `null` members), and
  `sig: null` crashed `verify_chain`. It now applies the schema's types and rejects `null` for optional
  members; L1 also applies the envelope schema when `jsonschema` is installed. No 0.1 tool writes such records.
- Patterns used `re.match` with `$` and `\d`: a trailing newline and non-ASCII digits were accepted. They now
  match the whole string with ASCII digits, `time` must be a real date, and the `time`/`date` schema patterns
  use `[0-9]`.
- `verify_checkpoint` checked only the signature: a signed record reshaped as a checkpoint verified, and a
  `sig` list raised. It now requires the checkpoint shape and returns `False` otherwise.
- Passphrase-protected keys used `BestAvailableEncryption`, i.e. PKCS#8 with PBKDF2-HMAC-SHA256 at 2048
  iterations: offline guessing of a stolen key file was cheap. `generate_key(path, passphrase=...)` now writes
  the AQT key format (version 1): the Ed25519 seed under AES-256-GCM with a key from scrypt (N=2^17, r=8, p=1,
  128 MiB per guess), parameters authenticated. Earlier PKCS#8 keys still load; `upgrade_key(path, passphrase)`
  re-encrypts one in place (aqt-signoff does it at the next unlock). `key_file_format(path)` tells the formats
  apart. Keys without a passphrase stay unencrypted PKCS#8. A key directory that `generate_key` creates gets 0700.
- `verify_statement` accepted any signed object: a record signature presented as a statement (same key, same
  bytes) verified. It now requires a statement (`aqt_signature` "0.1", `signer` and `subject` objects,
  `statement.key` equal to the block's `key`). `verify_record_signatures` returns `[(None, False)]` for a
  malformed `sig` (e.g. `null`) instead of raising.
- Deeply nested JSON raised `RecursionError` in the parser and the CLIs; it is now a `CanonicalError`
  (a parse problem).
- Spec and README: checkpoints reveal truncation only down to their `seq` (§1, §7, §9); verifiers parse
  strictly wherever they read a log (§4); requiring signatures without a key fails (§6.4); checkpoint shape
  (§8); readers must not let side files shadow trail records (§10.5); no `null` members, whole-string patterns
  (§3).

### Fixed
- Registry aligned with what the 0.1 tools write: actions `signoff.action.prepared` `revise`,
  `signoff.invalidation` `content-changed`/`withdraw`, `sensei.budget` `set`, `validate.report` `issued`,
  `validate.qualification` `approve`/`reject`, `validate.requalification` `triggered`; meanings
  `quarantine.source.trusted` `rejected` (revocation) and `capa.action` `authored` (implementation).
- Payload schemas: `quarantine.source.trusted` `expires` is a calendar date (`common#/$defs/date`);
  `quarantine.delivered` accepts the modes `command` and `failed`, a null `session`, and lists `kind` and
  `decision`; a quarantine `source` may have a null `ref` or `domain`. Real aqt-quarantine records now pass
  `aqt-evidence conform` with payload checks.
- A test keeps the spec's registry table in step with `registry.json` (actions and meanings).
- Catalogues: Annex 22 draft items `annex22-2025d:3` (intended use), `:4` (acceptance criteria) and `:7` (test
  execution) added, checked against the July 2025 consultation draft (121 items). The undocumented `r3`
  cross-reference field was removed. A new test fails when any package cites a catalogue ID that does not exist.

## 0.1.0 — 2026-10-21

First version of the Agent Quality Toolkit evidence model.

### Added
- Specification `spec/evidence-records-0.1.md`: envelope, canonical JSON, record and content hashes, record signatures and detached signed statements, chain, checkpoints, conformance levels L1–L3, sink and trail socket protocol (spool, idempotent appends, error codes), record-type registry, shared files, catalogue IDs, security considerations.
- JSON Schemas (draft 2020-12) for the envelope, `observed`, signed statements, checkpoints, the thresholds file, the signer registry and the `data` payload of all 46 registered record types; `schemas/registry.json`.
- 57 conformance test vectors in six categories with the RFC 8032 test keys.
- GxP catalogues (11 catalogues, 118 items) with `features.yaml` and the generated `crosswalk.md`.
- Library: `parse_record`/`parse_json` (strict parsing), `SocketSink` spooling (`spool`, `spool_path`, `last_spooled`, `spool_file`, `SinkUnavailable`, `ERROR_CODES`), `sign_statement`/`verify_statement`, `signer_from_seed`/`public_key_from_raw`, `conformance`, modules `schemas`, `catalogues` and `vectors`.
- CLI: `aqt-evidence conform` and `aqt-evidence vectors`.
- Core: records, canonical JSON, Ed25519 keys and signatures, chains, checkpoints, JSONL and socket sinks, `record_content_hash`, `iter_evidence`, agent-context check; CLI `validate`, `hash`, `verify`, `keygen`.

### Changed
- `SocketSink` now spools by default when the socket is unreachable (spec §10.4); pass `spool=False` for the earlier hard failure.

### Fixed
- GxP catalogues checked against the source texts on 2026-10-22 (eCFR, EudraLex, the July 2025 consultation drafts, OJ texts, ICH): corrected paraphrases and clause ranges (among others Chapter 4 draft 4.70 and 4.77, Annex 11 draft 3.1, 6.1 and 13.9, Annex 22 draft 8 and 9, Annex 11 (2011) 4.1 and 4.7), updated every `source` block, and added `verified` per item (`note` required when false). The ALCOA++ report in aqt-trail now cites only catalogue IDs that exist.
- A lone surrogate in a string now gives a validation problem (`CanonicalError`) instead of an uncaught `UnicodeEncodeError`.
