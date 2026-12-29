"""Repeat the new 31.6 m case with the production CLI in separate processes."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from IntelligentDesignEngine.deep_span.l4_dxf import write_ascii_dxf
from IntelligentDesignEngine.deep_span.m4_facade.contracts import require_research_only
from IntelligentDesignEngine.deep_span.m4_facade.envelopes import output_folder

PYTHON = Path(r"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe")
CLI = "IntelligentDesignEngine.deep_span.m4_facade.cli"
PROFILE = [(-7300, 0), (7300, 0), (11250, 2980), (15800, 3220), (15800, 3680),
           (-15800, 3680), (-15800, 3220), (-11260, 3010)]
OBSTACLE = [(2850, -150), (3300, -150), (3300, -15), (2850, -15)]
WEIGHTS = dict(safety_margin=30, stiffness_dynamic=30, clearance_coverage=20, cost_fab=15, mass_lightweight=5)


def save(path, payload):
    require_research_only(payload)
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(payload, out, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        out.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / ("repeat_" + datetime.now().strftime("%Y%m%d_%H%M%S")))
    args = parser.parse_args()
    target = output_folder(args.output)
    if not target.is_relative_to(HERE) or not PYTHON.is_file():
        raise ValueError("use a new directory under facade_wpf and the configured E: Python")
    temp = output_folder(ROOT / "LlmWpfPrototype/.build_out/temp")
    temp.mkdir(parents=True, exist_ok=True)
    target.mkdir(exist_ok=False)
    env = {k: v for k, v in os.environ.items() if k.upper() in
           ("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "PROGRAMFILES", "NUMBER_OF_PROCESSORS")}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    for key in ("TEMP", "TMP", "TMPDIR", "MPLCONFIGDIR", "NUMBA_CACHE_DIR", "HOME", "USERPROFILE", "XDG_CACHE_HOME"):
        env[key] = str(temp)
    for key, name in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
        path = temp / "AppData" / name
        path.mkdir(parents=True, exist_ok=True)
        env[key] = str(path)
    steps = []

    def call(command, **request):
        start = perf_counter()
        result = subprocess.run([str(PYTHON), "-B", "-X", "utf8", "-m", CLI, command], cwd=ROOT, env=env,
                                capture_output=True, timeout=900, input=json.dumps(request, ensure_ascii=False).encode())
        data = json.loads(result.stdout)
        require_research_only(data)
        if result.returncode or data.get("status") != "PASS" or data.get("engineering_release") is not False:
            raise RuntimeError(command + " failed: " + str(data.get("error_type", "verification")))
        steps.append(dict(command=command, exit=result.returncode, seconds=round(perf_counter() - start, 3),
                          decision=data.get("decision_status"), engineering_release=False))
        print(command, steps[-1]["seconds"], data.get("decision_status", data["status"]), flush=True)
        return data

    drawing = target / "custom_31_6.dxf"
    drawing.write_text(write_ascii_dxf(lwpolylines=[
        dict(layer="BRIDGE_SECTION", vertices=PROFILE, closed=True),
        dict(layer="OBSTACLE", vertices=OBSTACLE, closed=True)]), encoding="ascii", newline="\n")
    section = call("parse-dxf", dxf_path=str(drawing), span_m=31.6, rail_count=3,
                   name="自定义非对称箱梁 31.6 m", output_dir=str(target / "section"))
    envelope = json.loads((target / "section/envelope.json").read_bytes())
    if (section["envelope"] != envelope or envelope["schema"] != "L4-ENVELOPE-1"
            or envelope["polyline"] != list(map(list, PROFILE)) or envelope["obstacles"] != [list(map(list, OBSTACLE))]):
        raise RuntimeError("survey changed")
    initial = call("design-universal", envelope=envelope, weights=WEIGHTS)
    save(target / "initial_design.json", initial)
    if initial["decision_status"] != "READY":
        raise RuntimeError(initial.get("reason"))
    stock = initial["selected"]["zones"]["web_bracing"]
    instruction = f"保持登车接口不变，{stock} 断货，减重优先。"
    turn = call("steering", design=initial, steering_text=instruction)
    design = turn.pop("design")
    if (design["decision_status"] != "READY" or design["selected_design_id"] == initial["selected_design_id"]
            or design["envelope"] != envelope or not all(design["selected"]["hard_gates"].values())):
        raise RuntimeError("invalid steering result")
    save(target / "steering.json", turn)
    save(target / "steered_design.json", design)
    panel = call("evolution-panel")
    if panel["events_sha256"] != design["evolution_panel"]["events_sha256"]:
        raise RuntimeError("event source changed")
    save(target / "evolution.json", panel)
    save(target / "evolution_summary.json", {k: v for k, v in panel.items()
         if k not in ("events", "rejected_events", "sigma_curve", "heldout_mae_curve", "causal_memory_ids")})
    cad = call("cad-manifest", design=design, output_dir=str(target / "cad"))
    joints = call("submodel-extract", design=design, output_dir=str(target / "joints"))
    if joints["analysis_run"] or "dfm_bolted_splice_flange" not in {j["joint_kind"] for j in joints["joints"]}:
        raise RuntimeError("unexpected local analysis or missing splice")
    kit = call("export-delivery", design=design, output_dir=str(target / "delivery"))
    receipt = call("verify-replay", manifest_path=kit["paths"]["manifest_json"],
                   expected_provenance=design["provenance"])
    if (not receipt["verified"] or receipt["files_valid"] != receipt["files_checked"]
            or not all(r["provenance"] == design["provenance"] for r in (cad, joints, kit))):
        raise RuntimeError("release guard or evidence chain failed")
    save(target / "verification.json", receipt)
    save(target / "run.json", dict(
        completed_utc=datetime.now(timezone.utc).isoformat(), steps=steps, engineering_release=False,
        command_module=CLI, source_sha256=hashlib.sha256(drawing.read_bytes()).hexdigest(),
        span_m=31.6, rails=envelope["rail_seats_mm"], weights=WEIGHTS, steering_text=instruction,
        envelope_sha256=envelope["envelope_sha256"], initial_id=initial["selected_design_id"],
        selected_id=design["selected_design_id"], provenance=design["provenance"],
        events_sha256=panel["events_sha256"], cad_summary=cad["summary"],
        manifest_sha256=kit["manifest_sha256"], verified_files=receipt["files_valid"]))
    print("L4-REPLAY-1 verified", receipt["files_valid"], "engineering_release: false")


if __name__ == "__main__":
    main()
