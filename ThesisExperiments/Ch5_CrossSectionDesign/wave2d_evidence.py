"""Read-only 2D evidence replay. No solver, native CAD, network or archive submission.

--offline checks the sealed repository, including numeric and geometry invariants.
With no arguments also rehash the actual E: links, verify both archive receipts
and reconstruct the complete audit from each RST. --json/--markdown emit to stdout.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from bridge_design import solve
from design_contract import design_hash
from design_status import loaded_verdict
import dynamic_case_registry as reg
from fea_post_audit import audit_rst, contour_records, ORIGIN
from profile_cli import respond
from wave2_cases import archived_files, require
from wave2d_cases import CASES, EXAMPLES, ROOT, STUDY, candidate, prepare, request

REPO = ROOT.parents[1]
DOCS = REPO/"docs"
DOC = DOCS/"wave2_2d_complex_profiles.json"
REPORT = DOC.with_suffix(".md")
LOCK = DOCS/"physics_convention_lock.json"
HISTORY = DOCS/"wave1_1c_loads_audit.json"
PREVIOUS = DOCS/"wave2_2c_section_material_portal.json"
CONTRACT = ROOT/"design_space_contract.json"
BASE = "3ef15835e5150aea5f35734afca14d56f5d158ad"
VERSION = "0A-2D"
FOLDER = reg.ap.DEFAULT_RUNS/STUDY
read, sha = reg._read, reg.sha256
CASES_1C = ("c2", "c3")
UNITS = dict(length="mm", force="N", moment="N mm", rotation="rad", stress="MPa", mass="kg")

SEALED_SOURCE_BASES = ("0c66d00", "3ef1583")


def canonical(value):
    return json.loads(reg._encode(value))


def checksum(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False, separators=(",",":")).encode()).hexdigest()


def _layout_metrology_legacy_regression():
    """Prove the 2E guarded changes leave the old no-side-control path intact."""
    import types

    rel = "ThesisExperiments/Ch5_CrossSectionDesign/layout_metrology.py"
    blob = subprocess.check_output(["git", "cat-file", "blob", "0c66d00:" + rel], cwd=REPO)
    historical = types.ModuleType("layout_metrology_0c66d00")
    exec(compile(blob, rel, "exec"), historical.__dict__)
    from layout_metrology import summarize as current_summarize

    tr = "\u6841\u67b6"
    assembly = "\u95e8\u67b6\u56fe\u603b\u88c5\u914d"
    fixed, moving = "\u56fa\u5b9a", "\u6d3b\u52a8"
    flower, steel = "\u82b1", "\u578b\u94a2"
    hanger, tube = "\u540a\u677f", "\u65b9\u7ba1"
    parts = {
        tr + "1/35-" + flower: [(0, 100, 0), (0, 100, 100)],
        fixed + assembly + "-/7-" + steel: [(0, 50, 0), (0, 50, 100)],
        moving + assembly + "-/7-" + steel: [(0, 60, 0), (0, 60, 100)],
        fixed + assembly + "-/1-" + hanger: [(0, 0, 0), (0, 0, 100)],
        moving + assembly + "-/1-" + hanger: [(0, 0, 500), (0, 0, 600)],
        tr + "1/34-" + tube: [(0, 20, 0), (0, 20, 100)],
        tr + "3/16-" + flower + "L": [(-1, 150, -100), (-1, 160, -100)],
        tr + "3/16-" + flower + "R": [(1, 150, 200), (1, 160, 200)],
        tr + "3/3370L": [(-1, 150, -100), (-1, 160, -100)],
        tr + "3/3370R": [(1, 150, 200), (1, 160, 200)],
    }
    schedule = {
        "platform_y_reference_mm": 50.0,
        "tower_inner_s_mm": 100.0,
        "chord_width_height_wall_mm": (70.0, 70.0, 5.0),
        "n1": 4, "n2": 5, "inner_delta_mm": 0.0, "arm_delta_mm": 0.0,
        "height_mm": 1000.0, "width_mm": 1000.0, "rail_generated_mm": 4200.0,
    }
    return historical.summarize(parts, schedule) == current_summarize(parts, schedule)


def _sealed_sha(path, expected=None):
    """Hash a sealed input without treating later-wave source edits as drift.

    The 2D report is an immutable historical product.  Shared Ch5 modules may
    evolve for a later wave, so a current-byte mismatch is acceptable only when
    the recorded bytes are still present at the sealed 2D commit.
    """
    current = sha(path)
    if expected is None or current == expected:
        return current
    rel = path.relative_to(REPO).as_posix()
    variants = set()
    for base in SEALED_SOURCE_BASES:
        try:
            blob = subprocess.check_output(["git", "cat-file", "blob", base + ":" + rel],
                                           cwd=REPO, stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError:
            continue
        variants.update((hashlib.sha256(blob).hexdigest(),
                         hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest()))
    if expected not in variants and rel == "ThesisExperiments/Ch5_CrossSectionDesign/layout_metrology.py":
        require(_layout_metrology_legacy_regression(),
                "2E layout change drifted the sealed 2D no-side-control path")
    else:
        require(expected in variants, "Current and sealed historical source both differ: " + rel)
    return expected


def manifest():
    # Include all earlier implementation bindings as well as the new kernel
    # and its desktop callers. Exclude the generated report and the lock.
    names = ("profile_import profile_confirmation profile_exchange profile_solids profile_cli "
             "profile_requirements clearance_traces rotated_clearance bridge_outline "
             "envelope_solver continuous_envelope section_body_audit solver_execution_lock "
             "wave2d_cases wave2d_evidence test_dynamic_registry test_wave2_2c test_wave2_2d")
    paths = [REPO/p for p in read(PREVIOUS)["implementation_sha256"]]
    paths += [ROOT/(k+".py") for k in names.split()]
    paths += [REPO/p for p in (
        "LlmWpfPrototype/Services/Design/CrossSectionEnvelopeService.cs",
        "LlmWpfPrototype/Services/Design/CrossSectionProfile.cs",
        "LlmWpfPrototype/Research/Paired/DynamicV4Runner.cs",
        "Tests/PairedV3Checks/DynamicV4Checks.cs",
        "Tests/PairedV3Checks/archive_checks.py")]
    paths += [HISTORY, PREVIOUS, *EXAMPLES.glob("*.*")]
    expected = read(DOC).get("implementation_sha256", {}) if DOC.exists() else {}
    return {p.relative_to(REPO).as_posix(): _sealed_sha(
                p, expected.get(p.relative_to(REPO).as_posix()))
            for p in sorted(set(paths))}


def baseline_sources():
    """Verify the recorded 2C bytes against the sealed commit, including Windows line endings."""
    previous = read(PREVIOUS)["implementation_sha256"]
    result = {}
    for name, expected in previous.items():
        path = REPO/name
        require(path.resolve().is_relative_to(REPO), "Source path outside project")
        current = sha(path)
        if current != expected:
            # git stores LF blobs even when the archived working file used CRLF.
            blob = subprocess.check_output(["git","cat-file","blob",BASE+":"+name], cwd=REPO)
            matches = [hashlib.sha256(x).hexdigest() for x in (blob,blob.replace(b"\n",b"\r\n"))]
            require(expected in matches, "Unbound 2C source "+name)
            current = expected
        result[name] = current
    return result


def selection(case):
    outcome, record = candidate(case)
    row = outcome["selected"]
    route = {k:outcome[k] for k in ("cad_backend","fidelity_tier","cad_verified","engineering_release")}
    require(all(v["rail_support"]["signed_margin_mm"] >= 0 and not v["rail_support"]["blocked_by"]
                and v["worst_reach_mm"] <= row["design"]["bridge"]["max_reach_mm"]
                for v in row["sides"].values()), "Unresolved mounting or inspection side")
    return canonical(dict(request=request(case), request_sha256=outcome["request_sha256"],
                          status=outcome["status"], scope=outcome["searched_scope"], **route,
                          design=row["design"], design_sha256=row["design_sha256"],
                          sides=row["sides"], clearance_mm=row["clearance_mm"],
                          support_evidence={k:record[k] for k in ("copy","run","design_sha256","binding_sha256",
                              "level1_sha256","level2_sha256","mass_sha256","extremes_sha256",
                              "registration_sha256","assembly_sha256")}, whole_vehicle_verified=False))


def profile_checks():
    from profile_exchange import HEADER, csv_rows
    from profile_report import dxf_text
    import csv
    import io
    exchange = {}
    for case in CASES[:3]:
        outcome,_ = candidate(case)
        geom = outcome["geometry"]
        stream = io.StringIO()
        writer = csv.writer(stream,lineterminator="\n")
        writer.writerows([HEADER,*csv_rows(geom)])
        expected = dict(outcome["request"]["outline"])
        # Inspection targets are operational requirements, not geometry in a DXF.
        targets = expected.pop("targets_by_side",None)
        texts = {".csv":stream.getvalue(), ".dxf":dxf_text(geom)}
        checks = {}
        for ext, text in texts.items():
            obj = respond(dict(op="import",format=ext,text=text))
            require(obj["outline"] == expected and obj["pending"] == 0, "Import round trip lost an edge")
            checks[ext] = dict(sha256=hashlib.sha256(text.encode()).hexdigest(), unit=obj["source_unit"],
                               origin_xy_mm=obj["datum_xy_mm"], pending=obj["pending"])
        exchange[case] = dict(reimport=checks, geometry_sha256=checksum(expected),
                              bodies=len(expected["contours"]), obstacles=len(expected["obstacles"]),
                              targets_by_side=targets, support=expected["rail_supports"])
    drawing = request("streamlined")
    confirmed = respond(dict(op="confirm",request=drawing))
    require(confirmed == solve(drawing)["request"], "Drawing differs from the search input")
    examples = {}
    for key, changes in (("unconfirmed",dict(confirmed=False)), ("missing",dict(unit=None,scale=None,
                         soffit_y=None,rail_centers=None,obstacles=None,contours=[])),
                         ("conflict",dict(rail_gauge=419.))):
        req = dict(drawing, confirmation=dict(drawing["confirmation"],**changes))
        reply = solve(req)
        require(reply["status"]=="INPUT_INCOMPLETE" and reply["searched_scope"]["evaluated"]==0
                and reply["level_c"]==respond(dict(op="confirm",request=req))["level_c"],
                "Incomplete drawing entered the search")
        examples[key] = dict(input=req["confirmation"],level_c=reply["level_c"])
    intrusion = request("double_box")
    intrusion["outline"]["obstacles"].append(dict(id="clash_L",
        vertices_mm=[[-1430,-1010],[-1110,-940],[-1090,0],[-1500,0]]))
    rejected = solve(intrusion)
    require(rejected["level_c"]["status"]=="GEOMETRY_INFEASIBLE_WITHIN_SCOPE"
            and rejected["nearest"]["clearance_mm"]<0, "Intruding obstacle admitted")
    return dict(exchange=exchange, confirmed=confirmed, refusals=examples,
                static_intrusion=dict(input=intrusion,level_c=rejected["level_c"]))


def nodal_evidence(folder, post):
    """Bind the ordered six-component nodal arrays and retain the governing beam inputs."""
    import numpy as np
    from ansys.mapdl import reader
    from fea_post_audit import ascii_result
    from rotated_clearance import DOF

    control = post["clearance_3d"]["minimum"]
    with ascii_result(folder/"case.rst") as source:
        rst = reader.read_binary(str(source))
        try:
            # K is only an orientation point. I, J and M carry the actual six DOF.
            beams = {int(e[8]):list(map(int,e[10:13])) for e in rst.mesh.elem if e[1]==1}
            ids = np.unique(np.array(list(beams.values()),dtype="<i8"))
            ijm = beams[control["element"]]
            require(ijm==control["nodes_ijm"] and np.isin(ijm,rst.mesh.nnum).all(),
                    "Controlling beam nodes changed")
            xyz = rst.mesh.nodes[np.searchsorted(rst.mesh.nnum,ijm)]
            hashes = {}
            for name,step in post["steps"].items():
                index = step["index"]-1
                numbers,values = rst.nodal_solution(index)
                pos = np.searchsorted(numbers,ids)
                require(np.array_equal(numbers[pos],ids) and list(rst.result_dof(index))==DOF
                        and values.shape==(len(numbers),6) and np.isfinite(values[pos]).all(),
                        "Incomplete RST translations or rotations")
                hashes[name] = hashlib.sha256(values[pos].astype("<f8").tobytes(order="C")).hexdigest()
                if name == control["step"]:
                    raw = values[np.searchsorted(numbers,ijm)]
                    stations = [dict(node=node, xyz_mm=point.tolist(), displacement_mm=u[:3].tolist(),
                                     rotation_rad=u[3:].tolist()) for node,point,u in zip(ijm,xyz,raw,strict=True)]
            return dict(count=len(ids),dofs=DOF,step=control["step"],element=control["element"],
                        nodes_ijm=stations, sorted_node_ids_i64le_sha256=hashlib.sha256(ids.tobytes()).hexdigest(),
                        by_step_f64le_sha256=hashes)
        finally:
            del rst


def check_nodal_evidence(samples, post):
    point = post["clearance_3d"]["minimum"]
    model = post["clearance_3d"]["model"]
    hashes = samples["by_step_f64le_sha256"]
    rows = samples["nodes_ijm"]
    require(samples["count"]==model["beam_nodes_ijm"] and samples["dofs"]==model["dofs"]
            and samples["step"]==point["step"] and samples["element"]==point["element"]
            and [r["node"] for r in rows]==point["nodes_ijm"]
            and list(hashes)==list(post["steps"]) and all(re.fullmatch("[0-9a-f]{64}",h)
                for h in [samples["sorted_node_ids_i64le_sha256"],*hashes.values()]),
            "Unexpected nodal record or steps")
    t = point["station"]
    weights = (1-3*t+2*t*t, 2*t*t-t, 4*t*(1-t))
    def interpolate(*keys):
        return [sum(w*sum(r[k][i] for k in keys) for w,r in zip(weights,rows,strict=True))
                for i in range(3)]
    require(math.dist(interpolate("xyz_mm","displacement_mm"),point["center_xyz_mm"])<1.e-8
            and math.dist(interpolate("rotation_rad"),point["rotation_rad"])<1.e-12,
            "Nodal fields do not reconstruct the controlling station")


def result_summary(audit, post, folder):
    out = (folder/"case.out").read_text("ascii",errors="ignore")
    require(audit["ok"] and post["ok"] and not post["failures"]
            and audit["returncode"]==audit["ansys_errors"]==audit["ansys_warnings"]==0
            and "ANSYS RUN COMPLETED" in out and not os.path.lexists(folder/"case.lock")
            and all(re.search(rf"NUMBER OF {k}\s+MESSAGES ENCOUNTERED\s*=\s*0\b",out)
                    for k in ("WARNING","ERROR")), "Solver log or audit failed")
    mac = (folder/"case.mac").read_bytes()
    require(mac.isascii() and sha(folder/"case.mac")==audit["meta"]["mac_sha256"] and
            all(f"SECDATA,{s}_H,{s}_B," in mac.decode("ascii").upper() for s in ("UPPER","LOWER")),
            "Command stream or strong axis mismatch")
    seconds = re.search(r"Elapsed time spent computing solution\s*:\s*([.\d]+)",out)
    controls = audit["audit"]
    return dict(folder=str(folder), engineering_release=False, whole_vehicle_verified=False,
        returncode=audit["returncode"], ansys_errors=audit["ansys_errors"], ansys_warnings=audit["ansys_warnings"],
        completed=True, solution_seconds=float(seconds[1]), macro_ascii=True, section_order="H,B",
        step_map=audit["meta"]["step_map"], params=audit["params"], metrics=audit["metrics"],
        p16_support_verified=audit["p16_support_verified"], p16_weld_verified=audit["p16_weld_verified"],
        **{k:controls[k] for k in ("static_stiffness","combined_response","task_specific","lc7_max",
                                 "stress_combinations","violations","overall_pass")},
        beam_dofs=nodal_evidence(folder,post), fea_post_audit=post,
        archived_rst_rechecked=True, archive_receipt=read(folder/"archive_receipt.json"))


def file_checks(folder, expected):
    from solver_storage import nt
    # Include any large solver files, even if they did not use the conventional job name.
    eligible = {p.name for p in folder.iterdir() if p.suffix.lower() in nt.FORMATS
                and p.is_file() and p.stat().st_size >= nt.MIN_BYTES}
    files = archived_files(folder,dict(files_sha256=expected))
    require(eligible == set(files), "Unaccounted MAPDL binary")
    for k,item in files.items():
        relative = Path(item["target"]).relative_to(nt.ARCHIVE/"Auto")
        visible = Path(r"F:\ANSYS_Archive\Auto")/relative
        require((folder/k).is_symlink() and visible.samefile(folder/k) and visible.samefile(item["target"]),
                "Expected a verified WLB archive link")
        item.update(archive_path=str(visible), receipt_sha256=sha(item["receipt"]), control_sha256=sha(item["registry"]),
                    original_path_link_readback=True)
    return files


def reread_1c(record, bridge):
    folder = Path(record["case_dir"])
    require(folder == reg.ap.DEFAULT_RUNS/"wave1_1c_loads_20261218"/record["case_id"],
            "Unexpected historical case")
    old = record["local_sha256"]
    require(all(sha(folder/k)==h for k,h in old.items()), "1C local file changed")
    hashes = {Path(i["source"]).name:i["sha256"] for i in record["archive_files"]}
    files = file_checks(folder, hashes)
    for item in record["archive_files"]:
        f = files[Path(item["source"]).name]
        require(f["archive_path"] == item["target"] and f["bytes"] == item["bytes"]
                and Path(f["receipt"]).name==item["registration"], "Different 1C archive")
    audit = read(folder/"apdl_audit.json")
    p = reg.ap.ApdlDesignParams(**audit["params"])
    post = canonical(audit_rst(folder/"case.rst", audit["meta"], audit["metrics"], p, bridge, rotational=True))
    require(all(post[k]==v for k,v in audit["fea_post_audit"].items())
            and {k:v for k,v in post.items() if k!="clearance_3d"} == record["fea_post_audit"],
            "1C static results did not replay")
    return dict(result_summary(audit, post, folder), bridge=bridge, archive=files,
                files_sha256={**old,**hashes}, source_case=record["case_id"])


def reread_case(case):
    folder = FOLDER/case
    registration = reg.verify_registration(folder)
    require(registration["status"]=="ARCHIVED" and registration["solves"]==1
            and registration["convention_version"]==VERSION, "Unexpected solve count or registration")
    hashes = registration["files_sha256"]
    files = file_checks(folder,hashes)
    audit = read(folder/"apdl_audit.json")
    summary = read(folder/"summary.json")
    d, options = prepare(case)
    design = selection(case)
    settings = read(folder/"analysis.json")
    require(d == read(folder/"design.json") == design["design"] and
            hashes["cad_source_design.json"]==design["support_evidence"]["design_sha256"]
            and hashes["cad_mass.json"]==design["support_evidence"]["mass_sha256"]
            and hashes[reg.TSV]==design["support_evidence"]["extremes_sha256"]
            and sha(options["p16_extremes_tsv"])==hashes[reg.TSV], "Input transfer mismatch")
    post = canonical(audit_rst(folder/"case.rst", audit["meta"], audit["metrics"],
                              reg._params(d,settings,folder),dict(d["bridge"], outline=d["outline"])))
    require(post == audit["fea_post_audit"] and post["clearance_3d"]==summary["clearance_3d"],
            "Full archived RST reconstruction differs")
    return dict(result_summary(audit, post, folder), registration=registration,
                registration_sha256=sha(folder/"registration.json"), design_input=design,
                level_c=summary["level_c"], analysis=settings, archive=files)


def storage(cases):
    from solver_storage import queue, nt
    nt.check_drives()
    require(not any(queue.PENDING.glob("*.json")), "WLB pending")
    files = [item for row in cases.values() for item in row["archive"].values()]
    # Reconstruct the batch interval from completed receipts. Later submissions
    # can grow the queue without changing this snapshot.
    ordered = sorted((read(p)["created_ns"],p) for p in queue.DONE.glob("*.json"))
    numbers = {path:i for i,(_,path) in enumerate(ordered,1)}
    positions = [numbers[Path(item["receipt"])] for item in files]
    before, count = min(positions)-1, max(positions)
    require(positions==list(range(before+1,count+1)) and (before,count)==(68,72),
            "Completed receipts disagree with the observed pre/post --status counts")
    return dict(archive=r"F:\ANSYS_Archive\Auto", runs=str(FOLDER), minimum_mib=16,
                formats=list(nt.FORMATS), wlb=True, pending=0, completed_before=before,
                completed_at_verification=count, completed_receipt_ordinals=positions,
                case_archived=len(files), bytes=sum(i["bytes"] for i in files),
                original_path_link_readback=True)


def assemble():
    history = read(HISTORY)
    old = {row["case_id"][:2]:reread_1c(row, history["cad"]["bridge_geometry_source"])
           for row in history["cases"] if row["case_id"][:2] in CASES_1C}
    cases = {k:reread_case(k) for k in CASES}
    require({p.name for p in FOLDER.iterdir() if p.is_dir()}==set(CASES),
            "Classify any additional run directories before publishing")
    data = dict(convention_version=VERSION, baseline_head=BASE, study=STUDY,
                engineering_release=False, whole_vehicle_verified=False, units=UNITS,
                implementation_sha256=manifest(), archived_2c_sources_sha256=checksum(baseline_sources()),
                contract_sha256=sha(CONTRACT), profile_checks=profile_checks(),
                historical_1c=old, cases=cases, archive=storage(cases), failed_diagnostics=[])
    data["comparison"] = comparison(data)
    return data



def _point(point, region, step, beam):
    from envelope_solver import _dist_pt_to_seg, _point_in_poly
    ring = region["xy_mm"]
    x,y,z = point["loaded_xyz_mm"]
    require(ring[0]==ring[-1] and math.isfinite(z) and point["step"]==step
            and point["side"]==("L" if x<ORIGIN[0] else "R")
            and point["contour_kind"]==region["kind"] and point["contour_id"]==region["id"]
            and point["element"]>0 and 0<=point["station"]<=1 and point["domain"]
            and point["element_type"]==("BEAM188" if beam else "SHELL181"), "Invalid control location")
    choices = [_dist_pt_to_seg(x,y,*a,*b) for a,b in zip(ring,ring[1:]) if a!=b]
    distance, nearest = choices[point["contour_edge"]]
    sign = -1 if _point_in_poly(x,y,ring) else 1
    require(abs(min(g[0] for g in choices)-distance)<1.e-7
            and math.dist(nearest,point["closest_xy_mm"])<1.e-7
            and abs(sign*distance-point["clearance_mm"])<1.e-7, "Wrong signed distance or controlling edge")
    if beam:
        from rotated_clearance import rotate
        import numpy as np
        axes = np.asarray(point["local_axes"])
        vector = np.asarray(point["section_yz_mm"])@axes[1:]
        offset = rotate(np.asarray(point["rotation_rad"]), vector)
        require(abs(np.linalg.det(axes)-1.)<1.e-8 and len(point["nodes_ijm"])==3
                and math.dist(point["center_xyz_mm"]+offset, [x,y,z])<1.e-7,
                "Corner rotation or axes mismatch")
    else:
        require(point["face"] in ("plus","minus") and point["thickness_mm"]>0
                and len(point["nodes"])==2, "Missing shell trace")


def _audit_steps(post, bridge):
    from rotated_clearance import CURVATURE_TOL, DOF, TOL_MM
    legacy = post["clearance"]
    envelope = post["clearance_3d"]
    model = envelope["model"]
    contours = contour_records(bridge,legacy["walkway_top_y_mm"])
    require(post["ok"] and not post["failures"] and post["origin_mm"]==list(ORIGIN)
            and 0 <= post["max_force_error_n"] < .01 and 0 <= post["max_moment_error_nmm"] < 2.
            and post["max_ems_error_mpa"] < .001 and len(post["steps"])==11
            and list(post["steps"])==list(legacy["by_step"])==list(envelope["by_step"])
            and contours==envelope["contours"] and envelope["walkway_top_y_mm"]==legacy["walkway_top_y_mm"]
            and model["rotation_unit"]=="rad" and model["dofs"]==DOF
            and model["curvature_threshold_per_mm"]==CURVATURE_TOL and model["trace_tolerance_mm"]==TOL_MM
            and model["beam_count"]==sum(model[k] for k in ("orientation_points","default_xy","default_z_parallel"))
            and model["beam_count"]>0 and model["shell_count"]>0, "Scope, limits, steps or axes mismatch")
    errors = []
    for tag,step in post["steps"].items():
        res = envelope["by_step"][tag]
        errors.extend([step["residual"],step["incremental_residual"]])
        require(0<=step["max_u_error_mm"]<=.001 and step["ems"]["abs_error_mpa"]<.001
                and max(map(abs,res["max_curvature_error_per_mm"]))<CURVATURE_TOL
                and math.isfinite(res["maximum_rotation_rad"]), "Inconsistent displacement, EMS or rotation")
        minima = []
        for key in ("beam","shell"):
            entry = res[key]
            rows = entry["by_contour"]
            require(len(rows)==len(contours) and entry["initial_samples"]==
                    model[key+"_count"]*model[key+"_stations"]*model[key+"_traces_per_element"],
                    "Truncated traces")
            for i, (point,region) in enumerate(zip(rows,contours,strict=True)):
                require(point["contour"]==i, "Contour index mismatch")
                _point(point,region,tag,key=="beam")
            minima.append(min(rows,key=lambda r:r["clearance_mm"]))
            require(entry["minimum"]==minima[-1], "Wrong per-type minimum")
        require(res["minimum"]==min(minima,key=lambda r:r["clearance_mm"]), "Wrong per-step minimum")
    errors.extend(c["residual"] for c in post["contrasts"].values())
    maximum = [max(map(abs,column)) for column in zip(*errors,strict=True)]
    require(len(maximum)==6 and maximum==post["max_abs_residual"]
            and max(maximum[:3])==post["max_force_error_n"] and max(maximum[3:])==post["max_moment_error_nmm"]
            and max(s["ems"]["abs_error_mpa"] for s in post["steps"].values())==post["max_ems_error_mpa"],
            "Wrench or EMS mismatch")
    limit = bridge["min_clearance_mm"]
    dist = envelope["minimum"]["clearance_mm"]
    require(legacy["required_mm"]==limit==envelope["required_mm"]
            and legacy["minimum"]==min(legacy["by_step"].values(),key=lambda r:r["clearance_mm"])
            and legacy["ok"]==(legacy["minimum"]["clearance_mm"]>=limit)
            and envelope["minimum"]==min((r["minimum"] for r in envelope["by_step"].values()),
                                         key=lambda r:r["clearance_mm"])
            and envelope["signed_margin_mm"]==dist-limit and envelope["deficit_mm"]==max(0.,limit-dist)
            and envelope["ok"]==(dist-TOL_MM>=limit) and not envelope["engineering_release"],
            "Invalid clearance summary")


def check(data):
    require(data["convention_version"]==VERSION and data["baseline_head"]==BASE
            and data["study"]==STUDY and data["units"]==UNITS and not data["failed_diagnostics"]
            and data["contract_sha256"]==sha(CONTRACT) and not data["engineering_release"]
            and not data["whole_vehicle_verified"] and list(data["historical_1c"])==list(CASES_1C)
            and list(data["cases"])==list(CASES) and data["profile_checks"]==canonical(profile_checks()),
            "Wrong scope, CAD contract or profile evidence")
    original = read(HISTORY)
    old = {c["case_id"][:2]:c for c in original["cases"]}
    files = []
    for name,row in {**data["historical_1c"],**data["cases"]}.items():
        post = row["fea_post_audit"]
        p = row["params"]
        require(row["completed"] and row["returncode"]==row["ansys_errors"]==row["ansys_warnings"]==0
                and row["step_map"]==reg.ap.step_map(True) and row["macro_ascii"] and row["section_order"]=="H,B"
                and row["p16_support_verified"] and not row["p16_weld_verified"]
                and not row["engineering_release"] and not row["whole_vehicle_verified"]
                and p["p16_mode"]=="bearing" and p["p16_mesh_mm"]==40. and p["live_total_n"]==20000.
                and p["full_envelope"] and row["archived_rst_rechecked"], "Incorrect analysis scope")
        if name in old:
            bridge = row["bridge"]
            hashes = row["files_sha256"]
            source = old[name]
            require(source["params"]==p and original["cad"]["bridge_geometry_source"]==bridge
                    and source["fea_post_audit"]=={k:v for k,v in post.items() if k!="clearance_3d"}
                    and hashes=={**source["local_sha256"],
                                 **{Path(i["source"]).name:i["sha256"] for i in source["archive_files"]}},
                    "Altered 1C input, output or 2D comparison")
        else:
            bound = row["registration"]
            hashes = bound["files_sha256"]
            model = row["design_input"]
            design = model["design"]
            bridge = dict(design["bridge"],outline=design["outline"])
            mass = post["mass"]
            files.extend(row["archive"].values())
            require(model==selection(name) and bound["status"]=="ARCHIVED" and bound["case_id"]==name
                    and hashlib.sha256(reg._encode(bound)).hexdigest()==row["registration_sha256"]
                    and bound["convention_version"]==VERSION and not bound["dry_run"] and bound["solves"]==1
                    and not bound["cad_verified"] and not bound["engineering_release"]
                    and bound["cad_backend"]==model["cad_backend"]=="oem_native"
                    and bound["fidelity_tier"]==model["fidelity_tier"]=="CAD_PARAMETER_WITNESS"
                    and bound["archive_receipt"]==row["archive_receipt"]
                    and bound["design_sha256"]==hashes["design.json"]==model["design_sha256"]==design_hash(design)
                    and hashes["analysis.json"]==hashlib.sha256(reg._encode(row["analysis"])).hexdigest()
                    and p["wind_q_pa"]==125 and p["wind_cx"]==1.30 and not p["do_modal"] and not p["do_fatigue"]
                    and all(s["passed"] for s in post["beam_properties"].values())
                    and hashes["cad_mass.json"]==mass["cad_mass_sha256"]==model["support_evidence"]["mass_sha256"]
                    and abs(mass["suspended_net_kg"]-mass["fea_kg"]-mass["unmapped_residual_kg"])<1.e-7
                    and not mass["residual_applied_to_fea"] and set(row["violations"])=={"MODAL_NOT_RUN","FATIGUE_ESTIMATED"}
                    and not row["overall_pass"] and row["level_c"]==loaded_verdict(post["clearance_3d"],True)
                    and post["clearance"]["ok"] and post["clearance_3d"]["ok"]==(name!="lip_reject"),
                    "Design, response or registration mismatch")
        _audit_steps(post,bridge)
        check_nodal_evidence(row["beam_dofs"],post)
        receipt = row["archive_receipt"]
        require(receipt["case_registered"]==receipt["case_archived"]==len(row["archive"])
                and receipt["case_unconfirmed"]==receipt["case_pending"]==receipt["pending"]==0
                and not receipt["errors"] and "case.rst" in row["archive"], "Incomplete archive receipt")
        for key,item in row["archive"].items():
            require(hashes[key]==item["sha256"] and re.fullmatch("[0-9a-f]{64}",hashes[key])
                    and item["receipt_sha256"]==item["control_sha256"]
                    and item["bytes"]>=16*1024**2 and item["original_path_link_readback"]
                    and Path(item["source"])==Path(row["folder"])/key
                    and Path(item["archive_path"]).is_relative_to(Path(data["archive"]["archive"])),
                    "Invalid archived file")
    a = data["archive"]
    require(data["comparison"]==comparison(data), "Inconsistent comparison table")
    require(a["wlb"] and a["pending"]==0 and a["case_archived"]==len(files)==len({i["source"] for i in files})
            and a["completed_receipt_ordinals"]==list(range(a["completed_before"]+1,a["completed_at_verification"]+1))
            and a["bytes"]==sum(f["bytes"] for f in files)
            and a["completed_at_verification"]-a["completed_before"]==len(files), "Invalid WLB totals")



TITLES = dict(streamlined="非对称风嘴箱梁", double_box="双箱梁", t_girder="五肋 T 梁", lip_reject="风嘴凸缘反例",
              c2="1C c2", c3="1C c3")


def controls(row):
    post = row["fea_post_audit"]
    shell = min((v["shell"]["minimum"] for v in post["clearance_3d"]["by_step"].values()),
                key=lambda w:w["clearance_mm"])
    return post["clearance"]["minimum"],post["clearance_3d"]["minimum"],shell


def fixed_station_unrotated(row, point):
    """Keep the controlling station and contour fixed. Suppress its rotation only."""
    from envelope_solver import _dist_pt_to_seg, _point_in_poly
    ring = row["fea_post_audit"]["clearance_3d"]["contours"][point["contour"]]["xy_mm"]
    dy,dz = point["section_yz_mm"]
    _,y,z = point["local_axes"]
    x0,y0,_ = [p+dy*u+dz*v for p,u,v in zip(point["center_xyz_mm"],y,z,strict=True)]
    gap = min(_dist_pt_to_seg(x0,y0,*a,*b)[0] for a,b in zip(ring,ring[1:]) if a!=b)
    return -gap if _point_in_poly(x0,y0,ring) else gap


def comparison(data):
    table = {}
    for name,row in {**data["historical_1c"], **data["cases"]}.items():
        old,new,plate = controls(row)
        unrotated = fixed_station_unrotated(row,new)
        table[name] = dict(node=old["node"], node_step=old["step"], node_side=old["side"],
                           node_mm=old["clearance_mm"], rotated_mm=new["clearance_mm"],
                           at_control_without_rotation_mm=unrotated,
                           at_control_rotation_delta_mm=new["clearance_mm"]-unrotated,
                           domain=new["domain"], section=new["section"], contour_edge=new["contour_edge"],
                           delta_mm=new["clearance_mm"]-old["clearance_mm"], shell_mm=plate["clearance_mm"],
                           step=new["step"], side=new["side"], element=new["element"],
                           station=new["station"], corner=new["corner"], contour=new["contour"],
                           contour_id=new["contour_id"], deficit_mm=row["fea_post_audit"]["clearance_3d"]["deficit_mm"],
                           signed_margin_mm=row["fea_post_audit"]["clearance_3d"]["signed_margin_mm"])
    return table


def _xyz(points):
    return ", ".join(f"{v:.4f}" for v in points)


def markdown(data):
    rows = {**data["historical_1c"],**data["cases"]}
    out = ["# 波次 2 · 批次 2D　复杂断面与加载净空",
           "",
           "2026-12-19　·　`0A-2D`　·　基线 `3ef1583`　·　[机器账本](wave2_2d_complex_profiles.json)　·　[物理口径](physics_convention_lock.md)",
           "",
           "**三种代表断面的加载净空均高于 150 mm。右风嘴加装凸缘后，原节点法仍给出 155.6961 mm，"
           "三维复核得到 149.6253 mm，故拒绝该布置。** 1C 两例仍低于限值。"
           "本批只审计等截面桥下悬挂结构的线性静力响应，全部 `engineering_release=false`。",
           "",
           "## 六组对照",
           "",
           "单位为 mm。差值取三维最小值减节点筛查值。右侧、左侧按轨道中点分界。梁站位从 I 端 0 到 J 端 1，"
           "角点和轮廓使用从零开始的编号。表内壳最小值独立在全部板面采样路径中取最小。",
           "",
           "| 断面 | 2D 节点 | 3D 最小 | 差值 | 壳最小 | 对 150 余量 | 控制位置 |",
           "|---|---:|---:|---:|---:|---:|---|"]
    for name,r in rows.items():
        old,new,shell = controls(r)
        a,b = old["clearance_mm"],new["clearance_mm"]
        out.append(f'| {TITLES[name]} | {a:.4f} | **{b:.4f}** | {b-a:+.4f} | {shell["clearance_mm"]:.4f} | '
                   f'{b-150:+.4f} | {new["step"]} {new["side"]} · {new["contour_id"]} |')
    out += ["","| 断面 | 原节点 | 梁单元 / 域 | 站位 | 角点 | 轮廓 / 边 | 加载角点 XYZ（mm） |",
            "|---|---:|---|---:|---:|---|---|"]
    for name,r in rows.items():
        a,b,_ = controls(r)
        out.append(f'| {TITLES[name]} | {a["node"]} | {b["element"]} / {b["domain"]} | {b["station"]:.8f} | '
                   f'{b["corner"]} | {b["contour"]} / {b["contour_edge"]} | {_xyz(b["loaded_xyz_mm"])} |')
    out += ["",
            "1C c2、c3 均从原有 E 盘链接只读重建 11 步。原 LC9 右侧节点 2224 的平动、旧净空与封存表一致。"
            "现在是 2224→2222 的塔柱段内部角点控制，沿高度更接近桥缘。两例分别沿用 125 Pa × 1.30 与 150 Pa × 1.70，"
            "LC7 脚印分别为 200 和 100 mm。历史算例没有重算或再次归档。",
            "",
            "### 同一控制位置的转角影响",
            "",
            "固定三维控制工况、梁站位、角点和轮廓，保留中心线平动，只把该站的截面转角置零。下表差值单独反映该站的转角影响，未重新搜索全局最小值。",
            "",
            "| 断面 | 梁节点数 | ROTX / ROTY / ROTZ（mrad） | 置零后（mm） | 转角影响（mm） |",
            "|---|---:|---|---:|---:|"]
    for name,row in rows.items():
        ref = data["comparison"][name]
        angle = controls(row)[1]["rotation_rad"]
        out.append(f'| {TITLES[name]} | {row["beam_dofs"]["count"]} | '
                   + " / ".join(f"{x*1000:+.5f}" for x in angle)
                   + f' | {ref["at_control_without_rotation_mm"]:.5f} | {ref["at_control_rotation_delta_mm"]:+.5f} |')
    out += ["",
            "凸缘反例在同一站位把转角置零，净空仍仅 149.6439 mm。节点法漏判的主要原因是它只检查梁端中心与半宽，"
            "漏掉了梁段中间更接近凸缘尖端的位置。转角在该站另减 0.0187 mm。",
            "",
            "## 断面、支承与覆盖",
            "",
            "![断面与控制点](wave2_2d_complex_profiles.svg)",
            "",
            "前三图按同一比例绘制。末图局部放大右侧凸缘，虚线圆表示端节点 2224 的 25 mm 筛查半径，绿色为梁 2162 加载角点的 XY 投影。",
            "",
            "本批使用可复现的研究断面，未取得现场图纸。轨距 4200 mm，P35 顶面至指定梁底基准 2000 mm。"
            "车辆采用既有实测结构，桥体与障碍物作为沿 Z 等截面延伸的净空边界。荷载和支承相同的车体沿用相同命令流，"
            "每次均在全新目录独立求解。没有将桥体建成参与受力的桥车耦合模型。",
            "",
            "| 断面 | 车体 / 主弦（mm） | 左右支承边 | 左右竖距 | 左右未加载净空 | 左右最远检修距离 |",
            "|---|---|---|---:|---:|---:|"]
    for name,r in data["cases"].items():
        x = r["design_input"]
        d = x["design"]
        sides = [x["sides"][side] for side in ("left","right")]
        supports = [s["rail_support"] for s in sides]
        ids = " / ".join(f'{s["contour_id"]}.{s["edge"]}' for s in supports)
        chord = "×".join(f"{v:g}" for v in d["chord_mm"])
        out.append(f'| {TITLES[name]} | {d["n1"]}×{d["n2"]} / {chord} | {ids} | '
                   + " / ".join(f'{s["vertical_span_mm"]:.1f}' for s in supports)+" | "
                   + " | ".join(" / ".join(f"{s[k]:.2f}" for s in sides)
                                for k in ("clearance_mm","worst_reach_mm"))+" |")
    out += ["",
        "- [风嘴确认表](../ThesisExperiments/Ch5_CrossSectionDesign/examples/wave2_2d/streamlined.json)以图上 1 单位对应实际 10 mm。"
        "轨道中点位于图上 X=100，梁底基准 Y=20。实长坐标以轨道中点为 X 零点，向右、向上为正。两侧翼缘、斜腹板和管线独立。",
        "- [双箱测点](../ThesisExperiments/Ch5_CrossSectionDesign/examples/wave2_2d/double_box.csv)有两个分离实体。"
        "左箱支承标高 0，右箱 +80 mm。左右吊点至支承边最近端分别为 1180、1290 mm。左侧检查梁底与腹板，右侧另含翼缘底。"
        "不在中线封口。竖距量至指定梁底面，未据此设计吊架或证明连接强度。",
        "- [T 梁 DXF](../ThesisExperiments/Ch5_CrossSectionDesign/examples/wave2_2d/t_girder.dxf)与"
        "[CSV](../ThesisExperiments/Ch5_CrossSectionDesign/examples/wave2_2d/t_girder.csv)逐顶点、逐边和挂轨编号完全一致。"
        "两轨分别挂在边 4 和 12 的 600 mm 宽肋底，距肋缘 300 mm。保留所有肋间凹槽。检修距离上限为 3300 mm，按指定段到站立线的最远距离筛查，不证明人员通行。",
        "",
        "### 拒判与输入边界",
        "",
        "- 右凸缘 `lip_R` 向外伸出 114 mm。未加载筛查余量 +5.2177 mm。加载后第 3 号轮廓、边 0 控制，"
        "相对 150 mm 的余量为 −0.3747 mm，状态 `GEOMETRY_INFEASIBLE_WITHIN_SCOPE / LOADED_CLEARANCE_DEFICIT`。"
        "该例仍有正的物理间距。拒判指向限定候选，求解和结果审计均有效。",
        "- 双箱另加 `clash_L` 的纯几何反例在左侧第 3 号轮廓发现内部点，带符号净空 −191.8 mm，"
        "相对限值缺 341.8 mm。该值是截面相交的内部见证点深度，未计算最小分离平移量。此例不调用 MAPDL。",
        "- `source_kind=drawing/image` 必须保留 `confirmation`。单位 mm、cm、m 或图像 px，"
        "`scale` 是每坐标单位对应的实际长度，px 用 mm/像素。必须声明 `soffit_y`、两轨中心或轨距加轨道中线、"
        "桥型、逐边标注的轮廓、左右支承边、障碍物清单（可为空）和布尔 `confirmed=true`。"
        "图像纵轴须先转换为向上为正。未确认、缺尺度或轨距冲突均实测 `INPUT_INCOMPLETE`，未产生候选。"
        "系统不从图像推测尺寸。",
        "- 新版 CSV 通过 `kind,unit,rail_mid_x,soffit_y,role,id,index,x,y,zone,support` 明示基准。"
        "每条闭合环从 0 连续编号，段名指向从该顶点出发的边。DXF 读取唯一 `$INSUNITS`、"
        "`DATUM_<桥型>` 点、`BRIDGE_<编号>`、`OBSTACLE_<编号>` 闭合直线多段线和 `SURF_*`、`RAIL_LEFT/RIGHT` 逐边标注。"
        "未知比例、圆弧、非平面、基准或支承缺失均拒绝。中文编号按 [Autodesk DXF 字符串约定](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-DXF/files/GUID-2553CF98-44F6-4828-82DD-FE3BC7448113.htm)转义。"
        "原左右半断面格式与旧 DXF 保持兼容。检修目标和荷载需另行明确。",
        "- `outline.targets_by_side` 分别列出左右检修目标，两侧并集必须与总目标一致。每一侧独立核对支承边、挂轨竖线、障碍物、净距和覆盖。"
        "逐点几何支持 `double_box`、`t_girder`、`streamlined` 和通用 `polyline`。轮廓与障碍物均为实心简单多边形，"
        "桥体之间不能重叠或嵌套。闭合轮廓按出边标注，旧半断面 CSV 仍按到达边标注。",
        "",
        "## 实算与独立复核",
        "",
        "新算例均为 Q355B，20 kN、125 Pa、Cx=1.30、P16 承压网格 40 mm，板面满偏载、LC7 脚印 200 mm。"
        "Cx 为研究取值。全局最大下挠与合位移取 LC2、LC8、LC9、LC10 包络，LC5 为独立刚度工况。"
        "每例 11 步，0 错误、0 警告，退出码 0。",
        "",
        "| 算例 | 梁 / 壳 | 最大力残差 N | 最大矩残差 N·mm | EMS 差 MPa | 位移差 mm | 下挠 / 合位移 mm | LC5 跨中 / 悬臂 mm |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name,r in data["cases"].items():
        post = r["fea_post_audit"]
        m = post["clearance_3d"]["model"]
        u = max(step["max_u_error_mm"] for step in post["steps"].values())
        c,s = r["combined_response"],r["static_stiffness"]
        out.append(f'| `{name}` | {m["beam_count"]} / {m["shell_count"]} | {post["max_force_error_n"]:.3e} | '
                   f'{post["max_moment_error_nmm"]:.6f} | {post["max_ems_error_mpa"]:.3e} | {u:.3e} | '
                   f'{c["global_down_mm"]["value"]:.4f} / {c["global_usum_mm"]["value"]:.4f} | '
                   f'{s["mid_mm"]:.4f} / {s["cant_mm"]:.4f} |')
    err = max(max(step["max_curvature_error_per_mm"]) for r in rows.values()
              for step in r["fea_post_audit"]["clearance_3d"]["by_step"].values())
    out += ["",
        "逐步核对三向合力、三向力矩、增量及风向对照，严格小于 0.01 N 和 2 N·mm。"
        "主梁 EMS 端部组合、全模型位移、各测站、承压配对、应力和质量四账均保存在 JSON 中。",
        "",
        "### 旋转和投影",
        "",
        "1. 在 MAPDL 18.0 静力结果中逐步核对六自由度名、节点方向和二次梁连接槽。"
        "取 I→J 为局部 x，定向点 K 指定正 xz 半平面。无 K 时由全局 Z 与局部 x 的叉积确定 y，近竖向用全局 Y。"
        "按 [BEAM188 单元参考](https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/ans_elem/Hlp_E_BEAM188.html)核对约定，"
        "另将 I、J、内部节点 M 的弧度转角插值导数与两端 SMISC 扭率、曲率（10/8/9、23/21/22）逐梁比对。"
        f"六例最大偏差 {err:.3e} rad/mm，阈值 1e−9 rad/mm。方向和单位不符即停止审计。",
        "2. 主弦仍按 `SECDATA,H,B`。由 RST 截面库读取局部 y、z 的半尺寸，四角及四边中点按右手转角向量旋转，"
        "叠加二次中心线位移。每条轨迹先取含端点的 9 站，再按距离下界和曲率界加密。"
        "3. [SHELL181 单元参考](https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_elem/Hlp_E_SHELL181.html)"
        "用于核对四节点与壳法向。P35、P17、P11、P16、P18 均按节点旋转后的半厚度向量取双面，"
        "每面四边及两条对角连线各取 5 站并加密。",
        "4. 按每个闭合实体独立计算 XY 欧氏距离，内部为负、外部为正，所有梁壳轨迹共同取最小。"
        "1e−8 mm 是轨迹数值收敛阈值。该方法没有覆盖连续面内所有点、沿桥纵向变化、运动路径或接触重分配，不能作为加工精度或整车碰撞放行依据。",
        "",
        "### 来源和复核方法",
        "",
        "- `cad_backend=oem_native`、`fidelity_tier=CAD_PARAMETER_WITNESS` 指向已有 2C 车体参数点。"
        "仅在车体、材料、轨距、门架偏移、承压实测表与既有质量哈希一致时移用计量证据。新断面均为 `cad_verified=false`，"
        "未启动新的 SolidWorks 验证，未扩充 `cad_verified_domain`。定制平段另标 `apdl_concept`。"
        "模态、疲劳、焊接、登临和整车仍需专项核验，四组的 `overall_pass` 均为 false。",
        f'- 新结果位于 `{data["archive"]["runs"]}`。串行持 `solver_execution_lock(DEFAULT_RUNS)`。'
        f'符合 16 MiB 阈值的 {data["archive"]["case_archived"]} 份结果共 {data["archive"]["bytes"]/2**20:.3f} MiB。'
        "全部通过归档模块存入 `F:\\ANSYS_Archive\\Auto`，累计完成 68 → 72，待归档 0。"
        "本机回执、WLB 索引、卷 ID 链接与 F 盘文件身份、E 盘原路径 SHA-256 和整份 RST 重建均核对一致。无失败诊断目录。",
        "- 机器账本的 `comparison` 给出六例摘要。各例 `beam_dofs` 记录控制梁 I、J、M 的坐标、平动和弧度转角。"
        "所有梁节点按号升序排列，节点号使用小端 64 位整数，逐步六列数据按行用小端双精度数，分别计算 SHA-256。"
        "逐轮廓、逐工况的梁壳控制点见 `fea_post_audit.clearance_3d.by_step`。",
        "- 在主仓根目录执行下列命令。第一条只用仓库和本机 Python 依赖，第二条增加 E/F 实际证据重读。"
        "二者均不启动求解、归档或模型调用。追加 `--json`、`--markdown` 或 `--svg` 可将对应内容输出至标准输出。",
        "",
        "```powershell",
        "$py = 'E:\\ANSYS_APDL_Workspace\\.venv\\Scripts\\python.exe'",
        "$check = '.\\ThesisExperiments\\Ch5_CrossSectionDesign\\wave2d_evidence.py'",
        "& $py -B -X utf8 $check --offline",
        "& $py -B -X utf8 $check",
        "```"]
    return "\n".join(out)+"\n"



def _lip_detail(svg, data, label, title, small):
    """Compare the old beam-end radius and the loaded tower corner at the same tip."""
    import numpy as np
    from rotated_clearance import rotate, quadratic
    row = data["cases"]["lip_reject"]
    old,new,_ = controls(row)
    ring = row["fea_post_audit"]["clearance_3d"]["contours"]
    nodes = row["beam_dofs"]["nodes_ijm"]
    require(old["step"]==new["step"] and old["closest_xy_mm"]==new["closest_xy_mm"],
            "Tip comparison requires a common load and target")
    coords = np.array([r["xyz_mm"] for r in nodes])+np.array([r["displacement_mm"] for r in nodes])
    turns = np.array([r["rotation_rad"] for r in nodes])
    line = np.linspace(0.,1.,65)
    v = np.array(new["section_yz_mm"])@np.array(new["local_axes"])[1:]
    trace = quadratic(coords,line)+rotate(quadratic(turns,line),v)
    target = np.array(old["closest_xy_mm"])
    center = np.array(old["loaded_xyz_mm"][:2])
    radius = old["half_width_mm"]
    disk = center+radius*(target-center)/math.dist(target,center)
    base,scale = 976,1.43
    def xy(p):
        return 295+(p[0]-target[0])*scale,base+141-(p[1]-target[1])*scale
    def path(points,color,fill="none",close=False,width=2):
        pairs = " ".join("%.3f,%.3f"%xy(p) for p in points)
        end = " Z" if close else ""
        svg.append(f'<path d="M {pairs}{end}" stroke="{color}" fill="{fill}" stroke-width="{width}"/>')
    def point(p,color):
        x,y = xy(p)
        svg.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="4.5" fill="{color}"/>')
    svg.append(f'<rect x="22" y="{base}" width="1056" height="284" rx="12" fill="white"/>')
    # Clip the nose at the left edge, including in SVG readers without clipPath support.
    cut = target[0]+(52-295)/scale
    nose = []
    body = ring[0]["xy_mm"]
    for a,b in zip(body,body[1:]):
        if a[0]>=cut:
            nose.append(a)
        if (a[0]>=cut)!=(b[0]>=cut):
            nose.append([cut,a[1]+(b[1]-a[1])*(cut-a[0])/(b[0]-a[0])])
    path(nose,"#607d95","#d5e2ed",True)
    path(ring[new["contour"]]["xy_mm"],"#ab6900","#f8ca76",True)
    cx,cy = xy(center)
    svg.append(f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{scale*radius:.3f}" fill="#edf4fa" '
               'stroke="#4b6686" stroke-width="1.5" stroke-dasharray="5 4"/>')
    path(trace,"#007b74",width=3)
    path([target,disk],"#4b6686")
    path([target,new["loaded_xyz_mm"]],"#b93431",width=3)
    for pt in (center,disk):
        point(pt,"#4b6686")
    for pt in (target,new["loaded_xyz_mm"]):
        point(pt,"#b93431")
    label(300,base+81,"2D   节点半宽",small+' fill="#4b6686"')
    label(315,base+169,"3D   内部角点",small+' fill="#b93431"')
    label(148,base+179,"lip_R",small)
    label(418,base+232,"梁角轨迹",small+' fill="#007b74"')
    svg.append(f'<path d="M55 {base+262}h{50*scale}" stroke="#485969" stroke-width="2"/>')
    label(55,base+248,"50 mm",small)
    label(670,base+49,"04   风嘴凸缘反例 · 局部放大",title)
    label(670,base+86,f'{new["step"]}   /   右侧   /   旧节点法 {old["clearance_mm"]:.4f} mm',small)
    label(670,base+146,f'{new["clearance_mm"]:.4f} mm','font-size="37" font-weight="bold" fill="#b93431"')
    label(670,base+182,f'梁 {new["element"]}   /   站位 {new["station"]:.5f}   /   角点 {new["corner"]}',small)
    label(670,base+239,f'相对 150 mm 余量    {new["clearance_mm"]-150:+.4f} mm',small)


def section_figure(data):
    """Three equal-scale transverse projections and the right-hand clearance detail."""
    from bridge_design import polygons
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 1282" role="img">',
           '<title>多轮廓断面、未加载车体包络与三维加载净空控制点</title>',
           '<rect width="1100" height="1282" fill="#f6f8fa"/>',
           '<g font-family="Microsoft YaHei UI,Microsoft YaHei,Noto Sans CJK SC,sans-serif" fill="#133347">']
    def label(x,y,text,style):
        svg.append(f'<text x="{x}" y="{y}" {style}>{text}</text>')
    title = 'font-size="22" font-weight="bold"'
    small = 'font-size="16"'
    label(34,38,"桥车断面与加载净空", title)
    for i,(name,color) in enumerate((("桥体","#607d95"),("未加载车体","#007b74"),("障碍物","#b47a05"),
                                      ("加载后控制点","#b93431"))):
        x = (485,585,740,875)[i]
        svg.append(f'<circle cx="{x}" cy="32" r="6" fill="{color}"/>')
        label(x+14,38,name,small)
    for i,case in enumerate(CASES[:3]):
        row = data["cases"][case]
        outcome,_ = candidate(case)
        selected = outcome["selected"]
        geo = outcome["geometry"]
        obj = row["fea_post_audit"]["clearance_3d"]
        new = obj["minimum"]
        ybase = 64+304*i
        scale = .024
        x0,y0 = 337,ybase+254
        def xy(x,y):
            return f"{x0+x*scale:.3f},{y0-y*scale:.3f}"
        def path(points,stroke,fill="none",close=False,style=""):
            coords = " ".join(xy(x,y) for x,y in points)
            end = " Z" if close else ""
            svg.append(f'<path d="M {coords}{end}" stroke="{stroke}" stroke-linejoin="round" '
                       f'fill="{fill}" stroke-width="1.7" {style}/>')
        svg.append(f'<rect x="22" y="{ybase}" width="1056" height="284" rx="12" fill="white"/>')
        for body in geo["contours"]:
            path(body["vertices_mm"],"#607d95","#d5e2ed",True)
        for ring in geo["obstacles"]:
            path(ring,"#ab6900","#f8ca76",True)
        for side,r in selected["sides"].items():
            sign = -1 if side=="left" else 1
            for polygon in polygons(selected["car"]):
                path([(sign*x,y) for x,y in polygon],"#007b74","#c0e7dd",True)
            p = r["rail_support"]
            path([(p["x_mm"],selected["car"]["lug_top_y_mm"]),(p["x_mm"],p["y_mm"])],"#007b74")
        path([(0,-700),(0,9500)],"#9babb9",style='stroke-dasharray="5 6"')
        path([(-12000,-300),(-10000,-300)],"#485969")
        label(55,ybase+250,"2 m", small)
        p,q = ((x-ORIGIN[0],y-obj["walkway_top_y_mm"]) for x,y in
               (new["loaded_xyz_mm"][:2],new["closest_xy_mm"]))
        path([p,q],"#b93431")
        cx,cy = xy(*p).split(",")
        svg.append(f'<circle cx="{cx}" cy="{cy}" r="9" fill="none" stroke="#b93431" stroke-width="3"/>')
        label(670,ybase+49,f"0{i+1}   {TITLES[case]}",title)
        side = "右侧" if new["side"]=="R" else "左侧"
        label(670,ybase+86,f'{selected["n1"]} × {selected["n2"]}   /   {new["step"]}   /   {side}   /   {new["contour_id"]}',small)
        label(670,ybase+146,f'{new["clearance_mm"]:.4f} mm','font-size="37" font-weight="bold" fill="#007b74"')
        label(670,ybase+182,f'梁 {new["element"]}   /   站位 {new["station"]:.5f}   /   角点 {new["corner"]}',small)
        label(670,ybase+239,f'相对 150 mm 余量    {new["clearance_mm"]-150:+.4f} mm',small)
    _lip_detail(svg,data,label,title,small)
    return "\n".join(svg+["</g>","</svg>",""])


def publication(data):
    return {DOC:reg._encode(data)+b"\n", REPORT:markdown(data).encode("utf8"),
            DOC.with_suffix(".svg"):section_figure(data).encode("utf8")}


def offline(data):
    check(data)
    require(data["implementation_sha256"]==manifest() and
            data["archived_2c_sources_sha256"]==checksum(read(PREVIOUS)["implementation_sha256"]),
            "Implementation or historical source hash changed")
    lock = read(LOCK)
    item = lock["wave2_2d"]
    for path,marker,end in ((LOCK, b',\n  "wave2_2d"', b'\n}\n'),
                            (LOCK.with_suffix(".md"), b'\n## 2D', b'')):
        content = path.read_bytes().replace(b"\r\n",b"\n")
        head,found,_ = content.partition(marker)
        # The authoritative lock now carries 0A-2E.  Reconstruct the sealed
        # 0A-2C prefix by replacing whatever current root version is present.
        root_version = (str(lock["convention_version"]).encode()
                        if path.suffix == ".json" else VERSION.encode())
        original = head.replace(root_version,b"0A-2C",1)+end
        require(found and hashlib.sha256(original).hexdigest()==item["historical_lock_sha256"][path.name],
                "The 0A-2C lock prefix changed")
    require(lock["convention_version"] in (VERSION, "0A-2E") and item["baseline_head"]==BASE
            and item["registrations"]=={k:r["registration_sha256"] for k,r in data["cases"].items()}
            and item["comparison"]==comparison(data) and item["archive"]==data["archive"]
            and item["convention_version"]==VERSION and item["contract_sha256"]==sha(CONTRACT)
            and not item["engineering_release"], "Wrong lock version, archive or comparison")
    for name,(path,expected) in zip(("evidence","report","figure"),publication(data).items(),strict=True):
        require(item[name]==path.name and item[name+"_sha256"]==sha(path)
                and expected==path.read_bytes(), "Stale product "+name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline",action="store_true",help="No E/F model or RST reads")
    output = parser.add_mutually_exclusive_group()
    for option in ("json","markdown","svg"):
        output.add_argument("--"+option,action="store_true")
    args = parser.parse_args()
    data = read(DOC) if args.offline else assemble()
    emitting = args.json or args.markdown or args.svg
    if args.offline or not emitting:
        offline(data)
    else:
        check(data)
    if emitting:
        key = DOC if args.json else REPORT if args.markdown else DOC.with_suffix(".svg")
        sys.stdout.buffer.write(publication(data)[key])
    else:
        print("OFFLINE" if args.offline else "FULL RST REPLAY", VERSION,
              "2 historical + 4 new, 66 steps", sha(DOC))


if __name__ == "__main__":
    main()
