"""Execute canonical and legacy designs using the shared calibrated evaluation."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from design_contract import design_bytes, design_hash, joint_acceptance, normalize_design
from design_search import evaluate_candidate
from envelope_solver import BridgeCrossSectionInput
from llm_closed_loop_engine import RUNS_ROOT

CAD = Path(r"E:\SolidWorks_CAD_Workspace\models\generate_car.py")
EXPORTS = Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1")


def analysis_spec(design, figures=False):
    """Use the same dimensions and eccentricity for layout, cache identity and APDL."""
    from project_loads import bridge_wind
    b, h, t = design["chord_mm"]
    return dict(spec_id="CUSTOM", label=f"{b}x{h}x{t}", outline=design.get("outline"),
                arm_delta_mm=design.get("arm_delta_mm", 0.), wind_q_pa=bridge_wind(design["bridge"]),
                portal7_offset_mm=design.get("portal7_offset_mm", 0.),
                chord_b_mm=b, chord_h_mm=h, chord_t_mm=t, web_t_mm=design["web_mm"],
                col70_t_mm=design["col70_mm"], export_figures=figures,
                **{key: design[key] for key in ("material_profile", "confirmation",
                    "custom_outer_flat_mm", "topology_tag") if key in design})


def main(argv=None, *, original=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["cad", "apdl", "validate"])
    parser.add_argument("--footprint", action="store_true")
    parser.add_argument("--figures", action="store_true")
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--modal", action="store_true", help="Calibrated evaluation includes modal analysis")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.tag):
        parser.error("Invalid run folder name")
    if original is None:
        original = args.spec.read_bytes()
    request = json.loads(original)
    from profile_confirmation import Incomplete, refusal
    drawing = "source_kind" in request or "confirmation" in request
    shape = request.get("outline")
    if drawing or (isinstance(shape, dict) and {"left", "contours"}.intersection(shape)):
        from bridge_design import norm_request
        profile = {k:request[k] for k in ("bridge","outline","source_kind","confirmation") if k in request}
        try:
            norm_request(profile)
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            if not drawing:
                raise
            problem = exc if isinstance(exc, Incomplete) else Incomplete(conflicts=[str(exc)])
            print(json.dumps(refusal(problem), ensure_ascii=False, allow_nan=False))
            raise SystemExit(2) from None
    elif args.stage in ("apdl","cad"):
        from adaptive_layout import strict_bridge
        _, issues = strict_bridge(request.get("bridge"))
        if issues:
            raise ValueError("，".join(t for _, t in issues))
    design = normalize_design(request)
    raw = design_bytes(design)
    from design_space_contract import fidelity, mapping_review, study_native
    from design_status import MappingRequired, mapping_verdict
    mapping = mapping_review(design)
    if args.stage == "validate":
        print(json.dumps({"design_sha256": design_hash(design), "canonical_design": design,
                          "mapping": mapping, "level_c": mapping_verdict(design, mapping),
                          **fidelity(mapping)}, ensure_ascii=False, allow_nan=False))
        return
    if not mapping["apdl_geometry_passed"] or (args.stage == "cad" and mapping["native_blockers"]):
        raise MappingRequired(design, mapping)
    if args.stage == "cad":
        from adaptive_layout import cad_blockers, CAD_REASONS
        blockers = cad_blockers(design)
        if blockers:
            raise ValueError("；".join(CAD_REASONS[c] for c in blockers))
        from wave2c_native import ROOT
        managed = study_native(design)
        if managed and (len(args.tag) > 40 or Path(args.tag).is_reserved()):
            raise ValueError("Invalid native batch ID")
        if ((CAD.parent/args.tag).exists() or (EXPORTS/f"{args.tag}_audit.json").exists()
                or (ROOT/args.tag).exists() or (ROOT/f"{args.tag}_audit.json").exists()):
            raise FileExistsError("需要新的模型副本标识，禁止覆盖旧证据")
    folder = RUNS_ROOT / args.tag
    folder.mkdir(exist_ok=False)
    (folder / "request.json").write_bytes(original)
    (folder / "design.json").write_bytes(raw)
    from adaptive_layout import component_schedule
    (folder / "component_schedule.json").write_text(
        json.dumps(component_schedule(design), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    spec = analysis_spec(design, args.figures)
    evaluation = evaluate_candidate(BridgeCrossSectionInput(**design["bridge"]),
        design["n1"], design["n2"], spec, folder, args.tag)
    if not evaluation["geometry_pass"]:
        raise ValueError("Current task geometry constraints failed")
    physics = json.loads(Path(evaluation["apdl_measured_webs"]["audit_path"]).read_bytes())
    from build_parametric_apdl import ApdlDesignParams, evaluate_apdl_metrics
    physics["audit"] = evaluate_apdl_metrics(physics.get("metrics") or {}, ApdlDesignParams(**physics["params"]))
    physics.update(design_sha256=design_hash(design), design_file=str(folder / "design.json"),
                   request_sha256=hashlib.sha256(original).hexdigest(), evaluation=evaluation)
    if args.stage == "apdl" and (args.footprint or design.get("material_profile",{}).get("p16_mm")):
        from joint_footprint import run_footprint
        zones=run_footprint(ApdlDesignParams(**physics["params"]), folder/"footprint")
        physics["independent_patches"]=zones
        physics["independent_patches_pass"]=all(z["pass"] for z in zones.values())
    if args.figures:
        from section_figures import bind_figures
        bind_figures(physics, folder)
    (folder / "apdl_audit.json").write_text(json.dumps(physics, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.stage == "apdl":
        print(f"apdl {design_hash(design)} {folder / 'apdl_audit.json'}", flush=True)
        return
    python = CAD.parent.parent / ".venv/Scripts/python.exe"
    subprocess.run([str(python), "-B", "-X", "utf8", str(Path(__file__).with_name("adaptive_cad.py")),
                    str(folder/"design.json"), args.tag],check=True)
    if managed:
        from wave2c_native import saved_trial
        model = ROOT / args.tag
        audit = saved_trial(model, design)
        audit_path = folder / "native_joined.json"
    else:
        model = CAD.parent / args.tag
        with (model / "design.json").open("xb") as stream:
            stream.write(raw)
        audit_path = EXPORTS / f"{args.tag}_audit.json"
        audit = json.loads(audit_path.read_bytes())
    audit.update(design_sha256=design_hash(design), design_file=str(model / "design.json"),native_datum_required=True,
                 request_sha256=hashlib.sha256(original).hexdigest(),
                 calibrated_apdl_audit=str(folder / "apdl_audit.json"))
    audit["joint_acceptance"] = joint_acceptance(design, audit, physics)
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "joint_acceptance.json").write_text(json.dumps(audit["joint_acceptance"], ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"cad {design_hash(design)} {audit_path}", flush=True)


if __name__ == "__main__":
    from design_status import MappingRequired
    try:
        main()
    except MappingRequired as exc:
        print(str(exc))
        raise SystemExit(2) from None

