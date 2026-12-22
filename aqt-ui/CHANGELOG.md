# Changelog

## 0.5.1 — 2026-12-22

- **Security.** The core no longer starts programs named in a connected project's own Git configuration (see aqt-change). The Overview shows such a project under **Needs you now**, names the setting and says what to do. AQT checks the project again once the setting is gone or stands in your own Git configuration.
- The quiet state reads "You're all caught up" (German: "Alles erledigt").

## 0.5.0 — 2026-12-17

- **Start pi, observed** opens pi with AQT's extension on Linux, macOS and Windows. Sessions links reported shell steps to the programs AQT observes and shows refusals and commands entered by the person.
- On Linux, **Sessions** matches tool calls reported by AQT-started Codex to observed programs and file changes. Calls that name AQT's protected files are refused and recorded.
- On macOS, **Start Codex, observed** opens Codex in AQT's box with file-backed sign-in and the person's normal session history. Changes to `config.toml`, which Codex writes when you trust a folder, are pinned in Activity.
- On macOS, **Sessions** matches Codex's reported tool calls to the programs and file changes AQT observed.
- **Projects** and setup show when a connected folder is waiting for its first Codex hook report and flag sessions found in local Codex history without a report.
- On macOS, Claude Code in AQT's box signs in with a token from `claude setup-token`. You paste it once; AQT keeps it in your Keychain and passes it only to the boxed Claude Code. Without one, **Start Claude Code, observed** shows the sign-in steps first, and **Settings › Observation** shows when it was saved and can replace or remove it. Records and session logs show Claude Code sign-in tokens as `[hidden]`.
- First run explains observation for each platform and opens Windows sessions in observed mode by default. It names the tools missing Claude Code hooks and shows when a hook check could not run. The first observed start and **Settings › Observation › Observe every start** explain the local session journal.
- Sessions shows **Waiting for acceptance** until the end proof is in the trail. The recorder can deliver it from the spool after an interruption, and Sessions keeps checking for it.
- New session-journal entries mask obvious secrets in command arguments. Activity matches reported commands against the masked journal lines, so a hidden value can still match its program. File changes and similar shells stay separate from a step when attribution is ambiguous or a failed step could explain the change. A late file change matched to a single edit is shown as presumed.
- Tool refusals stay in effect when the report cannot be recorded. AQT warns which channel failed.
- Project connection and the command line give the same message for protected folders and symlinks that leave the project. Unreadable project settings name the file and explain how to repair it. Concurrent edits to UI settings or the pi project list are kept, and unreadable files are left in place for repair.
- The removal dialog explains what the passphrase unlocks and what AQT records. An interrupted removal stays visible after restart and checks the current files before retrying. The retry shows the original person and reason, asks only for the passphrase and can record the removal after the folder moves. Projects distinguishes **Disconnect** from a finished removal.
- Log shows what its last verification covered, including the chain head, any newer records, human signatures and the external time stamp. It reports an unreadable signer registry. A timestamp request stops if the writer serves a different trail.
- The desktop reports missing trail metadata. **Settings › Recording** shows waiting, unreadable and refused counts, including the archive paths. **Review held files** shows held shared and egress queues even after a socket change or with missing metadata. A held queue being filed shows an unknown count. Status still waits for the active queue's lock. Backup copies are ignored.
- On Windows, **Sessions** could briefly fail with "internal error: PermissionError" while AQT updated a running session. It now waits for the update.
- On Linux, an observed session that ended normally could be reported as lost, because strace crashed after the session finished. bubblewrap now collects leftover processes, so strace sees each exit once.

## 0.4.0 — 2026-12-04

- **Sessions** brings live and past sessions together, with a session log check for past sessions. **Log** groups trail verification and export, held pages, approvals and signature checks. **More** holds Projects, Settings and Help. Bookmarks for `/activity` and `/records/…` lead to the corresponding new pages.
- Setup starts the recorder and asks for a name and passphrase. The signer's role appears under **Details**.
- In the optional quality process, a deviation's page records its investigation and corrective action. A qualification run can be approved or rejected against the exact report shown.
- A change with change checks enabled shows its Plan → Checks → Review → Gate → Release timeline. You can confirm a manual check and sign a finished change when its gate is GO.
- For app integrations, `GET /api/session` reports `features.quality_module`. The stdio `queue` event's `count` is the number of cases in lane `now`, while `items` holds the full queue.
- New app and tray icons: the Kerbholz mark, a rounded square split into a dark half and AQT's orange half, is the app icon on every platform, the page's favicon and the mark in its header; the seven tray states keep their meanings in the same style.
- New default colouring **Mist**: a pale grey-green body, light e-paper screens and a slate signal. *Auto* now shows Mist in light mode and Night shift in dark mode. Studio grey, Night shift, Lagoon and Cold steel stay available in Settings, and a colouring you picked yourself stays as it was.
- Setup now says which agent runs AQT covers. Connecting a folder notes that it covers Claude Code however you start it, and that Codex is recorded only when AQT starts it. The last screen shows three levels: *Observed* (started from AQT), *Reported* (Claude Code in a connected folder) and *Not recorded* (other folders, Codex outside AQT). On a Mac or Windows, the setup no longer mentions starting Codex from AQT.
- On a Mac, Claude Code now starts in an observed session. Before, it stopped at once with "EPERM … mkdir '/tmp/claude-501'", because the box let it write only its own temp folder.

## 0.3.1 — 2026-12-01

- Version bump only, to match the other AQT packages.

## 0.3.0 — 2026-11-14

- Packaging: released at 0.3.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.3,<0.4`.
- Windows: the check that the trail file has not changed since its verification uses the last write time, since
  Windows' `st_ctime` is the creation time (`platform.change_time_ns`); an edit in place is caught there too.
- Windows: a signed file's hash is read in binary mode, and the install hint of an editable clone names its
  folder as `D:\…`, not `\D:\…`.
- Windows: `aqt-ui` no longer asks for a POSIX uid when it picks the folder of the login page.
- In the desktop app, Settings shows when a newer version of the app is out: a dot at *Settings* in the rail and, under *This app*, the version with *Install at next start* (download and signature check now, install at the next start) or *Don't install*. Only in a build that has the updater key; the browser page shows nothing of it.
- In the desktop app the page can show another machine's AQT over SSH (`static/machines.js`). It adds:
  - the machine in the top bar, in the first-run setup's header, the rail and the window title, with a choice of machine;
  - *Machines* under Settings, *This app*: add, *Test connection* (version, command and mode there), remove;
  - a connection banner: connecting, connected again, or why not (unreachable, connection lost, unknown or changed host key, refused key, no AQT there, no ssh), with *Reconnect* and the last data greyed;
  - for a request that was sent but got no answer, a message that its outcome is unknown: the signing sheet offers a reload and never sends the decision again;
  - for a project on another machine, a path field instead of the folder dialog;
  - the app's refusals in the Add form, worded from their codes in the page's language;
  - the first-run sentences that spoke of "this computer", worded for the other machine.
- Tests: the connection-cap test accepts a reset as well as an end of file for a refused connection (macOS reports the close of a connection with an unread request as a reset); the server is unchanged.
- `aqt core --mode-check` prints the mode a core started here would have (JSON: `decisions`, `reason`, `markers`, `harness`, `explicit`) and exits. The desktop app asks it before it opens another machine: an app started by an agent opens it read-only.
- In the desktop app the page also gives the tray menu its words in its language, at start and after each change of language.
- In the desktop app the page words the system notifications of new cases in its language (German or English); the `queue` event's new cases carry `key` and `args` for that.
- From the desktop app's frozen runtime the change gates run the runtime itself (`aqt -I -m aqt_change.cli gate`), since it has no `aqt-change` program.
- The stdio core sends a `queue` event whenever the "Needs you" queue changes (`count`, the `new` cases with id, title and kind, the `removed` ids); it looks every 5 s (`AQT_CORE_QUEUE_SECONDS`, 0 turns it off) with the overview's data, without verifying the trail again. The first event after a start only carries the count. The desktop app shows the count in its tray and a notification per new case.
- `aqt-ui core --stdio` (also `aqt core --stdio`): the JSON API without a web server, as JSON lines on stdin and stdout, for a desktop app that starts the core as its child process (protocol 1, described in `aqt_ui/core.py`). Decisions are on only when neither the core's environment nor its ancestors show an agent; no terminal is needed. Each decision request checks the parent process again, and `--read-only` refuses decisions as the web server does.
- The API itself moved from the HTTP handler to `aqt_ui.core.Core`, which the web server's `App` extends; the web server behaves as before.
- The page also runs in the desktop app (`aqt-desktop`): there it sends its requests through the app to the core, takes the session information from the core's ready event and saves downloads with the system's save dialog; in a browser it uses `fetch` as before.
- The configuration folder comes from `aqt_evidence.platform` (unchanged on Linux).
- The agent guard reads process ancestry, environments and the user through `aqt_evidence.platform`, so `aqt core` checks its parent on macOS too. The web server's loopback peer lookup still needs `/proc/net/tcp`: outside Linux it cannot identify the sender, so the browser page refuses decisions there (use the desktop app).
- Navigation by tasks: Needs you, Changes, Projects, Evidence (audit trail, signatures, held pages, deviations and CAPA, qualifications, export for auditors) and Settings. The old addresses (`/health`, `/trail`, `/quarantine`, `/signatures`, `/capa`, `/qualifications`) redirect to their new place.
- A status pill in the top bar: *Everything in order*, or the most important problem with its one fix.
- First-run setup in six steps while there is no trail or no signer (welcome and language, who you are, passphrase, audit trail and writer, first project, done), backed by aqt-cli's own checks and steps; read-only explains why and offers nothing.
- Projects: connected folders with their status; *Connect a project…* previews each file change of `aqt project init`, each item deselectable, with backups. Settings: `aqt status` with a *Fix* per problem, identity, language, the `aqt` command, a glossary in English and German.
- One signing sheet for every signature: what is signed in one sentence, ID, reason, passphrase, and *What exactly is signed?*; a wrong passphrase keeps the sheet open. *Show as command* on every decision.
- New API routes (web server and `aqt core --stdio`): `GET /api/setup`, `GET /api/setup/signer-id`, `POST /api/setup/apply`, `POST /api/setup/enrol`, `GET /api/projects`, `GET /api/projects/preview`, `POST /api/projects/connect`. They need aqt-cli (`agent-quality-toolkit`); every route that changes something is refused in read-only mode and runs the decision guard first. `GET /api/overview` says whether the setup is still needed.
- German labels use the informal address (*du*), as the desktop design does.
- Usability pass: decisions are equal buttons with nothing chosen in advance; a wrong passphrase shows under its field; in-app fixes for an external time stamp (`POST /api/trail/anchor`), keeping review parameters that differ from the built-in ones (`POST /api/trail/review-params/keep`, until they change) and the outcome of an action that ran unseen (`POST /api/changes/actions/<id>/resolve`, signed); Needs-you entries, the audit trail list, check details and connect results in plain words and in German, with real plurals.
- Keeping review parameters that differ from the built-in ones is on record: `ui.review_params.kept` names the person (no signature), the values before and after and their fingerprint. The setup keeps the time zone it writes into trail.toml the same way.
- Without a time-stamp service ([anchor] tsa_url), neither "no external time stamp for 24 h" nor the ALCOA++ "enduring" failure is a Needs-you case; Settings recommends setting one up, and Evidence still shows the attribute as not met. The first audit-trail review is due review_due_days after the trail's first record. A fresh install reaches "Everything in order".

## 0.2.0 — 2026-11-13

First version.

- Packaging: released at 0.2.0, the version of every AQT package; the other AQT packages it needs are required at `>=0.2,<0.3`; the licence is an SPDX expression with the licence files in the package (PEP 639); `aqt-ui[all]` installs every view.
- A missing package's install command fits how aqt-ui was installed, as `aqt`'s hints do (in a clone, the editable install of its folder); the page shows the command the server sends.

Verification of the third review (same version, not yet released):

- The finish signed must be this project's own: recorded by aqt-change finish in the plan state's history,
  naming one of its plan versions, the plan state completed (with aqt-change owning the lifecycle), and its
  receipts run on this repository's history since the plan's base commit (`ui.release.not_in_plan_state`,
  `ui.release.other_plan_instance`, `ui.release.not_completed`, `ui.release.foreign_receipt`). Open tasks of
  the plan are shown on the Release step. The README's security model states the limits.

Third review of Sign released (same version, not yet released):

- The finish record signed must be a finish of what the fresh gate evaluated: the plan version accepted now,
  the receipts the gate counts now and, for a committed finish, HEAD or a commit with HEAD's files. Otherwise
  nothing is signed and the page says the change moved on (`ui.release.other_plan_version`,
  `ui.release.other_receipts`, `ui.release.other_head`): finish it again. A `finish --no-commit` record is
  bound by receipts and plan version; its head is shown as the head before the change.
- The change page shows HEAD next to the finished commit, and the trail writer's observed sender next to the
  record's own author; the signature subject names the commit (and HEAD when it differs).
- The release-state cache is used under a lock.

Second review of the flow (same version, not yet released):

- Sign released signs only this change's finish record: the copy in the evidence aqt-signoff reads must be a
  `change.finish` record of the plan and file, equal to aqt-change's local copy, in the trail when one is in
  use (aqt-change's `TrailCheck`), with a commit of this repository's history carrying the `AQT-Finish`
  trailer, and the plan's latest finish; otherwise nothing is signed (409), the change page shows the
  discrepancy instead of a release state and the queue lists it (`finish_unbound`). Commit, author and time on
  the page come from that copy; the commit is shown in full.
- The release state is cached on the files aqt-signoff itself reads (its configured evidence or sink).
- Case and change pages check and encode every part of an API address; the server serves no case page whose
  id holds a query, fragment, backslash or `..` part, and takes only a plain project index and plan id.
- A malformed line in aqt-change's local copy makes one plan an error entry (`plan_error`); the queue stays.
- The agent check runs before the signer is looked up (Sign released, plan and action approval, CAPA), so an
  agent naming an unknown signer is refused and recorded too.
- Display and signing pick the plan by its registered id, and signing checks the file shown; one release of
  a record is signed at a time; tab titles show hidden characters; ids in queue titles are not translated.

One flow (same version, not yet released):

- Home is the *Needs you* queue: one line per case with how long it has been waiting, an empty queue
  says "Everything in order" with the trail status line. Trail status, ALCOA++, tool health and the
  refusals moved to a *Health* view; the tool views stay as secondary views.
- One page per case (`/case/<id>`): the subject and its STOP point (a red STOP when it waits for you),
  the evidence, and the allowed decisions, each with one sentence on its consequence, in the existing
  decision panel; after a decision the page shows the record ID and time and offers *Next case*.
  Cases without a decision show the evidence and the exact command. The case pages reuse the panels
  and server checks of the tool views.
- One page per change (`/change/<project>/<plan>`, API `GET /api/change/<project>/<plan>[?fresh=1]`):
  the timeline Plan → Checks → Review → Gate → Release with each step's state and evidence, the
  current STOP marked, whether the change is released (verified as `aqt-signoff verify --require
  released`, recording nothing) and the manifest.
- *Sign released* (`POST /api/change/<project>/<plan>/release`): `aqt-signoff sign --record
  <change.finish> --meaning released` after the agent check, a fresh gate evaluation that must be GO,
  the change.finish record and hash shown, and no earlier valid "released" signature by the same
  signer; `[policy.released]` applies as in `sign()` and is shown.
- The queue has one entry per plan, for the step it stops at: `plan_approval` (the gate waits for a
  signed plan version), `gate` (NO-GO or MANUAL), or `release` (finished, GO, not yet released).
  Queue entries carry `id` (the case page) and `since`; codes and keys stay next to the words.
- Keyboard: `j`/`k` move through the queue, `Enter` opens, `n` opens the next case, `Escape` closes a
  sheet; never while typing in a field. A banner names the fix when the trail writer is down.
- Labels in English and German; the change steps have their own German nouns (`STEPS_DE`).
- The tools' own sentences in German too: gate details, trail verification (summary, break reason, problems,
  warnings), ALCOA++ details, chain status and detail, signature details, review findings and refusals, the
  sign-off summary and `[policy.released]` note, prepared-action details, quarantine detector reasons, notes,
  outcomes and errors, thresholds errors, CAPA candidate titles and effectiveness reasons, qualification kinds,
  conclusions and triggers, and aqt-ui's own decision results. The views send each sentence's message code and
  parameters beside the English (`X_code` / `X_args`, `X_codes` for lists, `message_code` / `message_args` in
  decision results and problem responses); the page shows the German from `static/messages.js` and falls back
  to the English when the code is unknown or does not describe the text. Stored sentences (detector reasons,
  CAPA titles, `observed.chain_detail`) are matched against the catalogue's English. The review refusal
  message no longer repeats "refused: " after the page's own "Refused:".
- No trail yet: the queue shows the case "No audit trail yet" with its fix (`aqt setup`) instead of an empty
  queue.

Security review fixes (same version, not yet released):

- Round 4: test mode (`[anchor] test_tsa = true`) and the review profile's parameters are visible before signing:
  `/api/trail/status` has `test_mode` and `review_profile` (`params`, `differs_from_builtin`, `description`); the top
  bar says TEST MODE; Needs you has `test_mode` (high) and `review_params` (medium, every differing parameter with
  its built-in value); the review panel shows the profile, all parameters and a warning for each difference. A
  review prepared here binds `test_tsa` into the profile in test mode, as `aqt-trail review run` does.

- Round 3: the record inspector checks a detached signature against the registry reconciled with the trail's
  enrolment records (`TrailView.enrolled_signers`, shared with "last review"), so a key an agent added to
  `signers.json` with a self-signed enrolment record shows `unknown-key` (its enrolment waits for approval), not
  `valid`. Quarantine decisions follow aqt-quarantine's enrolment check.

- What you see is what you sign: held content is shown and can be released only while it has the
  recorded hash, and the hash shown is passed to aqt-quarantine (`expected_sha256`); a prepared
  action is decidable only while its stored specification hashes to the action hash; the review is
  signed over the worksheet this server prepared and showed (digest sent back), not the file on disk.
- The trail status is bound to the bytes that were verified: a replaced, truncated or modified file
  shows "changed since the last check" (critical in "Needs you") instead of "intact".
- Login: the browser is started with a private `0600` page that forwards to the link, so the token is
  in no command line; a fresh link replaces older unused ones; each use is printed in the terminal.
  The answer to the link is the page itself, carrying a per-session key that every API request must
  send in `X-AQT-CSRF`, so the cookie (sent by browsers to every port of 127.0.0.1) alone is no
  session. The page shell is served without a session; download links fetch with the key.
- The cookie header is parsed by hand: a foreign malformed cookie no longer locks you out.
- Hidden characters are shown as `<U+XXXX>` in every text of the page (`static/text.js`); a prepared
  action whose specification contains them is flagged.
- The peer check also reads the agent markers in the peer's environment and refuses other users'
  processes; the terminal log names the process (pid, uid, parents) behind every decision request.
- Request limits: a negative or malformed `Content-Length` is refused and the body is read exactly;
  20-second socket timeout; at most 32 connections at once; file verification reads only regular
  files up to 64 MiB, hashed in pieces.

Integration with the hardened packages (same version, not yet released):

- The review worksheet's digest is aqt-trail's `worksheet_digest`; it is kept with the worksheet in
  memory, compared with the one the page sends back and passed to `build_review` as `expected_sha256`,
  together with the service keys (`keys=`) and the log id (`log_id=`), as `aqt-trail review sign` does.
  The trail is read strictly for signing (`load_lines`). The signed review records the digest shown.
- Worksheets go to `<state>/reviews`, or to `$XDG_STATE_HOME/aqt/trail-reviews` when the trail state
  is not writable (separate-user mode), as `aqt-trail review run` chooses.
- "Last anchor" counts only writer-written RFC 3161 anchors whose token covers the checkpoint
  (`anchored_seq`); "last review" only reviews whose signature is `valid` against the signer registry
  (`signature_status`), a copied statement once. A forged, unsigned or replayed review or anchor no
  longer clears "Audit-trail review due" or "not anchored" in Needs you.
- Refusal codes of aqt-signoff and of the review (`registry_mismatch`, `payload_required`,
  `self_approval`, `not_independent`, ...) are shown in words (English and German) next to the code,
  in decision results and in the Overview's refusal list; the Signatures table shows why a signature
  is not valid (for example a replayed copy).
- Tests use a cheap scrypt cost for their keys (the suite runs in about half the time).

Second review round (same version, not yet released):

- Quarantine: a release needs the whole content on screen first (declaring a threat keeps the content withheld
  and may rest on the excerpt). The full view
  shows the content in pages of 200,000 characters; the browser session notes which pages of which
  content (case id and hash) it was sent, and the server refuses a decision (nothing signed) until
  every page was shown in that session. The excerpt view alone no longer offers a release. Journal
  lines that aqt-quarantine ignored (malformed, or a later `quarantine.held` for an existing case)
  are listed on the case and counted in the case list. API: `GET /api/quarantine/<id>?full=1&page=N`;
  the case answer adds `content.page`, `content.pages`, `content.complete`, `unseen_pages`,
  `needs_full_view` and `journal_problems`.
- Record inspector: shows `observed.chain_status` (and `drained_by`) and marks a human claim the
  writer could not confirm as "unconfirmed", with the review's wording (aqt-trail `attribution`; a
  spooled human claim is unconfirmed, or "agent" when an agent harness drained it); the Trail list
  marks such rows too. A detached signature is shown with its `signature_status` against the signer
  registry, and the list says "signature attached" instead of "signed".
- Login: the private forward page is in `~/aqt-ui-login-*` (folder `0700`, file `0600`), because
  snap-packaged browsers cannot read `$XDG_RUNTIME_DIR` or the host's `/tmp` (checked under snap
  Firefox's confinement); `$XDG_RUNTIME_DIR` or the temp directory remain the fallback without a
  usable home directory. The link is still printed.

Second slice (same version, not yet released):

- More decisions in the page, each with the passphrase, the hash or version shown, the read-only and
  peer checks, and recorded by the owning package as its command line does: trust a source or revoke
  that trust (aqt-quarantine), approve a plan version (aqt-signoff signature over the approval target),
  accept or dismiss a CAPA candidate, approve an implemented corrective action (aqt-signoff signature
  over the implementation record) and close a deviation (aqt-capa), sign the audit-trail review with
  the independence rule (aqt-trail). Download a verification bundle (no passphrase, records nothing).
- English and German labels with a switch in the top bar, remembered in `localStorage`.
- Trail list paged on the server (offset and limit, 100 per page); the record index keeps per-type
  aggregates, filtered selections and evidence-derived Overview results are cached until the trail
  grows. Tested with a generated 50,000-record trail.
- A light, quiet design (colour only for status and the one primary action); the decision panel is
  laid out as a signature block. "Needs you" comes first on the Overview, CAPA opens on waiting
  candidates, receipt test counts in words, long hashes wrap in the inspector, the Trail filters take
  two columns on a phone.

- Local web server on `127.0.0.1` only (Python standard library), one-time login link, session cookie,
  CSRF header and `Origin` check, Host check, strict Content-Security-Policy.
- Read-only mode with a ribbon when started inside an agent session or with `--read-only`.
- Per-request peer check: a decision sent by a process that runs under an agent is refused and the
  refusal is recorded by the owning package.
- Overview (trail state, ALCOA++ attributes, "Needs you" queue, tool health), Trail list with record
  inspector and verification, Quarantine cases with release and declare threat.
- Read-only Changes (gates, receipts, prepared actions), Signatures (verify, signer registry), CAPA and
  Qualifications views; approving a prepared action with the passphrase.
