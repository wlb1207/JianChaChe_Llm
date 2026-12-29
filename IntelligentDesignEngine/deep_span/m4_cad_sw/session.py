"""Windows-only serial execution and private, PID-bound 2018 sessions."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .schema import DEFAULT_TMP_DIR, SW_EXE, SW_PYTHON, cad_path


def lock_temp():
    tmp = cad_path(DEFAULT_TMP_DIR, DEFAULT_TMP_DIR)
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
                      PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    import tempfile
    tempfile.tempdir = str(tmp)
    return tmp


def _kernel():
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel.CreateMutexW.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    kernel.WaitForSingleObject.argtypes = (wt.HANDLE, wt.DWORD)
    return kernel


@contextmanager
def exclusive_session():
    kernel = _kernel()
    handle = kernel.CreateMutexW(None, False, r"Local\Wave2_SW2018_CAD")
    if not handle:
        raise ct.WinError(ct.get_last_error())
    exists = ct.get_last_error() == 183
    try:
        if exists:
            raise RuntimeError("Another verification owns the serial CAD session")
        yield
    finally:
        kernel.CloseHandle(handle)


def process_state():
    """A Windows process object can remain enumerable after its wait handle is signaled."""
    class Process(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD),
                    ("heap", ct.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                    ("ppid", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD),
                    ("name", wt.WCHAR*260)]

    kernel = _kernel()
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ct.c_void_p(-1).value:
        raise ct.WinError(ct.get_last_error())
    rows = []
    p = Process()
    p.size = ct.sizeof(p)
    try:
        ok = kernel.Process32FirstW(wt.HANDLE(snapshot), ct.byref(p))
        if not ok:
            raise ct.WinError(ct.get_last_error())
        while ok:
            if re.match(r"(?i)^(sldworks|ansys\d*|mapdl.*|ansyswbu|runwb2|occt.*|cadquery.*)\.exe$", p.name):
                handle = kernel.OpenProcess(0x101000, False, p.pid)
                if not handle:
                    handle = kernel.OpenProcess(0x100000, False, p.pid)
                signaled = False
                code = None
                if handle:
                    try:
                        # The wait result and absence of threads are both required.
                        # A retained process object may have a stale STILL_ACTIVE code.
                        signaled = kernel.WaitForSingleObject(handle, 0) == 0
                        value = wt.DWORD()
                        if kernel.GetExitCodeProcess(wt.HANDLE(handle), ct.byref(value)):
                            code = value.value
                    finally:
                        kernel.CloseHandle(handle)
                rows.append(dict(pid=p.pid, ppid=p.ppid, name=p.name, threads=p.threads,
                                 signaled=signaled, exit_code=code, active=not signaled or p.threads != 0))
            ok = kernel.Process32NextW(wt.HANDLE(snapshot), ct.byref(p))
    finally:
        kernel.CloseHandle(snapshot)
    return rows


def check_idle():
    rows = process_state()
    if any(p["active"] for p in rows):
        raise RuntimeError(f"Existing CAD/solver session protected: {rows}")
    # CadQuery hosts run as python.exe. The scientific launcher has psutil
    # available and holds the same named mutex throughout the isolated worker.
    if Path(sys.executable).resolve() != Path(SW_PYTHON).resolve():
        import psutil
        for p in psutil.process_iter(["name", "pid"]):
            if (p.info["name"] or "").lower() not in ("python.exe", "pythonw.exe", "uv.exe"):
                continue
            try:
                if any(any(token in arg.lower() for token in ("_occt.py", "_cadquery_", "cadquery-ocp"))
                       for arg in p.cmdline()):
                    raise RuntimeError(f"Existing OCCT worker protected, PID {p.pid}")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    return rows


def modal_windows(pid):
    """Read only labels of visible windows belonging to the privately launched process."""
    user = ct.WinDLL("user32", use_last_error=True)
    windows = []
    callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    @callback
    def collect(hwnd, _):
        owner = wt.DWORD()
        user.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(owner))
        if owner.value == pid and user.IsWindowVisible(wt.HWND(hwnd)):
            title, kind = ct.create_unicode_buffer(256), ct.create_unicode_buffer(128)
            user.GetWindowTextW(wt.HWND(hwnd), title, 256)
            user.GetClassNameW(wt.HWND(hwnd), kind, 128)
            windows.append({"class": kind.value, "title": title.value,
                            "hwnd": int(hwnd)})
        return True
    user.EnumWindows(collect, 0)
    return windows


def wait_stopped(pid, seconds):
    kernel = _kernel()
    handle = kernel.OpenProcess(0x100000, False, pid)
    if not handle:
        return not any(p["pid"] == pid and p["active"] for p in process_state())
    try:
        return kernel.WaitForSingleObject(handle, int(seconds*1000)) == 0
    finally:
        kernel.CloseHandle(handle)


def close_owned(pid, parent_pid):
    """Last resort after a timeout. Never attach to, or close, an existing user process."""
    kernel = _kernel()
    entry = next((p for p in process_state() if p["active"] and p["pid"] == pid), None)
    if not entry:
        return "exited"
    if entry["name"].lower() != "sldworks.exe" or entry["ppid"] != parent_pid:
        raise RuntimeError("Refused to close an unowned process")
    handle = kernel.OpenProcess(0x101001, False, pid)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        buf, size = ct.create_unicode_buffer(1024), wt.DWORD(1024)
        if not kernel.QueryFullProcessImageNameW(wt.HANDLE(handle), 0, buf, ct.byref(size)):
            raise ct.WinError(ct.get_last_error())
        if Path(buf.value).resolve() != Path(SW_EXE).resolve():
            raise RuntimeError("Process image mismatch on cleanup")
        for win in modal_windows(pid):
            ct.windll.user32.PostMessageW(wt.HWND(win["hwnd"]), 0x10, 0, 0)
        if kernel.WaitForSingleObject(handle, 4000) == 0:
            return "WM_CLOSE"
        if not kernel.TerminateProcess(wt.HANDLE(handle), 1):
            raise ct.WinError(ct.get_last_error())
        if kernel.WaitForSingleObject(handle, 10000) != 0:
            raise RuntimeError("Owned process did not terminate")
        return "terminated after timeout"
    finally:
        kernel.CloseHandle(handle)


def launch_private(log):
    if Path(sys.executable).resolve() != Path(SW_PYTHON).resolve():
        raise RuntimeError("Live CAD requires its dedicated E-drive interpreter")
    tmp = lock_temp()
    import pythoncom
    import win32com.client

    initial = check_idle()
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    process = subprocess.Popen([SW_EXE, "/r", "/b"], cwd=tmp, startupinfo=startup,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    log("launch", pid=process.pid, parent_pid=os.getpid(), executable=SW_EXE,
        interpreter=sys.executable, tmp=str(tmp), preexisting=initial)
    deadline = time.monotonic()+110
    failure = None
    try:
        while time.monotonic() < deadline and process.poll() is None:
            pythoncom.PumpWaitingMessages()
            rot = pythoncom.GetRunningObjectTable()
            context = pythoncom.CreateBindCtx(0)
            for moniker in rot.EnumRunning():
                try:
                    name = moniker.GetDisplayName(context, None)
                except pythoncom.com_error as exc:
                    failure = exc.hresult
                    continue
                if not re.fullmatch(rf"!?solidworks_pid_{process.pid}", name, re.I):
                    continue
                try:
                    raw = rot.GetObject(moniker).QueryInterface(pythoncom.IID_IDispatch)
                    app = win32com.client.Dispatch(raw)
                    pid = app._oleobj_.Invoke(166, 0, pythoncom.DISPATCH_METHOD, True)
                    docs = app._oleobj_.Invoke(272, 0, pythoncom.DISPATCH_METHOD, True)
                except pythoncom.com_error as exc:
                    failure = exc.hresult
                    continue
                if pid != process.pid or docs != 0:
                    raise RuntimeError(f"Expected an empty private instance, received PID={pid}, docs={docs}")
                return process, app
            time.sleep(.35)
        if process.poll() is not None:
            raise RuntimeError(f"Private startup exited with code {process.returncode}, ROT HRESULT={failure}")
        raise TimeoutError(f"Private PID={process.pid} missing from ROT, HRESULT={failure}, "
                           f"windows={modal_windows(process.pid)}")
    except BaseException:
        log("startup_cleanup", result=close_owned(process.pid, os.getpid()))
        raise
