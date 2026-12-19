"""Reproducible 2D profile inputs. Only --run explicitly starts one new serial solve."""
import argparse
import os
from pathlib import Path

import bridge_design
import design_space_contract as space
import dynamic_case_registry as registry
from mass_accounts import validate_vehicle_source
from profile_import import import_profile
from wave2_cases import OPTIONS, archived_files, read, require

STUDY = "wave2_2d_20261219"
ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT/"examples"/"wave2_2d"
CASES = ("streamlined", "double_box", "t_girder", "lip_reject")


def request(case):
    require(case in CASES, "Unknown profile case")
    if case in ("streamlined", "lip_reject"):
        data = read(EXAMPLES/"streamlined.json")
        if case == "lip_reject":
            data["bridge"]["name"] = "2D_lip_reject"
            # Same explicitly scaled synthetic drawing. The tip projects
            # 114 mm beyond the right nose at elevation +3350 mm.
            data["confirmation"]["obstacles"].append(
                dict(id="lip_R", vertices=[[909,354.4],[921.4,355],[914,357],[907,355]]))
        return data
    def parse(ext):
        path = EXAMPLES/(case+ext)
        return import_profile(path.read_text(encoding="utf8"), ext)["outline"]
    outline = parse(".csv")
    targets = ["soffit","web","wing_soffit"]
    if case == "t_girder":
        dxf = parse(".dxf")
        require(outline == dxf, "DXF/CSV disagreement")
        outline = dxf
    else:
        outline["targets_by_side"] = dict(left=targets[:2], right=targets)
    return dict(bridge=dict(name="2D_"+case, rail_mode="fixed", rail_gauge_mm=4200.,
                            walkway_to_soffit_mm=2000., min_clearance_mm=150., max_reach_mm=3300.,
                            inspection_targets=targets, rated_load_kn=20., wind_q_pa=125.),
                outline=outline, options=dict(n1=4, n2=7 if case=="double_box" else 5,
                                              chord_mm=[80,100,6], arm_mm=0))


def candidate(case):
    initial = request(case)
    outcome = bridge_design.solve(initial)
    require(outcome["status"] == "GEOMETRY_CANDIDATE" and outcome["tried"] == 1
            and outcome["fidelity_tier"] == "CAD_PARAMETER_WITNESS" and not outcome["cad_verified"],
            "Expected a measured vehicle parameter set and a new, unverified bridge")
    d = outcome["selected"]["design"]
    n1,n2,dims,profile,delta,gauge,arm,tag,offset = space.parameters(d)
    record = space.cad_record(n1,n2,delta,arm,dims,profile,tag,offset)
    require(record and record["run"].startswith("wave2_2c_20261218/") and gauge == 4200.,
            "Unavailable 2C bearing witness")
    return outcome, record


def prepare(case):
    outcome, record = candidate(case)
    d = outcome["selected"]["design"]
    source = registry.ap.DEFAULT_RUNS/record["run"]
    require(registry.sha256(source/"registration.json") == record["registration_sha256"],
            "Changed source registration")
    previous = read(source/"registration.json")
    require(previous["status"] == "ARCHIVED" and previous["cad_extremes_sha256"] == record["extremes_sha256"]
            and previous["files_sha256"]["cad_mass.json"] == record["mass_sha256"]
            and previous["design_sha256"] == record["design_sha256"], "Inconsistent 2C hashes")
    validate_vehicle_source((source/"cad_mass.json").read_bytes(), d, source/registry.TSV,
                            (source/"design.json").read_bytes())
    options = dict(OPTIONS, keypoint_decimals=9, linear_solver="pcg4", p16_extremes_tsv=str(source/registry.TSV))
    if d["n2"] != 5:
        options["p18_contact_sha256"] = record["p18_side_contact"]["stair_saved_sha256"]
    _, normalized, settings, _ = registry._inputs(d, options.copy())
    require(d == normalized and settings == read(source/"analysis.json"),
            "Frozen design or 20 kN analysis changed")
    p = registry._params(d, settings, source)
    commands, meta = registry.ap.render_apdl_macro(p)
    # The bridge is the clearance boundary. Do not silently change any vehicle,
    # bearing, mesh or load in transferring the measured support geometry.
    require(commands.isascii() and meta["convention_version"] == "0A-2D" and len(meta["step_map"]) == 11
            and registry.sha256(source/"case.mac") == previous["macro_sha256"]
            and commands.replace("\n",os.linesep).encode("ascii") == (source/"case.mac").read_bytes(),
            "Suspended structure, supports or loads differ from the reference")
    return d, dict(options, cad_source_design_path=str(source/"design.json"),
                   cad_mass_path=str(source/"cad_mass.json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    design, settings = prepare(args.case)
    root = registry.ap.DEFAULT_RUNS
    folder = root/STUDY/args.case
    require(root == Path(r"E:\ANSYS_APDL_Workspace\runs") and folder.resolve() == folder
            and str(folder).isascii(), "Unexpected production folder")
    print("PREFLIGHT", args.case, design["outline"]["kind"], folder, flush=True)
    if args.run:
        require(not os.path.lexists(folder), "Never resume or replace a case")
        run = registry.register_case(design, STUDY, args.case, runs_root=root, dry_run=False, **settings)
        reg = registry.verify_registration(run)
        require(reg["status"] == "ARCHIVED" and reg["solves"] == 1, "Review registration")
        files = archived_files(run, reg)
        summary = read(run/"summary.json")
        print("ARCHIVED", sorted(files), summary["max_abs_residual"], summary["level_c"]["status"],
              summary["clearance"]["minimum"]["clearance_mm"], summary["clearance_3d"]["minimum"])


if __name__ == "__main__":
    main()
