# Agent Quality Toolkit technical documentation

This guide describes the Agent Quality Toolkit (AQT) 0.5.0 preview,
released on 17 December 2026 at tag `v0.5.0` (revision `f538b8c`).
Version 0.5.1 (22 December 2026) is a security fix on top of it: commands
that read a project's Git repository go through
[gitsafe.py](../aqt-spec/src/aqt_evidence/gitsafe.py), which starts no program
that the project's own Git configuration names.
The toolkit was previously called GxP LLM toolsuite. It is for developers
taking over the code or integrating it into another workflow. AQT records
AI coding agent activity and gives a person tools to inspect evidence,
review changes, and decide whether to release held content or approve
an action. [Release metadata](../CITATION.cff), [README](../README.md).

Agent Quality Toolkit supports quality-management practices. You are responsible for validating your own system for its intended use and meeting applicable GMP, GDP, 21 CFR Part 11 and EU Annex 11 requirements.
[Scope statement](../aqt-spec/crosswalk.md).

The source of truth for the wire format is the
[Evidence Records 0.1 specification](../aqt-spec/spec/evidence-records-0.1.md).
For installation and operator procedures, see the [README](../README.md)
and [user manual](manual.md).

## Contents

[Project overview](PROJECT_OVERVIEW.md)

1. [Overview and architecture](#1-overview-and-architecture)
2. [The evidence record](#2-the-evidence-record)
3. [Writing and storing evidence](#3-writing-and-storing-evidence)
4. [Identities and keys](#4-identities-and-keys)
5. [Package internals](#5-package-internals)
6. [Project connection, harnesses and observed sessions](#6-project-connection-harnesses-and-observed-sessions)
7. [Data locations](#7-data-locations)
8. [Security model](#8-security-model)
9. [Testing, build and release](#9-testing-build-and-release)
10. [Developing and extending the suite](#10-developing-and-extending-the-suite)

## 1. Overview and architecture

### 1.1 Repository layout

The repository contains eleven Python packages and one Tauri desktop
application. Each Python package has a `pyproject.toml`, a `src/` tree
and a `tests/` directory. The umbrella distribution is
`agent-quality-toolkit` in `aqt-cli/`. The core packages require Python
3.11 or later. The Egress extra requires 3.12 or later and supplies
network recording for observed sessions. The frozen desktop runtime
ships all eleven packages with Python 3.12.
[Umbrella metadata](../aqt-cli/pyproject.toml),
[Egress metadata](../aqt-egress/pyproject.toml),
[desktop core build](../aqt-desktop/core/build.sh).

| Directory and Python import | Entry point | Responsibility and dependencies |
| --- | --- | --- |
| [aqt-spec](../aqt-spec/pyproject.toml), `aqt_evidence` | `aqt-evidence` | Record specification, schemas and catalogues. Reference code for canonical JSON, hashes, signatures, evidence I/O and platform support. Uses `cryptography`. `[schema]` adds `jsonschema`. |
| [aqt-trail](../aqt-trail/pyproject.toml), `aqt_trail` | `aqt-trail` | Writer, verification, imports, checkpoints, review and export. Uses spec and `cryptography`. Can ask Signoff to reconcile enrolments. |
| [aqt-signoff](../aqt-signoff/pyproject.toml), `aqt_signoff` | `aqt-signoff` | Signers, statements over exact content and approved actions. Uses spec and `cryptography`. |
| [aqt-change](../aqt-change/pyproject.toml), `aqt_change` | `aqt-change` | Git-backed plans, check receipts, reviews and gates. Uses spec and `cryptography`. Can use Signoff to check approvals. |
| [aqt-quarantine](../aqt-quarantine/pyproject.toml), `aqt_quarantine` | `aqt-quarantine` | Scores untrusted input, withholds content and records release decisions. Uses spec and `cryptography`. Can use Signoff enrolment checks. `[hf]` adds ONNX Runtime, tokenizers and NumPy. |
| [aqt-sensei](../aqt-sensei/pyproject.toml), `aqt_sensei` | `aqt-sensei` | Bridge between a worker and a confined advisor. Uses spec and external terminal hosts and sandbox tools. |
| [aqt-validate](../aqt-validate/pyproject.toml), `aqt_validate` | `aqt-validate` | Measures detector and reviewer performance under a locked protocol. Uses spec. `[quarantine]` adds detector plug-ins from Quarantine. |
| [aqt-capa](../aqt-capa/pyproject.toml), `aqt_capa` | `aqt-capa` | Tracks deviations, corrective and preventive action (CAPA), and later effectiveness. Uses spec and `cryptography`. Can check approvals through Signoff. |
| [aqt-egress](../aqt-egress/pyproject.toml), `aqt_egress` | `aqt-egress`, `aqt egress` | Starts a command with a network recorder and writes outbound evidence. Uses spec and mitmproxy 12.x. UI Activity reuses its networking code. |
| [aqt-ui](../aqt-ui/pyproject.toml), `aqt_ui` | `aqt-ui`, `aqt-ui core --stdio` | Browser and desktop API, shared frontend, observed-session launchers and recorder supervision. Uses spec, Trail and `tomlkit`. Other tool views load on demand. |
| [aqt-cli](../aqt-cli/pyproject.toml), `aqt_cli` | `aqt`, `aqt-toolkit` | Machine setup, project integration, and command dispatch. Installs all the packages above except optional Egress. |
| [aqt-desktop](../aqt-desktop/src-tauri/Cargo.toml) | Desktop app and bundled `aqt` | Rust/Tauri shell around the UI assets and frozen Python core. |

Package metadata describes install dependencies. Several integrations
work by reading a shared file, looking up an optional module or invoking
a command. For example, the UI setup views import CLI checks lazily,
and Egress imports quarantine settings when resolving which folder to
hide from the box. Trail, Signoff and the umbrella use `tzdata` on
Windows. [Setup views](../aqt-ui/src/aqt_ui/views/setup.py),
[Egress box](../aqt-egress/src/aqt_egress/box.py),
[Trail metadata](../aqt-trail/pyproject.toml),
[Signoff metadata](../aqt-signoff/pyproject.toml).

### 1.2 Data flow

```mermaid
flowchart LR
    H["Harness hooks and importers"] --> P["Evidence producers"]
    A["Observed session launcher"] --> J["Session journal"]
    A -->|"Journal hashes"| P
    P --> S{"Evidence sink"}
    S -->|"Socket or named pipe"| W["Trail writer"]
    S -->|"Writer unavailable"| Q["Spool"]
    Q -->|"Selected trail or explicit adoption"| W
    S -->|"File"| F["Plain JSONL"]
    W --> L["Chained and signed JSONL"]
    L --> V["Verify, review and export"]
    E["External heads and TSA trust"] --> V
    L --> R["Workflow readers"]
    F --> R
    L --> U["Log and Sessions"]
    J --> U
```

The tools create evidence with `aqt_evidence.new_record`. Most send it
through `open_sink`. The trail writer supplies its own time and sender
observation, then chains and signs the record. Spool files keep undelivered
records with the selected trail identity when it is known. A reader can
index JSONL locally, including evidence from another tool. The session
journal is a separate file. Its final digest is referenced by an
`activity.session` record. [Evidence sinks](../aqt-spec/src/aqt_evidence/sink.py),
[writer](../aqt-trail/src/aqt_trail/writer.py),
[session journal](../aqt-ui/src/aqt_ui/activity.py).

The Python UI core is shared by the browser server and desktop sidecar.
Its views call the package logic to read or decide a case. Change owns
its plan ledger, Quarantine owns its case journal, and Signoff and CAPA
own their SQLite indexes. Where a view offers a decision, the backend
checks the version or hash shown in the UI before it applies the
decision where that workflow binds to content. Project registration lives
in `ui.toml`, and the Tauri shell owns desktop preferences and the SSH
machine list. [API routing](../aqt-ui/src/aqt_ui/core.py),
[Change ledger](../aqt-change/src/aqt_change/ledger.py),
[quarantine store](../aqt-quarantine/src/aqt_quarantine/store.py),
[Signoff store](../aqt-signoff/src/aqt_signoff/store.py),
[CAPA store](../aqt-capa/src/aqt_capa/store.py),
[UI settings](../aqt-ui/src/aqt_ui/config.py),
[desktop settings](../aqt-desktop/src-tauri/src/desktop.rs).

## 2. The evidence record

### 2.1 Envelope and canonical JSON

A record is one JSON object. The envelope permits the fields below.
Specific record types define their own `data` payloads. Version `0.1`
in an envelope is the evidence format version. Package versioning
is separate. [Record implementation](../aqt-spec/src/aqt_evidence/record.py),
[envelope schema](../aqt-spec/schemas/envelope.schema.json),
[payload registry](../aqt-spec/schemas/registry.json).

| Fields | Meaning |
| --- | --- |
| `aqt`, `id`, `type`, `time`, `actor`, `action` | Required. `id` is `rec_` followed by 12 hex digits of Unix milliseconds and 16 random hex digits for normal new records. `type` is a lower-case namespaced label such as `change.receipt`. `time` is UTC with a `Z` suffix and up to six fractional digits. |
| `actor`, optional `observed` | Claimed identity and writer-observed sender, respectively. The actor has `kind` and `id`, and can carry role, display name, harness, model, version and session. Kinds are `human`, `agent` and `service`. |
| `tz`, `subject`, `before`, `after` | Local time zone for display, the target of an action and the changed values or hashes. A subject has `kind`, `ref` and optionally `sha256`. |
| `reason`, `meaning`, `links`, `data` | Reason for the action, a defined decision term such as `approved`, references to other records, and a type-specific object. The writer requires a reason for a human record with a meaning. |
| `chain`, `sig` | Sequence and previous hash, then zero or more envelope signatures as applicable. A trail record has its writer's signature. |

Canonical JSON uses UTF-8, sorted ASCII object keys and compact
separators. Non-ASCII text is allowed in string values. Numbers must
be integers within ±(2^53 − 1). The strict parser rejects duplicate
keys, decimal or exponent syntax, unpaired surrogates and invalid UTF-8.
Verification of the log reads the stored JSONL in canonical form.
A general-purpose JCS implementation needs the same input restrictions
to interoperate. Use integer milliseconds, byte counts and parts per
million for evidence quantities. Working files and API replies have
their own formats. [Canonical encoder and parser](../aqt-spec/src/aqt_evidence/canonical.py),
[strict readers](../aqt-spec/src/aqt_evidence/sink.py),
[trail line verification](../aqt-trail/src/aqt_trail/verify.py).

`new_record()` copies its inputs and masks strings matching the Claude
Code OAuth token pattern, including object keys, as `[hidden]`. If a
record with a detached statement would change, it raises
`SecretTextError`. The shared statement signer also checks for that
pattern before signing. These checks cover records built through these
helpers. The writer handles submitted JSON and does its own envelope
and payload checks. [Record construction](../aqt-spec/src/aqt_evidence/record.py),
[statement signing](../aqt-spec/src/aqt_evidence/crypto.py),
[writer checks](../aqt-trail/src/aqt_trail/writer.py).

### 2.2 Hashes, chain and signatures

| Value | Bytes covered | Consumers |
| --- | --- | --- |
| `bytes_hash` | Raw bytes, such as a file | Content binding, stored objects and exports |
| `content_hash` | Canonical JSON of a value | Action specifications, profiles and signed statement identity |
| `record_hash` | Canonical record excluding `sig` | Chain links and checkpoints |
| `record_content_hash` | Canonical record excluding `sig`, `chain`, `observed` and `time` | Signatures over records, retry identity and corroborating a local receipt with the trail |

Hashes have the form `sha256:<hex>`. The writer can restamp and sign a
record while leaving its content hash stable. It assigns `chain.seq`
from zero. The first `chain.prev` is a zero SHA-256 digest and later
entries point to the preceding record hash. Check the sequence and each
link in storage order. An unsigned chain alone leaves changes to its
last record and removal of a tail undetectable.
[Hash definitions](../aqt-spec/src/aqt_evidence/record.py),
[chain functions](../aqt-spec/src/aqt_evidence/chain.py),
[verification vectors](../aqt-spec/vectors/README.md).

- Envelope signatures in `sig` cover the canonical record without the
  signature list. A writer signs one envelope for each accepted trail
  record.
- A detached `data.signature` contains a canonical statement and its
  Ed25519 signature. A statement binds the record type, signer and
  key ID, subject kind and hash, decision meaning, reason and signing
  time. Tool-specific fields can bind further details, such as a case
  ID and content hash or an action expiry. Readers must check that the
  signed subject agrees with the operation they are authorizing.
- A signed checkpoint names a log, sequence, head hash and time.
  It is useful for detecting missing tail records if a trustworthy copy
  survives. The verifier checks the checkpoint signature and the hash
  at its sequence.

[Crypto primitives](../aqt-spec/src/aqt_evidence/crypto.py),
[statement schema](../aqt-spec/schemas/signature.schema.json),
[Signoff binding](../aqt-signoff/src/aqt_signoff/statements.py),
[checkpoint schema](../aqt-spec/schemas/checkpoint.schema.json).

### 2.3 Schema checks and conformance levels

The ordinary writer checks the envelope, its reserved types and fields,
and the shape of client `trail.review` and `trail.refused` payloads.
A log can contain extension records. The
`aqt-evidence conform` command applies the specification's stricter
levels. L1 checks the format and type registration, with schema checks
when the `schema` extra is installed. L2 also checks the chain. L3
requires signatures checked against pinned public keys and at least one
matching signed checkpoint supplied separately. It reports records
beyond that checkpoint. The registered extension naming pattern is
`x-<organization>.<kind>`. In this revision `activity.session` and
UI-specific types such as `ui.session.seen` are written by the UI and
absent from the registry. Such a log can pass `aqt-trail verify` and
still fail the type check in `aqt-evidence conform`.
[Conformance](../aqt-spec/src/aqt_evidence/conformance.py),
[registry lookup](../aqt-spec/src/aqt_evidence/schemas.py),
[payload registry](../aqt-spec/schemas/registry.json),
[Activity record producer](../aqt-ui/src/aqt_ui/activity.py),
[writer checks](../aqt-trail/src/aqt_trail/writer.py).

## 3. Writing and storing evidence

### 3.1 Routing and local protocol

`open_sink(spec)` takes an explicit sink or uses discovery. Package
settings can supply an explicit sink. A `file:<path>` sink appends
one canonical JSONL line under a file lock and synchronizes the file.
It supplies neither chain links nor writer attribution. A
`unix:<address>` sink speaks the writer protocol over a Unix socket or,
on Windows, a named pipe. With `AQT_SINK` unset, discovery uses the
writer endpoint when local `trail.json` or `trail.jsonl` exists.
Otherwise it probes the endpoint and falls back to the plain evidence
file if there is no reply. A client can spool records while the socket
writer is unavailable. If an existing log has lost its metadata,
the sink holds the records unassigned. [Sink resolution and transport](../aqt-spec/src/aqt_evidence/sink.py),
[writer config](../aqt-trail/src/aqt_trail/config.py).

A connection carries one JSON request and one canonical JSON response.
The stream client finishes sending its request before reading the reply.
The default request limit is 16 MiB. The writer accepts peers with the
same user identity or a configured allowed identity. Unix permissions
or Windows pipe access control also apply. A reply is `{"ok":true,...}`
or an error with `ok`, `code` and `message`. The server and client
share these operations. Before a mutation using a known local
`log_id`, the client checks the writer's `head` and sends the ID in
the request. The server checks it again before appending, draining
or checkpointing. Socket clients read public metadata to do this.
[Target checks](../aqt-spec/src/aqt_evidence/sink.py),
[protocol dispatch](../aqt-trail/src/aqt_trail/server.py).

| Request `op` | Input and result |
| --- | --- |
| `ping` | Returns the writer package version. |
| `head` | Returns `log_id`, `seq` and `head`. |
| `append` | Sends `record` and returns the stored record and `created`. |
| `drain` | Sends `records` and a source label. Returns appended, previously stored and refused counts, indexed refusal details, and the gap record ID if one was written. |
| `checkpoint` | Returns a signed head. `anchor` requests a timestamp using the configured TSA or the designated test authority. `export` also records an export note. |

[Protocol dispatch](../aqt-trail/src/aqt_trail/server.py),
[Trail client](../aqt-trail/src/aqt_trail/client.py),
[Windows pipe transport](../aqt-spec/src/aqt_evidence/pipes.py).

### 3.2 Writer lifecycle and retries

`aqt trail init` creates `trail.json` with the log and key IDs.
Existing identity is checked and reused. A log or writer lock file
without metadata calls for restoration of the original metadata.
Opening `TrailWriter` takes `trail.lock`, checks that the public and
private keys match the metadata, walks the existing links and builds
an ID index. `aqt-trail serve` exposes the writer over the protocol.
At startup it can trim a torn final line and append `log.repaired`.
A broken link stops startup. Use the independent verifier to check
signatures, canonical bytes and anchors. `service.start` and
`service.stop` records mark writer startup and orderly shutdown.
[Trail identity](../aqt-trail/src/aqt_trail/state.py),
[Writer open and recovery](../aqt-trail/src/aqt_trail/writer.py),
[service runner](../aqt-trail/src/aqt_trail/server.py).

For a new append, the writer rejects client-supplied `sig`, `chain`
and `observed`, as well as attempts to impersonate its reserved
events. It saves the client's time in `observed.client_time`, stamps
the record with its own clock, appends the next signed line and calls
`fsync` before acknowledging it. A large clock jump or backward step
gets a separate event. On write failure it tries to truncate the file
to the last acknowledged offset. If that rollback fails, the writer
reports itself unavailable until restart. Record-level refusals produce
`trail.refused` when the writer can record them.
[Append, refuse and rollback](../aqt-trail/src/aqt_trail/writer.py).

Retry an append with the same record ID and content. The writer returns
its stored copy. It rejects the same ID with different content as
`duplicate_id`. A temporary writer error (`unavailable` or `internal`)
or a lost connection can leave the outcome unknown. The client can
spool the original record with its ID so a later drain can find an
already stored copy. A record-level refusal such as `duplicate_id`
is returned to the producer. With a writer for a different trail, the
client keeps the records for the intended trail.
[Idempotence and gap markers](../aqt-trail/src/aqt_trail/writer.py),
[spool locks and client behavior](../aqt-trail/src/aqt_trail/client.py).

**Normal drains.** The writer drains the shared queue for its own
`log_id` at startup and on its configured interval (30 seconds by
default). It skips a locked queue so a manual drain can finish.
`aqt trail drain` uses that same queue. Egress drains its private queue
with its own command or around a recorder run. Each batch with new
records writes a `trail.gap` marker first, with the source, count and
time span. The client clears a batch only after the writer accounts for
each line and refused or unreadable lines have been saved privately
with their original bytes, line numbers and reasons. An online drain
sends the locked batch in one request, subject to the writer's request
limit. A counts-only reply from an older writer that reports refusals
leaves the batch for retry. Some workflow packages also have their
own outboxes.
[Writer draining](../aqt-trail/src/aqt_trail/server.py),
[batch acknowledgement](../aqt-spec/src/aqt_evidence/sink.py),
[Egress spool](../aqt-egress/src/aqt_egress/records.py).

**Held queues.** Legacy, unassigned, endpoint-only and other-trail
queues stay outside automatic delivery. Status shows their paths even
after a socket change or loss of metadata. It waits for the selected
queue's lock. An occupied held queue appears with an unknown count.
Status ignores backup filenames and reports `waiting`, `unreadable`
and `refused` separately. The JSON `refused_archives` entries name
the saved originals. The desktop exposes this in **Settings →
Recording → Review held files**. Overview uses the shared queue's
readable waiting count. [Queue enumeration](../aqt-spec/src/aqt_evidence/sink.py),
[Trail status](../aqt-trail/src/aqt_trail/cli.py),
[Overview](../aqt-ui/src/aqt_ui/views/overview.py),
[Recording settings](../aqt-ui/src/aqt_ui/static/app.js).

Confirm the destination and select its running writer before using
`aqt trail drain --adopt PATH` on a specific shared or Egress queue.
For a queue scoped to a former socket, give `--former-address unix:PATH`.
For a trail-ID queue, select that trail and restore its original metadata
if needed. Adoption checks the path against the selected trail, current
or specified former endpoint, or an eligible legacy or unassigned
filename. It retains record IDs. Exit 1 means delivery was incomplete
because lines were refused or unreadable. Exit 2 reports a command or
delivery error. Inspect `aqt trail status --json` for saved originals.
[Adoption and exit codes](../aqt-trail/src/aqt_trail/cli.py),
[recovery in the manual](manual.md#recover-held-back-records).

### 3.3 Sender attribution and readers

The writer records the process that submitted the evidence. On Linux
it uses Unix peer credentials and `/proc`. macOS uses local peer
credentials and process APIs. Windows uses the pipe client process and
the user SID. The ancestry is bounded to 16 processes and marked
`complete`, `partial` or `unavailable`. Command names, process
start times and recognized harnesses help a reader interpret the chain.
Spool records carry `via: spool`. When a client drains them, the
writer can attach `drained_by`. Original peer attribution is
unavailable for an offline spool. Audit queries can flag a discrepancy between a
human claim and a harness observed in its ancestry.
[Platform APIs](../aqt-spec/src/aqt_evidence/platform.py),
[Trail observation](../aqt-trail/src/aqt_trail/observe.py),
[review queries](../aqt-trail/src/aqt_trail/review.py).

`iter_evidence` reads explicit paths, `AQT_EVIDENCE`, or existing
files for the selected trail, the plain sink and the shared spool
bound to the known trail. Held and private Egress queues are outside
default evidence discovery. Files named `trail.jsonl` come first. The first
copy of an ID wins. Identical content is deduplicated and a conflicting
copy is reported. Use a verifier when the lookup also needs chain and
signature guarantees. Callers with stronger requirements,
such as Change's receipt check, add their own checks.
[Evidence source ordering](../aqt-spec/src/aqt_evidence/sink.py),
[receipt corroboration](../aqt-change/src/aqt_change/ledger.py).

### 3.4 Checkpoints, timestamps and exports

`aqt trail checkpoint` signs the current head and appends it to
`checkpoints.jsonl`. With `--anchor` it asks an RFC 3161 time-stamp
authority (TSA) for a token on the head digest. The writer stores the
checkpoint, token and timestamp metadata in a `trail.anchor` record.
The request sends the digest and TSA protocol fields. An active writer
reloads the TSA settings on each anchor request and accepts its
configured TSA or `test:`. The built-in TEST ONLY authority supports
demos and tests. Its tokens provide no independent evidence of time.
[Checkpoint and token generation](../aqt-trail/src/aqt_trail/anchors.py),
[TSA request and verification](../aqt-trail/src/aqt_trail/tsa.py),
[server-side TSA settings](../aqt-trail/src/aqt_trail/server.py).

With the background writer offline, `head`, `head --export`,
`checkpoint` and normal `drain` can open the local trail directly
under its writer lock. They require readable identity and service keys.
When a different writer answers, `status` reports a conflict and
`head`, `checkpoint` and `drain` refuse to use it.
[CLI target selection](../aqt-trail/src/aqt_trail/cli.py),
[writer opening](../aqt-trail/src/aqt_trail/state.py).

Use `aqt trail head --export` to obtain a signed checkpoint for
another storage location. Its in-trail export note only records that a
head was requested. `aqt trail verify --heads <head-file>` checks
the actual supplied copies. `--pin-key` selects a separately trusted
service public key. `--tsa-ca` supplies the CA for checking timestamp
tokens. The verifier also checks available detached statements,
enrolment, scope of signed reviews and coverage of the tail. It reports
unverified trust inputs as warnings where the evidence allows only a
weaker check. [Trail CLI](../aqt-trail/src/aqt_trail/cli.py),
[verification report](../aqt-trail/src/aqt_trail/verify.py).

`aqt trail export --out <directory> [--tar]` copies the log, checkpoints
and available verification material into a bundle with `VERIFY.md`
and a SHA-256 `MANIFEST.json`. The exporter stages checkpoints first
and requires a readable, complete log copy before creating the bundle.
`--tar` also makes a gzip archive, appends `.tar.gz` to the whole
directory name, and refuses to replace an existing archive.
Private keys, session journals and quarantine originals live outside
the bundle. `aqt trail verify --bundle <directory>` checks the
manifest and the trail and resolves bundle paths inside that directory.
The manifest is unsigned. Use separately trusted public keys, CA and
signer registry when verifying handed-over evidence. The verifier
warns when it uses the bundle's service keys without a pin. Ordinary
TSA trust and the signer registry come from explicit local trust inputs.
[Export and verification](../aqt-trail/src/aqt_trail/export.py),
[session journal paths](../aqt-ui/src/aqt_ui/activity.py),
[quarantine store](../aqt-quarantine/src/aqt_quarantine/store.py).

## 4. Identities and keys

### 4.1 Key storage and signer enrolment

The service key signs the trail and checkpoints. It is an unencrypted
Ed25519 PKCS#8 private key for unattended startup. The human key
format uses scrypt and AES-256-GCM to encrypt an Ed25519 seed with
a passphrase. The key ID is derived from the first 16 hex digits of
the SHA-256 of the raw public key. Older encrypted PKCS#8 human keys
still load and `aqt signoff rekey` can upgrade their encryption.
The signer registry contains names, roles and public key information.
[Key formats](../aqt-spec/src/aqt_evidence/crypto.py),
[registry](../aqt-signoff/src/aqt_signoff/registry.py),
[rekey command](../aqt-signoff/src/aqt_signoff/cli.py).

A registry entry is reconciled with `signoff.key.enrolled` evidence.
The first key in an empty store counts at bootstrap. A later key
usually waits for a counting signer to approve it. A rotation can use
the current counting key and revokes that key as part of replacement.
Role changes require approval by another signer. The verifier uses the
enrolled role and key state at the statement's signing time. Copies of
the same statement count once. A conflicting enrolment stops the key
from the conflict time. The `signers check` output shows pending keys,
revocations, missing evidence and re-bootstrap.
[Enrolment reconciliation](../aqt-signoff/src/aqt_signoff/enrolment.py),
[statement checks](../aqt-signoff/src/aqt_signoff/statements.py),
[Signoff service methods](../aqt-signoff/src/aqt_signoff/core.py).

With a trail, enrolment is checked against its records. There is a
one-time signed import for eligible pre-trail enrolments from the plain
evidence file. `signers export` adds enrolment evidence to the exported
registry so Signoff can check it on a machine without the trail.
Once a trail is present, its own records govern enrolment. Trail
verification uses the trail's enrolments even if a supplied registry
contains an export. [Import and export](../aqt-signoff/src/aqt_signoff/core.py),
[enrolment sources](../aqt-signoff/src/aqt_signoff/enrolment.py),
[Trail registry adapter](../aqt-trail/src/aqt_trail/signers.py).

### 4.2 Claimed actors, passphrases and the human check

Tools use IDs such as `agent:<harness>:<session>`,
`human:<signer>` and `service:<tool>`. The caller or its configuration
can supply an actor ID. The common `detect_agent_context` and
`require_human` look for environment markers and harness processes in
the ancestry. The CLI guard normally requires an interactive terminal.
The tools can record a `<tool>.refused` event when a guarded operation
is refused. A human claim on a record is separate from the writer's
sender observation and from proof of possession of a signing key.
[Human check](../aqt-spec/src/aqt_evidence/session.py),
[writer observation](../aqt-trail/src/aqt_trail/observe.py).

Signing CLIs prompt for the passphrase. The UI provides a human check
and a request-scoped passphrase. The signed statement, where the flow
creates one, survives restamping by the writer. Signoff, signed trail
reviews and Quarantine decisions reject text that matches the token
pattern before it becomes part of a signed statement. Some workflows
use a human guard or unlock a signer key and then store an unsigned
decision record, including project removal and qualification decisions.
Check the decision function for the signature it actually creates.
[Signoff authenticators](../aqt-signoff/src/aqt_signoff/registry.py),
[statement preflight](../aqt-signoff/src/aqt_signoff/core.py),
[review signing](../aqt-trail/src/aqt_trail/review.py),
[Quarantine decisions](../aqt-quarantine/src/aqt_quarantine/decisions.py),
[UI decision dispatch](../aqt-ui/src/aqt_ui/core.py),
[project removal](../aqt-ui/src/aqt_ui/views/setup.py),
[qualification decisions](../aqt-ui/src/aqt_ui/views/qualifications.py).

## 5. Package internals

### 5.1 aqt-spec

The import facade `aqt_evidence` exports record creation and token
masking, canonical parsing and hashing, signature and chain verification,
sink routing and the agent-context check. `platform.py` and `pipes.py` provide
the OS boundary. `schemas.py` and `catalogues.py` give code access
to packaged data. The wheel includes schemas, vectors and a generated
catalogue index. The regulatory and quality catalogues contain
paraphrased items. `features.yaml` describes which toolkit features
and record types support them. The generated crosswalk and the Change
and Validate reports include the public scope statement.
[Python exports](../aqt-spec/src/aqt_evidence/__init__.py),
[API reference](../aqt-spec/docs/api.md),
[wheel metadata](../aqt-spec/pyproject.toml),
[catalogue features](../aqt-spec/catalogues/features.yaml),
[crosswalk generator](../aqt-spec/scripts/build_crosswalk.py),
[Change report](../aqt-change/src/aqt_change/report.py),
[Validate report](../aqt-validate/src/aqt_validate/report.py).

`aqt-evidence` provides `validate`, `hash`, `verify`, `keygen`,
`conform` and `vectors`. `verify --key <public-key>` can check the
chain and signatures. `--require-signature` requires a supplied key.
Use Trail's verifier for timestamps, enrolled signer identities, and
the meaning and scope of signed trail reviews.
[Evidence CLI](../aqt-spec/src/aqt_evidence/cli.py),
[Trail verification](../aqt-trail/src/aqt_trail/verify.py).

### 5.2 aqt-trail

- `init`, `serve`, `status`, `append`, `event` and `drain`
  create and operate the writer and submit records. `TrailWriter`,
  `TrailClient` and `verify_trail` are the relevant Python entry points.
- `hook claude-code|codex|pi` receives live reports. `import
  claude-code|codex|pi <file>` processes transcripts or rollouts.
  It accepts regular, single-link files owned by the caller where the
  platform can check ownership. It leaves out a partial final line.
  Imported `trail.import` events carry the source hash and time.
  The importer derives IDs from the source hash and available source
  time. It checks hashes already in the trail and its selected spool
  to avoid repeated imports. Live hooks use new IDs.
  The default excerpt limit is 160 characters and `[import]
  excerpt_chars = 0` disables the excerpts. The adapters hash prompt
  and tool values and apply pattern-based redaction to excerpts.
  Boxed hook evidence is created with excerpts disabled.
- `checkpoint`, `head`, `verify`, `list`, `show`, `report`
  and `export` handle integrity and inspection. `alcoa` reports
  evidence quality findings across the ALCOA++ attributes.
- `review run|sign|list` creates, signs and lists reviews. A review
  builds a worksheet over a trail interval with the head, actors,
  profile parameters and findings. The queries cover attribution,
  gaps, time anomalies and other risks. Signing checks the pinned
  worksheet against the trail and requires a reason and a disposition
  for each finding. A finding marked `deviation` becomes a CAPA
  candidate. The reviewer may also be an actor in scope with the
  default profile. `[review].require_independent_reviewer` can
  require a different person.

[Trail CLI](../aqt-trail/src/aqt_trail/cli.py),
[importers](../aqt-trail/src/aqt_trail/importers.py),
[observed hook relay](../aqt-ui/src/aqt_ui/activity_hooks.py),
[ALCOA++ report](../aqt-trail/src/aqt_trail/alcoa.py),
[review implementation](../aqt-trail/src/aqt_trail/review.py).

### 5.3 aqt-signoff

`Signoff` resolves a subject by file bytes, record content or hash.
It verifies detached statements, evaluates signature policies and
checks invalidations. Policies may require multiple signers, roles or
a signer distinct from an author. Consumers call
`verify_subject(sha256, meaning=..., sources=...)`,
`is_approved(sha256, policy=..., authors=...)` and
`check_signers(sources=...)`. The returned signature states include
`valid`, `invalid`, `unknown-signer`, `revoked` and a distinct
state for an explicit invalidation. An individual valid signature
can be insufficient for a policy.
[Public Signoff API](../aqt-signoff/src/aqt_signoff/__init__.py),
[policies](../aqt-signoff/src/aqt_signoff/settings.py),
[verification and invalidation](../aqt-signoff/src/aqt_signoff/core.py).

The identity and content commands are `init`,
`signers list|check|approve|import|export`, `rekey`, `revoke`,
`sign`, `verify`, `invalidate` and `manifest`.
`manifest` renders signatures over a subject for reading.
[Signoff CLI](../aqt-signoff/src/aqt_signoff/cli.py).

`Actions` handles work that requires prior approval. `prepare` binds
a command, HTTP description or other action to a canonical hash, with
an optional payload hash. A request key helps a producer retry without
creating a new action. Changing the specification calls for a new
approval. A person uses `approve` or `reject` over the exact hash.
`claim` records a single execution claim before a caller acts.
`run` is the provided executor for command actions.
`outcome` records `succeeded`, `failed` or `unknown`.
A timeout or a lost response can leave the outcome unknown.
`resolve` is a human decision about the observed external result.
`show`, `status`, `list` and `sync` inspect actions and deliver
queued records. SQLite coordinates the local claim and the evidence
contains the claim history. Retaining that history matters if the local
index is lost. [Actions](../aqt-signoff/src/aqt_signoff/actions.py),
[SQLite store](../aqt-signoff/src/aqt_signoff/store.py).

### 5.4 aqt-change

`Ledger`, `parse_plan` and `basis_hash` are the public Python
entry points. The input is a Markdown plan with Project Tracker Next
style front matter and stable IDs under Tasks and Verification. AQT
reads that format locally. The ledger stores accepted plan snapshots
and compares later edits to their basis hashes. `plan new|add|status`,
`begin` and `reconcile` manage that history. A reconcile records
editorial or semantic changes and a reason. Rewriting prior plan
events is refused. A semantic change can move the plan approval
target. [Public API](../aqt-change/src/aqt_change/__init__.py),
[plan parser](../aqt-change/src/aqt_change/plan.py),
[plan lifecycle](../aqt-change/src/aqt_change/plans.py).

`run` executes the declared check and writes a `change.receipt`.
The receipt binds the command, exit result, elapsed time, output hashes
and applicable counts to the plan basis and working-tree fingerprint.
A before/after fingerprint identifies a check that changed the tested
tree. `attest` records manual verification. `review add` binds the
review's verdict and independence to a diff. `reconcile-diff` compares
approved paths or changes with the actual diff.
[Receipts](../aqt-change/src/aqt_change/receipts.py),
[tree fingerprint](../aqt-change/src/aqt_change/gitio.py),
[review](../aqt-change/src/aqt_change/review.py),
[scope](../aqt-change/src/aqt_change/scope.py).

`finish` checks the tested tree, receipts, review and plan state.
In the default lifecycle it completes the plan, commits named paths
with AQT trailers and writes `change.finish`. A per-plan attempt
file permits resuming a partial finish with the same idempotency key.
The external lifecycle mode records the result without editing the
plan or committing. `gate` derives `GO`, `NO-GO` or
`MANUAL_VERIFY_REQUIRED` and their reasons. The gate can require
a trail and pinned writer key IDs for receipt and review confirmation.
That check compares the stored ID, content hash and live writer
observation. It uses the project ledger for plan scope and record
ordering. The approval target is the relevant reconciled plan record,
and the release signature is over a finished change record.
[Finish state machine](../aqt-change/src/aqt_change/finish.py),
[gate](../aqt-change/src/aqt_change/gate.py),
[ledger checks](../aqt-change/src/aqt_change/ledger.py),
[approval lookup](../aqt-change/src/aqt_change/approval.py),
[release decision](../aqt-ui/src/aqt_ui/views/changes.py).

`report` renders the state. `hooks print|install-git` exposes the
setup, and `hook claude-code|commit-msg` checks existing evidence
and commit trailers. Hooks use the results of existing checks. The
project settings in `.aqt/change.toml` can require approvals and review
independence. Gate also reads relevant historical versions of those
settings. [Change CLI](../aqt-change/src/aqt_change/cli.py),
[hooks](../aqt-change/src/aqt_change/hooks.py),
[settings](../aqt-change/src/aqt_change/config.py).

### 5.5 aqt-quarantine

`Engine` scores untrusted text with configured detectors.
The built-in heuristic detector can be used without the optional ONNX
runtime. A band can require one score or a minimum number of scores
strictly above their thresholds. The hold band takes precedence over
warn. A detector error, off-contract score, invalid thresholds or
oversize input can put the content on hold. The default thresholds
file is marked uncalibrated. A trust entry can lower the band or
cause a pass and can expire. [Engine](../aqt-quarantine/src/aqt_quarantine/engine.py),
[threshold reader](../aqt-quarantine/src/aqt_quarantine/thresholds.py),
[default thresholds](../aqt-quarantine/src/aqt_quarantine/data/thresholds.uncalibrated.json).

A pass returns wrapped untrusted content. A warning adds a case ID and
warning. A hold returns a notice and stores the original privately in
the case folder. The first opening record establishes the case.
`Decider` binds a release or threat declaration to its case and
content hash, and a trust decision to the source and its scope.
By default the journal reader checks the detached signature, signer
and binding before honoring the decision. For Claude Code, the
`PostToolUse` hook replaces content fields of web or matching MCP
output. `UserPromptSubmit` can deliver a later release or threat
note to the originating session, once per delivery.
[Case journal](../aqt-quarantine/src/aqt_quarantine/store.py),
[decisions](../aqt-quarantine/src/aqt_quarantine/decisions.py),
[Claude adapter](../aqt-quarantine/src/aqt_quarantine/adapters/claude_code.py).

`init`, `doctor`, `scan`, `hook claude-code` and
`hooks print claude-code` set up and run the filter.
Use `cases list|show|export`, `sources list`,
`release`, `declare-threat`, `trust-source`, `released`
and `flush` to inspect cases, decide, read released content or
retry delivery of evidence. A decided-case export can feed
aqt-validate. [Quarantine CLI](../aqt-quarantine/src/aqt_quarantine/cli.py).

### 5.6 aqt-sensei

Sensei pairs a worker and an advisor in an existing terminal host. The
owner starts or configures the bridge with `init`, `serve` and
`doctor`. The owner commands are `pair`, `list`, `show`,
`approve`, `discard`, `forward`, `mode`, `budget`,
`pause`, `resume` and `end`. The worker uses `ask` and
`status`. `launch` prepares the advisor process and `hook-state`
reports pane state for supported hooks. The terminal host adapters and
the bridge coordinate delivery. [Sensei CLI](../aqt-sensei/src/aqt_sensei/cli.py),
[terminal hosts](../aqt-sensei/src/aqt_sensei/hosts.py),
[bridge](../aqt-sensei/src/aqt_sensei/bridge.py).

Owner requests use a local socket, the owner's token and local
process and terminal checks. Each advisor gets its own socket and a
small `sensei` shim. The advisor sees the project read-only with
a writable private profile and scratch area. Linux uses bubblewrap.
macOS uses a generated Seatbelt profile. Windows lacks the advisor
sandbox. The server and ledger track messages and refusals. Manual
mode waits for forwarding, confirm mode waits for approval, and auto
mode can deliver when the receiver is idle. Limits on exchanges,
messages or declared cost can move the pair from auto to confirm.
[Bridge server](../aqt-sensei/src/aqt_sensei/server.py),
[advisor sandbox](../aqt-sensei/src/aqt_sensei/sandbox.py),
[ledger](../aqt-sensei/src/aqt_sensei/ledger.py).

### 5.7 aqt-validate

`data import|compose|stats` prepares and inspects generic JSONL test
items. `protocol init|lock` creates and registers the intended use,
inputs and acceptance criteria by hash. Test runs need a lock for the
protocol in use. `detector plugins` lists entry points from
`aqt.detectors`. `detector run` accepts a plug-in, callable,
command or precomputed scores. It splits data deterministically,
calibrates on benign calibration samples and reports held-out false
positive and detection rates with Clopper–Pearson bounds. It records
overlap and contamination indications and repeated test-set reads.
A development run supports investigation and cannot serve as the
qualification run. [Validation CLI](../aqt-validate/src/aqt_validate/cli.py),
[detector run](../aqt-validate/src/aqt_validate/detector.py),
[data split](../aqt-validate/src/aqt_validate/data.py),
[statistics](../aqt-validate/src/aqt_validate/stats.py).

`reviewer build-cases|run` prepares seeded and clean cases and runs
a reviewer command over snapshots. The runner matches findings to the
case, measures agreement over repeated runs and reports execution
errors separately. `report` renders a run. `qualify` records a
human approval or rejection. `check` tests validity and configured
requalification triggers, such as a changed configuration or
thresholds. The UI checks the report hash and unlocks the selected
signer's key before recording the qualification. The qualification
record itself is unsigned by that person in the CLI and the UI.
[Reviewer runner](../aqt-validate/src/aqt_validate/reviewer.py),
[qualification decisions](../aqt-validate/src/aqt_validate/decisions.py),
[UI qualification view](../aqt-ui/src/aqt_ui/views/qualifications.py).

The cross-package output is `thresholds.json`. Its bands name
detectors, integer parts-per-million limits and their combination rules.
The file carries data, protocol and detector information about the run.
Quarantine reads it on its filtering path and records the threshold
hash. `aqt validate check` can compare an in-use thresholds file against
a past qualification.
[Threshold schema](../aqt-spec/schemas/thresholds.schema.json),
[threshold file output](../aqt-validate/src/aqt_validate/detector.py),
[quarantine threshold parsing](../aqt-quarantine/src/aqt_quarantine/thresholds.py).

### 5.8 aqt-capa

`scan` proposes deviation candidates by reading records and relevant
Git history. Examples include held content, failed receipts, signed
review findings marked as deviations, unknown action outcomes and
reverts that match the project rules. `candidate list|accept|dismiss`
lets a person triage them. `deviation new|classify` records a manual
deviation or a classification. `investigate` records causes and
contributing factors. The API also supports an agent's draft.
[CAPA CLI](../aqt-capa/src/aqt_capa/cli.py),
[candidate sources](../aqt-capa/src/aqt_capa/sources.py).

`action plan|implement|approve|cancel|verify` binds a corrective
change to a target file, hashes and an effectiveness criterion.
Approval can be a recorded decision or a signature checked through
Signoff. `effectiveness` checks subsequent sessions or elapsed time,
recurrence, undecided matching candidates, trail gaps and whether the
control still has the approved hash. `close` records closure.
`list`, `show`, `trends` and `rebuild` inspect the state or
replay `capa.*` evidence into the working SQLite index. Undecided
scan candidates are recreated by a scan. Case and action numbering
uses a per-index lock and durable reservations. A failed or unacknowledged
append can leave a reserved number unused. The write path checks for
conflicting case and action IDs before sending the record.
[CAPA API](../aqt-capa/src/aqt_capa/__init__.py),
[lifecycle and approval](../aqt-capa/src/aqt_capa/capa.py),
[working index](../aqt-capa/src/aqt_capa/store.py).

`aqt capa rebuild` reads and replays its sources in a transaction.
Missing configured evidence files, omitted already indexed records,
and conflicting case or action IDs abort replay and preserve the
existing index. The CLI exits 2 and reports the missing path or
identifies affected cases, actions or records. This also applies when
existing records would be omitted by `--evidence` or `AQT_EVIDENCE`.
Use a new `--db` path to build a narrower index deliberately.
With automatic discovery the error can name a held shared queue
if it finds the missing IDs there. Other queues, including those
for former sockets, may only be visible in Trail status. File an
eligible held queue before replaying its records into the existing index.
[Rebuild guard](../aqt-capa/src/aqt_capa/store.py),
[CAPA CLI](../aqt-capa/src/aqt_capa/cli.py),
[recovery tests](../aqt-capa/tests/test_rebuild.py).

Many CLI lifecycle decisions are guarded but unsigned,
including accept, classify and close. A matching signature can count
as `signed-unverified` when Signoff is missing.
[CAPA decisions](../aqt-capa/src/aqt_capa/capa.py).

### 5.9 aqt-cli

`aqt` and `aqt-toolkit` dispatch through the same parser. The alias
helps when another installation supplies a command called `aqt`.
`aqt <tool> ...` runs the target CLI in the same process, with its own
arguments and result. The names are `spec` or `evidence`,
`trail`, `signoff`, `change`, `quarantine`, `sensei`,
`validate`, `capa`, `egress` and `ui`. `core` invokes the
UI's sidecar entry point. The distribution also declares the
standalone scripts for the default packages. `aqt-egress` comes from
its own distribution. [Dispatch table](../aqt-cli/src/aqt_cli/tools.py),
[entry-point metadata](../aqt-cli/pyproject.toml).

`aqt status [--json] [--verify]` reports machine checks, including
the command agents see, writer, signer, evidence route and integrity.
`aqt setup [--yes]` runs applicable setup steps from the same
`CHECKS` table. It can initialize the trail, start its background
writer, enrol a signer and write missing settings. The step runner
reports skipped, failed or manual actions and rechecks the final
state. `--yes` answers routine prompts. The signing prompt still
asks for a human passphrase. Setup stops before applying steps when
`trail.toml` cannot be read or a responding writer serves a different
local trail. The trail check reports missing identity if a log exists.
On macOS, the CLI reachability check includes login shell paths from
`/etc/paths` and `/etc/paths.d` when run from the desktop.
`aqt project status|init|change-checks|remove`
is covered in section 6. `aqt settings quality-module|test-mode on|off`
changes those options, and `aqt open <case-or-link>` opens a desktop view.
[CLI parser and step runner](../aqt-cli/src/aqt_cli/cli.py),
[machine checks](../aqt-cli/src/aqt_cli/checks.py).

### 5.10 aqt-egress

`aqt egress run -- <command>` starts a command with its own Egress
recorder on Linux or macOS. `status` checks prerequisites and shows
the most recent session. `report` groups recorded requests and
lookups by session and destination. `prune` manages the full-mode
body store. `drain` retries the private spool. Windows can use the
network recorder through Activity. The standalone Egress box is
unavailable there. [Egress CLI](../aqt-egress/src/aqt_egress/cli.py),
[box support](../aqt-egress/src/aqt_egress/box.py),
[Windows Activity launcher](../aqt-ui/src/aqt_ui/activity_windows.py).

**Launch and routing.** `BoxProcess` holds the command at a startup
gate while `run.py` prepares the listeners and writes
`egress.session started`. Linux isolates the child in a network
namespace. The `netns.py` helper joins the namespace, prepares the
explicit proxy, redirects eligible TCP and DNS through nftables when
available, and returns listener descriptors to the recorder. Without
redirect support, the child has the explicit proxy and reduced network
coverage. Configured local inference endpoints can be forwarded. The
macOS box uses Seatbelt and a host loopback proxy. It refuses direct
external connections and has no namespace DNS capture or local
endpoint listeners. A configured local endpoint can still be reached
through the macOS proxy. The standalone Linux box exposes more of the host
filesystem than the Activity box. The two launchers assemble their own
mounts and environment. [Run orchestration](../aqt-egress/src/aqt_egress/run.py),
[network namespace](../aqt-egress/src/aqt_egress/netns.py),
[Egress box profiles](../aqt-egress/src/aqt_egress/box.py),
[Activity box mounts](../aqt-ui/src/aqt_ui/activity_box.py).

**Proxy and recording.** `Egress` is a mitmproxy add-on. It
associates a connection with a process through socket ownership on
Linux or macOS process descriptors. Attribution can be partial or
unavailable. The proxy checks the actual upstream peer as well as
resolution. It refuses the host's own addresses except configured
local endpoints, and closes a connection if recording its opening fails.
The current policy version is `none`. There is no
task-specific allowlist, detector or hold decision in this path.
`.aqt/egress.toml` can set `require` as project metadata.
[Proxy restrictions and records](../aqt-egress/src/aqt_egress/proxy.py),
[attribution](../aqt-egress/src/aqt_egress/attribution.py),
[project settings](../aqt-egress/src/aqt_egress/settings.py),
[session setup](../aqt-egress/src/aqt_egress/run.py).

The standalone command creates a private CA and supplies a combined CA
bundle to the child for TLS interception. It verifies upstream
certificates. It can pass through configured hosts and learn to pass
through a destination after an explicit certificate rejection.
A pass-through record can show the destination, timing and byte counts.
For intercepted HTTP the record can show the method, masked path,
status, body hashes and masked excerpts. A record for a recognized
model destination uses request structure and suppresses text excerpts
and process arguments. In full mode the private body store can still
contain those conversations. `prune` applies retention to stored
objects and temporary bodies. Credential header values appear only as
keyed fingerprints. Masking is based on patterns.
[Proxy TLS and HTTP records](../aqt-egress/src/aqt_egress/proxy.py),
[model metadata](../aqt-egress/src/aqt_egress/llm.py),
[masking](../aqt-egress/src/aqt_egress/mask.py),
[body store](../aqt-egress/src/aqt_egress/store.py).

The records are `egress.session`, `egress.request`,
`egress.lookup` and `egress.pruned`. `opened` records mark
upstream connections before request data is sent. `observed` records
link completed observations to the opening. The recorder writes
through its own queue and spool outside the box. The ending record
summarizes exit status and record routes. The report checks whether
the writer saw records from the expected launcher or a qualifying
drainer and labels evidence with insufficient provenance.
[Record writer](../aqt-egress/src/aqt_egress/records.py),
[report](../aqt-egress/src/aqt_egress/report.py),
[session shutdown](../aqt-egress/src/aqt_egress/run.py).

The private spool uses the same trail-ID and held-queue rules as
the shared spool. `aqt egress drain` needs the selected socket
writer and acts on its trail-bound queue. A writer mismatch or
temporary write failure preserves the original record and ID.
`aqt egress status` shows held queues and saved refusal archives.
Trail's adoption command also accepts eligible Egress queue files.
[Egress sink and drain](../aqt-egress/src/aqt_egress/records.py),
[Egress status](../aqt-egress/src/aqt_egress/cli.py),
[Trail adoption](../aqt-trail/src/aqt_trail/cli.py).

### 5.11 aqt-ui

The browser command is `aqt-ui` or `aqt ui`
with `--port`, `--read-only`, `--no-browser` and `--config`
options. `server.py` serves the static frontend on loopback.
It exchanges a one-time login link for an in-memory session. API
requests require the session cookie and a per-session `X-AQT-CSRF`
header. The server checks Host and checks Origin on writes. It sets
a strict content security policy. On Linux the decision guard looks
up the browser peer using `/proc`. It refuses decisions if it cannot
identify a local peer, including in browser deployments where that
Linux lookup is unavailable. The page renders evidence as text.
[Browser CLI](../aqt-ui/src/aqt_ui/cli.py),
[HTTP server](../aqt-ui/src/aqt_ui/server.py),
[request guard](../aqt-ui/src/aqt_ui/guard.py),
[frontend](../aqt-ui/src/aqt_ui/static/app.js).

The shared `Core.handle` routes `GET` and `POST` to Python views.
It adds machine-readable problem responses and checks the caller for
mutations. Decision routes call the same package functions as the
CLI, passing the shown hash, basis or revision where applicable.
The UI indexes the trail for listing and runs a separate verification
check for the integrity status. Log shows the last checked head and
coverage of human signatures and external timestamps. Replacing,
truncating or changing the checked bytes invalidates that check.
The count of later records uses the initial snapshot size. The verifier
opens the live file, so an append during a check can also appear in
the reported head. An unreadable signer registry is shown as such.
A timestamp request requires a responding writer for the selected
trail. The static app is organized around
Overview, Sessions, Log and More. It has case and change detail routes,
plus legacy routes for older bookmarks.
[Core routing](../aqt-ui/src/aqt_ui/core.py),
[trail index and verification](../aqt-ui/src/aqt_ui/views/trail.py),
[page routes](../aqt-ui/src/aqt_ui/server.py).

| View | Representative API under `/api` | Python ownership |
| --- | --- | --- |
| Overview | `GET /overview` | [overview.py](../aqt-ui/src/aqt_ui/views/overview.py) builds the Needs you queue and its lanes from the case views. |
| Sessions | `GET /sessions`, `GET /sessions/<id>/events`, `GET /sessions/<id>/check`, `POST /sessions`, session stop and seen | [activity.py](../aqt-ui/src/aqt_ui/activity.py) lists journals and outside hook sessions, dispatches launchers and checks journal hashes. |
| Log and export | `GET /trail/status`, `GET /trail/records`, `GET /trail/export`, `POST /trail/verify`, review and anchor routes | [trail.py](../aqt-ui/src/aqt_ui/views/trail.py) pages records, handles review and verification, and exports the log. |
| Held pages | `GET /quarantine`, case detail, release, threat and trust routes | [quarantine.py](../aqt-ui/src/aqt_ui/views/quarantine.py) joins the case and evidence and handles the decision with Quarantine. |
| Approvals, change and signatures | `GET /changes`, `GET /change/<project-index>/<plan>`, plan or action decisions, `GET /signatures/verify` | [changes.py](../aqt-ui/src/aqt_ui/views/changes.py) reads plans, gates and actions. [signatures.py](../aqt-ui/src/aqt_ui/views/signatures.py) provides signer and signature views. |
| Quality process | `GET /capa`, `GET /qualifications`, CAPA and qualification decisions | [capa.py](../aqt-ui/src/aqt_ui/views/capa.py) and [qualifications.py](../aqt-ui/src/aqt_ui/views/qualifications.py) call the workflow packages. |
| Welcome, Projects and Settings under More | `GET /setup`, `GET /projects/preview`, `POST /projects/connect`, `/settings/*` | [setup.py](../aqt-ui/src/aqt_ui/views/setup.py) reuses the CLI checks. [settings.py](../aqt-ui/src/aqt_ui/views/settings.py) handles recorded settings and passphrase checks. |

To release a held page, the person opens the case, reads its paged
text and submits the content hash, signer, reason and passphrase.
The server tracks which pages this session was shown. It checks full
coverage and the original's current hash before releasing it. A threat
decision can be based on the highlighted passages and keeps the
original withheld. The app records the decision through Quarantine.
Relaying a released original to Claude Code is a separate adapter
step. Held pages come from the Quarantine filter or CLI. Egress
writes its own traffic records. [Case rendering and release](../aqt-ui/src/aqt_ui/views/quarantine.py),
[Claude delivery](../aqt-quarantine/src/aqt_quarantine/adapters/claude_code.py),
[Egress recorder](../aqt-egress/src/aqt_egress/proxy.py).

The Quality process starts off. Enabling it exposes CAPA, qualifications
and periodic trail reviews. Individual change checks are selected per
connected project. Some operations remain CLI or configuration work,
including adding another signer, editing policies, launching Sensei,
scripting Egress and preparing or locking a qualification protocol.
[Feature defaults](../aqt-ui/src/aqt_ui/config.py),
[quality route gating](../aqt-ui/src/aqt_ui/core.py),
[Companion scope](../aqt-cli/CHANGELOG.md#040--2026-12-04).

### 5.12 aqt-desktop

**Shell and sidecar.** Tauri 2 hosts the same frontend in the OS webview.
`sync-frontend.mjs` copies the static files at build time. The
main-window capability file and Rust command handlers define the
IPC surface for API requests, dialogs and shell features. The window
routes app pages locally and hands supported external URLs to the system
browser. The app starts the bundled `aqt core --stdio` as a child.
A development build can use `AQT_CORE` or the command on `PATH`.
The core serves JSON Lines protocol 1 over stdin and stdout. It sends
`ready` with the protocol version and session information. Requests
carry `id`, `method`, `path` and an optional `body`. Replies carry
the same ID, HTTP-style status and content type, with JSON, text or
base64 content. Threaded replies can arrive out of order. The core
publishes `queue` and `sessions` events separately. Queue polling uses
the view state and is separate from trail verification.
[Frontend synchronization](../aqt-desktop/scripts/sync-frontend.mjs),
[main window](../aqt-desktop/src-tauri/src/main.rs),
[capabilities](../aqt-desktop/src-tauri/capabilities/main.json),
[sidecar transport](../aqt-desktop/src-tauri/src/core.rs),
[stdio protocol](../aqt-ui/src/aqt_ui/core.py).

The tray or menu bar reflects the queue and recorder state. The app has
notifications, Slim and Wide window preferences, launch at login and
`aqt://case/<id>` or `aqt://change/<project-index>/<plan>` navigation.
Where a tray is available, closing hides the window by default.
Otherwise it minimizes. Deep links navigate to a view. A decision
still goes through the core. `machines.rs` can start the core on
a selected machine over OpenSSH using the user's SSH configuration.
The local `--mode-check` verdict can force the remote core read-only.
An unanswered mutation is surfaced as an unknown outcome for the
person to investigate. Preference writers read and update `desktop.json`
under a sibling file lock and replace it atomically. Machine-list
edits use the same lock, and edits fail on unreadable settings.
Overview and the desktop notification distinguish a recorder
serving a different trail from one that has stopped responding.
[Tray](../aqt-desktop/src-tauri/src/tray.rs),
[desktop behavior](../aqt-desktop/src-tauri/src/desktop.rs),
[window state](../aqt-desktop/src-tauri/src/window.rs),
[remote cores](../aqt-desktop/src-tauri/src/machines.rs),
[request handling](../aqt-desktop/src-tauri/src/core.rs),
[recorder notifications](../aqt-desktop/src-tauri/src/notify.rs).

**Frozen runtime and background writer.** PyInstaller makes a single
directory runtime with Python 3.12, an `aqt` executable, package
metadata and resources for all eleven packages. On Windows there are
also `aqt-toolkit.exe` and a console-less `aqtw.exe`. The app's
start-at-login option applies to the shell. The trail writer has a
separate lifecycle. `aqt setup` can install a user systemd unit,
a macOS LaunchAgent, or a Windows logon task. The UI reuses a
reachable writer. If no service manager is usable, its recorder can
host a writer with `serve --parent-stdin`, monitor the child and
close it with the core. Startup refuses a writer for a different
trail. The lock prevents two writers for the same trail directory.
[Frozen runtime spec](../aqt-desktop/core/aqt.spec),
[service setup](../aqt-cli/src/aqt_cli/checks.py),
[UI recorder supervisor](../aqt-ui/src/aqt_ui/recorder.py).

**Updates.** A build with an updater public key enables Tauri's update
plugin. The release configuration supplies the key and requires a
signed version. The app checks the GitHub release's `latest.json`
about a minute after startup and then daily. A newer version appears
in **Settings → This app**. **Install at next start** downloads the
asset for the current OS, architecture and installer type. The updater
verifies its minisign signature against the compiled-in public key
and checks that it names the advertised version. The verified bytes
and release entry go to the app cache. **Don't install** drops them.
On the next app launch, the shell restores the entry locally and
verifies the asset again before installing. This happens before the
core starts. The shell consumes the staged attempt and shows any
install error returned to it in Settings. On Windows the NSIS
installer takes over from the app. The updater
signature is separate from platform installer signatures and from
AQT evidence signatures.
[Updater code](../aqt-desktop/src-tauri/src/updates.rs),
[desktop startup](../aqt-desktop/src-tauri/src/main.rs),
[Tauri configuration](../aqt-desktop/src-tauri/tauri.conf.json),
[asset signing](../scripts/desktop_release.py).

The Windows installer checks it recognizes the old runtime before
moving it. It tries to pause the writer task tied to that runtime and
waits for its processes to exit. If a session or lock persists it
offers **Retry** or **Cancel**. The person closes the session.
The installer moves the old runtime aside as a unit before copying
the replacement. Cancelling at this prompt leaves the old runtime
in place and attempts to resume a writer task that the installer
paused. The installer also attempts to resume that task after a
successful install. The release notes tell users to finish agent
work before updating and to sign out and back in on Linux and
macOS to load the new recorder.
[Windows preinstall and postinstall hooks](../aqt-desktop/src-tauri/windows/installer-hooks.nsh),
[writer task helper](../aqt-desktop/src-tauri/windows/writer-task.ps1),
[update instructions](../aqt-cli/CHANGELOG.md#050--2026-12-17).

## 6. Project connection, harnesses and observed sessions

### 6.1 Project setup and Connect

`aqt project status [<directory>] [--json]` reports the project
checks. `aqt project init [<directory>] [--yes] [--local]
[--change-checks]` applies available steps interactively or with
`--yes`. The current directory is the default. Git projects resolve
to the worktree root. Other folders can still register for observation.
The UI folder picker or path field sends a preview request, shows
the missing items and proposed edits, and applies the selected items.
The CLI and UI share `PROJECT_CHECKS`. Git initialization from the UI
is a separate action. [CLI project commands](../aqt-cli/src/aqt_cli/cli.py),
[project checks and writes](../aqt-cli/src/aqt_cli/project.py),
[Connect preview and apply](../aqt-ui/src/aqt_ui/views/setup.py).

UI Connect and CLI `aqt project init` check the chosen folder and
its resolved project root before applying changes. They use the
same overlap rules for protected locations. The rule checks paths and
resolved symlinks and folds case on macOS and Windows. It refuses a
folder inside a protected location or one that would include it.
Protected locations include the home directory as a whole, the usual agent
profiles (`~/.claude`, `~/.codex`, `~/.pi` and their symlink targets),
credential and system folders, AQT config and state, and selected custom
paths such as the trail state, writer socket and evidence sink. The
refusal names the overlapping location. Observed starts and extra
folder grants also check overlaps. A folder already connected may
still appear in the list even when an observed start would refuse it.
[Overlap rules](../aqt-ui/src/aqt_ui/activity_grants.py),
[Connect path handling](../aqt-ui/src/aqt_ui/views/setup.py),
[observed start](../aqt-ui/src/aqt_ui/activity.py),
[CLI project path](../aqt-cli/src/aqt_cli/cli.py).

Project edits resolve the target, including symlinks in its parents,
and refuse writes outside the project. This applies to project
settings, instruction files and the optional Git hook. A hook path
configured outside the project may need manual setup. Explicit user
registrations such as `ui.toml` and the global pi registration have
their own write paths. Reads that fail or files with an unexpected
structure are reported for repair. Project file replacements use a
temporary file in the same directory and check the target again
before replacement. [Target checks and atomic writes](../aqt-cli/src/aqt_cli/project.py),
[path and settings helpers](../aqt-ui/src/aqt_ui/config.py).

A connection can make these changes.

| Integration | Files and behavior |
| --- | --- |
| Claude Code | Adds missing hook entries and optional deny rules in `.claude/settings.json`. CLI `--local` targets `.claude/settings.local.json`. Existing user and project settings count during checks. |
| Codex | Adds AQT's three hooks to `.codex/hooks.json`. Writes a per-project install marker in AQT state for the reporting check. |
| pi | Registers the folder with the global pi extension if pi is installed and the step is selected or applied by the CLI. |
| Instructions | Adds or replaces the delimited AQT block in `CLAUDE.md` and an existing `AGENTS.md`. A linked copy is edited only once. |
| Change checks | Adds applicable Claude Code completion hooks and missing `.aqt/change.toml`. Existing change settings require manual edits. |
| Git commit hook | Can install the optional `commit-msg` hook even if change checks are off. An existing custom hook is kept and identified in project status. |
| Listing | Adds the root to `[changes].projects` in `ui.toml`. A per-folder value in `[changes.change_checks]` records the change-check preference. |

Newly connected folders default to change checks off. An older listing
without a per-folder setting is interpreted as on. Setup checks the
shape of existing settings, saves backups outside the project before
replacing files and checks state again after applying steps. The hooks use
the available `aqt` or `aqt-toolkit` command, or the bundled
AppImage launcher if installed. Setup leaves Git staging and
committing to the caller. [Project check and step functions](../aqt-cli/src/aqt_cli/project.py),
[change-check defaults](../aqt-ui/src/aqt_ui/config.py),
[executable detection](../aqt-cli/src/aqt_cli/checks.py).

`ui.toml` and pi's `projects.json` have stable sibling locks so
read-modify-write updates see the latest contents. The CLI and UI
take the UI settings lock around Connect and removal operations.
Nested edits in the same thread reuse the lock.
[Settings locks](../aqt-ui/src/aqt_ui/config.py),
[UI Connect](../aqt-ui/src/aqt_ui/core.py),
[CLI project init](../aqt-cli/src/aqt_cli/cli.py),
[pi project registration](../aqt-cli/src/aqt_cli/project.py).

**Remove AQT from this folder** and `aqt project remove` use the
same removal code. The first request needs a reason and a passphrase
to unlock the person's signer key. The removal record itself has no
detached human signature. The removal journal keeps the decision and
its current stage across restarts. Cleanup removes AQT's hook, rule
and instruction entries and unregisters the pi folder. After the last
registration it removes AQT's copy of the pi extension. Then AQT
removes the UI listing and files the evidence. Retry uses the original
person and reason and asks for the passphrase again. It checks the
current files before resuming. If only filing the record remains,
the folder can be absent. A retry of the same record reuses its ID
and checks for an existing copy when writing to a plain file.
[Removal and retry](../aqt-ui/src/aqt_ui/views/setup.py),
[record delivery](../aqt-ui/src/aqt_ui/views/settings.py),
[uninstall edits](../aqt-cli/src/aqt_cli/project.py).

**Disconnect** removes the listing and its change-check setting.
Project hooks and rules remain on disk. A pending removal must be
finished before reconnecting or disconnecting that folder. Turning
change checks off is a recorded action with a reason and passphrase.
It removes the change instructions and Claude completion hooks.
These operations retain previously written evidence.
[Removal and change toggles](../aqt-ui/src/aqt_ui/views/setup.py),
[disconnect route](../aqt-ui/src/aqt_ui/core.py).

### 6.2 What counts as an observed session

AQT maintains two sources of session information. Hooks supply the
harness's own report of tool calls. Activity supplies observations
from the OS launcher, such as a program or connection. The app can
show both for an observed session. A session started independently
usually appears only if a harness hook reports it. An explicit
unobserved launch has an AQT session header and may display hook
reports, with OS coverage off. Importing a transcript is another
source of evidence based on the transcript's own contents.
[Session indexing and views](../aqt-ui/src/aqt_ui/activity.py),
[hook normalization](../aqt-trail/src/aqt_trail/importers.py).

```mermaid
flowchart TD
    P["Connect a project"] --> D["Start observed in Sessions"]
    P --> T["Start harness in a terminal"]
    D --> G["Check project and launch platform recorder"]
    G --> J["Write session journal"]
    G --> H["Accept reports through the hook relay"]
    H --> J
    H --> R["Append normalized tool reports"]
    T --> U["Installed hooks or registered pi extension"]
    U --> R
    J --> E["Write final journal hash to evidence"]
    J --> S["Sessions shows coverage and events"]
    R --> S
    E --> S
```

`POST /api/sessions` takes the connected project, harness and
optional `observe` flag. The platform launcher creates
`session.json` and an append-only `events.jsonl`. Event rows
have a sequence. Update rows add fields to an existing event.
The launcher records start and finish hashes as `activity.session`
evidence and clears temporary runtime data at the end. Windows
readers retry a transient `PermissionError` on the header for about
half a second while the launcher replaces it. Persistent errors surface.
[Session journal and check](../aqt-ui/src/aqt_ui/activity.py),
[API](../aqt-ui/src/aqt_ui/core.py).

**End proof and recovery.** On finish, the launcher saves the final
journal hash and the complete pending evidence record in `session.json`
before sending it. Recovery takes the journal's launcher lock. If
the launcher disappeared while running, it trims a torn final row,
closes open program entries and marks an interrupted observed session
lost. If it finds a pending end proof, it retries the saved record
with its original ID. A plain file sink looks for an existing copy
on retry. The socket writer deduplicates by ID and content.
[Journal finish and recovery](../aqt-ui/src/aqt_ui/activity.py),
[idempotent writer](../aqt-trail/src/aqt_trail/writer.py).

If the sink spooled the proof, the queue owns delivery. Sessions
shows **Waiting for acceptance** and polls for the saved ID and
content hash in the trail. Delivery to a plain file does not create
a trail proof. When the end record is in the trail, the session check
compares its hash with the current bytes of `events.jsonl`. This check
is separate from verifying the trail that carried the hash.
[Session log check](../aqt-ui/src/aqt_ui/activity.py),
[Sessions display](../aqt-ui/src/aqt_ui/static/app.js).

The relay normalizes a bounded hook request and ties it to a session.
Linux uses a listener in the box's namespace, macOS a scoped Unix
socket and Windows a named pipe checked against Job Object membership.
The host relay accepts selected adapters and appends their evidence.
On Linux and macOS the relay gives boxed tools an indirect route
to the writer. A computed refusal still goes back to the harness
if writing the report to the trail, spool or session journal fails.
The reply can identify the failed channel. [Relay](../aqt-ui/src/aqt_ui/activity_hooks.py),
[Windows hook receiver](../aqt-ui/src/aqt_ui/activity_windows.py),
[hook replies](../aqt-trail/src/aqt_trail/hooks.py).

Activity matches reported commands to observed shells using the same
argument masking on both sides. A match can link child programs and
connections. It links file changes by path and timing. Ambiguous
matches, including shells whose arguments look the same after masking,
stay separate and show possible tool calls. A change that a failed
edit could have caused stays separate. A late change with one
possible successful edit is shown as presumed. Unmatched reports
remain visible.
[Matching](../aqt-ui/src/aqt_ui/activity_reports.py),
[event display](../aqt-ui/src/aqt_ui/static/activity.js).

### 6.3 Claude Code

`aqt trail hook claude-code` reads one JSON event from stdin.
The project installer registers `SessionStart`, `UserPromptSubmit`,
`PreToolUse`, `PostToolUse`, `Stop` and `SessionEnd`. The
Trail hook records normalized events and returns success to keep the
agent running on recording errors. Separate Quarantine hooks filter
web and matching MCP tool output and handle subsequent delivery.
Change hooks check task completion and stop events when enabled. The
Claude permission deny rules cover selected decision commands and
protected reads and edits. The harness applies those rules. Setup
and the first observed start explain what a missing Trail, Quarantine
or Change hook means for the folder. A check that could not determine
hook status is shown as unchecked.
[Installed hooks](../aqt-cli/src/aqt_cli/project.py),
[first-start UI](../aqt-ui/src/aqt_ui/static/app.js),
[Trail hook handling](../aqt-trail/src/aqt_trail/cli.py),
[Quarantine hook entry point](../aqt-quarantine/src/aqt_quarantine/cli.py),
[Change hook](../aqt-change/src/aqt_change/hooks.py).

AQT can launch Claude Code on all three platforms. Linux and macOS
use the outer box and the launcher configures Claude Code to use
that box. On Linux the launcher mounts the Claude profile and
provides a session-local project trust config without the user
MCP servers. In a macOS observed session the Keychain is outside
Seatbelt's allowed resources. The app shows sign-in steps when
there is no saved box token and offers a start without it.
[Linux launcher](../aqt-ui/src/aqt_ui/activity_box.py),
[macOS launcher](../aqt-ui/src/aqt_ui/activity_macos.py),
[start UI](../aqt-ui/src/aqt_ui/static/app.js).

The person runs `claude setup-token` in a normal terminal outside
the box, then pastes the result into AQT. Settings → Observation can
show the save date, replace the token or remove it. AQT stores it
in its own login Keychain item. The launcher reads it on the host
just before a boxed Claude Code start and supplies it to that launch
as `CLAUDE_CODE_OAUTH_TOKEN` in memory. The Keychain save passes
the secret to the system tool on stdin. The UI status reads metadata. The core scrubs the submitted value
from responses and errors. Session journals and new evidence records
mask Claude Code OAuth tokens as `[hidden]`. This flow
is specific to launching boxed Claude Code on macOS.
[Keychain adapter](../aqt-ui/src/aqt_ui/claude_login.py),
[launcher handoff](../aqt-ui/src/aqt_ui/activity_macos.py),
[API handling](../aqt-ui/src/aqt_ui/core.py),
[journal and record redaction](../aqt-ui/src/aqt_ui/activity.py),
[evidence redaction](../aqt-spec/src/aqt_evidence/record.py).

### 6.4 Codex

**Started from an ordinary terminal.** Connect or CLI init adds
`SessionStart`, `PreToolUse` and `PostToolUse` to
`.codex/hooks.json` on all three platforms. Codex uses its normal
login. A person trusts the new project hooks in Codex with
`/hooks`. `aqt trail hook codex` converts shell, patch, MCP and
other local tool reports into `trail.import` records. A protected
path refusal produces Codex denial output and attempts to record
`tool.refused`. The denial still applies if the report cannot be saved.
The hook warns when the recording channel fails. [Hook installer](../aqt-cli/src/aqt_cli/project.py),
[event mapping](../aqt-trail/src/aqt_trail/importers.py),
[Codex refusal](../aqt-trail/src/aqt_trail/hooks.py),
[Codex quick start](../README.md#what-aqt-observes-on-each-platform).

The Projects view compares the install marker with Codex hook evidence.
It shows when it is waiting for the first reported self-started
session. It reads first-line metadata of later rollouts under
`~/.codex/sessions` to flag a local session with no hook report.
This scan covers that standard history location. The install marker
lets the check distinguish sessions before and after the integration.
[Reporting check](../aqt-ui/src/aqt_ui/views/codex_reporting.py),
[project status](../aqt-ui/src/aqt_ui/views/setup.py).

**Started observed.** Linux and macOS launch Codex with
`--no-daemon` and session-specific CLI hook overrides. The box is
the OS boundary for the nested agent. The launcher also denies access
to the usual Codex daemon socket location. Linux uses the usual
profile and sign-in files. macOS selects file-backed credentials
and the usual sessions under `~/.codex`. Where necessary, the
start screen asks the person to run `codex -c
cli_auth_credentials_store=file login` in a normal terminal.
Codex can update its main `config.toml` when it trusts a folder.
Activity highlights changes to that file. Alternate profiles,
hooks, rules, skills, plugins and instructions in the main profile
are read-only in the macOS Activity box. The app excludes Codex
from its Windows launcher choices and offers only observed starts for
Codex on macOS. Project hooks still record self-started Windows
sessions. [Linux Codex arguments](../aqt-ui/src/aqt_ui/activity_box.py),
[macOS Codex launch](../aqt-ui/src/aqt_ui/activity_macos.py),
[Seatbelt Codex rules](../aqt-egress/src/aqt_egress/box.py),
[file classification](../aqt-ui/src/aqt_ui/activity_events.py),
[session dispatch](../aqt-ui/src/aqt_ui/activity.py).

### 6.5 pi

The source of the pi extension is
[`aqt-trail/src/aqt_trail/aqt-pi.js`](../aqt-trail/src/aqt_trail/aqt-pi.js).
There are two loading paths.

- AQT-started pi uses `-e <bundled-extension>`. The launcher sets
  `AQT_PI_EXPLICIT` so pi can discover the global copy without
  registering handlers twice. An observed launch sends reports through
  the platform relay. An explicit unobserved launch sets a command
  for invoking `aqt trail hook pi` on the host. The launcher can
  resolve standalone, managed and npm installations. Windows needs
  Git Bash or a configured shell. Linux and macOS protect selected
  profile settings and extensions from writes. Section 8.3 covers
  the project `.pi/settings.json` limit.
- For a pi session started from a normal terminal, project setup can
  copy the same source to
  `<pi-agent-dir>/extensions/aqt/index.js`. The default agent
  directory is `~/.pi/agent`. `PI_CODING_AGENT_DIR` can override
  it. Neighboring `projects.json` contains the CLI command and a map
  from project roots to their AQT UI settings files. The extension
  resolves the current directory and chooses the deepest matching
  registered root. The CLI checks that the folder is still listed in
  that config before recording. With no match the global extension
  returns without reporting. An explicit `-e` needs the relay or
  a launcher command to report.

[pi launch interface](../aqt-ui/src/aqt_ui/activity_pi.py),
[global installation](../aqt-cli/src/aqt_cli/project.py),
[pi agent path](../aqt-trail/src/aqt_trail/hooks.py),
[registration check in CLI](../aqt-trail/src/aqt_trail/cli.py).

| pi event | Hook payload | Trail action or result |
| --- | --- | --- |
| `session_start` | `SessionStart` | `session.start` |
| `session_shutdown` | `SessionEnd` | `session.end` |
| `tool_execution_start` | `PreToolUse` | `tool.call` with the call ID and available parent call ID |
| `tool_call` | `ToolPolicy` | Policy query for a previously reported `read`, `write`, `edit` or `bash` call |
| `tool_execution_end` | `PostToolUse` | `tool.result` with outcome information or `tool.refused` when pi blocked it |
| `user_bash` | `PreToolUse` | `tool.call` marked with user origin and a generated call ID |

The extension blocks a supported tool when the pre-tool policy query returns
a refusal. It marks the outcome so the later report can be recorded as
`tool.refused` and warns if the recording channel fails. The policy checks
protected read or write paths for file tools and recognizes protected path
names in Bash text. pi can continue if the extension fails to load or the
policy query cannot return a decision. User-origin shell reports describe
the person's command. The policy check applies to agent tool calls.
Fractional durations in milliseconds survive in the hook record as
strings because canonical evidence numbers must be integers.
[pi event handlers](../aqt-trail/src/aqt_trail/aqt-pi.js),
[pi refusal logic](../aqt-trail/src/aqt_trail/hooks.py),
[shared hook record builder](../aqt-trail/src/aqt_trail/importers.py).

### 6.6 Platform recorders

| Platform | AQT-started observed harnesses | Processes | File observations | Network |
| --- | --- | --- | --- | --- |
| Linux | Claude Code, Codex, pi | `strace` follows program execution, child processes and exits. If the box is still running one second after the harness exits, AQT ends it, keeps the harness exit code and marks program and file-read coverage as sampled. | Snapshots of writable roots and traced file opens. Reads are on by default. | Namespaced proxy and redirected TCP when available. Connection metadata and a process hint. |
| macOS | Claude Code, Codex, pi | Seatbelt member sampling with a process-tree fallback. Short-lived programs can be missed. | Snapshots of granted writable roots. File-read coverage is unavailable. | Seatbelt limits outbound connections to the recorder path, subject to the same-port caveat below. |
| Windows | Claude Code, pi | Job Object notifications and process metadata. The job total helps detect missed starts. | Snapshots of watched folders and available file metadata. File-read coverage is unavailable. | Proxy and sampled direct TCP connections. Programs retain the user's normal network access. |

[Linux](../aqt-ui/src/aqt_ui/activity_box.py),
[macOS](../aqt-ui/src/aqt_ui/activity_macos.py),
[Windows](../aqt-ui/src/aqt_ui/activity_windows.py).

**Linux.** The launch uses nested bubblewrap namespaces. The inner
box gets a private home and temporary folder, mounted project and
allowed folders, selected harness state and developer tools, and AQT
download caches. A linked Git worktree can expose the necessary
external Git metadata after a grant check. The box starts behind a
gate until the observer and network listeners are ready. Seccomp
refuses `io_uring` and the terminal input injection ioctls
`TIOCSTI` and `TIOCLINUX`. Other restrictions limit socket
families and namespace access. Known host sockets are masked at
launch, and late host sockets can reduce reported coverage.
[Linux mounts and launch](../aqt-ui/src/aqt_ui/activity_box.py),
[grant and socket rules](../aqt-ui/src/aqt_ui/activity_grants.py),
[seccomp filter](../aqt-egress/src/aqt_egress/box.py).

The outer bubblewrap launcher keeps its init process as the namespace
reaper. Removing `--as-pid-1` from the outer invocation lets that init
reap orphaned tracees and prevents strace from seeing their exits twice.
If the harness exits and descendants keep the box running beyond
the one-second grace period, AQT retains the harness exit code and
marks process and enabled read coverage as sampled.
[Linux tracer and teardown](../aqt-ui/src/aqt_ui/activity_box.py).

The read tracer counts successful opens as reads and can surface
attempted opens that were refused. It lists project and allowed-folder
paths and summarizes other locations. Byte counts and metadata-only
access are outside the read trace. When the session changes its mount layout,
affected paths can become ambiguous and the UI marks read coverage
**Partly**. For file changes, the recorder compares manifests at
startup, during the session and at the end. Transient changes
between scans can be missed. Changes that could affect later runs
get a pinned view entry. For network, Activity uses TLS pass-through
and emits connection metadata. Missing
redirect support, recorder failure or unknown attribution can
reduce what the view shows. [Trace parser and file manifests](../aqt-ui/src/aqt_ui/activity_events.py),
[read summary](../aqt-ui/src/aqt_ui/activity_reads.py),
[coverage and connections](../aqt-ui/src/aqt_ui/activity_box.py).

Setup probes bubblewrap and strace with a representative launch.
On supported Ubuntu systems, the **Allow** action can invoke a fixed
administrator program through `pkexec`. It can install missing
strace through the package manager and copy the system bubblewrap
binary into `/usr/local/libexec/aqt/bwrap`. Its AppArmor profile in
`/etc/apparmor.d/aqt-bwrap` permits user namespaces for that helper.
The permissions and parent-directory checks are part of the install
plan. The profile change is scoped to the helper. CLI Egress still
selects the distribution's bubblewrap.
[Admin plan and probe](../aqt-ui/src/aqt_ui/box_setup.py),
[Egress tool lookup](../aqt-egress/src/aqt_egress/box.py).

The separate **Observe every start** setting is a Linux opt-in for
Claude Code and Codex. It adds wrapper commands to the shell's path
through marked blocks in supported shell startup files. It keeps
backups and removes its own block when disabled. It starts Activity
from the matching connected project, the Git root or the current
folder as applicable. Ordinary project hooks work independently of
this setting. The first start and the setting explain that AQT
keeps a local journal with program arguments and, for some files,
their changes. `excerpt_chars = 0` controls trail excerpts. The
journal remains separate from trail export.
[Shell integration](../aqt-ui/src/aqt_ui/activity_wrappers.py),
[wrapped start](../aqt-ui/src/aqt_ui/activity_box.py),
[journal notice](../aqt-ui/src/aqt_ui/static/app.js).

**macOS.** The launcher creates a per-session Seatbelt profile for
`sandbox-exec` with allowed project, profile, tool and temporary
paths and a short list of system services. It keeps the Keychain,
the journal and private folders outside the session. A watchdog
helps stop session processes and clean up after a launcher loss.
Program samples report the longest measured gap. Under Details,
the final PID counter can give an upper bound on program starts
across the whole Mac during the measured interval, alongside the
session's observed count. The bound can be unavailable.
[Seatbelt launcher](../aqt-ui/src/aqt_ui/activity_macos.py),
[membership, sampler and watchdog](../aqt-ui/src/aqt_ui/activity_macos_process.py),
[Seatbelt access rules](../aqt-egress/src/aqt_egress/box.py).

The recorder passes TLS through on an ephemeral loopback port.
Seatbelt refuses other direct network connections. The OS rule can
also allow a same-port listener on one of the Mac's IPv4 addresses.
The hook relay is a separate, scoped Unix socket. File snapshots
cover visible writable roots. [Network and file recorder](../aqt-ui/src/aqt_ui/activity_macos.py),
[Seatbelt network rules](../aqt-egress/src/aqt_egress/box.py).

**Windows.** The launcher assigns the suspended harness to a Job
Object before letting it run. Job notifications and accounting track
processes and support cleanup when the job closes. The session header
sets `contained` to false. The recorder samples connections owned
by job members and combines them with loopback proxy records.
Windows file snapshots use metadata and bounded content checks
where available. First run defaults to observed launch on Windows.
Observation is partial. A process using ordinary
account access can reach files and network destinations outside the
watched set. [Windows launcher](../aqt-ui/src/aqt_ui/activity_windows.py),
[Job and TCP APIs](../aqt-ui/src/aqt_ui/activity_win32.py),
[file snapshots](../aqt-ui/src/aqt_ui/activity_winfiles.py),
[first-run launch](../aqt-ui/src/aqt_ui/static/app.js).

## 7. Data locations

### 7.1 Configuration, state and background services

`<config>` and `<state>` below are the AQT directories themselves.
`XDG_CONFIG_HOME` and `XDG_STATE_HOME` override the defaults on
every OS, with an `aqt` component appended. `XDG_RUNTIME_DIR`
overrides the Unix socket base. Individual package flags and settings
can change individual paths. [Platform path helpers](../aqt-spec/src/aqt_evidence/platform.py),
[writer configuration](../aqt-trail/src/aqt_trail/config.py).

| Platform | Default `<config>` and `<state>` | Writer address and logs |
| --- | --- | --- |
| Linux | `~/.config/aqt` and `~/.local/state/aqt` | `$XDG_RUNTIME_DIR/aqt/trail.sock`, falling back to `<trail-state>/aqt-trail.sock`. The user unit is `<config-base>/systemd/user/aqt-trail.service` and output goes through the journal for a managed writer. |
| macOS | `~/Library/Application Support/AQT/config` and `~/Library/Application Support/AQT/state` | `aqt/trail.sock` under the per-user runtime cache when no XDG setting is present, with the same trail-state fallback. The LaunchAgent is in `~/Library/LaunchAgents/`, with its label defined in `checks.py`. It appends output to `<state>/trail-writer.log`. |
| Windows | `%APPDATA%/AQT` and `%LOCALAPPDATA%/AQT`, with home-profile fallbacks | `\\.\pipe\aqt-trail-<hash>`, derived from the user SID and trail directory. Task Scheduler runs the `aqt-trail` task in the user's session. A console-less writer uses `<trail-state>/writer.log`. |

[Platform socket selection](../aqt-spec/src/aqt_evidence/platform.py),
[unit, LaunchAgent and logon task generation](../aqt-cli/src/aqt_cli/checks.py),
[writer diagnostics](../aqt-trail/src/aqt_trail/cli.py).

New service definitions restart the writer after an unexpected exit.
The Linux unit uses `Restart=always` with a three-second delay.
The macOS LaunchAgent uses `RunAtLoad` and `KeepAlive`. The Windows
task starts at logon and has a repeating one-minute trigger with
single-instance behavior. An intentional Windows stop disables the
task before ending it to prevent the timer from bringing it back.
Setup keeps existing service definitions. [Service definitions](../aqt-cli/src/aqt_cli/checks.py),
[stopping the writer](../aqt-trail/docs/usage.md),
[Windows installer helper](../aqt-desktop/src-tauri/windows/writer-task.ps1).

Each tool reads a TOML file in `<config>` by default, where that tool
has a settings file. The names are `trail.toml`, `signoff.toml`,
`change.toml`, `quarantine.toml`, `sensei.toml`, `validate.toml`,
`capa.toml`, `egress.toml` and `ui.toml`. Settings for a single
project can also come from its `.aqt/` directory or the project list
in `ui.toml`. The environment variables in the table are examples
of the supported overrides. Consult the package's loader for specific
precedence. [Trail config](../aqt-trail/src/aqt_trail/config.py),
[Signoff settings](../aqt-signoff/src/aqt_signoff/settings.py),
[Change config](../aqt-change/src/aqt_change/config.py),
[Quarantine config](../aqt-quarantine/src/aqt_quarantine/config.py),
[Sensei config](../aqt-sensei/src/aqt_sensei/config.py),
[Validate config](../aqt-validate/src/aqt_validate/config.py),
[CAPA config](../aqt-capa/src/aqt_capa/config.py),
[Egress settings](../aqt-egress/src/aqt_egress/settings.py),
[UI config](../aqt-ui/src/aqt_ui/config.py).

| Owner | Default files and relevant overrides |
| --- | --- |
| Evidence routing | `<state>/evidence.jsonl` and queues under `<state>/spool/`. `AQT_SINK` sets the sink. `AQT_EVIDENCE` sets the list of read paths with the OS path separator. [Sinks](../aqt-spec/src/aqt_evidence/sink.py) |
| Trail | `<state>/trail/` with `trail.jsonl`, `trail.json` metadata, `trail.lock`, `checkpoints.jsonl`, `keys/service.key` and `keys/service.key.pub`, review worksheets and optional test TSA material. `AQT_TRAIL_STATE` and `[trail].state` can set the directory. Separate-user readers can write worksheets to `<state>/trail-reviews/`. [Config](../aqt-trail/src/aqt_trail/config.py), [state](../aqt-trail/src/aqt_trail/state.py), [review command](../aqt-trail/src/aqt_trail/cli.py) |
| Signoff | `<config>/signers.json` and `<config>/keys/`. `AQT_SIGNERS` and `AQT_KEYS_DIR` can override them. `<state>/signoff/signoff.db` holds the action index and pending records. See `AQT_SIGNOFF_CONFIG` and `AQT_SIGNOFF_STATE`. [Settings](../aqt-signoff/src/aqt_signoff/settings.py), [action state](../aqt-signoff/src/aqt_signoff/core.py) |
| Change | `<git-dir>/aqt-change/` with plan state, objects, logs, finish attempts and `records.jsonl`. Outside Git it uses `<state>/change/<root-hash>/` unless `AQT_CHANGE_STATE` supplies the path. [Ledger](../aqt-change/src/aqt_change/ledger.py) |
| Quarantine | `<state>/quarantine/` with `journal.jsonl`, `outbox.jsonl` and `cases/<case>/original.txt` for holds. See `AQT_QUARANTINE_CONFIG`, `AQT_QUARANTINE_STATE` and `AQT_QUARANTINE_THRESHOLDS`. [Config](../aqt-quarantine/src/aqt_quarantine/config.py), [store](../aqt-quarantine/src/aqt_quarantine/store.py) |
| Sensei | `<config>/sensei/owner.token`, `<state>/sensei/` with pair state, messages, the ledger spool and private agent homes. Unix sockets under the runtime base or the Sensei state fallback. See `AQT_SENSEI_CONFIG`, `AQT_SENSEI_STATE`, `AQT_SENSEI_RUNTIME` and `AQT_SENSEI_TOKEN` (file path). [Paths](../aqt-sensei/src/aqt_sensei/config.py) |
| Validate | `<state>/validate/runs/<run>/` holds manifest, results, intermediate scores or outcomes, the report and thresholds for detector runs. Reviewer data can also use `cache/reviewer/`. See `AQT_VALIDATE_CONFIG` and `AQT_VALIDATE_STATE`. [Paths](../aqt-validate/src/aqt_validate/config.py), [detector run](../aqt-validate/src/aqt_validate/detector.py), [reviewer run](../aqt-validate/src/aqt_validate/reviewer.py) |
| CAPA | `<state>/capa/capa.db`, the sibling `capa.db.ids.lock` for numbering, and snapshots of control files beside the index. `AQT_CAPA_DB` or the settings file can move the index. [CAPA config](../aqt-capa/src/aqt_capa/config.py), [snapshots](../aqt-capa/src/aqt_capa/capa.py), [index](../aqt-capa/src/aqt_capa/store.py) |
| Egress | `<state>/egress/` with CA, credential fingerprint key, body store, private spool, `sessions/<id>/proxy.log` and `last-session.json`. [Settings](../aqt-egress/src/aqt_egress/settings.py), [run](../aqt-egress/src/aqt_egress/run.py), [spool](../aqt-egress/src/aqt_egress/records.py) |
| Activity and UI | `<state>/activity/<id>/session.json`, `events.jsonl` and `launcher.lock`, plus `activity/seen.json`, `activity-grants.json`, `activity-downloads/`, `ui/setup.json` and `ui/review-params-accepted.json`. `AQT_UI_CONFIG` selects `ui.toml`, with `ui.toml.lock` and `ui.toml.removals.json` beside it under the default filename. The macOS Claude sign-in is a separate Keychain item. [Sessions](../aqt-ui/src/aqt_ui/activity.py), [grants](../aqt-ui/src/aqt_ui/activity_grants.py), [setup and removal](../aqt-ui/src/aqt_ui/views/setup.py), [review settings](../aqt-ui/src/aqt_ui/views/trail.py) |
| Project integration | `<state>/backups/project-init/` keeps copies by project, or under `user/` for outside files. `<state>/codex-hooks/` holds Codex installation timestamps. Linux shell wrappers and backups are under `<state>/observe-every-start/`. [Project integration](../aqt-cli/src/aqt_cli/project.py), [wrappers](../aqt-ui/src/aqt_ui/activity_wrappers.py) |
| Desktop shell | `desktop.json` and `desktop.json.lock` in Tauri's app config directory. The staged updater asset and release entry are `update/package` and `update/release.json` in Tauri's app cache directory. Tauri resolves these directories for the OS and bundle identifier. [Desktop settings](../aqt-desktop/src-tauri/src/desktop.rs), [update cache](../aqt-desktop/src-tauri/src/updates.rs) |

The shared queue base is `<state>/spool/spool.jsonl` and the private
Egress base is `<state>/egress/spool.jsonl`. The original filenames
identify legacy queues. AQT uses `spool.<hash>.jsonl` for a trail-
or endpoint-scoped queue, and `spool.unassigned.jsonl` when identity
cannot be read. Refusal archives use the queue's stem plus
`.refused.jsonl`. Shared refusal archives live directly in
`<state>`. Egress keeps its archives next to its queues. Trail status
lists the archive paths without showing their original bytes.
[Queue paths and archives](../aqt-spec/src/aqt_evidence/sink.py),
[Egress spool](../aqt-egress/src/aqt_egress/records.py).

On POSIX, the default writer log, socket and private keys use private
file permissions. The Linux separate-user setup gives the writer
its own service account and can allow a reader group and client
identities. The installer uses `/etc/aqt/`, `/var/lib/aqt-trail/`
and `/run/aqt-trail/` by default. Windows relies on user-profile and pipe access controls.
[Separate-user recipe](../aqt-trail/docs/separate-user.md),
[installer](../aqt-trail/scripts/setup-system-user.sh),
[platform file controls](../aqt-spec/src/aqt_evidence/platform.py),
[pipe ACLs](../aqt-spec/src/aqt_evidence/pipes.py).

### 7.2 Files in or alongside a project

| Path | Purpose |
| --- | --- |
| `<project>/.claude/settings.json`, `.claude/settings.local.json`, `CLAUDE.md`, `AGENTS.md` | Claude integrations and the managed instructions block. |
| `<project>/.codex/hooks.json` | Codex's project hooks. Codex stores the ordinary run history in its own profile, outside this file. |
| `<project>/.aqt/change.toml` and `.aqt/egress.toml` | Project change policy and the Egress metadata flag. |
| `<git-dir>/aqt-change/` and the Git hooks directory | The per-repository ledger and optional `commit-msg` integration. Git resolves these directories for a worktree and can direct hooks through `core.hooksPath`. |
| `<project>/.sensei/<pair>/` | Writable advisor scratch in the Sensei sandbox. |
| `<pi-agent-dir>/extensions/aqt/` | Shared `index.js`, `projects.json` and `projects.json.lock` for pi's registered-project integration. |

[Project paths and installer](../aqt-cli/src/aqt_cli/project.py),
[Git paths](../aqt-change/src/aqt_change/gitio.py),
[Sensei sandbox](../aqt-sensei/src/aqt_sensei/sandbox.py),
[Egress metadata](../aqt-egress/src/aqt_egress/settings.py),
[Codex report scan](../aqt-ui/src/aqt_ui/views/codex_reporting.py).

Logs can contain names, paths, command arguments, output tails,
destination metadata and excerpts of untrusted content. Treat
quarantine originals, full-mode Egress objects and exported evidence
as data with their own access requirements. Tests and demos should
use disposable state outside the normal account locations. Recovery
archives keep the raw refused or unreadable lines for inspection.
[Trail import fields](../aqt-trail/src/aqt_trail/importers.py),
[session events](../aqt-ui/src/aqt_ui/activity_events.py),
[body store](../aqt-egress/src/aqt_egress/store.py),
[refused spool originals](../aqt-spec/src/aqt_evidence/sink.py),
[test isolation](../scripts/test_all.sh).

## 8. Security model

### 8.1 Boundaries and assumptions

AQT's normal setup is for a person and agents working on the same
machine. The agent may handle hostile input. The quality controls
aim to preserve evidence and bind decisions to particular content.
A process with the user's full account access may also have access
to the user's files and processes. The guard checks and local file
permissions are useful within those limits. Stronger controls come
from OS isolation, encrypted human keys, a separate writer account
and independent trust material.
[October 2026 security review](security-review-2026-10.md#limits-that-remain),
[human check](../aqt-spec/src/aqt_evidence/session.py),
[separate-user mode](../aqt-trail/docs/separate-user.md).

- **Agent context.** Environment markers, process ancestry and request
  peer checks are heuristic. A same-user process can have a misleading
  ancestry. Role claims and hook reports require independent evidence
  for decisions that depend on them.
- **Signer bootstrap and recovery.** The first enrolment is trusted
  on an empty store. An unsigned lost-key revocation can remove
  rights. If all active keys are revoked, a later enrolment can
  re-bootstrap and count. The registry check reports that state and
  preceding unsigned revocations. Evidence arriving through a spool
  gets its writer time when drained, which can affect enrolment and
  signing order.
- **Web page.** The one-time link belongs to the intended browser
  session. The HTTP peer guard can refuse writes and the signing
  sheet binds them to shown data. A same-user process may be able to
  read a private login page or drive the browser. The passphrase
  is still required for signed decisions. Trail observations for UI
  decisions name the submitting service. The UI log has its own
  peer diagnostics.
- **Workflow files.** Quarantine's journal, the Change ledger and
  plain evidence are local mutable files. Dropping later journal
  entries can affect state derived from them. A pinned trail copy
  can confirm an individual Change receipt. The gate still relies on
  local record selection and ordering. Ignored build output can
  influence a check. `gate --rerun` executes in the current tree.
  A recorded approval or closure provides only the guarantees of the
  store that recorded it unless it also carries a verified statement.
- **Masking.** The session journal applies pattern-based masking to
  arguments before appending event and update rows. Trail hook and
  import excerpts use the same matcher family. Patterns cover obvious
  credentials such as quoted shell values, password flags and
  assignments. The macOS Claude Code sign-in value is also scrubbed
  from the launcher journal. File differences, unrecognized formats,
  archived originals and stored bodies can still contain private data.

[Enrolment](../aqt-signoff/src/aqt_signoff/enrolment.py),
[quarantine journal](../aqt-quarantine/src/aqt_quarantine/store.py),
[Change receipt lookup](../aqt-change/src/aqt_change/ledger.py),
[HTTP request guard](../aqt-ui/src/aqt_ui/guard.py),
[argument masking](../aqt-trail/src/aqt_trail/importers.py),
[journal masking](../aqt-ui/src/aqt_ui/activity.py),
[review findings and limits](security-review-2026-10.md#limits-that-remain).

### 8.2 Evidence protection and independent copies

Pinning the service public key helps identify a replacement writer.
Each checked signature and chain link binds the record as stored.
In user mode, a process that can read the service private key and
change all local evidence can re-sign a rewritten log. A separately
held head or export can expose a rewrite or truncation that affects
the retained history. A CA-verified RFC 3161 token binds the
timestamped head when the verifier has that token. If its only copy
can be removed with the trail, its absence cannot establish which
history was lost. Keep the token, head or bundle outside the account
that can rewrite the log when this matters. On Linux, separate-user
mode can keep the service key and log outside the agent's own
permissions. A peer allowed to append can still submit a false claim.
[Verification](../aqt-trail/src/aqt_trail/verify.py),
[export format](../aqt-trail/src/aqt_trail/export.py),
[separate-user mode](../aqt-trail/docs/separate-user.md),
[security review](security-review-2026-10.md#limits-that-remain).

### 8.3 Observation and 0.5.0 limits

- **Linux and macOS.** Coverage applies to the observed launch's
  resources and to the named sources. Sampling, polling, missing
  metadata and proxy gaps limit what can be reconstructed. Open
  records show that a file was opened.
  File scans and program records give no account of what a modified
  file does when executed after the session. Agent activity on other
  machines or services is outside local observation.
- **Windows.** The setup box probe can report observation unavailable
  even when the Windows launcher can start a Job Object session.
  This matches the 0.5.0 known limit. Job membership supports
  recording and cleanup. Full filesystem and network isolation
  is unavailable.
- **pi.** The 0.5.0 changelog lists a startup limit for pi sessions
  started by AQT. Those sessions skip the project's own
  `.pi/settings.json`. Registration for a separately started pi
  uses `projects.json` as described in section 6.5. The macOS pi probe uses real pi
  against a stand-in model. A person's macOS pi session remains
  unverified in the changelog.
- **Reporting coverage.** Hook-based sessions can miss events when
  hooks are disabled, the tool uses another path or a report fails.
  Refusal of a named path through a harness policy and an OS grant
  are separate checks. An Activity session may have a mixture of
  reported, matched and unmatched events.
- **Network.** Activity records connection metadata and passes TLS
  through. Standalone Egress can inspect eligible traffic and is
  subject to its proxy boundary and pass-through rules. Neither
  determines whether an otherwise allowed transfer was appropriate
  for the task.
- **Updates and downtime.** The desktop checks GitHub when the updater
  is configured. An agreed update can change the bundled recorder
  and CLI while a background writer or hook command still uses the
  previous version. The 0.5.0 release notes advise ending agent work
  before updating because tool reporting can be interrupted.

[Public network scope](../README.md),
[0.5.0 known limits](../aqt-cli/CHANGELOG.md#050--2026-12-17),
[setup probe](../aqt-ui/src/aqt_ui/box_setup.py),
[session observations](../aqt-ui/src/aqt_ui/activity.py),
[tool matching](../aqt-ui/src/aqt_ui/activity_reports.py),
[pi acceptance probe](../aqt-egress/tests/test_activity_pi.py),
[proxy implementation](../aqt-egress/src/aqt_egress/proxy.py),
[desktop updater](../aqt-desktop/src-tauri/src/updates.rs).

The October review describes the earlier threat model and the fixes
checked then. It also lists remaining issues, including detaching
from a recognizable agent ancestry, unsafe assumptions about
same-user files, and the evidence required for replay and
truncation checks. Treat this report as historical review evidence.
The 0.5.0 sandbox and updater have separate code and test coverage.
[Review scope and status](security-review-2026-10.md),
[0.5.0 UI changelog](../aqt-ui/CHANGELOG.md#050--2026-12-17),
[desktop workflow](../.github/workflows/desktop.yml).

## 9. Testing, build and release

### 9.1 Test layout and local commands

Each package's `tests/` uses pytest. Fixtures isolate the config,
state and worktree or harness input. The evidence suite checks
canonical bytes, schema compatibility, vectors and signature behavior.
Trail tests exercise the real writer, gaps, verification, key trust and
Windows pipes. The workflow suites test state transitions and their
records. UI tests exercise HTTP, stdio, project setup, decision binding,
navigation and coverage display. The JS extension has a Node harness
test in Trail. Egress has tests for the proxy, real boxes, program and
read tracing, launcher cleanup and the observed pi probe.
[Spec tests](../aqt-spec/tests),
[Trail tests](../aqt-trail/tests),
[extension test](../aqt-trail/tests/test_pi_hook.py),
[UI tests](../aqt-ui/tests),
[Egress tests](../aqt-egress/tests).

```bash
scripts/test_all.sh                  # all packages, integration demo and release-script tests
scripts/test_all.sh aqt-trail        # one package
scripts/test_all.sh aqt-egress aqt-ui
```

The runner uses uv to create missing per-package virtual environments.
It uses temporary home, config, state and runtime paths and clears
AQT overrides for test commands. It skips aqt-egress if the interpreter
is older than 3.12. Failure to find a usable interpreter is a test
failure, as is failure to create the full run's demo and script test
environment. On Windows use Git Bash, with `Scripts/python.exe` in the
environments. `AQT_TEST_FULL_LOG=1` prints a failing suite's full
log. Running the script with package names selects those suites.
Run a narrower pytest selection from the package environment while
keeping the fixture-based isolation. Some integration cases require
an installed sandbox, terminal host, Git Bash, Node or pi, according
to their fixtures. [Suite runner](../scripts/test_all.sh),
[test fixtures](../aqt-egress/tests/conftest.py),
[Sensei tests](../aqt-sensei/tests),
[demo assertions](../examples/demo/test_demo.py),
[release script tests](../scripts/tests/test_release_scripts.py),
[CI helper regression tests](../scripts/tests/test_ci_checks.py).

`examples/demo/run_demo.py` is a synthetic workflow through the
trail, signer, quarantine, change, validation and CAPA paths. Its
sample outputs are explanatory artifacts. The demo also runs as a
test of interfaces between packages. The macOS Egress suite has a GitHub Actions-only
internet reachability check in addition to the local test server
cases. [Demo driver](../examples/demo/run_demo.py),
[sample output](../examples/demo/sample-output/README.md),
[macOS Egress tests](../aqt-egress/tests/test_box_macos.py).

### 9.2 CI matrix and what the probes check

The root [ci.yml](../.github/workflows/ci.yml) runs on pushes and
pull requests. It has package test jobs and separate packaging,
clean-install and dependency audit jobs.

| Job | Runtime and coverage configured in the workflow |
| --- | --- |
| Linux package suites | Ubuntu's `ubuntu-latest` runner on Python 3.11, 3.12 and 3.13, plus Ubuntu 24.04 on 3.12. CI installs box and test tools and runs AQT's fixed admin script. The stock 24.04 job leaves strace for that script to install. |
| Linux native arm64 | Ubuntu 24.04 on 3.12, Egress and UI suites. The workflow checks JUnit results for the required terminal ioctl, observed-session and Linux read/mount cases and fails if those cases were absent or skipped. |
| macOS | Intel macOS runner on 3.12. Package suites include real Seatbelt launcher tests, prepared Codex hooks and observed pi. The workflow uploads session evidence from the Activity acceptance test. |
| Windows | Windows runner on 3.12 with LF checkout and UTF-8. Git Bash runs the suites and demo. Windows Activity tests exercise job and recorder behavior, and the workflow uploads a recorded session. |
| Packaging and dependency checks | Distribution build with strict Twine check, installed-wheel smoke check and a third-party `pip-audit` job. |

The observed pi test starts the actual pi executable with a local
stand-in for the model. It exercises a shell tool, a protected read
refusal, the journal and matching hook evidence in a plain file sink.
On Linux it also checks a link to the observed child program.
CI installs the pinned pi package (1.8.0) for supported runners
and sets `PI_TEST_PATH`. With that variable set, a missing
pi or Node.js, or a Node version below 22.21, **fails** the fixture.
Without it, the same prerequisites can cause a local skip. The
Linux Activity prerequisite also fails on GitHub Actions when the
box is unavailable. macOS Activity acceptance uses stand-in Claude
Code and Codex processes with the real Seatbelt launcher. The Windows
package suite checks Job Object recording behavior. These probes
exercise recorder and integration behavior without a model vendor's
live login. CI passed on the 0.5.0 release tree.
[Observed pi probe](../aqt-egress/tests/test_activity_pi.py),
[Linux box acceptance](../aqt-egress/tests/test_box.py),
[macOS Activity acceptance](../aqt-egress/tests/test_activity_macos.py),
[Windows Activity acceptance](../aqt-ui/tests/test_activity_windows.py),
[CI jobs](../.github/workflows/ci.yml).

### 9.3 Package build and desktop artifacts

| Script | Responsibility |
| --- | --- |
| [check_versions.py](../scripts/check_versions.py) | Checks one version across the Python distributions, Tauri and Cargo manifests and versioned citation metadata. With `--tag`, checks that the supplied tag string is `v<version>` and that the versioned citation has a release date. |
| [build_dist.sh](../scripts/build_dist.sh) | Builds from a temporary `git archive HEAD` copy. Rewrites package README links for the revision, builds sdists and wheels with `uv build --no-sources` and runs `twine check --strict`. |
| [clean_install_check.sh](../scripts/clean_install_check.sh) | Builds packages or takes the wheels in `--dist <directory>`. Checks the directory, interpreter and wheel count before installing the wheels into a fresh environment outside the checkout. Checks module and executable locations and runs CLI smoke commands, vectors, status and the integration demo test. |
| [release_notes.py](../scripts/release_notes.py) | Collects the requested version's section from each of the eleven Python package changelogs. The desktop changelog is maintained separately. A manual dry run can allow sections marked unreleased. |
| [desktop_release.py](../scripts/desktop_release.py) | Checks asset filenames for the release version, signs the update files present when the signing secret is available, creates `latest.json` and writes `SHA256SUMS`. |
| [test_all.sh](../scripts/test_all.sh) | Runs isolated package suites, with demo and release-helper tests for the full selection. |

The one-version rule keeps the suite at one version. Python package
metadata and module versions, supported internal dependency ranges,
the desktop metadata and its lockfiles, changelogs and `CITATION.cff`
are updated together. The version checker covers the distribution and
desktop manifests listed above. Maintainers align the remaining version strings separately.
[Version check implementation](../scripts/check_versions.py),
[release instructions](../RELEASING.md),
[desktop package metadata](../aqt-desktop/package.json),
[citation metadata](../CITATION.cff).

Root [desktop.yml](../.github/workflows/desktop.yml) runs on branch
pushes and pull requests or as a called workflow. It freezes a
Python core per target. The smoke checks start the shell and require
a core response and a page response, with a successful structured
result. They run cold and warm starts and check that the bundled
CLI works. Linux builds x86_64 AppImage and Debian packages and
tests both after extraction under Xvfb. Linux also runs the locked
Rust unit tests in release mode. macOS builds native arm64 and
Intel DMGs and `.app.tar.gz` update archives, checks the ad-hoc
app signature and tests the app copied from the mounted DMG.
Windows builds an x64 per-user NSIS installer and tests install,
CLI visibility from PATH and Git Bash, launch and uninstall. The
smoke scripts fail on a missing or failed result. Windows also
checks the uninstaller's result and removal of the install entry,
CLI and PATH registration. The release packaging currently has no
Apple Developer ID or Windows publisher certificate.
[Bundle configuration](../aqt-desktop/src-tauri/tauri.bundle.conf.json),
[Linux and macOS smoke script](../aqt-desktop/scripts/smoke.sh),
[CI helper regressions](../scripts/tests/test_ci_checks.py),
[macOS build](../aqt-desktop/scripts/build-macos.sh),
[Windows smoke script](../aqt-desktop/scripts/smoke-windows.ps1).

The Windows upgrade job uses the published 0.4.0 installer as a
baseline. It exercises the updater's NSIS invocation, manual
reinstall and helper-failure cancellation. The probes include a
running writer, a stand-in session, locked files, refusal to move
an unrecognized runtime, and preservation of disabled task state.
The successful upgrade checks the result against a fresh install,
checks the runtime package versions and verifies a single trail
across the old and new writer starts. This job exercises the installer
handoff. Update download and signature checks are separate code paths.
[Windows update probes](../aqt-desktop/scripts/smoke-windows-update.ps1),
[desktop workflow](../.github/workflows/desktop.yml),
[updater](../aqt-desktop/src-tauri/src/updates.rs).

### 9.4 Release, updater assets and Zenodo

Root [release.yml](../.github/workflows/release.yml) is triggered by
a `v*` tag push or by manual dispatch. The build job checks the
version and aggregates the Python package notes. The verify job
installs Python 3.12 explicitly and checks the built wheels in a
fresh environment. The desktop workflow supplies the packaged
installers. The release job waits for verification and the collected
release files, then creates the GitHub release for the existing tag.
Manual dispatch produces release artifacts for inspection.
The TestPyPI and PyPI jobs are gated on repository variable
`PUBLISH_PYPI` being `true`. The current release instructions
keep PyPI off. If enabled, the configured sequence uses TestPyPI and
its smoke check before production publishing on a tag, with that
job assigned to the `pypi` environment. Live repository variables
and environment approval settings were outside this source review.
[Workflow](../.github/workflows/release.yml),
[release procedure](../RELEASING.md).

The release-files job alone receives the private updater credentials
from the repository's secret store. It uses the Tauri signer to sign
the AppImage, Debian package, macOS update archives and NSIS installer
present in the staging folder for the requested application version.
The DMGs are install downloads. The script checks the
signature key identifier against the public configuration. The
manifest contains the version and each target's asset URL and
signature. It is the asset and version that are signed. The app
checks both during download and installation. A keyed tag build
fails if the signing secret is missing. The manifest lists signed
assets found in staging. If there are no signatures, the script can
produce installers and checksums without a manifest and omits the
macOS update archives. It keeps the DMGs.
[Release signing](../scripts/desktop_release.py),
[updater](../aqt-desktop/src-tauri/src/updates.rs),
[workflow job](../.github/workflows/release.yml).

The release procedure uses the Zenodo GitHub integration to archive
the tagged source. The installers and wheels are GitHub assets.
`CITATION.cff` contains the release metadata and the concept DOI
`10.5281/zenodo.24183902`. A version DOI identifies a particular
archive. The concept DOI identifies the series. The 0.5.0 release
has 31 GitHub assets, its `latest.json` names five signed update
targets, and Zenodo archived it as version DOI
`10.5281/zenodo.25329943`.
[Citation metadata](../CITATION.cff),
[Zenodo release procedure](../RELEASING.md#one-time-setup-owner-zenodo).

### 9.5 Evidence for this guide

The local `v0.5.0` tag resolves to `f538b8c`.
`python3 scripts/check_versions.py --tag v0.5.0` returned `0.5.0`.
`python3 scripts/release_notes.py 0.5.0` collected eleven Python
package sections. The desktop changelog has its own dated section.
[Version check](../scripts/check_versions.py),
[release notes helper](../scripts/release_notes.py),
[desktop changelog](../aqt-desktop/CHANGELOG.md#050--2026-12-17).

On Linux with Python 3.12, 18 selected pytest cases passed using
temporary account and AQT state. They checked held-queue status,
offline drain and writer identity, export paths, session-end proof
recovery and acceptance, a simulated Windows header sharing error,
masked command matching, presumed links and CAPA rebuild.
[Held-queue tests](../aqt-spec/tests/test_held_spool_status.py),
[Trail routing](../aqt-trail/tests/test_trail_target.py),
[export tests](../aqt-trail/tests/test_alcoa_export.py),
[session proof tests](../aqt-ui/tests/test_rare_pages.py),
[Activity tests](../aqt-ui/tests/test_activity.py),
[CAPA recovery tests](../aqt-capa/tests/test_rebuild.py).

On 18 December 2026 the released Linux AppImage updated itself from
0.4.0 to 0.5.0 in an isolated test, and the log verified over records
from both versions. Live harness and Keychain behavior, OS service
installation and update delivery on macOS and Windows remain
unconfirmed by a person in this review. The platform and installer coverage above describes checked-in
test source and workflow definitions.

## 10. Developing and extending the suite

### 10.1 Development setup

Use Git, uv and a supported Python. Python 3.12 can run the Egress
extra as well as the other packages. Editable installs resolve the
packages from the checkout. For an umbrella development environment
with all eleven packages, run these from the repository root.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python \
    -e 'aqt-spec[schema]' -e aqt-trail -e aqt-signoff -e aqt-change \
    -e aqt-quarantine -e aqt-sensei -e aqt-validate -e aqt-capa \
    -e aqt-ui -e aqt-egress -e 'aqt-cli[egress]'
.venv/bin/aqt --help
```

On Windows use `.venv/Scripts/python.exe` and the matching
`aqt.exe` path. With Python 3.11 omit Egress and install
`aqt-cli` without `[egress]`. Use a disposable config and
state area for development workflows that change files or start a
service. Select both the trail metadata and the writer endpoint in that
area when exercising delivery or spool recovery. Run service-install
tests on disposable machines. For routine tests use the fixtures and
script in section 9.
The clone, wheel install and desktop use the same CLI and core entry
points. [Install metadata](../aqt-cli/pyproject.toml),
[Egress metadata](../aqt-egress/pyproject.toml),
[contribution guide](../CONTRIBUTING.md).

For the shell, install Node, Rust, the OS webview build prerequisites
and uv. From `aqt-desktop/`, `npm ci` installs the locked tooling.
`npm run build:debug` builds an unbundled app that can point at a
development core through `AQT_CORE`. `core/build.sh` builds the
frozen runtime. `scripts/build-linux.sh` builds in an Ubuntu
container, `scripts/build-bundles.sh` is the Linux or Windows
native build and `scripts/build-macos.sh` builds the current Mac
architecture. Platform-specific smoke commands live beside those
scripts. The standalone SSH end-to-end harness uses a disposable
server container. [Desktop scripts](../aqt-desktop/package.json),
[desktop build and smoke instructions](../aqt-desktop/README.md),
[frontend copy](../aqt-desktop/scripts/sync-frontend.mjs).

### 10.2 Conventions for changes

- Start from the CLI parser, public Python facade or `Core.handle`
  for a user's real entry point. Global options and exit conventions
  vary by command. Check the relevant parser and the harness
  adapter when changing either.
- Keep the evidence envelope stable. For a new shared record type,
  update the specification, payload schema generator and registry.
  Add vectors or a focused test when changes affect canonical bytes,
  trust or cross-tool interpretation. The existing tooling builds
  schemas, vectors and catalogue data in the spec tree.
- Use `new_record()` and the existing sink for new evidence producers.
  Keep the original ID and content when retrying. When adding a reader
  or spool path, decide whether it needs stored, trail-bound or explicitly
  adopted evidence. A session proof and the journal it covers have
  separate ownership.
- Normalize an importer into `Session` and `Event`, then build
  `trail.import` records through `to_records`. A source hash
  should identify the specific input and event. Keep normal input
  and output payloads out of the trail except for the configured
  masked excerpts.
- A detector plug-in registers in `aqt.detectors`. It returns an
  integer score in parts per million and evidence spans following
  the detector contract. The qualification runner and Quarantine
  can consume the same plug-in and thresholds file.
- Keep the browser and desktop frontend in `aqt-ui/src/aqt_ui/static/`.
  The Tauri build copies those files. When adding a write route,
  use the core's mutation and decision checks. Carry the viewed hash
  or version into decision handlers that bind to content. Follow the
  existing message-code and English/German translation pattern.
- Keep local tests isolated. Use the existing fixtures for temporary
  account folders, simulated peers, stand-in agents and local model
  servers. Keep regulatory catalogue text in the catalogue sources
  and cite the underlying clause.

[Spec generation](../aqt-spec/scripts),
[record construction](../aqt-spec/src/aqt_evidence/record.py),
[evidence sinks](../aqt-spec/src/aqt_evidence/sink.py),
[session journal](../aqt-ui/src/aqt_ui/activity.py),
[import contract](../aqt-trail/src/aqt_trail/importers.py),
[detector contract](../aqt-quarantine/docs/detectors.md),
[frontend integration](../aqt-desktop/scripts/sync-frontend.mjs),
[message codes](../aqt-spec/src/aqt_evidence/messages.py),
[UI translations](../aqt-ui/src/aqt_ui/static/i18n.js),
[API guards](../aqt-ui/src/aqt_ui/core.py),
[contribution guide](../CONTRIBUTING.md).
