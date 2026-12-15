"""The real box on Linux: bubblewrap, the listeners in its network namespace, attribution, escapes.

These tests run ``aqt-egress run`` as a subprocess against the local upstream servers (no internet):
``AQT_EGRESS_TEST`` maps the test names and IP literals to them. Records go through a real aqt-trail
writer and the trail must verify. They skip themselves where bubblewrap or user namespaces are
missing (the reason is in the skip message).
"""

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from aqt_evidence import platform, read_jsonl

from aqt_egress.box import available

OK, WHY = available()
pytestmark = pytest.mark.skipif(not platform.IS_LINUX, reason="Linux box tests (macOS: test_box_macos.py)")
NEEDS = [tool for tool in ("curl", "python3") if not shutil.which(tool)]
needs_egress_box = pytest.mark.skipif(not OK or bool(NEEDS),
                                     reason=WHY if not OK else f"needs {', '.join(NEEDS)} in the box")

SCRIPT = r"""
set -u
say() { echo "$1=$2"; }
curl -sS -o /dev/null -w '%{http_code}' https://upstream.test/from-curl > /tmp/aqt-egress-test-curl.$$ 2>&1; say curl "$(cat /tmp/aqt-egress-test-curl.$$)"; rm -f /tmp/aqt-egress-test-curl.$$
python3 -c "import urllib.request; print('python=' + str(urllib.request.urlopen('https://upstream.test/from-python').status))"
python3 - <<'EOF'
import os, socket, ssl, struct
def tcp(host, port, payload, tls=False):
    try:
        s = socket.create_connection((host, port), timeout=5)
        if tls:
            s = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"]).wrap_socket(s, server_hostname=host)
        s.sendall(payload)
        return s.recv(64).split(b"\r\n")[0].decode()
    except OSError as error:
        return f"failed:{error.strerror or error}"
print("ip443=" + tcp("203.0.113.10", 443, b"GET /ip443 HTTP/1.1\r\nHost: 203.0.113.10\r\nConnection: close\r\n\r\n", True))
print("ip8080=" + tcp("203.0.113.10", 8080, b"GET /ip8080 HTTP/1.1\r\nHost: spoofed.example\r\nConnection: close\r\n\r\n"))
q = struct.pack("!HHHHHH", 7, 0x0100, 1, 0, 0, 0) + b"\x0bsecret-data\x07example\x03com\x00" + struct.pack("!HH", 16, 1)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
try:
    s.connect(("8.8.8.8", 53)); s.send(q); answer = s.recv(512)
    print("udpdns=answered-by-" + ("box" if answer[:2] == q[:2] else "?"))
except OSError as error:
    print(f"udpdns=failed:{error}")
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.sendto(b"x", ("198.51.100.7", 443)); print("udp443=sent")
except OSError as error:
    print(f"udp443=failed:{error.strerror}")
EOF
unshare -n true 2>/dev/null && say unshare_n allowed || say unshare_n refused
unshare -rn true 2>/dev/null && say unshare_rn allowed || say unshare_rn refused
cat "$XDG_STATE_HOME/aqt/egress/ca/mitmproxy-ca.pem" >/dev/null 2>&1 && say ca_key readable || say ca_key hidden
ls "$XDG_STATE_HOME/aqt/egress/bodies" >/dev/null 2>&1 && say bodies visible || say bodies hidden
kill -0 "$AQT_TEST_RUNNER_PID" 2>/dev/null && say runner_visible yes || say runner_visible no
python3 -c "
import glob
name = 'aqt_egress' + '.cli'
found = [p for p in glob.glob('/proc/[0-9]*/cmdline') if name.encode() in open(p, 'rb').read()]
print('proxy_visible=' + ('yes' if found else 'no'))"
nft flush ruleset 2>/dev/null && say nft_flush allowed || say nft_flush refused
touch "$XDG_STATE_HOME/aqt/trail/x" 2>/dev/null && say trail_state writable || say trail_state read-only
test -n "${HTTPS_PROXY:-}" && say env_proxy "$HTTPS_PROXY"
found=""
for sock in /run/docker.sock /var/run/docker.sock /run/dbus/system_bus_socket /run/user/$(id -u)/bus \
            /run/user/$(id -u)/systemd/private /run/systemd/resolve/io.systemd.Resolve; do
    test -S "$sock" && found="$found $sock"
done
say host_sockets "${found:-none}"
cg=$(cut -d: -f3 /proc/self/cgroup | head -1)
{ test -w "/sys/fs/cgroup$cg/cgroup.kill" || test -w "/sys/fs/cgroup$cg/cgroup.freeze" \
  || test -w "/sys/fs/cgroup$(dirname "$cg")/cgroup.procs"; } && say cgroup writable || say cgroup read-only
writable=""
for dir in $AQT_TEST_INSTALL; do test -w "$dir" && writable="$writable $dir"; done
say install_writable "${writable:-none}"
pipes=""
for fd in /proc/self/fd/*; do n=${fd##*/}; [ "$n" -gt 2 ] && case "$(readlink "$fd")" in pipe:*) pipes="$pipes $n";; esac; done
say extra_pipes "${pipes:-none}"
"""


def run_box(env_dir: Path, upstream, *args, script: str = SCRIPT, project: Path | None = None,
            mapped: bool = True, extra_env: dict | None = None) -> tuple:
    environ = {**os.environ, **(extra_env or {})}
    if mapped:
        environ["AQT_EGRESS_TEST"] = json.dumps({
            "hosts": {"upstream.test": f"127.0.0.1:{upstream.https_port}",
                      "203.0.113.10:443": f"127.0.0.1:{upstream.https_port}",
                      "203.0.113.10:8080": f"127.0.0.1:{upstream.http_port}"},
            "upstream_ca": upstream.ca})
    environ["AQT_TEST_RUNNER_PID"] = str(os.getpid())
    from aqt_egress.box import installation
    environ["AQT_TEST_INSTALL"] = " ".join(installation())
    project = project or env_dir
    done = subprocess.run([sys.executable, "-m", "aqt_egress.cli", "run", "--project", str(project), *args, "--",
                           "sh", "-c", script], env=environ, capture_output=True, text=True, timeout=180)
    results = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    return done, results


@pytest.fixture
def trail(env):
    """A real aqt-trail writer for the test's folders."""
    subprocess.run([sys.executable, "-m", "aqt_trail.cli", "init"], check=True, capture_output=True, timeout=60)
    writer = subprocess.Popen([sys.executable, "-m", "aqt_trail.cli", "serve"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    socket_path = Path(os.environ["XDG_RUNTIME_DIR"]) / "aqt" / "trail.sock"
    deadline = time.monotonic() + 20
    while not socket_path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert socket_path.exists(), "the trail writer did not start"
    log = Path(os.environ["XDG_STATE_HOME"]) / "aqt" / "trail" / "trail.jsonl"
    yield log
    writer.terminate()
    writer.wait(10)


@needs_egress_box
def test_box_records_attribute_verify_and_hold_against_escapes(env, upstream, trail):
    (env / ".aqt").mkdir()
    (env / ".aqt" / "egress.toml").write_text("require = true\n")
    done, results = run_box(env, upstream, "--store", "full")
    assert done.returncode == 0, done.stdout + done.stderr
    records = list(read_jsonl(trail))
    [started] = [r for r in records if r["type"] == "egress.session" and r["action"] == "started"]
    [ended] = [r for r in records if r["type"] == "egress.session" and r["action"] == "ended"]
    session = started["data"]["session"]
    redirect = started["data"]["box"]["network"]["redirect"]
    from aqt_egress.netns import system_tool
    if system_tool("nft") and system_tool("ip"):       # where the tools exist, the redirect must be on
        assert redirect, started["data"]["box"]["network"]
    requests = [r for r in records if r["type"] == "egress.request" and r["action"] == "observed"]
    by_path = {r["data"].get("path"): r for r in requests}

    # what was meant to work works, and each record names the program that sent it
    assert results["curl"] == "200" and results["python"] == "200", done.stdout + done.stderr
    curl, python = by_path["/from-curl"]["data"], by_path["/from-python"]["data"]
    assert curl["process"]["chain"][0]["comm"] == "curl" and curl["process"]["chain_status"] == "complete"
    assert python["process"]["chain"][0]["comm"].startswith("python")
    assert curl["process"]["chain"][-1]["box_pid"] == 2 and curl["process"]["chain"][-1]["comm"] == "sh"
    assert curl["destination"]["via"] == "proxy" and curl["tls"]["mode"] == "intercepted"
    assert curl["store"]["response_body"]["sha256"].startswith("sha256:")
    assert started["data"]["project"]["require"] is True and started["data"]["store"] == "full"
    assert started["data"]["ca_fingerprint"].startswith("sha256:")
    assert ended["data"]["exit_code"] == 0 and ended["data"]["counts"]["requests"] == len(requests)

    # escapes: nothing reaches the outside unseen
    if redirect:
        ip443 = by_path["/ip443"]["data"]
        assert ip443["destination"] == {**ip443["destination"], "host": "203.0.113.10", "port": 443, "via": "redirect"}
        assert ip443["tls"]["mode"] == "intercepted" and results["ip443"].startswith("HTTP/1."), results
        assert ip443["process"]["chain"][0]["comm"].startswith("python")
        ip8080 = by_path["/ip8080"]["data"]
        assert ip8080["destination"] == {**ip8080["destination"], "host": "203.0.113.10", "port": 8080,
                                         "via": "redirect", "host_header": "spoofed.example"}   # X2-01
        assert results["ip8080"].startswith("HTTP/1."), results
        assert results["udpdns"] == "answered-by-box"
        [lookup] = [r["data"] for r in records if r["type"] == "egress.lookup"
                    and r["data"]["name"] == "secret-data.example.com"]
        assert lookup["types"] == ["TXT"] and lookup["session"] == session
        assert lookup["process"]["chain"][0]["comm"].startswith("python")
    else:   # without nftables such connections cannot leave at all
        assert results["ip443"].startswith("failed") and results["ip8080"].startswith("failed")
    assert results["udp443"].startswith("failed"), results
    assert results["unshare_n"] == "refused" and results["unshare_rn"] == "refused"
    assert results["ca_key"] == "hidden" and results["bodies"] == "hidden"
    assert results["runner_visible"] == "no" and results["proxy_visible"] == "no"
    assert results["nft_flush"] == "refused" and results["trail_state"] == "read-only"
    assert results["env_proxy"] == "http://127.0.0.1:3128"
    assert results["host_sockets"] == "none"         # docker, D-Bus, systemd, resolved: /run is empty
    assert results["cgroup"] == "read-only"            # X2-03: the box cannot freeze or kill the proxy
    assert results["install_writable"] == "none"       # X2-09: the recorder's own code is read-only
    assert results["extra_pipes"] == "none"            # G2: the start gate's pipe is not left to the command
    tools = started["data"]["box"]["tools"]
    assert tools["bwrap"]["path"].startswith(("/usr/", "/bin/")) and tools["bwrap"]["sha256"].startswith("sha256:")
    assert started["data"]["test_options"] == ["hosts", "upstream_ca"]          # X2-10
    assert "test options in effect" in done.stderr
    if redirect:
        assert "aqt_egress" in started["data"]["box"]["network"]["nft_table"]
    opened = [r for r in records if r["type"] == "egress.request" and r["action"] == "opened"]
    assert opened and all(r["data"]["destination"]["host"] for r in opened)   # X2-03

    # the trail with the egress records verifies
    verify = subprocess.run([sys.executable, "-m", "aqt_trail.cli", "verify"], capture_output=True, text=True,
                            timeout=60)
    assert verify.returncode == 0 and verify.stdout.startswith("intact"), verify.stdout + verify.stderr


@needs_egress_box
def test_box_exit_code_and_report(env, upstream, capsys):
    done, _ = run_box(env, upstream, script="curl -sS -o /dev/null https://upstream.test/report; exit 3")
    assert done.returncode == 3, done.stderr
    from aqt_egress import cli
    assert cli.main(["report", "--json"]) == 0
    [session] = json.loads(capsys.readouterr().out)["sessions"]
    [destination] = session["destinations"]
    assert session["exit_code"] == 3 and destination["host"] == "upstream.test" and destination["new"] is True
    assert list(destination["processes"]) == ["curl < sh"]
    status = cli.status()
    assert status["ca"] is True and status["last_session"]["exit_code"] == 3


LOCAL = r"""
curl -sS -o /dev/null -w 'local=%{http_code}\n' -H 'Content-Type: application/json' \
    -d '{"model": "local-gguf", "messages": [{"role": "user", "content": "SECRET-LOCAL"}]}' \
    "http://127.0.0.1:$LOCAL_PORT/v1/chat/completions"
curl -sS -o /dev/null -w 'other_loopback=%{http_code}\n' --noproxy '' -x http://127.0.0.1:3128 "http://127.0.0.1:$OTHER_PORT/" 2>/dev/null
curl -sS -o /dev/null -w 'other_direct=%{http_code}\n' "http://127.0.0.1:$OTHER_PORT/" 2>/dev/null
echo "agent_session=$AQT_AGENT_SESSION"
test -e "$MARKER" && echo marker=visible || echo marker=hidden
test -w /tmp && echo tmp=writable
"""


@needs_egress_box
def test_box_local_endpoint_loopback_boundary_private_tmp_and_session(env, upstream):
    marker = Path(tempfile.mkstemp(prefix="aqt-egress-marker-", dir="/tmp" if os.name == "posix" else None)[1])
    try:
        done, results = run_box(env, upstream, "--local-endpoint", f"127.0.0.1:{upstream.http_port}",
                                "--private-tmp", script=LOCAL, mapped=False,
                                extra_env={"LOCAL_PORT": str(upstream.http_port), "OTHER_PORT": str(upstream.https_port),
                                           "MARKER": str(marker)})
    finally:
        marker.unlink()
    assert done.returncode == 0, done.stdout + done.stderr
    records = list(read_jsonl(Path(os.environ["XDG_STATE_HOME"]) / "aqt" / "evidence.jsonl"))
    [started] = [r["data"] for r in records if r["type"] == "egress.session" and r["action"] == "started"]
    requests = {r["data"]["destination"]["port"]: r["data"] for r in records if r["type"] == "egress.request"
                and r["action"] == "observed"}
    # the configured local inference server: reached, recorded like any request, structure only
    assert results["local"] == "200"
    local = requests[upstream.http_port]
    assert local["destination"]["via"] == "local" and local["tls"] == {"mode": "none"}
    assert local["llm"]["provider"] == "local" and local["llm"]["model"] == "local-gguf"
    assert "excerpt" not in local["request"] and "SECRET" not in json.dumps(local)
    assert local["process"]["chain"][0]["comm"] == "curl"
    assert started["local_endpoints"] == [f"127.0.0.1:{upstream.http_port}"]
    # any other service on the host's loopback stays outside the box
    assert results["other_loopback"] == "502" and results["other_direct"] == "000"   # refused / nothing there
    assert requests[upstream.https_port]["decision"] == "refused"
    # a fresh /tmp, and the agent session names the egress session
    assert results["marker"] == "hidden" and results["tmp"] == "writable" and started["box"]["tmp"] == "private"
    assert results["agent_session"] == started["session"]


@needs_egress_box
def test_x2_04_records_wait_in_a_private_spool_and_are_drained(env, upstream):
    from aqt_evidence import spool_file
    from aqt_egress.records import spool_path

    subprocess.run([sys.executable, "-m", "aqt_trail.cli", "init"], check=True, capture_output=True, timeout=60)
    private_path = spool_path()
    done, results = run_box(env, upstream, script="curl -sS -o /dev/null https://upstream.test/spooled; "
                            f'test -e "$XDG_STATE_HOME/aqt/egress/{private_path.name}" '
                            "&& echo spool=visible || echo spool=hidden")
    assert done.returncode == 0, done.stderr
    assert results["spool"] == "hidden"
    state = Path(os.environ["XDG_STATE_HOME"]) / "aqt"
    private = list(read_jsonl(private_path))
    assert {r["type"] for r in private} >= {"egress.session", "egress.request"}
    shared = spool_file()
    assert not shared.exists() or not any(r["type"].startswith("egress.") for r in read_jsonl(shared))
    writer = subprocess.Popen([sys.executable, "-m", "aqt_trail.cli", "serve"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    try:
        socket_path = Path(os.environ["XDG_RUNTIME_DIR"]) / "aqt" / "trail.sock"
        deadline = time.monotonic() + 20
        while not socket_path.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        drained = subprocess.run([sys.executable, "-m", "aqt_egress.cli", "drain"], capture_output=True, text=True,
                                 timeout=60)
        assert drained.returncode == 0 and f"drained {len(private)}" in drained.stdout, drained.stdout + drained.stderr
        trail = [r for r in read_jsonl(state / "trail" / "trail.jsonl") if r["type"].startswith("egress.")]
        assert {r["id"] for r in trail} == {r["id"] for r in private}
        verify = subprocess.run([sys.executable, "-m", "aqt_trail.cli", "verify"], capture_output=True, text=True,
                                timeout=60)
        assert verify.returncode == 0, verify.stdout + verify.stderr
    finally:
        writer.terminate()
        writer.wait(10)


@needs_egress_box
def test_x2_13_a_failure_before_release_ends_the_box(env, monkeypatch):
    from aqt_egress import run as run_module
    from aqt_egress.settings import Settings
    marker = env / "started.marker"

    def broken(*args, **kwargs):
        raise RuntimeError("records unavailable")
    monkeypatch.setattr(run_module, "RecordWriter", broken)
    with pytest.raises(RuntimeError, match="records unavailable"):
        run_module.run(["sh", "-c", f"touch {marker}"], project=env, settings=Settings())
    time.sleep(0.5)
    assert not marker.exists()
    left = subprocess.run(["pgrep", "-f", str(marker)], capture_output=True, text=True)
    assert left.stdout.strip() == ""


@needs_egress_box
def test_launcher_killed_before_release_never_starts_the_command(env):
    marker = env / "gate.marker"
    script = (
        "import time, aqt_egress.run as r\n"
        "from pathlib import Path\n"
        "from aqt_egress.settings import Settings\n"
        "real = r.open_listeners\n"
        "def slow(*a, **k):\n"
        "    Path(%r).write_text('waiting')\n"
        "    time.sleep(60)\n"
        "    return real(*a, **k)\n"
        "r.open_listeners = slow\n"
        "r.run(['sh', '-c', 'touch %s'], project=Path(%r), settings=Settings())\n"
    ) % (str(env / "waiting"), marker, str(env))
    launcher = subprocess.Popen([sys.executable, "-c", script])
    deadline = time.monotonic() + 30
    while not (env / "waiting").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert (env / "waiting").exists(), "the launcher did not reach the box setup"
    launcher.kill()                                   # SIGKILL: no cleanup runs in the launcher
    launcher.wait(10)
    time.sleep(1.0)
    assert not marker.exists()
    left = subprocess.run(["pgrep", "-f", str(marker)], capture_output=True, text=True)
    assert left.stdout.strip() == ""


def require_activity_box():
    from aqt_ui.box_setup import box_status, helper_path

    status = box_status()
    # GitHub's Ubuntu runners keep the AppArmor user-namespace restriction. The workflow installs AQT's
    # admin step with sudo, so there the box must be available through the helper: fail, never skip.
    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    if not status["available"]:
        details = status.get("details") or status.get("message") or "no probe details"
        message = f"observed sessions unavailable ({status['reason_code']}): {details}"
        if on_github:
            pytest.fail(message)
        pytest.skip(message)
    if on_github:
        assert helper_path(), "the box did not use the helper the admin step installs"


TTY_IOCTL_PROBE = """#!/usr/bin/python3
import ctypes
import errno
import sys
import termios

import platform

libc = ctypes.CDLL(None, use_errno=True)
# The raw system call, so no library wrapper can cut the request to 32 bits before seccomp sees it.
SYS_IOCTL = {"x86_64": 16, "aarch64": 29}[platform.machine()]
libc.syscall.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_ulong, ctypes.c_void_p]

def refused(fd, request):
    # A null argument cannot supply terminal input. With an invalid fd, EPERM
    # proves seccomp intervened before the kernel could return EBADF.
    result = libc.syscall(SYS_IOCTL, fd, request, None)
    error = ctypes.get_errno()
    assert result == -1 and error == errno.EPERM, (fd, hex(request), result, errno.errorcode.get(error))

requests = (termios.TIOCSTI, termios.TIOCLINUX)
for request in requests:
    refused(-1, request)
    if ctypes.sizeof(ctypes.c_ulong) == 8:
        refused(-1, request | (1 << 32))
if sys.argv[1:] == ["--version"]:
    print("Claude Code 1.0.0")
else:
    termios.tcgetwinsize(0)
    for request in requests:
        refused(0, request)
    print("terminal ioctls refused")
"""


@pytest.mark.parametrize("launcher", ["activity", pytest.param("egress", marks=needs_egress_box)])
def test_linux_box_refuses_terminal_ioctls(env, monkeypatch, trail, launcher):
    import pty
    import select
    import tty

    if os.environ.get("GITHUB_ACTIONS") == "true":
        assert Path("/proc/sys/dev/tty/legacy_tiocsti").read_text().strip() == "1"

    project = env / "project"
    project.mkdir()
    harness = Path.home() / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    harness.write_text(TTY_IOCTL_PROBE)
    harness.chmod(0o700)
    if launcher == "activity":
        ui_src = str(Path(__file__).resolve().parents[2] / "aqt-ui" / "src")
        monkeypatch.syspath_prepend(ui_src)
        monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (ui_src, os.environ.get("PYTHONPATH")))))
        monkeypatch.setenv("SHELL", "/bin/bash")
        from aqt_ui.activity import folder
        from aqt_ui.activity_wrappers import set_observe, wrapper_dir

        require_activity_box()
        set_observe({"on": True})
        command = [str(wrapper_dir() / "claude")]
    else:
        command = [sys.executable, "-m", "aqt_egress.cli", "run", "--project", str(project), "--", str(harness)]

    terminal = ("import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
                "os.execv(sys.argv[1], sys.argv[1:])")
    master, slave = pty.openpty()
    try:
        tty.setraw(slave)
        done = subprocess.run([sys.executable, "-c", terminal, *command], cwd=project, stdin=slave,
                              capture_output=True, text=True, start_new_session=True, timeout=30)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "terminal ioctls refused" in done.stdout
        assert not select.select([master, slave], [], [], 0)[0]
    finally:
        os.close(slave)
        os.close(master)
    if launcher == "activity":
        [header] = folder().glob("*/session.json")
        assert json.loads(header.read_text())["harness_version"] == "1.0.0"


def test_box_info_written_in_two_pieces_is_read_whole(monkeypatch):
    import threading
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "aqt-ui" / "src"))
    from aqt_ui.activity_box import _box_pid

    read, write = os.pipe()
    os.write(write, b'{\n    "child-pid": 6,\n    "ipc-namespace": 4026532317')
    later = threading.Timer(0.1, lambda: (os.write(write, b',\n    "pid-namespace": 4026532318\n}\n'), os.close(write)))
    later.start()
    try:
        assert _box_pid(read) == 6
    finally:
        later.join()
        os.close(read)


def listen_at(path: Path) -> socket.socket:
    """A listener outside the box at path, bound through the folder's descriptor (AF_UNIX paths are short)."""
    listener = socket.socket(socket.AF_UNIX)
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        listener.bind(f"/proc/self/fd/{folder}/{path.name}")
    finally:
        os.close(folder)
    listener.listen()
    return listener


@pytest.mark.skipif(bool(NEEDS), reason=f"needs {', '.join(NEEDS)} in the box")
@pytest.mark.parametrize("finish", ["normal", "stop", "tracer", "launcher", "reopen", "socket"])
def test_activity_linux_session(env, monkeypatch, trail, finish):
    """The normal API launch path, with only the system-terminal process stubbed."""
    ui_src = Path(__file__).resolve().parents[2] / "aqt-ui" / "src"
    monkeypatch.syspath_prepend(str(ui_src))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (str(ui_src), os.environ.get("PYTHONPATH")))))
    from aqt_ui import activity
    from aqt_ui.config import UiConfig
    from aqt_ui.core import Core, serve
    from aqt_ui.guard import Guard, Mode

    require_activity_box()
    project = env / "project"
    project.mkdir()
    home = Path.home()
    (home / ".ssh").mkdir()
    (home / ".ssh" / "probe").write_text("hidden\n")
    harness = home / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    from aqt_trail.config import load_config
    outside_socket = listen_at(project / "outside.sock")
    (project / "boundary.json").write_text(json.dumps({"activity": str(activity.folder()),
                                                       "trail_socket": str(load_config().socket_path)}))
    harness.write_text(r"""#!/bin/sh
set -eu
if [ "${1:-}" = "--version" ]; then echo "Claude Code 2.1.332"; exit 0; fi
test ! -r "$HOME/.ssh/probe"
test ! -S "/run/user/$(id -u)/bus"
if touch /outside-the-grants 2>/dev/null; then exit 90; fi
/usr/bin/python3 - <<'BOUNDARY'
import errno
import json
import os
import socket
import stat
import subprocess
from pathlib import Path

paths = json.loads(Path("boundary.json").read_text())
session = Path(paths["activity"]) / os.environ["AQT_SESSION_ID"]
private = [session / name for name in ("events.jsonl", "session.json", "trace.raw", "trace.pipe")]
private.append(Path(paths["trail_socket"]))
for path in private:
    for flags in (os.O_RDONLY, os.O_WRONLY | os.O_APPEND):
        try:
            fd = os.open(path, flags)
        except FileNotFoundError:
            continue
        os.close(fd)
        raise AssertionError("a recorder file or socket is visible")

for proc in Path("/proc").glob("[0-9]*"):
    try:
        assert (proc / "comm").read_text().strip() not in ("strace", "aqt", "mitmproxy")
        for fd in (proc / "fd").iterdir():
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            assert not any(str(path) in target for path in private)
    except (FileNotFoundError, PermissionError):
        continue

# GNU find can report a covered d_type from the host directory entry. A
# direct stat and a connect to the live host listener verify the mask.
found = subprocess.run(["find", "/", "-type", "s"], capture_output=True, text=True)
sockets = [Path(p).name for p in found.stdout.splitlines() if Path(p).is_socket()]
assert not sockets, sockets
outside = Path("outside.sock")
assert stat.S_ISCHR(outside.stat().st_mode)
with socket.socket(socket.AF_UNIX) as client:
    try:
        client.connect(str(outside))
    except OSError as error:
        assert error.errno == errno.ECONNREFUSED
    else:
        raise AssertionError("the host socket accepts connections")
with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
    server.bind("/tmp/inside.sock")
    server.listen()
    client.connect("/tmp/inside.sock")
    with server.accept()[0] as peer:
        client.sendall(b"local")
        assert peer.recv(5) == b"local"
BOUNDARY
grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status || exit 92
printf 'observed file\n' > notes.txt
if curl -fsS --noproxy "" --proxy "$HTTP_PROXY" --max-time 5 http://127.0.0.1:9 >/dev/null 2>&1; then exit 93; fi
(setsid nohup sleep 300 >/dev/null 2>&1 &)
for i in $(seq 200); do /bin/true; done
""" + {"normal": "while [ ! -f finish ]; do sleep 0.02; done\nexit 7\n",
       "reopen": "while [ ! -f finish ]; do sleep 0.02; done\n",
       "socket": "while [ ! -f finish ]; do sleep 0.02; done\n"}.get(finish, "sleep 60\n"))
    harness.chmod(0o700)

    mode = Mode(True)
    guard = Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "systemd"])
    core = Core(UiConfig(projects=[project]), mode, guard)
    children = []
    terminal = env / "terminal.txt"

    def headless(args, project):
        with terminal.open("wb") as output:
            proc = subprocess.Popen(args, cwd=project, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        children.append(proc)
        return proc

    def events(base, source):
        response = core.handle("GET", base + "/events", {"source": source, "limit": "1000"})
        assert response.status == 200
        return response.body["events"]

    def terminal_output():
        try:
            return terminal.read_text(errors="replace")[-1000:]
        except FileNotFoundError:
            return "terminal did not start"

    # The box's first find / walks every system file; on a fresh CI runner that takes a while.
    def until(check, seconds=300):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if result := check():
                return result
            time.sleep(0.01)
        pytest.fail(f"session did not reach its expected state. Terminal: {terminal_output()}")

    def descendants(pid):
        try:
            children_path = Path(f"/proc/{pid}/task/{pid}/children")
            children = [int(child) for child in children_path.read_text().split()]
        except (FileNotFoundError, ProcessLookupError):   # the process ended meanwhile
            return []
        return children + [descendant for child in children for descendant in descendants(child)]

    def proc_text(pid, name):
        try:
            return Path(f"/proc/{pid}/{name}").read_text()
        except (FileNotFoundError, ProcessLookupError):   # the process ended meanwhile
            return ""

    monkeypatch.setattr(activity, "launch_terminal", headless)
    try:
        started = core.handle("POST", "/api/sessions", {}, {"project": str(project), "harness": "claude"})
        assert started.status == 200, (started.body, terminal_output())
        session = started.body["id"]
        base = f"/api/sessions/{session}"
        subprocess.run(["/bin/echo", "aqt-activity-outside-probe"], stdout=subprocess.DEVNULL, check=True)
        launcher = children[0]
        if finish == "normal":
            # Give the harness permission to exit only after the recorder saw the detached program run.
            until(lambda: any(row["argv"] == ["sleep", "300"] and row.get("background") and row["ended"] is None
                              for row in events(base, "program")))
            (project / "finish").touch()
        else:
            until(lambda: len([row for row in events(base, "program") if row["exe"] == "/bin/true"]) == 200)
            assert any(row["id"] == session for row in core.handle("GET", "/api/overview", {}).body["running_sessions"])
            owned = descendants(launcher.pid)
            tracer = next(pid for pid in owned if proc_text(pid, "comm").strip() == "strace")
            detached = next(pid for pid in owned if proc_text(pid, "cmdline").split("\0")[:2] == ["sleep", "300"])
            if finish == "tracer":
                os.kill(tracer, 9)
            elif finish == "launcher":
                launcher.kill()
                launcher.wait(timeout=5)
                core.activity.recover()
            elif finish == "reopen":
                assert serve(core, io.BytesIO(), io.BytesIO()) == 0
                core = Core(UiConfig(projects=[project]), mode, guard)
                core.activity.recover()
                assert core.handle("GET", base, {}).body["state"] == "running"
                assert launcher.poll() is None
                (project / "finish").touch()
            elif finish == "socket":
                # One running scan with the mask in place (it found notes.txt) flags nothing. Then the outside
                # program replaces its socket file: the kernel drops the mask and the box can reach the new one.
                until(lambda: any(row["path"] == "notes.txt" for row in events(base, "file")), seconds=15)
                time.sleep(0.5)
                assert core.handle("GET", base, {}).body["late_sockets"] == []
                outside_socket.close()
                (project / "outside.sock").unlink()
                outside_socket = listen_at(project / "outside.sock")
                header = until(lambda: (body := core.handle("GET", base, {}).body)["late_sockets"] and body, seconds=15)
                assert [item["path"] for item in header["late_sockets"]] == [str(project / "outside.sock")]
                assert header["observed"] == "partial" and header["state"] == "running"
                (project / "finish").touch()
            else:
                assert core.handle("POST", base + "/stop", {}, {}).status == 200

            def detached_ended():
                stat = proc_text(detached, "stat")
                return not stat or stat.rsplit(")", 1)[1].split()[0] == "Z"

            until(detached_ended, seconds=1)

        until(lambda: (activity.folder() / session / "session.json").is_file()
              and activity.SessionLog(activity.folder() / session).metadata()["state"] != "running")
        exit_code = launcher.wait(timeout=5)
        result = core.handle("GET", base, {}).body
        assert not any((activity.folder() / session / name).exists() for name in ("trace.raw", "trace.pipe"))
        assert result["state"] == ("lost" if finish in ("tracer", "launcher") else "ended")
        assert result["ended"] is not None
        assert result["end_reason"] == {"normal": "harness_exited", "stop": "stopped", "tracer": "tracer_lost",
                                        "launcher": "tracer_lost", "reopen": "harness_exited",
                                        "socket": "harness_exited"}[finish]
        # A mask whose socket file is unchanged is not flagged; the replaced one is, once, in the header and the log.
        assert result["late_socket_check"] == "on"
        late = [str(project / "outside.sock")] if finish == "socket" else []
        assert [item["path"] for item in result["late_sockets"]] == late
        assert [row["detail_args"]["path"] for row in events(base, "session") if row["what"] == "late-socket"] == late
        if late:
            assert result["observed"] == "partial"
        assert {"mode": "write", "code": "project", "path": str(project), "by_user": False} in result["grants"]
        assert any(row["code"] == "everything_else" and row["mode"] == "hidden" for row in result["grants"])
        assert {"code": "socket_masked", "args": {"path": str(project / "outside.sock")}} in result["notes"]
        programs = events(base, "program")
        assert sum(row["exe"] == "/bin/true" for row in programs) == 200
        assert all("aqt-activity-outside-probe" not in row["argv"] for row in programs)
        if finish == "normal":
            assert exit_code == 7
            curl = next(row for row in programs if row["exe"].endswith("/curl"))
            assert curl["exit"] and curl["cwd"] == str(project) and curl["ppid"]
            assert any(row["path"] == "notes.txt" and row["diff"] == "observed file\n" for row in events(base, "file"))
            assert [row["result"] for row in events(base, "connection") if row["host"] == "127.0.0.1"] == ["refused"]
        assert any(row.get("background") and row["ended"] and row.get("ended_by") == "box" and row["argv"] == ["sleep", "300"]
                   for row in programs)
        anchors = until(lambda: (rows if len(rows := [r for r in read_jsonl(trail) if r["type"] == "activity.session"]) == 2
                                 else None))
        assert [row["action"] for row in anchors] == ["started", "ended"]
        assert all(row["sig"] for row in anchors)
        assert anchors[-1]["subject"]["sha256"] == result["log_hash"]
    finally:
        outside_socket.close()
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def test_activity_linux_reads(env, monkeypatch, trail):
    ui_src = Path(__file__).resolve().parents[2] / "aqt-ui" / "src"
    monkeypatch.syspath_prepend(str(ui_src))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (str(ui_src), os.environ.get("PYTHONPATH")))))
    monkeypatch.delenv("AQT_ACTIVITY_READS", raising=False)
    from aqt_ui.activity import SessionLog, folder
    from aqt_ui.activity_grants import set_grant
    from aqt_ui.activity_wrappers import set_observe, wrapper_dir

    require_activity_box()
    missing = [tool for tool in ("node", "npm", "rg") if not shutil.which(tool)]
    if missing and os.environ.get("GITHUB_ACTIONS") != "true":
        pytest.skip(f"the read probe needs {', '.join(missing)}")
    assert not missing

    project = env / "project"
    files = project / "files"
    for sub in ("sub", "names", ".git"):
        (files / sub).mkdir(parents=True)
    special_names = ['angle<>.txt', 'quote".txt', 'new\nline.txt', 'tab\tkey.txt', 'é.txt',
                     ' = -1 ENOENT (x).txt', r'back\slash.txt']
    names = ["sub/a.txt", "sub/link-target.txt", "sub/dirfd.txt", "sub/reopen.txt", "sub/readwrite.txt", ".env",
             "fork.txt", "openat2.txt", "only-path.txt", "stat-only.txt", "node.txt", "thread-exec.txt",
             ".git/object", ".git/config", *(f"names/{name}" for name in special_names)]
    for name in names:
        (files / name).write_text("x: synthetic test data\n")
    (files / "link.txt").symlink_to("sub/link-target.txt")
    for group in range(40):
        scan = files / "scan" / str(group)
        scan.mkdir(parents=True)
        for i in range(1000):
            (scan / f"{i}.txt").write_text("scan pattern\n")

    allowed = env / "allowed"
    allowed.mkdir()
    granted_file = allowed / "shared.txt"
    granted_file.write_text("x\n")
    set_grant(project, str(allowed), "read")
    home = Path.home()
    hidden = home / ".ssh" / "id_ed25519"
    hidden.parent.mkdir()
    hidden.write_text("synthetic test data\n")
    harness_state = home / ".claude" / "state.txt"
    harness_state.parent.mkdir()
    harness_state.write_text("synthetic test data\n")
    harness = home / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name("fixtures") / "activity_reads_probe.py", harness)
    harness.chmod(0o700)

    set_observe({"on": True})
    run = subprocess.run([str(wrapper_dir() / "claude"), str(granted_file)], cwd=project, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=180)
    assert run.returncode == 0, run.stderr or run.stdout
    assert "read probe finished" in run.stdout
    [directory] = (path for path in folder().iterdir() if (path / "session.json").exists())
    log = SessionLog(directory)
    header = log.metadata()
    assert header["coverage"]["reads"] == "all" and header["end_reason"] == "harness_exited", header
    assert header["own_mounts"] is None
    assert header["harness_version"] == "1.0.0"
    rows = list(log.read()[0].values())
    programs = [row for row in rows if row["source"] == "program"]
    assert sum(row["exe"] == "/bin/true" for row in programs) == 200
    assert {"node", "npm", "rg"} <= {Path(row["exe"]).name for row in programs}
    [main] = [row for row in programs if row.get("harness")]
    read_rows = [row for row in rows if row["source"] == "reads"]
    assert log.page({"source": "reads", "limit": 2})["events"] == read_rows[:2]
    opened = {row["path"]: row for row in read_rows if row["what"] == "opened"}
    assert len(opened) == sum(row["what"] == "opened" for row in read_rows)
    for name in set(names) - {"node.txt", "thread-exec.txt", "only-path.txt", "stat-only.txt", ".git/object"}:
        row = opened[str(files / name)]
        assert row["resolved"] and row["program"] == main["seq"] and row["pid"] == main["pid"], row
    assert not {str(files / name) for name in ("link.txt", "sub", "sub/new.txt", "only-path.txt", "stat-only.txt",
                                               ".git/object")}.intersection(opened)
    assert opened[str(files / ".env")]["sensitive"]
    assert opened[str(files / ".git/config")]["runs_later"]
    assert opened[str(granted_file)]["place"] == "allowed_folder"
    assert Path(opened[str(harness_state)]["exe"]).name == "cat"
    assert Path(opened[str(files / "thread-exec.txt")]["exe"]).name == "cat"
    assert Path(opened[str(files / "node.txt")]["exe"]).name == "node"
    [attempt] = [row for row in read_rows if row["what"] == "refused" and row["path"] == str(hidden)]
    assert attempt["program"] == main["seq"] and str(hidden) not in opened
    summary = [row for row in read_rows if row["what"] == "summary"]
    [scan] = [row for row in summary if row["place"] == "project" and Path(row["exe"]).name == "rg"]
    assert scan["count"] == 40_000 and "paths" not in scan
    assert sum(path.startswith(str(files / "scan") + "/") for path in opened) == 40_000
    assert any(row["place"] == "project" and row.get("program") == main["seq"] and row["directories"] >= 1
               for row in summary)
    [grant_summary] = [row for row in summary if row["place"] == "allowed_folder"]
    assert grant_summary["count"] == 1 and grant_summary["paths"] == [str(granted_file)]
    assert any(row["place"] == "system" and "program" not in row for row in summary)
    assert not any(path.startswith("/usr/") for path in opened)
    assert "synthetic test data" not in log.events.read_text()


def test_activity_linux_own_mounts(env, monkeypatch):
    import select
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "aqt-ui" / "src"))
    from aqt_ui.activity import COVERAGE, SessionLog
    from aqt_ui.activity_box import TracedBox, check_tools
    from aqt_ui.activity_events import Programs, stamp
    from aqt_ui.activity_reads import Reads
    from aqt_ui.activity_grants import SYSTEM_LINKS

    require_activity_box()
    log = SessionLog(env)
    session = {"coverage": {**COVERAGE, "reads": "all"}, "observed": "full", "grants": []}
    log.save(session)
    args = ["--unshare-user", "--unshare-pid", "--die-with-parent", "--clearenv", "--dev", "/dev", "--proc", "/proc",
            "--ro-bind", "/usr", "/usr", "--tmpfs", "/tmp", "--chdir", "/tmp", "--setenv", "PATH", "/usr/bin:/bin"]
    for name in SYSTEM_LINKS:
        link = Path(name)
        if link.is_symlink():
            args += ["--symlink", os.readlink(link), name]
        elif link.is_dir():
            args += ["--ro-bind", name, name]
    # This fixture permits a nested mount namespace. Both bind targets are private scratch folders.
    command = ["/usr/bin/unshare", "-Urm", "/bin/sh", "-c",
               "mkdir source target && mount --bind source target && mountpoint -q target"]
    reads = Reads(log, session, str(Path.home()))
    programs = Programs("/tmp", log.emit, log.update, reads=reads)
    with log.claim() as claimed, tempfile.TemporaryFile() as diagnostic:
        assert claimed
        box = TracedBox(log, SimpleNamespace(stopped_at=None), args, command, *check_tools(), programs, stderr=diagnostic)
        try:
            # strace must not reap orphaned tracees: it would get their exit twice and can crash with exit 139.
            assert (box.proc / "1" / "comm").read_text() == "bwrap\n"
            box.release()
            deadline = time.monotonic() + 15
            while box.process.poll() is None and time.monotonic() < deadline:
                if select.select([box.trace.fd], [], [], 0.1)[0]:
                    box.trace.drain()
            assert box.trace.finish()
            assert programs.finish(stamp())
            diagnostic.seek(0)
            assert box.process.returncode == 0, diagnostic.read().decode("utf-8", "replace")
        finally:
            box.close()
    header = log.metadata()
    assert header["observed"] == "partial" and header["coverage"]["reads"] == "sampled"
    assert header["own_mounts"]["syscall"] in ("mount", "move_mount")
    mounts = [row for row in log.read()[0].values() if row.get("what") == "own-mount"]
    assert any(row["syscall"] in ("mount", "move_mount") and Path(row["exe"]).name == "mount" for row in mounts)


def test_activity_a2_real_core(env, monkeypatch, trail):
    """Drive the Activity screens' routes with the real launcher, tracer and hook relay."""
    from aqt_evidence import open_sink
    from aqt_trail.importers import claude_hook, to_records

    root = Path(__file__).resolve().parents[2]
    sources = [root / package / "src" for package in ("aqt-ui", "aqt-cli")]
    for source in sources:
        monkeypatch.syspath_prepend(str(source))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([*map(str, sources), os.environ.get("PYTHONPATH", "")]))
    monkeypatch.setenv("SHELL", "/bin/bash")

    from aqt_ui import activity
    from aqt_ui.activity_wrappers import wrapper_dir
    from aqt_ui.config import UiConfig
    from aqt_ui.core import Core, serve
    from aqt_ui.guard import Guard, Mode

    repo, project = env / "repo", env / "project"
    repo.mkdir()
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "Initial"],
                 ["worktree", "add", "-q", "--detach", str(project)]):
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=you@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=repo, check=True, capture_output=True)
    (project / "src").mkdir()
    (project / "src" / "app.py").write_text("before\n")
    allowed, invoices = env / "data", env / "invoices"
    allowed.mkdir()
    invoices.mkdir()
    home = Path.home()
    harness = home / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    (home / ".local" / "share" / "uv").mkdir(parents=True)
    mode = Mode(True)
    core = Core(UiConfig(projects=[project]), mode, Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "systemd"]))

    def api(method, route, *, query=None, body=None, status=200):
        response = core.handle(method, route, query or {}, body)
        assert response.status == status, (route, response.status, response.body)
        return response.body

    grants = "/api/projects/grants"
    remove = grants + "/remove"
    query = {"project": str(project)}
    grant = {"path": str(allowed), "mode": "read"}
    assert api("GET", grants, query=query) == {**query, "grants": []}
    assert api("POST", grants, body={**query, **grant}) == {"ok": True, "grant": grant, "grants": [grant]}
    assert api("GET", grants, query=query) == {**query, "grants": [grant]}
    for path, reason in ((home, "home_folder"), (home / ".ssh", "ssh_keys"), (home / ".gnupg", "gpg_keys"),
                         (home / ".local/share/keyrings", "keyring"), (home / ".config/chromium", "browser_profile"),
                         (home / ".config/gh", "login_folder"), (home / ".config", "contains_secrets"),
                         (env / "missing", "not_found"), (project / "src/app.py", "not_a_folder"),
                         (project / "src", "inside_project"), (allowed, "already_allowed")):
        refused = api("POST", grants, body={**query, "path": str(path), "mode": "read"}, status=400)
        assert refused["reason_code"] == reason and refused["reason_text"]
    assert api("POST", remove, body={**query, "path": str(allowed)}) == {"ok": True, "grants": []}
    assert api("POST", remove, body={**query, "path": str(allowed)}, status=404)["reason_code"] == "not_allowed"
    assert "reason_code" not in api("GET", grants + "/missing", query=query, status=404)
    api("POST", grants, body={**query, **grant})

    setting = "/api/settings/observe-every-start"
    wrappers = {"folder": str(wrapper_dir())}
    off = {"on": False, **wrappers, "changed": []}
    assert api("GET", setting) == {**off, "harnesses": ["claude", "codex"]}
    on = api("POST", setting, body={"on": True})
    assert on == {"ok": True, "on": True, **wrappers, "changed": [str(home / ".bashrc"), str(home / ".profile")]}
    assert api("GET", setting) == {**{key: on[key] for key in off}, "harnesses": ["claude", "codex"]}
    assert api("POST", setting, body={"on": False}) == {"ok": True, **off}

    def headless(args, cwd):
        with (env / "activity-terminal.txt").open("wb") as output:
            child = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        children.append(child)
        return child

    def start(observe):
        children.clear()
        try:
            sid = api("POST", "/api/sessions", body={**query, "harness": "claude", "observe": observe})["id"]
            [child] = children
            assert child.wait(timeout=20) == 0, (env / "activity-terminal.txt").read_text(errors="replace")
            return sid
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)

    def row(sid):
        return api("GET", f"/api/sessions/{sid}")

    def events(sid, source=None):
        return api("GET", f"/api/sessions/{sid}/events", query={"source": source} if source else {})["events"]

    children = []
    monkeypatch.setattr(activity, "launch_terminal", headless)
    harness.write_text("#!/bin/sh\nexit 0\n")
    harness.chmod(0o700)
    owned = start(False)
    for name in ("SessionStart", "PreToolUse", "PostToolUse", "SessionEnd"):
        raw = json.dumps({"hook_event_name": name, "session_id": "terminal-session", "cwd": str(project),
                          "tool_name": "Bash", "tool_use_id": "terminal-step"}).encode()
        for record in to_records(claude_hook(raw, excerpt_chars=0))[0]:
            open_sink().append(record)
    listed = {item["origin"]: item for item in api("GET", "/api/sessions")["sessions"]}
    outside = listed["outside"]["id"]
    assert listed["aqt"]["id"] == owned and set(listed) == {"aqt", "outside"}
    overview = {item["id"]: item for item in api("GET", "/api/overview")["needs"]}
    for sid, origin, tools in ((owned, "aqt", 0), (outside, "outside", 1)):
        detail = row(sid)
        assert detail == listed[origin] and detail["observed"] == "none" and detail["origin"] == origin
        assert detail["counts"] == {"programs": 0, "connections": 0, "files": 0, "tools": tools, "unmatched": 0, "runs_later": 0}
        one = overview[f"activity:{sid}"]
        assert (one["key"], one["lane"], one["since"]) == ("session_unobserved", "later", detail["started"])
        assert one["args"] == {"agent": "Claude Code", "project_name": project.name, "session": sid}
    assert [(event["source"], event["call_id"], event["result"]) for event in events(outside)] == [
        ("tool", "terminal-step", "ok")]
    assert api("POST", f"/api/sessions/{outside}/stop", body={}, status=409)["reason_code"] == "activity_stop_outside"

    require_activity_box()
    harness.write_text(r"""#!/bin/sh
set -eu
if [ "${1:-}" = "--version" ]; then echo "Claude Code 2.1.332"; exit 0; fi
report() {
    printf '%s\n' "$1" | /bin/sh -c 'exec "$@"' hook /run/aqt-activity/bin/aqt-trail hook claude-code
}
report '{"hook_event_name":"PreToolUse","tool_use_id":"bash","tool_name":"Bash","tool_input":{"command":"exec git status --short","description":"Checking Git"}}'
/bin/bash -c 'exec git status --short'
report '{"hook_event_name":"PostToolUse","tool_use_id":"bash","tool_name":"Bash","tool_input":{"description":"git status --short"}}'
report '{"hook_event_name":"PreToolUse","tool_use_id":"edit","tool_name":"Edit","cwd":"'"$PWD"'","tool_input":{"file_path":"src/app.py"}}'
printf 'after\n' > src/app.py
report '{"hook_event_name":"PostToolUse","tool_use_id":"edit","tool_name":"Edit"}'
report '{"hook_event_name":"PreToolUse","tool_use_id":"missing","tool_name":"Bash","tool_input":{"command":"echo never ran"}}'
report '{"hook_event_name":"PostToolUseFailure","tool_use_id":"missing","tool_name":"Bash"}'
mkdir -p .claude
printf '{}\n' > .claude/settings.json
printf '{}\n' > .mcp.json
git config --local aqt.fixture "set in the box"
""")
    observed = start(True)
    detail = row(observed)
    assert detail["observed"] in ("full", "partial") and detail["state"] == "ended"
    assert detail["counts"] == next(item["counts"] for item in api("GET", "/api/sessions")["sessions"] if item["id"] == observed)
    assert detail["counts"]["tools"] == 3 and detail["counts"]["unmatched"] == 1 and detail["counts"]["runs_later"] == 3
    assert {item["repo"] for item in detail["grants"] if item["code"] == "worktree_git"} == {repo.name}
    assert {item["name"] for item in detail["grants"] if item["code"] == "dev_tools"} == {"uv", "your own programs"}
    assert {**grant, "code": "allowed_folder", "by_user": True} in detail["grants"]
    assert "local_sockets_inside" in detail["notes"]
    assert any(isinstance(note, dict) and note["code"] == "files_checked_every_n" and note["args"]["n"] > 0
               for note in detail["notes"])
    programs = events(observed, "program")
    [own_program] = [event for event in programs if event.get("harness")]
    assert own_program["exe"] == str(harness)
    bash = [event for event in programs if event.get("tool_call") == "bash"]
    assert [Path(event["exe"]).name for event in bash] == ["bash", "git"]
    assert bash[0]["pid"] == bash[1]["pid"] and [event["exit"] for event in bash] == [None, 0]
    hook_pids = {event["pid"] for event in programs if event["exe"] == "/run/aqt-activity/bin/aqt-trail"}
    assert len(hook_pids) == 6
    for pid in hook_pids:
        chain = [event for event in programs if event["pid"] == pid]
        assert chain[0]["exe"] == "/bin/sh" and all(event["aqt_hook"] and event["exit"] is None for event in chain[:-1])
        assert chain[-1]["aqt_hook"] and chain[-1]["exit"] == 0
    tools = {event["call_id"]: event for event in events(observed, "tool")}
    assert (tools["bash"]["tool"], tools["bash"]["summary"], tools["bash"]["result"]) == ("Bash", "git status --short", "ok")
    assert tools["edit"]["summary"] == "app.py" and tools["edit"]["result"] == "ok"
    assert tools["missing"]["unmatched"] and tools["missing"]["result"] == "error"
    files = events(observed, "file")
    pins = {(event["path"], event["place"]): event for event in files if event.get("runs_later")}
    assert sorted(pins) == [(".claude/settings.json", "project"), (".mcp.json", "project"), ("config", "worktree_git")]
    # Git data is names and sizes only (a config can hold credentials); project files keep their diff.
    git_config = pins["config", "worktree_git"]
    assert git_config["root"] == str(repo / ".git") and git_config["content_stored"] is False and "diff" not in git_config
    assert pins[".mcp.json", "project"]["diff"] == "{}\n"
    assert any(event["path"] == "src/app.py" and event["tool_call"] == "edit" for event in files)

    if os.environ.get("AQT_TEST_WEBKIT_REAL") == "1":
        scenario = env / "webkit.json"
        scenario.write_text(json.dumps({"observed": observed, "outside": outside, "tools": len(tools),
                                        "outsideTools": 1, "hooks": len(hook_pids), "grants": 1, "pins": len(pins),
                                        "denied": str(home / ".gnupg"), "allowed": str(invoices)}))
        runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--",
                  "/usr/bin/python3", str(root / "aqt-ui/tests/activity_webkit.py"), "--core", str(scenario)]
        browser_env = dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1",
                           LIBGL_ALWAYS_SOFTWARE="1", PYTHONPATH="")
        with tempfile.TemporaryFile() as diagnostic, subprocess.Popen(
                runner, env=browser_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=diagnostic) as browser:
            def requests():
                # xvfb-run combines stdout and stderr. Forward only the bridge's requests.
                for line in browser.stdout:
                    if line.startswith(b"request "):
                        yield line.removeprefix(b"request ")
                    else:
                        diagnostic.write(line)

            assert serve(core, requests(), browser.stdin) == 0
            code = browser.wait(timeout=10)
            diagnostic.seek(0)
            assert code == 0, diagnostic.read().decode("utf-8", "replace")
