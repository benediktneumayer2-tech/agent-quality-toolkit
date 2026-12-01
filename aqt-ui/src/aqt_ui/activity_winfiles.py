"""Snapshots of the watched paths, without following junctions or reading secret files."""
from __future__ import annotations

import codecs
import ctypes as C
from ctypes import wintypes as W
import hashlib
import msvcrt
import os
from pathlib import Path
import stat
import struct

from .activity_events import DEPENDENCY_DIRS, PREVIEW_BYTES, File, FileRoot, _secret_name
from .activity_win32 import DWORD_PTR, _function, checked, close_handle, kernel

_INVALID_HANDLE = W.HANDLE(-1).value
_REPARSE = stat.FILE_ATTRIBUTE_REPARSE_POINT
_DIRECTORY = stat.FILE_ATTRIBUTE_DIRECTORY
_READ_ATTRIBUTES = 0x80
_GENERIC_READ = 0x80000000
_OPEN_EXISTING = 3
_OPEN_REPARSE_POINT = 0x00200000
_BACKUP_SEMANTICS = 0x02000000
_FSCTL_READ_FILE_USN_DATA = 0x000900EB
_MAX_HASH_BYTES = 1024 * 1024


class _BasicFileInfo(C.Structure):
    _fields_ = [("created", C.c_int64), ("accessed", C.c_int64), ("written", C.c_int64),
                ("changed", C.c_int64), ("attributes", W.DWORD)]


_open = _function(kernel, "CreateFileW", W.HANDLE, W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD,
                  W.DWORD, W.HANDLE)
_file_info = _function(kernel, "GetFileInformationByHandleEx", W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
_control = _function(kernel, "DeviceIoControl", W.BOOL, W.HANDLE, W.DWORD, W.LPVOID, W.DWORD, W.LPVOID,
                     W.DWORD, DWORD_PTR, W.LPVOID)


def _usn(handle: int) -> int:
    versions = (W.WORD * 2)(2, 3)  # READ_FILE_USN_DATA: accept USN_RECORD_V2 or V3.
    out = C.create_string_buffer(1024)
    size = W.DWORD()
    if _control(handle, _FSCTL_READ_FILE_USN_DATA, C.byref(versions), C.sizeof(versions), out, len(out),
                C.byref(size), None) and size.value >= 32:
        version, = struct.unpack_from("<H", out, 4)
        if version == 2:
            return struct.unpack_from("<q", out, 24)[0]
        if version == 3 and size.value >= 48:
            return struct.unpack_from("<q", out, 40)[0]
    return 0


def _handle(path: Path, access: int, *, directory: bool = False) -> tuple[int, _BasicFileInfo]:
    # Hold a directory without delete sharing while walking it, so it cannot be replaced by a junction.
    share = 3 if directory else 7  # read/write, and delete for ordinary files
    handle = _open(str(path), access, share, None, _OPEN_EXISTING, _OPEN_REPARSE_POINT | _BACKUP_SEMANTICS, None)
    if handle == _INVALID_HANDLE:
        error = C.get_last_error()
        if error in (2, 3):
            raise FileNotFoundError(str(path))
        raise C.WinError(error)
    info = _BasicFileInfo()
    try:
        checked(_file_info(handle, 0, C.byref(info), C.sizeof(info)))
    except OSError:
        close_handle(handle)
        raise
    return handle, info


def _file(path: Path, metadata: os.stat_result, private: bool) -> File | None:
    handle, info = _handle(path, _READ_ATTRIBUTES if private else _GENERIC_READ)
    try:
        if info.attributes & (_REPARSE | _DIRECTORY):
            return None
        fingerprint = (metadata.st_ino, _usn(handle) or info.changed)
        if private:
            return File(fingerprint, metadata.st_size, None, metadata.st_mode, True)
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        handle = None   # the descriptor now owns the handle
        with os.fdopen(fd, "rb") as file:
            fresh = os.fstat(fd)
            data = file.read(_MAX_HASH_BYTES + 1 if fresh.st_size <= _MAX_HASH_BYTES else PREVIEW_BYTES)
        if fresh.st_size <= _MAX_HASH_BYTES and len(data) <= _MAX_HASH_BYTES:
            fingerprint = hashlib.sha256(data).hexdigest()
        preview = data[:PREVIEW_BYTES]
        content = None
        if b"\x00" not in preview:
            try:
                content = codecs.getincrementaldecoder("utf-8")().decode(preview, final=fresh.st_size <= len(preview))
            except UnicodeError:
                pass
        return File(fingerprint, fresh.st_size, content, fresh.st_mode)
    finally:
        if handle is not None:
            close_handle(handle)


def manifest(roots: dict[str, FileRoot], *, interim: bool = False) -> tuple[dict, bool]:
    files = {}
    complete = True

    def scan(path: Path, label: str, rel: str, private: bool):
        nonlocal complete
        try:
            info = path.lstat()
            if info.st_file_attributes & _REPARSE:
                return
            private = private or _secret_name(path.name)
            if stat.S_ISDIR(info.st_mode):
                if interim and rel and path.name in DEPENDENCY_DIRS:
                    return
                handle, directory = _handle(path, _READ_ATTRIBUTES, directory=True)
                try:
                    if directory.attributes & _DIRECTORY and not directory.attributes & _REPARSE:
                        with os.scandir(path) as entries:
                            for entry in entries:
                                scan(Path(entry.path), label, f"{rel}/{entry.name}" if rel else entry.name, private)
                finally:
                    close_handle(handle)
            elif stat.S_ISREG(info.st_mode):
                item = _file(path, info, private)
                if item is not None:
                    files[label, rel or path.name] = item
        except FileNotFoundError:
            pass  # The entry can disappear between listing and opening it.
        except OSError:
            complete = False

    for label, root in roots.items():
        scan(root.source, label, "", root.place not in ("project", "allowed"))
    return files, complete
