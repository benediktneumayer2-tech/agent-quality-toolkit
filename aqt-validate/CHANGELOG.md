# Changelog

## 0.5.1 — 2026-12-22

- **Security.** Building reviewer cases from a repository no longer starts programs named in the repository's own Git configuration; a repository that names one is refused.

## 0.5.0 — 2026-12-17

- Reports describe how AQT supports quality-management practices and your responsibility for validating your own system for its intended use.

## 0.4.0 — 2026-12-04

- `waiting_runs(records, state_dir)` lists the test runs that wait for a decision, from the evidence (the newest issued
  test report per subject and kind that no qualification decided), with their folders in AQT's runs folder;
  `run_problems` says why a run cannot be decided (with message codes). `qualify` takes `guard` (an app's own human
  check) and `expected_report_sha256` (another report raises `RunChanged`, nothing is recorded), and refuses a run
  whose protocol is not the one locked for its subject now.

## 0.3.1 — 2026-12-01

- Version bump only, to match the other AQT packages.

## 0.3.0 — 2026-11-14

- Packaging: released at 0.3.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.3,<0.4`.
- The configuration folder comes from `aqt_evidence.platform` (unchanged on Linux).

## 0.2.0 — 2026-11-13

- Packaging: released at 0.2.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.2,<0.3`; the licence is an SPDX expression with the licence files in the package (PEP 639).
- Reports cite only catalogue IDs that exist: `annex22-2025d:6.2` and `annex22-2025d:10` instead of
  sub-clauses that the catalogue groups, and `iso9001-2015:7.1.5` instead of 7.1.5.1/7.1.5.2.

## 0.1.0 — 2026-10-21

First MVP.

- Statistics (standard library): exact Clopper–Pearson bounds (two- and one-sided), AUROC with ties, Fleiss' kappa, nearest-rank percentiles, minimum n for a zero-failure bound.
- Data: generic JSONL format, loaders for BIPIA, InjecAgent, LLMail-Inject exports and AgentDojo (ast), payload composition into benign hosts, session/goal-disjoint hash splits with an overlap check.
- Detector validation: protocol and lock, command/callable/plugin/score-file adapters, max-rank "any" and `at_least` band calibration, contamination registry, criteria with inconclusive detection, Markdown/HTML report, `thresholds.json` (shared schema, ppm).
- Reviewer qualification: seeded defects from fix commits, clean diffs and user defects; snapshot runner with cache and error accounting; location matching; detection, false-alarm, agreement and kappa metrics.
- Human-only qualification (`aqt_evidence.require_human`, refusals recorded) and `check` with configuration, thresholds, expiry and drift triggers.
- The configuration hash, thresholds file and report use the detector that actually runs: a plug-in's loaded version (a pinned protocol version must match), command/callable code hashes. `--json` works before or after the subcommand.
- Records: `validate.run`, `validate.report`, `validate.qualification`, `validate.requalification`, `validate.refused`.
