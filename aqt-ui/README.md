# aqt-ui — AQT in the desktop app and browser

`aqt-ui` provides the interface for the [Agent Quality Toolkit](../README.md). Open **Overview** to see what needs your decision, **Sessions** to inspect what your agents did, and **Log** to verify or export the trail. The desktop app uses the same interface as the local `aqt ui` web page. Both use the packages' existing commands and records.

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
quality_module = false        # enable deviations, qualification and log reviews
review_due_days = 7           # days between signed trail reviews, when enabled
qualification_warn_days = 30  # warn this long before a qualification expires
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
queue in `items` and empty `new` and `removed` arrays.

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

The navigation is **Overview · Sessions · Log · More**. Bookmarks for `/activity` and `/records/sessions` open **Sessions**. Other `/records/…` links lead to **Log**.

| Where | What you do |
|---|---|
| **Overview** | Act on cases under **Needs you now**. **For later** shows items that can wait, and **In progress** shows changes for projects with change checks enabled. |
| **Sessions** | Start an observed session, follow or stop a running session, and inspect earlier sessions. Each finished session can be checked against the hash in the audit trail. |
| **Log** | Verify and export the trail, browse records, review held pages and trusted sources, approve prepared actions and verify signatures. With the optional quality process on, **Deviations** and **Qualifications** also appear here. |
| **More** | Open **Projects**, **Settings** or **Help**. |

Setup starts the recorder and asks for your name and signing passphrase. The role and signer ID are under **Details**. Connect a folder in setup or from **More → Projects → Connect a project…**. AQT previews the files it will change and backs them up before writing. **Change checks** start off for newly connected folders. To enable them, select the option when connecting or switch it on from the project's page. From that page you can also **Remove AQT from this folder…** with your passphrase and a reason. The CLI equivalent is `aqt project remove`.

Under **More → Settings → You**, **Replace my key…** uses the current key to approve its replacement. **Recording → Test mode** is a switch. Enabling it lets test time stamps count and asks for your passphrase. **Optional parts → Quality process** enables deviations, corrective actions, qualification and periodic signed log reviews. The quality process starts off. **Appearance and language** sets the display language and text size.

Open a case to read its evidence and choose an action. Signing shows the subject, meaning and content hash, and asks for a reason and your passphrase. A held page must be shown in full before you can hand it over. **Details** gives the command where a step needs the terminal. The optional quality views can record an investigation or corrective action and approve or reject a qualification run. Defaults allow one person to complete the workflow. Team policies can require a second person. [Signing and review policies](../docs/manual.md#54-one-developer-or-a-small-team).

On Linux, **Sessions → Files read** shows the files opened by programs in the session. A session's own mounts can make coverage partial. On macOS, session **Details** shows the upper bound on program starts across the Mac during the session, alongside how many AQT saw in the session. [Observation coverage by platform](../README.md#what-aqt-observes-on-each-platform).

### How decisions are recorded

- Handing over held content, declaring a threat or trusting a source writes the same records as the quarantine commands. Trust affects later content from a source.
- Plan approval, action approval and release signing use aqt-signoff. A change page traces **Plan → Checks → Review → Gate → Release** and offers release signing when the finished change has a fresh GO gate.
- The optional deviation views use aqt-capa to record investigations and corrective actions. Corrective-action approval signs the implementation record. The optional qualification view uses aqt-validate and binds the decision to the exact report shown.
- With the quality process enabled, **Log** can prepare a review worksheet and sign the digest of the displayed worksheet. The review follows the policy in `trail.toml`.

Opening or refreshing a page writes no evidence. With the relevant features enabled, the CAPA view can refresh its candidate index and a change gate can update its local plan state.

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

## Limits of version 0.4

- The browser page accepts decisions on Linux, where it identifies the program behind each request using `/proc/net/tcp`. On macOS and Windows, use the desktop app for decisions.
- Adding a person, changing policies, signing files, using Sensei or Egress, manually opening or reclassifying a deviation, extending its effectiveness window, and writing or locking a qualification protocol use the terminal or settings files.
- Large trails: the Trail list is paged on the server, and the Overview reuses what it derived from the trail until the trail grows. With 50,000 records the first request reads the trail once (about 0.6 s); after that the Overview and any page answer in a few milliseconds (measured by the test suite). The full verification still reads the whole trail, at start and on demand; records added since are shown as "not yet verified". After the file changed, the status hashes the verified part once more to see that it is unchanged.
- For projects with change checks enabled, gate evaluation runs `aqt-change gate` for each configured plan and is cached for a minute.

## Tests

```bash
scripts/test_all.sh aqt-ui      # from the repository root
```

The tests start the server and a real aqt-trail writer in throw-away directories and cover login (no token in the browser's command line), cookies and the session key, the Host, CSRF and Origin checks, request limits, read-only mode, the peer check, stale views and a wrong passphrase for every decision; substituted quarantine content, worksheets and action specifications, release only after every content page was shown, journal lines that try to reopen a case, the record inspector's attribution and signature status, and a trail changed after a good check; each decision end to end (release, threat, action approval, trust and revoke, plan approval, release of a finished change, CAPA accept, dismiss, approval and close, review signing with the independence rule, export), including that the passphrase appears in no response, log line or file; Sign released only on a fresh GO gate, over the record shown, once per signer and under `[policy.released]`; one queue entry per plan; the case and change pages served as the page shell; the German labels; and paging and response times with a generated 50,000-record trail.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
