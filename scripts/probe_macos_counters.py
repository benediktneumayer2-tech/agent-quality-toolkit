"""Temporary GitHub macOS probe for the Activity process-count upper bound."""

import ctypes
import errno
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TRUE = "/usr/bin/true"
SHELL = "/bin/sh"
PID_CYCLE = 99999 - 100
PROC_PIDCOALITIONINFO = 20


class CoalitionIds(ctypes.Structure):
    _fields_ = [("ids", ctypes.c_uint64 * 2), ("reserved", ctypes.c_uint64 * 3)]


def darwin_symbol(name, library, argument_types):
    try:
        handle = ctypes.CDLL(library, use_errno=True)
    except OSError:
        handle = ctypes.CDLL(None, use_errno=True)
    function = getattr(handle, name, None)
    if function is not None:
        function.argtypes = argument_types
        function.restype = ctypes.c_int
    return function


class Coalitions:
    def __init__(self):
        self.pidinfo = darwin_symbol("proc_pidinfo", "/usr/lib/libproc.dylib",
                                    [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int])
        self.usage = darwin_symbol("coalition_info_resource_usage", "/usr/lib/system/libsystem_kernel.dylib",
                                  [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t])

    def resource_id(self, pid):
        if self.pidinfo is None:
            raise OSError(errno.ENOSYS, "proc_pidinfo symbol unavailable")
        info = CoalitionIds()
        size = ctypes.sizeof(info)
        ctypes.set_errno(0)
        if self.pidinfo(pid, PROC_PIDCOALITIONINFO, 0, ctypes.byref(info), size) != size:
            code = ctypes.get_errno() or errno.EIO
            raise OSError(code, f"proc_pidinfo: {os.strerror(code)}")
        return info.ids[0]

    def tasks_started(self, cid):
        if self.usage is None:
            raise OSError(errno.ENOSYS, "coalition_info_resource_usage symbol unavailable")
        data = (ctypes.c_uint64 * 2)()
        ctypes.set_errno(0)
        if self.usage(cid, data, ctypes.sizeof(data)) != 0:
            code = ctypes.get_errno() or errno.EIO
            raise OSError(code, f"coalition_info_resource_usage: {os.strerror(code)}")
        return data[0]


def emit(kind, **fields):
    print("MAC_COUNTER " + json.dumps({"kind": kind, **fields}, sort_keys=True), flush=True)


def read(call, *args):
    start = time.perf_counter_ns()
    try:
        value = {"value": call(*args)}
    except OSError as error:
        value = {"errno": error.errno, "error": error.strerror}
    return {**value, "us": round((time.perf_counter_ns() - start) / 1000, 3)}


def spawn(argv):
    pid = os.posix_spawn(argv[0], argv, os.environ)
    _, status = os.waitpid(pid, 0)
    if os.waitstatus_to_exitcode(status):
        raise RuntimeError(f"{Path(argv[0]).name} exited with wait status {status}")
    return pid


def repeat(argv, count):
    for _ in range(count):
        spawn(argv)


def shell_loop():
    spawn([SHELL, "-ec", "for i in $(seq 200); do /usr/bin/true; done"])


def subshells():
    # The asynchronous list has a child PID. Its only command is the shell builtin true.
    script = """
        i=0
        while [ "$i" -lt 50 ]; do
            (true) &
            child=$!
            wait "$child"
            printf '%s\n' "$child"
            i=$((i + 1))
        done
    """
    pids = subprocess.check_output([SHELL, "-ec", script], text=True).split()
    if len(pids) != 50 or len(set(pids)) != 50 or not all(pid.isdecimal() for pid in pids):
        raise RuntimeError("expected 50 distinct fork-only child PIDs")


def lineage(coalitions):
    # Inspect the ancestry outside Seatbelt and only log names of known runner components.
    known = {"Runner.Listener", "Runner.Worker", "RunnerService", "launchd", "bash", "sh", "zsh",
             "python", "python3", "python3.12", "runsvc.sh", "run.sh", "Terminal", "login"}
    snapshot = subprocess.check_output(["/bin/ps", "-A", "-o", "pid=,ppid=,comm="], text=True)
    processes = {}
    for line in snapshot.splitlines():
        pid, parent, command = line.strip().split(maxsplit=2)
        processes[int(pid)] = (int(parent), Path(command).name)
    pid = os.getpid()
    ancestors = []
    while pid in processes:
        parent, name = processes[pid]
        ancestors.append({"pid": pid, "name": name if name in known else "<other>",
                          "resource_coalition": read(coalitions.resource_id, pid)})
        pid = parent
    return ancestors


def measure(mode, marker):
    try:
        marker.read_bytes()
        marker_readable = True
    except PermissionError:
        marker_readable = False
    if marker_readable != (mode == "outside"):
        raise RuntimeError("unexpected Seatbelt marker access")

    coalitions = Coalitions()
    lookup = read(coalitions.resource_id, os.getpid())
    with subprocess.Popen([SHELL, "-c", "read -r hold"], stdin=subprocess.PIPE) as child:
        child_lookup = read(coalitions.resource_id, child.pid)
        child.communicate(b"\n", timeout=5)
    emit("identity", mode=mode, euid=os.geteuid(), marker_readable=marker_readable,
         resource_coalition=lookup, child_coalition=child_lookup)

    batches = [
        ("posix_spawn", 200, lambda: repeat([TRUE], 200)),
        ("shell_loop", 200, shell_loop),
        ("shell_exec", 50, lambda: repeat([SHELL, "-c", f"exec {TRUE}"], 50)),
        ("fork_only", 50, subshells),
        ("shell_builtin_control", 50, lambda: repeat([SHELL, "-c", ":"], 50)),
    ]
    for name, count, workload in batches:
        # A's marker processes are outside B's measurement window.
        a_before = read(spawn, [TRUE])
        b_before = read(coalitions.tasks_started, lookup["value"]) if "value" in lookup else None
        workload()
        b_after = read(coalitions.tasks_started, lookup["value"]) if "value" in lookup else None
        a_after = read(spawn, [TRUE])
        a_delta = b_delta = None
        if "value" in a_before and "value" in a_after:
            a_delta = (a_after["value"] - a_before["value"]) % PID_CYCLE
        if b_before and b_after and "value" in b_before and "value" in b_after:
            b_delta = b_after["value"] - b_before["value"]
        emit("batch", mode=mode, batch=name, size=count,
             a_before=a_before, a_after=a_after, a_raw_delta=a_delta,
             a_delta=a_delta - 1 if a_delta is not None else None,
             b_before=b_before, b_after=b_after, b_delta=b_delta)


def main():
    from aqt_egress.box import PROXY_PORT, SeatbeltAccess, seatbelt_profile
    from aqt_evidence import seatbelt

    emit("runner", macos=platform.mac_ver()[0], darwin=platform.release(), arch=platform.machine(),
         euid=os.geteuid(), ancestry=lineage(Coalitions()))
    with tempfile.TemporaryDirectory(prefix="aqt-mac-counter-") as directory:
        root = Path(directory).resolve()
        marker = root / "outside-only"
        marker.write_text("Seatbelt check")
        temp = root / "box-temp"
        temp.mkdir()
        script = Path(__file__).resolve()
        python = Path(sys.executable)
        system = ("/usr", "/bin", "/sbin", "/System/Library", "/Library/Apple/System/Library",
                  "/private/etc/ssl", "/private/etc/localtime", "/private/var/db/timezone", "/private/var/select")
        readonly = [Path(path) for path in system if Path(path).exists()]
        readonly += [Path(sys.prefix), Path(sys.base_prefix), python.parent, script]
        access = SeatbeltAccess(readonly, [temp], readonly, [], temp, temp / "unused-hook.sock")
        profile = seatbelt_profile(port=PROXY_PORT, hidden=[], read_only=[], writable=[], readable=[],
                                   closed=([], []), opened=[], access=access)
        profile_file = seatbelt.write_profile(root / "activity.sb", profile)
        env = {"HOME": str(temp), "TMPDIR": str(temp), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"}
        command = [str(python), "-I", "-B", "-S", str(script)]
        subprocess.run([*command, "outside", str(marker)], env=env, cwd=temp, check=True)
        subprocess.run([seatbelt.SANDBOX_EXEC, "-f", str(profile_file), *command, "inside", str(marker)],
                       env=env, cwd=temp, check=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        measure(sys.argv[1], Path(sys.argv[2]))
