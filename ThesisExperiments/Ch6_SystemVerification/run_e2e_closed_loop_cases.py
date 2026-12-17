"""Run 2 complete end-to-end closed-loop verification cases from Chinese natural language
through 2D continuous layout selection, live ANSYS 18.0 (with 12 SHA-256 contour plots +
autonomous failure upgrade), and live SolidWorks 2018 708-part rebuild & B-Rep readback.
Records exact per-stage wall-clock durations for Thesis Sections 6.3.1 and 6.4.1.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

CH5 = Path(__file__).resolve().parents[1] / "Ch5_CrossSectionDesign"
sys.path.insert(0, str(CH5))

from bridge_design import solve
from profile_requirements import extract
from research_pipeline import execute

OUT_DIR = Path(__file__).resolve().parent

E2E_CASES = [
    {
        "series": "BI_E2E_G4600_R5",
        "title": "典型案例 1：既有 4600 mm 固定轨距 + 20 kN + 5% 挠度余量（连续中跨补偿 + ANSYS 自动升档闭环）",
        "prompt": (
            "普通箱梁，底板宽7.4m，腹板顶宽11m，桥面总宽16.42m，梁高3.4m，"
            "翼缘根厚450mm，端厚250mm，固定轨距4.6m，走道距梁底2m，额定载荷20kN，"
            "检修梁底、腹板和翼缘底，净距至少150mm，检修距离不超过3.3m，保留5%挠度余量。"
        ),
    },
    {
        "series": "BI_E2E_W16440_A10",
        "title": "典型案例 2：未见加宽 16440 mm 普通箱梁 + 4200 mm 固定轨距 + 15 kN（斜臂 +10 mm 连续微调闭环）",
        "prompt": (
            "普通箱梁，桥宽16.44m，梁底宽7.4m，腹板顶宽11m，梁高3.4m，"
            "翼缘根厚450mm，端厚250mm，固定轨距4.2m，走道距梁底2m，载荷15kN，"
            "检修梁底、腹板和翼缘底，净距至少150mm，检修距离不超过3.3m。"
        ),
    },
]


def run_one(case: dict) -> dict:
    series = case["series"]
    print(f"\n==================== {series} ====================", flush=True)
    timings = {}

    # Stage 1: Natural-language requirement parsing
    t0 = time.perf_counter()
    parsed = extract(case["prompt"])
    timings["nl_parse_s"] = round(time.perf_counter() - t0, 3)
    if parsed.get("conflict") or parsed.get("review"):
        raise RuntimeError(f"NL extract conflict/review: {parsed}")
    req = {
        "bridge": {**parsed["bridge"], "name": case["title"]},
        "options": {
            "spec": "auto",
            "objective": "compact",
            "allow_arm": True,
            "max_arm_mm": 100,
            "step_mm": 10,
            **parsed["options"],
        },
    }
    print(f"[Stage 1 NL Parse] {timings['nl_parse_s']} s | extracted {len(parsed['evidence'])} fields", flush=True)

    # Stage 2: 2D continuous layout selection
    t1 = time.perf_counter()
    initial = solve(req)
    timings["layout_2d_s"] = round(time.perf_counter() - t1, 3)
    if not initial.get("selected"):
        raise RuntimeError(f"2D solve failed: {initial.get('message')}")
    sel = initial["selected"]
    print(
        f"[Stage 2 2D Layout] {timings['layout_2d_s']} s | ({sel['n1']},{sel['n2']}) "
        f"spec={sel['spec']} rail={sel['rail_mm']} dL={sel['inner_delta_mm']} arm={sel['arm_mm']} "
        f"clear={sel['clearance_mm']:.2f} mm",
        flush=True,
    )

    # Stage 3-4: Live ANSYS 18.0 (with auto-upgrade + 12 contours) + Live SolidWorks 2018 rebuild & B-Rep metrology
    t2 = time.perf_counter()
    outcome = execute(
        initial["request"],
        sel["design_sha256"],
        initial["request_sha256"],
        native=True,
        series=series,
        export_figures=True,
    )
    timings["ansys_plus_sw_total_s"] = round(time.perf_counter() - t2, 3)
    timings["e2e_total_s"] = round(time.perf_counter() - t0, 3)

    print(
        f"[Stage 3-4 Complete] status={outcome.get('status')} | trials={len(outcome.get('trials', []))} | "
        f"cad_status={outcome.get('cad_status')} | total={timings['e2e_total_s']} s",
        flush=True,
    )
    return {
        "series": series,
        "title": case["title"],
        "prompt": case["prompt"],
        "extracted_evidence_count": len(parsed["evidence"]),
        "initial_selected": {
            "n1": sel["n1"],
            "n2": sel["n2"],
            "spec": sel["spec"],
            "rail_mm": sel["rail_mm"],
            "inner_delta_mm": sel["inner_delta_mm"],
            "arm_mm": sel["arm_mm"],
            "clearance_mm": sel["clearance_mm"],
            "worst_reach_mm": sel["worst_reach_mm"],
            "radial_margin_mm": sel["radial_margin_mm"],
        },
        "timings_s": timings,
        "outcome": outcome,
    }


def _extract_ansys_elapsed_s(apdl_audit_path: Path) -> float:
    import re
    if not apdl_audit_path.is_file():
        return 0.0
    data = json.loads(apdl_audit_path.read_text(encoding="utf-8"))
    total = 0.0
    for mode in ("nominal", "calibrated"):
        sub = data.get("runs", {}).get(mode, {}).get("audit")
        if sub and Path(sub).is_file():
            txt = json.loads(Path(sub).read_text(encoding="utf-8")).get("runner_stdout", "")
            m = re.search(r"elapsed=([0-9.]+)s", txt)
            if m:
                total += float(m.group(1))
    return round(total, 3)


def finish_cad() -> None:
    import shutil
    from variant_native import RUNS, MODELS, EXPORT, generate_native

    out_file = OUT_DIR / "e2e_closed_loop_summary.json"
    results = json.loads(out_file.read_text(encoding="utf-8"))
    for entry in results:
        out = entry["outcome"]
        tag = out.get("final_tag") or out["trials"][-1]["tag"]
        out["final_tag"] = tag
        run_dir = RUNS / tag
        design = json.loads((run_dir / "design.json").read_text(encoding="utf-8"))

        # Sum exact measured ANSYS durations across all trials
        ansys_s = round(sum(_extract_ansys_elapsed_s(Path(t["fe_path"])) for t in out.get("trials", [])), 3)

        # Clean up any failed/partial CAD artifacts before running cleanly
        audit_file = EXPORT / f"{tag}_audit.json"
        if not audit_file.is_file():
            partial_model = MODELS / tag
            if partial_model.exists():
                print(f"[CLEANUP] Removing partial failed model dir: {partial_model}", flush=True)
                shutil.rmtree(partial_model)
            cad_log = run_dir / "cad_build.log"
            if cad_log.exists():
                cad_log.unlink()
            for stale in ("joint_acceptance.json", "native_joined.json", "native_receipt_original.json"):
                p = run_dir / stale
                if p.exists():
                    p.unlink()

            print(f"\n[CAD REBUILD] Starting live SolidWorks 2018 rebuild + B-Rep readback for {tag}...", flush=True)
            t_cad = time.perf_counter()
            cad_check = generate_native(design, tag)
            cad_s = round(time.perf_counter() - t_cad, 3)
            print(f"[CAD DONE] {tag} -> status={cad_check.get('status')} elapsed={cad_s} s", flush=True)
        else:
            cad_check = json.loads((run_dir / "joint_acceptance.json").read_text(encoding="utf-8"))
            cad_s = float(entry.get("timings_s", {}).get("cad_rebuild_s", 0.0))
            print(f"[CAD CACHED] {tag} already complete -> {cad_check.get('status')}", flush=True)

        out["status"] = "CAD_CAE_VERIFIED" if cad_check.get("cad_cae_correspondence_verified") else cad_check.get("status", "CAD_DONE")
        out["cad_status"] = cad_check.get("status")
        out["cad_check"] = cad_check
        out["cad_audit_path"] = str(audit_file)
        out["cad_iso_path"] = str(EXPORT / f"{tag}_iso.bmp")
        out["cad_side_path"] = str(EXPORT / f"{tag}_side.bmp")
        out["apdl_workdir"] = str(run_dir)
        out.pop("cad_error", None)

        t = entry["timings_s"]
        t["ansys_solve_s"] = ansys_s
        t["cad_rebuild_s"] = cad_s
        t["ansys_plus_sw_total_s"] = round(ansys_s + cad_s, 3)
        t["e2e_total_s"] = round(t["nl_parse_s"] + t["layout_2d_s"] + ansys_s + cad_s, 3)

    out_file.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nALL CAD REBUILDS FINISHED -> {out_file}", flush=True)


def main() -> None:
    if "--finish-cad" in sys.argv[1:]:
        finish_cad()
        return
    results = []
    for c in E2E_CASES:
        results.append(run_one(c))
    out_file = OUT_DIR / "e2e_closed_loop_summary.json"
    out_file.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nALL E2E CASES FINISHED -> {out_file}", flush=True)


if __name__ == "__main__":
    main()
