# Agent Quality Toolkit overview

Agent Quality Toolkit (AQT) helps a person see what a coding agent did,
keep evidence of the work, and decide when to release content, approve
a change or authorize an action. This page covers the 0.5.0 preview,
released on 17 December 2026, and its security fix 0.5.1. [Release metadata](../CITATION.cff),
[technical documentation](technical-documentation.md).

Agent Quality Toolkit supports quality-management practices. You are responsible for validating your own system for its intended use and meeting applicable GMP, GDP, 21 CFR Part 11 and EU Annex 11 requirements.
[Scope statement](../aqt-spec/crosswalk.md).

## What the toolkit does

- **Observe a session.** Sessions brings together reports from the agent's
  tools and observations about programs, files and connections. Keeping the
  sources visible helps a reviewer see which parts of an account AQT could
  corroborate. [Session sources](technical-documentation.md#62-what-counts-as-an-observed-session).
- **Keep evidence.** The Trail writer links and signs accepted records.
  Log can verify and export that trail. A separately kept signed head helps
  a reviewer check that previously recorded history is still present.
  [Checkpoints and exports](technical-documentation.md#34-checkpoints-timestamps-and-exports).
- **Review and decide.** Quarantine can hold suspect tool output for review.
  Change records checks against a plan. Signoff binds an approval to exact
  content. The optional Quality process adds deviation and corrective-action
  tracking, qualification of detectors and reviewers, and periodic log
  reviews. [Package internals](technical-documentation.md#5-package-internals).

## How the parts fit

```mermaid
flowchart LR
    H["Claude Code, Codex and pi"] --> A["Hooks and Activity recorder"]
    A --> J["Local session journal"]
    A --> R["Common evidence format"]
    W["Quality tools"] --> R
    R --> T["Trail writer and log"]
    T --> P["Python UI core"]
    J --> P
    W --> P
    P --> UI["Desktop or local browser"]
```

The desktop wraps the same frontend and Python core used by the local
browser. It can also open a core on another machine over SSH. The
`aqt` command runs the same workflow packages from a terminal.
[Architecture](technical-documentation.md#1-overview-and-architecture),
[desktop and SSH](technical-documentation.md#512-aqt-desktop).

## Using AQT

1. Install AQT and a supported harness. In the desktop app, complete
   Welcome and connect a folder under **Projects** to set up its reporting
   integration. For a terminal installation, use `aqt setup` and
   `aqt project init`. [Quick start](../README.md#quick-start),
   [project connection](technical-documentation.md#61-project-setup-and-connect).
2. Start a harness from **Sessions** to use the platform recorder. If you
   start a harness from your own terminal, its installed hooks or pi
   extension can still report tool activity. [Harnesses and recorders](technical-documentation.md#6-project-connection-harnesses-and-observed-sessions).
3. Check observation coverage in **Sessions**, handle pending decisions
   in **Overview**, and verify or export evidence from **Log**.
   Enable **Change checks** for a project or **Quality process** for
   the extra workflows when needed. [App views and options](technical-documentation.md#511-aqt-ui).

## Observed session flow

```mermaid
flowchart TD
    Start["Start an observed session"] --> P["Platform recorder launches the harness"]
    P --> O["Observe programs, files and connections"]
    P --> H["Receive harness reports"]
    O --> J["Write the local journal"]
    H --> J
    H --> E["Send tool evidence to the trail"]
    J --> F["Save and send the final journal hash"]
    F --> S["Sessions checks the hash against the trail"]
    J --> S
```

Sessions shows **Waiting for acceptance** if the end proof is queued.
The trail can accept it later using the same record ID. The session
journal stays on the recorder's machine and outside trail exports.
[Session proof and recovery](technical-documentation.md#62-what-counts-as-an-observed-session).

## Evidence write and verification flow

```mermaid
flowchart LR
    P["Tool creates a record"] --> S{"Evidence sink"}
    S -->|"Writer accepts"| W["Append a signed chain record"]
    S -->|"Temporary failure or trail mismatch"| Q["Keep the record in a spool"]
    Q -->|"Matching drain or confirmed adoption"| W
    S -->|"Plain file sink"| F["Append JSONL"]
    W --> B["Export a trail bundle"]
    W --> V["Verify trail evidence"]
    B --> V
    T["Independent key and head copies"] --> V
```

Use **Settings → Recording** or `aqt trail status --json` to see queues
held outside the selected trail. Confirm the destination before adopting
a held file. [Routing and adoption](technical-documentation.md#3-writing-and-storing-evidence).

## Desktop update flow

```mermaid
flowchart LR
    C["Check the GitHub release manifest"] --> O["Offer a newer version in Settings"]
    O --> A["Person agrees to install"]
    A --> D["Download and verify the update"]
    D --> S["Stage it in the app cache"]
    S --> V["Verify again on the next launch"]
    V --> I["Install before starting the core"]
```

This flow uses the updater key built into the app. On Windows the
installer pauses the writer task and can ask the person to close a
running session before it replaces the runtime. [Update behavior](technical-documentation.md#512-aqt-desktop),
[release pipeline](technical-documentation.md#94-release-updater-assets-and-zenodo).

## Preview limits

| Platform | Observed starts and coverage |
| --- | --- |
| Linux | Claude Code, Codex and pi in a bubblewrap box. File opens are recorded by default. |
| macOS | Claude Code, Codex and pi in a Seatbelt box. Short-lived programs can be missed. File opens are outside its coverage. Boxed Claude Code uses an AQT-managed sign-in token in the Keychain. |
| Windows | Claude Code and pi in a Job Object. Program, file-change and connection coverage is partial. Jobs leave filesystem and network access to the user's account. Codex project hooks can report ordinary sessions. |

Coverage also depends on the launcher and the working hooks. Sessions
started by AQT skip the project's own `.pi/settings.json`. Activity's
network view shows connection metadata. Standalone Egress can inspect
eligible traffic, with no task-specific transfer policy in this release.
The shipped Quarantine thresholds are uncalibrated. Tasks such as adding
signers, configuring policies and locking qualification protocols still
use the CLI or settings files.
[Coverage and limits](technical-documentation.md#83-observation-and-050-limits),
[optional workflows](technical-documentation.md#5-package-internals).

## Developing and testing

Start from the `v0.5.1` source. Use Python 3.12 for a development
environment that includes Egress. The package checks and the offline
demo use isolated test state. Use `scripts/test_all.sh <package>` for a
focused suite and start at the CLI handler or UI route for the behavior
you are changing. [Development setup](technical-documentation.md#10-developing-and-extending-the-suite).

CI is configured to exercise the record format, writer, workflow tools
and platform recorders. Its pi probe runs the real executable against a
local model stand-in. The desktop jobs check cold and warm starts of
packaged apps, plus Linux Rust tests and Windows upgrade and cancellation
scenarios. CI and the release workflow passed on the 0.5.0 release tree.
On 18 December 2026 the released Linux AppImage updated itself from 0.4.0
to 0.5.0 in an isolated test, with the log verified over records from both
versions afterwards. Updates delivered on macOS and Windows are not yet
confirmed by a person.
[Test and release coverage](technical-documentation.md#9-testing-build-and-release).
