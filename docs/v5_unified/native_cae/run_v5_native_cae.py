"""Reproduce the V5.1 selection offline and audit serial native v180 runs.

Run from the project root with the workspace Python, -B -X utf8.
Only explicit solve actions can launch MAPDL. Existing job folders are read-only
for the solver. All scientific results are for screening, engineering_release: false.
"""
from __future__ import annotations

import argparse
import collections
import copy
import csv
import gc
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
if not __debug__:
    raise RuntimeError("Run without -O")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
assert HERE == ROOT / "docs/v5_unified/native_cae" and ROOT == Path.cwd()
sys.path.insert(0, str(ROOT))
WORK = Path(r"E:\ANSYS_APDL_Workspace\runs\v5_native_cae")
TMP = WORK.parents[1] / "tmp"
SELECTION = HERE.parent / "stage3_native_selection_v51.json"
M4 = ROOT / "docs/v4_flagships/submodel_v4"
FACTORY = M4 / "v41_multi_fidelity_factory_checks.json"
V41 = M4 / "m4_submodel_evidence.json"
V42 = M4 / "tensile_splice/m1_tensile_splice_evidence.json"
SHELL = HERE / "m1_submodel_10of10"
BRIDGES = {"b12": "V5-B12", "n05": "V5-N05"}
STATIONS = ("P00759", "P00795", "P00777", "P00813", "P00975", "P01011", "P01047")
OLD = ("P01083", "P01101", "P01065")
NMODES = 120
for key in ("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_SCRATCH", "MPLCONFIGDIR", "XDG_CACHE_HOME"):
    os.environ[key] = str(TMP)
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "urllib.Request", "http.client.connect"):
        raise PermissionError("Network calls disabled for this campaign")


sys.addaudithook(offline)
import numpy as np
import psutil
from IntelligentDesignEngine.deep_span import ansys_compiler as ac
from IntelligentDesignEngine.deep_span.l4_delivery import factory_checks as fc
from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.m1_physics import native, signed_audit
from IntelligentDesignEngine.deep_span.m4_submodel import solver
from IntelligentDesignEngine.deep_span.v5_unified import negotiation as neg, cohort15 as co
from IntelligentDesignEngine.deep_span.m4_submodel.schema import _to_plain


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def safe(path):
    assert path.is_relative_to(WORK) or path.is_relative_to(HERE), path
    assert path.drive.upper() == "E:" and path.resolve() == path and not path.is_symlink() and not path.is_junction(), path
    return path


def write(path, payload):
    """New or byte-identical evidence only. No solver restarts on replay."""
    safe(path)
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    if path.is_relative_to(HERE):
        assert path.suffix in {".mac", ".err", ".json", ".csv", ".md", ".txt"} or path.name == "SHA256SUMS"
        assert not find_vendor_markers(raw.decode("utf-8-sig"))
        assert ROOT.name.encode("utf-8") not in raw
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        assert sha(path) == digest(raw), f"Different existing file {path.name}"
        return
    with path.open("xb") as f:
        f.write(raw)


def public_record(data):
    # Expose the executable filename and hash. Preserve the full installation
    # directory only in the original E-drive launch and OS trace files.
    if isinstance(data,dict):
        return {k:public_record(v) for k,v in data.items()}
    if isinstance(data,list):
        return [public_record(v) for v in data]
    if isinstance(data,str) and data.lower().endswith(".exe") and Path(data).parent==solver.EXE.parent:
        return Path(data).name
    return data


def dump(path, data):
    obj = _to_plain(data)
    if path.is_relative_to(HERE):
        obj = public_record(obj)
    write(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def table(path, rows):
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    write(path, text.getvalue().encode("utf-8-sig"))


def guard(own=None):
    psutil.process_iter.cache_clear()
    matches = []
    legacy = []
    worker = []
    for p in psutil.process_iter(["name"]):
        name = p.info["name"] or ""
        if re.fullmatch(r"(?:ansys|mapdl)\d*\.exe|ansys\d+_.*\.exe|sldworks\.exe|origin(?:pro)?\d*\.exe|occt.*\.exe", name, re.I):
            if p.pid == 20820 and name.lower() == "sldworks.exe" and p.create_time() < 1798704000:
                legacy.append(p.pid)
            else:
                matches.append((p.pid, name))
                if own and name.lower() == "ansys.exe":
                    try:
                        parents = [a.pid for a in p.parents()]
                        if own in parents and Path(p.exe()).parent == solver.EXE.parent:
                            worker.append(p.pid)
                    except psutil.NoSuchProcess:
                        continue
    # v180 starts an ANSYS180 launcher -> cmd -> one ANSYS.exe SMP worker.
    others = [(p, n) for p, n in matches if not (p == own and n.lower() == "ansys180.exe") and p not in worker]
    if len(worker) > 1:
        others.append((worker[1], "extra SMP worker"))
    mem = int(psutil.virtual_memory().available / 2**20)
    record = dict(utc=now(), available_mib=mem, observed=matches, existing_inactive_cad_pid=legacy,
                  worker_pids=worker, other_processes=others, engineering_release=False)
    if own is None:
        assert not others, ("native process busy", others)
    return record


def preflight():
    assert solver.TMP == TMP and Path(sys.executable) == solver.PYTHON
    assert safe(WORK).is_dir() and TMP.resolve() == TMP
    assert shutil.disk_usage(WORK).free > 8 * 2**30
    state = guard()
    return dict(guard=state, storage=solver.preflight(), engineering_release=False)


def launch(folder, job, raw, frame=False):
    """Block until process exit. Poll to retain an independent single-process trace."""
    assert re.fullmatch("[a-z0-9_]{1,28}", job) and safe(folder).parent == WORK
    assert not os.path.lexists(folder) and b"C:\\" not in raw.upper()
    assert sha(solver.EXE) == "309742f7c7b44f66d15c13bfd7ae3ff237924529f3d74ce226466d9fa44855dc"
    cmd = solver.command(folder, job)
    if frame:
        cmd[cmd.index("-m")+1] = "1200"
        cmd[cmd.index("-db")+1] = "256"
        cmd[cmd.index("-i")+1] = str(folder / "frame.inp")
    inp = Path(cmd[cmd.index("-i")+1])
    env = solver._environment()
    env["ANSYS_LOCK"] = "ON"
    assert all(Path(env[k]) == TMP for k in solver.SCRATCH_KEYS)
    assert cmd.count("-smp") == 1 and cmd[cmd.index("-np")+1] == "2"
    pre = preflight()
    with ac.fem._lock():
        solver.require_idle()
        ready = guard()
        assert ready["available_mib"] > (850 if frame else 1024), ready
        folder.mkdir(exist_ok=False)
        write(inp, raw)
        assert sha(inp) == digest(raw)
        dump(folder / "preflight.json", pre)
        started, t0 = now(), time.perf_counter()
        print("LAUNCH", folder.name, started, ready["available_mib"], "MiB free, SMP x2", flush=True)
        proc = subprocess.Popen(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        observations = []
        while proc.poll() is None:
            observations.append(guard(proc.pid))
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        done, elapsed = now(), time.perf_counter() - t0
        post = guard()
        solver.require_idle()
    receipt = dict(command=cmd, pid=proc.pid, exit_code=proc.returncode, started_utc=started, finished_utc=done,
                   wall_time_s=elapsed, workdir=str(folder), exe_sha256=sha(solver.EXE), input_sha256=sha(inp),
                   scratch={k:env[k] for k in solver.SCRATCH_KEYS}, post_exit=post,
                   samples=len(observations),
                   peak_processes=max(sum(name.lower()=="ansys180.exe" for _,name in o["observed"]) for o in observations),
                   peak_workers=max(len(o["worker_pids"]) for o in observations),
                   min_available_mib=min(o["available_mib"] for o in observations),
                   conflicts=[o for o in observations if o["other_processes"]], engineering_release=False)
    dump(folder / "launch.json", receipt)
    dump(folder / "process_samples.json", dict(samples=observations, engineering_release=False))
    print("EXIT", folder.name, proc.returncode, done, round(elapsed,1), "s", flush=True)
    assert proc.returncode == 0 and receipt["peak_processes"] == 1
    # verify_log calls process_tree before accepting a job. Keep raw sampling
    # anomalies in launch.json even when the final worker exited mid-poll.
    return verify_log(folder, job)


def process_tree(folder, info):
    samples = read(folder / "process_samples.json")["samples"]
    assert len(samples) == info["samples"] and info["post_exit"]["observed"] == []
    observed = {p for s in samples for p in map(tuple, s["observed"])}
    launchers = {p for p,n in observed if n.lower()=="ansys180.exe"}
    workers = {p for p,n in observed if n.lower()=="ansys.exe"}
    assert launchers == {info["pid"]} and len(workers) == 1 and len(observed) == 2, observed
    tree = None
    if "peak_workers" not in info:
        # The first trace counted launcher and its worker together. Keep it
        # intact and reconcile each PID against the live OS ancestry snapshot.
        assert folder == WORK / "b12"
        tree = read(folder / "ancestry.json")
        assert set(x["pid"] for x in tree["observations"]) == launchers | workers
        child = next(x for x in tree["observations"] if x["pid"] in workers)
        assert Path(child["executable"]).parent == solver.EXE.parent
        assert child["tree"][2]["pid"] == info["pid"] and child["tree"][1]["exe"].lower()=="cmd.exe"
        assert all({p for p,n in s["other_processes"]} <= workers for s in samples)
    else:
        assert info["peak_workers"] == info["peak_processes"] == 1
        flags=[s for s in samples if s["other_processes"]]
        assert flags==info["conflicts"]
        if flags:
            # Windows may drop the parent chain between enumeration and exe()
            # on the very last poll. Never accept a new or concurrent PID.
            worker,=workers
            assert len(samples)>3 and flags==[samples[-1]]
            assert samples[-1]["worker_pids"]==[] and samples[-1]["other_processes"]==[[worker,"ANSYS.exe"]]
            assert samples[-1]["observed"]==samples[-2]["observed"]
            assert all(s["worker_pids"]==[worker] for s in samples[-3:-1])
            delay=(datetime.fromisoformat(info["finished_utc"])-datetime.fromisoformat(samples[-1]["utc"])).total_seconds()
            assert 0<=delay<.25
            assert info["exit_code"]==0 and not info["post_exit"]["other_processes"]
    trace=dict(launchers=sorted(launchers), workers=sorted(workers), concurrent_solve_peak=1,
                samples=len(samples), trace_sha256=sha(folder / "process_samples.json"),
                initial_ancestry=tree, post_exit=info["post_exit"], engineering_release=False)
    if "peak_workers" in info and info["conflicts"]:
        trace["last_poll_worker_exit"]=dict(prior_confirmed_polls=sum(s["worker_pids"]==[worker] for s in samples),
                worker_pid=worker,seconds_to_exit=delay,raw_poll=samples[-1],extra_pid_observed=False,engineering_release=False)
    return trace


def verify_log(folder, job):
    guard()
    info = read(folder / "launch.json")
    assert info["exit_code"] == 0 and info["workdir"] == str(folder)
    assert info["exe_sha256"] == sha(solver.EXE)
    trace = process_tree(folder, info)
    info = {k:v for k,v in info.items() if k not in ("conflicts","peak_processes")}
    info["trace"] = trace
    assert not (folder / f"{job}.lock").exists()
    inp = Path(info["command"][info["command"].index("-i") + 1])
    assert inp.parent == folder and info["input_sha256"] == sha(inp)
    err, out = [folder / f"{job}.{ext}" for ext in ("err", "out")]
    txt = out.read_text("ascii", errors="replace")
    log = err.read_text("ascii", errors="replace")
    assert "ANSYS RUN COMPLETED" in txt and re.search(r"Release:\s+Release 18\.0\s+Build:\s+18\.0", txt)
    for key, value in (("processes",1), ("threads per process",2)):
        assert re.findall(rf"Number of {key} requested\s*:\s*(\d+)",txt) == [str(value)]
    for key in ("ERROR","WARNING"):
        num = re.findall(rf"NUMBER OF {key}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)",txt)
        assert len(num) == 1, (key, num)
        info[key.lower()+"_count"] = int(num[0])
    assert info["error_count"] == 0 and not re.search(r"\*{3}\s*(?:ERROR|FATAL)\s*\*{3}",txt+log,re.I)
    info.update(output_sha256=sha(out), err_sha256=sha(err), engineering_release=False)
    print("LOG", folder.name, "0 errors,", info["warning_count"], "warnings", flush=True)
    return info


def check_chain(src):
    head = read(ROOT / src["head_path"])
    path = ROOT / src["ledger_path"]
    prev = "0" * 64
    found = False
    for i, line in enumerate(path.read_bytes().splitlines()):
        row = json.loads(line)
        h = row.pop("sha256")
        assert h == neg.digest(row) and row["previous"] == prev and row["seq"] == i
        assert row["engineering_release"] is False
        if i == src["trial_record"]["seq"]:
            assert h == src["trial_record"]["sha256"] and row["case_id"] == src["case_id"]
            found = True
        prev = h
    assert found and head["lines"] == i+1 and head["sha256"] == prev == src["ledger_sha256"]
    assert sha(ROOT / src["results_path"]) == src["results_sha256"] and src["mock_llm"] is False
    return dict(ledger_file_sha256=sha(path), chain_head=prev, lines=i+1, selected_trial=src["trial_record"],
                results_sha256=src["results_sha256"], engineering_release=False)


def replay(key):
    assert sha(SELECTION) == "f9da304694f6f7b3fc18fd65a61cddd279984cedce16979858ebee32ad758208"
    book = read(SELECTION)
    assert book["version"] == "V5.1" and book["engineering_release"] is False
    x = next(c for c in book["candidates"] if c["case_id"] == BRIDGES[key])
    src = x["source"]
    lineage = check_chain(src)
    assert neg.digest({k:v for k,v in x.items() if k!="selection_sha256"}) == x["selection_sha256"]
    assert x["level3_graph"] == x["vehicle_spec"] and x["engineering_release"] is False
    spec = neg.restore_level3_graph(x["level3_graph"])
    assert neg.digest(asdict(spec)) == x["structural_graph_sha256"]
    ct = neg.adjudicate_normative_contract(x["norm"]["request"]).to_dict()
    assert ct["contract_sha256"] == x["norm"]["contract_sha256"] and ct["status"] == "PASS"
    if key == "b12":
        ca = next(case for case in co.cohort()[1] if case.spec.name == spec.name)
        assert list(ca.zones) == x["section_edge_zones"] and ca.envelope.envelope_sha256 == x["predicted_metrics"]["envelope_sha256"]
        gr,data = co.physics.compile_design(co._bound(ca, spec), ())
        assert spec == gr and [asdict(box) for box in ca.obstacles] == x["obstacles"]
        lineage.update(section_edge_zones=ca.zones, envelope_sha256=ca.envelope.envelope_sha256)
    else:
        hf = ROOT / src["handoff_path"]
        assert sha(hf) == src["handoff_file_sha256"]
        candidate = next(c for c in read(hf)["candidates"] if c["case_id"] == x["case_id"])
        assert candidate["candidate_sha256"] == src["handoff_candidate_sha256"]
        for k in ("vehicle_spec","structural_graph_sha256","analysis_input_sha256","physics_sha256","apdl_sha256","obstacles"):
            assert candidate[k] == x[k], k
        assert neg.verify_native_inputs(candidate)
        data = neg.prepare_graph(spec, ct)
        lineage.update(handoff_file_sha256=sha(hf), handoff_candidate_sha256=candidate["candidate_sha256"])
    assert data[4] == x["physics_sha256"] and neg._analysis_input_sha256(data) == x["analysis_input_sha256"]
    model = native.solver_graph(data[3])
    raw = native.deck(model, spec)
    locked = x["offline_preflight"]["apdl"]
    assert digest(raw) == x["apdl_sha256"] == locked["sha256"] and len(raw) == locked["bytes"]
    assert raw.count(b"\nSOLVE\n") == locked["solve_statements"]
    checks = {k:x[k] for k in ("case_id","selection_sha256","structural_graph_sha256","physics_sha256",
                                 "analysis_input_sha256","apdl_sha256","obstacles","rail_spec","engineering_release")}
    checks.update(selection_file_sha256=sha(SELECTION), contract_sha256=ct["contract_sha256"],
                  lineage=lineage, source_deck_bytes=len(raw), reproduced=True)
    print("REPLAY", x["case_id"], checks["structural_graph_sha256"], digest(raw), flush=True)
    return x, spec, data, model, raw, checks


def material_cards(raw):
    """Preserve the stock-vs-axis density scales. Override only steel Poisson's ratio."""
    cards = re.findall(rb"(?m)^MP,PRXY,(\d+),([^\n]+)$", raw)
    assert cards and all(float(v) == .28 for _,v in cards)
    assert all(float(v) == 206000. for v in re.findall(rb"(?m)^MP,EX,\d+,([^\n]+)$", raw))
    return re.sub(rb"(?m)^MP,PRXY,(\d+),[^\n]+$", rb"MP,PRXY,\1,0.30", raw)


def boundary_set(g):
    # Keep both ends of each kinematic link on the same side of the free-body cut.
    ids = set(g["supports"]) | set(native.anchors(g)) | set(native.seat_midpoints(g).values())
    pairs = [*g["rigid"], *((s["i"],s["j"]) for s in g["splices"])]
    while True:
        old = len(ids)
        for a,b in pairs:
            if a in ids or b in ids:
                ids.update((a,b))
        if len(ids) == old:
            return sorted(ids)


def frame_input(key):
    x, spec, data, g, original, checks = replay(key.split("_")[0])
    assert {e["grade"] for e in g["beams"]} == {"Q355B"}
    # The established N05 rail stiffness is 15 kN/mm. Two massless 2k
    # segments in series give exactly k at each seat, verified on every set.
    if g["spring"] == 7500 or key == "b12_series":
        g = dict(g, seat_segments=2)
    raw = material_cards(native.deck(g, spec))
    hist = native.states(g)
    n = len(hist)
    assert n == x["predicted_metrics"]["states"] == (216 if key.startswith("b12") else 132)
    # RST modal displacements only, no redundant element stresses at high modes.
    for count in (36,12):
        token = f"MODOPT,LANB,{count}\nMXPAND,{count},,,YES".encode()
        assert raw.count(token) == 1
        raw = raw.replace(token, f"MODOPT,LANB,{NMODES}\nMXPAND,{NMODES},,,NO".encode())
    ids = boundary_set(g)
    lines = ["*CFOPEN,fsum,txt",f"*DO,KAUD,1,{n}", "ALLSEL,ALL", "SET,KAUD,LAST","RSYS,0",
             "NSEL,NONE", *(f"NSEL,A,NODE,,{i}" for i in ids), "FSUM"]
    for p in ("FX","FY","FZ","MX","MY","MZ"):
        lines.append(f"*GET,A{p},FSUM,0,ITEM,{p}")
    lines.extend(["*VWRITE,KAUD,AFX,AFY,AFZ", "(4E25.16)", "*VWRITE,KAUD,AMX,AMY,AMZ", "(4E25.16)",
                  "ALLSEL,ALL", "*ENDDO", "*CFCLOS"])
    marker = b"*CFCLOS\nFINISH"
    assert raw.count(marker) == 1
    raw = raw.replace(marker, ("*CFCLOS\n"+"\n".join(lines)+"\nFINISH").encode())
    assert raw.count(b"ANTYPE,BUCKLE,NEW") == n and raw.count(b"ANTYPE,MODAL,NEW") == 2
    assert raw.count(b"PSTRES,ON") == n + 4
    signed = [dict(state=f"{d}/{tag}", force_sha256=signed_audit.force_digest(g["cases"][tag])) for d,tag in hist]
    load_check = signed_audit.deck_loads(g, raw, signed)
    checks.update(executed_sha256=digest(raw), executed_bytes=len(raw), load_check=load_check, fsum_nodes=ids,
                  original_steel_nu=.28, steel_nu=.30, E_mpa=206000., rho_t_mm3=7.85e-9,
                  steel_density_scales=sorted({round(float(e.get("mass_scale",1)),9) for e in g["beams"]}),
                  aluminum_6082_T6=asdict(spec.registry()["6082-T6"]), aluminum_beams=0,
                  grade_inventory=collections.Counter(e["grade"] for e in g["beams"]),
                  seat_segments=g.get("seat_segments",1), seat_n_mm=g["spring"], original_modes=[36,12],
                  modes=[NMODES,NMODES], modal_preload="RATED, PSTRES ON", beam_section="HREC",
                  nodes=len(g["nodes"]), beams=len(g["beams"]), joints=len(g["splices"]),
                  states=n, source_deck_equals_executed=False)
    return x, spec, data, g, original, raw, checks


def solve_frame(key):
    assert key in (*BRIDGES, "b12_series")
    if key == "b12_series":
        assert (WORK / "b12" / "accepted.json").is_file()
    if key == "n05":
        assert (WORK / "b12_series" / "accepted.json").is_file()
    folder = WORK / key
    x, spec, data, g, original, raw, checks = frame_input(key)
    assert not folder.exists()
    write(WORK / "inputs" / f"{key}_original.mac", original)
    dump(WORK / "inputs" / f"{key}_binding.json", checks)
    del data, original, spec, x, g
    gc.collect()
    info = launch(folder, "frame", raw, frame=True)
    dump(folder / "log_check.json", info)


def resultant(nodes, f):
    return np.r_[f[:,:3].sum(0), (np.cross(nodes,f[:,:3])+f[:,3:]).sum(0)]


def fsum_audit(g, hist, folder):
    raw = np.loadtxt(folder / "fsum.txt")
    assert raw.shape == (2*len(hist),4)
    assert np.array_equal(raw[:,0], np.repeat(np.arange(1,len(hist)+1),2))
    values = raw[:,1:].reshape((-1,6))
    incl = np.isin(np.arange(1,len(g["nodes"])+1),boundary_set(g))
    rows = []
    for i,(d,tag) in enumerate(hist):
        f = g["cases"][tag]
        all_loads = resultant(g["nodes"],f)
        # FSUM = minus the assembled internal nodal loads at the selected nodes.
        # Account for directly applied support forces as well as their moments.
        direct = resultant(g["nodes"][incl],f[incl])
        balance = all_loads-direct-values[i]
        error = np.linalg.norm(balance[:3])/np.linalg.norm(all_loads[:3])
        m_err = np.linalg.norm(balance[3:])/max(1.,np.linalg.norm(all_loads[3:]))
        rows.append(dict(case=f"{d}/{tag}", set=i+1, applied=all_loads, applied_at_selected=direct,
                         fsum=values[i], residual=balance, relative_force=error, relative_moment=m_err))
    high = max(rows,key=lambda r:max(r["relative_force"],r["relative_moment"]))
    print("FSUM", high, flush=True)
    assert all(r["relative_force"] < 1e-4 and r["relative_moment"] < 1e-4 for r in rows)
    return rows


def read_modes(folder, g, log):
    from ansys.mapdl import reader
    blocks = {a: re.split(r"PARTICIPATION FACTOR CALCULATION \*+\s+"+a+r"\s+DIRECTION",log)[1:] for a in "XYZ"}
    assert all(len(x)==2 for x in blocks.values())
    summary, all_rows = {}, []
    for i, (case, stem, original_count) in enumerate((("walking","modal",36),("braking","modalpre",12))):
        result = reader.read_binary(str(folder / (stem+".rst")))
        f = result.time_values
        assert len(f) == NMODES and np.all(f>0) and np.all(np.diff(f)>=0)
        supports = np.array(g["supports"][:1] if i==0 else g["supports"])-1
        max_locked = 0.
        for j in range(len(f)):
            field = ac._dof(result,j,len(g["nodes"]))
            assert np.isfinite(field).all()
            max_locked = max(max_locked, np.max(abs(field[supports,2])), np.max(abs(field[np.array(g["supports"])-1,0])))
        assert max_locked < 1e-8
        rows = [dict(boundary=case, mode=j+1, freq_hz=freq) for j,freq in enumerate(f)]
        mass, original, reach = {}, {}, {}
        for a in "XYZ":
            lines = blocks[a][i].splitlines()
            raw = [s.split() for s in lines[3:3+len(f)]]
            assert [int(x[0]) for x in raw] == list(range(1,len(f)+1))
            assert np.allclose([float(x[1]) for x in raw],f,rtol=2e-5)
            total = float(next(s for s in lines if s.strip().startswith("sum ")).split()[-1])
            acc = np.cumsum([float(x[-1]) for x in raw])
            assert abs(total - acc[-1]) < 1e-5 and 0 < total <= 1.001
            mass[a] = total
            original[a] = acc[original_count-1]
            reach[a] = int(np.argmax(acc>=.85)+1) if acc[-1]>=.85 else None
            for j,r in enumerate(raw):
                rows[j].update({a+"_factor":float(r[3]), a+"_effective_t":float(r[-3]),
                                a+"_fraction":float(r[-1]), a+"_cum_total_fraction":acc[j]})
        summary[case] = dict(f1_hz=f[0], last_hz=f[-1], count=len(f), mass_fraction=mass,
                             original_order=original_count, original_sum_in_expanded_solution=original,
                             first_order_at_85pct=reach, above_85pct=min(mass.values())>=.85,
                             max_restrained_displacement=max_locked, engineering_release=False)
        all_rows.extend(rows)
    print("modal mass", {k:v["mass_fraction"] for k,v in summary.items()}, flush=True)
    return summary, all_rows


def read_frame(folder, spec, g, log, checks):
    from ansys.mapdl import reader
    from IntelligentDesignEngine.deep_span.m1_physics.mother_and_norms import dual_norm
    hist = native.states(g)
    fsum = fsum_audit(g,hist,folder)
    modes, modal_rows = read_modes(folder,g,log)
    mass = float(np.loadtxt(folder / "mass.txt")) * 1000
    assert abs(mass / g["kg"]-1)<1e-5
    rst = reader.read_binary(str(folder / "static0.rst"))
    n, ne = len(g["nodes"]), len(g["beams"])
    assert np.array_equal(rst.time_values,np.arange(1,len(hist)+1))
    assert np.allclose(rst.mesh.nodes[:n],g["nodes"],rtol=0,atol=1e-6)
    assert np.array_equal(rst.mesh.material_type[rst.mesh.enum.argsort()][:ne],[e["mat"] for e in g["beams"]])
    assert dict(rst.mesh.ekey) == {1:188,2:21,3:14,4:14,5:14}
    fields = {h:ac._dof(rst,k,n) for k,h in enumerate(hist)}
    props = np.array([native.rhs_constants(b["section"]) for b in g["beams"]])
    scale = np.stack([1/props[:,0],props[:,10]/(2*props[:,1]),props[:,11]/(2*props[:,3])],axis=1)
    limits = np.array([e["limit"] for e in g["beams"]])
    anchors = native.anchors(g)
    seats = np.asarray(g["supports"])-1
    mids = native.seat_midpoints(g)
    remap = dict(zip(anchors,g["supports"]))
    rows = []
    for k,(d,tag) in enumerate(hist):
        case = f"{d}/{tag}"
        u = fields[d,tag]
        assert np.isfinite(u).all()
        for s in g["splices"]:
            assert np.max(abs(u[s["i"]-1,:4]-u[s["j"]-1,:4])) < 1e-7
        meta = g["info"][tag]
        rf, ids, dofs = rst.nodal_reaction_forces(k)
        expect = {(i,1) for i in g["supports"]} | {(i,2) for i in anchors}
        expect.update((i,3) for i in (g["supports"] if meta["boundary"]=="braking" else g["supports"][:1]))
        assert set(zip(ids,dofs)) == expect and len(rf) == len(expect)
        f = g["cases"][tag]
        reaction = np.zeros_like(f)
        for node,dof,val in zip(ids,dofs,rf):
            reaction[remap.get(node,node)-1,dof-1] += val
        residual = resultant(g["nodes"],f+reaction)
        assert abs(residual[:3]).max()<.1 and abs(residual[3:]).max()<50., residual
        support = reaction[seats,1]
        delta = d*np.repeat((-1.)**np.arange(len(g["rails"])),2)
        err = max(abs(support-g["spring"]*(delta-u[seats,1])))
        assert err < .01
        mid_err = 0.
        if mids:
            nodes,disp = rst.nodal_solution(k)
            lookup = dict(zip(nodes,disp[:,1]))
            um = np.array([lookup[mids[a]] for a in anchors])
            mid_err = max(abs(um-.5*(delta+u[seats,1])))
            assert mid_err < 1e-7
            assert np.max(abs(support-2*g["spring"]*np.stack([delta-um,um-u[seats,1]]))) < .01
        smisc = np.array([r[:40] for r in ac.fem._read_elements(rst,k,"EMS",ne)])
        assert smisc.shape == (ne,40)
        stresses = np.stack([(abs(smisc[:,i:i+3])*scale).sum(1) for i in (0,13)])
        corners = np.stack([np.maximum.reduce([abs(smisc[:,i]+smisc[:,i+a]+smisc[:,i+b])
                                                for a in (1,2) for b in (3,4)]) for i in (30,35)])
        assert np.isfinite(stresses).all() and np.isfinite(corners).all()
        end,el = np.unravel_index(stresses.argmax(),stresses.shape)
        element = g["beams"][el]
        node = element["ij"[end]]
        idx = 13*end
        peak = dict(element=int(el+1), member=element["part"], end="IJ"[end], kind=element["kind"],
                    node=int(node), xyz_mm=g["nodes"][node-1], section=element["section"],
                    N_My_Mz=smisc[el,idx:idx+3], components_mpa=abs(smisc[el,idx:idx+3])*scale[el],
                    stress_mpa=stresses[end,el], smisc_31_40_peak_mpa=corners.max(),
                    smisc_max_difference_mpa=np.max(abs(stresses-corners)), case=case)
        buck = reader.read_binary(str(folder/f"static{k+1}.rst"))
        roots = buck.time_values
        assert len(roots)==2 and 0<roots[0]<=roots[1] and np.isfinite(roots).all()
        eig = ac._dof(buck,0,n)
        assert np.isfinite(eig).all() and np.linalg.norm(eig[:,:3])>0
        ipeak = int(np.argmax(np.linalg.norm(eig[:,:3],axis=1)))
        work = (u*f).sum() + support@delta
        row = dict(case=case, set=k+1, boundary=meta["boundary"], settlement_mm=d, tare=meta["baseline"],
                   sene_nmm=work/2, residual=residual, fsum=fsum[k], spring_max_difference_n=err,
                   mid_max_difference_mm=mid_err, peak=peak, stress_mpa=stresses.max(),
                   peak_util=np.max(stresses/limits), lambda_cr=roots[0], roots=roots,
                   buckling_mode_peak_node=ipeak+1, buckling_mode_peak_xyz_mm=g["nodes"][ipeak],
                   seat_kn=support/1000, rail_kn=support.reshape((-1,2)).sum(1)/1000,
                   max_abs_uy_mm=max(abs(u[:,1])), engineering_release=False,
                   **dual_norm(g,fields,d,tag))
        if row["tare"]:
            dy = abs(u[:,1]-fields[d,row["tare"]][:,1])
            row.update(live_max_uy_mm=dy.max(), live_max_uy_node=int(np.argmax(dy)+1))
        rows.append(row)
    return rows, modes, modal_rows, mass


def archive_readback(records, folder):
    results = []
    for r in records:
        p = folder/r["file"]
        path = ac.prior.storage()._slot_path(r["slot"],p.suffix)
        assert r["readback"] and sha(p) == r["sha256"] == sha(path)
        results.append(dict(r, original_path=str(p), archive_path=str(path)))
    return results


def proof_text(folder, job):
    pattern = re.compile(r"Release:\s+Release 18\.0|Number of (?:processes|threads per process) requested|"
                         r"NUMBER OF (?:WARNING|ERROR)\s+MESSAGES ENCOUNTERED|ANSYS RUN COMPLETED|"
                         r"Elapsed Time \(sec\)|^\s*\*\*\* LOAD STEP\s+\d+\s+SUBSTEP\s+\d+\s+COMPLETED|"
                         r"^ *sum +[-+0-9.E]+ +[-+0-9.E]+ *$|PARTICIPATION FACTOR CALCULATION .+ [XYZ]\s+DIRECTION|"
                         r"^ *CONVERGENCE ACHIEVED AFTER", re.I)
    with (folder / (job+".out")).open("r",encoding="ascii",errors="replace") as fp:
        return "".join(s for s in fp if pattern.search(s))


def audit_frame(key):
    folder = safe(WORK / key)
    info = verify_log(folder,"frame")
    assert not (folder/"accepted.json").exists()
    x,spec,data,g,source,raw,checks = frame_input(key)
    assert sha(folder/"frame.inp")==digest(raw) and sha(WORK/"inputs"/f"{key}_original.mac")==digest(source)
    assert read(WORK/"inputs"/f"{key}_binding.json") == _to_plain(checks)
    del data, source, raw
    gc.collect()
    log = (folder/"frame.out").read_text("ascii",errors="replace")
    assert "CALCULATE PRESTRESS EFFECTS" in log and "INCLUDE PRESTRESS EFFECTS" in log
    assert "FREQUENCIES FROM BLOCK LANCZOS" in log
    assert not re.search(r"negative pivot|zero pivot|small equation solver pivot|unconstrained model|rigid body motion|"
                         r"solution has not converged|command is ignored|prestress effects.*ignored",log,re.I)
    warnings = re.findall(r"\*\*\*\s*WARNING\s*\*\*\*.*?\n\s*(.+)",log)
    assert len(warnings)==info["warning_count"]
    assert all("Coefficient ratio exceeds 1.0e8" in s for s in warnings), set(warnings)
    ranges = re.findall(r"Range of element maximum matrix coefficients in global coordinates\s+Maximum = (\S+) at element (\d+)\.\s+Minimum = (\S+) at element (\d+)\.",log)
    rows, modes, modal_rows, mass = read_frame(folder,spec,g,log,checks)
    del log
    gc.collect()
    maximum = dict(max_fsum_relative_force=max(r["fsum"]["relative_force"] for r in rows),
                   max_fsum_relative_moment=max(r["fsum"]["relative_moment"] for r in rows),
                   max_rf_residual_n=max(np.linalg.norm(r["residual"][:3]) for r in rows),
                   max_rf_residual_nmm=max(np.linalg.norm(r["residual"][3:]) for r in rows),
                   min_seat_kn=min(min(r["seat_kn"]) for r in rows), min_rail_kn=min(min(r["rail_kn"]) for r in rows),
                   max_spring_error_n=max(r["spring_max_difference_n"] for r in rows),
                   max_midpoint_error_mm=max(r["mid_max_difference_mm"] for r in rows),
                   max_stress_readback_difference_mpa=max(r["peak"]["smisc_max_difference_mpa"] for r in rows))
    print("BINARY", maximum, flush=True)
    files = {p.name:sha(p) for p in sorted(folder.iterdir()) if p.suffix.lower() in
             (".rst",".full",".emat",".esav",".r001",".mode",".inp",".err",".out",".txt") or p.name=="launch.json"}
    assert files["frame.rst"] == files[f"static{len(rows)}.rst"]
    report = dict(cases=rows, files_sha256=files, graph_sha256=ac.seal(g), log=info,
                  error_count=info["error_count"], warning_count=info["warning_count"],
                  warnings=sorted({s.strip() for s in warnings}), coefficient_ranges=sorted(set(ranges)),
                  binding=checks, limits=maximum, modes=modes, mass_kg=mass, engineering_release=False)
    table(folder/"modes.csv",modal_rows)
    if (folder/"audit.json").is_file():
        assert ac.seal(report)==ac.seal(read(folder/"audit.json"))
    # Use the project parametric validator for eligible /COPY stems too.
    # Isolate every archive subprocess in the same E-drive scratch directory.
    from types import SimpleNamespace
    archive = co.physics.fe._bound(ac.archive, prior=SimpleNamespace(storage=ac.prior.storage,
                       _archive_cli=solver.storage,_archive_record=ac.prior._archive_record))
    ticket = archive(folder, report, not (folder/"archive.json").exists())
    receipts = archive_readback(ticket["files"],folder)
    assert receipts and all(sha(folder/f)==h for f,h in files.items())
    post = preflight()
    print("WLB", len(receipts), post["storage"]["pending"],flush=True)
    dump(folder/"accepted.json",dict(case=key, archive=receipts, postflight=post, gates=maximum,
         audit_sha256=sha(folder/"audit.json"), archive_sha256=sha(folder/"archive.json"),
         error_count=info["error_count"], exit_code=info["exit_code"], engineering_release=False))



def reference_metrics(x, spec, data):
    """Recompute the archived evaluator. Use full signed Kg on the same mesh."""
    from IntelligentDesignEngine.deep_span.l4_benchmark import measurements as fe
    g = data[3]
    sealed = x["predicted_metrics"]
    basis = fe.mechanics.factor(spec,g)
    if basis["walking"][2][-1] <= 3.30:
        basis = fe._bound(fe.mechanics.factor, eigen=fe.screen.eigen)(spec, g)
    m, field, modal = fe.mechanics.analyze(spec, g, basis=basis, band_response=fe.screen.widened)
    lam, critical, kg = fe._consistent(spec, data, basis=basis, analysis=(m,field,modal), modes=1, screen_top=None)
    labels = fe.mechanics.states(g)
    assert labels == native.states(g) and len(labels) == len(kg["states"]) == sealed["states"] and not kg["screened"]
    roots = {row.label:row.lambda_cr for row in kg["states"]}
    ref = dict(stress_mpa=m["stress_mpa"], mass_kg=m["kg"], f1_walk_hz=m["hz"][0],
               live_arm_ratio=m["live_arm"], live_bay_ratio=m["live_bay"], lambda_cr=lam)
    assert all(math.isclose(v,sealed[k], rel_tol=1e-7,abs_tol=1e-8) for k,v in ref.items()), ref
    assert min(roots.values()) == lam and math.isclose(roots[sealed["kg_state"]],lam,rel_tol=1e-7)
    by_state = x.get("measurement_detail",sealed)["kg_by_state"]
    assert roots.keys()==by_state.keys()
    assert all(math.isclose(v,by_state[k],rel_tol=1e-7) for k,v in roots.items())
    rows = []
    for k,(d,tag) in enumerate(labels):
        name = f"{d}/{tag}"
        r = dict(case=name, stress_mpa=modal["nominal"][:,:,k].max(),lambda_cr=roots[name],
                 max_abs_uy_mm=max(abs(field[k,:,1])), total=fe.mechanics.NORM.limits(field[k,:,1],g,True))
        base = g["info"][tag]["baseline"]
        if base:
            dy = field[k,:,1]-field[labels.index((d,base)),:,1]
            r.update(live=fe.mechanics.NORM.limits(dy,g), live_max_uy_mm=max(abs(dy)))
        rows.append(r)
    print("RESEARCH",x["case_id"], ref, m["hotspot"], critical.label, flush=True)
    return dict(replay=ref, sealed={k:sealed[k] for k in ref}, kg_state=sealed["kg_state"],
                hotspot=m["hotspot"], controlling=m["governing"], cases=rows, engineering_release=False)


def comparison(a,b):
    assert a>0 and b>0 and math.isfinite(a+b)
    e = 100*(b-a)/a
    return dict(v5=a, native=b, signed_error_pct=e, abs_error_pct=abs(e))


def envelope(rows):
    peak = max(rows,key=lambda r:r["stress_mpa"])
    buck = min(rows,key=lambda r:r["lambda_cr"])
    result = dict(stress_mpa=peak["stress_mpa"], stress_case=peak["case"], lambda_cr=buck["lambda_cr"],
                  buckling_case=buck["case"], engineering_release=False)
    for label in ("live","total"):
        for z in ("arm","bay"):
            k = label+"_"+z
            eligible = [r for r in rows if label in r]
            govern = max(eligible,key=lambda r:r[label][z+"_ratio"])
            result.update({k+"_mm":govern[label][z+"_mm"], k+"_ratio":govern[label][z+"_ratio"],
                           k+"_case":govern["case"], k+"_length_mm":govern[label][z+"_length"]})
    for k in ("max_abs_uy_mm","live_max_uy_mm"):
        best = max(rows,key=lambda r:r.get(k,0))
        result[k] = best[k]
        result[k+"_case"] = best["case"]
    return result


def validated_frame(key):
    folder = WORK / key
    accepted = read(folder / "accepted.json")
    assert accepted["audit_sha256"] == sha(folder/"audit.json") and accepted["archive_sha256"] == sha(folder/"archive.json")
    assert accepted["error_count"] == accepted["exit_code"] == 0
    audit = read(folder/"audit.json")
    assert audit["log"] == verify_log(folder,"frame")
    return audit,accepted


def conditioning_check(direct,series):
    assert direct["binding"]["apdl_sha256"] == series["binding"]["apdl_sha256"]
    assert direct["binding"]["seat_segments"]==1 and series["binding"]["seat_segments"]==2
    rows = []
    for a,b in zip(direct["cases"],series["cases"],strict=True):
        assert a["case"]==b["case"]
        r = dict(case=a["case"],seat_kn=max(abs(np.subtract(a["seat_kn"],b["seat_kn"]))),
                 stress_mpa=abs(a["stress_mpa"]-b["stress_mpa"]),lambda_cr=abs(a["lambda_cr"]-b["lambda_cr"]),
                 abs_uy_mm=abs(a["max_abs_uy_mm"]-b["max_abs_uy_mm"]),
                 live_arm_mm=abs(a.get("live",{}).get("arm_mm",0)-b.get("live",{}).get("arm_mm",0)))
        rows.append(r)
    diffs = {k:max(r[k] for r in rows) for k in rows[0] if k!="case"}
    diffs.update({k+"_f1_hz":abs(direct["modes"][k]["f1_hz"]-series["modes"][k]["f1_hz"])
                  for k in ("walking","braking")})
    diffs.update(mass_kg=abs(direct["mass_kg"]-series["mass_kg"]))
    return dict(direct_warnings=direct["warning_count"], series_warnings=series["warning_count"],
                max_lambda_relative_change_pct=max(abs(b["lambda_cr"]/a["lambda_cr"]-1)*100
                    for a,b in zip(direct["cases"],series["cases"],strict=True)),
                max_absolute_differences=diffs, matched_cases=len(rows), direct=direct["coefficient_ranges"],
                series=series["coefficient_ranges"], engineering_release=False), rows


def frame_export(key, folder, report, ticket):
    # The exact, multi-MB command streams stay under WORK. Include the actual
    # applied model definition and audit commands, with an explicit excerpt flag.
    run = WORK / key
    for old,new in (("frame.err","frame.err"),("modes.csv","modal_mass.csv"),("fsum.txt","results_summary.txt")):
        write(folder / new,(run/old).read_bytes())
    write(folder/"solver_proof.txt",proof_text(run,"frame"))
    raw = (run/"frame.inp").read_bytes()
    assert digest(raw)==report["binding"]["executed_sha256"]
    model = raw[:raw.index(b"\n/SOLU\n")]
    commands = raw[raw.index(b"/POST1\n"):].split(b"FINISH\n",1)[0]
    write(folder/"model_and_fsum.mac",b"! Evidence excerpt; no solve or input execution. engineering_release: false\n"
          +model+b"\n! Static solution omitted. This post block requires the matching static0.rst.\n"
          +commands+b"FINISH\n")
    dump(folder/"binding.json",report["binding"])
    dump(folder/"solver_evidence.json",dict(launch=report["log"], checks=report["limits"], modes=report["modes"],
         warnings=report["warnings"], coefficients=report["coefficient_ranges"], archive=ticket,
         binaries_and_logs=report["files_sha256"], engineering_release=False))


def publish_frame(key):
    assert key in BRIDGES
    dest = HERE / ("v5_"+key)
    chosen = "b12_series" if key=="b12" else key
    report, ticket = validated_frame(chosen)
    x,spec,data,_,original,_ = replay(key)
    assert digest(original) == report["binding"]["apdl_sha256"]
    del original
    ref = reference_metrics(x,spec,data)
    v5 = envelope(ref["cases"])
    measured = envelope(report["cases"])
    metrics = {k:comparison(ref["sealed"].get(k,v5[k]),measured[k]) for k in
               ("stress_mpa","live_arm_mm","live_bay_mm","lambda_cr","live_arm_ratio","live_bay_ratio",
                "max_abs_uy_mm","live_max_uy_mm","total_arm_mm","total_bay_mm")}
    metrics.update(mass_kg=comparison(ref["sealed"]["mass_kg"],report["mass_kg"]),
                   f1_walk_hz=comparison(ref["sealed"]["f1_walk_hz"],report["modes"]["walking"]["f1_hz"]))
    print(x["case_id"],"native",measured, "comparison",metrics,flush=True)
    pairs, equilibrium = [], []
    for a,b in zip(ref["cases"],report["cases"],strict=True):
        assert a["case"]==b["case"]
        r = dict(case_id=x["case_id"], set=b["set"], load_state=a["case"], boundary=b["boundary"], baseline=b["tare"],
                 v5_stress_mpa=a["stress_mpa"], native_stress_mpa=b["stress_mpa"], member=b["peak"]["member"],
                 element=b["peak"]["element"], beam_end=b["peak"]["end"], v5_lambda_cr=a["lambda_cr"],
                 native_lambda_cr=b["lambda_cr"], lambda_mode2=b["roots"][1],
                 v5_max_abs_uy_mm=a["max_abs_uy_mm"], native_max_abs_uy_mm=b["max_abs_uy_mm"],
                 min_seat_kn=min(b["seat_kn"]),min_rail_kn=min(b["rail_kn"]))
        for zone in ("arm","bay"):
            for u,v in (("v5",a),("native",b)):
                r[f"{u}_live_{zone}_mm"] = v.get("live",{}).get(zone+"_mm")
                r[f"{u}_live_{zone}_ratio"] = v.get("live",{}).get(zone+"_ratio")
        r.update(fsum_rel_force=b["fsum"]["relative_force"],fsum_rel_moment=b["fsum"]["relative_moment"],
                 engineering_release=False)
        pairs.append(r)
        q = dict(set=b["set"],load_state=a["case"])
        for label in ("applied","applied_at_selected","fsum","residual","rst_residual"):
            arr = b["residual"] if label=="rst_residual" else b["fsum"][label]
            q.update({label+"_"+k:v for k,v in zip(("fx_n","fy_n","fz_n","mx_nmm","my_nmm","mz_nmm"),arr,strict=True)})
        q.update(fsum_rel_force=r["fsum_rel_force"],fsum_rel_moment=r["fsum_rel_moment"], engineering_release=False)
        equilibrium.append(q)
    peak = max(report["cases"],key=lambda r:r["stress_mpa"])["peak"]
    critical = min(report["cases"],key=lambda r:r["lambda_cr"])
    loc = {k:critical[k] for k in ("case","roots","buckling_mode_peak_node","buckling_mode_peak_xyz_mm")}
    sens = None
    if key=="b12":
        direct,ta = validated_frame("b12")
        sens,details = conditioning_check(direct,report)
        print("seat sensitivity",sens,flush=True)
        table(dest/"single_spring_check"/"differences.csv",details)
        frame_export("b12",dest/"single_spring_check",direct,ta)
    frame_export(chosen,dest,report,ticket)
    table(dest/"paired_cases.csv",pairs)
    table(dest/"equilibrium.csv",equilibrium)
    table(dest/"comparison.csv",[dict(case_id=x["case_id"],metric=k,**v,engineering_release=False) for k,v in metrics.items()])
    summary = dict(case_id=x["case_id"], arm=x["arm"], span_m=spec.bridge.span/1000, rails=len(spec.rails.positions),
                   binding=report["binding"], measured=measured, reference=v5, peak=peak, buckling=loc,
                   reference_metrics={k:v for k,v in ref.items() if k!="cases"}, modes=report["modes"],
                   comparison=metrics, matched_states=len(pairs), matched_live=sum(bool(r["baseline"]) for r in pairs),
                   equilibrium=report["limits"], conditioning=sens, log=report["log"],
                   primary_folder=str(WORK/chosen), engineering_release=False)
    dump(dest/"comparison.json",summary)



def sealed_m1():
    assert sha(FACTORY) == "3b3d4d75684d9670d43a2d259e3366d7bcee371937018e05bc6cf662a4ec21a3"
    assert sha(V41) == "22f4e3b8ab977c73222be2a6f04d520738c4a5f9c76069ebd282df11420ac3ac"
    assert sha(V42) == "826dc613a9e50a2df8863a2f813483e1276019c56b5e21cbbfff31b4603b0ee2"
    v41, detail, v42 = map(read, (FACTORY,V41,V42))
    assert all(r["engineering_release"] is False for r in (v41,detail,v42))
    assert v41["submodel_evidence_sha256"]==sha(V41)
    r = v41["vehicles"]["fish"]
    assert v42["design_id"]==r["design_id"]=="M1_L3_FISHBELLY_35_4M"
    assert set(r["before_summary"]["failed_stations"]) == set(OLD+STATIONS)
    assert tuple(v42["track_a"]["after_summary"]["failed_stations"]) == STATIONS
    assert set(v42["track_a"]["used_station_evidence"]) == set(OLD)
    assert v42["formulation"]==v41["formula"]
    assert r["submodel_prying_evidence"]["P01083"] == v42["track_a"]["used_station_evidence"]["P01083"]
    return r, detail, v42


def station_forces(frame, groups):
    """Native end records. Left J and right I are both oriented along +X."""
    g, hist, rst = frame.graph,frame.history,frame.native_result
    assert len(hist) == 216 and len(g["splices"]) == len(groups) == 20
    indices = sorted({e for s in g["splices"] for e in s["elements"]})
    stacks = []
    for k in range(len(hist)):
        records = ac.fem._read_elements(rst,k,"EMS",len(g["beams"]))
        stacks.append(np.stack([records[e][:19] for e in indices]))
    raw = np.stack(stacks)
    assert raw.shape==(216,40,19) and np.isfinite(raw).all()
    results = {}
    for joint in g["splices"]:
        station = joint["strips"][0]["plate"]
        if station not in OLD+STATIONS:
            continue
        pair = []
        for el,end in zip(joint["elements"],(1,0),strict=True):
            e = g["beams"][el]
            vec = g["nodes"][e["j"]-1]-g["nodes"][e["i"]-1]
            L = np.linalg.norm(vec)
            x = vec/L
            y = np.cross(e["z"],x)
            y /= np.linalg.norm(y)
            R = np.column_stack([x,y,np.cross(x,y)])
            assert x[0]>0 and abs(np.linalg.det(R)-1)<1e-7
            em = raw[:,indices.index(el)]
            row = em[:,13*end:13*end+6]
            # No transverse member loads between ends in the global deck.
            F = np.column_stack([row[:,0],(em[:,2]-em[:,15])/L,(em[:,14]-em[:,1])/L])@R.T
            M = row[:,[3,1,2]]@R.T
            for k,(delta,tag) in enumerate(hist):
                fx,fy,fz = F[k]
                mx,my,mz = M[k]
                signed = (fx/4 + abs(my)/320 + abs(mz)/240)/1000
                absolute = (abs(fx)/4 + abs(my)/320 + abs(mz)/240)/1000
                pair.append(dict(station_id=station, state=f"{delta}/{tag}",set=k+1, side="RL"[end],
                                 element=el+1, end="IJ"[end], member=e["part"], fx_kn=fx/1000,
                                 fy_kn=fy/1000,fz_kn=fz/1000,mx_knm=mx/1e6,my_knm=my/1e6,mz_knm=mz/1e6,
                                 signed_max_kn=signed, absolute_max_kn=absolute, engineering_release=False))
        results[station] = pair
    assert set(results)==set(STATIONS+OLD)
    return results


def station_loads(frame, groups, scan):
    # Use the physical side of the controlling axial and major moment
    # excursion, the same -0.4 mm offset and matching environment for both pairs.
    from IntelligentDesignEngine.deep_span.m4_submodel.transfer import check_pair
    items = {}
    for station in STATIONS+OLD:
        controls = groups[station]["controlling_cases"]
        proof = controls["axial"].split("/")[1]
        assert proof == controls["mz"].split("/")[1] and proof in ("105LC6LW-1S-1","105LC6RW+1S+1")
        work = proof[3:]
        g = frame.graph
        base = g["info"][work]["baseline"]
        h = frame.history
        iw,ip,ib = (h.index((-.4,t)) for t in (work,proof,base))
        check_pair(g,h[iw],h[ib])
        assert g["info"][proof]["baseline"] == base and g["info"][proof]["proof"]
        assert all(g["info"][proof][k]==g["info"][base][k] for k in ("wind_n","slope_rad","brake_g","drive_g","boundary"))
        assert np.isclose(g["info"][proof]["live_kn"], 1.05*g["info"][work]["live_kn"])
        rows = scan[station]
        working = [r for r in rows if (not g["info"][h[r["set"]-1][1]]["proof"] and
                   g["info"][h[r["set"]-1][1]]["live_kn"]>0 and
                   (h[r["set"]-1][0],g["info"][h[r["set"]-1][1]]["baseline"]) in h)]
        assert len(working)==2*90
        selected = {name:[r for r in rows if r["set"]==idx+1] for name,idx in
                    (("working",iw),("proof105",ip),("tare",ib))}
        assert all(len(v)==2 for v in selected.values())
        items[station] = dict(working=iw,proof105=ip,tare=ib,forces=selected,controls=controls,
            work_signed_max_kn=max(r["signed_max_kn"] for r in working),
            global_signed_max_kn=max(r["signed_max_kn"] for r in rows),
            global_absolute_max_kn=max(r["absolute_max_kn"] for r in rows), engineering_release=False)
    return items


def m1_case_name(station,scenario):
    assert station in STATIONS+OLD and scenario in ("working","proof105")
    return "v5_"+station.lower()+"_"+scenario


def m1_transfer(frame,joint,station,scenario,pick):
    """Verify the original global six-DOF fields, then transfer each matching pair."""
    from IntelligentDesignEngine.deep_span.m4_submodel import global_frames as frames
    from IntelligentDesignEngine.deep_span.m4_submodel.transfer import recover_transfer
    iw, ib = pick["working"],pick["tare"]
    current = replace(frame,peak_pair=(iw,ib))
    ts,origin,table_text = current.recover(joint)
    g = frame.graph
    if scenario == "proof105":
        idx = pick[scenario]
        info = g["info"][frame.history[idx][1]]
        label = "%s/%s"%frame.history[idx]
        field = frame.fields[idx]
        raw = ac._dof(frame.native_result,idx,len(g["nodes"]))
        tr,traces = recover_transfer(joint,g,field,label)
        native_cut,_ = recover_transfer(joint,g,raw,label)
        state = origin["states"][0]
        state.update(load_case_id=label,source_case_id=label,source_set=idx+1,
                     field_sha256=ac.seal(field),native_field_sha256=ac.seal(raw),transfer=tr.to_dict(),
                     end_fields=traces,archived_beam188_stations=[s.to_dict() for s in native_cut.stations],
                     max_abs_field_difference_mm=float(np.max(abs(field[:,:3]-raw[:,:3]))),
                     max_abs_field_difference_rad=float(np.max(abs(field[:,3:]-raw[:,3:]))),
                     conditions={k:info[k] for k in state["conditions"]})
        ts = (tr, ts[1])
        table_text = frames._field_table(g["nodes"],[field,raw,frame.fields[ib],ac._dof(frame.native_result,ib,len(g["nodes"]))])
    for s in origin["states"]:
        assert s["max_abs_field_difference_mm"]<frames.MAX_FRAME_DU_MM
        assert s["max_abs_field_difference_rad"]<frames.MAX_FRAME_DROT_RAD
    origin.update(case=scenario, station=station, proof_is_separate_static_check=scenario=="proof105",
                  station_working_case=origin.pop("working_governing_case"),
                  global_working_case="%s/%s"%frame.history[frame.peak_pair[0]],
                  station_pair=pick["forces"][scenario], matched_tare=pick["forces"]["tare"])
    assert origin["native_rst_verified"] and origin["states"][0]["source_set"]==pick[scenario]+1
    return ts,origin,table_text


def supplemental_cut_post():
    """Report raw FSUM alongside RF summed with x+u lever arms for NLGEOM."""
    from IntelligentDesignEngine.deep_span.m4_submodel import shell181_compiler as cp
    lines = ["*CFOPEN,cut_check,txt"]
    for step in (1,2,3):
        lines += [f"SET,{step},LAST","RSYS,0","ALLSEL,ALL"]
        for number,name in enumerate(("CM_CUT_ALL","CM_CUT_CHORD_L","CM_CUT_CHORD_R")):
            lines += [f"CMSEL,S,{name}","FSUM"]
            for comp in ("FX","FY","FZ","MX","MY","MZ"):
                lines.append(f"*GET,A{comp},FSUM,0,ITEM,{comp}")
            lines += list(cp._deformed_reactions(name))
            for xyz in ("AFX,AFY,AFZ","AMX,AMY,AMZ","R_X,R_Y,R_Z","R_MX,R_MY,R_MZ"):
                lines.extend([f"*VWRITE,{step},{number},{xyz}","(5E23.14)"])
            lines.append("ALLSEL,ALL")
    return "\n".join(lines+["*CFCLOS"])+"\n"


def shell_input(joint,ts,job):
    from IntelligentDesignEngine.deep_span.m4_submodel import shell181_compiler as cp
    # Compile in memory at the original compiler's permitted preview name.
    preview = solver.RUNS/"wave2_submodel_preview"/job
    raw = cp.compile_shell181_apdl(joint,ts[0],min_boundary_transfer=ts[1],jobname=job,workdir=preview)
    legacy = cp.lint_apdl_script(raw,jobname=job,require_cycle=True)
    assert legacy.passed, legacy
    assert raw.count("NLGEOM,OFF")==1 and raw.count("\nSOLVE\n")==3
    deck = material_cards(raw.encode("ascii")).decode("ascii")
    deck = deck.replace(str(preview),str(WORK/job)).replace("NLGEOM,OFF","NLGEOM,ON")
    # Tighter force and moment tolerances for deformed-geometry equilibrium.
    deck = deck.replace("CNVTOL,F,,0.005,", "CNVTOL,F,,0.0005,").replace("CNVTOL,M,,0.005,", "CNVTOL,M,,0.0005,")
    suffix = "FINISH\n/EXIT,NOSAVE\n"
    assert deck.endswith(suffix)
    deck = deck.removesuffix(suffix) + supplemental_cut_post() + suffix
    assert "NLGEOM,OFF" not in deck and "NLGEOM,ON\n" in deck and str(TMP) in deck
    assert deck.count("PSMESH,")==deck.count("SLOAD,")==4 and "ET,1,SHELL181" in deck
    assert "ET,3,CONTA174" in deck and "ET,2,TARGE170" in deck and "ET,5,PRETS179" in deck
    assert "MP,MU,90,0.30" in deck and "RMODIF,1,3,10" in deck and "RMODIF,1,4,0.001" in deck
    assert "NROPT,UNSYM" in deck and deck.count("\nFSUM\n")==15 and deck.count("MP,PRXY,1,0.30")==1
    assert deck.split("/SOLU\n")[0].split("TYPE,1\n/NOPR")[1] == raw.split("/SOLU\n")[0].split("TYPE,1\n/NOPR")[1]
    assert deck.split("\nTIME,1\n")[1].split("\nFINISH\n/POST1")[0] == raw.split("\nTIME,1\n")[1].split("\nFINISH\n/POST1")[0]
    check = dict(legacy_template_sha256=digest(raw.encode("ascii")),legacy_template_lint=legacy,
                 executed_sha256=digest(deck.encode("ascii")),engineering_release=False,
                 actual_check="Stage 3A explicit checks. Legacy lint applies only to the NLGEOM OFF template.",
                 geometry_and_load_steps_unchanged=True, steel_nu=.30, NLGEOM="ON",
                 friction=.30, fkn=10.,ftoln=.001, preload_n=joint.bolt_preload_n,
                 force_and_moment_tolerance=.0005, additional_post="FSUM and reaction at displaced coordinates, steps 1 through 3")
    return deck,check


def prepare_shell():
    from IntelligentDesignEngine.deep_span.m4_submodel import global_frames as frames
    from IntelligentDesignEngine.deep_span.m4_submodel.r2_readback import read_r2_ledger
    from IntelligentDesignEngine.deep_span.m4_submodel.shell_geometry import geometry_for
    assert os.environ.get("RUN_M1_REMAINING_7_STATIONS")=="YES"
    preflight()
    assert (WORK/"n05"/"accepted.json").exists()
    original,_,old = sealed_m1()
    groups = {s["station_id"]:s for s in original["before"]["bolt_group_gb50017"]["locations"]}
    spec,data,ref,archive,_ = frames.v4_inputs("fish")
    _,shop,items,g,ident = data
    frame = frames.prepare_flagship("fish",verify_native=True,bolt_preload_n=155000.,factory_governing=True)
    assert frame.archive["files_sha256"]["static0.rst"] == archive["files_sha256"]["static0.rst"]
    scan = station_forces(frame,groups)
    selections = station_loads(frame,groups,scan)
    print("M1 V4 global BEAM188 verified",ident,archive["files_sha256"]["static0.rst"],flush=True)
    src = WORK/"inputs"
    dump(src/"m1_selection.json",dict(global_rst_sha256=archive["files_sha256"]["static0.rst"],stations=selections,
            original_3_station_batch_sha256=sha(V42),engineering_release=False))
    table(src/"m1_scan.csv",[row for values in scan.values() for row in values])
    for station in STATIONS:
        joints = frames.extract_innovative_joints(spec,parts=shop["parts"],dfm=ref["dfm"],include_splice=True,
                                                 bolt_preload_n=155000.,splice_station_id=station)
        checks = read_r2_ledger(frames.V4,"fish",spec.name,shop,items,joints)
        local = replace(frame,joints=joints,cad_checks=checks)
        joint = joints[-1]
        assert joint.flange_thickness_mm==groups[station]["plate_thickness_mm"]
        assert joint.bolt_material=="Q355B" and len(joint.bolt_parts)==len(joint.ribs)==4
        part = next(p for p in shop["parts"] if p["id"]==station)
        for scenario in ("working","proof105"):
            job = m1_case_name(station,scenario)
            ts,origin,csv_source = m1_transfer(local,joint,station,scenario,selections[station])
            deck,lint = shell_input(joint,ts,job)
            folder = src/job
            write(folder/"deck.mac",deck)
            write(folder/"global_fields.csv",csv_source)
            record = dict(job=job,station=station,scenario=scenario,cap_level=part["cap_level"],joint=joint.to_dict(),
                          lint=lint,source=origin,engineering_release=False,solver_deck_sha256=sha(folder/"deck.mac"),
                          field_table_sha256=sha(folder/"global_fields.csv"),mesh_elements=geometry_for(joint).element_count)
            dump(folder/"inputs.json",record)
            print("PREPARED",job,record["cap_level"],record["mesh_elements"], [s["source_set"] for s in origin["states"]],flush=True)



def flange_regions(model):
    """Define the mask by fixed geometry before inspecting stresses.

    A shell labelled W is the physical flange under the washer patch. Retain
    it in the raw peak. Exclude a one-thickness neighbourhood of the washer
    perimeter and shared chord/rib nodes, plus half a thickness at free edges,
    for a separate far-field, centroid-based nominal stress indicator.
    """
    from scipy.spatial import cKDTree
    h,w,t = model.spec.branch_section_mm
    washer = model.spec.washer_outer_diameter_mm/2
    regions = {}
    for side in "LR":
        faces = ["FL_"+side,*["W_"+side+str(i) for i in range(1,5)]]
        elements = np.concatenate([model.face_elements(f) for f in faces])
        other = np.concatenate([model.face_elements(f) for f in model.faces if f not in faces])
        ns = model.connectivity[elements]
        joints = np.intersect1d(ns.ravel(),model.connectivity[other].ravel())
        assert len(joints)>0 and len(elements)==len(np.unique(elements))
        points = model.nodes[ns]
        centers = points.mean(1)
        contact_line = cKDTree(model.nodes[joints,1:])
        bolts = cKDTree(model.bolts)
        areas = np.linalg.norm(np.cross(points[:,2]-points[:,0],points[:,3]-points[:,1]),axis=1)*.5
        assert np.min(areas)>0 and abs(areas.sum()/(h*w-4*math.pi*11**2)-1)<.002

        def distances(yz):
            return np.stack([bolts.query(yz)[0]-washer, contact_line.query(yz)[0],
                             np.minimum(h/2-abs(yz[...,0]),w/2-abs(yz[...,1]))],axis=-1)
        dist = distances(centers[:,1:])
        valid = (dist[:,0]>=t) & (dist[:,1]>=t) & (dist[:,2]>=.5*t)
        assert np.sum(valid)>20
        regions[side] = dict(el=elements,points=points,centers=centers,areas=areas,dist=dist,valid=valid,
                             corner_dist=distances(points[:,:,1:]),t=t)
    return regions


def flange_at_step(result,number,model,regions):
    from IntelligentDesignEngine.deep_span.m4_submodel import rst_audit as ra
    report = []
    for face,stress in ra._tensors(result,number,model):
        for side,p in regions.items():
            idx = p["el"]
            _,corners = ra._invariants(stress[idx])
            # Average the four tensors in the same coordinate frame BEFORE computing VM.
            _,center = ra._invariants(np.mean(stress[idx],axis=1))
            raw,corner = np.unravel_index(corners.argmax(),corners.shape)
            valid = p["valid"]
            nominal = int(np.argmax(np.where(valid,center,-np.inf)))
            peak_dist = p["corner_dist"][raw,corner]
            zones = [label for d,lim,label in zip(peak_dist,[p["t"],p["t"],.5*p["t"]],
                     ["bore_or_washer_MPC","chord_or_rib_intersection","plate_edge"]) if d<lim]
            def location(el,point,dist):
                return dict(side=side, surface=face, element=int(idx[el]+1), local_xyz_mm=point,
                            washer_edge_mm=dist[0], joint_line_node_mm=dist[1], edge_mm=dist[2])
            report.append(dict(side=side, face=face, plate_elements=len(idx), nominal_elements=int(valid.sum()),
                       nominal_area_fraction=p["areas"][valid].sum()/p["areas"].sum(),
                       peak_mpa=corners[raw,corner], nominal_mpa=center[nominal],
                       nominal_p95_mpa=np.percentile(center[valid],95), nominal_area_mean_mpa=np.average(
                       center[valid],weights=p["areas"][valid]), centroid_max_all_mpa=center.max(),
                       peak_location=dict(location(raw,p["points"][raw,corner],peak_dist),corner=int(corner)+1,
                                          node=int(model.connectivity[idx[raw],corner]+1),near_features=zones),
                       nominal_location=location(nominal,p["centers"][nominal],p["dist"][nominal])))
    a,b = (max(report,key=lambda r:r[k]) for k in ("peak_mpa","nominal_mpa"))
    return dict(step=number+1, peak_mpa=a["peak_mpa"],nominal_mpa=b["nominal_mpa"],
                peak_location=a["peak_location"], nominal_location=b["nominal_location"],
                by_plate_and_surface=report, engineering_release=False)


def bolt_forces(result, model, clamps, group):
    """True section resultants of each head-side shank. Keep increments separate from gross tension."""
    from IntelligentDesignEngine.deep_span.m4_submodel import rst_audit as ra
    beams = [e for e,k in zip(result.mesh.elem,result.mesh.etype) if k==188]
    xyz = dict(zip(result.mesh.nnum,result.mesh.nodes))
    rows = []
    for y,z in model.bolts:
        halves = [e for e in beams if np.allclose(xyz[e[10]][1:],(y,z),atol=1e-6,rtol=0)]
        halves.sort(key=lambda e:xyz[e[10]][0])
        assert len(halves)==2 and xyz[halves[0][10]][0]<0
        rows.append([e[8] for e in halves])
    ids = np.array(rows).ravel()
    history = []
    for k in range(3):
        numbers, records, _ = result.element_solution_data(k,"EMS")
        values = np.array([records[i][:19] for i in ra._indices(numbers,ids)],dtype=np.float64).reshape(4,2,19)
        # BEAM188 SMISC 1,5,6 (I), 14,18,19 (J). Components are in the local beam frame.
        ends = values[:,:,[0,4,5,13,17,18]].reshape(4,4,3)
        assert np.max(abs(ends[:,0,0]-np.array(clamps[k]["axial_n"])))<.01
        history.append(ends/1000)
    assert group["connection_type"]=="friction" and group["friction_surfaces"]==1
    t_ref = .8*group["pretension_kn"]
    v_ref = .9*group["pretension_kn"]*group["slip_factor"]
    allbolts = []
    for k in (1,2):
        for i,name in enumerate(model.spec.bolt_parts):
            for j in range(4):
                f = history[k][i,j]
                d = f-history[0][i,j]
                t = max(0.,d[0])/t_ref
                v = np.linalg.norm(d[1:])/v_ref
                allbolts.append(dict(step=k+1, shank=name,element=rows[i][j//2],end="IJ"[j%2],
                    axial_kn=f[0],shear_kn=np.linalg.norm(f[1:]),transverse_components_kn=f[1:],
                    axial_increment_kn=d[0],shear_increment_kn=np.linalg.norm(d[1:]),
                    tension_util=t,shear_util=v,combined_util=t+v,engineering_release=False))
    at_load = [s for s in allbolts if s["step"]==2]
    return dict(tension_reference_kn=t_ref,shear_reference_kn=v_ref,
                max_loaded_axial_kn=max(s["axial_kn"] for s in at_load),
                max_loaded_shear_kn=max(s["shear_kn"] for s in at_load),
                max_tension_util=max(s["tension_util"] for s in at_load),
                max_shear_util=max(s["shear_util"] for s in at_load),
                combined_util=max(s["combined_util"] for s in at_load),
                governing=max(at_load,key=lambda s:s["combined_util"]),steps=allbolts,
                reference_screening_only=True,engineering_release=False)



def audit_shell_cut(result,number,model,field,parsed,extra):
    """Forces by FSUM and by RST RF. Moments at both original and displaced positions."""
    from IntelligentDesignEngine.deep_span.m4_submodel import rst_audit as ra
    fixed = ra._reactions(result,number,model,field)
    rf,ids,dofs = result.nodal_reaction_forces(number)
    reactions = np.full((len(model.nodes),6),np.nan)
    mask = ids<=len(model.nodes)
    reactions[ids[mask]-1,dofs[mask]-1] = rf[mask]
    names = ["CM_CUT_CHORD_L","CM_CUT_CHORD_R"]
    # The material point at the plate centre is sampled on both inward faces.
    center_nodes = []
    for side in "LR":
        ns = model.face_indices("FL_"+side)
        xy = model.nodes[ns,1:]
        center_nodes.append(ns[np.argmin(np.linalg.norm(xy,axis=1))])
    center = field[center_nodes,:3].mean(0)
    q = []
    about_center = {}
    for name in names:
        ns = model.cut_nodes[name]
        assert np.isfinite(reactions[ns]).all()
        current = model.nodes[ns]+field[ns,:3]
        r = resultant(current,reactions[ns])
        q.append(r)
        about_center[name] = dict(count=len(ns),force_n=r[:3],moment_nmm=r[3:]-np.cross(center,r[:3]))
    q = np.array(q)
    denom = np.array([np.max(abs(q[:,:3])),np.max(abs(q[:,3:]))])
    assert min(denom)>0
    total = q.sum(0)
    rf_force = float(np.max(abs(total[:3]))/denom[0])
    rf_moment = float(np.max(abs(total[3:]))/denom[1])
    out = dict(step=number+1, rst_original_about_origin=fixed, rst_deformed_about_origin=q,
               moved_plate_center_mm=center, center_nodes=[int(s)+1 for s in center_nodes],
               rst_deformed_about_center=about_center, net_deformed=total, rf_relative_force=rf_force,
               rf_relative_moment=rf_moment, engineering_release=False)
    if extra is not None:
        a = extra[number]
        # FSUM and postprocessed RF use the internal-force sign, opposite to RST.
        residual = a[0,:2].ravel()
        out.update(fsum_total=residual, fsum_cuts=a[1:,:2].reshape(2,6), apdl_negative_rf=a[:,2:].reshape(3,6))
        cut_f = np.max(abs(a[1:,0]))
        cut_m = np.max(abs(a[1:,1]))
        out.update(fsum_relative_force=np.max(abs(residual[:3]))/cut_f,
                   fsum_relative_moment=np.max(abs(residual[3:]))/cut_m,
                   fsum_vs_rf_force_max_n=np.max(abs(a[1:,0]+q[:,:3])),
                   fsum_vs_rf_undeformed_moment_max_nmm=np.max(abs(a[1:,1]+np.array([fixed[k]["moment_nmm"] for k in names]))),
                   fsum_vs_rf_deformed_moment_max_nmm=np.max(abs(a[1:,1]+q[:,3:])),
                   post_rf_vs_rst_abs_max=np.max(abs(a[1:,2:].reshape(2,6)+q)))
        assert np.allclose(a[1:,2:].reshape(2,6),-q,rtol=1e-8,atol=1e-4),out
        assert np.allclose(a[0,2:].ravel(),-total,rtol=1e-7,atol=1e-4),out
        assert np.allclose(a[1:,0],-q[:,:3],atol=.05,rtol=2e-5),out
        assert out["fsum_relative_force"]<1e-4 and rf_force<1e-4, out
        assert rf_moment<.01, out
        if number:
            step = parsed["steps"][number-1]
            assert np.allclose(residual,np.r_[step["fsum_total_f_n"],step["fsum_total_m_nmm"]],rtol=1e-6,atol=.0001)
    return out


def shell_result(path, record, group, historical=False):
    from ansys.mapdl import reader
    from IntelligentDesignEngine.deep_span.m4_submodel import rst_audit as ra, evidence, goodman_fatigue as gf
    from IntelligentDesignEngine.deep_span.m4_submodel.shell_geometry import geometry_for
    job = record["job"]
    joint = evidence.joint_from_dict(record["joint"])
    model = geometry_for(joint)
    parsed = gf.parse_results_summary((path/"results_summary.txt").read_text("ascii"),joint)
    ts = [evidence.transfer_from_dict(s["transfer"]) for s in record["source"]["states"]]
    result = reader.read_binary(str(path/f"{job}.rst"))
    assert len(result.time_values)==3 and np.allclose(result.time_values,[1,2,3],rtol=0,atol=1e-7)
    summary = ra.shell_inventory(result.mesh,model)
    summary.update(ra.bolt_inventory(result.mesh,model))
    clamps = [ra.clamp_readback(result,i,model) for i in range(3)]
    ra.compare_clamp(clamps,parsed)
    assert min(c["max_pressure_mpa"] for c in clamps)>0
    assert max(c["max_penetration_mm"] for c in clamps)<=.01
    assert min(min(c["axial_n"]) for c in clamps)>0
    pret = ra.pretension_controls(result)
    drift = float(np.max(abs(np.diff(pret["extensions_mm"],axis=0))))
    delta = np.abs(np.array(pret["locked_reactions_n"])-[c["axial_n"] for c in clamps[1:]])
    assert drift<1e-9 and np.max(delta)<.02*joint.bolt_preload_n, (drift, delta)
    pret.update(max_lock_drift_mm=drift,max_axial_difference_n=delta.max())
    if historical:
        assert summary["pretension_nodes"] == record["binary"]["pretension_nodes"]
        assert np.max(delta)<.01 and sha(path/f"{job}.rst")==record["binary"]["rst_sha256"]
    extra = None
    if not historical:
        raw = np.loadtxt(path/"cut_check.txt")
        assert raw.shape==(36,5) and np.isfinite(raw).all()
        assert np.array_equal(raw[:,0],np.repeat([1,2,3],12))
        assert np.array_equal(raw[:,1],np.tile(np.repeat([0,1,2],4),3))
        extra = raw[:,2:].reshape(3,3,4,3)
    errors,cut,readback,surfaces = [],[],[],[]
    regions = flange_regions(model)
    for k in range(3):
        field = ra.shell_field(result,k,model)
        cut.append(audit_shell_cut(result,k,model,field,parsed,extra))
        surfaces.append(flange_at_step(result,k,model,regions))
        if k==0:
            for indices in model.cut_nodes.values():
                assert np.max(abs(field[indices]))<1e-8
            continue
        entry = parsed["steps"][k-1]
        assert np.isclose(np.linalg.norm(field[:,:3],axis=1).max(),entry["max_usum_mm"],rtol=2e-6)
        for station,c in zip(ts[k-1].stations,model.cuts,strict=True):
            indices = model.cut_nodes[c.name]
            assert len(indices)==parsed["component_counts"][station.station_name]
            rotation = np.array([station.rotx_rad,station.roty_rad,station.rotz_rad])
            tr = np.array([station.ux_mm,station.uy_mm,station.uz_mm])
            expected = tr+np.cross(rotation,model.nodes[indices]-station.center_mm)
            errors.append((np.max(abs(field[indices,:3]-expected)),np.max(abs(field[indices,3:]-rotation))))
        vals = ra.read_set(result,k,model,field)
        # Global APDL shell peaks are node averaged, not flange corner peaks.
        gaps = {face:abs(vals["surface_peaks"][face]["seqv_mpa"]-entry["surface_peaks"][face]["seqv_mpa"])
                for face in ("BOT","TOP")}
        readback.append(dict(reactions=vals["reactions"],surface_peaks=vals["surface_peaks"],
                             node_averaged_peak_apdl_delta_mpa=gaps, engineering_release=False))
    du,dr = np.max(errors,axis=0)
    assert du<1e-5 and dr<1e-7, (du,dr)
    bolt = bolt_forces(result,model,clamps,group)
    binary = dict(summary,sets=3,max_cut_du_mm=du,max_cut_drot_rad=dr,rst_bytes=(path/f"{job}.rst").stat().st_size,
                  rst_sha256=sha(path/f"{job}.rst"),engineering_release=False)
    audit = dict(clamp=clamps,sets=readback,preload_reactions=cut[0]["rst_original_about_origin"],
                 rst_sha256=binary["rst_sha256"],engineering_release=False)
    return dict(binary=binary,independent=audit,pretension=pret,cuts=cut,flanges=surfaces,bolt=bolt,
                parsed=parsed,engineering_release=False)


def ratio_details(record, result, group):
    from IntelligentDesignEngine.deep_span.m4_submodel import v41_factory as v41
    clamps = result["independent"]["clamp"]
    first,peak,last = (np.array(c["axial_n"])/1000 for c in clamps)
    change = peak-first
    positive = max(0.,max(change))
    centers = record["joint"]["bolt_centers_mm"]
    d = {}
    for field in ("rst_original_about_origin","rst_deformed_about_center"):
        rigid,cuts = v41._rigid_plane(result["cuts"][1][field],result["cuts"][0][field],centers)
        ratio = positive/rigid
        d[field] = dict(cuts=cuts, nominal_rigid_plane_bolt_tension_kn=rigid,raw_ratio=ratio,prying_factor=max(1.,ratio),
                        signed_max_rigid_bolt_kn=max(max(c["signed_rigid_bolt_kn"]) for c in cuts.values()))
    primary = d["rst_original_about_origin"]
    # Keep V4.1's original reference coordinates for the intervention. A second
    # calculation quantifies sensitivity to the deformed-position convention.
    return dict(**primary, station_id=group["station_id"], formula=v41.FORMULA, by_reference=d, bolt_delta_kn=change,
                bolt_order=record["joint"]["bolt_parts"], step_1_preload_kn=first, step_2_bolt_axial_kn=peak,
                step_3_tare_kn=last, max_signed_increment_kn=max(change), measured_bolt_axial_delta_kn=positive,
                load_case=record["source"]["states"][0]["load_case_id"],
                matched_tare_case=record["source"]["states"][1]["load_case_id"],
                controls=group["controlling_cases"], minimum_factor_active=primary["raw_ratio"]<1,
                pure_prying_isolated=False,all_envelope_states_solved_locally=False, engineering_release=False)



def legacy_records():
    _,detail,v42 = sealed_m1()
    first = next(row for row in detail["runs"] if row["job"]=="w2_splice_f_working_peak")
    assert first["joint"]["design_id"] == v42["design_id"]
    yield "P01083","working",first,v42["prior_p01083"]["derivation"],sha(V41)
    for item in v42["local_runs"]:
        p = Path(item["verified_native_path"])
        assert sha(p) == item["verified_native_sha256"] == item["receipt"]["result_sha256"]
        yield item["station_id"],item["scenario"],read(p),item["derivation"],sha(p)


def legacy_audit():
    preflight()
    base,_,v42 = sealed_m1()
    groups = {s["station_id"]:s for s in base["before"]["bolt_group_gb50017"]["locations"]}
    for station,scenario,rec,old,evidence_sha in legacy_records():
        job = rec["job"]
        info = rec["launch"]
        assert info["exit_code"]==info["error_count"]==0
        path = Path(info["workdir"])
        assert sha(path/(job+".mac"))==info["input_sha256"] and sha(path/(job+".err"))==info["err_sha256"]
        assert sha(path/(job+".out"))==info["output_sha256"]
        assert sha(path/"results_summary.txt")==info["summary_sha256"]
        raw = (path/(job+".mac")).read_bytes()
        assert b"NLGEOM,OFF" in raw and b"MP,PRXY,1,0.28" in raw
        assert rec["source"]["native_rst_verified"] and rec["joint"]["bolt_material"]=="Q355B"
        result = shell_result(path, rec, groups[station], historical=True)
        actual = ratio_details(rec,result,groups[station])
        for k in ("nominal_rigid_plane_bolt_tension_kn","raw_ratio","prying_factor","measured_bolt_axial_delta_kn"):
            assert math.isclose(old[k],actual[k],rel_tol=1e-9,abs_tol=1e-9),(k,actual[k],old[k])
        dest = WORK/"legacy"/"double"/job
        print("REREAD",job,actual["raw_ratio"],result["bolt"]["combined_util"],
              result["flanges"][1]["nominal_mpa"],result["flanges"][1]["peak_mpa"],flush=True)
        result.pop("parsed")
        data = dict(job=job,station=station,scenario=scenario,source_batch="V4.1" if station=="P01083" else "V4.2",
                    engineering_release=False,external_evidence_sha256=evidence_sha,derivation=actual,
                    bolt_material=rec["joint"]["bolt_material"],plate_hwt_mm=rec["joint"]["branch_section_mm"],
                    group_type="tension" if old["signed_max_rigid_bolt_kn"]>0 else "compression",
                    origin_mm=rec["joint"]["joint_origin_global_mm"],launch=info, NLGEOM="OFF", nu=.28,
                    paired_global_states=rec["source"]["states"],results=result,
                    old_equilibrium=[dict(step=r["step"],fsum_force_ratio=r["force_residual_pct"]/100,
                       fsum_moment_ratio=r["moment_residual_pct"]/100) for r in rec["parsed"]["steps"]])
        assert max(d["fsum_force_ratio"] for d in data["old_equilibrium"])<1e-4
        dump(dest/"verified.json",data)
        target = SHELL/station.lower()/scenario/"evidence.json"
        dump(target,data)
        gc.collect()


def shell_log(folder,job,deck):
    info = verify_log(folder,job)
    txt = (folder/f"{job}.out").read_text("ascii",errors="replace")
    assert "LARGE DEFORMATION" in txt or "LARGE DEFLECTION" in txt
    assert not re.search(r"solution has not converged|command is ignored|ignored due to|unconstrained model", txt, re.I)
    assert deck.count(b"\nSOLVE\n")==3 and b"NLGEOM,ON" in deck
    done = re.findall(r"LOAD STEP\s+(\d+)\s+SUBSTEP\s+(\d+)\s+COMPLETED",txt,re.I)
    completed = {k:[int(s) for j,s in done if int(j)==k] for k in (1,2,3)}
    assert all(v and v==list(range(1,len(v)+1)) for v in completed.values()), completed
    assert len(done)==sum(map(len,completed.values()))
    info.update(completed_substeps={k:len(v) for k,v in completed.items()}, nonlinear_converged=True,
                summary_sha256=sha(folder/"results_summary.txt"),cuts_sha256=sha(folder/"cut_check.txt"))
    return info


def shell_run(job, solve=False):
    from IntelligentDesignEngine.deep_span.m4_submodel import evidence
    assert os.environ.get("RUN_M1_REMAINING_7_STATIONS")=="YES"
    preflight()
    assert (WORK/"n05"/"accepted.json").is_file()
    assert job in [m1_case_name(st,sc) for st in STATIONS for sc in ("working","proof105")]
    folder = safe(WORK/job)
    src = WORK/"inputs"/job
    rec = read(src/"inputs.json")
    j = evidence.joint_from_dict(rec["joint"])
    ts = tuple(evidence.transfer_from_dict(s["transfer"]) for s in rec["source"]["states"])
    deck,check = shell_input(j,ts,job)
    raw = deck.encode("ascii")
    assert rec["solver_deck_sha256"] == sha(src/"deck.mac") == digest(raw)
    assert rec["field_table_sha256"] == sha(src/"global_fields.csv")
    assert rec["source"]["native_rst_verified"] and rec["job"]==job
    if solve:
        assert not folder.exists()
        guard_previous()
        launch(folder, job, raw)
    assert sha(folder/f"{job}.mac")==digest(raw)
    info = shell_log(folder,job,raw)
    base,_,_ = sealed_m1()
    station = rec["station"]
    group = next(s for s in base["before"]["bolt_group_gb50017"]["locations"] if s["station_id"]==station)
    result = shell_result(folder,rec,group)
    deriv = ratio_details(rec,result,group)
    parsed = result.pop("parsed")
    print("NATIVE",job,"cut checks",[(r["fsum_relative_force"],r["fsum_relative_moment"],r["rf_relative_moment"]) for r in result["cuts"]],flush=True)
    print("NATIVE",job,"q",deriv["raw_ratio"],deriv["prying_factor"],"nominal,peak",
          result["flanges"][1]["nominal_mpa"],result["flanges"][1]["peak_mpa"],flush=True)
    assert max(r["force_residual_pct"] for r in parsed["steps"])<.01
    assert max(r["moment_residual_pct"] for r in parsed["steps"])<1
    record = dict(job=job,station=station,scenario=rec["scenario"],source_batch="V5-3A",
                  engineering_release=False,derivation=deriv,results=result,plate_hwt_mm=rec["joint"]["branch_section_mm"],
                  group_type="tension" if deriv["signed_max_rigid_bolt_kn"]>0 else "compression",
                  origin_mm=rec["joint"]["joint_origin_global_mm"],launch=info,NLGEOM="ON",nu=.30,
                  bolt_material=rec["joint"]["bolt_material"],source=rec["source"],
                  inputs_sha256=sha(src/"inputs.json"), field_table_sha256=rec["field_table_sha256"], deck_checks=check)
    dump(folder/"verified.json",record)
    receipt = dict(station_id=station,prying_factor=deriv["prying_factor"],submodel_id=job+"/"+station,
                   result_sha256=sha(folder/"verified.json"),max_bolt_tension_kn=max(deriv["step_2_bolt_axial_kn"]),
                   ansys_zero_error=True,shell181_contact_verified=True,engineering_release=False,
                   stiffened_flange_note="Four M20 shanks. Station-specific clamped response only. No independent slip or prying test.")
    assert fc._verified_prying_evidence(receipt)["station_id"]==station
    ticket = solver.archive(folder,job,info,parsed,result["binary"])
    receipts = archive_readback(ticket["files"],folder)
    assert receipts and any(r["file"]==job+".rst" for r in receipts)
    assert result["binary"]["rst_sha256"]==sha(folder/f"{job}.rst")
    post = preflight()
    accepted = dict(archive=receipts,receipt=receipt,postflight=post,archive_sha256=sha(folder/"archive.json"),
                    verified_sha256=sha(folder/"verified.json"),status="VERIFIED",job=job,
                    error_count=info["error_count"],exit_code=info["exit_code"],engineering_release=False)
    if not (folder/"accepted.json").exists():
        dump(folder/"accepted.json",accepted)
    else:
        previous = read(folder/"accepted.json")
        assert all(previous[k]==_to_plain(accepted[k]) for k in accepted if k!="postflight")
        accepted = previous
    dest = SHELL / station.lower() / rec["scenario"]
    for f in (job+".mac",job+".err","results_summary.txt"):
        write(dest/f,(folder/f).read_bytes())
    cut_table(folder,dest)
    write(dest/"solver_proof.txt",proof_text(folder,job))
    dump(dest/"evidence.json",record)
    dump(dest/"receipt.json",accepted)
    print("ACCEPTED",job,len(receipts),"archived, pending",post["storage"]["pending"],flush=True)
    gc.collect()


def cut_table(folder,dest):
    raw = np.loadtxt(folder/"cut_check.txt").reshape(3,3,4,5)
    rows = []
    for step,values in enumerate(raw,1):
        for name,xyz in zip(("all","left","right"),values,strict=True):
            for method,components in zip(("FSUM","negative_RF_x_plus_u"),xyz[:,2:].reshape(2,6),strict=True):
                fx,fy,fz,mx,my,mz = components
                rows.append(dict(step=step,region=name,method=method,fx_n=fx,fy_n=fy,fz_n=fz,
                                 mx_nmm=mx,my_nmm=my,mz_nmm=mz,engineering_release=False))
    table(dest/"cut_check.csv",rows)


def guard_previous():
    """No other run and no incomplete job from this campaign, even across CLI calls."""
    guard()
    for p in WORK.iterdir():
        if not p.is_dir() or p.name in ("inputs","legacy"):
            continue
        assert not list(p.glob("*.lock")),p
        if p.name in ("b12","b12_series","n05") or p.name.startswith("v5_p"):
            checked = read(p/"accepted.json")
            assert checked["exit_code"]==checked["error_count"]==0
            launch_record = read(p/"launch.json")
            assert launch_record["post_exit"]["observed"]==[] and launch_record["exit_code"]==0
            assert checked["postflight"]["storage"]["pending"]==0


def all_shells():
    guard_previous()
    for station in STATIONS:
        for scenario in ("working","proof105"):
            job = m1_case_name(station,scenario)
            if (WORK/job/"accepted.json").is_file():
                checked = read(WORK/job/"accepted.json")
                assert checked["verified_sha256"]==sha(WORK/job/"verified.json")
                assert (SHELL/station.lower()/scenario/"evidence.json").exists()
                continue
            shell_run(job,solve=not (WORK/job).exists())



def factory_replay():
    from IntelligentDesignEngine.deep_span.m4_submodel import v41_factory as v41
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import canonical_sha256
    preflight()
    source, base, prior = sealed_m1()
    info = read(FACTORY)
    assert info["receipt_sha256"]==canonical_sha256({k:v for k,v in info.items() if k!="receipt_sha256"})
    assert source["proof_inputs_sha256"]==canonical_sha256(source["proof_inputs"])
    original = next(r for r in base["runs"] if r["job"]=="w2_splice_f_working_peak")
    assert v41._derive(original,source["before"][v41.BOLT],sha(V41)) == (
        source["derivation"],source["submodel_prying_evidence"]["P01083"])
    inputs,contract,before,proof,frame = v41._inputs(v41.frames.v4_manifest(),"fish",recorded=source["proof_inputs"])
    assert before==source["before"] and contract["contract_sha256"]==source["norm_contract_sha256"]
    assert len(inputs["bolt_groups"])==20 and all(r["states"]==798 for r in before[v41.BOLT]["locations"])
    assert inputs["service_states_checked"]==216
    assert len(inputs["proof_reactions"])==582
    def evaluate(receipts):
        assert "default" not in receipts and all(k==r["station_id"] for k,r in receipts.items())
        data = dict(inputs,submodel_prying_evidence=receipts)
        checks = fc.run_factory_checks(data,contract)
        fc.validate_factory_checks(checks,contract)
        assert all(checks[k]==before[k] for k in fc.CHECKS if k!=v41.BOLT)
        for a,b in zip(before[v41.BOLT]["locations"],checks[v41.BOLT]["locations"],strict=True):
            if a["station_id"] not in receipts:
                assert a==b
            else:
                assert b["multi_fidelity_escalation"]["evidence_source"]=="station_id"
                assert b["multi_fidelity_escalation"]["evidence_used"] is True
                for k in ("axial_kn","shear_kn","max_bolt_tension_kn","max_bolt_shear_kn","states","bolt_spec",
                          "pretension_kn","plate_thickness_mm","bearing_util","slip_factor","controlling_cases"):
                    assert a[k]==b[k]
        return checks
    assert evaluate(source["submodel_prying_evidence"])==source["after"]
    assert evaluate(prior["track_a"]["used_station_evidence"])==prior["track_a"]["after"]
    print("Reproduced baseline, 1-station and 3-station factory checks across 798 states",flush=True)
    return evaluate, before, prior, contract


def load_stations():
    original,_,prior = sealed_m1()
    candidates = {s:[] for s in STATIONS+OLD}
    evidence = copy.deepcopy(prior["track_a"]["used_station_evidence"])
    detail = {}
    for station in candidates:
        cases = ("working",) if station=="P01083" else ("working","proof105")
        for scenario in cases:
            dest = SHELL/station.lower()/scenario
            file = dest/"evidence.json"
            row = read(file)
            assert row["station"]==station and row["scenario"]==scenario and row["engineering_release"] is False
            job = row["job"]
            if station in STATIONS:
                assert job==m1_case_name(station,scenario)
                p = WORK/job
                receipt = read(dest/"receipt.json")
                assert receipt==read(p/"accepted.json")
                assert receipt["verified_sha256"]==sha(p/"verified.json")==receipt["receipt"]["result_sha256"]
                assert public_record(read(p/"verified.json")) == row
                assert sha(dest/(job+".mac"))==row["launch"]["input_sha256"]==sha(p/(job+".mac"))
                assert row["launch"]["nonlinear_converged"] and row["NLGEOM"]=="ON" and row["nu"]==.30
                assert receipt["postflight"]["storage"]["pending"]==0
                assert all(v["readback"] for v in receipt["archive"])
                assert any(v["file"]==job+".rst" and v["sha256"]==row["results"]["binary"]["rst_sha256"]
                           for v in receipt["archive"])
                assert row["launch"]==public_record(_to_plain(shell_log(p,job,(p/(job+".mac")).read_bytes())))
            else:
                assert public_record(read(WORK/"legacy"/"double"/job/"verified.json"))==row
            assert row["launch"]["exit_code"]==row["launch"]["error_count"]==0
            assert row["results"]["binary"]["sets"]==3 and row["results"]["binary"]["bolt_groups"]==4
            candidates[station].append(row)
        winner = max(candidates[station],key=lambda r:(r["derivation"]["prying_factor"],r["derivation"]["raw_ratio"]))
        if station in STATIONS:
            evidence[station]=read(WORK/winner["job"]/"accepted.json")["receipt"]
        assert evidence[station]["submodel_id"].split("/")[0]==winner["job"]
        assert abs(evidence[station]["prying_factor"]-winner["derivation"]["prying_factor"])<1e-12
        detail[station]=winner
    assert set(evidence)==set(STATIONS+OLD)
    return candidates,detail,evidence


def assessment_rows(candidates,detail,after):
    groups = {r["station_id"]:r for r in after["bolt_group_gb50017"]["locations"]}
    selections = read(WORK/"inputs"/"m1_selection.json")["stations"]
    rows,loads,bolts = [],[],[]
    for station in sorted(candidates):
        g=groups[station]
        group=candidates[station]
        top=detail[station]
        d=top["derivation"]
        assert d["prying_factor"]==g["prying_factor"]
        f=lambda item: item["results"]["flanges"][1]
        n=max(group,key=lambda r:f(r)["nominal_mpa"])
        p=max(group,key=lambda r:f(r)["peak_mpa"])
        local=max(group,key=lambda r:r["results"]["bolt"]["combined_util"])
        def maximum(k):
            return max(r["results"]["bolt"][k] for r in group)
        signed=selections[station]["global_signed_max_kn"]
        classification = "tension" if signed>0 else "compression"
        assert g["passed"] == (g["governing_util"]<=1 and g["spacing_ok"] and g["bolt_spec_ok"] and g["connection_allowed"])
        assert math.isclose(g["friction_interaction_util"],g["prying_util"]+g["shear_util"],rel_tol=1e-12)
        # Classify by the full signed envelope. The local cut is displacement-driven.
        rows.append(dict(station_id=station,group_type=classification,simplified_util=g["simplified_governing_util"],
            shell181_prying_q=g["prying_factor"],shell181_bolt_util=g["governing_util"],
            flange_nominal_mpa=f(n)["nominal_mpa"],flange_peak_mpa=f(p)["peak_mpa"],
            status=g["status"],source_batch=top["source_batch"],raw_ratio=d["raw_ratio"],
            signed_global_max_kn=signed,local_rigid_group=top["group_type"],
            axial_increment_signed_max_kn=max(r["derivation"]["max_signed_increment_kn"] for r in group),
            local_loaded_axial_max_kn=maximum("max_loaded_axial_kn"),local_loaded_shear_max_kn=maximum("max_loaded_shear_kn"),
            local_tension_util=maximum("max_tension_util"),local_shear_util=maximum("max_shear_util"),
            local_combined_util=maximum("combined_util"),factory_tension_util=g["prying_util"],factory_shear_util=g["shear_util"],
            factory_max_bolt_tension_kn=g["max_bolt_tension_kn"],factory_max_bolt_shear_kn=g["max_bolt_shear_kn"],
            factory_bearing_util=g["bearing_util"],factory_states=g["states"],escalation_status=g["multi_fidelity_escalation"]["status"],
            q_source=top["job"],nominal_source=n["job"],peak_source=p["job"],local_combined_source=local["job"],
            plate_t_mm=g["plate_thickness_mm"],peak_element=f(p)["peak_location"]["element"],peak_node=f(p)["peak_location"]["node"],
            surface=f(p)["peak_location"]["surface"],plate_side=f(p)["peak_location"]["side"],
            near_feature="|".join(f(p)["peak_location"]["near_features"]),
            load_pairs=len(group),nu=top["nu"],nlgeom=top["NLGEOM"],engineering_release=False))
        for row in group:
            result,der = row["results"],row["derivation"]
            for entry in result["bolt"]["steps"]:
                bolts.append(dict(station_id=station,scenario=row["scenario"],**entry))
            for cut in result["cuts"]:
                k = cut["step"]-1
                fs = cut.get("fsum_relative_force")
                ms = cut.get("fsum_relative_moment")
                if row["NLGEOM"]=="OFF" and k>0:
                    fs = row["old_equilibrium"][k-1]["fsum_force_ratio"]
                    ms = row["old_equilibrium"][k-1]["fsum_moment_ratio"]
                surf = result["flanges"][k]
                clamp = result["independent"]["clamp"][k]
                xy = surf["peak_location"]["local_xyz_mm"]
                loads.append(dict(station_id=station,job=row["job"],scenario=row["scenario"],step=k+1,
                    state=["preload",der["load_case"],der["matched_tare_case"]][k],
                    axial_max_kn=max(clamp["axial_n"])/1000,pressure_mpa=clamp["max_pressure_mpa"],
                    penetration_mm=clamp["max_penetration_mm"],gap_mm=clamp["max_reported_gap_mm"],
                    slide_mm=clamp["max_reported_slide_mm"],nominal_mpa=surf["nominal_mpa"],peak_mpa=surf["peak_mpa"],
                    peak_elt=surf["peak_location"]["element"],peak_local_x_mm=xy[0],peak_local_y_mm=xy[1],peak_local_z_mm=xy[2],
                    fsum_rel_force=fs,fsum_rel_moment=ms,rf_deformed_rel_force=cut["rf_relative_force"],
                    rf_deformed_rel_moment=cut["rf_relative_moment"] if row["NLGEOM"]=="ON" else None,
                    NLGEOM=row["NLGEOM"],raw_ratio=der["raw_ratio"] if k==1 else None,
                    q=der["prying_factor"] if k==1 else None,exit_code=row["launch"]["exit_code"],
                    error_count=row["launch"]["error_count"],warning_count=row["launch"]["warning_count"],
                    engineering_release=False))
    return rows,loads,bolts


def build_factory():
    from IntelligentDesignEngine.deep_span.m4_submodel import v41_factory as v41
    guard_previous()
    evaluate, before, old, contract = factory_replay()
    candidates,detail,evidence = load_stations()
    after=evaluate(evidence)
    assert after["multi_fidelity_escalation_summary"]["pending_count"]==0
    assert after["multi_fidelity_escalation_summary"]["escalated_count"]==10
    assert after["multi_fidelity_escalation_summary"]["total_groups"]==20
    rows,loads,bolts=assessment_rows(candidates,detail,after)
    assert len(rows)==10 and len(loads)==57 and len(bolts)==19*32
    table(HERE/"m1_10of10_stations.csv",rows)
    table(SHELL/"step_responses.csv",loads)
    table(SHELL/"bolt_ends.csv",bolts)
    table(SHELL/"factory_groups.csv",[dict(station_id=r["station_id"],simplified_util=r["simplified_governing_util"],
          factor=r["prying_factor"],updated_util=r["governing_util"],status=r["status"],
          source=r["multi_fidelity_escalation"]["status"],engineering_release=False) for r in after[v41.BOLT]["locations"]])
    condition=read(WORK/"inputs"/"m1_selection.json")
    for st,r in condition["stations"].items():
        if st in STATIONS:
            assert np.isclose(max(v["absolute_max_kn"] for v in r["forces"]["proof105"]),r["global_absolute_max_kn"],rtol=1e-8)
    dump(SHELL/"selection.json",condition)
    write(SHELL/"beam188_end_forces.csv",(WORK/"inputs"/"m1_scan.csv").read_bytes())
    dump(SHELL/"station_receipts.json",dict(evidence=evidence,engineering_release=False))
    dump(SHELL/"factory_checks.json",after)
    assert read(SHELL/"factory_checks.json")==after
    fc.validate_factory_checks(read(SHELL/"factory_checks.json"),contract)
    ranges={}
    for k in ("simplified_util","shell181_bolt_util","raw_ratio","shell181_prying_q","flange_nominal_mpa",
              "flange_peak_mpa","factory_tension_util","factory_shear_util","local_tension_util","local_shear_util",
              "local_combined_util","local_loaded_axial_max_kn","local_loaded_shear_max_kn"):
        ranges[k]=[min(r[k] for r in rows),max(r[k] for r in rows)]
    values = [r["governing_util"] for r in after[v41.BOLT]["locations"]]
    ranges["all_20_factory_bolt_util"]=[min(values),max(values)]
    quality=quality_m1(candidates,condition,rows,after,loads)
    result=dict(schema="M1-STATION-FACTORY-3A-1", engineering_release=False,reference_screening_only=True,
                baseline=v41._verdict(before), prior_three=v41._verdict(old["track_a"]["after"]), final=v41._verdict(after),
                groups=20,stations=10, prior_stations=3, new_stations=7, old_runs=5, new_runs=14, states_per_group=798,
                station_results=rows,ranges=ranges, source_files_sha256={p.name:sha(p) for p in (FACTORY,V41,V42)},
                registered_inputs_sha256=old["track_a"]["proof_inputs_sha256"],contract_sha256=contract["contract_sha256"],
                factory_module_sha256=sha(fc.__file__),factory_checks_sha256=after["factory_checks_sha256"],
                proof_checks_unchanged=True, station_receipts_only=True, material_and_geometric_scope_mixed=True,quality=quality)
    dump(SHELL/"summary.json",result)
    print("FACTORY",result["final"],ranges,flush=True)




def storage_checks():
    """Run only the two offline regressions specified by the storage README."""
    guard_previous()
    preflight()
    folder = WORK/"checks"
    results = []
    for filename in ("archive_checks.py","storage_entry_checks.py"):
        test = ROOT/"Tests"/"PairedV3Checks"/filename
        dst = folder / (test.stem+".json")
        logs = folder / (test.stem+".txt")
        if not dst.exists():
            env = solver._environment()
            assert all(Path(env[k])==TMP for k in solver.SCRATCH_KEYS)
            r = subprocess.run([sys.executable,"-I","-B","-S","-X","utf8",str(test)],cwd=ROOT,env=env,
                               stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            output = r.stdout.decode("utf-8",errors="replace")
            matches = re.findall(r"^Ran (\d+) tests?",output,re.M)
            assert len(matches)==1
            failed = re.findall(r"^(?:FAIL|ERROR): (test_\w+)",output,re.M)
            assert (r.returncode==0)==(not failed and "\nOK" in output)
            write(logs,r.stdout)
            paths = []
            for s in re.findall(r"WindowsPath\('([^']+)'\)",output):
                p=Path(s)
                assert p.is_relative_to(ROOT) and p.is_file()
                paths.append(dict(path=p.relative_to(ROOT).as_posix(),sha256=sha(p)))
            dump(dst,dict(suite=filename,test_sha256=sha(test),log_sha256=sha(logs),exit_code=r.returncode,
                          tests=int(matches[0]),failures=failed,inventory_diff=paths,engineering_release=False))
        row=read(dst)
        assert row["test_sha256"]==sha(test) and row["log_sha256"]==sha(logs)
        assert all(sha(ROOT/p["path"])==p["sha256"] for p in row["inventory_diff"])
        results.append(row)
        print("OFFLINE",filename,row["tests"],row["failures"],row["inventory_diff"],flush=True)
    total=sum(x["tests"] for x in results)
    failed=sum(len(x["failures"]) for x in results)
    data=dict(suites=results,tests=total,failed=failed,passed=total-failed,all_passed=not failed,
              live_solver_invoked=False,engineering_release=False)
    dump(HERE/"offline_storage_checks.json",data)
    return data


def locked_check():
    """Compare each locked file against its pre-run size, timestamp and full SHA-256."""
    before = WORK/"locked_baseline.json"
    checksum = "a49a27bf5d68dba75ad9708531745aa2fb70d1a0bd28623aa798f08ec24e9792"
    assert sha(before)==checksum
    previous=read(before)
    def fingerprint(path):
        return [path.stat().st_size,path.stat().st_mtime_ns,sha(path)]
    def combined(d):
        return digest(json.dumps(d,sort_keys=True,ensure_ascii=False).encode("utf-8"))
    stats=[]
    for group,baseline in previous.items():
        if group=="desktop_docx":
            desk=Path.home()/"Desktop"
            actual={digest(f.name.encode()):fingerprint(f) for f in sorted(desk.glob("*.docx"))}
        else:
            root=ROOT/group
            assert root.is_dir() and root.is_relative_to(ROOT)
            actual={f.relative_to(root).as_posix():fingerprint(f) for f in sorted(root.rglob("*"))
                    if f.is_file() and not f.is_relative_to(HERE)}
        changed=[k for k in set(baseline)|set(actual) if baseline.get(k)!=actual.get(k)]
        # Do not copy private absolute paths or desktop filenames to the deliverable.
        label=group if group.isascii() else "original_models"
        print("PROTECTED",label,len(actual),"changed",len(changed),flush=True)
        stats.append(dict(scope=label,files_before=len(baseline),files_after=len(actual),
                          before_sha256=combined(baseline),after_sha256=combined(actual),changed=len(changed)))
        assert not changed,(label,len(changed))
    assert len(stats)==8 and sum(s["files_after"] for s in stats)==5643
    return dict(baseline_sha256=checksum,check="relative path, bytes, mtime_ns, SHA-256",
                excluded="docs/v5_unified/native_cae",files=sum(s["files_after"] for s in stats),changed=0,
                groups=stats,engineering_release=False)


def registered_jobs():
    return ["b12","b12_series","n05"]+[m1_case_name(st,sc) for st in STATIONS for sc in ("working","proof105")]


def process_ledger(recheck=True,strict=True):
    guard_previous()
    end = preflight()
    final=end["storage"]
    records=[]
    archive=[]
    seen=set()
    jobs=registered_jobs()
    folder_names={f.name for f in WORK.iterdir() if f.is_dir() and (f/"launch.json").exists()}
    if strict:
        assert set(jobs)==folder_names
    else:
        jobs=jobs[:len(folder_names)]
        assert set(jobs)==folder_names
    prior_time=None
    for i,key in enumerate(jobs):
        folder=safe(WORK/key)
        job="frame" if key in ("b12","b12_series","n05") else key
        pre=read(folder/"preflight.json")
        acc=read(folder/"accepted.json")
        post=acc["postflight"]
        assert pre["guard"]["observed"]==post["guard"]["observed"]==[]
        assert pre["storage"]["pending"]==post["storage"]["pending"]==0
        assert pre["storage"]["wlb"] and post["storage"]["wlb"]
        assert acc["archive_sha256"]==sha(folder/"archive.json")
        if job=="frame":
            audit,ticket=validated_frame(key)
            info=audit["log"]
            assert acc==ticket
            states=len(audit["cases"])
            assert states in (216,132)
            steps=0
            substeps=None
        else:
            info=shell_log(folder,job,(folder/(job+".mac")).read_bytes())
            assert _to_plain(info)==read(folder/"verified.json")["launch"]
            assert sha(folder/"verified.json")==acc["verified_sha256"]
            steps,states=3,0
            substeps=list(info["completed_substeps"].values())
        assert info["exit_code"]==acc["exit_code"]==info["error_count"]==acc["error_count"]==0
        cmd=info["command"]
        assert cmd.count("-smp")==cmd.count("-b")==1 and cmd[cmd.index("-np")+1]=="2"
        assert all(Path(p)==TMP for p in info["scratch"].values())
        start,finish=map(datetime.fromisoformat,(info["started_utc"],info["finished_utc"]))
        assert start<finish<=datetime.fromisoformat(post["guard"]["utc"])
        if prior_time:
            assert start > prior_time
        prior_time=datetime.fromisoformat(post["guard"]["utc"])
        tree=info["trace"]
        assert tree["concurrent_solve_peak"]==1 and len(tree["workers"])==len(tree["launchers"])==1
        assert tree["post_exit"]["observed"]==[]
        names={p.name for p in folder.iterdir() if p.is_file() and p.suffix in final["formats"]
               and p.stat().st_size>=final["minimum_mib"]*1024**2}
        assert {r["file"] for r in acc["archive"]}==names
        for r in acc["archive"]:
            f=folder/r["file"]
            target=ac.prior.storage()._slot_path(r["slot"],f.suffix)
            assert r["readback"] and f.is_symlink() and f.stat().st_size==r["bytes"]==target.stat().st_size
            assert str(target)==r["archive_path"] and str(f)==r["original_path"]
            assert r["ticket"] not in seen
            seen.add(r["ticket"])
            if recheck:
                assert sha(f)==sha(target)==r["sha256"]
            archive_row=dict(job=key,**r)
            assert archive_row.get("engineering_release",False) is False
            archive_row["engineering_release"]=False
            archive.append(archive_row)
        records.append(dict(sequence=i+1,job=key,launcher_pid=info["pid"],worker_pid=tree["workers"][0],
            actual_processes=1,threads=2,start_utc=info["started_utc"],finish_utc=info["finished_utc"],
            checked_utc=post["guard"]["utc"],seconds=info["wall_time_s"],min_available_mib=info["min_available_mib"],
            trace_samples=tree["samples"],trace_sha256=tree["trace_sha256"],input_sha256=info["input_sha256"],
            out_sha256=info["output_sha256"],err_sha256=info["err_sha256"],post_exit_processes=0,
            exit_code=info["exit_code"],error_count=info["error_count"],warning_count=info["warning_count"],
            full_vehicle_states=states,nonlinear_steps=steps,substeps=substeps,archives=len(acc["archive"]),
            archive_sha256=acc["archive_sha256"],pending=post["storage"]["pending"],engineering_release=False))
    status=preflight()
    summary=dict(job_count=len(records),full_vehicle_primary=2,conditioning_trials=1,
                 shell_new=len(records)-3,peak_simultaneous_solver_jobs=1,
                 exit_nonzero=sum(bool(r["exit_code"]) for r in records),errors=sum(r["error_count"] for r in records),
                 warnings=sum(r["warning_count"] for r in records),samples=sum(r["trace_samples"] for r in records),
                 total_solve_seconds=sum(r["seconds"] for r in records),
                 minimum_available_mib=min(r["min_available_mib"] for r in records),
                 archived_files=len(archive),archived_bytes=sum(r["bytes"] for r in archive),double_readback=recheck,
                 before=read(WORK/"b12"/"preflight.json"),after=status,workdir=str(WORK),scratch=str(TMP),
                 solver_sha256=sha(solver.EXE),np=2,engineering_release=False)
    summary["worker_exit_samples"]=[r["job"] for r in records if r["job"]!="b12" and
        read(WORK/r["job"]/"launch.json")["conflicts"]]
    print("LEDGER",len(records),"jobs",len(archive),"receipts","pending",status["storage"]["pending"],flush=True)
    return records,archive,summary


def rows_from(file):
    with file.open("r",encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def paired_summaries():
    """Quantify differences over matched load states as well as separate envelopes."""
    sel=read(SELECTION)
    assert sel["version"]=="V5.1" and len(sel["candidates"])==2
    items={x["case_id"]:x for x in sel["candidates"]}
    result,comparisons,pairs,stats={},{},{},[]
    wide=[]
    for key,name in BRIDGES.items():
        original=items[name]
        folder=HERE/("v5_"+key)
        d=read(folder/"comparison.json")
        b=d["binding"]
        assert name==d["case_id"] and b==read(folder/"binding.json") and b["reproduced"]
        assert all(original[k]==b[k] for k in ("structural_graph_sha256","apdl_sha256","analysis_input_sha256",
                                               "selection_sha256","physics_sha256"))
        assert b["selection_file_sha256"]==sha(SELECTION) and b["executed_sha256"]==d["log"]["input_sha256"]
        assert b["grade_inventory"]=={"Q355B":b["beams"]} and b["aluminum_beams"]==0
        assert b["steel_nu"]==.30 and b["E_mpa"]==206000 and b["rho_t_mm3"]==7.85e-9
        assert d["log"]["exit_code"]==d["log"]["error_count"]==0 and d["engineering_release"] is False
        assert b["load_check"]["passed"]
        for r in d["modes"].values():
            assert r["count"]==120 and r["above_85pct"] and min(r["mass_fraction"].values())>=.85
        rows=rows_from(folder/"paired_cases.csv")
        assert len(rows)==len(set(r["load_state"] for r in rows))==d["matched_states"]==b["states"]
        assert sum(bool(r["baseline"]) for r in rows)==d["matched_live"]
        assert all(r["case_id"]==name for r in rows)
        assert max(float(r[k]) for r in rows for k in ("fsum_rel_force","fsum_rel_moment"))<1e-4
        assert min(float(r["min_seat_kn"]) for r in rows)>0
        errors={}
        for k in ("stress_mpa","max_abs_uy_mm","lambda_cr","live_arm_mm","live_bay_mm"):
            label={"stress_mpa":"stress_case","max_abs_uy_mm":"max_abs_uy_mm_case","lambda_cr":"buckling_case",
                   "live_arm_mm":"live_arm_case","live_bay_mm":"live_bay_case"}[k]
            populated=[r for r in rows if r["v5_"+k]]
            assert len(populated)==(d["matched_live"] if k.startswith("live") else len(rows))
            cmp={r["load_state"]:comparison(float(r["v5_"+k]),float(r["native_"+k])) for r in populated}
            worst=max(cmp,key=lambda c:cmp[c]["abs_error_pct"])
            signed=np.array([r["signed_error_pct"] for r in cmp.values()])
            assert np.isfinite(signed).all()
            lhs=d["reference"][label]
            rhs=d["measured"][label]
            assert math.isclose(cmp[lhs]["v5"],d["comparison"][k]["v5"],rel_tol=1e-7)
            assert math.isclose(cmp[rhs]["native"],d["comparison"][k]["native"],rel_tol=1e-7)
            data=dict(metric=k,count=len(cmp),reference_control=lhs,native_control=rhs,
                      native_below_v5=int((signed<0).sum()),min_signed_pct=signed.min(),max_signed_pct=signed.max(),
                      median_abs_pct=np.median(abs(signed)),p95_abs_pct=np.percentile(abs(signed),95),
                      max_abs_pct=abs(signed).max(),worst_state=worst,worst_v5=cmp[worst]["v5"],
                      worst_native=cmp[worst]["native"],worst_signed_pct=cmp[worst]["signed_error_pct"],
                      engineering_release=False)
            stats.append(dict(case_id=name,**data))
            errors[k]=data
            for case,cell in cmp.items():
                entry=pairs.setdefault((name,case),dict(case_id=name,load_state=case))
                entry[k+"_signed_pct"]=cell["signed_error_pct"]
        for row in rows:
            state=row["load_state"]
            wide.append(dict(case_id=name,load_state=state,boundary=row["boundary"],baseline=row["baseline"],
                             **{k+"_signed_pct":pairs[name,state].get(k+"_signed_pct") for k in errors},
                             engineering_release=False))
        floor=original["stage3_review"]["walking_floor_hz"]
        f=d["comparison"]["f1_walk_hz"]["native"]
        summary={k:d[k] for k in ("case_id","arm","span_m","rails","matched_states","matched_live","peak","buckling",
                                  "comparison","measured","reference","modes","equilibrium","conditioning","engineering_release")}
        summary.update(binding={k:b[k] for k in ("structural_graph_sha256","apdl_sha256","executed_sha256",
                "source_deck_equals_executed","load_check","nodes","beams","joints","obstacles","selection_sha256")},
                exit_code=d["log"]["exit_code"],error_count=d["log"]["error_count"],warning_count=d["log"]["warning_count"],
                required_walking_floor_hz=floor,native_margin_hz=f-floor,unverified_item_count=len(original["stage3_review"]["unverified_design_items"]),
                paired_stats=errors,comparison_sha256=sha(folder/"comparison.json"),primary_folder=d["primary_folder"])
        result[name]=summary
        comparisons[name]=[dict(case_id=name,metric=k,**v,reference_control=errors.get(k,{}).get("reference_control"),
                                native_control=errors.get(k,{}).get("native_control"),engineering_release=False)
                           for k,v in d["comparison"].items()]
        print("PAIRED",name,len(rows),"lambda lower",errors["lambda_cr"]["native_below_v5"],
              "walking margin",f-floor,flush=True)
    assert len(wide)==348
    table(HERE/"v5_comparison.csv",sum(comparisons.values(),[]))
    table(HERE/"v5_case_errors.csv",wide)
    table(HERE/"v5_case_statistics.csv",stats)
    return _to_plain(result)


def quality_m1(candidates,condition,rows,after,loads):
    """Make the global-to-local demand difference explicit for every load transfer."""
    comparison_rows=[]
    location_rows=[]
    for st in sorted(candidates):
        for row in candidates[st]:
            d=row["derivation"]
            res=row["results"]
            scenario=row["scenario"]
            cuts=condition["stations"][st]["forces"][scenario]
            assert len(cuts)==2 and all(r["state"]==d["load_case"] for r in cuts)
            glob=max(x["absolute_max_kn"] for x in cuts)
            nominal=d["nominal_rigid_plane_bolt_tension_kn"]
            moving=d["by_reference"]["rst_deformed_about_center"]
            c=res["independent"]["clamp"]
            plate=res["flanges"][1]
            bp=res["bolt"]
            assert all(math.isclose(t/u,1.,abs_tol=1e-10) for t,u in
                ((bp["tension_reference_kn"],124),(bp["shear_reference_kn"],48.825)))
            assert math.isclose(d["raw_ratio"],max(0.,d["max_signed_increment_kn"])/nominal)
            assert d["prying_factor"]==max(1.,d["raw_ratio"])
            assert row["plate_hwt_mm"][2]==next(x["plate_t_mm"] for x in rows if x["station_id"]==st)
            assert row["bolt_material"]=="Q355B" and row["launch"]["exit_code"]==row["launch"]["error_count"]==0
            fresh=st in STATIONS
            if fresh:
                assert row["deck_checks"]["geometry_and_load_steps_unchanged"]
                assert row["source"]["native_rst_sha256"]=="9a0ccf01291f57c17f0f24833dbcc4bd3b48b74acfa60c39185f623870d6f3e1"
            comparison_rows.append(dict(station_id=st,job=row["job"],source_batch=row["source_batch"],scenario=scenario,
                load=d["load_case"],tare=d["matched_tare_case"],set=cuts[0]["set"],NLGEOM=row["NLGEOM"],nu=row["nu"],
                full_beam_absolute_kn=glob,local_rigid_plane_kn=nominal,local_over_full=nominal/glob,
                signed_local_max_kn=d["signed_max_rigid_bolt_kn"],maximum_signed_increment_kn=d["max_signed_increment_kn"],
                clipped_tension_increment_kn=d["measured_bolt_axial_delta_kn"],raw_ratio=d["raw_ratio"],q=d["prying_factor"],
                deformed_center_raw_ratio=moving["raw_ratio"] if fresh else None,
                deformed_center_q=moving["prying_factor"] if fresh else None,
                max_loaded_axial_kn=bp["max_loaded_axial_kn"],max_loaded_shear_kn=bp["max_loaded_shear_kn"],
                local_tension_util=bp["max_tension_util"],local_shear_util=bp["max_shear_util"],
                local_combined_util=bp["combined_util"],local_combined_bolt=bp["governing"]["shank"],
                local_combined_element=bp["governing"]["element"],local_combined_end=bp["governing"]["end"],
                flange_nominal_mpa=plate["nominal_mpa"],flange_peak_mpa=plate["peak_mpa"],
                pressure_mpa=c[1]["max_pressure_mpa"],gap_mm=c[1]["max_reported_gap_mm"],
                penetration_mm=c[1]["max_penetration_mm"],slide_mm=c[1]["max_reported_slide_mm"],
                max_cut_translation_error_mm=res["binary"]["max_cut_du_mm"],max_cut_rotation_error_rad=res["binary"]["max_cut_drot_rad"],
                max_lock_drift_mm=res["pretension"]["max_lock_drift_mm"],elements=res["binary"]["outward_quads"],
                warning_count=row["launch"]["warning_count"],error_count=row["launch"]["error_count"],
                exit_code=row["launch"]["exit_code"],rst_sha256=res["binary"]["rst_sha256"],engineering_release=False))
            for side in plate["by_plate_and_surface"]:
                pp=side["peak_location"]
                nn=side["nominal_location"]
                location_rows.append(dict(station_id=st,scenario=scenario,side=side["side"],surface=side["face"],
                    t_mm=row["plate_hwt_mm"][2],peak_mpa=side["peak_mpa"],peak_element=pp["element"],peak_node=pp["node"],
                    peak_x_mm=pp["local_xyz_mm"][0],peak_y_mm=pp["local_xyz_mm"][1],peak_z_mm=pp["local_xyz_mm"][2],
                    near="|".join(pp["near_features"]),nominal_mpa=side["nominal_mpa"],nominal_element=nn["element"],
                    nominal_x_mm=nn["local_xyz_mm"][0],nominal_y_mm=nn["local_xyz_mm"][1],nominal_z_mm=nn["local_xyz_mm"][2],
                    nominal_p95_mpa=side["nominal_p95_mpa"],nominal_area_mean_mpa=side["nominal_area_mean_mpa"],
                    centroid_max_all_mpa=side["centroid_max_all_mpa"],nominal_area_fraction=side["nominal_area_fraction"],
                    nominal_elements=side["nominal_elements"],plate_elements=side["plate_elements"],engineering_release=False))
    assert len(comparison_rows)==19 and len(location_rows)==76
    table(SHELL/"transfer_and_response.csv",comparison_rows)
    table(SHELL/"flange_locations.csv",location_rows)
    new=[r for r in loads if r["NLGEOM"]=="ON"]
    carried=[r for r in loads if r["NLGEOM"]=="OFF"]
    assert len(new)==42 and len(carried)==15
    def extrema(data,k):
        numbers=[r[k] for r in data if r[k] is not None]
        return [min(numbers),max(numbers)]
    def worst(data,k):
        r=max((r for r in data if r[k] is not None),key=lambda r:r[k])
        return dict(value=r[k],job=r["job"],step=r.get("step"),engineering_release=False)
    limits={k:worst(new,k) for k in ("fsum_rel_force","fsum_rel_moment","rf_deformed_rel_force",
                                     "rf_deformed_rel_moment","pressure_mpa","penetration_mm","gap_mm","slide_mm")}
    limits["new_loaded"]={k:worst([r for r in new if r["step"]==2],k) for k in
                         ("fsum_rel_force","fsum_rel_moment","rf_deformed_rel_force","rf_deformed_rel_moment")}
    limits["old_loaded_and_tare"]={k:worst(carried,k) for k in ("fsum_rel_force","fsum_rel_moment")}
    limits["transfer"]={k:worst(comparison_rows,k) for k in
                        ("max_cut_translation_error_mm","max_cut_rotation_error_rad","max_lock_drift_mm","local_over_full")}
    new_cases=[r for r in comparison_rows if r["NLGEOM"]=="ON"]
    ranges={k:extrema(comparison_rows,k) for k in ("local_over_full","max_loaded_axial_kn","max_loaded_shear_kn",
                                                  "raw_ratio","elements","maximum_signed_increment_kn")}
    ranges["nominal_area_fraction"]=extrema(location_rows,"nominal_area_fraction")
    governing={k:after[k]["passed"] for k in fc.CHECKS}
    assert all(governing.values())==after["overall_pass"]
    return dict(maxima=limits,ranges=ranges,flags=governing,
        raw_below_one=sum(x["raw_ratio"]<1 for x in comparison_rows),
        warnings_new=sum(x["warning_count"] for x in new_cases),warnings_old=sum(x["warning_count"] for x in comparison_rows)-sum(x["warning_count"] for x in new_cases),
        max_reference_shift_in_raw=max(abs(r["raw_ratio"]-r["deformed_center_raw_ratio"]) for r in new_cases),
        max_reference_shift_in_q=max(abs(r["q"]-r["deformed_center_q"]) for r in new_cases),
        tension_stations=[r["station_id"] for r in rows if r["group_type"]=="tension"],
        compression_stations=[r["station_id"] for r in rows if r["group_type"]=="compression"],
        local_group_diff=[r["station_id"] for r in rows if r["group_type"]!=r["local_rigid_group"]],
        peak_near_feature_count=dict(collections.Counter(r["near_feature"] for r in rows)),engineering_release=False)


def frame_report(frames):
    columns = [("mass_kg","整车质量 / kg"),("stress_mpa","梁端峰值正应力 / MPa"),
               ("live_arm_mm","悬臂活载挠度 / mm"),("live_bay_mm","轨间活载挠度 / mm"),
               ("max_abs_uy_mm","总竖向位移绝对最大值 / mm"),("lambda_cr","预应力屈曲系数 λcr"),
               ("f1_walk_hz","步行约束一阶频率 / Hz")]
    lines=["## 双桥全车原生结果","",
      "两份 V5.1 入选图均已离线恢复，结构图和原始命令流的 SHA-256 分别与选型文件相同。B12 绑定 43.45 m 四轨剖面及右塔管槽，N05 绑定 36.00 m 三轨谈判交接、跨中电缆槽及左翼声屏障挑檐。静力与预应力屈曲按全部状态计算，两种约束模态均以额定状态预加载。","",
      "有符号偏差按 100 × (原生值 − V5 值) / V5 值计算，先分别取控制包络。悬臂和轨间活载挠度采用同沉降、同配套工况扣除空载基准的竖向位移，按 V5 原有分区限值比选取控制位置。总竖向位移另列。","",
      "|方案|指标|V5 研究评估器|原生 18.0|偏差 / %|",
      "|---|---|---:|---:|---:|"]
    for name,d in frames.items():
        for k,title in columns:
            a=d["comparison"][k]
            fmt=".9f" if k in ("mass_kg","f1_walk_hz") else ".6f"
            e=f'{a["signed_error_pct"]:+.6e}' if k=="mass_kg" else f'{a["signed_error_pct"]:+.6f}'
            lines.append(f'|{name}|{title}|{a["v5"]:{fmt}}|{a["native"]:{fmt}}|{e}|')
    lines.extend(["","### 控制位置与平衡","",
        "状态名中斜线前的数值为交替支座沉降幅值，单位 mm。两份全车解均按 mm、N、MPa、tonne、s 一致单位制执行，质量乘 1000 转为 kg。横向为 X，竖向为 Y，行走方向为 Z。","",
        "|方案|静力和屈曲状态数|配对活载数|峰值应力状态|悬臂活载控制|总位移控制|最小正屈曲根状态|",
        "|---|---:|---:|---|---|---|---|"])
    for name,d in frames.items():
        a=d["measured"]
        lines.append(f'|{name}|{d["matched_states"]}|{d["matched_live"]}|{a["stress_case"]}|{a["live_arm_case"]}|{a["max_abs_uy_mm_case"]}|{a["buckling_case"]}|')
    lines.extend(["","|方案|FSUM 最大相对力差|FSUM 最大相对矩差|最小轮座反力 / kN|RST 最大力残差分量 / N|退出码 / 错误 / 警告|",
                  "|---|---:|---:|---:|---:|---:|"])
    for name,d in frames.items():
        a=d["equilibrium"]
        lines.append(f'|{name}|{a["max_fsum_relative_force"]:.7g}|{a["max_fsum_relative_moment"]:.7g}|{a["min_seat_kn"]:.6f}|{a["max_rf_residual_n"]:.5g}|{d["exit_code"]} / {d["error_count"]} / {d["warning_count"]}|')
    lines.extend(["","FSUM 选择支座及与约束耦合的节点，先从全车外载合量中扣除直接施加在选中节点上的荷载，再减去 FSUM。分别按力、关于全局原点的力矩向量范数归一，力矩分母下限为 1 N·mm。逐状态均小于 10⁻⁴。另从 RST 独立重组约束反力、弹簧压缩与中点位移。","",
       "BEAM188 空心矩形截面端部应力按 |N|/A + |My|/Wy + |Mz|/Wz 包络，与两端 SMISC 截面应力分项核对。梁端热点只定位到杆件与截面，未解析焊趾、螺孔和局部缺口。",""])
    for name,d in frames.items():
        a=d["peak"]
        u=d["buckling"]
        loc=", ".join(f"{z:.3f}" for z in a["xyz_mm"])
        lines.append(f'- {name} 的热点在 {a["member"]}，单元 {a["element"]} 的 {a["end"]} 端，节点 {a["node"]}，坐标 ({loc}) mm。全状态应力读回最大差为 {d["equilibrium"]["max_stress_readback_difference_mpa"]:.4g} MPa。控制工况前两根为 {u["roots"][0]:.6f} 和 {u["roots"][1]:.6f}，首阶屈曲振型最大位移节点为 {u["buckling_mode_peak_node"]}。')
    lines.extend(["","### 模态质量与屈曲偏差","",
       "约束模态采用 PSTRES,ON、ANTYPE,MODAL 和 MODOPT,LANB。步行、制动各提取 120 阶。累计有效质量使用求解输出中相对于对应方向总质量的列，避免在已提取的阶数内自行归一。","",
       "|方案|约束|一阶 / Hz|X / %|Y / %|Z / %|各方向首次达到 85% 的阶次 X / Y / Z|",
       "|---|---|---:|---:|---:|---:|---|"])
    for name,d in frames.items():
        for k,mode in (("walking","步行"),("braking","制动")):
            r=d["modes"][k]
            mass="|".join(f'{100*r["mass_fraction"][axis]:.4f}' for axis in "XYZ")
            order=" / ".join(str(r["first_order_at_85pct"][axis]) for axis in "XYZ")
            lines.append(f'|{name}|{mode}|{r["f1_hz"]:.9f}|{mass}|{order}|')
    lines.append("")
    for name,d in frames.items():
        r=d["modes"]["walking"]
        lines.append(f'- {name} 原 36 阶截断对应本次前 36 阶的 X 向累计占比为 {100*r["original_sum_in_expanded_solution"]["X"]:.4f}%。选型步行频率下限为 {d["required_walking_floor_hz"]:.3f} Hz，原生余量为 {d["native_margin_hz"]:+.6f} Hz。')
    lines.extend(["","预应力静力解逐状态进入 ANTYPE,BUCKLE，提取相应正特征根。下表用同一荷载和沉降逐点相减，避免把两个不同状态的极值差误作逐状态误差。","",
      "|方案|原生 λ 更低的状态数|有符号差范围 / %|绝对差中位数 / %|绝对差最大状态|该状态 V5 → 原生|",
      "|---|---:|---:|---:|---|---:|"])
    for name,d in frames.items():
        a=d["paired_stats"]["lambda_cr"]
        lines.append(f'|{name}|{a["native_below_v5"]} / {a["count"]}|{a["min_signed_pct"]:.5f} 至 {a["max_signed_pct"]:.5f}|{a["median_abs_pct"]:.5f}|{a["worst_state"]}|{a["worst_v5"]:.6f} → {a["worst_native"]:.6f}|')
    sens=frames["V5-B12"]["conditioning"]
    lines.extend(["","两桥全部匹配状态的原生屈曲根都较低。V5 采用带符号的几何刚度评估，原生解采用梁单元预应力特征值法。现有结果不能把偏差归结为单一输入变化。特征值也未计入初始缺陷、塑性和后屈曲承载路径。","",
     "### 复现与执行边界","",
     "参考命令流由原图和绑定条件生成，保留原始哈希。实际求解命令流在 E 盘独立保存，增加 FSUM 取值、模态阶数和相应读回命令，钢材泊松比从原始 0.28 调至 0.30。材料基值为 E = 206000 MPa、ρ = 7.85×10⁻⁹ tonne/mm³，保留原型材的质量折算及附加质量。两桥的梁件均为 Q355B。材料库的 6082-T6 定义为 E = 70000 MPa、ν = 0.33、ρ = 2.70×10⁻⁹ tonne/mm³。","",
     f'B12 首轮采用单根 k 弹簧，出现 {sens["direct_warnings"]} 条系数范围警告，错误为 0。正式解沿用等效串联支座，两段均为 2k，无附加质量。B12 和 N05 的单座等效刚度分别为 5000 和 7500 N/mm。B12 两种离散在 216 状态中最大座力差为 {sens["max_absolute_differences"]["seat_kn"]:.5g} kN，应力差为 {sens["max_absolute_differences"]["stress_mpa"]:.5g} MPa，最大屈曲相对变化为 {sens["max_lambda_relative_change_pct"]:.6f}%。首轮原始警告保留在 [单弹簧对照](v5_b12/single_spring_check/frame.err)。',""])
    for name,d in frames.items():
        b=d["binding"]
        lines.extend([f'**{name}** 共 {b["nodes"]} 个原图节点、{b["beams"]} 根梁和 {b["joints"]} 个拼接。',"",
            f'- 结构图 `{b["structural_graph_sha256"]}`',
            f'- 原始 APDL `{b["apdl_sha256"]}`',
            f'- 实际执行 `{b["executed_sha256"]}`',""])
    lines.extend(["原始流在 `inputs/*_original.mac`，实际执行流为 `b12_series/frame.inp` 与 `n05/frame.inp`。仓库中的 `model_and_fsum.mac` 是模型及取值片段。选型来源仍是 14/15 桥完成时的阶段性结果。当前未重做频响、原生装配或行程净空，不能据此认定变形后全行程无碰撞。",""])
    return lines


def m1_report(summary):
    verdict=summary["final"]
    full=read(SHELL/"factory_checks.json")
    rows=summary["station_results"]
    stats=summary["quality"]
    limits=stats["maxima"]
    group=full["bolt_group_gb50017"]
    def bounds(key,source=summary["ranges"],d=6):
        lo,hi=source[key]
        return f"{lo:.{d}f} 至 {hi:.{d}f}"
    dynamic,static,weld,hanger=(full[k] for k in ("dynamic_1_25x","static_1_5x","weld_gb50661","hanger_interface_envelope"))
    def decision(a):
        return "PASS" if a["passed"] else "FAIL"
    score=verdict["passed_count"]
    lines=["## M1 拼接与出厂校核","",
      f'原车 20 个螺栓组中，简化校核有 10 组触发升级，旧批次解决 3 站。本次补齐其余 7 站。逐站回填后，待补数为 {verdict["escalation"]["pending_count"]}，升级后仍未通过的组数为 {verdict["escalation"]["still_failed_count"]}。五项校核中通过 {score} 项。',"",
      "|项目|控制量|结果|",
      "|---|---|---|",
      f'|1.25 倍动载|{dynamic["max_stress_mpa"]:.5f} / {dynamic["allowable_mpa"]:.2f} MPa，利用率 {dynamic["utilization"]:.6f}，{dynamic["states"]} 状态|{decision(dynamic)}|',
      f'|1.50 倍静载|{static["max_stress_mpa"]:.5f} / {static["yield_mpa"]:.2f} MPa，利用率 {static["utilization"]:.6f}，{static["states"]} 状态|{decision(static)}|',
      f'|螺栓组|{group["station_id"]} 控制，20 组最大利用率 {group["governing_util"]:.6f}|{decision(group)}|',
      f'|焊缝|{weld["station_id"]} 控制，{weld["checked_count"]} 组最大利用率 {weld["stress_util"]:.6f}|{decision(weld)}|',
      f'|吊挂接口|最大拉力 {hanger["max_hanger_tension_kn"]:.4f} kN，抗拔安全系数 {hanger["pullout_safety_factor"]:.6f}，要求 ≥ {hanger["required_safety_factor"]:.1f}|{decision(hanger)}|',"",
      "在内存中调用现有 factory_checks.py 及其校验函数。先重算 216 个使用状态和 582 个动静载校核状态，核对封存输入并精确复现简化、单站、三站结果，再按 station_id 传入十份真实回执。没有默认值跨站转用，未升级十组和其余四项原值复现。动静载项沿用 M1 原始材料及限值和既有校核证据。","",
      "### 逐站结果","",
      "按全车使用状态的带符号单栓最大值区分拉、压组。表内为各站加载步的控制包络。原始比值、名义应力、峰值及栓端组合可能由不同作业控制，完整作业名见 [绘图主表](m1_10of10_stations.csv)。","",
      "|站号|组|批次|简化利用率|原始比|回填 q|回填后拉 / 剪 / 综合|名义 / MPa|峰值 / MPa|判定|",
      "|---|---|---|---:|---:|---:|---|---:|---:|---|"]
    for r in rows:
        label="拉" if r["group_type"]=="tension" else "压"
        lines.append(f'|{r["station_id"]}|{label}|{r["source_batch"]}|{r["simplified_util"]:.6f}|{r["raw_ratio"]:.7f}|{r["shell181_prying_q"]:.5f}|{r["factory_tension_util"]:.6f} / {r["factory_shear_util"]:.6f} / {r["shell181_bolt_util"]:.6f}|{r["flange_nominal_mpa"]:.4f}|{r["flange_peak_mpa"]:.4f}|{r["status"]}|')
    lines.extend(["",
      f'升级十站简化利用率为 {bounds("simplified_util")}，回填后为 {bounds("shell181_bolt_util")}。包括未升级组在内，20 组利用率为 {bounds("all_20_factory_bolt_util")}。摩擦型校核采用原 M20 10.9S 参数、预紧力 155 kN 及滑移系数 0.35。拉项为 q × 全车单栓拉力包络 / 124 kN，剪项为全车单栓剪力包络 / 48.825 kN。两者按原交互规则组合，继续检查承压、间距和规格。',"",
      "### 局部栓端实读与法兰热点","",
      "从四根 BEAM188 螺杆的两半段、各 I/J 端读取轴力和两个局部横向剪力分量。总轴力含预紧。局部诊断用第 2 步减第 1 步，取正拉力增量及剪力差向量模长，分别除以 124 kN 和 48.825 kN。组合取同一作业同一栓端两项之和的最大值。该值只描述局部增量，出厂判定采用上表的全车内力包络。","",
      "|站号|加载总轴力最大 / kN|加载剪力最大 / kN|局部增量拉利用率|局部增量剪利用率|同端组合|法兰峰值位置 单元 / 节点 / 面|",
      "|---|---:|---:|---:|---:|---:|---|"])
    for r in rows:
        lines.append(f'|{r["station_id"]}|{r["local_loaded_axial_max_kn"]:.6f}|{r["local_loaded_shear_max_kn"]:.6f}|{r["local_tension_util"]:.7f}|{r["local_shear_util"]:.7f}|{r["local_combined_util"]:.7f}|{r["peak_element"]} / {r["peak_node"]} / {r["plate_side"]} {r["surface"]}|')
    mask=stats["ranges"]["nominal_area_fraction"]
    lines.extend(["",
      f'法兰板厚 t 取 20 或 25 mm。峰值包含孔边和垫圈约束区，对两板两面全部壳单元的未作跨单元平均的角点应力取最大 Von Mises 值。名义指标先把同一单元四角应力张量在一致坐标系中平均，再取等效应力。只保留中心距垫圈外缘至少 t、距弦杆或肋板共节点至少 t、距自由边至少 0.5t 的单元，并取保留区最大值。各面的保留面积比例为 {100*mask[0]:.2f}% 至 {100*mask[1]:.2f}%。该指标依据本次固定几何筛选定义，尚未做网格外推或标准热点应力评定。',"",
      "峰值附近的共节点、垫圈 MPC 和自由边可能对网格敏感。各面峰值与名义位置、局部坐标、区域面积及分位数见 [法兰测点](m1_submodel_10of10/flange_locations.csv)。不能仅凭局部峰值判定存在数学奇异性，也不能用剔除后的数值替代局部屈服或疲劳评定。","",
      "### 拼接方法与适用条件","",
      "P01083 对应 w2_splice_f_working_peak，只含工作峰值。P01101、P01065 各有工作及 105% 两项。五份旧作业的命令流、日志、二进制结果和撬力系数均回读核对，保留 NLGEOM,OFF、ν = 0.28。新增七站各做工作峰值及 105% 两项，共 14 份新作业，NLGEOM,ON、ν = 0.30。十站覆盖同时含两种几何假设。","",
      "由封存的 M1 全车 RST 提取 216 状态的左 J / 右 I 端力。边界沿用原方法，将全车恢复的六自由度场逐项与对应原生 RST 核对，再用恢复场传递位移及转角。每一新作业均分三步，先以 4 × 155 kN 预紧，再锁定 PRETS179 伸长并施加峰值边界，最后转至匹配的空载基准。第三步仍有自重及配套载荷。工作与 105% 工况各自从预紧开始。没有对 798 状态分别做局部接触求解。","",
      "接触采用 SHELL181、TARGE170 与 CONTA174，增强拉格朗日法，FKN = 10，FTOLN = 0.001，摩擦系数 0.30。垫圈经 MPC 连接。四根螺杆沿用 Q355B 刚度的直径 20 mm 弹性梁。155 kN 对应毛截面平均拉应力约 493 MPa，已高于 Q355B 牌号的 355 MPa 量级。此处的弹性替代只用于刚度与传力，不支持螺杆本体强度结论。10.9S 及滑移系数 0.35 用于独立的出厂规则校核。没有螺纹、材料塑性、预紧损失、滑移试验或成品认证。","",
      "原始比值按 V4.1 口径求取。分子取四栓加载相对预紧的最大正轴力增量，下限为 0。分母取两切面中较大的 (|ΔFx|/4 + |ΔMy|/320 + |ΔMz|/240)，力用 N、矩用 N·mm，扣除预紧反力，关于原法兰中心计矩。同单位相除后 q = max(1, 原始比值)。该比值同时包含夹紧和直接外载响应，未分离纯撬力。压区的零比值表示最大增量未转正。","",
      f'共 19 份作业有 {stats["raw_below_one"]} 份原始比值低于 1。新增作业改用变形后法兰中心计矩，原始比值最大变化 {stats["max_reference_shift_in_raw"]:.6g}，回填 q 的最大变化 {stats["max_reference_shift_in_q"]:.6g}。位移驱动局部切面与全车梁端力不强制相同。两种刚性板参考力之比为 {bounds("local_over_full",stats["ranges"],4)}，详见 [传递对照](m1_submodel_10of10/transfer_and_response.csv)。出厂复核保留原全车力，只回填该站 q。',"",
      "### 收敛与反力核验","",
      f'新增 14 份作业共 42 个目标载荷步，全部到达目标时刻。收敛力和力矩容差系数均为 0.0005。切面节点的平移、转角回读最大偏差为 {limits["transfer"]["max_cut_translation_error_mm"]["value"]:.4g} mm 和 {limits["transfer"]["max_cut_rotation_error_rad"]["value"]:.4g} rad。最大报告接触穿透为 {limits["penetration_mm"]["value"]:.6g} mm，最大报告滑移为 {limits["slide_mm"]["value"]:.6g} mm。',"",
      f'双切面同时执行 FSUM，再分别求和复核，以两侧中最大的绝对分量归一。新作业全步最大合力相对差为 {limits["fsum_rel_force"]["value"]:.6g}，原始 FSUM 合矩相对差为 {limits["fsum_rel_moment"]["value"]:.6g}。大转动下另外将各节点约束反力按实际坐标 x + u 取矩并加节点反力矩，APDL 与 RST 两路核对。变形坐标合力和合矩最大相对差分别为 {limits["rf_deformed_rel_force"]["value"]:.6g} 和 {limits["rf_deformed_rel_moment"]["value"]:.6g}。旧作业只保留原始加载和回卸步的 FSUM，预紧步没有原生 FSUM 行。',"",
      f'新增求解器警告共 {stats["warnings_new"]} 条。PRETS179 在大变形分析中保持初始方向，预紧方向不会随构件共同旋转。原始 .err 及收敛证明按作业保存。载荷步、接触和原始平衡值见 [逐步数据](m1_submodel_10of10/step_responses.csv)。',"",
      "全车 5 项结论限于既有出厂规则的计算筛查。静载残余变形只有弹性预测，卸载实测、焊缝无损检测、连接滑移试验和工程签认均未完成。",""])
    return lines


def package_files():
    files=[]
    release_count=0
    def walk(x):
        nonlocal release_count
        if isinstance(x,dict):
            for k,v in x.items():
                if k=="engineering_release":
                    assert v is False
                    release_count+=1
                walk(v)
        elif isinstance(x,list):
            for v in x:
                walk(v)
    for p in sorted(HERE.rglob("*"),key=lambda f:f.as_posix()):
        safe(p)
        if p.is_dir():
            continue
        rel=p.relative_to(HERE).as_posix()
        assert p.name in ("SHA256SUMS","run_v5_native_cae.py","results_summary.txt","solver_proof.txt") or \
            p.suffix in (".csv",".json",".md",".err",".mac")
        text=p.read_bytes().decode("utf-8-sig")
        assert "\0" not in text and not find_vendor_markers(rel+"\n"+text,extra_forbidden=(ROOT.name,)),rel
        if p.suffix==".json":
            doc=read(p)
            assert doc["engineering_release"] is False,rel
            walk(doc)
        if p.suffix==".csv":
            rows=rows_from(p)
            assert rows and all(None not in r for r in rows),rel
            if "engineering_release" in rows[0]:
                assert all(r["engineering_release"].lower()=="false" for r in rows)
                release_count+=len(rows)
        if p.suffix==".md":
            for s in re.findall(r"\]\(([^)]+)\)",text):
                assert safe(p.parent/s).is_file(),s
        if p.name!="SHA256SUMS":
            files.append((rel,sha(p)))
    assert len(files)>0 and release_count>0
    return files,release_count


def report_document(data):
    frames=data["full_vehicles"]
    m=data["m1"]
    v=m["final"]
    jobs=data["execution"]
    audit=data["offline_storage"]
    def state(flag):
        return "ALL PASS" if flag else "存在未通过项"
    lines=["# 阶段 3A 原生 ANSYS 18.0 复算","",
      f'两座全车模型共核对 348 个静力状态、348 个预应力屈曲状态及 4 套约束模态。M1 已覆盖 10/10 个需升级拼接站，五项出厂规则为 **{v["passed_count"]}/5 {state(v["overall_pass"])}**。',"",
      "**engineering_release: false**。本次结论用于研究交叉验证。两桥的原生屈曲系数均低于研究评估器。M1 旧三站采用小变形设置，新增七站开启几何非线性，全部采用弹性螺杆。",""]
    lines.extend(frame_report(frames))
    lines.extend(m1_report(m))
    lines.extend(sensitivity_report())
    lines.extend(diagnostics(data))
    transfer=data["global_transfer_check"]
    lines.extend([f'新增 14 个作业的 {transfer["state_records"]} 条全车状态记录含重复空载基准。传递源与全车 RST 之间的最大平移、转角差为 {transfer["max_field_translation_mm"]:.5g} mm 和 {transfer["max_field_rotation_rad"]:.5g} rad。螺杆伸长锁定的最大漂移为 {m["quality"]["maxima"]["transfer"]["max_lock_drift_mm"]["value"]:.5g} mm。',""])
    lines.extend(["## 执行核验与文件索引","",
       f'本批 {jobs["job_count"]} 次单路顺序启动，含 B12 一次单弹簧对照、两次正式全车解、14 次新接触解。全部为 ANSYS180.exe -b -smp -np 2。启动器与由其派生的单个 SMP 工作进程属于同一作业。共 {jobs["samples"]} 次采样，最低观测可用内存 {jobs["minimum_available_mib"]} MiB。每一作业退出、核对日志和归档回执后再启动下一项。',"",
       f'全部新作业累计 {jobs["errors"]} 个求解错误，{jobs["warnings"]} 条警告。上轮 5 份历史作业没有重新启动。首轮 B12 的 OS 采样按父子进程链复核。最终求解进程残留数为 {len(jobs["after"]["guard"]["observed"])}。本批仅执行离线恢复、求解和读回，未发起 HTTP 请求，未启动 CAD 或绘图程序。',"",
       f'运行目录为 `{WORK}`，临时目录为 `{TMP}`。仅通过既有归档模块登记大型结果。WLB 完成 {jobs["archived_files"]} 个文件、共 {jobs["archived_bytes"]:,} 字节，两端均核对 SHA-256，原始 E 盘路径可读，待归档 {jobs["after"]["storage"]["pending"]}。受保护范围复核 {data["protected"]["files"]} 份文件，路径、长度、修改时间及内容哈希变化 {data["protected"]["changed"]}。',"",
       f'存储 README 的两套离线检查共 {audit["tests"]} 项，通过 {audit["passed"]} 项，失败 {audit["failed"]} 项。'])
    for suite in audit["suites"]:
        if suite["failures"]:
            lines.append("失败项为 "+"、".join("`"+k+"`" for k in suite["failures"])+"。")
            if suite["inventory_diff"]:
                lines.append("静态启动入口清单涉及 "+"、".join("`"+r["path"]+"`" for r in suite["inventory_diff"])+"。原检查及被检查源码均保留。")
    if data["offline_build"]["inventory_diff_previously_reported"]:
        lines.append("旧批次存储检查已有相同的失败项和两条路径。发布副本与已登记的 recheck.py 逐字节一致。本次未改动入口清单。")
    for name in jobs["worker_exit_samples"]:
        e=read(WORK/name/"verified.json")["launch"]["trace"]["last_poll_worker_exit"]
        lines.append(f'{name} 末次采样时，已核实 {e["prior_confirmed_polls"]} 次的同一个工作进程刚退出，父进程信息在枚举期间消失。{1000*e["seconds_to_exit"]:.3f} ms 后启动器退出，全部采样均无额外 PID，保留了原始采样和异常判读。')
    lines.extend(["","- [双桥指标](v5_comparison.csv)、[配对误差](v5_case_errors.csv)、[分布统计](v5_case_statistics.csv)。",
      "- [B12 控制结果](v5_b12/comparison.json) 与 [N05 控制结果](v5_n05/comparison.json)。两目录均有状态表、FSUM 逐项分解、120 阶参与率、日志摘录和二进制指纹。",
      "- [M1 十站主表](m1_10of10_stations.csv)、[原始 216 状态梁端力](m1_submodel_10of10/beam188_end_forces.csv)、[608 行栓端结果](m1_submodel_10of10/bolt_ends.csv)、[20 组校核](m1_submodel_10of10/factory_groups.csv)及[五项回填](m1_submodel_10of10/factory_checks.json)。",
      "- [串行日志](job_ledger.csv)、[归档原路径和 SHA-256](wlb_receipts.csv)、[存储离线检查](offline_storage_checks.json)、[受保护输入](protected_inputs.json)、[总览](v5_native_cae_summary.json)。",
      "- `SHA256SUMS` 按目录内相对路径列出所有文件，清单自身的 SHA-256 在交付时另行给出。","",
      "### 离线复核","",
      "在仓库根目录使用工作区 Python 执行以下命令。verify 只核验存档、进程、锁定文件和校验和，不发起求解。既有工作目录禁止覆盖。","",
      "```powershell",
      r"& 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe' -B -X utf8 .\docs\v5_unified\native_cae\run_v5_native_cae.py --np 2 verify",
      "```",""])
    return "\n".join(lines)


def assemble():
    guard_previous()
    assert set(registered_jobs())=={p.parent.name for p in WORK.glob("*/accepted.json")}
    frames=paired_summaries()
    m=read(SHELL/"summary.json")
    factory=read(SHELL/"factory_checks.json")
    assert m["factory_checks_sha256"]==factory["factory_checks_sha256"]
    assert len(m["station_results"])==10 and len(rows_from(HERE/"m1_10of10_stations.csv"))==10
    tests=storage_checks()
    records,archive,execution=process_ledger()
    table(HERE/"job_ledger.csv",records)
    table(HERE/"wlb_receipts.csv",archive)
    protected=locked_check()
    dump(HERE/"protected_inputs.json",protected)
    execution.update(after=preflight())
    previous=HERE/"v5_native_cae_summary.json"
    payload=dict(schema="V5.1-STAGE-3A-NATIVE-CAE-1",engineering_release=False,reference_screening_only=True,
        branch="feature-intelligent-design-v3",baseline="ead3ff333c8b3795f5432fdf357953b85d5c4248",
        selection_sha256=sha(SELECTION),provisional_due_to_incomplete_cohort=True,
        offline=True,http_requests=0,native_cad_started=False,occt_started=False,origin_started=False,
        full_vehicles=frames,m1=m,m1_sensitivity=read(SHELL/"sensitivity.json"),execution=execution,offline_storage=tests,protected=protected,
        contact_equilibrium=phase_balance(),offline_build=local_checks(),global_transfer_check=global_transfer_check(),
        units=["mm","N","MPa","tonne","s"],solver_version="18.0",native_frame_states=348,
        locally_solved_new_runs=14,legacy_native_runs_rechecked=5,
        vendor_markers=[],source_changed=False,working_copy_git_write_operations=0,
        exclusions=["certification","material plasticity","physical slip and unload testing","weld NDT",
                    "loaded obstacle sweep","full path CAD verification","harmonic response verification"])
    if previous.is_file():
        # A repeat audit should verify the original observation, not change its clock.
        previous_status=read(previous)["execution"]["after"]
        assert previous_status["storage"]["pending"]==0 and previous_status["guard"]["observed"]==[]
        payload["execution"]["after"]=previous_status
    dump(previous,payload)
    write(HERE/"v5_native_cae_report.md",report_document(payload))
    files,n=package_files()
    manifest="".join(f"{checksum}  {name}\n" for name,checksum in files)
    write(HERE/"SHA256SUMS",manifest)
    print("SEALED",len(files),n,"release fields screened",sha(HERE/"SHA256SUMS"),flush=True)


def verify_package():
    guard_previous()
    session=preflight()
    saved=read(HERE/"v5_native_cae_summary.json")
    assert saved["selection_sha256"]==sha(SELECTION)
    assert saved["source_changed"] is False and saved["engineering_release"] is False
    assert saved["execution"]["errors"]==saved["execution"]["exit_nonzero"]==0
    files,n=package_files()
    assert (HERE/"SHA256SUMS").read_bytes()=="".join(f"{h}  {f}\n" for f,h in files).encode("utf-8")
    assert [len(rows_from(SHELL/(name+".csv"))) for name in
        ("beam188_end_forces","bolt_ends","step_responses","transfer_and_response","flange_locations","factory_groups")]==[4320,608,57,19,76,20]
    assert len(rows_from(HERE/"v5_case_errors.csv"))==348
    for key in BRIDGES:
        d=read(HERE/("v5_"+key)/"comparison.json")
        b=d["binding"]
        assert b["apdl_sha256"]==sha(WORK/"inputs"/(key+"_original.mac"))
        assert b["executed_sha256"]==sha(Path(d["primary_folder"])/"frame.inp")
        assert d["comparison"]==saved["full_vehicles"][d["case_id"]]["comparison"]
        assert d["log"]["exit_code"]==d["log"]["error_count"]==0
    _,_,evidence=load_stations()
    assert evidence==read(SHELL/"station_receipts.json")["evidence"]
    evaluate,_,_,contract=factory_replay()
    assert evaluate(evidence)==read(SHELL/"factory_checks.json")
    assert saved["m1"]==read(SHELL/"summary.json")
    assert saved["offline_build"]==local_checks()
    assert saved["m1_sensitivity"]==read(SHELL/"sensitivity.json")
    assert saved["global_transfer_check"]==global_transfer_check()
    assert len(rows_from(SHELL/"new_balance_by_step.csv"))==42
    assert len(rows_from(SHELL/"nominal_sensitivity.csv"))==len(rows_from(SHELL/"contact_facets.csv"))==57
    assert saved["protected"]==read(HERE/"protected_inputs.json")==locked_check()
    records,archive,rollup=process_ledger()
    assert len(records)==17 and len(archive)==len(rows_from(HERE/"wlb_receipts.csv"))
    for k in ("job_count","errors","warnings","samples","archived_files","archived_bytes","peak_simultaneous_solver_jobs"):
        assert rollup[k]==saved["execution"][k]
    status=preflight()
    assert not status["guard"]["observed"] and status["storage"]["pending"]==0
    print("VERIFIED",len(files),"manifest entries,",n,"false fields, zero markers, zero residuals.",flush=True)
    for filename in ["SHA256SUMS","v5_native_cae_summary.json","v5_native_cae_report.md","m1_10of10_stations.csv","v5_comparison.csv"]:
        print(sha(HERE/filename),filename,flush=True)


def pressure_location(result,model,k,expected):
    """Bound the location by a contact facet; do not infer integration point coordinates."""
    from IntelligentDesignEngine.deep_span.m4_submodel import rst_audit as ra
    contact=[e for e,typ in zip(result.mesh.elem,result.mesh.etype) if typ==174 and e[2]==1]
    ids=[e[8] for e in contact]
    nums,values,_=result.element_solution_data(k,"EMS")
    ii=ra._indices(nums,ids)
    a=np.array([values[j][:4] if values[j] is not None else np.zeros(4) for j in ii],dtype=float)
    row,corner=np.unravel_index(a.argmax(),a.shape)
    assert np.isfinite(a).all() and abs(a[row,corner]-expected)<1e-6
    nums,flags,_=result.element_solution_data(k,"EMN")
    which=ra._indices(nums,[ids[row]])[0]
    status=flags[which][:4]
    nodes=np.array(contact[row][10:14],dtype=int)
    assert len(nodes)==4 and min(nodes)>0 and max(nodes)<=len(model.nodes)
    xyz=model.nodes[nodes-1].mean(axis=0)
    return dict(max_contact_pressure_mpa=a[row,corner],contact_element=ids[row],output_index=corner+1,
                contact_status=status[corner],facet_center_x_mm=xyz[0],facet_center_y_mm=xyz[1],facet_center_z_mm=xyz[2])


def sensitivity():
    """Audit the fixed nominal mask against two other distances on exactly the same load sets."""
    from ansys.mapdl import reader
    from IntelligentDesignEngine.deep_span.m4_submodel import rst_audit as ra,evidence
    from IntelligentDesignEngine.deep_span.m4_submodel.shell_geometry import geometry_for
    guard_previous()
    preflight()
    jobs=[(st,scenario,r) for st,scenario,r,_,_ in legacy_records()]
    jobs += [(st,sc,read(WORK/"inputs"/m1_case_name(st,sc)/"inputs.json"))
             for st in STATIONS for sc in ("working","proof105")]
    assert len(jobs)==19
    rows,contact=[],[]
    for st,scenario,rec in jobs:
        job=rec["job"]
        doc=read(SHELL/st.lower()/scenario/"evidence.json")
        p=Path(doc["launch"]["workdir"])/(job+".rst")
        assert doc["job"]==job and sha(p)==doc["results"]["binary"]["rst_sha256"]
        model=geometry_for(evidence.joint_from_dict(rec["joint"]))
        regions=flange_regions(model)
        rst=reader.read_binary(str(p))
        assert len(rst.time_values)==3
        for step,c in enumerate(doc["results"]["independent"]["clamp"]):
            spot=pressure_location(rst,model,step,c["max_pressure_mpa"])
            contact.append(dict(station_id=st,scenario=scenario,job=job,step=step+1,**spot,engineering_release=False))
        tensor=list(ra._tensors(rst,1,model))
        plate=doc["results"]["flanges"][1]
        for alpha in (.5,1.,1.5):
            chosen,areas=[],[]
            counts=[0,0]
            for side,g in regions.items():
                t=g["t"]
                d=g["dist"]
                valid=(d[:,0]>=alpha*t)&(d[:,1]>=alpha*t)&(d[:,2]>=.5*t)
                if alpha==1:
                    assert np.array_equal(valid,g["valid"])
                counts[0]+=int(valid.sum())
                counts[1]+=len(valid)
                areas.append(g["areas"][valid].sum()/g["areas"].sum())
                if not valid.any():
                    continue
                for face,raw in tensor:
                    _,vm=ra._invariants(np.mean(raw[g["el"]],axis=1))
                    i=int(np.argmax(np.where(valid,vm,-np.inf)))
                    if alpha==1:
                        orig=next(r for r in plate["by_plate_and_surface"] if r["side"]==side and r["face"]==face)
                        assert abs(vm[i]-orig["nominal_mpa"])<1e-7
                        assert orig["nominal_location"]["element"]==g["el"][i]+1
                    chosen.append(dict(nominal_indicator_mpa=vm[i],side=side,surface=face,element=g["el"][i]+1))
            best=max(chosen,key=lambda x:x["nominal_indicator_mpa"]) if chosen else dict(nominal_indicator_mpa=None,side=None,surface=None,element=None)
            if alpha==1:
                assert abs(best["nominal_indicator_mpa"]-plate["nominal_mpa"])<1e-7
            rows.append(dict(station_id=st,scenario=scenario,job=job,plate_t_mm=t,washer_and_join_distance_in_t=alpha,
                free_edge_distance_in_t=.5,retained_elements=counts[0],plate_elements=counts[1],
                min_side_area_fraction=min(areas),max_side_area_fraction=max(areas),**best,
                raw_corner_peak_mpa=plate["peak_mpa"],primary_mask=alpha==1.,engineering_release=False))
        print("MASK",job,[round(float(r["nominal_indicator_mpa"]),4) if r["nominal_indicator_mpa"] is not None else None
                          for r in rows[-3:]],flush=True)
        del rst,model,regions,raw,tensor
        gc.collect()
    assert len(rows)==len(contact)==57
    table(SHELL/"nominal_sensitivity.csv",rows)
    table(SHELL/"contact_facets.csv",contact)
    summary=[]
    for st in sorted(STATIONS+OLD):
        rr=[r for r in rows if r["station_id"]==st]
        def upper(a):
            return max((r["nominal_indicator_mpa"] for r in rr
                        if r["washer_and_join_distance_in_t"]==a and r["nominal_indicator_mpa"] is not None),default=None)
        pressure=max((r for r in contact if r["station_id"]==st and r["step"]==2),key=lambda r:r["max_contact_pressure_mpa"])
        assert upper(.5)>=upper(1.) and (upper(1.5) is None or upper(1.)>=upper(1.5))
        summary.append(dict(station_id=st,half_t_mpa=upper(.5),one_t_mpa=upper(1.),one_half_t_mpa=upper(1.5),
                            loaded_contact_mpa=pressure["max_contact_pressure_mpa"],loaded_contact_job=pressure["job"],
                            loaded_contact_element=pressure["contact_element"],engineering_release=False))
    item=dict(stations=summary,
         max_loaded_pressure=max(summary,key=lambda x:x["loaded_contact_mpa"]),all_point_pressure=max(contact,key=lambda x:x["max_contact_pressure_mpa"]),
         fixed_primary="1.0t washer and joint, 0.5t edge. Stress tensor averaged within each element before VM",
         pressure_location="CONTA174 detection output and undeformed facet centroid, real set 1 only",
         empty_mask_count=sum(not r["retained_elements"] for r in rows),engineering_release=False)
    dump(SHELL/"sensitivity.json",item)
    print("PRESSURE",item["max_loaded_pressure"],flush=True)


def sensitivity_report():
    data=read(SHELL/"sensitivity.json")
    peak=data["max_loaded_pressure"]
    cycle=data["all_point_pressure"]
    lines=["### 名义区取样敏感性与接触压力","",
        "按同一批 RST 重新读取加载步。自由边排除距离固定在 0.5t，仅改变垫圈外缘和弦杆或肋板共节点的排除距离。每列独立取本站加载步包络，主表固定采用 1.0t。空区域不赋零。","",
        "|站号|0.5t / MPa|1.0t / MPa|1.5t / MPa|配对面最大接触压力 / MPa|",
        "|---|---:|---:|---:|---:|"]
    for r in data["stations"]:
        cells="|".join(f'{r[k]:.4f}' if r[k] is not None else "无样本" for k in ("half_t_mpa","one_t_mpa","one_half_t_mpa","loaded_contact_mpa"))
        lines.append(f'|{r["station_id"]}|{cells}|')
    lines.extend(["",
        f'加载步最大接触压力为 {peak["loaded_contact_mpa"]:.3f} MPa，出现在 {peak["loaded_contact_job"]} 的 CONTA174 单元 {peak["loaded_contact_element"]}。该值是接触法向压力，与壳面 Von Mises 应力的含义不同，不能直接作为材料屈服判据。接触峰值和名义区对网格、预紧和选区的敏感性限制了局部强度推断。',"",
        f'包括预紧和回卸在内的最大接触压力为 {cycle["max_contact_pressure_mpa"]:.3f} MPa，来自 {cycle["job"]} 第 {cycle["step"]} 步。25 mm 法兰的远区取样面积较小，P00975 与 P01011 采用 0.5t 时的名义指标接近 1.0t 的两倍，读图时应保留这一敏感性。',"",
        "详见 [取样敏感性](m1_submodel_10of10/nominal_sensitivity.csv) 和 [接触单元位置](m1_submodel_10of10/contact_facets.csv)。接触位置提供未变形单元中心作索引，不将中心当成压力检测点。",""])
    return lines


def phase_balance():
    """Keep the unloaded constraints separate from the load and matched tare."""
    lines=[]
    for st in STATIONS:
        for sc in ("working","proof105"):
            d=read(SHELL/st.lower()/sc/"evidence.json")
            for cut in d["results"]["cuts"]:
                a=np.array(cut["fsum_cuts"],dtype=float)
                net=np.abs(cut["fsum_total"])
                nf,nm=max(net[:3]),max(net[3:])
                df,dm=abs(a[:,:3]).max(),abs(a[:,3:]).max()
                assert math.isclose(nf/df,cut["fsum_relative_force"])
                assert math.isclose(nm/dm,cut["fsum_relative_moment"])
                assert len(cut["fsum_total"])==6 and len(a)==2
                lines.append(dict(station_id=st,job=d["job"],step=cut["step"],max_force_imbalance_n=nf,
                    reference_force_n=df,max_moment_imbalance_nmm=nm,reference_moment_nmm=dm,
                    relative_force=nf/df,relative_moment=nm/dm,rf_x_plus_u_force=cut["rf_relative_force"],
                    rf_x_plus_u_moment=cut["rf_relative_moment"],engineering_release=False))
    assert len(lines)==42
    table(SHELL/"new_balance_by_step.csv",lines)
    report={}
    for i,stage in enumerate(("preload","load","matched_tare"),1):
        phase=[r for r in lines if r["step"]==i]
        worst=max(phase,key=lambda r:r["relative_moment"])
        report[stage]=dict(peak_relative_moment_row=worst,
            max_fsum_relative_force=max(r["relative_force"] for r in phase),
            max_fsum_relative_moment=worst["relative_moment"],at_or_above_1e_minus4_count=sum(r["relative_moment"]>=1e-4 for r in phase),
            max_rf_relative_moment=max(r["rf_x_plus_u_moment"] for r in phase),engineering_release=False)
    assert max(r["relative_force"] for r in lines)<1e-4
    assert max(r["relative_moment"] for r in lines if r["step"]!=1)<1e-4
    return _to_plain(report)


def local_checks():
    """Record immutable evidence of an isolated offline app build and full smoke run."""
    parent=WORK/"checks"
    passed=[]
    for f in sorted(parent.glob("wpf_full_*/staging.json")):
        item=read(f)
        if len(item["jobs"])==4 and all(j["exit_code"]==0 for j in item["jobs"]):
            passed.append((f,item))
    assert passed
    f,record=passed[-1]
    assert f.parent.name==record["staging_dir"]
    assert record["matching_inputs"] and record["offline_cad"] and record["offline_m4"]
    assert [j["action"] for j in record["jobs"]]==["restore","app","tests","regression"]
    for job in record["jobs"]:
        assert job["sha256"]==sha(f.parent/(job["action"]+".txt"))
        if job["action"] in ("app","tests"):
            assert job["errors"]==job["warnings"]==0
    for name in ("LlmWpfPrototype/LlmWpfPrototype.csproj","Tests/RagEntryChecks/Program.cs",
                 "Tests/RagEntryChecks/RagEntryChecks.csproj","LlmWpfPrototype/MainWindow.xaml"):
        assert sha(ROOT/name)==sha(f.parent/"src"/name)
    fixtures=list((ROOT/"ThesisExperiments/Ch3_DataFoundation/db_snapshot").glob("*.csv"))
    assert len(fixtures)==6 and all(sha(t)==sha(f.parent/"src"/t.relative_to(ROOT)) for t in fixtures)
    checks=read(HERE/"offline_storage_checks.json")
    older=Path(read(V42)["run_dir"])/"offline_checks.json"
    original=read(older)
    duplicate=ROOT/"LlmWpfPrototype/.build_out/publish/LlmWpfPrototype/win-x64/Research/Paired/Solver/recheck.py"
    code=ROOT/"LlmWpfPrototype/Research/Paired/Solver/recheck.py"
    assert sha(duplicate)==sha(code)
    assert checks["passed"]==original["passed"]==35 and checks["tests"]==original["total"]==36
    assert [k for t in checks["suites"] for k in t["failures"]]==["test_direct_solver_inventory"]
    assert all(k in older.read_text("utf8") for k in ["test_direct_solver_inventory","run_step1_pigp_v4.py","recheck.py"])
    extra=ROOT/"ThesisExperiments/Ch5_CrossSectionDesign/run_step1_pigp_v4.py"
    assert {x["sha256"] for t in checks["suites"] for x in t["inventory_diff"]}=={sha(duplicate),sha(extra)}
    return dict(staging=record,staging_receipt_sha256=sha(f),fixture_files=len(fixtures),app_output_isolated=True,
                initial_incomplete_fixture_attempts=["Stage 23 lacked the six db_snapshot CSVs in an isolated copy.",
                    "A second isolated copy passed Stage 23 and lacked the Stage 30 norms catalog. The full input copy includes the catalog and knowledge ledger."],
                inventory_diff_previously_reported=True,prior_storage_log_sha256=sha(older),published_duplicate_equals_source=True,
                published_duplicate_sha256=sha(duplicate),engineering_release=False)


def diagnostics(data):
    phases=data["contact_equilibrium"]
    check=data["offline_build"]["staging"]
    records=phases["preload"]["peak_relative_moment_row"]
    legacy=data["m1"]["quality"]["maxima"]["old_loaded_and_tare"]
    lines=["### 载荷步平衡明细","",
      "|新增作业载荷步|最大相对力差|最大相对矩差|按变形坐标复核的最大相对矩差|相对矩差 ≥ 10⁻⁴ 的作业数|",
      "|---|---:|---:|---:|---:|"]
    for label,k in (("预紧","preload"),("加载","load"),("配套空载","matched_tare")):
        r=phases[k]
        lines.append(f'|{label}|{r["max_fsum_relative_force"]:.6g}|{r["max_fsum_relative_moment"]:.6g}|{r["max_rf_relative_moment"]:.6g}|{r["at_or_above_1e_minus4_count"]} / 14|')
    lines.extend(["",
        f'预紧步相对矩差最大的是 {records["job"]}。该步净矩的最大分量为 {records["max_moment_imbalance_nmm"]:.6f} N·mm，单侧归一基准为 {records["reference_moment_nmm"]:.6f} N·mm。旧批次加载与配套空载最大 FSUM 相对力、矩差分别为 {legacy["fsum_rel_force"]["value"]:.5g} 和 {legacy["fsum_rel_moment"]["value"]:.5g}。新作业加载、配套空载均小于 10⁻⁴，预紧步和旧批次没有全部达到此值。见 [分步核验](m1_submodel_10of10/new_balance_by_step.csv)。',"",
        f'在 E 盘隔离副本中，使用 {check["local_packages"]} 个本机包和 {check["compared_files"]} 个核对过的输入文件。主程序及测试项目均为 0 警告、0 错误。前两轮隔离副本分别缺少第 23 阶段的数据库快照与第 30 阶段的规范目录。补齐原六份 CSV、规范目录和知识库凭据后，全量 RagEntryChecks 离线运行退出码为 {check["jobs"][-1]["exit_code"]}。未覆盖原程序、配置与构建输出。',""])
    return lines


def global_transfer_check():
    fields=[]
    for st in STATIONS:
        for scenario in ("working","proof105"):
            job=m1_case_name(st,scenario)
            dest=SHELL/st.lower()/scenario
            d=read(dest/"evidence.json")
            src=WORK/"inputs"/job
            folder=WORK/job
            assert d["inputs_sha256"]==sha(src/"inputs.json")
            assert d["field_table_sha256"]==sha(src/"global_fields.csv")
            assert d["launch"]["summary_sha256"]==sha(dest/"results_summary.txt")
            assert d["launch"]["err_sha256"]==sha(dest/(job+".err"))
            assert d["launch"]["cuts_sha256"]==sha(folder/"cut_check.txt")
            assert d["launch"]["completed_substeps"]=={"1":4,"2":4,"3":4}
            assert d["launch"]["warning_count"]==1 and "PRETS179 element maintains its original orientation" in (
                    dest/(job+".err")).read_text("ascii",errors="replace")
            assert len(d["source"]["states"])==2 and d["source"]["native_rst_verified"]
            assert len(rows_from(dest/"cut_check.csv"))==18
            fields.extend(d["source"]["states"])
    return dict(state_records=len(fields),max_field_translation_mm=max(r["max_abs_field_difference_mm"] for r in fields),
                max_field_rotation_rad=max(r["max_abs_field_difference_rad"] for r in fields),
                states=sorted({r["load_case_id"] for r in fields}),source="recovered field checked against V4 RST",
                contact_steps=42,contact_substeps=168,engineering_release=False)

# END_MODULE

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "frame", "frame-audit", "frame-publish", "shell-prepare",
                                         "shell", "shell-audit", "shell-batch", "legacy", "factory-preview", "factory",
                                         "storage-checks","ledger-preview","paired","sensitivity","final","verify"])
    parser.add_argument("target", nargs="?")
    parser.add_argument("--np", type=int, required=True, choices=[2])
    args = parser.parse_args()
    if args.action == "prepare":
        print(preflight())
        for key in BRIDGES:
            x, spec, data, g, original, raw, checks = frame_input(key)
            print(key, checks["load_check"], checks["fsum_nodes"], len(raw), digest(raw), flush=True)
            del data, original, raw, spec, x, g
            gc.collect()
    elif args.action == "frame":
        solve_frame(args.target)
    elif args.action == "frame-audit":
        audit_frame(args.target)
    elif args.action == "frame-publish":
        publish_frame(args.target)
    elif args.action == "shell-prepare":
        prepare_shell()
    elif args.action in ("shell","shell-audit"):
        shell_run(args.target,solve=args.action=="shell")
    elif args.action=="shell-batch":
        all_shells()
    elif args.action=="legacy":
        legacy_audit()
    elif args.action=="factory-preview":
        factory_replay()
    elif args.action=="factory":
        build_factory()
    elif args.action=="storage-checks":
        storage_checks()
    elif args.action=="ledger-preview":
        process_ledger(recheck=False,strict=False)
    elif args.action=="sensitivity":
        sensitivity()
    elif args.action=="paired":
        doc="\n".join(frame_report(paired_summaries()))
        assert not find_vendor_markers(doc,extra_forbidden=(ROOT.name,))
        print("FRAME REPORT",len(doc),"characters ready")
    elif args.action=="final":
        assemble()
    elif args.action=="verify":
        verify_package()
