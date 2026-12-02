#!/usr/bin/python3
"""A stand-in harness with repeatable file opens and no provider account."""

import os
import sys

if sys.argv[1:] == ["--version"]:
    print("Claude Code 1.0.0")
    sys.exit(0)

# Check at entry, before imports can open new descriptors. Python 3.14's
# ctypes import can open the interpreter executable.
inherited = {}
for fd in os.listdir("/proc/self/fd"):
    if int(fd) > 2:
        try:
            inherited[fd] = os.readlink(f"/proc/self/fd/{fd}")
        except FileNotFoundError:
            pass  # listdir's own descriptor has already closed
assert not inherited, inherited

import ctypes
import errno
import mmap
import subprocess
import threading
from pathlib import Path

os.chdir("files")
Path("sub/a.txt").read_bytes()                      # relative to cwd
Path("link.txt").read_bytes()                       # symlink to sub/a.txt
folder = os.open("sub", os.O_RDONLY | os.O_DIRECTORY)
try:
    os.listdir(folder)
    with os.fdopen(os.open("dirfd.txt", os.O_RDONLY, dir_fd=folder), "rb") as file:
        with mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
            assert mapped[:1] == b"x"
finally:
    os.close(folder)

fd = os.open("sub/reopen.txt", os.O_PATH)
try:
    Path(f"/proc/self/fd/{fd}").read_bytes()          # reopen by descriptor
finally:
    os.close(fd)
os.close(os.open("only-path.txt", os.O_PATH))
os.close(os.open("sub/new.txt", os.O_CREAT | os.O_WRONLY, 0o600))
os.close(os.open("sub/a.txt", os.O_RDWR))
os.close(os.open("sub/readwrite.txt", os.O_RDWR))
Path("stat-only.txt").stat()

thread = threading.Thread(target=lambda: Path(".env").read_bytes())
thread.start()
thread.join()

if (child := os.fork()) == 0:
    Path("fork.txt").read_bytes()
    os._exit(0)
assert os.waitpid(child, 0)[1] == 0

for path in Path("names").iterdir():
    path.read_bytes()

libc = ctypes.CDLL(None, use_errno=True)
libc.syscall.restype = ctypes.c_long
how = (ctypes.c_uint64 * 3)(os.O_RDONLY, 0, 0)
# These syscall numbers are shared by Linux x86_64 and aarch64.
fd = libc.syscall(437, -100, b"openat2.txt", ctypes.byref(how), ctypes.sizeof(how))
assert fd >= 0, ctypes.get_errno()
os.close(fd)
for number in (425, 426, 427):
    # Invalid arguments never start a ring or submit work; ENOSYS identifies the filter.
    assert libc.syscall(number, 0, 0, 0, 0, 0, 0) == -1 and ctypes.get_errno() == errno.ENOSYS

home = Path.home()
try:
    (home / ".ssh" / "id_ed25519").read_bytes()
except FileNotFoundError:
    pass
else:
    raise AssertionError("the hidden key path was opened")
(home / ".claude" / "state.txt").read_bytes()       # counted for the harness
subprocess.run(["cat", home / ".claude" / "state.txt"], stdout=subprocess.DEVNULL, check=True)
Path(".git/object").read_bytes()
Path(".git/config").read_bytes()
Path(sys.argv[-1]).read_bytes()                     # read-only grant

subprocess.run(["node", "-e", 'require("node:fs").readFile("node.txt", e => { if (e) throw e })'],
               env={**os.environ, "UV_USE_IO_URING": "1"}, check=True)
subprocess.run(["npm", "--version"], check=True)
for _ in range(200):
    subprocess.run(["/bin/true"], check=True)
subprocess.run(["rg", "--threads", "4", "-l", "scan pattern", "scan"], stdout=subprocess.DEVNULL, check=True)
subprocess.run([sys.executable, "-c", 'import os, threading; '
                't=threading.Thread(target=lambda: os.execl("/bin/cat", "cat", "thread-exec.txt")); '
                't.start(); t.join()'], stdout=subprocess.DEVNULL, check=True)
print("read probe finished")
