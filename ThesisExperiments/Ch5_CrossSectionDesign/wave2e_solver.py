"""Run one explicitly registered Wave 2E APDL concept case.

This entry point is serial by construction. It uses the existing dynamic Ch5
registry, ``solver_execution_lock(DEFAULT_RUNS)``, and the archive handoff that
the registry calls after the independent RST audit. It never starts CAD or an
online model.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import dynamic_case_registry as reg
from wave2e_cases import CAD_ROOT, RUNS_ROOT, STUDY, design_cases, read_json


BASE_RUN = RUNS_ROOT / STUDY / "verified_frxfr"
SOURCE_TSV = CAD_ROOT / "Base45" / "placement_evidence" / reg.TSV

CASE_IDS = {
    # The earlier interrupted directories are preserved as evidence.  Every
    # resumed solve gets a new ASCII directory so a partial case is never
    # resumed or overwritten.
    "asymmetric_half_x": "asym_half_x_36_clean_r11_2e",
    "angle_36": "angle_36_steep_2e",
    "angle_42": "angle_42_steep_p17_6mm_r4_2e",
    "wide_flat_36_control": "angle_36_wide_flat_collision_2e",
}


def _base_design() -> dict:
    path = BASE_RUN / "design.json"
    if not path.is_file():
        raise FileNotFoundError(f"Missing saved 2E baseline design: {path}")
    return read_json(path)


def prepare(case: str) -> tuple[dict, dict]:
    if case not in CASE_IDS:
        raise ValueError(f"Unknown 2E case: {case}")
    design = _base_design()
    requested = design_cases()[case]
    for key in (
        "n1", "n2_left", "n2_right", "arm_delta_left_mm", "arm_delta_right_mm",
        "half_bay_left", "half_bay_right", "arm_angle_deg", "brace_topology",
        "bridge", "material_profile",
    ):
        design[key] = requested[key]
    design["n2"] = requested["n2_left"]
    # The saved 2E baseline carries the measured 2D outline. New research
    # cases bind an explicit bridge envelope below, so the old outline cannot
    # silently conflict with its dimensions.
    design.pop("outline", None)
    design.pop("confirmation", None)
    # Keep the canonical scalar equal to the left seed so layout normalization
    # can detect conflicting source geometry.  The registry maps it to zero in
    # the APDL parameters because 2E applies the two side offsets separately.
    design["arm_delta_mm"] = requested["arm_delta_left_mm"]
    options = {
        "p16_mode": "bearing",
        "p16_mesh_mm": 40.0,
        "end_load_mode": "plate",
        "eccentric_ratio": 1.0,
        "task_limit_mm": 48.0,
        "test_load_split": "legacy_scaled",
        "full_envelope": True,
        "wind_cx": 1.30,
        "lc7_footprint_mm": 200.0,
        "measured_web_override": True,
        "linear_solver": "default",
        "keypoint_decimals": 9,
        "do_modal": 0,
        "do_fatigue": 0,
        "do_png": 0,
        "p16_extremes_tsv": str(SOURCE_TSV),
    }
    return design, options


def run(case: str) -> Path:
    design, options = prepare(case)
    case_id = CASE_IDS[case]
    folder = RUNS_ROOT / STUDY / case_id
    if folder.exists():
        raise FileExistsError(f"Refusing to resume or replace existing case: {folder}")
    folder = reg.register_case(
        design, STUDY, case_id, runs_root=RUNS_ROOT, dry_run=False,
        research_concept=True, **options,
    )
    reg.verify_registration(folder)
    registration = read_json(folder / "registration.json")
    print(case_id, registration["status"], registration["archive_receipt"], flush=True)
    return folder


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=tuple(CASE_IDS))
    args = parser.parse_args()
    run(args.case)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
