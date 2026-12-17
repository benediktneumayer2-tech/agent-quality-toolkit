# Security policy

Agent Quality Toolkit handles signatures, hash chains and sandbox boundaries, so security reports are welcome.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting ("Security" tab → "Report a vulnerability") instead of a public issue. Include the package, version, a description and, if possible, a reproduction. You will get an answer within two weeks.

## Scope

In scope: signature and chain verification that accepts tampered records, signature statements that can be replayed or rebound to other content, agent-context checks (`require_human`) that an agent can bypass without operating-system access, sandbox escapes in aqt-sensei, traffic that leaves the aqt-egress box without passing its proxy or without a record, the box reaching the host itself, the CA key or the AQT folders, and secrets reaching evidence records.

Out of scope: attacks that need the owner's private keys or passphrases, root on the host, or a modified installation; detector evasion by adaptive prompt injection (detectors are a triage layer, see the README's honest scope); data hidden inside traffic that aqt-egress lets through (stage 6 observes and blocks nothing).

## Threat model in brief

The adversary is an AI agent that runs as your Linux user and has your file permissions. Human decisions use a passphrase-protected key. Agent-session checks help catch accidental use. In the default user mode, a same-user agent can read the writer's service key and rewrite the trail. Keep a signed head copy on another device or use a trusted RFC 3161 time stamp to check the history it covers for rewrites or truncation. Separate-user mode limits the agent's access to the trail and the writer's key.

Since the October 2026 review and its fix rounds:

- **Keys.** Passphrase-protected keys use scrypt and AES-256-GCM. Keys from earlier versions are re-encrypted at their next use or with `aqt-signoff rekey`; backup copies of those older key files keep the weak encryption, so replace them.
- **Enrolment is counter-signed.** `signers.json` is configuration, not trust. A key counts only when the evidence (the trail, when there is one) holds its own signed enrolment request and, for everyone except the very first signer, an approval by an enrolled signer made with that person's passphrase (`aqt-signoff signers approve`). A key an agent creates and enrols itself stays *pending*, and a copy of an enrolment request counts once. `aqt-signoff signers export` writes the registry together with these records, so that someone on another machine checks the keys the same way. aqt-signoff, aqt-trail (review signatures), aqt-quarantine (decisions) and the aqt-ui record inspector apply these rules when aqt-signoff is installed; without it, aqt-trail and aqt-quarantine rest on `signers.json` alone and say so.
- **Limits of the enrolment check.** The first enrolment of an empty evidence store counts without approval: enrol yourself first and check the first signer that `aqt-signoff signers check` and `aqt status` name. After every key was revoked, the next new key counts without approval (a *re-bootstrap*, so that a solo owner can recover). `signers check`, `aqt-signoff verify` and `aqt status` keep flagging it for good: only a key that counted before it could confirm it, never a key it approved. A forged unsigned revocation of every key followed by a new enrolment looks the same; `signers check` reports every revocation that neither the revoked key nor another counting key signed, and the re-bootstrap warning names those before it. Treat an unexpected re-bootstrap as an incident, and enrol a second person in time, so that a lost key is replaced through an ordinary approval. Without a trail, an agent can reorder or delete records in the plain evidence file. After adding aqt-trail later, run `aqt-signoff signers import` once and read its preview; a second import is refused, and records added to the old file later are never imported.
- **Signatures count once.** A copy of a signed statement in another record is a replay (`invalid`), and a copied audit-trail review counts once. A quarantine decision acts only through what it signs, once, in the order it was signed.
- **Verification is strict.** `aqt-evidence verify` and `aqt-trail verify` accept only canonical record lines, and `--require-signature` needs `--key`.
- **Bundle checks use separate trust sources.** Pass a service key you kept separately with `--pin-key`. Without it, `aqt-trail verify --bundle` checks signatures against keys from the bundle and warns. It uses your local signer registry by default, or the one you pass with `--signers`. Pass the trusted time-stamp CA with `--tsa-ca`. The bundled signer registry and ordinary CA file are for reference. Bundle verification can use the bundled TEST ONLY CA with explicit `--test-tsa` for tests. The manifest contains checksums and carries no signature. Use `--heads` to compare against independently kept heads.
- **Test time stamps count only in test mode.** Any client may ask the writer for a TEST ONLY time stamp; it counts as an anchor only with `--test-tsa` or `[anchor] test_tsa = true`. aqt-ui shows test mode, and review parameters that differ from the built-in defaults, before you sign a review.
- **Attribution is a heuristic.** The trail writer records how far it could follow the sender's process chain (`observed.chain_status`), and a record that claims a person counts as attributed only with a complete chain without an agent in it; a record pushed through the writer's drain operation is judged by the process that pushed it. A process started with `setsid -f`, `systemd-run --user` or `tmux send-keys` into a person's shell can still look complete.
- **Change control with the trail.** With aqt-trail in use, aqt-change counts a receipt or review only when the trail holds the same record, received from its sender over the writer's socket. Commit `require_trail = true` and the writer's key id (`trail_keys`) in the project's `.aqt/change.toml`, so that the agent's environment can neither switch this check off nor point it at a log the agent wrote; gate policy committed there cannot be relaxed by the user configuration. The tree fingerprint hashes every tracked file instead of trusting `git status`; only `.gitignore` files that are part of the repository leave a file out of it; every check run gets a fresh, empty Python bytecode cache; and `finish` refuses to leave a tested change out of its commit. The plan's base commit is checked against its `begin` record, so editing it does not drop the project settings (`plan_base_mismatch`). Limits: a same-user agent can still send a made-up receipt through the socket (the trail keeps its process chain); in user mode it can read the service key, so the key pin is real only in separate-user mode; aqt-change's local copy still decides which records belong to a project; ignored files that a run may load besides Python bytecode (compiled modules, other tools' build caches, the virtual environment) are not checked. A gate is only as trustworthy as the environment and the working tree it runs in: run the gate that decides on a clean checkout in CI.
- **The local web page.** The aqt-ui cookie alone is no session: every request also needs a session key that the page keeps per browser tab. A release is offered only after every page of the held content was shown in that session; a threat may be declared from the highlighted passages, because it keeps the content withheld.

**The outbound box (aqt-egress, optional)** is a new trust boundary: the agent and everything it starts run inside a bubblewrap box, the recording proxy outside it. In stage 6 (observe and record) it guarantees:

- nothing leaves the box without passing the proxy (where nftables works, direct connections to IP addresses on any port and DNS queries to outside resolvers too), and each upstream connection gets an `opened` record before any data flows on it;
- the box cannot create user namespaces, change its firewall, see or signal the proxy, reach the host's own loopback or its other addresses (except local endpoints you configured), or write the AQT folders and the installation the recorder runs from.

It does not guarantee:

- a closed channel: it blocks nothing, and data can ride inside traffic that it lets through, such as an LLM request or a git push;
- anything about Unix sockets outside `/run` (for example in `/tmp` or in the home folder): they stay reachable from the box and may act outside it; `--private-tmp` closes those in `/tmp`;
- that the box cannot add records of its own to the trail (through the shared spool or the writer's socket); `aqt egress report` counts only records the writer saw coming from the session's launcher, or drained by a launcher or a process outside any box, and lists the rest as unverified.

A launcher killed before it releases the box never starts the command: the box starts only on a random token that the launcher writes after its setup.

**The CA key.** The proxy reads TLS with a private CA, created once in `$XDG_STATE_HOME/aqt/egress/ca/` (files 0600, folder 0700). The box sees only the certificate: the key, the body store and the fingerprint key lie in a folder that is empty inside the box. The CA is trusted only inside the box, through environment variables and a certificate bundle mounted there; it is never added to the system's trust store. Any process of your user outside the box can read the key and make certificates that programs inside the box trust; nothing outside the box trusts them. Deleting `ca/` makes the next session create a new CA, and each session record carries the fingerprint of the one it used.

The full list of limits is in the [review report](docs/security-review-2026-10.md#limits-that-remain) and in the "Threat model and limits" section of each package README.

## Review status

In October 2026, AI reviewers running models from two vendors reviewed the code at commit `363b445` from the position of a same-user agent. This was an AI-assisted review, not a professional security audit. Fresh AI verifiers then checked the fixes twice; each time they found most of them sound, some only partly, and some new problems, which three further fix rounds addressed. After four fix rounds and two verifications, no open high-rated finding is known; the fixes of the fourth round have not been verified yet. Every finding, its fix or documented limit, the verifications and what remains open are in the [review report](docs/security-review-2026-10.md).

aqt-egress, added after that review, had its own AI-assisted review before release, again not a professional audit; its fixes are listed in its [changelog](aqt-egress/CHANGELOG.md).

Version 0.5.0 is a preview. The October report applies to the code it reviewed. See the [current observation and update limits](docs/technical-documentation.md#83-observation-and-050-limits) for 0.5.0.
