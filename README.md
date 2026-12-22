<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/aqt-lockup-horizontal-dark.svg">
  <img alt="AQT, Agent Quality Toolkit" src="docs/brand/aqt-lockup-horizontal.svg" width="340">
</picture>

# AQT
See what your coding agent really does. Stay in control. Keep the proof.

AQT can start Claude Code and pi on Linux, macOS and Windows, and Codex on Linux and macOS. AQT observes the session from outside, with a sandbox on Linux and macOS.
- **See.** Inspect the programs, files and connections AQT observed. The table below describes the coverage on each platform.
- **Control.** You decide what the sandbox may read, write and reach. With Claude Code, AQT can hold suspicious web results for your decision. You can stop sessions that AQT starts.
- **Prove.** AQT writes session proofs and signed decisions to a verifiable trail. Keep a signed head copy off the machine or use a trusted time stamp to check the history up to that point for later rewrites or truncation.

One app, set up by clicking. AQT draws on GMP record-keeping to show who did what and when. Your procedures, training and validation of your own process remain your responsibility.

[Start your first observed session](#quick-start) · [See platform coverage](#what-aqt-observes-on-each-platform)

[![ci](https://github.com/benediktneumayer2-tech/agent-quality-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/benediktneumayer2-tech/agent-quality-toolkit/actions/workflows/ci.yml) ![python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue) ![licence](https://img.shields.io/badge/licence-Apache--2.0%20%2F%20CC%20BY%204.0-green) ![status](https://img.shields.io/badge/status-0.5.0%20preview-orange) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24183902.svg)](https://doi.org/10.5281/zenodo.24183902)

## Quick start

1. **Install the app.** Download the installer for your system. The app includes the `aqt` command and needs no separate Python install. You need Claude Code installed to follow this walkthrough. [AQT 0.5.1 downloads](https://github.com/benediktneumayer2-tech/agent-quality-toolkit/releases/tag/v0.5.1).

   - **Linux (x86_64).** On Debian or Ubuntu, run `sudo apt install ./aqt-desktop_0.5.1_amd64.deb`. On other distributions, make `aqt-desktop_0.5.1_amd64.AppImage` executable with `chmod +x` and open it. Install `bubblewrap` and `strace` with your package manager for observed sessions. On Ubuntu 24.04 and later, click **Allow** when AQT offers to set up session observation, then approve the one-time administrator prompt. This gives AQT's bubblewrap helper its own AppArmor rule.
   - **macOS 12 or later.** Open `aqt-desktop_0.5.1_arm64.dmg` (Apple silicon) or `aqt-desktop_0.5.1_x86_64.dmg` (Intel) and drag **Agent Quality Toolkit** into **Applications**. The app lacks an Apple Developer ID signature. To open it after the first warning, click **Done**, then go to **System Settings → Privacy & Security → Open Anyway** and confirm. On macOS 12, use **System Preferences → Security & Privacy → General → Open Anyway**. [Apple's first-start instructions](https://support.apple.com/en-us/102445).
   - **Windows 10 or 11 (x64).** Open `aqt-desktop_0.5.1_x64-setup.exe`. The installer is unsigned. If SmartScreen warns about an unknown publisher, click **More info** and then **Run anyway**.

   The release's `SHA256SUMS` file lists the checksums for the downloads.

2. **Connect a folder.** Open AQT from your desktop. Setup starts the recorder and asks for your name and signing passphrase. Choose the folder where your agent works and click **Connect**. To add a folder later, use **More → Projects → Connect a project…**.
3. **Start an observed session.** After setup, open **Sessions** and choose **Start Claude Code, observed**. On Linux and macOS, **Sessions** also offers **Start Codex, observed**. Windows setup may say observation is unavailable. Check **Sessions** for the starts you can use. Ask Claude Code to read a project file, then open the session in **Sessions** to see its activity, including the opened file on Linux. See signed decisions and verify or export the trail under **Log**.

## What AQT observes on each platform

For a folder you already connected, open **More → Projects** and choose **Add what is missing…** if offered. The integrations also work when you start the harness yourself in a connected folder.

- **Claude Code.** Its installed hooks report prompts, tool calls and results, and session events. Claude Code applies the configured deny rules before a matching tool runs.
- **Codex.** Open Codex in the folder, review and trust AQT's hooks with `/hooks`, then check **Projects** for the first report. The hooks report shell commands, file edits, MCP and other local tool calls. The pre-tool hook can refuse supported calls that name protected AQT files.
- **pi.** With AQT's extension enabled for the folder, pi reports session events, tool attempts and results, and shell commands you enter. Before a supported `read`, `write`, `edit` or `bash` call, the extension asks AQT whether to refuse it. A refusal returned by Codex or pi's hook still applies when the report cannot be saved. If the pi extension fails to load or cannot obtain a policy decision, pi can continue and recording can fail without a visible warning. Check for tool records in **Log**. Sessions started by AQT skip the project's `.pi/settings.json`. Review any project settings before choosing to use them in a separate pi start.

People have tried real agents on Linux and macOS. Automated tests cover all three platforms, including the real pi executable against a stand-in model. macOS pi coverage comes from CI.

| | Linux | macOS | Windows |
|---|---|---|---|
| The session runs in | A sandbox that limits file and network access (bubblewrap) | A sandbox that limits file and network access (Seatbelt) | A Job Object that groups processes. The agent has your account's rights. |
| Programs | Program starts and exits followed by the tracer. Coverage can become partial. | Sampled. Brief commands can finish between samples. | Starts seen through Job Object notifications. The job total helps show missed starts. |
| Connections | Connections seen by the box's recorder. | Connections seen by AQT's recorder. Seatbelt restricts direct connections. | Connections through AQT's recorder and direct TCP connections it sampled. |
| File changes | Differences found in snapshots of writable folders. Brief changes can be missed. | Differences found in snapshots of writable folders. Brief changes can be missed. | Differences found in snapshots of watched folders. |
| Files read | Traced file opens in the project and allowed folders. Coverage can be partial. | Unavailable | Unavailable |
| Checked how | Manual use with real Claude Code and automated tests | Manual use with a real agent and automated tests. pi checked in CI only. | Automated tests and packaged-app smoke tests |

Since version 0.5.0, AQT records file reads on Linux by default. Opening a file counts as a read. If a program rearranges mounts in the box, **Files read** shows **Partly** and an amber line explains why. If the box is still running one second after the agent harness exits, AQT ends the box, keeps the harness exit code and marks the program and file-read observations as sampled. The session log leaves out how much of a file was read, metadata-only checks such as looking up names, sizes or dates, the contents of encrypted connections, activity on remote computers and services, and what changed files do when run later.

The macOS box blocks access to system services, which may affect real Claude Code sessions. A service listening on the Mac's own network address at the recorder's port is reachable. Under **Details**, AQT shows the upper bound on program starts across the Mac during the session, alongside how many it saw in the session. A program built to evade AQT can do so on Windows.

## Optional controls and terminal tools

Version 0.4.0 adds **Replace my key**, **Remove AQT from this folder** and a **Test mode** switch in the app. [What changed in 0.4.0](aqt-cli/CHANGELOG.md#040--2026-12-04).

One person can use the full workflow with the default signing policies. **More → Settings → Optional parts → Quality process** turns on deviations, corrective and preventive action (CAPA), qualification of detectors and reviewers, and periodic signed log reviews. It starts off. **Change checks** (plan approval, checks and release signing) are off for newly connected folders. Turn them on when connecting or on the project's page.

Use a terminal or a settings file to add another person, change policies, sign files, run the Sensei advisor or script Egress. The less common quality steps also stay there, including opening or reclassifying a deviation by hand, extending an effectiveness window, and writing or locking a qualification protocol.

## From a clone: the demo, development and servers

Clone the release to try the offline demo, install the `aqt` command on a server or work on the source.

~~~bash
git clone --branch v0.5.1 https://github.com/benediktneumayer2-tech/agent-quality-toolkit.git
cd agent-quality-toolkit
~~~

- [Install from a clone](docs/manual.md#11-prerequisites-for-a-clone), [run the offline demo](examples/demo/README.md), or [connect the app to a server over SSH](aqt-desktop/README.md#another-machine-over-ssh).
- [App and browser navigation](aqt-ui/README.md#what-the-page-shows), [the `aqt` command](aqt-cli/README.md), [individual packages](docs/manual.md#15-install-only-some-packages), and [recovery for held-back records](docs/manual.md#recover-held-back-records).
- [Project overview](docs/PROJECT_OVERVIEW.md).
- [Optional packages for CAPA](aqt-capa/README.md), [qualification](aqt-validate/README.md) and [the Sensei advisor](aqt-sensei/README.md). [Good Manufacturing Practice (GMP) references](aqt-spec/crosswalk.md) and [Deutsch](docs/de/ueberblick.md).

## Licence and authorship

Copyright 2026 Benedikt Neumayer. The code is under Apache-2.0 ([`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt)). The specification, catalogues and crosswalk in `aqt-spec` are under CC BY 4.0 ([`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)). Each package carries its own `LICENSE` and `NOTICE`.

Benedikt Neumayer built the toolkit with AI coding agents, under his product ownership, architecture and review.

**How to cite.** Cite the Zenodo record for all versions.

> Neumayer, B. (2026). *Agent Quality Toolkit* [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.24183902

GitHub's *Cite this repository* button (from [`CITATION.cff`](CITATION.cff)) gives the same DOI in APA and BibTeX.

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
