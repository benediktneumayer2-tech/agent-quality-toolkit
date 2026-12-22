# Changelog

## 0.5.1 — 2026-12-22

- **Security.** Reading reverted commits from a project's history no longer uses the project's own Git configuration, which could name a program to start.

## 0.5.0 — 2026-12-17

- Concurrent commands allocate distinct case IDs. The index reports conflicting evidence for a case.
- A rebuild keeps the existing index if a configured evidence source is missing or indexed evidence would disappear, including when you pass explicit sources. The missing case, action or record is reported and the command exits with status 2. A fresh `--db` lets you build a deliberately narrower index. Auto-discovery can still create a first index.
- When a case's opening record is held back, an automatic rebuild keeps the index and shows the spool path if it finds it. For a former socket it shows only the case number. Use `aqt-trail status --json` to find the held path.

## 0.4.0 — 2026-12-04

- `[approval].allow_self_approval` defaults to `true`. One person can approve their own corrective action.
- `investigation_choices()` and `Capa.check_investigation` expose and check the investigation fields. Empty whys and root causes are refused.
- `action_choices()` and `Capa.check_plan` expose and check the corrective-action fields. `Capa.implement` can bind the decision to the expected file hash and takes a reason for a person's implementation (`action implement --reason`).

## 0.3.1 — 2026-12-01

- Version bump only, to match the other AQT packages.

## 0.3.0 — 2026-11-14

- Packaging: released at 0.3.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.3,<0.4`.
- The configuration folder comes from `aqt_evidence.platform` (unchanged on Linux).

## 0.2.0 — 2026-11-13

- Packaging: released at 0.2.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.2,<0.3`; the licence is an SPDX expression with the licence files in the package (PEP 639).
- Message codes (`aqt_evidence.Text`, English unchanged) on candidate titles (`capa.candidate.<rule>`; the stored
  title stays the English text), effectiveness reasons (`capa.effectiveness.*`) and the accept, dismiss and close
  errors (`capa.blocked.*`, `capa.error.*`, `capa.refused.not_human`).
- Security fix: with aqt-signoff installed, an approval counts only from signatures that verify. Independence
  (the implementer is excluded unless `allow_self_approval`) and the `approved` policy are checked on exactly
  those signatures, and `by`, `at` (the signed time) and `record` name the signature that completed the
  approval, plus `signers`. An unverified record claiming another signer no longer combines with a valid
  self-approval, and an aqt-signoff error (for example an unreadable registry) is `signature-not-valid`, never
  an approval.
- README: the threat model states that accept, dismiss, classify, investigation, recorded approval, cancel,
  extend and close are unsigned, and that `rebuild` replays a forged closure.
- Global options (`--json`, `--config`, `--db`, `--evidence`, `--root`, `--repo`) are accepted before or after
  the subcommand, as in aqt-trail, aqt-quarantine and aqt-validate.

## 0.1.0 — 2026-10-21

First MVP.

- `scan`: deviation candidates from aqt evidence (quarantine, change receipts/finish/review, `*.refused`, trail review findings, unknown action outcomes) and reverted git commits; idempotent.
- Human-gated candidate accept/dismiss, manual deviations, classification with recurrence links (lexical similarity in ppm).
- Structured investigations (5-Whys, Ishikawa 6M, root cause); agent drafts.
- Hash-bound corrective/preventive actions on agent control files; recorded human approval or aqt-signoff signature (verified via `aqt_signoff.is_approved` when installed).
- Effectiveness checks (`no-recurrence` over sessions/days) with honest `pending` states; window extensions; gated closure.
- Trend report (Markdown/JSON); rebuildable SQLite index; `capa.refused` records via the shared `aqt_evidence.require_human()`.
