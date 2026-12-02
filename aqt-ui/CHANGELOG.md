# Changelog

## Unreleased

- **Files read in Activity (Linux).** A fourth lamp, *Files read* (all · partly · off); a fully observed session says
  "every file it opened in your project and the folders you allowed", and *Not shown* no longer says "what it read".
  The rows: the files each program read, one row that opens; the program's own row says "read N files" (names in its
  details); counted places (system, tools, Git data, the agent's own files) as one count each; files that usually hold
  keys or passwords and *Tried to open, not in the box* pinned on top; a *Files read* filter. A read follows the step
  of the program that opened it. A program that mounts for itself makes the lamp *partly* and adds an amber line that
  says why. Sessions from before 0.4 say that reads were not recorded; macOS and Windows keep "Not shown: what it read".
- **0.4 navigation and words.** Three first-level pages under the header: *Overview*, *Sessions* (0.3's Activity and
  Records › Sessions in one: start an agent, the running sessions, the past ones with the log check) and *Log* (the
  log's state with *Verify again*, all records, held pages, approvals, checking a signature, the export for auditors);
  *More* keeps Projects, Settings and Help. Old addresses still work (`/records/…` goes to `/log/…`, `/activity` and
  `/records/sessions` to `/sessions`). Default pages use plain words (log, check, approval, held page); "ALCOA++"
  stands only under Details and in Help's GMP terms; the signer's role moved under Details, also in the sign pad.
- **The quality process is optional and off by default** (`features.quality_module` of `GET /api/session`): with it off
  no deviation, corrective action, qualification or signed log review shows in the Overview, the Log, Settings, Help
  or the tabs, in English and German, and an old link to one of its pages says "This part is switched off" with the
  switch. *Settings › Optional parts › Quality process* switches it (`POST /api/settings/quality-module`, a plain
  setting without a passphrase). The review-values form is gone.
- **Test mode is a switch**: on asks for the passphrase (it switches a control off), off does not
  (`POST /api/settings/test-mode`).
- **Replace my key** (Settings › You): the current passphrase and the new one twice; the old key approves the new one,
  and the pad says that a forgotten passphrase means a new identity (`POST /api/signers/replace-key`). Adding a person
  stays a command, under Details.
- **Change checks per project** (plan approval, release signing): offered unticked at Connect; on a project page a
  switch, whose off asks for the passphrase and a reason (`POST /api/projects/change-checks`); off, the project's
  changes and change items do not show. **Remove AQT from this folder** replaces Disconnect (kept only for a folder
  that is gone): it lists what goes and that `.aqt` stays, and asks for the passphrase and a reason
  (`POST /api/projects/remove`).
- First run: the cover says what AQT does in one sentence, the name is the only question about you (the role keeps a
  default under Details), and the last screen names Sessions, the decisions in the Overview and the Log. A running
  session's key reads *Stop this session*.
- A person **approves or rejects a qualification run in the app**. The run's case (or a new *Qualification run waiting*
  case for a subject that has none) shows AQT's records of the run (when, started by whom), the protocol and whether
  it is the one locked for the subject now, the conclusion with each criterion's limit beside the measured value, the
  thresholds and whether they are the ones in use, the triggers and the previous approval, and the report under
  *Read the report* (the run's own text, hidden characters shown). *Approve this run* and *Reject this run* record
  what `aqt-validate qualify` records (`POST /api/qualifications/decide`), bound to the report's hash; a run that does
  not meet its protocol is only rejected, and one that cannot be decided shows aqt-validate's reason with *Copy for
  the agent*, whose request aqt-ui builds for a detector or an AI reviewer. Records › Qualifications shows "run
  waiting" and opens the case.
- A deviation's approval by another person reads "Waits for another person" when a person implemented the action; the
  only registered person who implemented it is shown the way out; a planned action has *Check again*.
- A deviation's **corrective action in the app**, one next step per state: *Plan a corrective action* (kind from
  aqt-capa's list, target file, typed or chosen in the desktop app's file dialog, what changes, the effectiveness
  window; the pad says *You record: the plan of a corrective action for DEV-…*); for a planned action *Copy for the
  agent*, *I did it myself: record* (the file's content hash as aqt-capa computes it now, bound to it: 409 when the
  file changed; "You are recorded as the one who implemented it. Another person must approve it.") and *Cancel this
  action* (with a reason); approval as before, never by the implementer; a status while the effect is checked; close
  on an effective action; *Plan a further action* when it was not effective; recording the implementation again when
  the file changed after it. `POST /api/capa/<dev>/actions`, `/api/capa/actions/<id>/implement` and `.../cancel` write
  aqt-capa's own `capa.action` records. Every decision about a deviation is bound to its version, which now also moves
  with an approval's signature; approving stays bound to the action's state and implementation record (409).
- A person **records a deviation's investigation in the app**: Records › Deviations › one deviation is a page with
  the five steps as a meter (Investigation · Action · Approval · Effect · Closed; a step a deviation skips reads "not
  needed"), AQT's own records of the event (rule, source record, session, time) and one next-step block. *Record the
  investigation* opens a form whose fields are `aqt-capa investigate`'s flags, all empty at first (why chain one per
  line, root cause, its category and the factors from aqt-capa's lists, impact, evidence records); Enter adds a line in
  the why box and does nothing in a one-line field; typed text is kept per deviation in the page's memory until it is
  recorded or discarded. The pad says *You record: the investigation of DEV-…* with an optional reason, as the command
  has. `POST /api/capa/<dev>/investigate` writes the command's record under the signer whose key the passphrase
  unlocked, bound to the deviation's version (409 when stale); an input outside aqt-capa's rules comes back with its
  `field`. The *Investigation overdue* case offers the same form for each overdue deviation in turn, and *Copy for the
  agent* asks for a draft in plain text and for no `aqt capa` command. A deviation's page also holds closing without
  a corrective action, approving an implemented one and closing on an effective one; the Records sheet links to it.
- A person **confirms a manual check in the app**: the gate case with MANUAL_VERIFY_REQUIRED and the Checks step of
  the change page show one item at a time (what the plan says, where it stands and what the agent wrote, shown as
  data) with *I checked it: confirm* and *It does not hold: ask for changes*. Confirming writes the record of
  `aqt-change attest` under the signer whose key the passphrase unlocked (`POST /api/change/<project>/<plan>/attest`),
  bound to the plan version shown; the gate is evaluated again. The pad says *You confirm*, not *You sign*, for a
  record that carries no signature (also for CAPA decisions). `aqt-change attest` takes an optional actor and finds
  the plan by its full path.
- "Copy for the agent" on an overdue investigation or an expiring qualification asks the agent for the texts, never
  for a command line; block 4 says that recording the step needs a terminal for now, and the requalification command
  names the AI reviewer's run where the subject is one. Disconnect says what stays in the folder and how to remove it.
- *More* holds Activity, Projects, Records, Settings and Help, each with one sentence saying when you go there; every
  part of Records is one click from *More*. **Records** (`/records/<part>`) replaces Evidence and the Changes page:
  audit trail (with its state, *Verify again* and the review), held pages and trusted sources, agent actions,
  deviations, qualifications, *Verify a signature*, and past sessions with the **log check** (the session log against
  the hash AQT wrote to the audit trail, `GET /api/sessions/<id>/check`). Record lists are tables in a Wide window and
  stack into rows below 600 px; a record opens in a sheet. A link to one record selects it whatever list or state it
  is in, and the evidence checks (ALCOA++) show in place. Addresses of 0.3 (`/evidence/...`, `/changes`) keep working.
  A lost observation or a session that was not observed leaves the queue once a person marks it as seen on its
  Activity page (`POST /api/sessions/<id>/seen`, recorded as `ui.session.seen`); the session stays listed.
- **Projects** lists the connected folders with their light; a project's page (`/projects/<n>`) shows what the agents
  get there, its changes, its observed sessions and folders, and **Disconnect** (`POST /api/projects/disconnect`:
  AQT stops listing the folder; nothing in it changes). The **change page** reads like a case, with Plan, Checks,
  Review, Gate and Release as a five-segment meter and the options of the step that waits.
- **Settings**: You, Recording, Notifications, Appearance and language, Observation, Machines, App and updates, each
  row with one sentence of what it does; the checks of `aqt status` sit under *Diagnostics*. Test mode can be switched
  off (`POST /api/settings/test-mode`) and the log review's values returned to the built-in ones
  (`POST /api/trail/review-params/reset`), both recorded under the person's ID, also from their cases. **Help** holds
  the practice case, the keys, the words and the `aqt` command.
- The header readout, the Overview's headline, the REC lamp, the status rows and the count now come from one state
  (`static/state.js`). "Quiet" and "Nothing needs you" appear only while recording works, setup is done, the log is
  not in doubt and no case waits; otherwise the Overview says what is true and offers one primary action. REC reads
  *Rec off* in red while nothing is recorded, every row with a problem opens its fix, and a row that only informs is
  no longer a key.
- `aqt core --stdio`: the `count` of a `queue` event is now the number of cases in lane `now`, the number the app
  shows; `items` still holds the whole queue.
- Every case opens in the same four blocks: its kind, subject and age with one sentence of what happened, *Why it
  matters*, the *Evidence* in a screen, and *Your options*, each an equal key with its consequence and a line saying
  whether it can be undone. A case without a decision in the app offers *Copy for the agent* (a request to paste into
  the agent's session; nothing is recorded) and *Check again*; terminal commands, IDs and hashes sit under *Details*.
  Held content is *handed over*, plans and actions are *approved*, a finished change is *released*; handing over a
  held page still needs the whole page on screen first. On open the case title has the focus, so Enter and Space do
  nothing, and a read-only window explains itself where the options would be.
- Every signature goes through one sign pad, a sheet from the bottom: what you sign, who signs, the reason, the
  passphrase (with show and hide), *What exactly is signed?* and one *Sign* key. A wrong passphrase keeps the pad open.
  After signing, a *Recorded* module shows the record and offers the next case, or *Hide* (back to the Overview in a
  browser).
- The Overview takes each case's lane from the core (`lane`), names rows by kind and subject, and opens a change in
  progress on its change page.
- The page is the AQT companion's Instrument shell: one header (back key or the AQT mark, one status readout,
  a REC lamp that is green while the trail's writer runs, and *More*), one fluid column of at most 760 px, no rail,
  no inspector column and no top-level tabs. The colouring follows the system (Studio grey or Night shift) or is
  chosen under *More* (also Lagoon and Cold steel); fonts (Barlow, Barlow Condensed, IBM Plex Mono) and an icon
  sprite are bundled, so the CSP stays `'self'`. `aqt ui` serves the fonts from `static/fonts/`.
- The Overview (`/`) groups the queue into *Needs you now*, *For later* and *In progress*, says "Nothing needs
  you" with three quiet lines when nothing waits, and shows one notice with its fix when AQT itself needs a
  hand. It redraws itself when the queue changes, on each queue event of the desktop app and when the window
  becomes visible, keeping the scroll position and the focused row.
- *More* holds Projects, Changes, Evidence, Settings and a new *Help* page (`/help`: keys and words), the
  colouring and the language; in the desktop app also *Keep on top* and *Wide view*, when the app offers them.
  Every 0.3.0 page stays reachable and takes the new colours through a variable bridge. Esc closes a menu or
  sheet, else goes back one level.
- Overview cases carry `lane` and `state`. Writer and spool cases escalate after sustained interruptions.
- Stdio `queue` events include the current cases and their states, plus a `--lang en|de` option for titles.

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
