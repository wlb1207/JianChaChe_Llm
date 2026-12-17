"""Local NTFS operations shared by the ANSYS postprocessor and the history importer.

Only ordinary single-stream ANSYS files can be retired. Keep a recoverable
same-volume original until the final path has been reopened on the checked disk.
"""
from __future__ import annotations

import ctypes as ct
import hashlib
import msvcrt
import os
import stat
from ctypes import wintypes as wt
from pathlib import Path

SOURCE = "\\\\?\\Volume{6b911275-ca64-46db-94a5-608d55f51e7d}\\"
VOLUME = "\\\\?\\Volume{8742a642-0000-0000-0000-100000000000}\\"
ARCHIVE = Path(VOLUME) / "ANSYS_Archive"
MIN_BYTES = 16 * 1024**2
# Observed little-endian MAPDL binary record types. Never select .db by name.
FORMATS = {".rst": 12, ".mode": 9, ".full": 4, ".esav": 3, ".emat": 2, ".r001": 29}
BLOCK = 4 * 1024**2
_INVALID = ct.c_void_p(-1).value
_kernel = ct.WinDLL("kernel32", use_last_error=True)


def _api(name, result, *params):
    function = getattr(_kernel, name)
    function.restype, function.argtypes = result, params
    return function


_create = _api("CreateFileW", wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD,
               wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE)
_close = _api("CloseHandle", wt.BOOL, wt.HANDLE)
_read = _api("ReadFile", wt.BOOL, wt.HANDLE, wt.LPVOID, wt.DWORD, wt.LPDWORD, wt.LPVOID)
_find_stream = _api("FindFirstStreamW", wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.LPVOID, wt.DWORD)
_next_stream = _api("FindNextStreamW", wt.BOOL, wt.HANDLE, wt.LPVOID)
_close_find = _api("FindClose", wt.BOOL, wt.HANDLE)
_volume = _api("GetVolumeNameForVolumeMountPointW", wt.BOOL, wt.LPCWSTR, wt.LPWSTR, wt.DWORD)
_info = _api("GetVolumeInformationW", wt.BOOL, wt.LPCWSTR, wt.LPWSTR, wt.DWORD,
             wt.LPDWORD, wt.LPDWORD, wt.LPDWORD, wt.LPWSTR, wt.DWORD)


class UnsafeFile(RuntimeError):
    """Conservative refusal. Leave the local copy available for review."""


def require(ok, reason):
    if not ok:
        raise UnsafeFile(reason)


def check_volume(root, expected, label=None):
    name = ct.create_unicode_buffer(64)
    disk = ct.create_unicode_buffer(256)
    fs = ct.create_unicode_buffer(32)
    require(_volume(root, name, len(name)) and name.value.lower() == expected.lower(),
            f"{root} not mounted on expected volume")
    require(_info(expected, disk, len(disk), None, None, None, fs, len(fs)) and
            fs.value == "NTFS" and (not label or disk.value == label), "Wrong volume or filesystem")


def check_drives():
    check_volume("E:\\", SOURCE)
    check_volume("F:\\", VOLUME, "WLB")


def real_directory(path: Path, create=False):
    """Validate each component before creating any child. Reject junctions too."""
    require(path.is_absolute() and ".." not in path.parts, "Expected absolute real directory")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        require(":" not in part and part == part.rstrip(" ."), "Ambiguous directory")
        current /= part
        if create and not os.path.lexists(current):
            current.mkdir(exist_ok=True)
        st = current.lstat()
        require(stat.S_ISDIR(st.st_mode) and not st.st_file_attributes & 1024, "Redirected directory")


def plain(p: Path):
    st = p.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and
            not st.st_file_attributes & (1024 | 16384 | 4096), "Linked, encrypted or offline file")
    return st


def _single_stream(p):
    class Stream(ct.Structure):
        _fields_ = [("length", ct.c_longlong), ("name", ct.c_wchar * 296)]
    data = Stream()
    handle = _find_stream(str(p), 0, ct.byref(data), 0)
    if handle == _INVALID:
        raise ct.WinError(ct.get_last_error())
    try:
        require(data.name == "::$DATA" and not _next_stream(handle, ct.byref(data))
                and ct.get_last_error() == 38, "Unexpected NTFS streams")
    finally:
        _close_find(handle)


def locked_read(path, *, movable=False, direct=False):
    # FILE_SHARE_READ, optionally FILE_SHARE_DELETE so we can rename the
    # open original. No concurrent writer can retain or obtain write access.
    flags = 0x20000000 if direct else 0x08000000  # NO_BUFFERING / SEQUENTIAL_SCAN
    handle = _create(str(path), 0x80000000, 5 if movable else 1, None, 3, flags, None)
    if handle == _INVALID:
        raise ct.WinError(ct.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        _close(handle)
        raise
    return os.fdopen(fd, "rb", buffering=0)


def fingerprint(stream):
    digest = hashlib.sha256()
    while data := stream.read(BLOCK):
        digest.update(data)
    return digest.hexdigest()


def synced_copy(local, partial: Path):
    digest = hashlib.sha256()
    with partial.open("xb", buffering=0) as output:
        while data := local.read(BLOCK):
            require(output.write(data) == len(data), "Short write")
            digest.update(data)
        os.fsync(output.fileno())
    return digest.hexdigest()


def _disk_hash(path, size):
    """Read the separate WLB copy back without using Windows file cache."""
    if size % 4096:
        with locked_read(path) as f:
            return fingerprint(f)
    digest = hashlib.sha256()
    buf = ct.create_string_buffer(BLOCK + 4095)
    address = (ct.addressof(buf) + 4095) & ~4095
    data = memoryview((ct.c_ubyte * BLOCK).from_address(address)).cast("B")
    nread = wt.DWORD()
    with locked_read(path, direct=True) as f:
        handle = msvcrt.get_osfhandle(f.fileno())
        remaining = size
        while remaining:
            request = min(remaining, BLOCK)
            if not _read(handle, address, request, ct.byref(nread), None):
                raise ct.WinError(ct.get_last_error())
            require(nread.value == request, "Short disk read")
            digest.update(data[:request])
            remaining -= request
    return digest.hexdigest()


def confirm_header(file, ext):
    file.seek(0)
    header = file.read(12)
    require(ext in FORMATS and header[:8] == bytes.fromhex("6400000000000080")
            and int.from_bytes(header[8:12], "little") == FORMATS[ext], "Unexpected ANSYS binary header")
    file.seek(0)


def _same_open_file(stream, path):
    return os.path.samestat(os.fstat(stream.fileno()), path.stat())


def confirm_link(link, target):
    require(link.is_symlink() and link.lstat().st_nlink == 1 and
            os.readlink(link) == str(target), "Wrong WLB link")


def _read_original_name(name, actual, local, size):
    with locked_read(name) as stream:
        require(os.path.samestat(os.fstat(stream.fileno()), os.fstat(actual.fileno())),
                "Original path did not reach verified file")
        for pos in (0, size // 2, size - 65536):
            local.seek(pos)
            stream.seek(pos)
            sample = stream.read(65536)
            require(len(sample) == 65536 and sample == local.read(65536), "Original path read failed")


def publish(source: Path, target: Path, link: Path, sha: str, identity: tuple[int, int, int],
            *, aliases=(), before_switch=None, after_check=None, validate_file=confirm_header):
    """Recheck both copies. Checkpoint before the swap and again before freeing E:.

    A crash between the two renames leaves .wlb-original next to the source.
    Repeating the identical transaction recovers without overwriting any new run.
    """
    check_drives()
    require(source.drive.upper() == "E:" and link.drive.upper() == "E:" and
            target.is_relative_to(ARCHIVE) and target.suffix.lower() == source.suffix.lower(),
            "Invalid archive paths")
    for parent in {source.parent, target.parent, link.parent}:
        real_directory(parent)
    backup = source.with_name(source.name + ".wlb-original")
    inode, size, mtime = identity
    require(size >= MIN_BYTES, "Too small")
    dest = plain(target)
    require(dest.st_size == size and dest.st_mtime_ns == mtime and dest.st_file_attributes in (0, 32),
            "Archive attributes changed")
    recovering = os.path.lexists(backup)
    if recovering and not os.path.lexists(source):
        # Never replace an unexpected new file during recovery.
        require(plain(backup).st_ino == inode, "Unrecognized recovery file")
        backup.rename(source)
        recovering = False
    original = backup if recovering else source
    active_link = source if recovering else link
    confirm_link(active_link, target)
    st = plain(original)
    require((st.st_ino, st.st_size, st.st_mtime_ns) == identity and st.st_file_attributes in (0, 32),
            "Local result changed")
    with locked_read(original, movable=True) as local, locked_read(target) as external:
        require(_same_open_file(local, original) and _same_open_file(external, active_link),
                "File identity changed")
        _single_stream(original)
        validate_file(local, source.suffix.lower())
        require(fingerprint(local) == sha, "Local SHA-256 changed")
        require(_disk_hash(active_link, size) == sha, "WLB SHA-256 mismatch")
        check_drives()
        if before_switch:
            before_switch()
        if not recovering:
            require(_same_open_file(local, source), "Source replaced")
            source.rename(backup)
        try:
            if not recovering:
                link.rename(source)
            confirm_link(source, target)
            for name in (source, *aliases):
                _read_original_name(name, external, local, size)
            check_drives()
            require(_same_open_file(local, backup) and plain(backup).st_ino == inode and
                    _same_open_file(external, target), "Result changed during verification")
            if after_check:
                after_check()
            # All files and the archive link have been verified. The open handle
            # holds the original until this block closes.
            backup.unlink()
        except BaseException:
            if source.is_symlink() and os.readlink(source) == str(target) and not os.path.lexists(link):
                source.rename(link)
            if not os.path.lexists(source) and os.path.lexists(backup):
                backup.rename(source)
            raise
