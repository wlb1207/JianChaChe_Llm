"""WPF frozen requests. Keep calibrated and controlled APDL geometry separate."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from wave2e_geometry import BASE_ANGLE, SIDE_FIELDS, TOPOLOGIES, layout_fields, normalize_layout

STUDY = "wave4b_ui_concept"


def desktop_design(request):
    """The nominal 32 degree UI lock preserves the measured symmetric byte stream."""
    custom = request["custom_angle_mode"]
    angle = request["arm_angle_deg"]
    family = request["brace_topology"]
    if type(custom) is not bool or (not custom and angle != BASE_ANGLE):
        raise ValueError("The locked arm must use the measured chord axis")
    if any(k in request for k in SIDE_FIELDS[:-2]):
        raise ValueError("A symmetric desktop request cannot override individual arms")
    result = dict(request)
    del result["custom_angle_mode"]
    count = result["n2"]
    layout = normalize_layout(dict(result, n2_left=count, n2_right=count))
    if custom or family != "standard":
        result.update(layout)
    else:
        # layout_fields deliberately classifies *any* side key as a research
        # concept. The unchanged measured frame must retain its native mapping.
        del result["arm_angle_deg"], result["brace_topology"]
    return result


def read_request(args):
    from adaptive_layout import strict_bridge
    from design_contract import normalize_design
    from design_space_contract import mapping_review
    from design_status import MappingRequired

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.tag) or Path(args.tag).is_reserved():
        raise ValueError("Invalid batch name")
    original = args.spec.read_bytes()
    if hashlib.sha256(original).hexdigest() != args.request_sha256:
        raise ValueError("Frozen design SHA-256 mismatch")
    request = json.loads(original)
    if (request["arm_angle_deg"] != args.arm_angle_deg or request["brace_topology"] != args.brace_topology
            or request["custom_angle_mode"] is not args.custom_angle):
        raise ValueError("CLI angle, mode or topology differs from frozen design")
    _, issues = strict_bridge(request.get("bridge"))
    if issues:
        raise ValueError("，".join(t for _, t in issues))
    design = normalize_design(request)
    mapping = mapping_review(design)
    layout = layout_fields(design)
    if layout:
        if not mapping["apdl_concept_passed"] or mapping["cad_verified_domain"]:
            raise MappingRequired(design, mapping)
    elif not mapping["apdl_geometry_passed"]:
        raise MappingRequired(design, mapping)
    return original, design, layout


def preview(design, layout, figures):
    """Render the actual macro without creating a case or starting any solver."""
    from build_parametric_apdl import render_apdl_macro
    if layout:
        from dynamic_case_registry import _inputs, _params
        from wave3a_cases import analysis
        _, normalized, settings, source = _inputs(design, analysis())
        params = _params(normalized, settings, source.parent)
    else:
        from project_loads import candidate_params, physical_spec
        from run_section_design import analysis_spec
        n1, n2 = design["n1"], design["n2"]
        spec = physical_spec(design["bridge"], n1, n2, analysis_spec(design, figures))
        params = candidate_params(n1, n2, spec, design["bridge"]["rated_load_kn"], True)
    commands, meta = render_apdl_macro(params, layout_2e=layout)
    frame = meta.get("frame_2e")
    if layout and (not frame or frame["layout"] != layout or frame["topology"]["tag"] != layout["brace_topology"]):
        raise ValueError("Generated frame does not match requested layout")
    return dict(arm_angle_deg=frame["layout"]["arm_angle_deg"] if frame else params.arm_angle_deg,
                brace_topology=frame["topology"]["tag"] if frame else "standard",
                concept_only=bool(frame), macro_sha256=hashlib.sha256(commands.encode("ascii")).hexdigest(),
                nodes=meta["kps"], lines=meta["lines"], engineering_release=False, whole_vehicle_verified=False)


def run_desktop(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--request-sha256", required=True)
    parser.add_argument("--arm-angle-deg", type=float, required=True)
    parser.add_argument("--brace-topology", choices=TOPOLOGIES, required=True)
    parser.add_argument("--custom-angle", action="store_true")
    parser.add_argument("--modal", action="store_true")
    parser.add_argument("--figures", action="store_true")
    parser.add_argument("--footprint", action="store_true")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args(argv)
    from design_status import MappingRequired
    try:
        original, design, layout = read_request(args)
        if not args.run:
            print(json.dumps(preview(design, layout, args.figures), allow_nan=False))
            return
        if not layout:
            from run_section_design import main
            flags = [f"--{k}" for k in ("modal", "figures", "footprint") if getattr(args, k)]
            main(["apdl", "--spec", str(args.spec), "--tag", args.tag, *flags], original=original)
            return
        if args.modal or args.figures or args.footprint:
            raise ValueError("APDL_CONCEPT admits the registered static envelope only")
        from dynamic_case_registry import register_case, verify_registration
        from wave3a_cases import analysis
        folder = register_case(design, STUDY, args.tag, dry_run=False, research_concept=True, **analysis())
        verify_registration(folder)
        # Keep the registered audit immutable. Bind the independent WPF readback
        # to the original request and the verified frame, not just a job name.
        result = json.loads((folder / "apdl_audit.json").read_bytes())
        if (result["meta"]["frame_2e"]["layout"] != layout or not result["concept_only"]
                or result["engineering_release"] or result["cad_verified"]):
            raise ValueError("APDL_CONCEPT audit mismatch")
        result.update(request_sha256=args.request_sha256, whole_vehicle_verified=False)
        with (folder / "wpf_result.json").open("x", encoding="utf8") as stream:
            json.dump(result, stream, allow_nan=False, ensure_ascii=False)
    except MappingRequired as exc:
        print(str(exc))
        raise SystemExit(2) from None


def desktop_gate(request):
    """Keep all eleven 3A routing fields (including its 42-row diagnostics) intact."""
    from closed_loop_protocol import clean_route
    from design_contract import normalize_design
    from project_loads import bridge_wind
    from wave4d_screening import METRICS, screen_candidates

    design = normalize_design(request)
    design["bridge"]["wind_q_pa"] = bridge_wind(design["bridge"])
    route = clean_route(design)
    result = {key: route.get(key) for key in (
        "status", "allow_surrogate_sort", "direct_ansys_required", "final_ansys_required",
        "clean_training_sample_count", "clean_only", "quarantine_excluded", "reason", *METRICS)}
    # The expanded pool has its own distances. Never overwrite the old gate's
    # thresholds, diagnostics or decision with a prediction from another pool.
    preview = screen_candidates([request])["candidates"][0]
    result["screening_metrics"] = {key: preview.pop(key) for key in METRICS}
    return {**result, **preview}


if __name__ == "__main__":
    from wave4d_screening import screen_candidates
    if sys.argv[1:] == ["--gate"]:
        output = desktop_gate(json.load(sys.stdin))
    elif sys.argv[1:] == ["--screen-candidates"]:
        output = screen_candidates(json.load(sys.stdin))
    else:
        raise SystemExit("Use --gate or --screen-candidates with JSON on stdin")
    print(json.dumps(output, allow_nan=False, ensure_ascii=False))
