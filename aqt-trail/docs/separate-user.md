# Separate-user mode

In the default user mode the writer runs as you, so an agent running as you can edit the log or use the service
key. Tampering is still detected through anchors and pinned keys, but not prevented. Separate-user mode moves the
log and the key to a system user the agents cannot become.

**Requirement:** the service runs as the user `aqt-trail` with `ProtectHome=true`, so it cannot start an
`aqt-trail` installed in a home folder (also not one whose Python lives there, as uv-managed Pythons do). The
installation must also be root's alone: if you (and therefore an agent running as you) could change the code the
service runs, you could read the service key and rewrite the log as `aqt-trail`. Install `aqt-spec` and
`aqt-trail` as root into a virtual environment outside `/home`, readable by every user, for example:

```sh
sudo python3 -m venv /opt/aqt
sudo /opt/aqt/bin/pip install ./aqt-spec ./aqt-trail      # from the repository root
sudo sh aqt-trail/scripts/setup-system-user.sh /opt/aqt/bin/aqt-trail
```

The script (read it first; it is never run by the tests) first checks the installation and refuses a
home-folder installation, and any part of it that is not owned by root or is writable by group or others: the
console script, its interpreter (as written and resolved), the virtual environment, the standard library, the
site-packages folders and the `aqt_trail` and `aqt_evidence` packages, each with every folder above it (a
root-owned sticky folder such as `/tmp` is accepted as a parent). It asks the interpreter where it loads code from
only after checking the interpreter itself, and runs that question as `nobody`. Run the checks alone, without sudo
and without changing anything, with `sh aqt-trail/scripts/setup-system-user.sh --check /opt/aqt/bin/aqt-trail`.
Then the script:

1. creates the system user `aqt-trail` and the group `aqt-trail-clients`, and adds you to the group;
2. writes `/etc/aqt/trail.toml`: state `/var/lib/aqt-trail`, socket `/run/aqt-trail/trail.sock` with mode
   **0660** and group `aqt-trail-clients` (the documented exception to the suite's 0600 rule), log mode 0640,
   your uid in `allowed_uids`;
3. initialises the trail as `aqt-trail` (the service key stays 0600, readable only by that user);
4. installs [`examples/aqt-trail-system.service`](../examples/aqt-trail-system.service) as
   `/etc/systemd/system/aqt-trail.service` and starts it.

The unit runs with `Group=aqt-trail-clients`, so the runtime folder `/run/aqt-trail` (0750), the socket and the
log (0640) belong to the clients group: members can reach the socket and read the log, nobody else can. The
writer's lock file `trail.lock` is 0600, so no client can hold the lock and keep the writer from starting.

If you are switching from a user service, stop it with `systemctl --user disable --now aqt-trail`. Set these
variables for your tools and hooks, then sign out and back in so that the new group membership applies.

```sh
export AQT_SINK=unix:/run/aqt-trail/trail.sock
export AQT_EVIDENCE=/var/lib/aqt-trail/trail.jsonl
export AQT_TRAIL_STATE=/var/lib/aqt-trail
```

`AQT_TRAIL_STATE` makes clients select the system writer's trail identity. If the client's `trail.toml` has a
`[trail].state` entry, it takes precedence. Change it if it still selects the old user trail.

Use `aqt-trail --config /etc/aqt/trail.toml status --json` to check the writer and queues.
`aqt-trail --config /etc/aqt/trail.toml drain` sends queued records for the selected trail. Queues for an
unknown or different trail stay in your own state directory. See the [recovery procedure](../../docs/manual.md#recover-held-back-records)
before adopting a held file. The writer records the gap and who sent each drained record (`observed.drained_by`).
Checkpoints sent through the socket use the TSA in `/etc/aqt/trail.toml` or the TEST ONLY `test:` authority.

Limits: root, and anyone in a root-equivalent group such as `docker` or `sudo`, can still change anything. The
installation check runs once, at setup; reinstall or upgrade only as root, and run `--check` again afterwards.
Anchors (head copies on another device, RFC 3161 tokens) remain the guarantee for everything before their time.
