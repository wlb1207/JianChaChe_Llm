"""Supervise a new offline desktop process. Only its own window receives WM_CLOSE."""
import argparse
from ctypes import WINFUNCTYPE, byref, create_unicode_buffer, windll
from ctypes import wintypes as wt
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
BUILD = ROOT / "LlmWpfPrototype/.build_out"
APP = BUILD / "bin/LlmWpfPrototype/Debug/net8.0-windows/LlmWpfPrototype.exe"
UI = windll.user32
ENUM = WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
UI.EnumWindows.argtypes = [ENUM, wt.LPARAM]
UI.GetWindowThreadProcessId.argtypes = [wt.HWND, wt.LPDWORD]
UI.IsWindowVisible.argtypes = [wt.HWND]
UI.IsHungAppWindow.argtypes = [wt.HWND]
UI.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, wt.INT]
UI.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, wt.INT]
UI.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def instances():
    out = subprocess.check_output(["tasklist.exe", "/FI", "IMAGENAME eq " + APP.name,
                                   "/FO", "CSV", "/NH"], creationflags=subprocess.CREATE_NO_WINDOW)
    return [int(pid) for pid in re.findall(rb'"LlmWpfPrototype\.exe","(\d+)"', out, flags=re.I)]


def windows(pid):
    seen = []

    @ENUM
    def visit(hwnd, _):
        owner = wt.DWORD()
        UI.GetWindowThreadProcessId(hwnd, byref(owner))
        if owner.value == pid and UI.IsWindowVisible(hwnd):
            cls, title = create_unicode_buffer(256), create_unicode_buffer(256)
            UI.GetClassNameW(hwnd, cls, len(cls))
            UI.GetWindowTextW(hwnd, title, len(title))
            seen.append((hwnd, cls.value, title.value, bool(UI.IsHungAppWindow(hwnd))))
        return True

    UI.EnumWindows(visit, 0)
    return seen


def main(app):
    if app.resolve().drive.upper() != "E:" or BUILD.resolve() != BUILD or not app.is_file():
        raise RuntimeError("expected the repository-local E: Debug build")
    prior = instances()
    if prior:
        raise RuntimeError("existing user windows are protected")
    work = BUILD / "audit" / ("smoke-" + uuid.uuid4().hex)
    temp = work / "temp"
    temp.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not re.search(
        "LLM|OPENAI|SECRET|CREDENTIAL|API_KEY|TOKEN|JC_|ANSYS_SCRATCH", k, re.I)}
    env.update(JC_LLM_MODE="Mock", JC_USER_DATA_ROOT=str(work), JC_DISABLE_WEB_FALLBACK="1",
               JC_RAG_ISOLATED_CAD="1", JC_CH5_ROOT=str(ROOT / "ThesisExperiments/Ch5_CrossSectionDesign"),
               JC_CUSTOM_MATERIALS_PATH=str(work / "materials.json"), TEMP=str(temp),
               TMP=str(temp), TMPDIR=str(temp), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    start_info = subprocess.STARTUPINFO()
    start_info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    start_info.wShowWindow = 4  # SW_SHOWNOACTIVATE
    at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    proc = subprocess.Popen([str(app)], cwd=app.parent, env=env, startupinfo=start_info,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shown = handle = None
    main_title, samples = "", 0
    dialogs, hung, absent = set(), False, False
    try:
        while proc.poll() is None and time.monotonic() - started < 60:
            active = windows(proc.pid)
            dialogs.update(hwnd for hwnd, cls, _, _ in active if cls == "#32770")
            for hwnd, cls, title, unresponsive in active:
                if cls.startswith("HwndWrapper") and "桥梁检查车" in title:
                    handle, main_title = hwnd, title
                    shown = shown or time.monotonic()
                    samples += 1
                    hung |= unresponsive
            if shown and not any(w[0] == handle for w in active):
                absent = True
            if dialogs or (shown and time.monotonic() - shown >= 5.0):
                break
            time.sleep(.08)
    finally:
        observed = time.monotonic()
        # Re-read ownership to avoid targeting reused HWNDs. No process termination.
        if proc.poll() is None:
            for hwnd, cls, _, _ in windows(proc.pid):
                if cls == "#32770" or hwnd == handle or (not handle and cls.startswith("HwndWrapper")):
                    UI.PostMessageW(hwnd, 0x0010, 0, 0)
        try:
            rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            rc = None
    remaining = instances()
    log = work / "logs/startup.log"
    contents = log.read_text("utf-8-sig") if log.exists() else ""
    failures = any(term in contents for term in ("未处理", "创建失败", "Exception"))
    ok = bool(shown and observed - shown >= 5.0 and not (absent or hung or dialogs or remaining or failures)
              and rc == 0 and "主窗口已显示" in contents and "engineering_release: false" in main_title)
    receipt = dict(status="PASS" if ok else "FAIL", engineering_release=False, started_utc=at,
                   exe=app.relative_to(ROOT).as_posix(), exe_sha256=sha(app), dll_sha256=sha(app.with_suffix(".dll")),
                   pid=proc.pid, offline=True, preexisting=prior, title=main_title, samples=samples,
                   startup_s=round(shown - started, 3) if shown else None,
                   visible_s=round(observed - shown, 3) if shown else 0, exception_dialogs=len(dialogs),
                   hung=hung, disappeared=absent, startup_log_sha256=sha(log) if log.exists() else None,
                   logged_display="主窗口已显示" in contents, logged_error=failures,
                   close="WM_CLOSE", exit_code=rc, remaining=remaining)
    data = json.dumps(receipt, ensure_ascii=False, indent=2)
    (work / "startup.json").write_text(data, encoding="utf-8")
    print(data)
    return 0 if ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="test the framework-dependent ReleaseWinX64 publish folder")
    selected = BUILD / "publish/LlmWpfPrototype/win-x64" / APP.name if parser.parse_args().published else APP
    raise SystemExit(main(selected))
