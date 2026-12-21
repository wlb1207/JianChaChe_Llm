"""One immutable input set per Ch5 static run. No historical selection or mass lookup."""
import argparse
from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":  # also under python -I
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_parametric_apdl as ap
from design_contract import CONTRACT_VERSION, design_bytes
from fea_post_audit import bridge_contours
from project_loads import bridge_wind
from solver_execution_lock import solver_execution_lock
from solver_storage import batch_path, nt

JOB = "case"
TSV = "adaptive_body_extremes.tsv"
OPTIONS = dict(full_envelope=True, wind_distribution_mode="tributary", wind_cx=1.30,
               p16_mode="perimeter_control", p16_mesh_mm=40., p16_extremes_tsv=None,
               end_load_mode="nodes", eccentric_ratio=1., lc7_footprint_mm=200.,
               test_load_split="legacy_scaled", task_limit_mm=None, measured_web_override=True,
               do_modal=0, do_fatigue=0, do_png=0, convention_version=None,
               equilibrium_moment_tol_nmm=2.0)
OPTION_KEYS = set(OPTIONS) | {"mesh_esize", "deck_esize", "linear_solver", "keypoint_decimals", "p18_contact_sha256"}
OUTPUTS = {"case.out", "case.rst", "case.err", "metrics.csv", "apdl_audit.json",
           "roof.csv", "p16_uy.csv", "wind_faces.csv", "stair_nodes.csv", "archive_receipt.json"}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _encode(data):
    return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "Duplicate JSON key")
    return result


def _read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def _store(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("xb") as stream:
        stream.write(_encode(data))
    tmp.replace(path)


def _inputs(design, options):
    """Keep the canonical CAD design hash separate from the load hypothesis."""
    from profile_confirmation import confirmed_request
    data = dict(confirmed_request(design))
    from wave2e_geometry import SIDE_FIELDS, layout_fields
    layout = layout_fields(data)
    if layout:
        data.setdefault("n2", layout["n2_left"])
    _require({"n1", "n2"} <= data.keys(), "Missing topology")
    _require(not options.keys() - OPTION_KEYS, "Unknown analysis option")
    for key in OPTION_KEYS & data.keys():
        _require(key not in options, "Duplicate analysis option")
        options[key] = data.pop(key)
    settings = {**OPTIONS, **options}
    _check_mesh(settings)
    _require(all(type(settings[k]) is int and settings[k] == 0 for k in ("do_modal", "do_fatigue", "do_png"))
             and type(settings["measured_web_override"]) is bool
             and settings["wind_distribution_mode"] == "tributary",
             "Dynamic static RST audit requires tributary wind and modal/fatigue/PNG off")
    bridge = dict(data.get("bridge", {}))
    for key in ("wind_q_pa", "rated_load_kn"):
        if key in data:
            _require(key not in bridge or bridge[key] == data[key], "Conflicting project load")
            bridge[key] = data.pop(key)
    if "live_total_n" in data:
        value = data.pop("live_total_n")
        _require(type(value) in (int, float) and bridge.setdefault("rated_load_kn", value/1000)*1000 == value,
                 "Conflicting live load")
    _require(type(bridge.get("rated_load_kn")) in (float, int), "Supply rated_load_kn or live_total_n")
    if "inner_delta_mm" in data:
        delta = data["inner_delta_mm"]
        _require(type(delta) in (int, float) and math.isfinite(delta), "Invalid inner delta")
        if delta and not bridge.get("rail_mode"):
            bridge.update(rail_mode="fixed", rail_gauge_mm=1050*data["n1"]+2*delta)
    if "chord" in data:
        _require("chord_mm" not in data, "Duplicate chord")
        section = data.pop("chord")
        data["chord_mm"] = [section[k] for k in "bht"] if isinstance(section, dict) else section
    if "web" in data:
        _require("web_mm" not in data, "Duplicate web")
        data["web_mm"] = data.pop("web")
    data = {"schema": CONTRACT_VERSION, "material": "Q355B", "web_mm": 5., "col70_mm": 5.,
            "chord_mm": [70., 70., 5.], **data, "bridge": bridge}
    _require(not data.keys() - {"schema", "n1", "n2", "material", "material_profile", "chord_mm", "web_mm",
                                "col70_mm", "bridge", "fixed_span", "inner_delta_mm", "arm_delta_mm", "outline", "confirmation",
                                "topology_tag", "custom_outer_flat_mm", "portal7_offset_mm", *SIDE_FIELDS},
             "Unknown design field")
    if {"left","contours"}.intersection(data.get("outline") or {}):
        for key in ("wing_root_thick_mm", "wing_tip_thick_mm"):
            bridge.setdefault(key, None)
    content = design_bytes(data)
    normalized = json.loads(content)
    if normalized["bridge"]["rail_mode"] == "fixed":
        gauge = normalized["bridge"]["rail_gauge_mm"]
        nominal = 1050*normalized["n1"]+2*normalized.get("fixed_span", {}).get("inner_delta_mm", 0.)
        from fixed_span import NOMINAL_TOL_MM
        _require(type(gauge) in (int, float) and abs(gauge-nominal) <= NOMINAL_TOL_MM, "Unmapped fixed rail gauge")
    source = settings["p16_extremes_tsv"]
    if source is not None:
        source = Path(source)
        _require(source.is_absolute() and source.suffix.lower() == ".tsv", "Expected absolute CAD TSV path")
        settings["p16_extremes_tsv"] = TSV
    return content, normalized, settings, source


def _check_supports(design):
    """A direct registry request may bypass the catalogue. Recheck its actual rail interfaces."""
    if not (design.get("outline") or {}).get("contours"):
        return
    from bridge_design import car_for, norm_request, score_geometry, section_geometry
    req = norm_request({k:design[k] for k in ("bridge","outline","confirmation") if k in design})
    shape = section_geometry(req["bridge"], req["outline"])
    row = dict(n1=design["n1"], n2=design["n2"], arm_mm=design.get("arm_delta_mm",0.),
               inner_delta_mm=design.get("fixed_span",{}).get("inner_delta_mm",0.),
               portal7_offset_mm=design.get("portal7_offset_mm",0.),
               custom_outer_flat_mm=design.get("custom_outer_flat_mm",0.))
    review = score_geometry(req,shape,car_for(row,chord_h_mm=design["chord_mm"][1]))
    for issue in review["errors"]:
        _require(issue["code"] not in ("rail","HANGER_PATH_BLOCKED"),
                 "Invalid rail interface: "+issue["label"])


def _check_mesh(settings):
    digits = settings.get("keypoint_decimals",3)
    _require(type(digits) is int and digits in (3,9), "Unsupported keypoint precision")
    _require(settings.get("linear_solver", "default") in ("default", "pcg4", "sparse"),
             "Unknown static solver")
    # Optional mesh refinement. Keep old 150/75 mm analysis files byte-compatible.
    for name,default in (("mesh_esize",150.),("deck_esize",75.)):
        size = settings.get(name,default)
        _require(type(size) in (float, int) and 0 < size <= default and round(size,2)==size,
                 "Expected a positive mesh refinement in mm at APDL output precision")


def _params(design, settings, folder):
    b, h, t = design["chord_mm"]
    bridge = design["bridge"]
    settings = dict(settings)
    settings["convention_version"] = settings.get("convention_version") or ap.CONVENTION_VERSION
    if settings["p16_extremes_tsv"]:
        _require(settings["p16_extremes_tsv"] == TSV, "Unexpected CAD input")
        settings["p16_extremes_tsv"] = str(folder/TSV)
    return ap.ApdlDesignParams(
        n1=design["n1"], n2=design["n2"], material=design["material"],
        material_profile=design.get("material_profile"), upper_b=b, upper_h=h, upper_t=t,
        lower_b=b, lower_h=h, lower_t=t, web_t=design["web_mm"], col70_t=design["col70_mm"],
        inner_delta_mm=design.get("fixed_span", {}).get("inner_delta_mm", 0.),
        custom_outer_flat_mm=design.get("custom_outer_flat_mm", 0.),
        portal7_offset_mm=design.get("portal7_offset_mm", 0.),
        # A 2E layout transforms the left and right arms independently.  Its
        # canonical scalar is retained for conflict detection, while the
        # baseline APDL parameter must remain at the measured P16 datum.
        arm_delta_mm=(0. if "n2_left" in design else design.get("arm_delta_mm", 0.)),
         wind_q_pa=bridge_wind(bridge),
        live_total_n=bridge["rated_load_kn"]*1000, **settings).resolved()


def _summary(result, steps, receipt):
    audit, post = result["audit"], result["fea_post_audit"]
    _require(result["ok"] and result["returncode"] == result["ansys_errors"] == result["ansys_warnings"] == 0
             and post["ok"] and not post["failures"] and audit["eq_ok"] and audit["sup_ok"]
             and audit["lc7_status"] == "SPLIT_VERIFIED" and post["clearance"] is not None
             and len(post["wind_faces"]) == 2 and result["p16"]["roof_csv"]["ok"]
             and result["p16_support_verified"] == (result["params"]["p16_mode"] in ap.BEARING_MODES)
             and not result["p16_weld_verified"], "Incomplete static or independent audit")
    records = post["steps"]
    _require({name: v["index"] for name, v in records.items()} == steps, "Result set mismatch")
    minimum = min((pin["reactions"][1], name, pin["node"]) for name, v in records.items() for pin in v["supports"])
    summary = dict(step_map=steps, engineering_release=False, archive_receipt=receipt,
                min_rfy_n=minimum[0], min_rfy_step=minimum[1], min_rfy_node=minimum[2],
                **{k: result[k] for k in ("returncode", "ansys_errors", "ansys_warnings",
                                           "p16_support_verified", "p16_weld_verified", "p16")},
                **{k: audit[k] for k in ("static_stiffness", "combined_response", "task_specific",
                                          "stress_combinations", "combo_a_conservative_screen_ok", "lc7_max",
                                          "overall_pass", "violations", "modal_status", "fatigue_status")},
                **{k: post[k] for k in ("mass", "clearance", "max_abs_residual", "max_force_error_n",
                                          "max_moment_error_nmm", "max_ems_error_mpa", "fixed_stations",
                                          "wind_faces", "roof_pairs")})
    if result["meta"]["convention_version"] in ("0A-2D", "0A-2E"):
        from design_status import loaded_verdict
        envelope = post.get("clearance_3d")
        _require(isinstance(envelope, dict) and list(envelope["by_step"]) == list(steps)
                 and envelope["minimum"] == min((v["minimum"] for v in envelope["by_step"].values()),
                                                 key=lambda point: point["clearance_mm"])
                 and envelope["required_mm"] == post["clearance"]["required_mm"],
                 "Missing or inconsistent 3D clearance")
        static_ok = not set(audit["violations"])-{"FATIGUE_ESTIMATED", "MODAL_NOT_RUN"}
        summary.update(clearance_3d=envelope, structural_criteria_pass=audit["overall_pass"],
                       static_checks_pass=static_ok, overall_pass=bool(audit["overall_pass"] and envelope["ok"]),
                       level_c=loaded_verdict(envelope, static_ok))
    return summary


def _files(folder, settings, real):
    names = {"design.json", "analysis.json", "case.mac", "summary.json"}
    if settings["p16_extremes_tsv"]:
        names.add(TSV)
    if "p18_contact_sha256" in settings:
        names.add("stair_saved.tsv")
    if (folder/"cad_mass.json").exists():
        names.add("cad_mass.json")
    if (folder/"cad_source_design.json").exists():
        names.add("cad_source_design.json")
    if real:
        names.update(OUTPUTS)
        if settings["end_load_mode"] != "plate":
            names.add("end_nodes.csv")
        # Read through original paths after Storage has verified and linked WLB results.
        for ext in nt.FORMATS:
            binary = folder/(JOB+ext)
            if os.path.lexists(binary) and binary.stat().st_size >= nt.MIN_BYTES:
                names.add(binary.name)
    return {name: sha256(folder/name) for name in sorted(names)}


def _receipt_status(receipt):
    counts = [receipt.get("case_"+key) for key in ("registered", "archived", "pending", "unconfirmed")]
    if any(type(n) is not int or n < 0 for n in counts):
        return "UNCONFIRMED"
    registered, archived, pending, unknown = counts
    if unknown or registered != archived+pending:
        return "UNCONFIRMED"
    return "PENDING" if pending else "ARCHIVED"


def verify_registration(folder, expected_sha256=None):
    """Offline integrity check. An external digest pins the sidecar across machines."""
    folder = Path(folder).absolute()
    path = folder/"registration.json"
    seal = (folder/"registration.sha256").read_text(encoding="ascii").strip()
    _require(sha256(path) == seal and (expected_sha256 is None or seal == expected_sha256),
             "Registration SHA-256 mismatch")
    reg = _read(path)
    _require(reg["schema"] == "dynamic_v4" and reg["jobname"] == JOB
             and reg["convention_version"] in ("0A-1D", "0A-2A", "0A-2B", "0A-2C", "0A-2D", "0A-2E", "0A-3A", ap.CONVENTION_VERSION)
             and reg["case_id"] == folder.name and reg["study"] == folder.parent.name
             and reg["registered_only_8_cars"] is False and reg["engineering_release"] is False
             and type(reg["dry_run"]) is bool and reg["solves"] == int(not reg["dry_run"]),
             "Invalid registration identity")
    real = not reg["dry_run"]
    settings = _read(folder/"analysis.json")
    design = _read(folder/"design.json")
    if design.get("custom_outer_flat_mm") and reg["convention_version"] in ("0A-2C","0A-2D","0A-2E"):
        _require(reg.get("concept_only") is True and reg.get("cad_verified") is False
                 and reg["cad_extremes_sha256"] is None and settings["p16_mode"]=="perimeter_control"
                 and reg["custom_outer_flat"]["concept_only"] is True, "Invalid concept status")
    _check_mesh(settings)
    _require(OPTIONS.keys() <= settings.keys() <= OPTION_KEYS and settings["p16_extremes_tsv"] in (None, TSV),
             "Invalid analysis settings")
    hashes = _files(folder, settings, real)
    _require(hashes == reg["files_sha256"] and hashes["case.mac"] == reg["macro_sha256"]
             and hashes["design.json"] == reg["design_sha256"] and hashes.get(TSV) == reg["cad_extremes_sha256"]
             and hashes["analysis.json"] == reg["analysis_sha256"], "Input or output SHA-256 mismatch")
    if reg["convention_version"] in ("0A-2D", "0A-2E", "0A-3A"):
        from design_space_contract import fidelity, mapping_review
        _check_supports(design)
        _require(design_bytes(design) == (folder/"design.json").read_bytes()
                 and all(reg[k] == v for k,v in fidelity(mapping_review(design)).items()),
                 "Inconsistent design or CAD mapping")
    steps = reg["step_map"]
    _require(steps == ap.step_map(settings["full_envelope"]), "Step map mismatch")
    summary = _read(folder/"summary.json")
    if real:
        result = _read(folder/"apdl_audit.json")
        meta = result["meta"]
        if "n2_left" in design:
            from wave2e_geometry import layout_fields
            _require(reg["layout_2e"] == layout_fields(design) == meta["frame_2e"]["layout"]
                     and meta["frame_2e"]["web_audit"]["min_deg"] >= 30.
                     and settings["p16_mode"]=="bearing" and settings["p16_mesh_mm"]==40.
                     and reg["engineering_release"] is False, "Invalid 2E registration")
        receipt = _read(folder/"archive_receipt.json")
        if "cad_mass.json" in hashes:
            _require(result["fea_post_audit"]["mass"]["cad_mass_sha256"]==hashes["cad_mass.json"],
                     "Ledger not bound to static RST")
        if "cad_source_design.json" in hashes:
            from mass_accounts import validate_vehicle_source
            evidence = validate_vehicle_source((folder/"cad_mass.json").read_bytes(), design,
                                               folder/TSV, (folder/"cad_source_design.json").read_bytes())
            _require(result["fea_post_audit"]["mass"]["vehicle_witness"] == evidence,
                     "Unverified vehicle transfer")
        if reg["convention_version"] in ("0A-2D", "0A-2E"):
            from fea_post_audit import contour_records
            envelope = result["fea_post_audit"]["clearance_3d"]
            bridge = dict(design["bridge"], outline=design.get("outline"))
            _require(envelope["contours"] == contour_records(bridge, envelope["walkway_top_y_mm"])
                     and envelope["required_mm"] == bridge["min_clearance_mm"], "Clearance binding changed")
        state = _receipt_status(receipt)
        _require(state != "UNCONFIRMED" and state == reg["status"] and receipt == reg["archive_receipt"]
                 and receipt["case_registered"] == sum(Path(k).suffix in nt.FORMATS and
                     (folder/k).stat().st_size >= nt.MIN_BYTES for k in hashes),
                 "Archive receipt mismatch or registration not confirmed")
        expected = asdict(_params(design, settings, folder))
        if "p18_contact_sha256" in settings:
            _require(hashes["stair_saved.tsv"] == settings["p18_contact_sha256"]
                     == meta["stair_mapping"]["p18_contact_sha256"] and
                     ap.frozen_p18_contact(folder/TSV,settings["p18_contact_sha256"]), "Stale P18 bearing")
        elif "p18_contact_sha256" not in result["params"]:
            expected.pop("p18_contact_sha256")
        if "portal7_offset_mm" not in result["params"] and not expected["portal7_offset_mm"]:
            expected.pop("portal7_offset_mm")
        for key in ("linear_solver","keypoint_decimals"):
            if key not in result["params"] and key not in settings:
                expected.pop(key)
        if reg["convention_version"] in ("0A-1D", "0A-2A") and not expected["custom_outer_flat_mm"]:
            expected.pop("custom_outer_flat_mm")
        _require(all(reg[k] == result[k] == 0 for k in ("returncode", "ansys_errors", "ansys_warnings"))
                 and result["params"] == expected
                 and meta["mac_sha256"] == hashes["case.mac"] and meta["step_map"] == steps
                 and meta["convention_version"] == reg["convention_version"]
                 and meta["p16_roof"]["tsv_sha256"] == hashes.get(TSV)
                 and result["p16"]["roof_csv"]["sha256"] == hashes["roof.csv"]
                 and summary == _summary(result, steps, receipt), "Solver evidence mismatch")
    else:
        _require(reg["status"] == "DRY_RUN" and reg["archive_receipt"] is None
                 and summary == _dry_summary(steps) and not any(os.path.lexists(folder/n) for n in OUTPUTS),
                 "Dry run must not contain solver results")
    return reg


def _dry_summary(steps):
    return dict(step_map=steps, engineering_release=False, archive_receipt=None, solved=False)


def register_case(design, study, case_id, *, runs_root=None, dry_run=True, research_concept=False,
                  cad_mass_path=None, cad_source_design_path=None, **options):
    """Freeze design, measured P16 data and load settings before one optional serial solve."""
    _require(type(dry_run) is bool, "Expected explicit dry_run flag")
    _require(all(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,80}", name)
                 and not Path(name).is_reserved() for name in (study, case_id)), "Invalid study or case name")
    content, design, settings, source = _inputs(design, options)
    from design_space_contract import mapping_review, fidelity
    from design_status import MappingRequired
    _check_supports(design)
    mapping = mapping_review(design)
    from wave2e_geometry import layout_fields
    layout = layout_fields(design)
    concept = mapping["apdl_concept_passed"] and source is None and layout is None
    _require(type(research_concept) is bool, "Expected explicit research flag")
    if layout:
        is_clean_3a = settings.get("convention_version") == "0A-3A" and study in {
            "wave3_3a_20261220", "wave3_3a_clean_20261220"
        }
        is_legacy_2e = study == "wave2_2e_20261219" and research_concept
        from wave4b_layout import STUDY
        desktop = (study == STUDY and research_concept and settings.get("convention_version") == "0A-3A"
                   and layout["n2_left"] == layout["n2_right"] == design["n2"]
                   and not any(layout[k] for k in ("half_bay_left", "half_bay_right",
                                                    "arm_delta_left_mm", "arm_delta_right_mm")))
        _require((is_clean_3a or is_legacy_2e or desktop) and not dry_run
                 and mapping["apdl_concept_passed"] and source and settings["p16_mode"]=="bearing"
                 and settings["full_envelope"] and settings["p16_mesh_mm"] == 40.
                 and settings["end_load_mode"]=="plate" and settings["measured_web_override"],
                 "2E research requires explicit registration, static envelope and measured P16 source")
    elif research_concept:
        _require(concept and not dry_run and settings["p16_mode"] == "perimeter_control"
                 and settings["full_envelope"] is True and settings["end_load_mode"] == "plate",
                 "Research concept requires a custom flat, unmeasured perimeter and static envelope")
    if not mapping["apdl_geometry_passed"] and not ((dry_run or research_concept) and concept) and not layout:
        raise MappingRequired(design, mapping)
    if "p18_contact_sha256" in settings:
        _require(source and not concept and design["n2"]!=5 and settings["p16_mode"] in ap.BEARING_MODES,
                 "P18 side contact requires measured support data")
        ap.frozen_p18_contact(source,settings["p18_contact_sha256"])
    mass_input = original = None
    if cad_source_design_path is not None:
        _require(cad_mass_path and Path(cad_source_design_path).is_absolute(), "Missing vehicle source")
        original = Path(cad_source_design_path).read_bytes()
    if cad_mass_path is not None:
        from mass_accounts import validate_cad
        _require(source and not concept and not dry_run and Path(cad_mass_path).is_absolute(),
                 "Mass ledger needs measured bearing evidence")
        mass_input=Path(cad_mass_path).read_bytes()
        if original is None:
            validate_cad(json.loads(mass_input), design, source)
        else:
            from mass_accounts import validate_vehicle_source
            validate_vehicle_source(mass_input, design, source, original)
    bridge = dict(design["bridge"], outline=design.get("outline"))
    if not dry_run:
        bridge_contours(bridge, 0.)  # refuse an incomplete clearance model before MAPDL
    root = Path(runs_root or os.environ.get("JC_APDL_RUNS_ROOT") or ap.DEFAULT_RUNS)
    folder = batch_path(batch_path(root, study), case_id)
    folder.mkdir()  # never resume, replace, or follow a case left by a previous job
    nt.real_directory(folder)
    if source:
        (folder/TSV).write_bytes(source.read_bytes())
        if "p18_contact_sha256" in settings:
            (folder/"stair_saved.tsv").write_bytes((source.parent/"stair_saved.tsv").read_bytes())
    if mass_input:
        (folder/"cad_mass.json").write_bytes(mass_input)
        if original is not None:
            (folder/"cad_source_design.json").write_bytes(original)
    (folder/"design.json").write_bytes(content)
    _store(folder/"analysis.json", settings)
    params = _params(design, settings, folder)
    layout_kw = dict(layout_2e=layout) if layout else {}
    commands, meta = ap.render_apdl_macro(params, **layout_kw)
    macro = commands.replace("\n", os.linesep).encode("ascii")
    steps = meta["step_map"]
    reg = dict(schema="dynamic_v4", study=study, case_id=case_id, jobname=JOB,
               registered_only_8_cars=False, engineering_release=False, dry_run=dry_run,
               status="REGISTERED", solves=0, convention_version=meta["convention_version"],
               design_sha256=sha256(folder/"design.json"), analysis_sha256=sha256(folder/"analysis.json"),
               cad_extremes_sha256=meta["p16_roof"]["tsv_sha256"],
               macro_sha256=hashlib.sha256(macro).hexdigest(), step_map=steps, archive_receipt=None)
    reg.update(fidelity(mapping))
    if layout:
        reg.update(layout_2e=layout, concept_only=True, mapping_status="MAPPING_REVIEW_REQUIRED")
    if concept:
        reg.update(concept_only=True, cad_verified=False, custom_outer_flat=meta["custom_outer_flat"])
    _store(folder/"registration.json", reg)
    if dry_run:
        (folder/"case.mac").write_bytes(macro)
        if meta.get("custom_outer_flat"):
            reg["custom_outer_flat"] = meta["custom_outer_flat"]
        summary = _dry_summary(steps)
        reg.update(status="DRY_RUN")
    else:
        with solver_execution_lock(ap.DEFAULT_RUNS):
            # Ch5 reads the static RST, roof, wind and log before its single parametric submission.
            result = ap.run_parametric_apdl(params, folder, jobname=JOB, np_cores=2,
                bridge=bridge, expected_macro_sha256=reg["macro_sha256"],
                **(layout_kw or ({"research_concept":True} if research_concept else {})))
        reg.update(solves=1, status="AUDIT_FAILED", returncode=result["returncode"],
                   ansys_errors=result["ansys_errors"], ansys_warnings=result["ansys_warnings"])
        if not result["ok"] or "archive_receipt" not in result:
            _store(folder/"registration.json", reg)
            raise ValueError("Solver or independent audit failed. Preserve the case for review.")
        receipt = result["archive_receipt"]
        summary = _summary(result, steps, receipt)
        reg.update(archive_receipt=receipt, status=_receipt_status(receipt))
    _store(folder/"summary.json", summary)
    reg["files_sha256"] = _files(folder, settings, not dry_run)
    _store(folder/"registration.json", reg)
    (folder/"registration.sha256").write_text(sha256(folder/"registration.json"), encoding="ascii")
    verify_registration(folder)
    return folder


def main():
    cli = argparse.ArgumentParser()
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--run", action="store_true")
    args = cli.parse_args()
    if args.verify:
        folder = args.verify
        verify_registration(folder)
    else:
        req = json.load(sys.stdin, object_pairs_hook=_unique)
        _require(set(req) == {"study", "case_id", "design", "analysis"}, "Unexpected request fields")
        _require(isinstance(req["analysis"], dict) and req["analysis"].keys() <= OPTION_KEYS, "Bad options")
        from design_status import MappingRequired
        from profile_confirmation import Incomplete, refusal
        try:
            folder = register_case(req["design"], req["study"], req["case_id"], dry_run=args.dry_run, **req["analysis"])
        except Incomplete as exc:
            print(json.dumps(dict(ok=False, **refusal(exc)), ensure_ascii=False))
            raise SystemExit(2) from None
        except MappingRequired as exc:
            print(json.dumps(dict(ok=False, **exc.decision), ensure_ascii=False))
            raise SystemExit(2) from None
    print(json.dumps(dict(ok=True, folder=str(folder), sha256=sha256(folder/"registration.json"))))


if __name__ == "__main__":
    main()
