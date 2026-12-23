"""P35 in-plane restraint sensitivity. Three new PCG jobs, no baseline edits or training."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import math
import os
from pathlib import Path
import re
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import run_step1_pigp_v4 as step
from run_step1_pigp_v4 import check, create, encode, sha

WORK = step.cases.RUN_ROOT / "wave5_step1_p35_sensitivity_20261223"
EVIDENCE = step.DOCS / "wave5_step1_p35_sensitivity_evidence.json"
REPORT = step.DOCS / "wave5_step1_p35_sensitivity_report.md"
STEP1_SHA = "9d03c0c0fdc0bf3e040453d77917f04db4e0514bef465ac00a5a4f247f34b125"
RESET = b"CMSEL,S,ND_BM_MID"
SECOND = b"NSEL,R,LOC,Z,1250.0,1330.0"
WINDOW = (RESET, b"NSEL,R,LOC,Z,20.0,100.0", b"*GET,NBM1,NODE,0,NUM,MIN",
          SECOND, b"*GET,NBM2,NODE,0,NUM,MIN")
COPY = "case.original.mac"
CAPTURE = "p35_capture.json"


def patch_macro(original: bytes) -> tuple[bytes, int]:
    """Operate on bytes. Preserve even the original line endings and final newline."""
    lines = original.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == SECOND]
    check(len(matches) == 1, "Missing or ambiguous second P35 beam selection")
    i = matches[0]
    eol = lines[i][len(SECOND):]
    check(eol in (b"\n", b"\r\n") and lines[i-3:i+2] == [x+eol for x in WINDOW],
          "Unexpected P35 selection sequence")
    lines.insert(i, RESET+eol)
    return b"".join(lines), i+1


def verify_patch(original: bytes, patched: bytes) -> dict:
    expected, line = patch_macro(original)
    rows = patched.splitlines(keepends=True)
    check(patched == expected and rows.pop(line-1).rstrip(b"\r\n") == RESET
          and b"".join(rows) == original, "Patch is not the single P35 insertion")
    return dict(inserted_line=line, inserted_text=RESET.decode(), following_line=SECOND.decode(),
                inserted_lines=1, deleted_lines=0, added_bytes=len(patched)-len(original),
                original_sha256=step.digest(original), patched_sha256=step.digest(patched))


def select_cases():
    """Resolve both strata by original global peak, with case ID as tie breaker."""
    step.sealed_inputs()
    check(sha(step.EVIDENCE) == STEP1_SHA, "Step 1 evidence seal")
    data = json.loads(step.EVIDENCE.read_bytes())
    records = data["historical_diagnostics"]["records"]
    with (HERE/"wave4c_clean_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = {r["case_id"]: r for r in csv.DictReader(f)}
    check(len(rows) == len(records) == 56 and {r["case_id"] for r in records} == rows.keys(),
          "Historical cohort changed")
    pool = sorted((r for r in records if r["eqslv"] == "PCG" and r["nested_disjoint_z_reselections"]
                   and r["peak_usum_mm"] > 1000), key=lambda r: (-r["peak_usum_mm"], r["case_id"]))
    check(len(pool) == 42 and all(r["target_fields_matched"] == 7
                                  and max(r["global_usum_mm"].values()) == r["peak_usum_mm"] for r in pool),
          "PCG drift strata changed")
    choices = []
    for steel in (True, False):
        r = next(x for x in pool if (rows[x["case_id"]]["material"] == "Q355B") == steel)
        key = r["case_id"]
        check(steel or r["card"]["truss"] == "6061-T6", "Non-Q355B maximum changed")
        src = step.cases.RUN_ROOT/key
        check(sha(src/"registration.json") == rows[key]["registration_sha256"], "Registration seal")
        registration = json.loads((src/"registration.json").read_bytes())
        files = registration["files_sha256"]
        check(registration["step_map"] == step.STEPS and registration["engineering_release"] is False
              and registration["returncode"] == registration["ansys_errors"] == registration["ansys_warnings"] == 0
              and files["case.mac"] == r["macro_sha256"] and files["metrics.csv"] == r["metrics_sha256"]
              and files["case.rst"] == rows[key]["rst_sha256"], "Historical run mismatch")
        choices.append((src, {**files, "registration.json": rows[key]["registration_sha256"]},
                        {k: float(rows[key][k]) for k in step.TARGETS}))
    mpp = next(r for r in data["mpp"]["cases"] if r["case_id"] == "D_4x7")
    corner = step.STUDY/"batch_0002"/"D_4x7"
    check(Path(mpp["case_dir"]) == corner and mpp["engineering_release"] is False
          and mpp["files_sha256"]["case.rst"] == mpp["rst_sha256"], "MPP case mismatch")
    choices.append((corner, {**mpp["files_sha256"], "step1_receipt.json": mpp["receipt_sha256"]},
                    mpp["raw_targets"]))
    selection = dict(population=len(records), drifting_pcg=len(pool),
                     materials=dict(sorted(Counter(rows[r["case_id"]]["material"] for r in pool).items())),
                     ranking="peak_usum_mm DESC, case_id ASC", strata=["Q355B", "non-Q355B", "MPP D_4x7"])
    return selection, choices


def verify_hashes(folder, seals):
    for name, expected in seals.items():
        check(Path(name).name == name, "Unexpected input path")
        check(sha(folder/name) == expected, f"SHA-256 mismatch: {folder/name}")


def verified_inputs(source, seals):
    verify_hashes(source, seals)
    blobs = [(source/name).read_bytes() for name in step.INPUT_FILES]
    original = blobs[-1]
    check(step.INPUT_FILES[-1] == "case.mac" and b"EQSLV,PCG,1.0E-12" in original,
          "Expected historical PCG macro")
    blobs[-1], _ = patch_macro(original)
    verify_patch(original, blobs[-1])
    return original, blobs


def capture(folder):
    files = (COPY, *step.INPUT_FILES, *step.RESULT_FILES)
    return dict(files_sha256={name: sha(folder/name) for name in files}, engineering_release=False)


def run_pairs(choices):
    """The only live path. The v180 runner owns a new directory for each case."""
    step.nt.real_directory(WORK.parent)
    check(not os.path.lexists(WORK), "Existing audit directory, use --offline")
    prepared = [(src, *verified_inputs(src, seals)) for src, seals, _ in choices]
    WORK.mkdir()
    step.nt.real_directory(WORK)
    for source, original, blobs in prepared:
        folder = WORK/source.name
        print(f"Starting v180 PCG {source.name}", flush=True)
        step.run_solver(folder, blobs)
        create(folder/COPY, original)
        record = step.check_log(folder)
        verify_patch(original, (folder/"case.mac").read_bytes())
        create(folder/CAPTURE, encode(capture(folder)))
        print(f"Completed {source.name} in {record['elapsed_seconds']} s", flush=True)


def connection_record(db: bytes, slave: int, master: int) -> dict:
    """Local v180 case.db check for this geometry, corroborated independently in all RST sets."""
    # The two attachment points share Z. The three terms are UXs, UXm and ROTZm.
    # Match the entire typed 8-word integer record, including its length and trailer.
    import struct
    record = struct.pack("<12i", 8, -(1 << 31), slave, 1, master, 1, master, 6, 0, 3, 8, 5)
    hits = db.count(record)
    check(hits <= 1, "Repeated P35 UX equation")
    return dict(slave=slave, master=master, terms=["UX", "UX", "ROTZ"],
                count=hits, db_record_offset=db.find(record) if hits else None)


def restraints(folder, *, patched):
    """Recover the selected nodes from the RST and test the rigid-link kinematics."""
    from ansys.mapdl import reader
    from fea_post_audit import _mesh, _indices, _main_stress
    text = (folder/"case.mac").read_text("ascii")
    bounds = re.search(r"NSEL,R,LOC,Y,448\.0,460\.0\s+NSEL,R,LOC,X,([-.\d]+),([-.\d]+)\s+"
                       r"NSEL,R,LOC,Z,55\.0,1295\.0\s+CM,ND_BM_MID,NODE", text)
    check(bounds and bool(step.P35_RESELECT.search(text)) != patched and
          re.search(r"\*GET,NBM2,NODE,0,NUM,MIN\s+ALLSEL,ALL\s+\*IF,NBM1.*?"
                    r"\*IF,NBM2,GT,0,THEN\s+\*IF,NLOC2,GT,0,THEN\s+CERIG,NBM2,NLOC2,UX", text, re.S),
          "Unexpected P35 macro branch")
    xmin, xmax = map(float, bounds.groups())
    metrics = step.legacy.read_metrics(folder/"metrics.csv")
    rst = reader.read_binary(str(folder/"case.rst"))
    try:
        mesh = _mesh(rst)
        def coordinates(ids):
            return mesh["xyz"][_indices(mesh["ids"], np.asarray(ids))]

        shells = mesh["shells"]
        plate = np.unique(shells[shells[:, 3] == 31, 10:14])
        x, y, z = coordinates(plate).T
        check(np.max(abs(y-481.)) < 1.e-5, "P35 plane")
        shell = [plate[(abs(x-3277.5) <= 1.) & (abs(z-z0) <= 1.)] for z0 in (60., 1290.)]
        check(all(len(v) == 1 for v in shell), "Ambiguous P35 locator")
        loc1, loc2 = (int(v[0]) for v in shell)
        beams = np.unique(mesh["beams"][:, 10:12])
        bx, by, bz = coordinates(beams).T
        mid = (by >= 448) & (by <= 460) & (bx >= xmin) & (bx <= xmax) & (bz >= 55) & (bz <= 1295)
        first = mid & (bz >= 20) & (bz <= 100)
        other = mid & (bz >= 1250) & (bz <= 1330)
        check(first.any() and other.any() and not (first & other).any(), "P35 beam masks")
        second = other if patched else first & other
        bm1, candidate = int(beams[first].min()), int(beams[other].min())
        bm2 = int(beams[second].min()) if second.any() else 0
        attached = np.array([loc1, loc2, bm1, candidate])
        pts = coordinates(attached)
        offsets = pts[:2] - pts[2:]
        check(np.allclose(offsets[:, 1:], [[27., 0.], [27., 0.]], atol=1e-6, rtol=0),
              "Unexpected P35 lever arms")
        db = (folder/"case.db").read_bytes()
        control = connection_record(db, loc1, bm1)
        tested = connection_record(db, loc2, candidate)
        check(control["count"] == 1 and tested["count"] == int(patched) == int(bm2 > 0),
              "P35 equation records disagree with beam selection")
        # KEYOPT(3)=2: the reader also exposes internal beam interpolation points.
        # Compare NSORT against the union of the original physical connectivity.
        physical = np.unique(np.concatenate((beams, shells[:, 10:14].ravel(),
                                             mesh["masses"][:, 10], [e[10] for e in mesh["links"]])))
        tip_bounds = re.search(r"NSEL,R,LOC,Y,(-?[\d.]+),(-?[\d.]+)\s+NSORT,U,Y,0,0\s+"
                               r"\*GET,LC_UYTIP\(ILC\),SORT,0,MIN", text)
        check(tip_bounds, "LC5 tip selection missing")
        bottom, top = map(float, tip_bounds.groups())
        tip = beams[(by >= bottom) & (by <= top)]
        precise = {}
        rows = {}
        mode = np.column_stack((z-z.mean(), x.mean()-x))
        for label, index in step.STEPS.items():
            ids, solution = rst.nodal_solution(index-1)
            if label == "LC2":
                precise["lc2_beam_uymin_mm"] = float(solution[_indices(ids, beams), 1].min())
                precise["lc2_global_uymin_mm"] = float(solution[_indices(ids, physical), 1].min())
                precise["lc2_smain_mpa"] = _main_stress(rst, index-1, mesh["beams"],
                                                       metrics["lc2_smain_mpa"])["peak_mpa"]
            if label == "LC5":
                precise["lc5_uytip_mm"] = float(solution[_indices(ids, tip), 1].min())
            links = solution[_indices(ids, attached)]
            gap = links[:2, :3] - links[2:, :3] - np.cross(links[2:, 3:6], offsets)
            u = solution[_indices(ids, plate), :3]
            norm = np.linalg.norm(u, axis=1)
            linear = u[:, [0, 2]] - u[:, [0, 2]].mean(axis=0)
            yaw = np.sum(linear*mode) / np.sum(mode**2)
            norms = np.linalg.norm(solution[:, :3], axis=1)
            peak = float(norms[_indices(ids, physical)].max())
            all_node = int(ids[norms.argmax()])
            all_peak = float(np.max(norms))
            if all_peak-peak > 1.e-7:
                midpoints = mesh["ends"].mean(axis=1)
                check(np.min(np.linalg.norm(midpoints-coordinates([all_node])[0], axis=1)) < 1.e-5,
                      "Unknown RST-only peak point")
            reported = metrics[label.lower()+"_global_usum_mm"]
            check(abs(peak-reported) <= .000051 and np.max(abs(gap[0, [0, 2]])) < 1e-6
                  and (not patched or abs(gap[1, 0]) < 1e-6), f"RST/PCG kinematics {label} {peak} {reported}")
            rows[label] = dict(global_usum_mm=reported, rst_global_usum_mm=peak,
                               rst_including_internal_mm=all_peak, rst_all_peak_node=all_node,
                               p35_node=int(plate[np.argmax(norm)]), p35_max_usum_mm=float(norm.max()),
                               p35_max_abs_uy_mm=float(np.max(abs(u[:, 1]))), yaw_coefficient=float(yaw),
                               first_ux_gap_mm=float(gap[0, 0]), first_uz_gap_mm=float(gap[0, 2]),
                               second_ux_gap_mm=float(gap[1, 0]))
    finally:
        del rst
    peak_step = max(rows, key=lambda k: rows[k]["global_usum_mm"])
    max_u = rows[peak_step]["global_usum_mm"]
    max_gap = max(abs(r["second_ux_gap_mm"]) for r in rows.values())
    check((max_u < 500. and max_gap < 1e-6) if patched else
          (max_u > 1000. and max_gap > 1. and abs(rows[peak_step]["p35_max_usum_mm"]-max_u) < .001),
          "Unexpected drift/elastic displacement result")
    return dict(precise_metrics=precise, NBM1=bm1, NBM2=bm2, NLOC1=loc1, NLOC2=loc2, second_candidates=int(second.sum()),
                reselected_candidate=candidate, first_db_ux=control, second_db_ux=tested,
                cerig_created=bool(tested["count"]), second_max_abs_ux_gap_mm=max_gap,
                max_rst_including_internal_mm=max(r["rst_including_internal_mm"] for r in rows.values()),
                max_USUM_mm=max_u, peak_step=peak_step, lc2_global_usum_mm=rows["LC2"]["global_usum_mm"],
                p35_peak_mm=max(r["p35_max_usum_mm"] for r in rows.values()), steps=rows)


def differences(before, after):
    """Signed raw values, absolute deltas and scale-free absolute differences."""
    changes = {}
    for key, unit in zip(step.TARGETS, step.UNITS, strict=True):
        old, new = before[key], after[key]
        check(math.isfinite(old) and math.isfinite(new), "Non-finite response")
        delta = new - old
        changes[key] = dict(unit=unit, before=old, after=new, delta=delta, abs_delta=abs(delta),
                            relative_pct=100*abs(delta)/abs(old) if old else None)
    return changes


def audit_case(folder, patched):
    # Use exactly the sealed Step 1 CSV extractor, absolute observation transform
    # and RST reaction/mass/EMS audit. Render only in memory to recover metadata.
    # The historical input on disk is authoritative and is never regenerated.
    design, settings = [json.loads((folder/k).read_bytes()) for k in step.INPUT_FILES[:2]]
    params = step.registry._params(design, settings, folder)
    _, meta = step.ap.render_apdl_macro(params)
    check(meta["convention_version"] == "0A-3A" and meta["step_map"] == step.STEPS
          and settings["linear_solver"] == "pcg4" and not settings["do_modal"], "Static protocol")
    bridge = dict(design["bridge"], outline=design.get("outline"))
    details = step.check_metrics(folder, params, meta, bridge)
    link = restraints(folder, patched=patched)
    fields = link.pop("precise_metrics")
    fields["mass_tot_kg"] = details["raw_targets"]["mass_kg"] + details["rst_mass_error_kg"]
    precise = step.legacy._target_values(fields)
    check(all(abs(precise[k]-details["raw_targets"][k]) < .001 for k in step.TARGETS),
          "Independent RST target readback")
    return dict(link, **{k: details[k] for k in (
        "raw_targets", "truth", "max_force_error_n", "max_moment_error_nmm", "max_abs_residual",
        "rst_residuals", "max_ems_error_mpa", "combination_steps_mpa", "actual_combination_b_mpa",
        "actual_combination_down_mm", "engineering_release")},
        rst_unrounded={k: precise[k] for k in step.TARGETS}, db_sha256=sha(folder/"case.db"))


def audit_pair(source, seals, reference):
    folder = WORK/source.name
    step.nt.real_directory(folder)
    for name in (*step.INPUT_FILES, *step.RESULT_FILES, COPY, CAPTURE, "case.db"):
        step.nt.plain(folder/name)
    original, blobs = verified_inputs(source, seals)
    check((folder/COPY).read_bytes() == original and
          all((folder/name).read_bytes() == blob for name, blob in zip(step.INPUT_FILES, blobs, strict=True)),
          "Input copy or companion file changed")
    patch = verify_patch(original, (folder/"case.mac").read_bytes())
    captured = capture(folder)
    check(encode(captured) == (folder/CAPTURE).read_bytes(), "Post-run SHA-256 capture changed")
    check(not os.path.lexists(folder/"archive_receipt.json"), "Expected E-only run")
    log = step.check_log(folder)
    check(Path(log["out_path"]) == folder/"case.out" and Path(log["tmp_dir"]).parent == folder,
          "Runner location changed")
    before, after = (audit_case(path, patched) for path, patched in ((source, False), (folder, True)))
    check(before["raw_targets"] == reference, "Step 1 extraction did not reproduce historical observations")
    check(before["reselected_candidate"] == after["NBM2"] and
          all(before[k] == after[k] for k in ("NBM1", "NLOC1", "NLOC2")), "Locator mismatch")
    design = json.loads((source/"design.json").read_bytes())
    return dict(case_id=source.name, source=str(source), patched_dir=str(folder),
                material=design["material"], n1=design["n1"], n2=design["n2"], section_mm=design["chord_mm"],
                patch=patch, original_sha256=seals, patched_sha256=captured["files_sha256"],
                capture_sha256=sha(folder/CAPTURE), runner=log, before=before, after=after,
                peak_reduction_pct=100*(1-after["max_USUM_mm"]/before["max_USUM_mm"]),
                responses=differences(before["raw_targets"], after["raw_targets"]),
                unrounded_rst_check=differences(before["rst_unrounded"], after["rst_unrounded"]),
                engineering_release=False)


def reconstruct(selection, choices):
    sources = [Path(p) for p in (__file__, step.__file__, step.legacy.__file__, step.gp.__file__,
                                 step.registry.__file__, HERE/"fea_post_audit.py", step.EVIDENCE)]
    source_sha = {**step.sealed_inputs(), **{p.resolve().relative_to(step.ROOT).as_posix(): sha(p) for p in sources}}
    step.nt.real_directory(WORK)
    cases = []
    for choice in choices:
        print("Checking 2 × 11 sets", choice[0].name, flush=True)
        cases.append(audit_pair(*choice))
    hashes = [c[t]["case.rst"] for c in cases for t in ("original_sha256", "patched_sha256")]
    check(len(set(hashes)) == 6, "Three distinct pairs of RSTs required")
    return dict(schema_version="P35.sensitivity.1", engineering_release=False, cloud_calls=0,
                storage="E_ONLY_NO_SUBMIT", run_root=str(WORK), source_sha256=source_sha,
                selection=selection, step_map=step.STEPS, target_order=step.TARGETS,
                extractor="run_step1_pigp_v4.check_metrics / wave3a_evidence._target_values",
                response_decimal_places=4, relative_pct="100*abs(after-before)/abs(before), null if before=0",
                historical_runs=3, patched_runs=3, cases=cases)


def report(data) -> bytes:
    cases = data["cases"]
    ids = ("A", "B", "C")
    n = data["selection"]["materials"]
    values = [v for c in cases for v in c["responses"].values()]
    extra = [v for c in cases for v in c["unrounded_rst_check"].values()]
    lines = [
        "# Step 1 补充试验　P35 走道板面内约束的配对敏感性",
        "",
        "`engineering_release: false`　仅供研究。历史样本、原宏、训练集及模型均保持原状。",
        "",
        "## 选例及单因素控制",
        "",
        f"在封存的 56 个历史样本中，42 个同时满足 PCG、连续不相交的 Z 重选和全局合位移峰值大于 1000 mm。"
        f"按主桁材料计，Q355B、6061-T6、Q460C 分别为 {n['Q355B']}、{n['6061-T6']}、{n['Q460C']} 个。"
        "以 11 工况全局峰值降序、算例 ID 升序排列，A 取 Q355B 首位，B 取非 Q355B 首位。"
        "B 同时为 6061-T6 首位，门架和板仍为 Q355B。C 另取 Step 1 已核验的 MPP 角点 D_4x7，未计入 56 例。",
        "",
        "|编号|原算例|主桁材料|n₁ × n₂|弦杆外廓与壁厚 (mm)|插入行号|",
        "|---|---|---|---:|---:|---:|",
    ]
    for label, c in zip(ids, cases, strict=True):
        section = " × ".join(f"{x:g}" for x in c["section_mm"])
        lines.append(f"|{label}|`{c['case_id']}`|{c['material']}|{c['n1']} × {c['n2']}|"
                     f"{section}|{c['patch']['inserted_line']}|")
    lines.extend([
        "",
        "原 0A-3A 宏先将 `ND_BM_MID` 限于 Z = 20–100 mm，再从该集合重选 Z = 1250–1330 mm，"
        "故第二次选集为空。仅在 `NSEL,R,LOC,Z,1250.0,1330.0` 前插入 `CMSEL,S,ND_BM_MID`。"
        "删除该行后与原件逐字节相同，配套输入原样复制。每对以原 RST 为对照，各新增一次 ANSYS 18.0 "
        "批处理求解，保持 PCG 容差 10⁻¹² 和原 11 工况。未调用 Step 2B 或 2C 求解器。",
        "",
        "## 约束与位移复核",
        "",
        "下表位移为 mm。按原宏 `NSORT` 的物理节点统计全局合位移，另从 RST 的 SEC 31 板节点独立取 P35 峰值。"
        "箭头表示原始值到补丁值，每列各自取峰。",
        "",
        "|编号|LC2 全局|全局峰值及工况|P35 峰值|全局峰值降幅|",
        "|---|---:|---:|---:|---:|",
    ])
    for label, c in zip(ids, cases, strict=True):
        a, b = c["before"], c["after"]
        lines.append(f"|{label}|{a['lc2_global_usum_mm']:.4f} → {b['lc2_global_usum_mm']:.4f}|"
                     f"{a['max_USUM_mm']:.4f} ({a['peak_step']}) → {b['max_USUM_mm']:.4f} ({b['peak_step']})|"
                     f"{a['p35_peak_mm']:.4f} → {b['p35_peak_mm']:.4f}|{c['peak_reduction_pct']:.5f}%|")
    lines.extend([
        "",
        "按 RST 坐标和宏的最小节点号规则重建 NBM2。因原宏使用 `/NOPR`，以 v180 的 `case.db` "
        "三项约束记录和 RST 运动学独立交叉验证。两个连接点的 ΔZ = 0，ΔY = 27 mm，"
        "校核式为 `UX板 − UX梁 + 27·ROTZ梁`。第一点作对照，第二点使用相同的候选梁节点进行前后比较。"
        "三例的第二点 UX 方程记录均从 0 条变为 1 条。下表误差和反力、反矩残差均取 11 工况最大绝对值。",
        "",
        "|编号|NBM2|NLOC2|补丁后退出码 / 错误 / 警告|UX 误差 (mm)|力残差 (N)|矩残差 (N·mm)|",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for label, c in zip(ids, cases, strict=True):
        a, b, r = c["before"], c["after"], c["runner"]
        lines.append(f"|{label}|{a['NBM2']} → {b['NBM2']}|{b['NLOC2']}|"
                     f"{r['exit_code']} / {r['error_count']} / {r['warning_count']}|"
                     f"{a['second_max_abs_ux_gap_mm']:.5g} → {b['second_max_abs_ux_gap_mm']:.4e}|"
                     f"{a['max_force_error_n']:.6g} → {b['max_force_error_n']:.6g}|"
                     f"{a['max_moment_error_nmm']:.6g} → {b['max_moment_error_nmm']:.6g}|")
    for label, case in zip(ids, cases, strict=True):
        for name in ("before", "after"):
            for lc, r in case[name]["steps"].items():
                if abs(r["rst_including_internal_mm"]-r["global_usum_mm"]) > .000051:
                    which = "原始" if name == "before" else "补丁后"
                    lines.extend(["", f"{label} 的{which} {lc} 全局合位移为 {r['global_usum_mm']:.4f} mm。"
                                  f"计入 BEAM188 内部插值点 {r['rst_all_peak_node']} 时为 "
                                  f"{r['rst_including_internal_mm']:.7f} mm，控制工况未变。"])
    lines.extend([
        "",
        "## 七项 Step 1 响应",
        "",
        "复用 `run_step1_pigp_v4.check_metrics` 和 `wave3a_evidence._target_values`。表中保留原始 UY 符号，"
        "模型输入另由 `pigp_calibrated_v4.observations` 取幅值。相对差为 100 × |补丁值 − 原值| / |原值|。"
        "控制下挠取 LC2 全局与 LC5 端位移的绝对值较大者。组合 B 字段沿用 LC2 主域应力，"
        "与 LC2、LC8、LC9、LC10 应力包络分列保存在 JSON。",
        "",
        "|编号|响应|单位|原值|补丁值|绝对差|相对差 (%)|未舍入 RST 绝对差|",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ])
    for label, c in zip(ids, cases, strict=True):
        for key, name in zip(step.TARGETS, step.NAMES, strict=True):
            val, fine = c["responses"][key], c["unrounded_rst_check"][key]
            rel = "—" if val["relative_pct"] is None else f"{val['relative_pct']:.7g}"
            lines.append(f"|{label}|{name}|{val['unit']}|{val['before']:.4f}|{val['after']:.4f}|"
                         f"{val['abs_delta']:.4f}|{rel}|{fine['abs_delta']:.6g}|")
    equal = sum(v["abs_delta"] == 0 for v in values)
    largest = max(v["relative_pct"] or 0 for v in extra)
    lines.extend([
        "",
        f"按原 CSV 四位小数，{equal}/{len(values)} 项前后相同。独立读取 RST 的质量账本、UY 和梁端 EMS，"
        f"未舍入最大相对差为 {largest:.6g}%。三例中补足第二点 UX 后，大幅面内漂移消失，"
        "七项响应的变化低于原输出分辨率。该结论仅适用于所测三例。其余 39 个漂移样本未复算，"
        "原异常合位移不可作为物理挠度，也不能据此确认整批训练样本或作工程放行。",
        "",
        "## SHA-256 索引与离线复核",
        "",
        f"补丁作业根目录为 `{WORK}`。各子目录内 `case.original.mac` 为原件副本，`case.mac` 为唯一修改输入。"
        "完整路径、伴随文件哈希、逐工况数据及未舍入差值见"
        f"[机器可读证据]({EVIDENCE.name})。",
        "",
        "|编号|文件|原件 SHA-256|补丁组 SHA-256|",
        "|---|---|---|---|",
    ])
    for label, c in zip(ids, cases, strict=True):
        for file in ("case.mac", "case.rst"):
            lines.append(f"|{label}|`{file}`|`{c['original_sha256'][file]}`|`{c['patched_sha256'][file]}`|")
    lines.extend(["", "`run_p35_sensitivity_audit.py --offline` 重读三对 RST 和数据库，核对单行差异、"
                  "哈希、约束、七项响应及本报告和 JSON 的完整字节。历史归档 RST 须可读。离线新增求解为 0。", ""])
    return "\n".join(lines).encode("utf-8")


def verify_publication(data, evidence_bytes, report_bytes):
    check(encode(data) == evidence_bytes, "Evidence JSON mismatch")
    check(report(data) == report_bytes, "Report mismatch")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-ansys", action="store_true", help="Only in a fresh root, solve three patched copies")
    mode.add_argument("--publish", action="store_true", help="First publication from completed captures")
    mode.add_argument("--offline", action="store_true", help="Read-only replay of both sides and both documents")
    args = parser.parse_args(argv)
    if not args.offline:
        check(not any(os.path.lexists(p) for p in (REPORT, EVIDENCE)), "Already published, use --offline")
    with step.solver_execution_lock(step.cases.RUN_ROOT, read_only=True):
        selection, choices = select_cases()
        if args.run_ansys:
            run_pairs(choices)
        data = reconstruct(selection, choices)
    if not args.offline:
        report_bytes, evidence_bytes = report(data), encode(data)
        create(REPORT, report_bytes)
        create(EVIDENCE, evidence_bytes)
    verify_publication(data, EVIDENCE.read_bytes(), REPORT.read_bytes())
    print(json.dumps(dict(verification_complete=True, new_solver_calls=3 if args.run_ansys else 0,
                          verified_pairs=3, verified_rst_files=6, verified_patched_rst_files=3,
                          verified_responses=21, evidence_sha256=sha(EVIDENCE),
                          engineering_release=False, cloud_calls=0)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
