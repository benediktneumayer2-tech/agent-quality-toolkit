"""Run the Windows kernel-source probes in a throwaway home."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from aqt_ui.activity_win32 import Job, tcp_connections


def main(bash):
    with tempfile.TemporaryDirectory(prefix="aqt-job-") as temp, socket.socket() as listener, Job() as job:
        root = Path(temp)
        env = dict(os.environ, HOME=temp, USERPROFILE=temp, APPDATA=temp, LOCALAPPDATA=temp,
                   GIT_CONFIG_GLOBAL=str(root / "no-git-config"), MSYS2_ARG_CONV_EXCL="*")
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(10)
        port = listener.getsockname()[1]
        tcp_script = ("import socket, sys, time; "
                      "s=socket.create_connection(('127.0.0.1', int(sys.argv[1]))); time.sleep(2)")
        tcp_pid = job.start([sys.executable, "-c", tcp_script, str(port)], root, env,
                            flags=subprocess.CREATE_NO_WINDOW)
        bash_pid = job.start([bash, "--noprofile", "--norc", "-c",
                              'printf git-bash-ok > git-bash.txt; '
                              'for ((i=0;i<200;i++)); do cmd.exe /d /c "exit 17"; done; exit 0'],
                             root, env, flags=subprocess.CREATE_NO_WINDOW)
        connection, _ = listener.accept()
        connection.close()
        matches = 0
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            rows, active = job.snapshot()
            matches += any(pid == tcp_pid and host == "127.0.0.1" and remote_port == port
                           for pid, _, _, host, remote_port in tcp_connections(active))
            total, running = job.accounting()
            if not running and len(rows) == total and all(row["exit"] is not None for row in rows):
                break
            time.sleep(.15)
        short = [row for row in rows if Path(row["exe"]).name.lower() == "cmd.exe"]
        summary = {"windows": sys.getwindowsversion().build, "total_processes": total, "program_rows": len(rows),
                   "short_named": len(short), "short_exit_17": sum(row["exit"] == 17 for row in short),
                   "short_argv": sum(bool(row["argv"]) for row in short), "git_bash_exit": next(
                       (row["exit"] for row in rows if row["pid"] == bash_pid), None), "direct_samples": matches}
        print(json.dumps(summary), flush=True)
        assert summary["short_named"] == summary["short_exit_17"] == 200
        assert total == len(rows) and not running
        assert summary["git_bash_exit"] == 0 and (root / "git-bash.txt").read_text() == "git-bash-ok"
        assert matches


if __name__ == "__main__":
    main(sys.argv[1])
