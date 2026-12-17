"""WLB postprocessor for completed bridge-car solves. No credential or network use."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import msvcrt
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path

if __name__ == "__main__":
    # -I -S disables the working directory, site packages and all PYTHON* overrides.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import ntfs_archive as nt
from ntfs_archive import require

WORKSPACE = Path(r"E:\ANSYS_APDL_Workspace")
STATE = WORKSPACE / "archive_state"
PENDING = STATE / "pending"
DONE = STATE / "completed"
RUNS = WORKSPACE / "runs"
ARTIFACTS = Path(r"E:\Codex\ChatGPT\main-code-20261215\artifacts")
ROOTS = (RUNS, WORKSPACE / "research_checks", ARTIFACTS, Path(r"E:\Ansys_Run_Tmp"))
REGISTRY = nt.ARCHIVE / "_control" / "Auto"
BLOBS = nt.ARCHIVE / "Auto"
KINDS = ("batch", "paired", "parametric", "footprint", "cad_case")
JOB = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,31}")
SLOT = re.compile(r"[0-9a-f]{32}")


def _json(path):
    require(nt.plain(path).st_size < 8 * 1024**2, "Unexpected metadata size")
    return json.loads(path.read_text("utf-8-sig"))


def _save(path, record, *, replace=False):
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temp.open("x", encoding="utf-8") as fp:
        json.dump(record, fp, indent=2, ensure_ascii=False, allow_nan=False)
        fp.flush()
        os.fsync(fp.fileno())
    try:
        if replace:
            nt.plain(path)
            temp.replace(path)
        else:
            temp.rename(path)  # Windows: fail if an existing name would be overwritten
    finally:
        temp.unlink(missing_ok=True)


def _init():
    nt.check_volume("E:\\", nt.SOURCE)
    for directory in (PENDING, DONE, STATE / "links"):
        nt.real_directory(directory, create=True)


def _check_case(folder, job, kind):
    require(JOB.fullmatch(job) and kind in KINDS, "Invalid solver job")
    require(any(root in folder.parents for root in ROOTS) and "初始模型" not in folder.parts,
            "Not a registered local solve directory")
    nt.real_directory(folder)
    require(not os.path.lexists(folder / (job + ".lock")), "Solver lock present")
    result_hash = None
    if kind == "paired":
        require(job == "checkfe" and folder.parent.name == "v3_recheck", "Wrong paired case")
        record = _json(folder / "checked.json")
        require(record["op"] == "solve" and record["token"] == folder.name and record["solves"] == 1
                and len(record["steps"]) == 12, "Missing paired verification")
        result_hash = record["rst"]
        log = "case.out"
    elif kind == "batch":
        require(job == "truss_case" and nt.plain(folder / "metrics.csv").st_size > 0,
                "Missing batch metrics")
        log = "solver.out"
    elif kind == "parametric":
        record = _json(folder / "apdl_audit.json")
        require(record["ok"] is True and record["ansys_errors"] == 0
                and nt.plain(folder / "metrics.csv").st_size > 0, "Missing APDL audit")
        log = job + ".out"
    elif kind == "footprint":
        require(job == "foot" and len(_json(folder / "footprint.json")["zones"]) == 3,
                "Incomplete footprint solve")
        log = "foot.out"
    else:
        require(job == "checkfe" and ARTIFACTS in folder.parents and
                nt.plain(folder / "results.json").st_size > 0 and nt.plain(folder / "solve.json").st_size > 0,
                "Incomplete CAD case")
        log = "case.out"
    path = folder / log
    nt.plain(path)
    completed = False
    with path.open(encoding="ascii", errors="ignore") as f:
        for line in f:
            completed |= "ANSYS RUN COMPLETED" in line
            require(not re.search(r"\*\*\*\s*(ERROR|FATAL)|NUMBER OF ERROR\s+MESSAGES ENCOUNTERED\s*=\s*[1-9]",
                                  line, re.I), "Unsuccessful solver log")
    require(completed, "Missing solver completion")
    return result_hash


def _key(record):
    data = [record[k] for k in ("source", "kind", "inode", "bytes", "mtime_ns", "sha256")]
    return hashlib.sha256(json.dumps(data).encode("ascii")).hexdigest()


def enqueue(folder, job, kind):
    """Persist immutable local fingerprints even if WLB is disconnected."""
    _init()
    expected = _check_case(folder, job, kind)
    pending = []
    for ext in nt.FORMATS:
        source = folder / (job + ext)
        if not os.path.lexists(source) or source.is_symlink():
            continue
        st = nt.plain(source)
        if st.st_size < nt.MIN_BYTES:
            continue
        with nt.locked_read(source) as f:
            nt._single_stream(source)
            nt.confirm_header(f, ext)
            digest = nt.fingerprint(f)
        if expected is not None and ext == ".rst":
            require(digest == expected, "Paired RST no longer matches receipt")
        rec = dict(source=str(source), kind=kind, inode=st.st_ino, bytes=st.st_size,
                   mtime_ns=st.st_mtime_ns, sha256=digest, created_ns=time.time_ns())
        item = PENDING / (_key(rec) + ".json")
        if not os.path.lexists(item):
            try:
                _save(item, rec)
            except FileExistsError:
                pass
        pending.append(item)
    return pending


def _slot_path(code, ext):
    require(SLOT.fullmatch(code) and ext in nt.FORMATS, "Invalid result identifier")
    return BLOBS / code[:2] / (code + ext)


def _reserve(link, ext):
    """A normal Windows user may move a pre-created link without UAC per solve."""
    if not os.path.lexists(link):
        code = uuid.uuid4().hex
        try:
            os.symlink(_slot_path(code, ext), link)
        except OSError as exc:
            if exc.winerror != 1314:
                raise
            stock = STATE / "links" / ext[1:]
            nt.real_directory(stock)
            for entry in stock.glob("*.link"):
                if not SLOT.fullmatch(entry.stem):
                    continue
                nt.confirm_link(entry, _slot_path(entry.stem, ext))
                entry.rename(link)
                break
            else:
                raise nt.UnsafeFile("No reserved links left for " + ext) from exc
    target = _slot_path(Path(os.readlink(link)).stem, ext)
    nt.confirm_link(link, target)
    return target


def _retire(item):
    rec = _json(item)
    require(item.name == _key(rec) + ".json", "Changed queue entry")
    source = Path(rec["source"])
    ext = source.suffix.lower()
    require(ext in nt.FORMATS and rec["bytes"] >= nt.MIN_BYTES, "Unsupported binary")
    expected = _check_case(source.parent, source.stem, rec["kind"])
    if expected is not None and ext == ".rst":
        require(rec["sha256"] == expected, "Receipt changed")
    nt.check_drives()
    identity = rec["inode"], rec["bytes"], rec["mtime_ns"]
    link = item.with_suffix(".link")
    if not rec.get("slot"):
        st = nt.plain(source)
        require((st.st_ino, st.st_size, st.st_mtime_ns) == identity, "Result changed while queued")
        target = _reserve(link, ext)
        rec["slot"] = target.stem
        _save(item, rec, replace=True)
    target = _slot_path(rec["slot"], ext)
    nt.real_directory(target.parent, create=True)
    metadata = REGISTRY / target.stem[:2] / (target.stem + ".json")
    nt.real_directory(metadata.parent, create=True)
    if not os.path.lexists(target):
        nt.confirm_link(link, target)
        st = nt.plain(source)
        require((st.st_ino, st.st_size, st.st_mtime_ns) == identity, "Queued source changed")
        require(shutil.disk_usage("F:\\").free > st.st_size + 1024**3, "Insufficient space on WLB")
        temp = target.with_suffix(ext + ".partial")
        if os.path.lexists(temp):
            # Never truncate an existing WLB file. Retain incomplete transfers
            # separately until the complete copy has been verified.
            nt.plain(temp)
            temp.rename(temp.with_name(temp.name + "." + uuid.uuid4().hex))
        with nt.locked_read(source) as f:
            nt.confirm_header(f, ext)
            require(nt.synced_copy(f, temp) == rec["sha256"], "Queued SHA-256 changed")
        os.utime(temp, ns=(st.st_mtime_ns, st.st_mtime_ns))
        nt.check_drives()
        temp.rename(target)
    require(nt.plain(target).st_size == rec["bytes"], "Inconsistent WLB file")

    def checkpoint():
        # A long USB copy can overlap another program starting the same job.
        require(not os.path.lexists(source.with_suffix(".lock")), "Solver lock reappeared")
        if not os.path.lexists(metadata):
            _save(metadata, rec)
        require(_json(metadata) == rec, "WLB receipt mismatch")

    if source.is_symlink() and not os.path.lexists(source.with_name(source.name + ".wlb-original")):
        # Prior successful publish, interrupted before the final queue rename.
        nt.confirm_link(source, target)
        require(nt._disk_hash(source, rec["bytes"]) == rec["sha256"], "Unexpected linked content")
        checkpoint()
    else:
        nt.publish(source, target, link, rec["sha256"], identity, before_switch=checkpoint)
    item.rename(DONE / item.name)


@contextlib.contextmanager
def _exclusive():
    path = STATE / "writer.lock"
    if os.path.lexists(path):
        nt.plain(path)
    with path.open("a+b") as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def process(items=None):
    """A normal solve retries one earlier result. Manual --retry drains the queue."""
    _init()
    count, errors, reason = 0, [], ""
    try:
        with _exclusive():
            previous = sorted(PENDING.glob("*.json"), key=lambda p: p.lstat().st_mtime_ns)
            if items is None:
                todo = previous
            else:
                older = [p for p in previous if p not in items]
                todo = list(items) + older[:1]
            if todo:
                nt.check_drives()
            for item in todo:
                if not os.path.lexists(item):
                    continue
                try:
                    _retire(item)
                    count += 1
                except (OSError, ValueError, KeyError, TypeError, nt.UnsafeFile) as exc:
                    errors.append(str(exc))
                    nt.check_drives()
                    if str(exc).startswith("No reserved links"):
                        reason = "reserve"
                    elif "Insufficient space" in str(exc) or getattr(exc, "winerror", None) == 112:
                        reason = "space"
                    # Rotate only the queue receipt. One locked result must not
                    # permanently block automatic retries of all other jobs.
                    with contextlib.suppress(OSError, nt.UnsafeFile):
                        nt.plain(item)
                        os.utime(item)  # nt.plain rejected links above (Windows Python 3.12).
    except (OSError, nt.UnsafeFile) as exc:
        errors.append(str(exc))
        try:
            nt.check_drives()
        except (OSError, nt.UnsafeFile):
            reason = "offline"
        else:
            reason = "busy" if isinstance(exc, OSError) else "review"
    return dict(archived=count, pending=len(list(PENDING.glob("*.json"))), errors=errors[:3],
                reason=reason or ("review" if errors else ""))


def submit(folder, job, kind):
    """Report this case separately. A submit can also retry one unrelated item."""
    items = enqueue(folder, job, kind)
    result = process(items)
    # A concurrent writer can move a receipt between these two reads.
    pending = completed = 0
    for item in items:
        queued = os.path.lexists(item)
        if os.path.lexists(DONE / item.name):
            completed += 1
        elif queued:
            pending += 1
    result.update(case_registered=len(items), case_pending=pending, case_archived=completed,
                  case_unconfirmed=len(items) - pending - completed)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--submit", nargs=3, metavar=("CASE", "JOB", "KIND"))
    modes.add_argument("--retry", action="store_true")
    modes.add_argument("--status", action="store_true")
    options = parser.parse_args()
    if options.submit:
        folder, job, kind = options.submit
        return submit(Path(folder), job, kind)
    if options.retry:
        return process()
    _init()
    try:
        nt.check_drives()
        connected = True
    except (OSError, nt.UnsafeFile):
        connected = False
    return dict(wlb=connected, runs=str(RUNS), archive=r"F:\ANSYS_Archive\Auto",
                minimum_mib=nt.MIN_BYTES // 1024**2, formats=list(nt.FORMATS),
                pending=len(list(PENDING.glob("*.json"))),
                completed=len(list(DONE.glob("*.json"))),
                reserve={ext: len(list((STATE / "links" / ext[1:]).glob("*.link"))) for ext in nt.FORMATS})


if __name__ == "__main__":
    try:
        reply = main()
    except Exception as exc:
        reply = dict(archived=0, errors=[str(exc)])
    print(json.dumps(reply, ensure_ascii=True))
    sys.exit(2 if reply.get("errors") else 0)
