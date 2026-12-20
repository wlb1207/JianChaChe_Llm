"""3A serial ANSYS case manifest and runner.

Every real case is registered through dynamic_case_registry and therefore passes
the existing solver lock, independent RST audit and WLB archival path.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from dynamic_case_registry import register_case
from portal_interface import offset_for

ROOT = Path(__file__).resolve().parents[2]
RUN_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")
STUDY = "wave3_3a_clean_20261220"
SOURCE_TSV = Path(r"E:\ANSYS_APDL_Workspace\runs\wave2_2e_20261219\frame_standard\adaptive_body_extremes.tsv")
PORTAL_SOURCE_TSV = Path(r"E:\ANSYS_APDL_Workspace\runs\wave2_2c_20261218\h100_axes\adaptive_body_extremes.tsv")
CARDS = {
    "Q460C": "40bf5b102f87ac386367fa8d54a88c16bec3bcf3565a9ada4356c89c6cdf84d8",
    "6061-T6": "b46abd0746b3949d54d086a3f6f8bab418b9f1eb2a28f14aba5e1532ee9adb2c",
}
BRIDGE = {
    "bottom_width_mm": 7400.0, "deck_total_width_mm": 15600.0, "girder_height_mm": 3400.0,
    "inspection_targets": ["soffit", "web", "wing_soffit"], "is_streamlined_box": False,
    "max_reach_mm": 3300.0, "min_clearance_mm": 150.0, "name": "3A_unified_bridge",
    "nose_tip_height_mm": None, "rail_gauge_mm": 4200.0, "rail_mode": "fixed", "rated_load_kn": 20.0,
    "walkway_to_soffit_mm": 2000.0, "web_top_width_mm": 11000.0, "wind_q_pa": 125.0,
    "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
}
STEEP_BRIDGE = {**BRIDGE, "name": "3A_controlled_steep_box", "bottom_width_mm": 5200.0,
               "deck_total_width_mm": 9000.0, "girder_height_mm": 5200.0, "web_top_width_mm": 6200.0,
               "wing_root_thick_mm": 250.0, "wing_tip_thick_mm": 120.0}


def material_profile(code: str) -> dict:
    if code == "Q460C":
        return {"cards_sha256": CARDS[code], "truss": code, "portal": "Q355B", "guard": "Q355B",
                "plate": "Q355B", "plate_mm": [4.0, 4.0, 4.0], "p16_mm": 4.0}
    if code == "6061-T6":
        return {"cards_sha256": CARDS[code], "truss": code, "portal": "Q355B", "guard": code,
                "plate": "Q355B", "plate_mm": [4.0, 4.0, 4.0], "p16_mm": 4.0}
    raise ValueError(code)


def design(*, n1: int, n2: int, b: float = 70.0, h: float = 70.0, t: float = 5.0,
           material: str = "Q355B", inner_delta: float = 0.0, arm_delta: float = 0.0,
           layout: dict | None = None, bridge: dict | None = None) -> dict:
    d = {"bridge": dict(bridge or BRIDGE), "chord_mm": [b, h, t], "col70_mm": 5.0,
         "material": material, "n1": n1, "n2": n2, "web_mm": 5.0,
         "portal7_offset_mm": float(offset_for(h)) if h > 85.0 else 0.0}
    d["bridge"]["rail_gauge_mm"] = 1050.0 * n1
    if material != "Q355B":
        d["material_profile"] = material_profile(material)
    if inner_delta:
        d["inner_delta_mm"] = inner_delta
        d["bridge"]["rail_gauge_mm"] = 1050.0 * n1 + 2.0 * inner_delta
    if arm_delta:
        d["arm_delta_mm"] = arm_delta
    if layout:
        d.update(layout)
        d["bridge"] = dict(bridge or STEEP_BRIDGE)
    return d


def analysis(*, p16_mesh_mm: float = 40.0, p16_source: Path | None = None,
             linear_solver: str = "pcg4") -> dict:
    return {"full_envelope": True, "wind_distribution_mode": "tributary", "wind_cx": 1.30,
            "p16_mode": "bearing", "p16_mesh_mm": p16_mesh_mm,
            "p16_extremes_tsv": str(p16_source or SOURCE_TSV),
            "end_load_mode": "plate", "eccentric_ratio": 1.0, "lc7_footprint_mm": 200.0,
            "test_load_split": "legacy_scaled", "task_limit_mm": 48.0, "measured_web_override": True,
            "do_modal": 0, "do_fatigue": 0, "do_png": 0, "linear_solver": linear_solver,
            "keypoint_decimals": 9, "convention_version": "0A-3A",
            "equilibrium_moment_tol_nmm": 2.0}


def layout(*, n2_left: int = 5, n2_right: int = 5, half_left: int = 0, half_right: int = 0,
           angle: float = 31.890791801845708, topology: str = "standard",
           delta_left: float = 0.0, delta_right: float = 0.0) -> dict:
    return {"n2_left": n2_left, "n2_right": n2_right, "arm_delta_left_mm": delta_left,
            "arm_delta_right_mm": delta_right, "arm_delta_mm": delta_left, "half_bay_left": half_left,
            "half_bay_right": half_right, "arm_angle_deg": angle, "brace_topology": topology}


def initial_specs() -> list[tuple[str, dict, dict]]:
    specs: list[tuple[str, dict, dict]] = []
    for i, (n1, n2) in enumerate([(2, 4), (3, 4), (3, 5), (4, 5), (4, 6), (4, 7),
                                   (5, 5), (5, 6), (6, 5), (7, 5)]):
        specs.append((f"grid_{n1}x{n2}", design(n1=n1, n2=n2), analysis()))
    for name, delta in [("gauge_minus75", -75.0), ("gauge_plus125", 125.0), ("gauge_plus200", 200.0),
                        ("gauge_minus125", -125.0)]:
        specs.append((name, design(n1=4, n2=5, inner_delta=delta), analysis()))
    for name, delta in [("arm_minus150", -150.0), ("arm_plus100", 100.0), ("arm_plus200", 200.0)]:
        specs.append((name, design(n1=4, n2=5, arm_delta=delta), analysis()))
    for name, b, h, t, mat in [
        ("sec_60x80x5", 60.0, 80.0, 5.0, "Q355B"), ("sec_70x70x6", 70.0, 70.0, 6.0, "Q355B"),
        ("sec_70x100x5", 70.0, 100.0, 5.0, "Q355B"), ("sec_80x80x6", 80.0, 80.0, 6.0, "Q355B"),
        ("sec_80x100x6", 80.0, 100.0, 6.0, "Q355B"), ("sec_100x100x6", 100.0, 100.0, 6.0, "Q460C"),
        ("sec_100x120x6_al", 100.0, 120.0, 6.0, "6061-T6"),
    ]:
        specs.append((name, design(n1=4, n2=5, b=b, h=h, t=t, material=mat), analysis()))
    specs.extend([
        ("topology_standard_oem", design(n1=4, n2=5, layout=layout(topology="standard")), analysis()),
        ("topology_frxfr_30", design(n1=4, n2=5, layout=layout(topology="FRXFR", angle=30.0)), analysis()),
        ("topology_kbrace_36", design(n1=4, n2=5, layout=layout(topology="K_BRACE", angle=36.0)), analysis()),
        ("topology_xbrace_asym42", design(n1=4, n2=5, layout=layout(n2_left=5, n2_right=6, half_left=1,
                                                                  angle=42.0, topology="X_BRACE",
                                                                  delta_left=-40.0, delta_right=50.0)), analysis()),
    ])
    return specs


def active_specs() -> list[tuple[str, dict, dict]]:
    return [
        ("active_topology_frxfr_30", design(n1=4, n2=5,
            layout=layout(topology="FRXFR", angle=30.0)), analysis()),
        ("active_topology_kbrace_36", design(n1=4, n2=5,
            layout=layout(topology="K_BRACE", angle=36.0)), analysis()),
        ("active_topology_xbrace_42", design(n1=4, n2=5,
            layout=layout(n2_left=5, n2_right=6, half_left=1, angle=42.0,
                          topology="X_BRACE", delta_left=-40.0, delta_right=50.0)), analysis()),
        ("active_topology_standard_30", design(n1=4, n2=5,
            layout=layout(topology="standard", angle=30.0)), analysis()),
        ("active_grid_3x4", design(n1=3, n2=4), analysis()),
        ("active_gauge_plus200", design(n1=4, n2=5, inner_delta=200.0),
            analysis(linear_solver="sparse")),
    ]


def clean40_archived_case_ids() -> list[str]:
    """Return the deterministic 3A 40 mm cases admitted to the clean pool.

    The list is an evidence manifest. Existing folders remain immutable after
    their receipt is written, so rerunning this function is intentionally not
    a resume or replacement operation.
    """
    return [case_id for case_id, _design, _analysis in clean_specs()]


def clean40_manifest() -> dict:
    return {
        "convention_version": "0A-3A",
        "p16_mesh_mm": 40.0,
        "equilibrium_moment_tol_nmm": 2.0,
        "archived_case_ids": clean40_archived_case_ids(),
        "archived_count": len(clean40_archived_case_ids()),
        "failed_attempts_retained_on_e": [
            "wave3_3a_20261220/wave3_3a_20261220/clean40_tol10_gauge_plus200",
            "wave3_3a_20261220/wave3_3a_20261220/clean40_tol10_n1_6_n2_5_sec80",
            "wave3_3a_20261220/wave3_3a_20261220/plate100_mesh10",
            "wave3_3a_clean_20261220/plate100_mesh10",
        ],
        "deprecated_diagnostic_roots_retained": [
            "wave3_3a_20261220/wave3_3a_20261220",
            "wave2_2e_20261219/*_p11beamnearest3_2e",
            "wave2_2e_20261219/angle_42_steep_p17_6mm_2e",
        ],
    }


def clean_specs() -> list[tuple[str, dict, dict]]:
    """Reproducible 3A solve set after the P16 mapping dry-run screen.

    The 15 mm cases are retained as global-response samples with their local
    P16 stress explicitly marked mesh-sensitive.  The four topology cases use
    the locked 40 mm global mesh and the already registered 2E layout contract.
    """
    selected = [
        # Cross-topology strata required for the clean 3A training pool.
        ("grid_2x4", 2, 4, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_3x4", 3, 4, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_3x5", 3, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_4x5", 4, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_4x6", 4, 6, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_4x7", 4, 7, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_5x5", 5, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_5x6", 5, 6, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_6x5", 6, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("grid_7x5", 7, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 0.0),
        ("gauge_minus75", 4, 5, 70.0, 70.0, 5.0, "Q355B", -75.0, 0.0),
        ("gauge_plus125", 4, 5, 70.0, 70.0, 5.0, "Q355B", 125.0, 0.0),
        ("gauge_plus200", 4, 5, 70.0, 70.0, 5.0, "Q355B", 200.0, 0.0),
        ("gauge_minus125", 4, 5, 70.0, 70.0, 5.0, "Q355B", -125.0, 0.0),
        ("arm_minus150", 4, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, -150.0),
        ("arm_plus100", 4, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 100.0),
        ("arm_plus200", 4, 5, 70.0, 70.0, 5.0, "Q355B", 0.0, 200.0),
        ("sec_60x80x5", 4, 5, 60.0, 80.0, 5.0, "Q355B", 0.0, 0.0),
        ("sec_70x70x6", 4, 5, 70.0, 70.0, 6.0, "Q355B", 0.0, 0.0),
        ("sec_70x100x5", 4, 5, 70.0, 100.0, 5.0, "Q355B", 0.0, 0.0),
        ("sec_80x80x6", 4, 5, 80.0, 80.0, 6.0, "Q355B", 0.0, 0.0),
        ("sec_80x100x6", 4, 5, 80.0, 100.0, 6.0, "Q355B", 0.0, 0.0),
        ("sec_100x100x6", 4, 5, 100.0, 100.0, 6.0, "Q460C", 0.0, 0.0),
        ("sec_100x120x6_al", 4, 5, 100.0, 120.0, 6.0, "6061-T6", 0.0, 0.0),
    ]
    result = []
    for name, n1, n2, b, h, t, material, inner_delta, arm_delta in selected:
        spec = design(n1=n1, n2=n2, b=b, h=h, t=t, material=material,
                      inner_delta=inner_delta, arm_delta=arm_delta)
        solver = "sparse" if name == "gauge_plus200" else "pcg4"
        result.append((f"clean40_{name}", spec,
                       analysis(p16_source=PORTAL_SOURCE_TSV if h > 85. else SOURCE_TSV,
                                linear_solver=solver)))
    return result


def run_clean_specs() -> list[dict]:
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    results = []
    for case_id, spec, opts in clean_specs():
        requested_case_id = case_id
        retry = 0
        while (RUN_ROOT / STUDY / case_id).exists():
            folder = RUN_ROOT / STUDY / case_id
            registration = folder / "registration.json"
            receipt = folder / "archive_receipt.json"
            if registration.is_file() and receipt.is_file():
                try:
                    reg = json.loads(registration.read_text(encoding="utf-8"))
                    rec = json.loads(receipt.read_text(encoding="utf-8"))
                    if (reg.get("status") == "ARCHIVED" and int(rec.get("case_pending", 1)) == 0
                            and int(rec.get("case_unconfirmed", 1)) == 0):
                        row = {"case_id": case_id, "status": "ARCHIVED_EXISTING", "folder": str(folder)}
                        results.append(row)
                        print(json.dumps(row, ensure_ascii=False), flush=True)
                        break
                except (OSError, ValueError, TypeError):
                    pass
            retry += 1
            case_id = f"{requested_case_id}_retry{retry}"
        else:
            case_id = case_id
        if results and results[-1].get("case_id") == case_id and results[-1].get("status") == "ARCHIVED_EXISTING":
            continue
        try:
            folder = register_case(spec, STUDY, case_id, runs_root=RUN_ROOT, dry_run=False,
                                   research_concept=False, **opts)
            row = {"case_id": case_id, "status": "ARCHIVED", "folder": str(folder)}
        except Exception as exc:
            row = {"case_id": case_id, "status": "AUDIT_FAILED_OR_MAPPING_REJECTED", "error": f"{type(exc).__name__}: {exc}"}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return results


def run_specs(specs: list[tuple[str, dict, dict]]) -> list[dict]:
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    results = []
    for case_id, spec, opts in specs:
        folder = register_case(spec, STUDY, case_id, runs_root=RUN_ROOT, dry_run=False,
                               research_concept=False, **opts)
        results.append({"case_id": case_id, "folder": str(folder)})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    return results


def run_active_specs() -> list[dict]:
    """Run the six Round-0 active-learning selections serially.

    Each result is reported independently so a mapping or post-audit failure
    leaves its E-drive evidence in place and does not hide later selections.
    """
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    results = []
    for requested_case_id, spec, opts in active_specs():
        case_id = requested_case_id
        retry = 0
        existing = RUN_ROOT / STUDY / case_id
        if (existing / "registration.json").is_file() and (existing / "archive_receipt.json").is_file():
            try:
                registration = json.loads((existing / "registration.json").read_text(encoding="utf-8"))
                receipt = json.loads((existing / "archive_receipt.json").read_text(encoding="utf-8"))
                if (registration.get("status") == "ARCHIVED"
                        and int(receipt.get("case_archived", 0)) >= 1
                        and int(receipt.get("case_pending", 0)) == 0
                        and int(receipt.get("case_unconfirmed", 0)) == 0):
                    row = {"case_id": case_id, "status": "ARCHIVED_EXISTING", "folder": str(existing)}
                    results.append(row)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    continue
            except (OSError, ValueError, TypeError):
                pass
        while existing.exists():
            retry += 1
            case_id = f"{requested_case_id}_retry{retry}"
            existing = RUN_ROOT / STUDY / case_id
        try:
            folder = register_case(spec, STUDY, case_id, runs_root=RUN_ROOT, dry_run=False,
                                   research_concept=False, **opts)
            row = {"case_id": case_id, "requested_case_id": requested_case_id,
                   "status": "ARCHIVED", "folder": str(folder)}
        except Exception as exc:
            row = {"case_id": case_id, "requested_case_id": requested_case_id,
                   "status": "AUDIT_FAILED_OR_MAPPING_REJECTED",
                   "error": f"{type(exc).__name__}: {exc}"}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", action="store_true")
    parser.add_argument("--run-initial", action="store_true")
    parser.add_argument("--run-active", action="store_true")
    parser.add_argument("--run-clean", action="store_true")
    parser.add_argument("--run-plate40", action="store_true")
    parser.add_argument("--run-plate", action="store_true")
    parser.add_argument("--run-plate25", action="store_true")
    parser.add_argument("--run-plate10", action="store_true")
    args = parser.parse_args()
    if args.manifest:
        print(json.dumps({"initial": [x[0] for x in initial_specs()], "active": [x[0] for x in active_specs()],
                          "plate": ["plate100_mesh40", "plate100_mesh25", "plate100_mesh15", "plate100_mesh10"],
                          "clean40": clean40_manifest()}, ensure_ascii=False, indent=2))
        return 0
    if args.run_plate40:
        base = design(n1=4, n2=5, b=70.0, h=70.0, t=5.0)
        case_id = "plate100_mesh40"
        retry = 0
        while (RUN_ROOT / STUDY / case_id).exists():
            retry += 1
            case_id = f"plate100_mesh40_retry{retry}"
        run_specs([(case_id, base, analysis(p16_mesh_mm=40.0, linear_solver="pcg4"))])
    elif args.run_plate25:
        base = design(n1=4, n2=5, b=70.0, h=70.0, t=5.0)
        run_specs([("plate100_mesh25", base, analysis(p16_mesh_mm=25.0))])
    elif args.run_plate:
        base = design(n1=4, n2=5, b=70.0, h=70.0, t=5.0)
        run_specs([("plate100_mesh15", base, analysis(p16_mesh_mm=15.0))])
    elif args.run_plate10:
        base = design(n1=4, n2=5, b=70.0, h=70.0, t=5.0)
        run_specs([("plate100_mesh10", base, analysis(p16_mesh_mm=10.0))])
    elif args.run_initial:
        run_specs(initial_specs())
    elif args.run_active:
        run_active_specs()
    elif args.run_clean:
        run_clean_specs()
    else:
        parser.error("select --manifest, --run-plate40, --run-plate25, --run-plate, --run-plate10, --run-initial, --run-active or --run-clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
