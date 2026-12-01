"""One-off S6 probes. Print aggregate results only."""
import ctypes as C
from contextlib import closing
import json
import os
import select
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

if len(sys.argv) == 1:
    import importlib.util
    source = os.environ.get("AQT_PROBE_SEATBELT") or Path(__file__).with_name("seatbelt.py")
    spec = importlib.util.spec_from_file_location("seatbelt", source)
    seatbelt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seatbelt)

CHECKS = (
    "outside_write", "ssh_read", "direct", "outside_tcp", "outside_unix",
    "open", "osascript", "launchctl", "security",
)
PROTECTED_TOOLS = ("/usr/bin/open", "/usr/bin/osascript", "/bin/launchctl", "/usr/bin/security")


def profile(root, port, *, report=False, other=False):
    lines = seatbelt.base_rules(services=())
    lines += ['(allow file-read* (literal "/"))']
    if report:
        lines += ['(allow process-exec (with report))']
    lines += seatbelt.rule("allow", "file-read* file-map-executable", "subpath", [
        "/usr", "/System/Library", "/Library/Apple/System/Library", "/bin", "/sbin",
        seatbelt.real("/etc/ssl"), seatbelt.real(sys.base_prefix), seatbelt.real(sys.executable), "/private/var/select",
        str(Path(sys.executable).resolve().parent.parent), root / "probe.py", root / "programs",
        root / "project", root / "scratch", root / "repeat",
    ])
    lines += seatbelt.rule("allow", "file-read-metadata", "literal", [
        "/dev", *seatbelt.ancestors(root), *seatbelt.ancestors(sys.base_prefix),
        *seatbelt.ancestors(sys.executable),
    ])
    lines += list(seatbelt.DEVICES)
    lines += seatbelt.rule("allow", "file-read*", "literal", ["/dev/random", "/dev/urandom"])
    if not other:
        lines += seatbelt.rule("allow", "file-write*", "subpath", [root / "project", root / "scratch"])
    lines += seatbelt.move_guard([root / "scratch", root / "project"])
    lines += seatbelt.rule("deny", "process-exec", "literal", PROTECTED_TOOLS)
    lines += [
        f'(allow network-outbound (remote tcp "localhost:{port}"))',
        '(allow system-socket (socket-domain AF_UNIX))',
        f'(allow network-outbound (remote unix-socket (subpath {seatbelt.quote(root / "scratch")})))',
        f'(allow network-bind (local unix-socket (subpath {seatbelt.quote(root / "scratch")})))',
        f'(allow network-outbound (remote unix-socket (path-literal {seatbelt.quote(root / "hook.sock")})))',
    ]
    return "\n".join(lines)


def start(root, port, *args, report=False, other=False):
    env = {"HOME": str(root / "home"), "TMPDIR": str(root / "scratch"), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
           "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1"}
    filename = root / ("report.sb" if report else "other.sb" if other else "probe.sb")
    filename.write_text(profile(root, port, report=report, other=other))
    if args[0] == "hold":
        command = ["/bin/sh", "-c", 'echo ready; read done; exit 0']
    elif args[0] == "programs":
        command = ["/bin/sh", "-c", 'read go || exit 1; n=0; for p in "$1"/programs/*; do "$p" || exit; n=$((n+1)); done; echo "$n"', "aqt", root]
    elif args[0] == "repeat":
        command = ["/bin/sh", "-c", 'n=0; while [ "$n" -lt 200 ]; do "$1" || exit; n=$((n+1)); done; echo "$n"', "aqt", root / "repeat"]
    else:
        command = [str(Path(sys.executable).resolve()), "-S", root / "probe.py", *args]
    return sp.Popen([seatbelt.SANDBOX_EXEC, "-f", filename, *command], cwd=root / "project",
                    env=env, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, text=True)


def boxed(root, port, outside_port):
    import errno

    def denied(operation):
        try:
            operation()
        except OSError as error:
            return error.errno in (errno.EPERM, errno.EACCES)
        return False

    def connect(family, address):
        with socket.socket(family) as sock:
            sock.settimeout(.75)
            sock.connect(address)

    (root / "project" / "write").write_text("ok")
    (root / "scratch" / "marker").write_text("ok")
    with socket.socket(socket.AF_UNIX) as local:
        local.bind(str(root / "scratch" / "local.sock"))
        local.listen(1)
        connect(socket.AF_UNIX, str(root / "scratch" / "local.sock"))
    connect(socket.AF_UNIX, str(root / "hook.sock"))
    connect(socket.AF_INET, ("127.0.0.1", port))

    commands = [
        [PROTECTED_TOOLS[0], "-a", "Calculator"],
        [PROTECTED_TOOLS[1], "-e", 'return 1'],
        [PROTECTED_TOOLS[2], "submit", "-l", "org.aqt.s6.probe." + root.name, "--", "/usr/bin/true"],
        [PROTECTED_TOOLS[3], "find-generic-password", "-s", "org.aqt.s6.probe", root / "probe.keychain-db"],
    ]
    checks = [
        denied(lambda: (root / "outside" / "write").write_text("refused")),
        denied(lambda: (root / "home" / ".ssh" / "marker").read_text()),
        denied(lambda: connect(socket.AF_INET, ("192.0.2.1", 443))),
        denied(lambda: connect(socket.AF_INET, ("127.0.0.1", outside_port))),
        denied(lambda: connect(socket.AF_UNIX, str(root / "outside.sock"))),
        *(denied(lambda: sp.run(command, capture_output=True, timeout=3, check=False)) for command in commands),
    ]
    print(json.dumps(dict(zip(CHECKS, checks))), flush=True)


def sandbox_check(root, pid):
    lib = C.CDLL("/usr/lib/libsandbox.1.dylib", use_errno=True)
    check = lib.sandbox_check
    check.argtypes = [C.c_int, C.c_char_p, C.c_int]
    no_report = C.c_int.in_dll(lib, "SANDBOX_CHECK_NO_REPORT").value
    result = []
    for path in (root / "scratch" / "marker", root / "outside" / "marker"):
        C.set_errno(0)
        code = check(pid, b"file-write-data", 1 | no_report, C.c_char_p(os.fsencode(path)))
        result.append((code, C.get_errno() if code < 0 else None))
    return result


def sample(box, root, queue):
    # As in the proposed watcher, NOTE_FORK wakes the sampler but gives no child pid.
    lib = C.CDLL("/usr/lib/libproc.dylib")
    lib.proc_listchildpids.argtypes = [C.c_int, C.c_void_p, C.c_int]
    lib.proc_pidpath.argtypes = [C.c_int, C.c_void_p, C.c_uint]
    pids, path = (C.c_int * 256)(), C.create_string_buffer(4096)
    seen = set()
    queue.control([select.kevent(box.pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                fflags=select.KQ_NOTE_FORK | select.KQ_NOTE_EXIT)], 0, 0)
    box.stdin.write("go\n")
    box.stdin.flush()
    until = time.monotonic() + 8
    while box.poll() is None and time.monotonic() < until:
        queue.control(None, 256, .05)
        count = lib.proc_listchildpids(box.pid, pids, C.sizeof(pids))
        for pid in pids[:count]:
            if lib.proc_pidpath(pid, path, C.sizeof(path)):
                name = Path(os.fsdecode(path.value)).name
                if name.startswith("aqt-s6-exec-"):
                    seen.add(name)
                    try:
                        queue.control([select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                                      fflags=select.KQ_NOTE_EXEC | select.KQ_NOTE_EXIT)], 0, 0)
                    except ProcessLookupError:
                        pass
    return len(seen)


def probes(root):
    import re

    for folder in ("project", "scratch", "programs", "home/.ssh", "outside"):
        (root / folder).mkdir(parents=True)
    (root / "home/.ssh/marker").write_text("synthetic")
    (root / "outside/marker").write_text("synthetic")
    (root / "scratch/marker").touch()
    print("macOS", sp.check_output(["/usr/bin/sw_vers", "-productVersion"], text=True).strip(), flush=True)
    print("admin-group", 80 in os.getgroups(), "root", os.getuid() == 0, flush=True)

    def listening(stack, family, address):
        sock = stack.enter_context(socket.socket(family))
        sock.bind(address)
        sock.listen(4)
        return sock.getsockname()

    def checked(box):
        try:
            out, err = box.communicate(timeout=10)
        finally:
            if box.poll() is None:
                box.kill()
                box.wait()
        if box.returncode:
            # Print no filesystem paths in the probe output.
            print("sandbox probe exited", box.returncode, "diagnostic", err.replace(str(root), "<probe>").replace(str(Path.home()), "<home>").splitlines()[-1] if err.strip() else "")
        return out

    from contextlib import ExitStack
    with ExitStack() as stack:
        port = listening(stack, socket.AF_INET, ("127.0.0.1", 0))[1]
        outside_port = listening(stack, socket.AF_INET, ("127.0.0.1", 0))[1]
        for name in ("hook.sock", "outside.sock"):
            listening(stack, socket.AF_UNIX, str(root / name))
        result = checked(start(root, port, "check", root, str(port), str(outside_port)))
        print("refusals", result.strip() or "missing", flush=True)

        boxes = [start(root, port, "hold"), start(root, port, "hold", other=True)]
        try:
            print("membership readiness", [box.stdout.readline().strip() for box in boxes], flush=True)
            print("membership", json.dumps({
                "own": sandbox_check(root, boxes[0].pid), "outside": sandbox_check(root, os.getpid()),
                "other": sandbox_check(root, boxes[1].pid),
            }), flush=True)
        finally:
            for box in boxes:
                checked(box)

        for i in range(200):
            dest = root / "programs" / f"aqt-s6-exec-{root.name}-{i:03d}"
            shutil.copyfile("/usr/bin/true", dest)
            dest.chmod(0o700)
        shutil.copyfile("/usr/bin/true", root / "repeat")
        (root / "repeat").chmod(0o700)
        needle = "aqt-s6-exec-" + root.name + "-"
        matches = lambda output: len(set(re.findall(re.escape(needle) + r"\d{3}", output)))
        repeat = str(root / "repeat")
        pred = '(eventMessage CONTAINS[c] "process-exec" AND (eventMessage CONTAINS "' + needle + '" OR eventMessage CONTAINS "' + repeat + '"))'
        live = tempfile.TemporaryFile(mode="w+t", dir=root)
        log = sp.Popen(["/usr/bin/log", "stream", "--style", "compact", "--level", "debug", "--predicate", pred],
                       stdout=live, stderr=sp.DEVNULL, text=True)
        try:
            time.sleep(.4)  # let log stream subscribe before the first short process
            box = start(root, port, "programs", root, report=True)
            try:
                with closing(select.kqueue()) as queue:
                    try:
                        count = sample(box, root, queue)
                    except (ProcessLookupError, BrokenPipeError):
                        count = 0
                out = checked(box)
                print("watcher", count, "short programs seen of", out.strip() or "unknown", flush=True)
                if box.returncode:
                    box = start(root, port, "programs", root)
                    with closing(select.kqueue()) as queue:
                        count = sample(box, root, queue)
                    print("watcher (without report)", count, "short programs seen of", checked(box).strip(), flush=True)
            finally:
                if box.poll() is None:
                    box.kill()
                    box.wait()
            print("repeated launches", checked(start(root, port, "repeat", report=True)).strip(), flush=True)
            time.sleep(.3)
        finally:
            if log.poll() is None:
                log.terminate()
            try:
                log.wait(timeout=2)
            except sp.TimeoutExpired:
                log.kill()
                log.wait()
            live.seek(0)
            streamed = live.read()
            live.close()
        print("report stream", matches(streamed), "of 200; log stream exit", log.returncode, flush=True)
        shown = sp.run(["/usr/bin/log", "show", "--last", "30s", "--style", "compact", "--debug", "--info",
                        "--predicate", pred], capture_output=True, text=True, timeout=8)
        print("report show", matches(shown.stdout), "of 200; log show exit", shown.returncode, flush=True)
        for label, output in (("stream", streamed), ("show", shown.stdout)):
            lines = [line for line in output.splitlines() if repeat in line]
            pids = {match[1] for line in lines if (match := re.search(r"Sandbox: [^()]+\((\d+)\)", line))}
            print("repeat report", label, len(lines), "of 200;", len(pids), "distinct subject PIDs", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mode = sys.argv[1]
        if mode == "check":
            boxed(Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
    else:
        with tempfile.TemporaryDirectory(prefix="aqts6p-", dir="/private/tmp") as tmp:
            root = Path(tmp)
            shutil.copyfile(__file__, root / "probe.py")
            try:
                probes(root)
            except Exception as error:
                sys.exit(repr(error).replace(str(root), "<probe>").replace(str(Path.home()), "<home>"))
