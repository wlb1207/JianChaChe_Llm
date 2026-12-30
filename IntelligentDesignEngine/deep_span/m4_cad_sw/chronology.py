"""Serial evidence replay. Solver file times bracket work, they are not process start times."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from .bundle import digest, read
from .hierarchy import require
from .r2_worker import DOCS, IDS, VEHICLES, SCIENCE, SW_PYTHON, RUN_ID
from .schema import DEFAULT_EXPORTS_DIR, DEFAULT_TMP_DIR


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="milliseconds")


def stamp(path):
    return utc(path.stat().st_mtime)


def ordered(rows):
    rows.sort(key=lambda r:r["start_utc"])
    require(all(row["start_utc"]<=row["end_utc"] for row in rows), "negative time interval")
    for left,right in zip(rows,rows[1:]):
        require(left["end_utc"] <= right["start_utc"],
                f'overlap in native work {left["id"]} and {right["id"]}')
    return rows


def solver_history():
    rows = []
    # Preserve the initial 25 kN/mm trial separately. It is a real STEP
    # check but it never qualified as an ANSYS input for this revision.
    candidate=read(DOCS/"C02_guide_candidate_occt.json")
    candidate_step=Path(candidate["step"])
    trial=candidate_step.parent
    earlier=read(DOCS/"C02_50x40_comparison.json")
    selected=Path(earlier["occt"]["step"]).parent
    stock=read(trial/"parts.json")
    current=read(selected/"parts.json")
    require(trial!=selected and candidate["accepted"] is False and candidate["run_id"]==RUN_ID
            and stock["stock"]["rails"]["kn_mm"]==candidate["kn_mm"]==25.
            and current["stock"]["rails"]["kn_mm"]==15.
            and current["parts"]==stock["parts"]
            and read(trial/"occt.json")==candidate["occt"]
            and digest(candidate_step)==candidate["occt"]["step_sha256"]
            and digest(trial/"parts.json")==candidate["occt"]["parts_sha256"],
            "untraced C02 guide sensitivity")
    witness=[trial/(s+".json") for s in ("parts","walk","occt","contacts","access","cut","index")]
    rows.append(dict(id="custom_seat25",engine="OCCT",operation="rejected stiffness candidate",
                     start_utc=min(map(stamp,witness)),end_utc=max(map(stamp,witness)),
                     evidence={f.name:digest(f) for f in witness},path=str(trial),accepted=False))
    previous=read(DOCS/"M1_band_comparison.json")
    for key,entry in (("custom_web50x40",earlier),("fish_band",previous)):
        step=entry["occt"]
        folder=Path(step["step"]).parent
        witness=[folder/(s+".json") for s in ("parts","walk","occt","contacts","access","cut","index")]
        require(entry["accepted"] is False and entry["run_id"]==RUN_ID and
                step["occt"]==read(folder/"occt.json") and
                step["occt"]["step_sha256"]==digest(Path(step["step"])),"superseded STEP "+key)
        rows.append(dict(id=key,engine="OCCT",operation="superseded stock",
                         start_utc=min(map(stamp,witness)),end_utc=max(map(stamp,witness)),
                         evidence={f.name:digest(f) for f in witness},path=str(folder),accepted=False))
        for case,item in entry["studies"].items():
            root=Path(item["folder"])
            ticket=root/"archive.json"
            proof=read(ticket)
            require(root==Path(SCIENCE).parents[2]/"runs"/"r2_flagships"/root.name and
                    item["input_sha256"]==digest(root/"frame.inp")==read(root/"launch.json")["input_sha256"]
                    and proof==item["archive"] and proof["pending"]==0 and
                    all(f["readback"] for f in proof["files"]),"superseded study "+key)
            rows.append(dict(id=key,engine="ANSYS 18.0",operation=case,accepted=False,
                             start_utc=stamp(root/"frame.inp"),end_utc=stamp(ticket),
                             output_utc=stamp(root/"frame.out"),receipt_sha256=digest(ticket),
                             archive_files=len(proof["files"]),archive_bytes=sum(f["bytes"] for f in proof["files"]),
                             pending=proof["pending"],path=str(root),warnings=item["log"]["warning_count"]))
    folder=Path(previous["prototype"]["path"])
    witness=[folder/(s+".json") for s in ("parts","walk","occt","contacts","access","cut","index")]
    require(previous["prototype"]["occt"]==read(folder/"occt.json"),"previous M1 prototype")
    rows.append(dict(id="prototype_band",engine="OCCT",operation="superseded prototype",
                     start_utc=min(map(stamp,witness)),end_utc=max(map(stamp,witness)),
                     evidence={f.name:digest(f) for f in witness},path=str(folder),accepted=False))
    extra=read(DOCS/"additional_occt.json")["cases"]
    require(set(extra)=={"raw","f06","prototype","legacy"},"incomplete supplemental STEP cases")
    for key,item in extra.items():
        root=Path(item["path"])
        evidence=[root/(s+".json") for s in ("parts","walk","occt","contacts","access","cut","index")]
        rows.append(dict(id=key,engine="OCCT",operation="supplemental STEP",
                         start_utc=min(map(stamp,evidence)),end_utc=max(map(stamp,evidence)),
                         evidence={f.name:digest(f) for f in evidence},path=str(root)))
    for key in VEHICLES:
        proof = read(DOCS/(key+"_occt.json"))
        root = Path(proof["step"]).parent
        evidence = [root/(s+".json") for s in ("parts","walk","occt","contacts","access","cut","index")]
        rows.append(dict(id=key,engine="OCCT",operation="STEP and contacts",
                         start_utc=min(map(stamp,evidence)), end_utc=max(map(stamp,evidence)),
                         evidence={f.name:digest(f) for f in evidence},path=str(root)))
        for case in ("native","paired","integrated"):
            item = read(DOCS/(key+"_"+case+".json"))
            root = Path(item["folder"])
            launch = read(root/"launch.json")
            ticket = root/"archive.json"
            proof = read(ticket)
            require(proof==item["archive"] and proof["pending"]==0 and
                    all(f["readback"] for f in proof["files"]) and
                    launch["input_sha256"] == digest(root/"frame.inp") and launch["exit_code"]==0
                    and root == Path(SCIENCE).parents[2]/"runs"/"r2_flagships"/root.name,
                    "solver history "+case)
            rows.append(dict(id=key,engine="ANSYS 18.0",operation=case,
                             start_utc=stamp(root/"frame.inp"),end_utc=stamp(ticket),
                             output_utc=stamp(root/"frame.out"),receipt_sha256=digest(ticket),
                             archive_files=len(proof["files"]),archive_bytes=sum(f["bytes"] for f in proof["files"]),
                             pending=proof["pending"],path=str(root)))
    rejected=read(DOCS/"custom_seat_rejected.json")
    root=Path(rejected["folder"])
    ticket=root/"archive.json"
    receipt=read(ticket)
    require(rejected["accepted"] is False and rejected["run_id"]==RUN_ID and
            root==Path(SCIENCE).parents[2]/"runs"/"r2_flagships"/root.name and
            rejected["warning_count"]>0 and rejected["error_count"]==0 and
            read(root/"launch.json")["input_sha256"]==digest(root/"frame.inp") and
            receipt==rejected["archive"] and receipt["pending"]==0 and receipt["files"] and
            all(f["readback"] for f in receipt["files"]),"untraced seat conditioning trial")
    rows.append(dict(id="custom",engine="ANSYS 18.0",operation="single COMBIN14 per seat",
                     start_utc=stamp(root/"frame.inp"),end_utc=stamp(ticket),accepted=False,
                     output_utc=stamp(root/"frame.out"),receipt_sha256=digest(ticket),
                     archive_files=len(receipt["files"]),archive_bytes=sum(f["bytes"] for f in receipt["files"]),
                     pending=receipt["pending"],path=str(root),warnings=rejected["warning_count"]))
    ordered(rows)
    require(sum(r["engine"]=="OCCT" for r in rows)==len(extra)+len(VEHICLES)+4
            and sum(r["engine"]=="ANSYS 18.0" for r in rows)==7+len(earlier["studies"])+len(previous["studies"])
            and len({r["path"] for r in rows})==len(rows),"solver order")
    ends={r["id"]:r["end_utc"] for r in rows if r["engine"]=="OCCT"}
    require(all(ends[r["id"]]<=r["start_utc"] for r in rows if r["engine"]=="ANSYS 18.0"
                and r["operation"]!="single COMBIN14 per seat") and
            ends["custom_web50x40"]<=next(r["start_utc"] for r in rows
                                        if r["operation"]=="single COMBIN14 per seat"),"solve before STEP")
    for key in VEHICLES:
        item=read(DOCS/(key+"_tube_faces.json"))
        path=Path(item["raw"])
        require(item["run_id"]==RUN_ID and item["raw_sha256"]==digest(path) and
                utc(item["start"])>=ends[key] and utc(item["start"])<=stamp(path)<=utc(item["end"]),
                "untraced RHS interface readback")
        rows.append(dict(id=key,engine="OCCT",operation="all RHS face pairs",
                         start_utc=utc(item["start"]),end_utc=utc(item["end"]),
                         evidence={path.name:item["raw_sha256"]},path=str(path.parent)))
    ordered(rows)
    return rows


def cad_sessions(path, key, hashes):
    with path.open(encoding="utf8") as f:
        events = [json.loads(line) for line in f if line.strip()]
    boundaries = [i for i,r in enumerate(events) if r["event"]=="serial_gate"]+[len(events)]
    require(events and boundaries[0]==0,"missing initial worker gate")
    sessions = []
    for start,end in zip(boundaries,boundaries[1:]):
        batch = events[start:end]
        def event(kind):
            value, = [row for row in batch if row["event"]==kind]
            return value
        gate, launched, stopped = (event(k) for k in ("serial_gate","launch","stopped"))
        require(gate["wlb"] and gate["pending"]==0 and gate["decks"]==hashes
                and launched["parent_pid"]==gate["worker_pid"] and launched["pid"]==stopped["pid"]
                and Path(launched["tmp"])==Path(DEFAULT_TMP_DIR)
                and Path(launched["interpreter"])==Path(SW_PYTHON)
                and batch[-1]==stopped and not any(p["active"] for p in
                    gate["processes"]+launched["preexisting"]+stopped["after"]),
                "private CAD session provenance "+key)
        errors = [r["message"] for r in batch if r["event"]=="failure"]
        if not errors:
            connected = event("connected")
            require(connected["pid"]==launched["pid"] and connected["revision"]=="26.0.0",
                    "unidentified private CAD session")
        sessions.append(dict(id=key,engine="SolidWorks 2018",operation=gate["stage"],
                             start_utc=utc(gate["unix_time"]),end_utc=utc(stopped["unix_time"]),
                             pid=launched["pid"],parent_pid=gate["worker_pid"],pending=gate["pending"],
                             exited=True,completed=not errors,failures=errors))
    return sessions


def trace():
    rows = solver_history()
    native_count=len(rows)
    hashes = {key+"_"+tag:read(DOCS/(key+"_"+tag+".json"))["input_sha256"]
              for key in VEHICLES for tag in ("native","paired","integrated")}
    logs = {}
    required = {("smoke","build"), ("compound","build"), ("control","build"), ("fish","pilot")}
    required.update((k,stage) for k in VEHICLES for stage in ("build","views","step"))
    for key,name in IDS.items():
        path, = (Path(DEFAULT_EXPORTS_DIR)/RUN_ID).glob(name+"_????????????/events.jsonl")
        logs[key] = dict(path=str(path),sha256=digest(path))
        sessions = cad_sessions(path,key,hashes)
        if key in VEHICLES:
            observations=[]
            directory = path.parent/"diagnostics"
            for snapshot in sorted([*directory.glob("process_*.json"),
                                    *directory.glob("exit_observation_*.json")]):
                rec=read(snapshot)
                session,=[s for s in sessions if s["pid"]==rec["owned_pid"]
                          and s["parent_pid"]==rec["worker_pid"]]
                observed = rec.get("before",rec.get("state"))
                require(any(p["pid"]==session["pid"] and p["ppid"]==session["parent_pid"]
                            and p["active"] for p in observed) and not rec["engineering_release"],
                        "private worker identity")
                if "exit_signaled" in rec:
                    require(rec["exit_signaled"] and rec["begin"]<=rec["end"] and
                            not any(p["pid"]==session["pid"] and p["active"] for p in rec["after"]),
                            "private process exit not confirmed")
                observations.append(dict(path=str(snapshot),sha256=digest(snapshot),record=rec))
            logs[key]["process_observations"]=observations
            external=directory/"external_observations.json"
            if external.is_file():
                manual=read(external)
                mine,=[r for r in manual["instances"] if r["owned"]]
                require(any(s["pid"]==mine["pid"] and s["parent_pid"]==mine["parent"] and
                            s["start_utc"]<=manual["observed_utc"]<=s["end_utc"] for s in sessions)
                        and all(p["owned"]==(p["parent"]==manual["private_worker_pid"])
                                for p in manual["instances"]), "external observation context")
                logs[key]["external_observations"]=dict(path=str(external),sha256=digest(external),
                                                       record=manual)
            for stage in ("step","views"):
                receipt=read(path.parent/("session_"+stage+".json"))
                candidates=[s for s in sessions if s["operation"]==stage and s["completed"]]
                require(receipt["exited"] and candidates and receipt["stage"]==stage and
                        candidates[-1]["pid"]==receipt["session"]["pid"],"delivery session "+stage)
                for s in candidates:
                    s["delivered"]=(s is candidates[-1])
            rejected=[]
            superseded={s["pid"] for s in sessions if s["operation"]=="views"
                        and s.get("delivered") is False}
            for diagnostic in sorted((path.parent/"diagnostics").glob("rejected*views*.json")):
                rec=read(diagnostic)
                directory=diagnostic.with_suffix("")
                require(rec["accepted"] is False and not rec["engineering_release"]
                        and rec["pid"] in superseded and rec["run_id"]==RUN_ID
                        and Path(rec["folder"])==directory==directory.resolve(),
                        "ambiguous capture disposition")
                old=read(directory/"captures.json")
                names={Path(view["bmp"]).name for view in old.values()}
                require(len(old)==len(names)==10 and all(n.endswith(".bmp") for n in names)
                        and read(directory/"session_views.json")["session"]["pid"]==rec["pid"]
                        and set(rec["source_snapshots"])==names|{"captures.json","session_views.json"}
                        and all(digest(directory/n)==h for n,h in rec["source_snapshots"].items()),
                        "missing pre-correction native views")
                superseded.remove(rec["pid"])
                rejected.append(dict(path=str(diagnostic),sha256=digest(diagnostic),
                                     pid=rec["pid"],reason=rec["reason"],accepted=False))
            require(not superseded,"unaccounted native views")
            logs[key]["rejected_views"]=rejected
        rows.extend(sessions)
        required.difference_update((key,r["operation"]) for r in sessions if r["completed"])
    require(not required, "unfinished CAD evidence "+str(required))
    ordered(rows)
    require(all(row["engine"]=="SolidWorks 2018" for row in rows[native_count:]), "CAD before archive completion")
    successful = [(r["id"],r["operation"]) for r in rows[native_count:] if r["completed"]]
    require(successful.index(("smoke","build"))<successful.index(("fish","pilot"))
            <successful.index(("fish","build"))<successful.index(("custom","build")), "missing pilot")
    return dict(intervals=rows,logs=logs,archive_files=sum(r.get("archive_files",0) for r in rows),
                archive_bytes=sum(r.get("archive_bytes",0) for r in rows),engineering_release=False,
                solver_basis="File write times for STEP checks, solver input, solver output and archive receipt",
                cad_basis="Private worker serial gate through stopped event, including rejected attempts")
