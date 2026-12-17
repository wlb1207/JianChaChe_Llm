"""Read-only archive lookup. List local receipts, verify one selected file on demand."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive_results as queue
import ntfs_archive as nt
from ntfs_archive import require

HISTORY = queue.STATE / "history"
OLD = Path(r"C:\Users\12556\Documents\ChatGPT\主代码修改\artifacts")
ORIGINS = {
    "runs": queue.RUNS,
    "research": queue.ARTIFACTS,
    "checks": queue.WORKSPACE / "research_checks",
    "ch4": queue.WORKSPACE / "archive_ch4_runs",
    "codex": Path(r"E:\Codex\Workspaces"),
    "scratch": Path(r"E:\Ansys_Run_Tmp"),
    "workbench": Path(r"E:\ansys分析"),
    "apdl_legacy": Path(r"E:\APDL_WorkingDirectory"),
    "fatigue_tables": Path(r"E:\APDL_WorkingDirectory"),
    "reader_temp": queue.ARTIFACTS.parent / "runtime/Temp",
}
GROUP = {"runs": "历史算例", "research": "研究算例", "checks": "专项复核", "ch4": "第四章",
         "codex": "旧工作区", "scratch": "旧暂存结果", "workbench": "Workbench",
         "apdl_legacy": "旧 APDL", "fatigue_tables": "疲劳文本", "reader_temp": "历史回读",
         "paired": "整车复算", "batch": "批量求解", "parametric": "参数化求解",
         "footprint": "局部载荷", "cad_case": "三维回读"}
SHA = re.compile("[a-f0-9]{64}")
DISPLAY_ROOT = Path(r"F:\ANSYS_Archive")


def digest(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def _entry(record, pending=False, batch=None):
    source = Path(record["source"])
    sha = record["sha256"]
    size, timestamp = record["bytes"], record["mtime_ns"]
    require(source.drive.upper() == "E:" and source.is_absolute() and source.name and
            not {"..", "初始模型"}.intersection(source.parts) and ":" not in str(source)[2:]
            and str(source) == record["source"] and not any(s.endswith((" ", ".")) for s in source.parts),
            "Invalid local receipt path")
    require(type(size) is int and size >= nt.MIN_BYTES and SHA.fullmatch(sha)
            and type(timestamp) is int and timestamp > 0, "Invalid receipt values")
    ext = source.suffix.lower()
    old = ""
    if batch:
        tag = record["group"]
        root = ORIGINS[tag]
        subpath = source.relative_to(root)
        require(subpath.name and (ext in nt.FORMATS if tag != "fatigue_tables" else ext == ".txt"
                                  and len(subpath.parts) == 1), "Wrong historical file type")
        relative = Path(batch) / tag / subpath
        require(record["relative"] == str(relative), "Historical target mismatch")
        if record.get("old"):
            require(tag == "research" and record["old"] == str(OLD / subpath), "Invalid legacy path")
            old = record["old"]
    else:
        tag = record["kind"]
        require(tag in queue.KINDS and ext in nt.FORMATS and queue.JOB.fullmatch(source.stem)
                and any(root in source.parents for root in queue.ROOTS), "Unknown solver record")
        relative = None if pending else queue._slot_path(record["slot"], ext).relative_to(nt.ARCHIVE)
    # A legacy APDL export used UTF-8 filename bytes interpreted as GBK.
    # A searchable display name must never change either filesystem path.
    caption = source.name
    if batch and tag == "fatigue_tables" and not caption.isascii():
        try:
            decoded = caption.encode("gbk").decode("utf-8")
            if decoded == "疲劳输出格式.txt":
                caption = decoded
        except UnicodeError:
            pass
    key = digest([str(source), sha, timestamp, record.get("slot"), batch])
    return dict(id=key, source=str(source), old=old, group=GROUP[tag], fileName=caption,
                target=str(DISPLAY_ROOT / relative) if relative else "", sha256=sha, bytes=size,
                time=datetime.datetime.fromtimestamp(timestamp // 10**9).isoformat(sep=" "),
                pending=pending)


def catalog():
    # Listing never follows result links or opens any WLB files. Receipts remain
    # available on E: when the USB disk has been removed.
    queue._init()
    items = []
    skipped = 0
    unfinished = 0
    if os.path.lexists(HISTORY):
        nt.real_directory(HISTORY)
        for file in sorted(HISTORY.glob("History-*.json")):
            try:
                data = queue._json(file)
                batch = file.stem
                rows = data["items"]
                require(re.fullmatch(r"History-\d{8}", batch) and data["batch"] == batch
                        and data["volume"] == nt.VOLUME and data["schema"] == 1 and
                        data["digest"] == digest(rows) and type(data["planned"]) is int and
                        len(rows) <= data["planned"], "Invalid import index")
                group = [_entry(r, batch=batch) for r in rows]
                require(len({r["source"].casefold() for r in group}) == len(group), "Duplicate history row")
                items.extend(group)
                unfinished += data["planned"] - len(group)
            except (OSError, ValueError, KeyError, TypeError, OverflowError, nt.UnsafeFile):
                skipped += 1
    # A successful postprocessor atomically renames pending receipts into completed.
    # Prefer the completed record if that happens during a refresh.
    by_name = {}
    for folder in (queue.PENDING, queue.DONE):
        for file in folder.glob("*.json"):
            try:
                record = queue._json(file)
                require(file.stem == queue._key(record), "Invalid result receipt")
                by_name[file.stem] = _entry(record, pending=folder == queue.PENDING)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, KeyError, TypeError, OverflowError, nt.UnsafeFile):
                skipped += 1
    items.extend(by_name.values())
    items.sort(key=lambda x: (x["pending"], x["time"], x["source"]), reverse=True)
    try:
        nt.check_drives()
        wlb = True
    except (OSError, nt.UnsafeFile):
        wlb = False
    return dict(items=items, wlb=wlb, skipped=skipped, unfinished=unfinished)


def verify(identifier):
    require(SHA.fullmatch(identifier), "Invalid record ID")
    view = catalog()
    matching = [r for r in view["items"] if r["id"] == identifier]
    require(len(matching) == 1, "Missing or ambiguous record")
    row = matching[0]
    source = Path(row["source"])
    nt.real_directory(source.parent)
    if row["pending"]:
        physical = source
    else:
        if not view["wlb"]:
            return dict(verified=False, reason="offline")
        nt.check_drives()
        physical = nt.ARCHIVE / Path(row["target"]).relative_to(DISPLAY_ROOT)
        nt.real_directory(physical.parent)
        nt.confirm_link(source, physical)
    metadata = nt.plain(physical)
    require(metadata.st_size == row["bytes"], "File size differs")
    with nt.locked_read(source) as stream:
        require(os.path.samestat(os.fstat(stream.fileno()), metadata), "Wrong volume or file")
        if row["old"]:
            require(os.path.samestat(Path(row["old"]).stat(), metadata), "C: alias differs")
        if nt.fingerprint(stream) != row["sha256"]:
            return dict(verified=False, reason="checksum")
    return dict(verified=True, alias=bool(row["old"]), pending=row["pending"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--verify", metavar="ID")
    args = parser.parse_args()
    try:
        reply = catalog() if args.list else verify(args.verify)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, nt.UnsafeFile) as exc:
        print(json.dumps({"verified": False, "reason": "unavailable", "error": type(exc).__name__}))
        sys.exit(2)
    print(json.dumps(reply, ensure_ascii=True, separators=(",", ":")))

