"""Independent E:-only, process-isolated integration matrix for the research facade."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

CASES = [
    dict(name="Long4", span_m=50., rail_count=4),
    dict(name="Long2", span_m=50., rail_count=2),
    dict(name="Hybrid", span_m=31.6, rail_count=3, framing_mode="fish_belly",
         material_zones={"deck_walkway": "6082-T6", "portal": "Q460C"},
         portal_stays="spatial_xz", brace_topology="pratt"),
    dict(name="Recess3", span_m=31.6, rail_count=3, section="双箱阶梯底"),
    dict(name="Standard3", span_m=31.6, rail_count=3),
    dict(name="Short2", span_m=15., rail_count=2),
    dict(name="K2", span_m=15.5, rail_count=2, brace_topology="K_BRACE"),
    dict(name="W2", span_m=15.5, rail_count=2, brace_topology="warren"),
    dict(name="FRFfailure", span_m=25., rail_count=3),
]


def require(value, message):
    if not value:
        raise ValueError(message)


def evaluate(folder, settings):
    from IntelligentDesignEngine.deep_span.m4_facade import UnifiedChiefFacade
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import require_research_only
    from run_demo import PROFILE, OBSTACLE

    begin = perf_counter()
    name = settings["name"]
    dest = folder / name
    dest.mkdir()
    request = dict(settings, engineering_release=False)
    if name == "Hybrid":
        request.update(polyline=PROFILE, obstacles=[OBSTACLE])
    facade = UnifiedChiefFacade()
    design = facade.design_universal(request)
    require_research_only(design)
    (dest / "design.json").write_text(json.dumps(design, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    domain = design["cad_support_domain"]
    require(domain["supported_by_sw_compiler"], name + " failed domain check")
    case = dict(name=name, span_m=request["span_m"], rails=request["rail_count"], web=domain["web_topology"],
                framing=domain["framing_mode"], stays=domain["portal_stays"], material_overrides=request.get("material_zones"),
                decision=design["decision_status"], candidates=len(design["candidates"]),
                envelope_sha256=design["envelope"]["envelope_sha256"], engineering_release=False)
    if name == "FRFfailure":
        require(not design.get("selected") and case["decision"] == "NEEDS_USER_DECISION" and
                case["candidates"] > 0 and all("FRF_Z" in c["failures"] for c in design["candidates"]),
                "known FRF failure was not reproduced")
        try:
            facade.export_delivery(design, output_dir=dest / "rejected")
        except ValueError as error:
            require("no verified candidate" in str(error) and not (dest / "rejected").exists(), str(error))
            case.update(blocked=str(error), limits_failed=[x["failures"] for x in design["candidates"]])
        else:
            raise AssertionError("unverified scheme was exported")
    else:
        c = design["selected"]
        require(c["hard_gates_passed"] and c["reaction_gate"]["passed"] and
                c["buckling"]["evaluated_states"] == c["metrics"]["states"], "incomplete gates")
        ir = facade.cad_manifest(design, output_dir=dest / "cad")
        joints = facade.submodel_extract(design, output_dir=dest / "joints")
        bundle = facade.export_delivery(design, output_dir=dest / "bundle")
        cad = json.loads((dest / "cad/manifest.json").read_bytes())
        require(cad["physics_sha256"] == design["physics_sha256"] and
                len(cad["instances"]) == c["cad_summary"]["instances"] == ir["summary"]["instances"], "CAD mismatch")
        require(joints["provenance"] == bundle["provenance"] == design["provenance"] and not joints["analysis_run"],
                "evidence or mode mismatch")
        replay = facade.verify_replay(bundle["paths"]["manifest_json"], expected_provenance=design["provenance"])
        require(replay["verified"] and replay["files_valid"] == replay["files_checked"] == 9 and
                replay["engineering_release"] is False, "invalid replay")
        case.update(provenance=design["provenance"], metrics={key: c["metrics"][key] for key in
                    ["states", "mass_kg", "rail_kn", "seat_kn", "k_nom", "k_105", "k_park",
                     "broadband_acc_2pct", "broadband_acc_1pct", "buckling_lambda"]},
                    screening=c["surrogate_screen"]["action"], instances=len(cad["instances"]),
                    unique_parts=len(cad["parts"]), joints=[j["joint_kind"] for j in joints["joints"]],
                    bom_rows=bundle["bom_lines"], toe_gussets=len(c["cad_summary"]["toe_gusset_ids"]),
                    replay=dict(files_checked=replay["files_checked"], verified=replay["verified"],
                                manifest_sha256=bundle["manifest_sha256"]))
        require("dfm_bolted_splice_flange" in case["joints"], "missing splice")
    case["seconds"] = round(perf_counter() - begin, 3)
    print(name, case["decision"], case.get("instances"), case["seconds"], flush=True)
    return case


def main():
    from IntelligentDesignEngine.deep_span.m4_facade.envelopes import output_folder
    work = output_folder(ROOT / "LlmWpfPrototype/.build_out/audit" / ("matrix_" + uuid4().hex))
    work.mkdir(parents=True)
    for key in ("TMP", "TEMP", "TMPDIR", "NUMBA_CACHE_DIR", "MPLCONFIGDIR", "XDG_CACHE_HOME"):
        os.environ[key] = str(work)
    os.environ.update(OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1",
                      PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    with ProcessPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(evaluate, work, req) for req in CASES]
        results = [f.result() for f in futures]
    output = work / "domain_matrix.json"
    output.write_text(json.dumps(dict(engineering_release=False, native_sessions=False,
                      completed_utc=datetime.now(timezone.utc).isoformat(), cases=results),
                      ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output.relative_to(ROOT), flush=True)


if __name__ == "__main__":
    main()
