"""End-to-end BridgeCar-Bench experiment and fail-closed binary replay.

Only this module can launch MAPDL. The online-only transport knows nothing about
the solver. Replaying a run neither starts an executable nor discovers credentials.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import subprocess
import sys
import time
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import ROOT as REPO
from . import _step2b_fem as fem
from . import step3_baselines as arms
from . import triad_closed_loop as triad
from . import whole_vehicle_diagnostics as diagnostics
from .llm_adapter import strict_loads
from .live_llm_provider import (ROOT, MODEL, IntegrityError, check_public, digest, encode,
                                sha, smoke, write_atomic)

HEAD = "7cef70cd7a417dffe32c9bd222f91223ab215f4c"
DOCS = REPO/"docs"
STORAGE = REPO/"LlmWpfPrototype"/"Research"/"Storage"
SOLVES = ROOT/"ansys"
EVIDENCE = DOCS/"wave5_step3_benchmark_evidence.json"
REPORT = DOCS/"wave5_step3_benchmark_report.md"
V2 = DOCS/"wave5_step2b_closed_loop_evidence.json"


def require(ok, message):
    if not ok:
        raise IntegrityError(message)


def read_json(path):
    raw = path.read_bytes()
    check_public(raw)
    return strict_loads(raw.decode("utf-8"))


def check_baseline():
    for args, expected in ((["rev-parse", "HEAD"], HEAD), (["diff", "--stat", "HEAD"], "")):
        proc = subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=True)
        require(proc.stdout.decode("utf-8").strip() == expected, "baseline changed")


@lru_cache(None)
def storage():
    sys.path.insert(0, str(STORAGE))
    try:
        import archive_results as archive
        require(Path(archive.__file__).resolve() == STORAGE/"archive_results.py"
                and Path(archive.nt.__file__).resolve() == STORAGE/"ntfs_archive.py", "foreign archive")
        return archive
    finally:
        sys.path.pop(0)


def isolated_env(scratch):
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PROGRAMDATA", "PROGRAMFILES",
               "PROGRAMFILES(X86)", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "USERNAME",
               "HOMEDRIVE", "HOMEPATH", "SYSTEMDRIVE", "COMPUTERNAME", "NUMBER_OF_PROCESSORS",
               "PATHEXT", "PROCESSOR_ARCHITECTURE", "AWP_ROOT180", "ANSYS180_DIR",
               "ANSYSLIC_DIR", "ANSYSLMD_LICENSE_FILE", "ANSYSLI_SERVERS", "ANSYS_SYSDIR")
    env = {name: os.environ[name] for name in allowed if name in os.environ}
    env.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_SCRATCH"), str(scratch)))
    return env


def _archive_cli(*args):
    cmd = [str(fem.PYTHON), "-I", "-B", "-S", "-X", "utf8", str(STORAGE/"archive_results.py"), *args]
    proc = subprocess.run(cmd, cwd=REPO, env=isolated_env(ROOT), capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    reply = strict_loads(proc.stdout.decode())
    if proc.returncode and not reply.get("case_pending"):
        raise IntegrityError("archive registration failed: " + str(reply.get("errors", [])[:1]))
    return reply


def _implementation():
    engine = Path(__file__).parent
    return {p.as_posix(): fem.file_sha(engine / p) for p in map(Path, (
        "live_llm_provider.py", "step3_baselines.py", "step3_benchmark_runner.py",
        "step3_stats.py", "_step3_publication.py", "run_step3_benchmark.py",
        "tests/test_step3_benchmark.py"))}


def _require_new_root():
    archive = storage()
    archive.nt.check_volume("E:\\", archive.nt.SOURCE)
    require(ROOT.parent == archive.RUNS, "wrong solve root")
    archive.nt.real_directory(SOLVES, create=True)
    require(Path(sys.executable) == fem.PYTHON and fem.EXE.is_file(), "expected project Python and ANSYS 18.0")
    status = _archive_cli("--status")
    require(Path(status["runs"]) == ROOT.parent, "wrong storage volume")


def _launch(folder, skeleton, mesh):
    """One parameterized Step 2B deck, with the original 11 loads and separate LC2 preload."""
    require(folder.parent == SOLVES and not os.path.lexists(folder)
            and re.fullmatch(r"L[124]_0[12]_[0-9a-f]{20}_\d{2}", folder.name), "invalid solve path")
    folder.mkdir()
    storage().nt.real_directory(folder)
    scratch = folder/"scratch"
    scratch.mkdir()
    fem._create(folder/"frame.inp", fem.apdl(skeleton, mesh))
    fem._create(folder/"skeleton.json", skeleton.to_json().encode())
    command = [str(fem.EXE), "-b", "-p", "ansys", "-np", "2", "-smp", "-s", "noread",
               "-dir", str(folder), "-j", "frame", "-i", str(folder/"frame.inp"), "-o", str(folder/"frame.out")]
    print("MAPDL 18.0", folder.name, flush=True)
    proc = subprocess.run(command, cwd=folder, env=isolated_env(scratch), stdin=subprocess.DEVNULL,
                          capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    launch = dict(command=command, exit_code=proc.returncode, exe_sha256=fem.file_sha(fem.EXE),
                  lc10_floor_pct=3., workdir=str(folder), input_sha256=fem.file_sha(folder/"frame.inp"),
                  engineering_release=False)
    fem._create(folder/"launch.json", encode(launch))
    return proc.returncode


def _unstarted(folder):
    launch = folder/"launch.json"
    log = folder/"frame.out"
    return (launch.is_file() and log.is_file() and read_json(launch)["exit_code"] == 7
            and "ANSYS license not available" in log.read_text("ascii", errors="replace")
            and not any(folder.glob("*.rst")) and not os.path.lexists(folder/"frame.lock"))


def _folder(case, skeleton, model, live):
    stem = case.case_id + "_" + skeleton.skeleton_sha256[:20]
    for i in range(20):
        path = SOLVES/f"{stem}_{i:02d}"
        if os.path.lexists(path):
            storage().nt.real_directory(path)
            if _unstarted(path):
                continue
            return path
        require(live, "missing batch " + path.name)
        _require_new_root()
        if _launch(path, skeleton, model) == 0:
            return path
        require(_unstarted(path), "non-retriable MAPDL exit in " + path.name)
        time.sleep(min(60, 5*(i+1)))
    raise IntegrityError("ANSYS license unavailable before PREP7")


def _archive_record(path):
    ar = storage()
    ar.nt.check_drives()
    slot = Path(os.readlink(path)).stem
    target = ar._slot_path(slot, path.suffix)
    ar.nt.confirm_link(path, target)
    record = ar._json(ar.REGISTRY/slot[:2]/(slot+".json"))
    ticket = ar.DONE/(ar._key(record)+".json")
    require(ar._json(ticket) == record and record["slot"] == slot and record["source"] == str(path)
            and record["kind"] == "parametric" and record["bytes"] == path.stat().st_size
            and fem.file_sha(path) == record["sha256"], "WLB ticket or original path mismatch")
    return {"file": path.name, "ticket": ticket.name, "sha256": record["sha256"],
            "bytes": record["bytes"], "slot": slot, "readback": True}


def _metadata(folder, receipt, cases, modal):
    """Real APDL parametric audit plus an independent Step 3 binary gate before archive."""
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["case", "set", "SENE_Nmm", "USUM_mm", "Fx_N", "Fy_N", "Fz_N",
                     "Mx_Nmm", "My_Nmm", "Mz_Nmm"])
    for tag, row in cases.items():
        r = row["metrics"]
        writer.writerow([tag, r["rst_set"], r["sene_nmm"], r["max_usum_mm"], *r["residual_n_nmm"]])
    csv_data = stream.getvalue().encode()
    audit = dict(ok=True, ansys_errors=receipt["error_count"], ansys_warnings=receipt["warning_count"],
                 job="frame", kind="parametric", engineering_release=False, deck="Step 2B FE parameterization",
                 exported_results={"frame": "modal", "static11": "/COPY,frame,rst,,static11,rst",
                                   "preload": "/COPY,frame,rst,,preload,rst"},
                 metrics_sha256=sha(csv_data), frequencies_hz=modal["frequencies_hz"],
                 receipt_sha256=receipt["receipt_sha256"], files_sha256=receipt["files_sha256"])
    return {"metrics.csv": csv_data, "apdl_audit.json": encode(audit), "audit.json": encode(receipt)}


def _submit(folder, receipt, cases, modal, live):
    """Register all large binaries, including the separately named /COPY result sets.

    Parameterized exports share the actual solver log; each stem gets an exact byte
    copy, bound to the single launch in the audit. No fabricated second launch.
    """
    ar = storage()
    meta = _metadata(folder, receipt, cases, modal)
    for stem in ("static11", "preload"):
        src = folder/(stem+".rst")
        if src.stat().st_size >= ar.nt.MIN_BYTES:
            meta[stem+".out"] = (folder/"frame.out").read_bytes()
    for name, data in meta.items():
        path = folder/name
        if live and not os.path.lexists(path):
            fem._create(path, data)
        ar.nt.plain(path)
        require(path.read_bytes() == data, "altered parameterized audit or native log")
    files = [p for p in sorted(folder.iterdir()) if p.suffix in ar.nt.FORMATS
             and p.stat().st_size >= ar.nt.MIN_BYTES]
    require(all(p.stem in {"frame", "static11", "preload"} for p in files), "unmapped binary")
    for job in sorted({p.stem for p in files}):
        ar._check_case(folder, job, "parametric")
        local = [p for p in files if p.stem == job and not p.is_symlink()]
        if live and local and not (folder/"archive.json").exists():
            reply = _archive_cli("--submit", str(folder), job, "parametric")
            require(reply["case_registered"] == len(local) and not reply["case_unconfirmed"],
                    "unregistered binary")
            if reply["case_pending"]:
                print("WLB pending", folder.name, reply["case_pending"], flush=True)
    records = []
    for p in files:
        if p.is_symlink():
            record = _archive_record(p)
        else:
            entries = [(item, ar._json(item)) for item in ar.PENDING.glob("*.json")]
            matches = [(item, entry) for item, entry in entries if entry["source"] == str(p)]
            require(len(matches) == 1, "binary not registered with WLB")
            item, entry = matches[0]
            require(item.stem == ar._key(entry) and entry["sha256"] == fem.file_sha(p), "pending mismatch")
            record = dict(file=p.name, ticket=item.name, bytes=entry["bytes"],
                          sha256=entry["sha256"], pending=True, readback=False)
        if p.name in receipt["files_sha256"]:
            require(record["sha256"] == receipt["files_sha256"][p.name], "archived RST hash mismatch")
        records.append(record)
    register = dict(files=records, pending=sum(bool(x.get("pending")) for x in records),
                    receipt_sha256=receipt["receipt_sha256"], engineering_release=False)
    saved = folder/"archive.json"
    if live and not saved.exists():
        fem._create(saved, encode(register))
    require(read_json(saved) == register, "archive register mismatch")
    return register



def v180_materials(path, binary):
    """Decode v180 constant MP data from the bytes, never from the input deck.

    The installed legacy reader starts the second 159-word record at 158.
    Verify record shape, IDs, offsets, reciprocal Poisson data and scalar values
    independently before passing the mesh view to the original Step 2B checker.
    """
    import struct
    hdr = binary._geometry_header
    n, base = int(hdr["nummat"]), int(hdr["ptrMAT"])
    table = binary.read_record(base)
    require(hdr["nMatProp"] == 0 and hdr["matsiz"] == 200 and 1 <= n <= 6
            and len(table) == 5+159*n and list(table[:3]) == [-101, 3, len(table)],
            "unknown v180 material pointer layout")
    data = {}
    offsets = set()
    with path.open("rb") as fh:
        for i in range(n):
            record = table[3+159*i:3+159*(i+1)]
            index = int(record[0])
            require(index == i+1, "unexpected native material ID")
            values = {}
            for field, j in (("EX", 1), ("NUXY", 4), ("DENS", 13), ("PRXY", 28)):
                ptr = int(record[j])
                require(ptr >= len(table)+3 and ptr not in offsets
                        and (base+ptr+204)*4 <= path.stat().st_size, "material pointer out of range")
                offsets.add(ptr)
                fh.seek((base+ptr+202)*4)
                values[field], = struct.unpack("<d", fh.read(8))
            require(all(math.isfinite(v) and v > 0 for v in values.values())
                    and values["PRXY"] == values["NUXY"] < .5, "invalid native isotropic material")
            data[index] = values
    return data


def _binary_results(folder, model, sk, live):
    """Read original E: paths including only archive links with matching local and WLB receipts."""
    from ansys.mapdl import reader
    ar = storage()
    ar.nt.real_directory(folder)
    for name in fem.FILES:
        path = folder/name
        if path.is_symlink():
            require(path.suffix == ".rst", "unrecognized evidence link")
            _archive_record(path)
        else:
            ar.nt.plain(path)
    hashes = {name: fem.file_sha(folder/name) for name in fem.FILES}
    if not live or (folder/"audit.json").exists():
        require(read_json(folder/"audit.json")["files_sha256"] == hashes, "binary provenance mismatch")
    log = fem.check_log(folder)
    launch = read_json(folder/"launch.json")
    require(launch["lc10_floor_pct"] == 3. and launch["exe_sha256"] == fem.file_sha(fem.EXE)
            and (folder/"frame.inp").read_bytes() == fem.apdl(sk, model)
            and (folder/"skeleton.json").read_bytes() == sk.to_json().encode(), "deck or v180 mismatch")
    rst, preload, modes = [reader.read_binary(str(folder/name))
                           for name in ("static11.rst", "preload.rst", "frame.rst")]
    from types import SimpleNamespace
    materials = []
    for binary, name in zip((rst, preload, modes), ("static11.rst", "preload.rst", "frame.rst")):
        readback = v180_materials(folder/name, binary)
        materials.append(readback)
        fem._check_mesh(SimpleNamespace(materials=readback, mesh=binary.mesh,
                                        section_data=binary.section_data), model, sk)
    require(materials[0] == materials[1] == materials[2], "mixed batch material records")
    require(np.array_equal(rst.time_values, np.arange(1, 12))
            and np.array_equal(preload.time_values, [1.]), "missing native RST sets")
    count = len(model.beams) + len(model.shells)
    energies = np.loadtxt(folder/"sene.txt")
    require(energies.shape == (11*count, 3)
            and np.array_equal(energies[:, 0], np.repeat(np.arange(1, 12), count))
            and np.array_equal(energies[:, 1], np.tile(np.arange(1, count+1), 11)), "SENE table")
    by_id = {lc: fem._read_static(rst, model, sk, i, energies[i*count:(i+1)*count, 2])
             for i, lc in enumerate(fem.ORDER)}
    cases = {f"LC{i}": by_id[i] for i in range(1, 12)}
    diff = float(abs(fem._read_dof(preload, 0, model) - cases["LC2"]["displacement"]).max())
    require(diff < 1.e-5, "LC2 mismatch")
    modal = fem._read_modes(modes, model, sk, folder/"freq.txt")
    modal.update(preload_max_diff_mm=diff, preload_rst_sha256=hashes["preload.rst"])
    rows = [case["metrics"] for case in cases.values()]
    residual = np.array([row["residual_n_nmm"] for row in rows])
    receipt = dict(**log, case_id=folder.name, root=str(SOLVES), skeleton_sha256=sk.skeleton_sha256,
                   contract_sha256=sk.contract_sha256, files_sha256=hashes,
                   rst_sha256=hashes["static11.rst"], modal_rst_sha256=hashes["frame.rst"],
                   preload_rst_sha256=hashes["preload.rst"], static_set_order=list(fem.ORDER), case_count=11,
                   element_count=dict(beam188=len(model.beams), shell181=len(model.shells),
                                      mass21=len(fem.added_mass(sk))), coupled_node_pairs=len(model.pairs),
                   max_force_residual_n=float(abs(residual[:, :3]).max()),
                   max_moment_residual_nmm=float(abs(residual[:, 3:]).max()),
                   max_usum_mm=max(row["max_usum_mm"] for row in rows), f1_hz=modal["f1_hz"],
                   static_metrics_sha256=digest(rows), modal_sha256=digest(modal),
                   badge="ANSYS_VERIFIED", engineering_release=False)
    receipt["receipt_sha256"] = digest(receipt)
    check_receipt(receipt, modal)
    return fem.VerifiedBatch(receipt, cases, modal)


def check_receipt(receipt, modal):
    require(receipt["error_count"] == receipt["warning_count"] == receipt["exit_code"] == 0
            and receipt["badge"] == "ANSYS_VERIFIED" and receipt["solver"] == "ANSYS 18.0"
            and receipt["engineering_release"] is False and receipt["case_count"] == 11
            and receipt["static_set_order"] == list(fem.ORDER) and len(modal["modes"]) == 6
            and receipt["max_force_residual_n"] < .01 and receipt["max_moment_residual_nmm"] < 2
            and 0 < receipt["max_usum_mm"] < 500 and receipt["modal_sha256"] == digest(modal)
            and receipt["receipt_sha256"] == digest({k: v for k, v in receipt.items() if k != "receipt_sha256"}),
            "invalid ANSYS gate")


@lru_cache(None)
def prior_jobs():
    return strict_loads(V2.read_text("utf-8"))["jobs"]


def verify_batch(case, ledger, *, live):
    sk = ledger.final.skeleton
    contract = ledger.contract
    require(ledger.converged and sk.contract_sha256 == contract.sha256, "unaccepted physical input")
    for key, job in prior_jobs().items():
        if (case.case_id in ("L1_01", "L4_01") and key.startswith(case.case_id+"_")
                and job["skeleton_sha256"] == sk.skeleton_sha256):
            report = diagnostics.replay_ansys_11case_diagnostics(sk, contract, fem.ROOT/job["case_id"])
            require(report.receipt == job, "different Step 2B receipt")
            check_receipt(report.receipt, report.modal)
            return report, dict(step2b=key, sealed=True, files=[])
    model = fem.mesh(sk, contract, lc10_floor_pct=3.)
    with fem._lock():
        folder = _folder(case, sk, model, live)
        batch = _binary_results(folder, model, sk, live)
        report = diagnostics._report(sk, contract, verified=batch, model=model)
        report.verify_binding(sk, contract)
        verdict = triad.RedTeamCritic(contract, ledger.receipt, ledger.locked_specs).review(sk, report)
        require(verdict["status"] in (triad.ACCEPT, triad.REJECT), "physical review unavailable")
        register = _submit(folder, batch.receipt, batch.cases, batch.modal, live)
    return report, register


def physical_summary(ledger, report, archive):
    card = ledger.final
    report.verify_binding(card.skeleton, ledger.contract)
    verdict = triad.RedTeamCritic(ledger.contract, ledger.receipt, ledger.locked_specs).review(card.skeleton, report)
    audit = diagnostics.audit_whole_vehicle(card.skeleton, ledger.contract, report)
    return dict(receipt=report.receipt, archive=archive, design=card.skeleton.design,
                critic=verdict["status"], violations=verdict["violations"],
                passed=bool(verdict["status"] == triad.ACCEPT and audit["passed"]),
                critical=report.governing_constraint, critical_case=report.governing_load_case,
                fast_f1_hz=card.report.f1_hz, modal=report.modal, margins=audit["margins"],
                wheel_kn=audit["wheel_max_kn"], kq=audit["kq"], mass_kg=audit["mass_kg"],
                clearance_mm=audit["clearance_mm"], stress_utilization=audit["stress_utilization"],
                buckling_utilization=audit["buckling_utilization"],
                cases={k: {name: v[name] for name in (
                    "rst_set", "residual_n_nmm", "sene_nmm", "max_sene_difference_nmm",
                    "max_usum_mm", "strain_energy_share_pct", "stress_utilization", "buckling_utilization")}
                       for k, v in report.cases.items()},
                report_sha256=digest(report.to_dict()), engineering_release=False)


class VerificationIndex:
    """Reuse exact binary bindings only. Keep FAST and ANSYS verdicts distinct."""
    def __init__(self, live):
        self.live = live
        self.batches = {}
        self.reports = {}

    def fetch(self, case, ledger):
        key = ledger.final.skeleton.skeleton_sha256
        if key not in self.reports:
            report, archive = verify_batch(case, ledger, live=self.live)
            self.batches[key] = physical_summary(ledger, report, archive)
            self.reports[key] = report
        else:
            self.reports[key].verify_binding(ledger.final.skeleton, ledger.contract)
        return self.reports[key], self.batches[key]



def _ratios(before, after):
    return [round(b/a, 4) for a, b in zip(before, after, strict=True)]


def distill(ledger, seed, report):
    """No model narrative, case name, design target or dimensioned value is transferred."""
    final = ledger.final
    report.verify_binding(final.skeleton, ledger.contract)
    check_receipt(report.receipt, report.modal)
    critic = triad.RedTeamCritic(ledger.contract, ledger.receipt, ledger.locked_specs)
    require(ledger.converged and critic.review(final.skeleton, report)["status"] == triad.ACCEPT
            and report.whole_vehicle["passed"], "rejected memory input")
    seed.report.verify_binding(seed.skeleton, ledger.contract)
    require(critic.review(seed.skeleton, seed.report) == seed.review, "unbound precursor")
    start, end = seed.skeleton.design, final.skeleton.design
    a = report.whole_vehicle
    sections = {g: _ratios(start["sections"][g], end["sections"][g])
                for g in start["sections"] if start["sections"][g] != end["sections"][g]}
    return arms._compact(dict(
        evidence="ANSYS_VERIFIED",
        scope="前案实测组合及相对初筛方案的比值，非单因素因果或新任务限值。B,H,t列按原顺序。",
        screened_violations=sorted({v["code"] for v in seed.review["violations"]}),
        section_final_over_initial=sections,
        plate_ratio=end["plate_mm"]/start["plate_mm"],
        wheel_ratio=end["wheel_count"]/start["wheel_count"],
        dual_drive=end["dual_drive"], sway_bracing=end.get("sway_bracing"),
        backstay=bool(end.get("tower_backstay")), ballast_fraction=end["counterweight"]["mass_kg"]/a["mass_kg"],
        changed_materials={k: v for k, v in end["materials"].items() if v != start["materials"][k]},
        verified_governing=report.governing_constraint,
        verified_margins={k: a["margins"][k] for k in ("stress", "buckling", "kq", "wheel", "frequency", "tip")},
        mode1_dominant=report.modal["modes"][0]["dominant_axis"],
        mode1_portal_share=report.modal["modes"][0]["strain_energy_share_pct"]["portal_frame"]/100))


class SequentialMemoryStore:
    """One repeat, fixed order. Full records stay local. Only the lessons enter a prompt."""
    def __init__(self, rep, live):
        self.rep = rep
        self.live = live
        self.entries = []
        self.next_index = 0

    def lessons(self, case):
        require(arms.FEASIBLE[self.next_index] == case, "future-task access")
        return deepcopy([item["lesson"] for item in self.entries])

    def advance(self, case, ledger, seed, report):
        require(arms.FEASIBLE[self.next_index] == case and ledger.case_id == case.case_id,
                "out-of-order memory")
        if report is not None:
            lesson = distill(ledger, seed, report)
            item = dict(case=case.case_id, repeat=self.rep, lesson=lesson,
                        receipt_sha256=report.receipt["receipt_sha256"],
                        skeleton_sha256=report.receipt["skeleton_sha256"],
                        prefix_sha256=digest(self.entries), engineering_release=False)
            path = ROOT/"memory"/f"r{self.rep}_{case.case_id}.json"
            check_public(encode(item))
            if self.live and not os.path.lexists(path):
                write_atomic(path, encode(item))
            require(path.read_bytes() == encode(item), "memory receipt mismatch")
            self.entries.append(item)
        self.next_index += 1


def run_warm(rep, manifests, index, *, live=False):
    store = SequentialMemoryStore(rep, live)
    results = []
    for case in arms.FEASIBLE:
        compiled, _, _, _ = manifests["B3", rep, case.case_id]
        require(compiled and compiled.status == arms.READY, "missing live contract for transfer")
        prompt_lessons = store.lessons(case)
        seed, ledger, logs = arms.b3(case, compiled, rep, warm=True, lessons=prompt_lessons, live=live)
        verified = None
        if ledger.converged:
            report, data = index.fetch(case, ledger)
            if data["passed"]:
                verified = report
        store.advance(case, ledger, seed, verified)
        results.append((case, seed, ledger, logs, prompt_lessons, verified is not None))
        if live:
            # An invalid online proposal can consume a round without producing a card.
            rounds = len(logs) + int(ledger.final.actor == "DeterministicFallbackTuner")
            print("Warm", rep, case.case_id, "calls", len(logs), "rounds", rounds,
                  "card_rounds", ledger.rounds, "verified", verified is not None,
                  "memory", len(store.entries), flush=True)
    return results, store.entries



def _call_summary(log):
    return {k: v for k, v in log.items() if k not in ("raw", "request")}


def _reference(case):
    result = arms.oracle(case.case_id)
    row = dict(brief=case.task, geometry=arms.geometry(case), fields=arms.labels(case),
               reference_route=result.status, tier=case.expected_tier,
               receipt_sha256=digest(result.receipt.to_dict()) if result.receipt else None,
               reference_contract_sha256=result.contract.sha256 if result.contract else None,
               judge_sha256=digest(arms._physical_contract(result)) if result.contract else None,
               clarification=list(result.clarification_questions), conflicts=result.conflicting_constraints,
               gaps=result.quantified_gaps, offers=result.compromise_options, engineering_release=False)
    if result.contract:
        row.update(hard_locks=result.contract.to_dict()["hard_locks"], screen_sha256=digest(result.screen))
    return row


def _replay_case(case, rep, arm, manifests, transcripts, live):
    if arm == "B0":
        rule = arms.b0(case)
        return arms.make_row(arm, case, rep, rule=rule, route=rule[0]), None
    if arm == "B1":
        decision, logs = arms.b1(case, rep, live=live)
        transcripts.extend(logs)
        return arms.make_row(arm, case, rep, decision=decision, design_logs=logs), None
    result, decision, choice, calls = manifests[arm, rep, case.case_id]
    spec = dict(compiled=result, decision=decision, choice=choice, parse_logs=calls)
    ledger = None
    if case in arms.FEASIBLE:
        require(result and result.status == arms.READY, "design arm without usable compiled boundary")
        arms.shared_contract(case, result)
        if arm == "B2":
            seed, cards, logs = arms.b2(case, result, rep, live=live)
        else:
            seed, ledger, logs = arms.b3(case, result, rep, live=live)
            spec.update(ledger=ledger)
            if case.lock_and_resolve_mm:
                locked = arms.b3(case, result, rep, parent=ledger, live=live)
                transcripts.extend(locked[2])
                spec.update(locked=locked)
        spec.update(seed=seed, design_logs=logs)
        transcripts.extend(logs)
    row = arms.make_row(arm, case, rep, **spec)
    return row, ledger


def _representatives(cold, index):
    """First fast-accepted cold replicate in execution order, retaining all discrepancies."""
    selections = {}
    for case in arms.FEASIBLE:
        checked = []
        for rep in arms.REPS:
            ledger = cold[rep, case.case_id]
            if not ledger.converged:
                continue
            report, data = index.fetch(case, ledger)
            checked.append(dict(repeat=rep, skeleton_sha256=report.skeleton_sha256,
                                receipt_sha256=report.receipt["receipt_sha256"], passed=data["passed"]))
            if data["passed"]:
                break
        require(checked, "no accepted candidate for physical verification")
        selections[case.case_id] = dict(checked[-1] if checked[-1]["passed"] else checked[0],
                                        checked=checked)
    return selections


def _verify_inventory(transcripts, banks):
    expected = {log["call_id"]+".json" for log in transcripts}
    actual = {p.name for p in (ROOT/"transcripts").iterdir()}
    require(expected == actual and len(transcripts) == len(expected), "unindexed or duplicate call")
    from datetime import datetime
    started = {log["call_id"]: datetime.fromisoformat(log["timestamp_utc"]) for log in transcripts}
    require(all(value.tzinfo is not None for value in started.values())
            and all(t > started["smoke"] for k, t in started.items() if k != "smoke"), "smoke order")
    for rep in arms.REPS:
        previous = started["smoke"]
        for case in arms.FEASIBLE:
            prefix = f"B3_Warm_r{rep}_{case.case_id}_"
            stamps = [started[k] for k in sorted(started) if k.startswith(prefix)]
            require(stamps and stamps == sorted(stamps) and stamps[0] > previous, "warm sequence mismatch")
            previous = stamps[-1]
    expected = {f"r{item['repeat']}_{item['case']}.json" for bank in banks.values() for item in bank}
    actual = {p.name for p in (ROOT/"memory").glob("*.json")}
    require(expected == actual, "unindexed transfer")
    require(all(item["request"]["stream"] is True and item["request"]["temperature"] == .2
                and "response_format" not in item["request"] and item["response_model"] == MODEL
                for item in transcripts), "protocol drift")


def _check_treatment(rows, transcripts):
    """Audit the material actually sent, including the absence of future tasks."""
    lookup = {r["call_id"]: r for r in transcripts}
    for row in rows:
        arm = row["arm"]
        for key in row["parse_ids"] + row["design_ids"] + row.get("lock_calls", []):
            raw = lookup[key]["request"]["messages"][1]["content"]
            data = strict_loads(raw)
            require(not any(t.case_id in raw for t in arms.ALL), "case label in model input")
            if arm == "B1":
                require(set(data) == {"brief", "geometry_mm", "interpretation", "instruction"},
                        "unblinded B1")
            elif key in row["design_ids"] or key in row.get("lock_calls", []):
                if arm == "B2":
                    require(set(data) == {"contract", "current", "scalar", "locks", "instruction"}
                            and "critic" not in raw and "SENE" not in raw, "contaminated B2")
                else:
                    require(len(data["diagnosis"]["cases"]) == 11 and "critic_gaps" in data["diagnosis"],
                            "incomplete medical sheet")
                    if arm == "Warm":
                        require(digest(data["memory"]) == row["memory_sha256"], "memory was not sent")
                    else:
                        require(not data["memory"], "unexpected warm context")
            elif key.endswith("_01"):
                require(set(data) == {"brief", "geometry_mm", "interpretation"}, "unblinded extraction")


def _matched_inputs(rows, records):
    """Pair by task and repeat, then compare the bytes actually sent to the service."""
    lookup = {r["call_id"]: r["request"] for r in records}
    inputs = {(r["case"], r["repeat"], r["arm"]): lookup[r["design_ids"][0]]
              for r in rows if r["arm"] in ("B2", "B3", "Warm") and r["design_ids"]}
    pairs = []
    for rep in arms.REPS:
        for case in arms.FEASIBLE:
            requests = [deepcopy(inputs[case.case_id, rep, arm]) for arm in ("B2", "B3", "Warm")]
            scalar, cold, warm = requests
            prompts = [strict_loads(q["messages"][1].pop("content")) for q in requests]
            require(scalar == cold == warm, "unequal model or schema in structural comparison")
            a, b, w = prompts
            prefix = w.pop("memory")
            require(not b.pop("memory"), "nonempty cold memory")
            matched_memory = encode(w) == encode(b)
            b.pop("diagnosis")
            matched_initial = encode(b) == encode(a)
            pairs.append(dict(case=case.case_id, repeat=rep, b2_cold_same_input=matched_initial,
                              cold_warm_same_input=matched_memory, warm_entries=len(prefix),
                              scalar_input_sha256=digest(a), cold_common_sha256=digest(b)))
    return pairs


def experiment(*, live=False):
    from .step3_stats import stats, telemetry
    # A process that ran other Step 2 checks may have cached float-valued tube areas.
    # Start every reconstruction from the same empty numeric cache.
    fem.section.cache_clear()
    arms.oracle.cache_clear()
    first = smoke(live=live)
    transcripts = [first]
    manifests, cold, rows, banks = {}, {}, [], {}
    index = VerificationIndex(live)
    require(len(arms.knowledge().records) == 272, "unexpected rule count")
    for rep in arms.REPS:
        for case in arms.ALL:
            for arm in ("B2", "B3"):
                result = arms.stage_a(case, arm, rep, live=live)
                manifests[arm, rep, case.case_id] = result
                transcripts.extend(result[3])
    for rep in arms.REPS:
        for case in arms.ALL:
            for arm in ("B0", "B1", "B2", "B3"):
                row, ledger = _replay_case(case, rep, arm, manifests, transcripts, live)
                rows.append(row)
                if ledger is not None:
                    cold[rep, case.case_id] = ledger
        print("Four arms reconstructed, repeat", rep, flush=True)
    selections = _representatives(cold, index)
    for rep in arms.REPS:
        warm, entries = run_warm(rep, manifests, index, live=live)
        banks[str(rep)] = entries
        for case, seed, ledger, logs, lessons, verified in warm:
            result, d, choice, shared = manifests["B3", rep, case.case_id]
            transcripts.extend(logs)
            row = arms.make_row("Warm", case, rep, compiled=result, decision=d, choice=choice,
                                parse_logs=shared, design_logs=logs, seed=seed, ledger=ledger,
                                lessons=lessons, verified=verified)
            rows.append(row)
        print("Sequential memory reconstructed, repeat", rep, flush=True)
    _verify_inventory(transcripts, banks)
    _check_treatment(rows, transcripts)
    transcripts.sort(key=lambda t: t["call_id"])
    require(len(rows) == 138 and len(selections) == 6, "incomplete panel")
    records = [_call_summary(r) for r in transcripts]
    grouped = {}
    for record in records:
        group = record["call_id"].split("_r")[0]
        grouped.setdefault(group, []).append(record)
    metrics = stats(rows)
    return dict(schema="BridgeCar-Bench/3.0", baseline=HEAD, engineering_release=False, model=MODEL,
                protocol=dict(temperature=.2, stream=True, timeout_s=180., response_format_omitted=True,
                              validation="Draft202012Validator", physical_oracle="2A+2B", kb_count=272,
                              seed_in_candidates=False, max_rounds=3, live_authorship="unmodified model proposal",
                              order=[c.case_id for c in arms.FEASIBLE], repeats=list(arms.REPS)),
                tasks={case.case_id: _reference(case) for case in arms.ALL},
                telemetry=telemetry(records), per_phase={k: telemetry(v) for k, v in grouped.items()},
                calls=records, observations=rows, statistics=metrics, reflective_memory=banks,
                input_comparison=_matched_inputs(rows, transcripts),
                representatives=selections, ansys_batches=index.batches,
                native_batch_count=sum("step2b" not in data["archive"] for data in index.batches.values()),
                run_root=str(ROOT), implementation_sha256=_implementation(),
                step2b_skeletons={k: v["skeleton_sha256"] for k, v in prior_jobs().items()},
                step2b_evidence_sha256=fem.file_sha(V2))



def _verify_physical_table(batch):
    rec, cases, modal = batch["receipt"], batch["cases"], batch["modal"]
    require(set(cases) == {f"LC{i}" for i in fem.ORDER}
            and all(cases[f"LC{case}"]["rst_set"] == i for i, case in enumerate(fem.ORDER, 1)),
            "native load-order mismatch")
    rows = list(cases.values())
    residual = np.asarray([r["residual_n_nmm"] for r in rows], dtype=float)
    require(residual.shape == (11, 6) and np.isfinite(residual).all()
            and float(abs(residual[:, :3]).max()) == rec["max_force_residual_n"]
            and float(abs(residual[:, 3:]).max()) == rec["max_moment_residual_nmm"]
            and max(v["max_usum_mm"] for v in rows) == rec["max_usum_mm"]
            and all(v["sene_nmm"] > 0 for v in rows), "static envelope mismatch")
    freq = modal["frequencies_hz"]
    require(len(freq) == 6 and freq == sorted(freq) and freq[0] == rec["f1_hz"] == modal["f1_hz"]
            and modal["preload"] == "LC2" and rec["preload_rst_sha256"] == rec["files_sha256"]["preload.rst"]
            and modal["preload_rst_sha256"] == rec["preload_rst_sha256"]
            and all(m["order"] == i and m["frequency_hz"] == freq[i-1]
                    for i, m in enumerate(modal["modes"], 1)), "modal envelope mismatch")
    register = batch["archive"]
    if "step2b" not in register:
        files = register["files"]
        require(register["receipt_sha256"] == rec["receipt_sha256"]
                and len(files) == len({f["file"] for f in files})
                and register["pending"] == sum(bool(f.get("pending")) for f in files)
                and all(f["readback"] != bool(f.get("pending")) for f in files)
                and all(f["sha256"] == rec["files_sha256"].get(f["file"], f["sha256"]) for f in files),
                "archive and receipt disagree")


def verify_evidence(data):
    """Check redundant summaries independently, including the scope of every claimed pass."""
    from .step3_stats import stats, telemetry
    require(data["baseline"] == HEAD and data["engineering_release"] is False
            and data["model"] == MODEL and data["protocol"]["temperature"] == .2, "wrong study identity")
    signed = dict(data)
    seal = signed.pop("evidence_sha256")
    require(digest(signed) == seal, "evidence seal mismatch")
    require(data["implementation_sha256"] == _implementation()
            and data["step2b_evidence_sha256"] == fem.file_sha(V2)
            and data["step2b_skeletons"] == {k: v["skeleton_sha256"] for k, v in prior_jobs().items()},
            "changed implementation or Step 2B reference")
    rows = data["observations"]
    cases = {(a, r, c.case_id) for a in ("B0", "B1", "B2", "B3", "Warm") for r in arms.REPS
             for c in (arms.FEASIBLE if a == "Warm" else arms.ALL)}
    require(len(rows) == len(cases) == 138 and {(o["arm"], o["repeat"], o["case"]) for o in rows} == cases,
            "incomplete or duplicate task ledger")
    calls = {x["call_id"]: x for x in data["calls"]}
    used = ["smoke"]
    for row in rows:
        require(row["engineering_release"] is False, "invalid release status")
        if row["system3"] is not None:
            require(row["judge_sha256"] == data["tasks"][row["case"]]["judge_sha256"],
                    "different deterministic scoring contract")
        used.extend(row["design_ids"])
        if row["arm"] != "Warm":
            used.extend(row["parse_ids"])
        used.extend(row.get("lock_calls", []))
        if row["arm"] == "B1":
            require(len(row["design_ids"]) == 1 and not row["parse_ids"], "B1 call budget")
        if row["arm"] == "B0":
            require(row["total_calls"] == 0, "B0 call budget")
        if row["arm"] in ("B2", "B3", "Warm") and row["system3"] is not None:
            require(1 <= row["rounds"] <= 3, "excess rounds")
        if row["arm"] in ("B3", "Warm") and row["system3"] is not None:
            require(row["direct3"] == (row["system3"] and row["final"]["actor"] == "LLM")
                    and not (row["fallback"] and row["direct3"]), "solver misattribution")
        if "lock" in row:
            for key in ("upper_chord", "lower_chord"):
                require(tuple(row["lock"]["final"]["design"]["sections"][key])
                        == arms.CASES[row["case"]].lock_and_resolve_mm, "lost lock")
    require(len(used) == len(set(used)) == len(calls) == len(data["calls"]) and set(used) == set(calls),
            "call accounting mismatch")
    require(data["statistics"] == stats(rows) and data["telemetry"] == telemetry(data["calls"]),
            "changed statistics")
    phases = {r["call_id"].split("_r")[0] for r in calls.values()}
    require(data["per_phase"] == {g: telemetry([r for r in calls.values()
            if r["call_id"].split("_r")[0] == g]) for g in phases}, "altered phase telemetry")
    pairs = data["input_comparison"]
    warm = {(r["case"], r["repeat"]): r for r in rows if r["arm"] == "Warm"}
    require(len(pairs) == 18 and {(q["case"], q["repeat"]) for q in pairs} == set(warm)
            and all(q["warm_entries"] == warm[q["case"], q["repeat"]]["memory_count"]
                    and q["b2_cold_same_input"] == (q["scalar_input_sha256"] == q["cold_common_sha256"])
                    and q["cold_warm_same_input"] for q in pairs), "changed input pairing")
    require(set(data["representatives"]) == {c.case_id for c in arms.FEASIBLE}, "missing physical task")
    for key, batch in data["ansys_batches"].items():
        rec = batch["receipt"]
        check_receipt(rec, batch["modal"])
        _verify_physical_table(batch)
        require(rec["skeleton_sha256"] == key and len(batch["cases"]) == 11
                and rec["rst_sha256"] == rec["files_sha256"]["static11.rst"]
                and rec["modal_rst_sha256"] == rec["files_sha256"]["frame.rst"],
                "batch verification mismatch")
    for name, selected in data["representatives"].items():
        proof = data["ansys_batches"][selected["skeleton_sha256"]]
        row = next(q for q in rows if q["case"] == name and q["arm"] == "B3"
                   and q["repeat"] == selected["repeat"])
        require(proof["receipt"]["receipt_sha256"] == selected["receipt_sha256"]
                and proof["passed"] == selected["passed"] and row["system3"]
                and row["final"]["skeleton_sha256"] == selected["skeleton_sha256"],
                "unbound representative")
    for rep in arms.REPS:
        bank = []
        for case in arms.FEASIBLE:
            row = next(q for q in rows if q["case"] == case.case_id and q["arm"] == "Warm"
                       and q["repeat"] == rep)
            require(row["memory_count"] == len(bank)
                    and row["memory_sha256"] == digest([item["lesson"] for item in bank]),
                    "non-causal memory")
            if row["ansys_accepted"]:
                item = data["reflective_memory"][str(rep)][len(bank)]
                batch = data["ansys_batches"][item["skeleton_sha256"]]
                require(batch["passed"] and item["receipt_sha256"] == batch["receipt"]["receipt_sha256"]
                        and item["repeat"] == rep and item["case"] == case.case_id
                        and item["skeleton_sha256"] == row["final"]["skeleton_sha256"]
                        and item["prefix_sha256"] == digest(bank), "unverified transfer")
                bank.append(item)
        require(bank == data["reflective_memory"][str(rep)], "surplus transfer")
    return True


def scan_artifacts(extra=()):
    count = 0
    for path in [*ROOT.rglob("*.json"), *ROOT.rglob("*.md"), *extra]:
        require(not path.is_symlink() and path.resolve() == path, "redirected audit file")
        check_public(path.read_bytes())
        count += 1
    return count


def evidence_bytes(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)+"\n").encode()


def artifacts(result, *, qa=False):
    from ._step3_publication import figures, report
    files = {DOCS/name: content for name, content in figures(result, qa=qa).items()}
    files[REPORT] = report(result).encode("utf-8")
    result["published_sha256"] = {file.name: sha(content) for file, content in files.items()}
    result["evidence_sha256"] = digest(result)
    verify_evidence(result)
    files[EVIDENCE] = evidence_bytes(result)
    for path, content in files.items():
        if path.suffix in {".json", ".md", ".svg"}:
            check_public(content)
    return files


def finish(*, live=False):
    check_baseline()
    if not live:
        verify_evidence(read_json(EVIDENCE))
    result = experiment(live=live)
    files = artifacts(result, qa=live)
    for path, content in files.items():
        require(path.parent == DOCS and path.resolve() == path and not path.is_symlink(), "publication path")
        if os.path.lexists(path):
            require(path.read_bytes() == content, "changed artifact "+path.name)
        else:
            require(live, "missing artifact "+path.name)
    if live:
        for path, content in files.items():
            if not path.exists():
                write_atomic(path, content)
    require(all(path.read_bytes() == content for path, content in files.items()), "publication readback")
    count = scan_artifacts((EVIDENCE, REPORT))
    check_baseline()
    print("Step 3", "online/resumed" if live else "offline (HTTP=0, MAPDL launches=0)",
          "OK | recorded calls", result["telemetry"]["completed"], "| representatives",
          len(result["representatives"]), "| native batches", result["native_batch_count"],
          "| safety scan", count, "| engineering_release=false", flush=True)
    return result

