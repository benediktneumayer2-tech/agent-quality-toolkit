# Changelog

## 0.5.1 — 2026-12-22

- **Security.** The project checks (`aqt project status`, **Projects** in the app) no longer start a program named in the project's own Git configuration. They name the setting instead. See aqt-change.

## 0.5.0 — 2026-12-17

- End sessions started by AQT before updating. On Windows, the installer now stops the AQT recorder before replacing its runtime. If it names a running program, close it and retry. On Linux and macOS, sign out and back in after updating to load the new recorder.
- **Connect** names the protected folder when a project overlaps agent data or AQT's own files. Observed starts name the same overlap, and the setup summary checks observation again after a window reload.
- Connect and `aqt project init` can enable AQT's global pi extension for a folder. Remove unregisters the folder and removes the extension when its last folder is removed.
- On Linux, `aqt project init` adds Codex recording hooks to `.codex/hooks.json`. It backs up existing settings and `aqt project remove` removes AQT's entries.
- **Connect** and `aqt project init` also install Codex reporting hooks on macOS and Windows. AQT remembers when it installed them so it can check later sessions.
- For an existing folder, open **More → Projects** and choose **Add what is missing…** if offered. In Codex, review and trust AQT's hooks with `/hooks`. Check **Projects** for the first report.
- The macOS app no longer says agents can't reach AQT when its `aqt` command is linked in `/usr/local/bin`. The app started from the Finder lacks that folder on its PATH; the check now adds the folders from `/etc/paths` and `/etc/paths.d` that agents' shells get.
- Newly created service definitions restart the background recorder after an unexpected exit. Deliberate service stops stay stopped.
- `aqt setup` names an unreadable `trail.toml` and stops before applying any steps. Setup also reports missing trail metadata when a local log exists and stops if the running writer serves a different trail.
- Project setup refuses protected folders and symlinks that lead outside the project. If project settings are unreadable, the command names the file and explains how to repair it.
- `aqt status` shows held-back queues, unreadable and refused counts, and paths to the saved originals. Queues stay visible when the socket changes or trail metadata is missing. A held queue being filed shows an unknown count. Status still waits for the active queue's lock. Backup copies are ignored.

### Known limits

- Install an update when no agent is working: tool calls made during the update are not recorded. On Windows the installer waits for a session that AQT started and asks you to close it; it never ends it.
- On Windows, setup can say that AQT cannot observe a session even when it can. Open **Sessions** to check what you can start.
- In sessions that AQT starts, pi does not read the project's own `.pi/settings.json`.
- pi can continue without a warning if AQT cannot record. On macOS, pi has been checked in CI only.

## 0.4.0 — 2026-12-04

### New

- The AQT Companion gives you one desktop app for setup, observed sessions and signed decisions. The navigation is **Overview · Sessions · Log · More**. It adds macOS sessions in a Seatbelt sandbox and Windows sessions in a Job Object. The accessibility pass was checked against WCAG 2.1 AA.
- File reads are recorded by default in observed Linux sessions. **Sessions** shows what each program opened in the project and allowed folders. A session's own mounts turn **Files read** to **Partly** with an amber explanation.
- In the app you can **Replace my key**, **Remove AQT from this folder** (also `aqt project remove`), and switch **Test mode** on or off. Replacing a key uses your current passphrase. Removing AQT or turning test mode on also asks for your passphrase.
- On macOS, session **Details** shows the upper bound on program starts across the Mac during that session, alongside how many AQT saw in the session.
- Linux observation and UI tests now run on native arm64 in CI. The Linux desktop installers are for x86_64.
- The desktop app remembers Slim and Wide window layouts and the Keep on top preference. The tray toggles the window. On desktops without a tray, closing minimises AQT by default and the title shows the queue count.

### Behaves differently

- The quality process is optional and off by default. Turn it on under **More → Settings → Optional parts → Quality process** for deviations, corrective actions, qualification and periodic signed log reviews. It includes in-app investigation, corrective-action and qualification decisions. One person can use the full workflow with the default signing policies.
- **Change checks** (plan approval, checks and release signing) start off for newly connected folders. You can turn them on per project.
- The observed Linux sandbox refuses `io_uring`. Recording file opens slows file scans. The Linux release benchmark for AQT's test script with read recording took 1.245× the untraced time. Separately, tracing `set_robust_list` cut the program-tracing benchmark from 5.0 s to 0.07 s for four Python threads and from 1.47 s to 0.04 s for ripgrep over 43,000 files.

### Known limits

- Linux was checked by a person using real Claude Code. macOS and Windows were checked by automated tests with a stand-in for the agent, never with a real agent or by a person. No person has started the packaged Windows app.
- A terminal or settings file is still needed to add another person, adjust policies, sign files, run the Sensei advisor or script Egress. It is also needed to open or reclassify a deviation by hand, extend an effectiveness window, and write or lock a qualification protocol.

### Upgrade

No migration steps are needed. Sessions recorded before 0.4.0 contain no file-read records.

## 0.3.1 — 2026-12-01

- Version bump only, to match the other AQT packages.

## 0.3.0 — 2026-11-14

**New: the desktop app**, for Linux, macOS and Windows. It holds the whole toolkit, the `aqt` command included, so no Python is needed. It guides you through the setup, opens on what needs you, signs every decision in one signing sheet, connects projects, shows another machine's AQT over SSH, and updates itself once you agree. Its installers are in this release; they are not signed with an Apple or Microsoft certificate yet, and the README's quick start says how to open them the first time. The Python packages now run on macOS and Windows too; on Windows the advisor sandbox of aqt-sensei and the aqt-egress box are not available.

- Packaging: released as `agent-quality-toolkit` at 0.3.0, the version of every AQT package; it requires the nine packages at `>=0.3,<0.4`, and the extra `egress` adds aqt-egress (Python 3.12+).
- Windows: deny rules for folders outside the home name the drive as Claude Code matches it (`//d/work/**`), and
  the time zone `aqt setup` writes comes from `TZ` with `tzdata` (a dependency on Windows only).
- Windows: `aqt setup` registers the writer as the logon task `aqt-trail` (Task Scheduler: at your logon, your
  normal rights, no time limit, started again every five minutes when it is not running; `pythonw.exe` or the
  app's `aqtw.exe`, so no console window) and never replaces an existing one; `aqt status` checks that it
  exists, is enabled and starts a program that exists.
- Releases carry the desktop app: the installers of every platform job in `desktop.yml` (the Linux AppImage and .deb, the macOS .dmg for Apple silicon and Intel, and the Windows setup .exe), unsigned for now, and `SHA256SUMS` of every release file. The README's quick start is now a download per system, with the first start of an unsigned build; the clone stays the path for development and servers.
- The app updates itself: each release has a `latest.json` signed with the owner's updater key (RELEASING.md), and the app offers a newer version in Settings and installs it at the next start after the person agrees.
- Package metadata: the classifiers name macOS besides Linux, and Windows for every package except aqt-sensei and aqt-egress, whose sandbox and box are not available there.
- `aqt status` on macOS: the `egress` line names what the Seatbelt box cannot do that the Linux box does.
- `aqt setup` on macOS installs the trail writer as a LaunchAgent (`~/Library/LaunchAgents/io.github.benediktneumayer2tech.aqt.trail.plist`, KeepAlive, output to `trail-writer.log` in the AQT state folder) and loads it with `launchctl bootstrap gui/$UID`; `aqt status` checks it with `launchctl print` and gives the fix, as for systemd on Linux.
- The agent-instruction block of `aqt project init` names the commands as `aqt change ...` and `aqt ui` (`aqt-toolkit ...` where another aqt comes first on `PATH`); a rerun replaces an older block. The git hook's fix names `aqt change` too.
- Where the first `aqt` on `PATH` is another program (aqtinstall's), `aqt project init` writes the hooks, and from the desktop app's runtime the commit-msg hook, as `aqt-toolkit <tool> ...`; the `command` check reports which name agents run.
- `aqt status` on macOS and Windows: the writer service and the egress box say that they are not available on this
  system and why (systemd and bubblewrap are Linux only), as a skipped line instead of a warning with a Linux fix.
  The AQT configuration folder comes from `aqt_evidence.platform` (unchanged on Linux).
- `aqt open CASE-OR-LINK`: shows a case in the AQT desktop app through the system (`xdg-open`, `open`, `start`): a case id such as `quarantine:Q7SEGGW`, or a link `aqt://case/<id>` or `aqt://change/<project>/<plan>`; anything else is refused. It only opens the view.
- `aqt project init` writes the Claude Code hooks as `aqt <tool> ...` (e.g. `aqt trail hook claude-code`), the one command that a pip or uv install and the desktop app both put on `PATH`. Hooks written as `aqt-<tool> ...` or `aqt-toolkit <tool> ...` still count and are not added twice.
- `aqt status` has a `command` check: which `aqt` agents run, and a warning when there is none on `PATH` or another one comes first.
- From the desktop app's frozen runtime, `aqt setup` writes the trail writer's systemd unit with a path that stays valid (the `aqt` on `PATH`, or the AppImage file with `--cli`), not the AppImage's changing mount point.
- `aqt core --stdio [--read-only]`: the core of the AQT desktop app, aqt-ui's API as JSON lines on stdin and stdout with no network; the same as `aqt-ui core --stdio`.
- The desktop app's first-run setup, Settings and Projects area run `aqt status`, `aqt setup` and `aqt project status/init` through the same checks and steps (`checks.CHECKS`, `project.PROJECT_CHECKS`). The project step that writes the Claude Code hooks can leave the deny rules out when the person deselects them.
- `aqt status`: the command check warns only when the first `aqt` on PATH is another program or another AQT version; the same version installed elsewhere is `info` (not a problem). In an AppImage its fix is one `ln -s` line (the app's Settings install it too). Check results carry message codes, so the desktop app shows them in German.
- `aqt setup` checks the signer ID as soon as it is typed (lower case letters, digits, `.`, `_`, `-`; `alice` becomes `human:alice`), suggests a valid one and asks again, before the name, the role and the passphrase. An invalid `--id` fails before anything is asked.
- `aqt status`: when the egress box cannot start because Ubuntu's AppArmor blocks bubblewrap's user namespaces, the fix names the AppArmor profile (manual 6.4) instead of "allow unprivileged user namespaces".

## 0.2.0 — 2026-11-13

First version.

- Packaging: released as `agent-quality-toolkit` at 0.2.0, the version of every AQT package; it requires the nine packages at `>=0.2,<0.3`, and the extra `egress` adds aqt-egress (Python 3.12+); the licence is an SPDX expression with the licence files in the package (PEP 639).
- `aqt-toolkit`: the same command under a second name, for systems where another `aqt` (aqtinstall's) comes first on `PATH`; `--version` and `--help` name both.
- The toolkit declares the tools' commands too (`aqt-trail` … `aqt-evidence`, the same entry points as their packages), so an install of the toolkit always provides them and the Claude Code hooks find them; `aqt-egress` stays with its package (`aqt egress` runs it too).
- A missing package's fix is the command for this installation, matched to how the toolkit was installed; in a clone of the repository, the editable install of its folder.
- `aqt status` (`--json`, `--verify`): one verdict for the setup of this machine, with a result,
  a one-line explanation and the fix for each check: packages, trail, systemd user service, writer,
  spool, where records go, signer, `signoff.toml`, `trail.toml`, the end of the trail, test vectors.
- `aqt setup` (`--yes`, `--id/--name/--role`): runs the same checks and applies the missing steps
  (`aqt-trail init`, the user service, `aqt-signoff init`, the two settings files); safe to rerun,
  never overwrites keys, the signer registry or existing files.
- The `signer` check uses `aqt_signoff.check_signers()` (as `aqt-signoff signers check`): it fails when a
  registry key is not backed by its enrolment record and names each key and its problems (fix
  `aqt-signoff rekey --signer ID` for a key with no record yet, else `aqt-signoff signers check`), warns
  for discrepancies that do not stop a key, and lists the signers whose keys count. With an aqt-signoff
  too old to check, it warns. An unconfirmed re-bootstrap is a warning that says when the revocations
  before it were not signed (`rebootstrap[].unsigned_revocations`).
- `aqt project init [DIR] [--yes] [--local]` and `aqt project status [DIR] [--json]`: set up one
  repository and show what is in place there: the Claude Code hooks of the installed tools and deny
  rules for every decision command (as `aqt-<tool>`, `aqt <tool>` and `aqt-toolkit <tool>`) and for the AQT folders, merged
  into `.claude/settings.json` (or `settings.local.json`); the agent-instruction block in `CLAUDE.md` (created when missing) and an
  existing `AGENTS.md`; `.aqt/change.toml`; this repository in aqt-ui's `[changes] projects`; the aqt-change
  commit-msg hook; and whether the files are committed. Additive edits only, backups outside the
  repository, a rerun changes nothing, never commits.
- Without a terminal and without `--yes`, `aqt setup` and `aqt project init` skip their steps and say so
  (before, a step counted as declined when the question could not be answered).
- `aqt <tool> ARGS...`: runs `aqt-trail`, `aqt-signoff`, `aqt-change`, `aqt-sensei`, `aqt-quarantine`,
  `aqt-validate`, `aqt-capa`, `aqt-ui` or `aqt-evidence` (as `spec` or `evidence`) with the same
  arguments and exit code.
- Optional outbound checkpoint: `aqt egress …` runs aqt-egress (extra `agent-quality-toolkit[egress]`, Python
  3.12+ only; the install hint says so when it is missing), and `aqt status` has an `egress` line (version, CA,
  box support, last session) that is `skip` without the package and never fails the verdict.
