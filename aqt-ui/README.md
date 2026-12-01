# aqt-ui — one local page for the person who supervises the agents

Part of the **Agent Quality Toolkit (AQT)**. The toolkit's command-line tools are many; the person who has to act on their results is usually not the agent but you: a quality manager or a developer who supervises AI coding agents. `aqt-ui` gives you one web page on your own machine that answers **"Is everything in order, and what needs me?"** and lets you deal with each item.

It is optional. It reads the same files and calls the same package functions as the command-line tools, which keep working exactly as before, with or without it. It adds no record types and no new authority: every decision is signed with your passphrase-protected key and written by the owning package into the one audit trail, exactly as the command line would.

![Home: the "Needs you" queue, one line per case, most urgent first](docs/screenshots/home-queue.png)

## Start

It is part of the whole toolkit ([manual 1.3](../docs/manual.md#13-install-everything-recommended)), where `aqt ui` or `aqt-ui` starts it. On its own, with every view, in this folder of a clone of the repository ([manual 1.2](../docs/manual.md#12-get-the-code); the packages are not on PyPI yet):

```bash
uv venv .venv && uv pip install --python .venv/bin/python \
    -e ../aqt-spec -e ../aqt-trail -e ../aqt-quarantine -e ../aqt-signoff \
    -e ../aqt-change -e ../aqt-capa -e ../aqt-validate -e .      # Python 3.11+, Linux
.venv/bin/aqt-ui
```

`aqt-ui` prints a login link that works once and opens it in your browser. Press Enter in its terminal for a fresh link (older unused links stop working); Ctrl+C stops the server and ends every session. Each browser tab needs its own login link. Only `aqt-spec` and `aqt-trail` are required; a view whose package is missing says "not installed" and shows the command that adds it to this installation.

| Option | Meaning |
|---|---|
| `--port N` | TCP port on 127.0.0.1 (default: a free port) |
| `--read-only` | never allow decisions from this server |
| `--no-browser` | only print the link |
| `--config PATH` | settings file (default `~/.config/aqt/ui.toml`) |

Optional settings in `~/.config/aqt/ui.toml`:

```toml
port = 0                      # 0 = a free port at each start
open_browser = true
review_due_days = 7           # "Needs you": no signed trail review for this long
qualification_warn_days = 30  # "Needs you": a qualification expires within this many days

[changes]
projects = ["~/code/my-project"]   # repositories whose aqt-change gates to show
```

Everything else (trail location, evidence sink, signer registry) comes from the other tools' own settings and environment variables, so the page sees what the command line sees.

### For app builders: `aqt core --stdio`

`aqt core --stdio` (also `aqt-ui core --stdio`) answers the same JSON API without a web server, for a desktop app that starts it as its child process. It speaks newline-delimited JSON on stdin and stdout (protocol 1): first a `ready` event with what `GET /api/session` returns, then one response line per request `{"id", "method", "path", "body"}`, with the same `id`, the HTTP API's status and content type, and the answer as `body` (JSON), `text` or `base64`, plus `filename` for downloads. Requests may overlap, so match responses by `id`; closing stdin ends the core with exit code 0. There is no login, cookie or CSRF token, because only the parent process holds the pipes. The agent guard stays: if an agent's environment markers or an agent among the core's ancestors show up, the core is read-only, and `--read-only` turns decisions off on purpose. The full protocol is in the docstring of `aqt_ui/core.py`.

#### Overview and queue events

`GET /api/overview` returns an array of cases in `needs`. Each case has `id`, `key`, `lane`, `state`,
`severity`, `view`, `title`, `detail`, `ref`, `code`, `since` and `args`. A coded detail also has
`detail_code` and `detail_args`. The overview's `title` and `detail` are English.

The stdio core polls every five seconds by default and sends a `queue` event at startup and when case
IDs or states change. Its body has `count` (the cases in lane `now`), `items` (the current queue), `new` (newly appearing IDs)
and `removed` (an array of IDs). Each entry in `items` and `new` has `id`, `key`, `lane`, `state`,
`title`, `kind` (the overview's `view`) and `args`. Start the core with `--lang de` for German
queue titles or `--lang en` for the default English titles. The first event provides the full
queue in `items` and empty `new` and `removed` arrays for the 0.3.0 shell.

Use `id` and `state` together to detect a case worth surfacing again. A case that clears, including
a held case decided by another process, leaves `items` and its ID appears in `removed`.

| Overview key | Lane | State token |
|---|---|---|
| `case_held`, `case_held_tool` | now | `held` |
| `case_warned`, `case_warned_tool` | later, or now at 80% suspicion and above | `warned` or `warned_high` |
| `action_prepared` | now | `prepared:<version>` or `expired:<version>` |
| `action_unknown` | now | `unknown:<version>` |
| `plan_approval` | now | `approval:<plan-version-record-id>` |
| `release`, `finish_unbound` | now | `release:<finish-record-id>` or `unbound:<finish-record-id>` |
| `gate` | status for NO-GO, now for MANUAL_VERIFY_REQUIRED | `no_go` or `manual_verify_required` |
| `plan_error` | later | `error` |
| `trail_missing` | status during setup, now when there is evidence of a previous log | `first_run` or `missing` |
| `trail_broken`, `trail_changed`, `trail_problems` | now | `broken:<first-bad-seq>`, `changed:<cause>`, or `problems:<digest>` of the verification findings |
| `writer_down` | status, then now after more than 90 s | `waiting` or `paused` |
| `spooled` | status, then later after more than 120 s with the writer running | `waiting` or `backlog` |
| `alcoa_fail` | later, or status when covered by a trail case | `failed` or `covered` |
| `capa_candidates`, `capa_overdue` | later | `pending` or `overdue` |
| `qualification_expiring`, `qualification_expired`, `qualification_triggered` | later | `expiring`, `expired` or `triggered` |
| `review_due`, `review_params` | later | `due` or `changed:<digest>` of the parameter differences |
| `unanchored`, `test_mode` | later | `stale` or `enabled` |
| `refusals` | later | `refused:<latest-refusal-record-id>` |

The writer and spool timers start on the first observation and reset when their conditions clear
or the core restarts. The spool timer runs while there are waiting records and the writer is
running. A previous log is detectable if the core saw it or has evidence such as the writer's
lock file or a checkpoint. Integrity cases cover ALCOA++ Original, Accurate and Complete failures.
The `unanchored` case covers an Enduring failure for a missing time stamp.

## What the page shows

The page is one flow: the queue of what needs you, one page per case, and one page per change. The rail is sorted by what you do, not by tool: **Needs you**, **Changes**, **Projects**, **Evidence**, and **Settings** at its foot. The addresses of 0.2 (`/health`, `/trail`, `/quarantine`, `/signatures`, `/capa`, `/qualifications`) lead to their new place, so bookmarks keep working.

**First run.** While there is no trail or no signer, the page opens on a setup in six steps: welcome and language; who you are (name and role; the ID is made from the name, shown, and can be changed under *Customise*, checked as you type); your passphrase (typed twice, never stored); the audit trail and its background writer (aqt setup's own steps, each ticked off, with the fix when one fails); the first project (as below); done. A read-only page explains why it cannot set anything up.

**The status pill** at the top right says *Everything in order*, or the most important problem with its one fix (for example *Trail writer stopped — Restart*). **Settings** lists `aqt status` with a *Fix* for every problem the toolkit can fix itself and the command for the others, then your identity, the trail's health, the language, the `aqt` command and a short glossary (the everyday word first, the GMP term beside it). **Projects** lists the connected folders with `aqt project status`; *Connect a project…* shows, file by file, what `aqt project init` would add (hooks, deny rules, the agent-instruction block, the aqt-change settings, the listing in AQT, the commit-msg hook), each item can be left out, every changed file is backed up first and nothing is committed. Disconnecting is not offered yet.

**Home is the queue (*Needs you*).** One line per case, most urgent first: what it is, why it needs you and how long it has been waiting. A plan of a configured project has one line, for the step it stops at: its version to approve, a gate that is not GO, or a finished GO change to sign as released (*Release to sign*). An empty queue says "Everything in order" with the trail status line. Keys: `j` and `k` move through the queue, `Enter` opens a case, `n` opens the next case, `Escape` closes a sheet; letters never act while you type in a field.

**One page per case** (`/case/<id>`, so reload and back work). At the top the subject and its STOP point: what waits for whom (a red STOP when it waits for you). In the middle the evidence: the highlighted passages and the content (quarantine), the reasons and failing or stale receipts (gate), the action's specification and hash, the candidate's source (CAPA), the review parameters and worksheet (trail review), the refused attempts. At the bottom the allowed decisions, each with one sentence on its consequence and a button with a verb and an object. The button opens the **signing sheet**, the same for every signature: one sentence of what you sign (the meaning, the subject and a short summary), your ID, the reason and the passphrase, and *What exactly is signed?* with the content's hash; a wrong passphrase keeps the sheet open with a calm message. *Show as command* gives the equivalent `aqt` command; after a decision the page shows the record ID and time and offers **Next case** (`n`). Cases without a decision on the page (writer down, spool, trail changed, unanchored head, review parameters, overdue deviations, an expiring qualification) show the evidence and the exact command to run in your terminal. A read-only server hides the decisions and says why in a ribbon; when the trail writer is down, a banner on every page gives the command to start it.

![A case page: a held page, its STOP point, the evidence and the decision](docs/screenshots/case-quarantine.png)

**One page per change** (`/change/<project>/<plan>`): the plan's timeline **Plan → Checks → Review → Gate → Release**, each step with its state (done, waits for you, waits for evidence) and its evidence, the current STOP marked. When the gate is GO and the change is finished, the page offers **Sign released** and shows whether the change is released, with the signatures and the manifest to download. A prepared action is not shown on the change page: nothing in its specification names the change it belongs to.

![The change page: the timeline with the STOP at Release](docs/screenshots/change-release.png)

**Evidence and Settings** keep every record reachable for a closer look; auditors use them read-only:

| View | What you see | What you can decide here |
|---|---|---|
| Settings | Trail status (intact or broken from which record), writer and spool, test mode and the review parameters (both from `trail.toml`, which any process of your user can edit: test mode and parameters that differ from aqt-trail's built-in defaults are also cases in the queue), ALCOA++ per attribute, tool health, refused attempts of the last 24 hours | – |
| Evidence: Audit trail | Records page by page (100 at a time, newest first) with filters kept in the address, claimed actor next to the observed process chain and its chain status (a human claim the writer could not confirm is marked "unconfirmed", as in the review), detached signatures with their verification status, the stored record as text, verification on demand | **Sign the audit-trail review** (prepare the worksheet, which shows the profile's parameters and, prominently, those that differ from the built-in defaults and test mode; set a disposition per finding, sign); **download a verification bundle** (no passphrase, records nothing) |
| Evidence: Held pages | Held and warned cases with the suspicious passages highlighted and hidden characters made visible, the full content in pages of 200,000 characters; trusted sources | **Release** (once the whole content was on screen) or **declare a threat** (the highlights are enough, because a threat keeps the content withheld); **trust a source** until a date, or revoke that trust |
| Changes (an area) | Release gates (GO, NO-GO, MANUAL) with every reason in words, receipts with their test counts, approval state, a link to each change page; prepared actions | **Approve the plan version** shown; **approve** or **reject** a prepared action |
| Evidence: Signatures | Verify a file, record or hash, with the signature manifest to download; the signer registry | – |
| Evidence: Deviations and CAPA | Candidates first when there are any, deviations with their timeline, effectiveness results, trend summary | **Accept** or **dismiss** a candidate, **approve** an implemented corrective action, **close** a deviation |
| Evidence: Qualifications | Qualified detectors and AI reviewers, valid until when, recorded requalification triggers, the thresholds file in use | – |

The case pages use the same panels and the same server checks as these views.

How each decision is recorded, as the command line does it:

- **Trust a source** is `aqt-quarantine trust-source`: a signed `quarantine.source.trusted` record. Trust only lowers the band for content that arrives later from that domain; it releases no held case, and the page says so.
- **Approve the plan version** is `aqt-signoff sign --record <approval target> --meaning approved` over the plan version the gate shows. The project folder comes from `ui.toml` and is passed explicitly.
- **Sign released** is `aqt-signoff sign --record <change.finish record> --meaning released`, as in step 11 of the change workflow. In this order: the agent check, before the signer is even looked up (a refusal is recorded as `signoff.refused`); the plan by its registered id and the file shown; a fresh gate evaluation, not the one-minute cache, which must be GO (NO-GO and MANUAL are refused, nothing is signed); the `change.finish` record must be this change's: aqt-change's local copy names it, but that copy can be written by the agent's user, so the record signed is the copy in the evidence aqt-signoff reads, and it must be a `change.finish` record of this plan and file, the same as the local copy, in the trail when a trail is in use (as aqt-change confirms receipts), with a commit (or recorded head) in this repository's history that carries the `AQT-Finish` trailer, and the plan's latest finish; and it must be a finish of what the fresh gate evaluated: the plan version accepted now, the receipts the gate counts now and, when finish committed, HEAD or a commit with HEAD's files (after `finish --no-commit` the record names only the head before the change, shown as such; receipts and plan version bind it). After later commits, checks or plan versions the page says the change moved on and asks to finish it again; the page shows the finished commit next to HEAD, the record's own author next to the sender the trail writer observed, and names the commit (and HEAD when it differs) in the signature subject; otherwise the page shows the discrepancy instead of a release state, the queue lists it, and nothing can be signed; that record and its hash must be the ones shown; a valid "released" signature by the same signer refuses a second one; then aqt-signoff's own rules of `[policy.released]` in `signoff.toml` (roles, distinct from the author), which the page shows, and the unlock of your key. Whether a change is released is verified as `aqt-signoff verify --record <change.finish record> --require released` does, without recording anything.
- **CAPA:** aqt-capa records accept, dismiss, a deviation's investigation and close without a signature, under the identity it is given. The page first unlocks the chosen signer's key with your passphrase (a failed unlock is recorded as `signoff.auth.failed`) and then lets aqt-capa record the decision under that signer. The record names the signer but carries no signature, so the record alone does not prove who decided. A corrective action is approved as aqt-capa recommends: an aqt-signoff signature with the meaning "approved" over its implementation record, which aqt-capa then reports as `signed-verified`. Closing needs a recorded investigation and, with actions, a passed effectiveness check; a deviation without actions can be closed with a justification. The investigation (Records › Deviations › the deviation, or the overdue case) is `aqt-capa investigate` (`POST /api/capa/<dev>/investigate`): the form's fields are the command's flags, all empty at first, with the categories and the number of whys from aqt-capa; it is bound to the deviation's version as shown (409 when another record came since) and refused from an agent (recorded as `capa.refused`). A corrective action is planned (`POST /api/capa/<dev>/actions`, `aqt-capa action plan`), its change recorded by a person who made it (`POST /api/capa/actions/<id>/implement`, `aqt-capa action implement` with a reason, bound to the file's content shown: 409 when it changed) or by the agent with its own command, and cancelled with a reason (`.../cancel`). The person who implemented an action never approves it in the app. Decisions about a deviation are bound to its version: its latest CAPA record and the records of its actions' approvals (an approval in the app is a signature, not a CAPA record); approving is bound to the action's state and implementation record.
- **Qualification:** a test run that waits for a decision is found in the evidence (`validate.report`), its folder in AQT's runs folder (where `aqt-validate detector|reviewer run` writes it without `--out`); `GET /api/qualifications` lists it under `waiting`. `POST /api/qualifications/decide` is `aqt-validate qualify` with approve or reject, under the signer whose key the passphrase unlocked (no signature, as on the command line), bound to the report's hash (409 when the report or the waiting run changed). A run that is not `meets` is only rejected; a run whose protocol is not the one locked for its subject now is not decided.
- **Audit-trail review** is `aqt-trail review run` and `review sign`. The independence rule holds: a person who acted in the reviewed period cannot sign its review, and a refused attempt is recorded as `trail.refused`. The page signs the worksheet that this server prepared and showed you, not the `worksheet.json` file, which any process of your user could edit in between.

**Language.** The switch in the top bar shows English (the default) or German labels, with German quality terms (Freigabe, Abweichung, Wirksamkeitsprüfung, Audit Trail, Prüfpunkt, Bedeutung der Unterschrift). The choice stays in the browser's `localStorage`. Evidence, record content and the tools' own messages are never translated.

![The queue in German](docs/screenshots/home-de.png)

Opening or refreshing a page never writes evidence. Two tools keep working state of their own when they are read, as their command lines do: aqt-capa refreshes its candidate index, and `aqt-change gate` may note that a plan's history moved on.

## Security model

The threat picture is the toolkit's own: one person on one Linux machine, AI agents running as the same user next to the page and possibly steered by injected content, and quarantined text that is hostile by definition.

- **Local only.** The server listens on `127.0.0.1` and answers only requests whose `Host` is `127.0.0.1:<port>` or `localhost:<port>`. For use from another device, forward the port over SSH; there is no option to listen elsewhere.
- **One-time login.** The printed link carries a random token that is exchanged once for a session (gone when the server stops). The browser is not started with the link, because every local user can read a command line: it is started with a private page (a `0600` file in a `0700` folder `~/aqt-ui-login-*`) that forwards to the link and is deleted once a link was used and when the server stops. The folder is in your home directory because snap-packaged browsers (Ubuntu's default Firefox and Chromium) cannot read `$XDG_RUNTIME_DIR` or the host's `/tmp`; a hidden folder would not work either. If the browser still cannot open the page (for example a Flatpak browser), use the printed link. After a crash a folder with a dead link may remain; delete it. A fresh link makes older unused links invalid, and every use of a link is printed in the terminal, so a session that someone else started shows up there. A copy of a used link in terminal scrollback is useless.
- **Cookie plus session key.** Browsers send cookies for `127.0.0.1` to every port, so any other local web server you open in the same browser receives the session cookie (`HttpOnly`, `SameSite=Strict`). The cookie alone is therefore no session: every API request must also carry the session key in a header. The page receives the key once, with the login, and keeps it in the tab's `sessionStorage`, which is separate per port; no answer to a request with only the cookie contains it. A cookie set by another local page, even a malformed one, does not lock you out.
- **Every change is checked.** Each request that changes something must also carry the server's own `Origin` and a JSON body.
- **Untrusted text stays text.** A strict Content-Security-Policy allows only the page's own script and style; evidence is put into the page as text, never as markup, so a quarantined page cannot run code or fake a passphrase prompt. Hidden characters (bidi overrides and isolates, zero-width and other invisible format characters, control characters) are shown as `<U+XXXX>` in every text on the page, including the command of a prepared action, so text cannot read differently from what is stored.
- **The passphrase is asked for every decision.** It travels once in the body of that one request over loopback, unlocks the key, and is dropped. It is never written to disk, a log, a cookie, browser storage or an address. The request log holds method, path, status and duration only.
- **You sign what you see.** Each decision carries the hash or version shown on screen (case content, action, plan version, change.finish record, implementation record, worksheet, deviation state, trust entry). If it changed in the meantime, nothing is signed and the page says so. Held content is shown, and can be released, only while the stored text has the hash recorded when the case was opened, the hash the release signs. A release is offered, and accepted by the server, only after this browser session was shown every page of that text; the highlighted passages alone are not enough. Declaring a threat keeps the content withheld, so it may rest on the highlights. A later `quarantine.held` line for an existing case cannot change the case or its highlights (aqt-quarantine keeps the first and lists the ignored line on the case). A prepared action is shown as decidable only while its stored specification hashes to the action hash that is signed. The review signed is the worksheet shown, bound by a digest from display to signing.
- **A green trail means the current file.** "Intact" holds only while the trail file still starts with exactly the bytes the last check verified. If the file is replaced, truncated or those bytes change, the page shows "changed since the last check" (critical in "Needs you") until you verify again; records appended later count as not yet verified.
- **Agents cannot decide through the page.** At start, `aqt-ui` runs the toolkit's agent check (agent environment markers, agent processes among its parents, an interactive terminal). Started inside an agent session it still runs, but read-only, with a ribbon that names the markers it found; an agent can show you the state, as the command line allows. In addition, for every decision request the server finds the process on the other end of the connection and checks its parents and the agent markers in its environment: a request sent by `curl` under an agent, or by a process that carries an agent's environment variables, is refused, and so is a request from another user's process or one that cannot be identified. Each refusal is recorded by the owning package (`quarantine.refused`, `signoff.refused`, `capa.refused`, `trail.refused`) and shows up in the trail and on the Overview. The terminal log names the process (pid, uid, parents) behind every decision request; the decision record itself describes the aqt-ui server process, which is what the trail writer observes.
- **Bounded requests.** Each connection has a 20-second read and write timeout, at most 32 connections are handled at once, request bodies are limited to 64 KiB (a negative or malformed `Content-Length` is refused), and file verification reads only regular files up to 64 MiB.

A detached signature in the record inspector is shown with its status against the signer registry, its keys checked against the trail's enrolment records (`valid`, `invalid`, `revoked`, `unknown-key`), not as signed because the record carries one.

**Limits of Sign released.** In user mode the agent runs as the same user as aqt-change, so aqt-change's local ledger (`.git/aqt-change/`: the record mirror and the plan state) can be written by the agent. The page does not rely on it alone: the record signed is the copy in the evidence aqt-signoff reads (with a trail in use, confirmed by the trail as aqt-change confirms receipts), and it must be this project's own finish of what the fresh gate evaluated: recorded in the plan state's history with one of its plan versions, the plan completed, the accepted plan version, the receipts the gate counts, run on this repository's history since the plan's base commit, and HEAD's files. What it cannot rule out: an agent that edits the plan state file and writes its own finish record through the writer can produce a record that passes these checks. Such a record still names exactly the receipts, plan version and files the gate evaluated, so the signature covers the tested state, but aqt-change finish's own steps are skipped (the open-task acknowledgement; open tasks are therefore shown on the Release step). Receipts and finish records name no repository: when two projects share the plan id, the base commit and the tested files, a receipt of one cannot be told from the other's, and an agent that also edits the plan state can get the other project's finish offered for signing, which would then show that change as released too. Without a trail, nothing confirms the records beyond the evidence files, which the agent's user can also write. The trail under a separate user (manual 3.8) and the gate in CI are the stronger setup.

What this does not protect against, as for the rest of the toolkit: an agent that learns your passphrase; an agent that drives your own browser and gets you to type the passphrase into a decision it prepared (the decision panel therefore shows plainly who signs, with which meaning, over which content); and a same-user process that deliberately works around the checks, for example one that detaches from the agent and clears its environment, reads the private login page before the browser does, or swaps the trail file exactly while it is being verified. A same-user process can read the files the page shows anyway. The agent checks are a guard, not a boundary. The passphrase is the real control.

## Limits of version 0.3

- The browser page takes decisions on Linux only: it finds the program behind each request in `/proc/net/tcp`. On macOS and Windows, use the desktop app. A light design; a quiet dark variant follows the system setting.
- Signing a file or a record other than a plan version or a finished change, the rarer CAPA steps of a person (opening or reclassifying a deviation by hand, extending an effectiveness window) and writing or locking a validation protocol stay in the terminal for now. A deviation's investigation and its corrective action, and the decision on a qualification run, are recorded in the app.
- Large trails: the Trail list is paged on the server, and the Overview reuses what it derived from the trail until the trail grows. With 50,000 records the first request reads the trail once (about 0.6 s); after that the Overview and any page answer in a few milliseconds (measured by the test suite). The full verification still reads the whole trail, at start and on demand; records added since are shown as "not yet verified". After the file changed, the status hashes the verified part once more to see that it is unchanged.
- Gate evaluation runs `aqt-change gate` for each configured plan and is cached for a minute.
- aqt-sensei's owner decisions stay in the terminal by design.

![Phone: a case page in one column](docs/screenshots/phone-case.png)

The screenshots come from a throw-away demo environment (synthetic projects, demo signers, `example` domains), seeded and captured by a script running inside an AI agent session. That is why ALCOA++ "attributable" fails in the queue: the toolkit noticed the agent, as it should ("enduring" fails because an offline demo has no RFC 3161 anchor). Started inside an agent session the real `aqt-ui` is read-only; the pictures with decisions on were taken with the same test set-up the test suite uses.

## Tests

```bash
scripts/test_all.sh aqt-ui      # from the repository root
```

The tests start the server and a real aqt-trail writer in throw-away directories and cover login (no token in the browser's command line), cookies and the session key, the Host, CSRF and Origin checks, request limits, read-only mode, the peer check, stale views and a wrong passphrase for every decision; substituted quarantine content, worksheets and action specifications, release only after every content page was shown, journal lines that try to reopen a case, the record inspector's attribution and signature status, and a trail changed after a good check; each decision end to end (release, threat, action approval, trust and revoke, plan approval, release of a finished change, CAPA accept, dismiss, approval and close, review signing with the independence rule, export), including that the passphrase appears in no response, log line or file; Sign released only on a fresh GO gate, over the record shown, once per signer and under `[policy.released]`; one queue entry per plan; the case and change pages served as the page shell; the German labels; and paging and response times with a generated 50,000-record trail.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
