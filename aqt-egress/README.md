# aqt-egress

**The outbound checkpoint for AI coding agents: everything the agent sends leaves its box through one proxy, and every request is recorded with the process that sent it.**

Part of the [Agent Quality Toolkit](../) (AQT). Python ≥ 3.12, Linux or macOS, Apache-2.0. Optional: nothing changes for you unless you start a session with `aqt egress run`.

This is the first stage: **observe and record**. Nothing is blocked, held or changed. Checks against the task, scanners and holds come in later stages.

## The problem

A coding agent can send what it reads to any host it can reach: in a `curl` it writes itself, in a package script, or in a tool call it was talked into. Sandboxes of agent harnesses usually say at most *which host* was contacted. Afterwards nobody can show *which program* sent *what*, or whether it fitted the task.

`aqt-egress` runs the agent in a box whose only way out is a proxy you control. Each request goes into the AQT audit trail with:
- the process chain inside the box that sent it (for example `curl < bash < claude`);
- the destination as asked, the address it went to, the protocol and TLS mode;
- method, path, header names, sizes, body hashes and short masked excerpts (credentials only as fingerprints);
  for LLM API destinations no text at all, only the structure of the request (provider, `model`, messages and roles, tool names).

## 60-second quick start

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ../aqt-spec -e .   # needs bubblewrap (bwrap)
source .venv/bin/activate
aqt-egress run -- claude                   # any command: the agent, a shell, a build ...
aqt-egress report                          # who talked to whom, per session
aqt-egress status                          # box support, CA, last session
```

Run it in this folder of a clone of the repository ([manual 1.2](../docs/manual.md#12-get-the-code)), on Python 3.12 or newer; the packages are not on PyPI yet. aqt-egress is also the optional extra `egress` of the whole toolkit: `-e "aqt-cli[egress]"` in its install ([manual 4.10](../docs/manual.md#410-watching-what-an-agent-sends-out-aqt-egress)). `aqt egress …` and `aqt-egress …` are the same command.

Records go where all AQT records go (`aqt_evidence.open_sink()`): to the aqt-trail writer when it runs, otherwise to the fallback file. While a trail's writer does not answer, they wait in aqt-egress's own spool (hidden in the box, never the shared spool the box can write) and are drained into the trail at the next session or with `aqt egress drain`. `aqt-trail verify` checks them like any other record.

## How it works

1. **The box.** bubblewrap with its own user, network, PID and IPC namespaces, `--disable-userns` (no `unshare` inside) and `--die-with-parent`. The command starts only after the network is ready (`--block-fd`). On macOS a Seatbelt profile instead: the box may connect only to the proxy's port on the host's loopback; what it cannot do that the Linux box does is listed in [docs/box.md](docs/box.md#macos-the-seatbelt-box).
2. **The listener.** The proxy on the host enters the box's network namespace (the user owns it, no privileges needed), opens its listening sockets there and leaves again. No relay process runs inside the box. mitmproxy serves these sockets in the `aqt egress run` process.
3. **What the agent sees.** `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` (and the lower-case forms) point at `127.0.0.1:3128` inside the box. A private CA, created once, is trusted through `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `GIT_SSL_CAINFO`, `PIP_CERT`, `NODE_EXTRA_CA_CERTS` and a combined system bundle. Its key is not visible inside the box.
4. **Name lookups.** The box's resolver answers every name with the listener's address and records it. Names are resolved upstream only by the proxy. A client that ignores the proxy variables still reaches ports 80 and 443 this way; the proxy takes the destination from the TLS server name or the Host header.
5. **Everything else.** Where nftables works in the box's namespace (verified on Ubuntu, kernel 7.0), every other TCP connection is redirected to the proxy too (original destination from the kernel), UDP DNS queries to any server are answered by the box resolver, and all other traffic to outside addresses is dropped. Without nftables those connections fail. See [docs/box.md](docs/box.md).
6. **Attribution.** For each connection the proxy finds the client socket in the box's `/proc/net/tcp` by both of its ends, and the box process holding it, then walks the parents up to the command you started. `chain_status` (`complete`, `partial`, `shared`, `unavailable`) says how far that evidence goes, as in aqt-trail; `shared` lists every process that holds the socket. Pids, start times and the executable path come from the kernel; command names and arguments are what a process says about itself.
7. **Streaming.** Bodies stream through: hashed, counted and (in full mode) spooled as they pass. A streamed LLM response reaches the agent chunk by chunk.

**Files stay as they are**, so the agent keeps its configuration and your project. The exceptions:
- `/run` is empty: the host's service sockets (D-Bus, systemd, systemd-resolved, docker, libvirt, your runtime folder) are not reachable; the trail writer's socket is put back read-only.
  Side effect: keyrings reached over the session D-Bus (`gh`, git's libsecret credential helper, other secret-service clients) and aqt-sensei's bridge sockets do not work in the box; use file-based credentials there.
- Hidden: the egress state (CA key, body store, fingerprint key), the quarantine state, the X11 and tmux socket folders in `/tmp`.
- Read-only: the AQT configuration and state folders (the spool folder stays writable), the cgroup files (the proxy runs in your cgroups too: the box cannot freeze or kill it) and the folders aqt-egress runs from (its Python, packages and sources, so the box cannot change the next session's recorder; with an editable checkout this includes the aqt-egress and aqt-spec source folders).
- The programs that build the box (bwrap, nft, ip) are taken only from root-owned system folders, never from `PATH`; the session record holds their paths and hashes and the firewall table as the kernel reports it.
- With `--private-tmp`: a fresh, empty `/tmp` (the project, the home folder and the AQT folders are put back where they live under `/tmp`). This also closes other programs' Unix sockets there.
- `AQT_AGENT_SESSION` and `AQT_EGRESS_SESSION` name the egress session, so records from agent hooks inside the box can be matched to it (and AQT's human checks see an agent).

## Records

| Type | Action | What it holds |
|---|---|---|
| `egress.session` | `started`, `ended` | session ID, command (masked), project and its `require`, mode `observe`, store, excerpt length, retention, CA fingerprint, box facts (bwrap version, kernel, network setup, hidden and read-only folders), policy version `none`; test options if any were in effect; at the end the exit code, duration, counts (requests, connections opened, bytes, refused, store and hook errors, lookups) and where the records went (trail, spooled, file, failed) |
| `egress.request` | `opened`, `observed` | `opened` when an upstream connection opens, written before anything is sent on it; then `observed`, one per HTTP request, WebSocket or TCP connection (linked to its `opened`): process chain, destination (`host` and `port` where the proxy connected, `host_header` when the client claimed another host, `ip`, `port`, `sni`, `via` = `proxy`, `redirect`, `direct80`, `direct443`, `local`), protocol, TLS mode (`intercepted`, `passthrough` with the reason, `none`), method, path (masked), query as a hash, header names, credential headers as fingerprints, sizes and body hashes, status, timing, masked excerpts (none for LLM destinations, which get `llm`: provider, `model`, messages, roles, tools), the lookups that led to it, `mode: observe`, `decision: allowed` (or `refused` with `reason_code` `host-loopback` or `host-local`, see below), `store_error` if the body store failed, and in full mode the body-store references |
| `egress.lookup` | `observed` | names the box resolver answered without a request following: name, query types, count, process |
| `egress.pruned` | `pruned` | what `aqt egress prune` deleted: count, bytes, retention, cutoff |

Credential headers (`Authorization`, `Cookie`, API-key headers …) are never recorded with their value: only the scheme and an HMAC-SHA256 fingerprint keyed per installation, so the same key gives the same fingerprint across sessions without being guessable from the trail. Paths, excerpts, command lines and stored bodies go through a masking pass for common credential shapes (bearer tokens, provider API keys, JWTs, private keys, `password=` pairs). That pass is a guard for the record, not a leak detector.

## Storage modes and settings

`$XDG_CONFIG_HOME/aqt/egress.toml`; flags override for one session (`--store`, `--excerpt-chars`, `--local-endpoint`, `--private-tmp`):

```toml
store = "excerpt"        # default; "full" also keeps headers and bodies
retention_days = 90      # full bodies: 7 or more, or "forever"
excerpt_chars = 280      # masked excerpt length in the records (0 to 4096; 0 = none)
passthrough = []         # hosts whose TLS is passed through unread (clients that pin certificates)
llm_hosts = []           # more LLM API hosts besides the built-in list (structure only, no text)
local_endpoints = []     # inference servers on this host the box may reach, e.g. ["127.0.0.1:8080"]
```

- **excerpt** keeps hashes, sizes and short masked excerpts in the records.
- **LLM API destinations** never get a text excerpt, in either mode: the record holds the structure of the request (provider, `model`, number of messages and their roles, whether there is a system prompt, tool names, the stream flag) plus sizes and hashes. Built in: Anthropic, OpenAI (also ChatGPT and Azure OpenAI), Google Gemini and Vertex AI, Mistral, DeepSeek, OpenRouter, Alibaba DashScope, Moonshot, xAI, Groq, Together, Fireworks, Cohere, Perplexity, Cerebras, Zhipu, MiniMax, Hugging Face, AWS Bedrock and GitHub Copilot; add more under `llm_hosts`. In full mode the bodies are in the body store only, never in records. Command-line arguments that are free text (a prompt for `claude -p`, a `sh -c` script) are recorded only as length and hash, and LLM records carry no arguments at all.
- **full** also keeps request and response headers and bodies in a content-addressed store under `$XDG_STATE_HOME/aqt/egress/bodies/` (folders 0700, files 0600, gzip). Text bodies are decoded and masked before they are stored. The record references each object by its hash, so a changed or deleted body is detected. Full mode keeps whole conversations with your LLM provider: turn it on deliberately.
- `aqt egress prune [--retention-days N|forever] [--dry-run]` deletes stored objects not used within the retention period and writes an `egress.pruned` record.

**Local inference servers.** The proxy refuses to connect to the host's own loopback for the box (this protects aqt-ui and other local services). A server you want the agent to use, for example llama.cpp on `127.0.0.1:8080`, goes under `local_endpoints` (or `--local-endpoint 127.0.0.1:8080`): the box then has a listener on its own `127.0.0.1:8080` that the proxy forwards to the host. The agent keeps its usual base URL; each request is recorded (`via: local`, TLS mode `none`) and treated as an LLM destination.

A project can commit `.aqt/egress.toml` with `require = true`. The session record carries it; a later `aqt project status` check will warn about agent sessions that ran outside the box.

A client that rejects the private CA with an explicit TLS alert (`unknown ca`, `bad certificate`, `certificate unknown`: certificate pinning) fails once; that name at that destination is then passed through unread for the rest of the session, recorded as `passthrough` (`client-rejected-certificate`) with the bytes in each direction, and the failed attempt's record says `passthrough_learned`. A handshake that just breaks off changes nothing. List hosts under `passthrough` to pass them through from the start.

## Threat model and limits

What it gives you:
- Every connection that leaves the box goes through the proxy and is recorded with the sending process; direct connections to IP addresses on any port and DNS queries to outside resolvers are caught as well (where nftables works).
- The box cannot create user namespaces, change its firewall, see or signal the proxy, or read the CA key and the body store.
- The proxy never connects to the host itself for the box: neither its loopback nor any address of its interfaces (LAN, VPN, bridges), except configured local endpoints. Such requests are refused and recorded (`host-loopback`, `host-local`); the box's `localhost` is its own.
- A record exists before data leaves: each upstream connection is recorded as `opened` before anything is sent on it, so a proxy that dies mid-exchange still leaves the destination; if that record cannot be written, the connection is closed unused (`record-unavailable`). A failing hook is counted and leaves a minimal record.
- `aqt egress report` counts only records the trail writer observed coming from the session's own launcher (the sender of its first `started` record), or drained from a spool by a launcher or by a process outside any box. Records sent or drained from inside a box, records from the shared spool without a known drainer and second `started` records are listed as unverified and left out. Sessions recorded without a trail writer are shown as not checked.
- Whether a request is an LLM request (structure only, no excerpt, no arguments) is decided by where the proxy connected, never by the Host header or TLS server name the client sends; a configured local endpoint counts as LLM on every path.

What it does **not** do:
- **Block anything.** This stage observes. Holding what the task does not explain is a later stage.
- **Make the LLM channel safe.** Your LLM provider receives the whole context by design; a record shows only that it went there, how much, and under which key.
- **Close allowed channels.** Data can ride on traffic that looks normal (a git push to your own remote, a request to a registry). Timing channels and data hidden inside normal requests are not reliably detectable.
- **Read pinned TLS.** Passed-through connections are recorded by host, size and time only.
- **Contain what is not network.** Files stay writable: something in the box can leave a script that runs later outside it (a shell profile, a git hook). Unix sockets outside `/run` and the hidden folders (for example an editor's IPC socket in `/tmp`, an agent socket in your home) stay reachable and may act outside the box; `--private-tmp` closes those in `/tmp`. `--die-with-parent` ends the box with the proxy, but it does not undo what was written.
- **Watch agents that are not in the box.** It protects only what runs inside `aqt egress run`.
- **Attribute every byte.** Attribution is read from `/proc` when the connection arrives; a process that exits at once or hands its socket on can leave the chain `partial` or `unavailable`.
- **Protect how you start it.** The box makes aqt-egress's own Python, packages and sources read-only, but not the command you type: an `aqt` or `aqt-egress` found through `PATH` in a folder you can write (for example a shim in `~/.local/bin`) could be replaced from inside a box and run with the next session. With `pip install --user` (no venv), the other dependencies and `.pth` files in `~/.local/lib/pythonX.Y/site-packages` stay writable too. Install into a virtual environment, as the clone install does, and start it by its full path when it matters, for example `~/agent-quality-toolkit/.venv/bin/aqt-egress`.

## Regulatory status

> Agent Quality Toolkit supports quality-management practices. You are responsible for validating your own system for its intended use and meeting applicable GMP, GDP, 21 CFR Part 11 and EU Annex 11 requirements.

## Licence

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Uses mitmproxy (MIT); runs bubblewrap, nftables and iproute2 as external programs.
