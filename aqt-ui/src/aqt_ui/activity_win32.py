"""The Windows Job Object and its two kernel observation sources."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading


def _function(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, args
    return function


kernel = C.WinDLL("kernel32", use_last_error=True)
ntdll = C.WinDLL("ntdll")
shell = C.WinDLL("shell32", use_last_error=True)
iphlpapi = C.WinDLL("iphlpapi")
SIZE_T = C.c_size_t
DWORD_PTR = C.POINTER(W.DWORD)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x100000
WAIT_TIMEOUT = 258
JOB_OBJECT_MSG_NEW_PROCESS = 6
JOB_OBJECT_MSG_EXIT_PROCESS = 7
JOB_OBJECT_MSG_ABNORMAL_EXIT_PROCESS = 8
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
JOB_OBJECT_ASSOCIATE_COMPLETION_PORT = 7
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
CREATE_SUSPENDED = 0x4
CREATE_UNICODE_ENVIRONMENT = 0x400


class _BasicLimits(C.Structure):
    _fields_ = [("process_time", C.c_int64), ("job_time", C.c_int64), ("flags", W.DWORD),
                ("min_working_set", SIZE_T), ("max_working_set", SIZE_T), ("active_limit", W.DWORD),
                ("affinity", SIZE_T), ("priority", W.DWORD), ("scheduling", W.DWORD)]


class _ExtendedLimits(C.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", C.c_uint64 * 6), ("process_memory", SIZE_T),
                ("job_memory", SIZE_T), ("peak_process_memory", SIZE_T), ("peak_job_memory", SIZE_T)]


class _Accounting(C.Structure):
    _fields_ = [("times", C.c_int64 * 4), ("page_faults", W.DWORD), ("total", W.DWORD),
                ("active", W.DWORD), ("terminated", W.DWORD)]


class _CompletionPort(C.Structure):
    _fields_ = [("key", W.LPVOID), ("port", W.HANDLE)]


class _StartupInfo(C.Structure):
    _fields_ = [("cb", W.DWORD), ("reserved", W.LPWSTR), ("desktop", W.LPWSTR), ("title", W.LPWSTR),
                ("x", W.DWORD), ("y", W.DWORD), ("width", W.DWORD), ("height", W.DWORD),
                ("cols", W.DWORD), ("rows", W.DWORD), ("fill", W.DWORD), ("flags", W.DWORD),
                ("show", W.WORD), ("reserved_size", W.WORD), ("reserved_bytes", W.LPVOID),
                ("stdin", W.HANDLE), ("stdout", W.HANDLE), ("stderr", W.HANDLE)]


class _ProcessInfo(C.Structure):
    _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]


class _ProcessBasicInfo(C.Structure):
    _fields_ = [("exit_status", W.LONG), ("peb", W.LPVOID), ("affinity", SIZE_T), ("priority", W.LONG),
                ("pid", SIZE_T), ("parent", SIZE_T)]


class _UnicodeString(C.Structure):
    _fields_ = [("length", W.WORD), ("max_length", W.WORD), ("buffer", W.LPVOID)]


create_job = _function(kernel, "CreateJobObjectW", W.HANDLE, W.LPVOID, W.LPCWSTR)
set_job_info = _function(kernel, "SetInformationJobObject", W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
query_job = _function(kernel, "QueryInformationJobObject", W.BOOL,
                      W.HANDLE, C.c_int, W.LPVOID, W.DWORD, DWORD_PTR)
create_port = _function(kernel, "CreateIoCompletionPort", W.HANDLE, W.HANDLE, W.HANDLE, SIZE_T, W.DWORD)
get_packet = _function(kernel, "GetQueuedCompletionStatus", W.BOOL, W.HANDLE, DWORD_PTR,
                       C.POINTER(SIZE_T), C.POINTER(W.LPVOID), W.DWORD)
close_handle = _function(kernel, "CloseHandle", W.BOOL, W.HANDLE)
create_process = _function(kernel, "CreateProcessW", W.BOOL, W.LPCWSTR, W.LPWSTR, W.LPVOID, W.LPVOID,
                           W.BOOL, W.DWORD, W.LPVOID, W.LPCWSTR, C.POINTER(_StartupInfo), C.POINTER(_ProcessInfo))
assign_job = _function(kernel, "AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE)
resume_thread = _function(kernel, "ResumeThread", W.DWORD, W.HANDLE)
stop_job = _function(kernel, "TerminateJobObject", W.BOOL, W.HANDLE, W.UINT)
stop_process = _function(kernel, "TerminateProcess", W.BOOL, W.HANDLE, W.UINT)
open_process = _function(kernel, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
is_in_job = _function(kernel, "IsProcessInJob", W.BOOL, W.HANDLE, W.HANDLE, C.POINTER(W.BOOL))
image_name = _function(kernel, "QueryFullProcessImageNameW", W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, DWORD_PTR)
process_info = _function(ntdll, "NtQueryInformationProcess", W.LONG, W.HANDLE, C.c_int, W.LPVOID, W.DWORD, DWORD_PTR)
split_command_line = _function(shell, "CommandLineToArgvW", C.POINTER(W.LPWSTR), W.LPCWSTR, C.POINTER(C.c_int))
free = _function(kernel, "LocalFree", W.LPVOID, W.LPVOID)
wait_handle = _function(kernel, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
exit_code = _function(kernel, "GetExitCodeProcess", W.BOOL, W.HANDLE, DWORD_PTR)
process_times = _function(kernel, "GetProcessTimes", W.BOOL, W.HANDLE, *([C.POINTER(W.FILETIME)] * 4))
set_dll_directory = _function(kernel, "SetDllDirectoryW", W.BOOL, W.LPCWSTR)
tcp_table = _function(iphlpapi, "GetExtendedTcpTable", W.DWORD, W.LPVOID, DWORD_PTR, W.BOOL,
                      W.ULONG, C.c_int, W.ULONG)


def checked(result):
    if not result:
        raise C.WinError(C.get_last_error())
    return result


def system_environment(env: dict) -> dict:
    """Remove the frozen app's private paths before starting an external program."""
    bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    for key, value in list(env.items()):
        if key.startswith("_PYI_") or key in ("_MEIPASS2", "PYINSTALLER_RESET_ENVIRONMENT"):
            del env[key]
            continue
        parts = value.split(os.pathsep)
        kept = [part for part in parts if not Path(os.path.normpath(part.strip('"'))).is_relative_to(bundle)]
        if kept != parts:
            if any(kept):
                env[key] = os.pathsep.join(kept)
            else:
                del env[key]
    return env


def _time(handle: int, *, ended: bool = False) -> float | None:
    times = [W.FILETIME() for _ in range(4)]
    if process_times(handle, *(C.byref(value) for value in times)):
        value = times[int(ended)]
        ticks = value.dwHighDateTime << 32 | value.dwLowDateTime
        if ticks:
            return (ticks - 116444736000000000) / 10_000_000  # FILETIME uses 100 ns ticks since 1601.


def _program(handle: int) -> dict | None:
    image = C.create_unicode_buffer(32768)
    length = W.DWORD(len(image))
    if not image_name(handle, 0, image, C.byref(length)):
        return None
    exe = image.value
    info = _ProcessBasicInfo()
    parent = info.parent if process_info(handle, 0, C.byref(info), C.sizeof(info), None) == 0 else None
    # ProcessCommandLineInformation can query another process without reading its address space.
    buf = C.create_string_buffer(4096)
    needed = W.DWORD()
    result = process_info(handle, 60, buf, len(buf), C.byref(needed))
    if result and len(buf) < needed.value <= 131072:
        buf = C.create_string_buffer(needed.value)
        result = process_info(handle, 60, buf, len(buf), C.byref(needed))
    argv = []
    if result == 0:
        command = _UnicodeString.from_buffer(buf)
        if command.length:
            count = C.c_int()
            args = split_command_line(C.wstring_at(command.buffer, command.length // 2), C.byref(count))
            if args:
                try:
                    argv = args[:count.value]
                finally:
                    free(args)
    return {"exe": exe, "argv": argv, "ppid": parent, "started_at": _time(handle)}


class Job:
    """An unnamed, non-inheritable job. Drain its port even while the log or manifest is busy."""

    def __init__(self):
        self.handle = checked(create_job(None, None))
        self.port = None
        try:
            limits = _ExtendedLimits()
            limits.basic.flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            checked(set_job_info(self.handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, C.byref(limits), C.sizeof(limits)))
            self.port = checked(create_port(W.HANDLE(-1), None, 0, 1))
            association = _CompletionPort(1, self.port)
            checked(set_job_info(self.handle, JOB_OBJECT_ASSOCIATE_COMPLETION_PORT, C.byref(association),
                                 C.sizeof(association)))
        except BaseException:
            if self.port:
                close_handle(self.port)
            close_handle(self.handle)
            raise
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self.roots: dict[int, int] = {}
        self.active: dict[int, tuple[int, dict]] = {}
        self.rows: list[dict] = []
        self.error: OSError | None = None
        self.watcher = threading.Thread(target=self._watch, name="aqt-job", daemon=True)
        self.watcher.start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed.set()
        self.watcher.join()
        close_handle(self.handle)  # With no other copy, closing this handle ends every member.
        close_handle(self.port)
        for handle, _ in self.active.values():
            close_handle(handle)
        for handle in self.roots.values():
            close_handle(handle)

    def start(self, argv: list[str], cwd, env: dict | None = None, *, flags: int = 0,
              command_line: str | None = None) -> int:
        startup = _StartupInfo(cb=C.sizeof(_StartupInfo))
        info = _ProcessInfo()
        command = C.create_unicode_buffer(command_line or subprocess.list2cmdline(argv))
        block = None if env is None else C.create_unicode_buffer(
            "\0".join(f"{key}={value}" for key, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0"
        )
        checked(create_process(argv[0], command, None, None, False, flags | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT,
                               block, os.fspath(cwd), C.byref(startup), C.byref(info)))
        try:
            checked(assign_job(self.handle, info.process))
            if resume_thread(info.thread) == 0xFFFFFFFF:
                raise C.WinError(C.get_last_error())
            self.roots[info.pid] = info.process
            info.process = None
            return info.pid
        except BaseException:
            stop_process(info.process, 1)
            raise
        finally:
            close_handle(info.thread)
            if info.process:
                close_handle(info.process)

    def running(self, root_pid: int) -> bool:
        return wait_handle(self.roots[root_pid], 0) == WAIT_TIMEOUT

    def contains(self, pid: int) -> bool:
        handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            return self._member(handle)
        finally:
            close_handle(handle)

    def _member(self, handle: int) -> bool:
        member = W.BOOL()
        return bool(is_in_job(handle, self.handle, C.byref(member)) and member.value)

    def accounting(self) -> tuple[int, int]:
        info = _Accounting()
        checked(query_job(self.handle, JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION, C.byref(info), C.sizeof(info), None))
        return info.total, info.active

    def terminate(self):
        checked(stop_job(self.handle, 1))

    def snapshot(self) -> tuple[list[dict], set[int]]:
        with self.lock:
            if self.error:
                raise self.error
            # Exit messages can be dropped. A retained process handle still gives its actual exit code.
            for pid in list(self.active):
                self._end(pid)
            return [row.copy() for row in self.rows], set(self.active)

    def _watch(self):
        code, key, value = W.DWORD(), SIZE_T(), W.LPVOID()
        while not self.closed.is_set():
            if not get_packet(self.port, C.byref(code), C.byref(key), C.byref(value), 50):
                error = C.get_last_error()
                if error != WAIT_TIMEOUT:
                    with self.lock:
                        self.error = C.WinError(error)
                    return
                continue
            pid = value.value
            if pid and code.value == JOB_OBJECT_MSG_NEW_PROCESS:
                self._new(pid)
            elif code.value in (JOB_OBJECT_MSG_EXIT_PROCESS, JOB_OBJECT_MSG_ABNORMAL_EXIT_PROCESS):
                with self.lock:
                    self._end(pid)

    def _new(self, pid: int):
        handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
        if not handle:
            return
        try:
            if not self._member(handle):
                return
            row = _program(handle)
            if row is None:
                return
            with self.lock:
                if pid in self.active:
                    return
                row.update(pid=pid, exit=None, ended_at=None)
                self.rows.append(row)
                self.active[pid] = handle, row
                handle = None
        finally:
            if handle:
                close_handle(handle)

    def _end(self, pid: int):
        if pid not in self.active:
            return
        handle, row = self.active[pid]
        code = W.DWORD()
        if wait_handle(handle, 0) == 0 and exit_code(handle, C.byref(code)):
            row.update(exit=code.value, ended_at=_time(handle, ended=True))
            del self.active[pid]
            close_handle(handle)


# MIB_TCPROW_OWNER_PID and MIB_TCP6ROW_OWNER_PID. Ports occupy the first two bytes of a DWORD.
_TCP4 = struct.Struct("=I4sH2x4sH2xI")
_TCP6 = struct.Struct("=16sIH2x16sIH2xII")


def tcp_connections(pids: set[int] | None = None):
    """Yield (pid, local address, local port, remote address, remote port) for current job processes."""
    if pids == set():
        return
    for family, layout in ((socket.AF_INET, _TCP4), (socket.AF_INET6, _TCP6)):
        size = W.DWORD()
        buf = None
        for _ in range(3):
            result = tcp_table(buf, C.byref(size), False, family, 4, 0)  # TCP_TABLE_OWNER_PID_CONNECTIONS
            if result != 122:  # ERROR_INSUFFICIENT_BUFFER (table can grow between calls)
                break
            buf = C.create_string_buffer(size.value)
        if result or buf is None:
            continue
        count, = struct.unpack_from("=I", buf)
        for index in range(count):
            row = layout.unpack_from(buf, 4 + layout.size * index)
            if family == socket.AF_INET:
                _, local, local_port, remote, remote_port, pid = row
            else:
                local, _, local_port, remote, _, remote_port, _, pid = row
            if remote_port and (pids is None or pid in pids):
                yield pid, socket.inet_ntop(family, local), socket.ntohs(local_port), \
                    socket.inet_ntop(family, remote), socket.ntohs(remote_port)
