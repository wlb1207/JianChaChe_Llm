"""Read-only replay of Wave 2C evidence. Does not invoke CAD, MAPDL or archiving.

--write updates only the repository report JSON after a complete verification.

Only --write-comparisons may create files in the dedicated 2C comparison
folder. Existing native copies, analysis folders and historical inputs are
immutable. Reports use absolute source paths plus SHA-256, with no inferred
manufacturing or service approval.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import subprocess
from xml.etree import ElementTree

import design_space_contract as space
import dynamic_case_registry as reg
from design_contract import design_bytes, design_hash
from interference_diff import compare_files, DEFAULT_BASELINE, STATES
from mass_accounts import reconcile, validate_cad, instance_index, ROLE_FILE
from native_edit_audit import cad_files
from native_mass import replay as mass_replay
from portal_interface import frame, verify_motion
from section_library import audit_catalog, section_screen, strong_axis
from section_materials import material_limits, material_cards
from wave2_cases import require, read
from wave2_native import TOP, digest, save, ROOT as PREVIOUS
from wave2c_cases import evidence_for, verify
from wave2c_native import ROOT, STUDY, DOCS, design_for

RUNS = reg.ap.DEFAULT_RUNS / STUDY
COMPARISONS = ROOT / "_comparisons"
DOC = DOCS / "wave2_2c_section_material_portal.json"
CONTRACT = Path(__file__).with_name("design_space_contract.json")


def source(path):
    return dict(path=str(path), sha256=digest(path), bytes=path.stat().st_size)


def replay_diff(path, before, after, *, occurrences=None):
    """Recompute from raw pairs, comparing the intersection of v1 and v2 formats."""
    saved = read(path)
    rebuilt = compare_files(before, after, occurrences=occurrences)
    if saved.get("schema") == 1:
        # V2 adds by-state volumes and more detailed part roles.
        original = {k:v for k,v in rebuilt.items() if k!="by_state"}
        original["schema"] = 1
        for field in ("regions","groups"):
            original[field] = [dict(a,roles=b["roles"]) for a,b in zip(rebuilt[field],saved[field],strict=True)]
        require(saved == original, "Stale original interference Diff")
    else:
        require(saved == rebuilt, "Stale interference Diff")
    return rebuilt


def delta_summary(data):
    keys = ("baseline_count","variant_count","counts","before_mm3","after_mm3","delta_mm3","causes",
            "distinct_baseline_pairs","distinct_variant_pairs","distinct_pair_counts","sources","by_state")
    by_role = defaultdict(lambda:dict.fromkeys(STATES,0))
    by_cause = defaultdict(lambda:dict(regions=0,delta_mm3=0.))
    for event in data["regions"]:
        roles = "/".join(sorted(event["roles"]))
        by_role[roles][event["state"]] += 1
        cause = by_cause[event["classification"]]
        cause["regions"] += 1
        cause["delta_mm3"] += event["delta_mm3"]
    return dict({k:data[k] for k in keys}, by_role=dict(by_role), by_cause=dict(by_cause),
                affected_groups=[g for g in data["groups"] if any(g["counts"][k] for k in STATES[:3])])


def comparison(label, before, after, *, write=False, occurrences=None):
    """Keep new reports beside the 2C copies. Never backfill evidence in a 2B directory."""
    require(COMPARISONS.resolve()==COMPARISONS and Path(label).name==label, "Unsafe comparison path")
    target = COMPARISONS / label / "interference_diff.json"
    require(target.resolve()==target,"Redirected comparison")
    if write and not target.exists():
        target.parent.mkdir(exist_ok=True,parents=True)
        compare_files(before,after,target,occurrences=occurrences)
    raw = replay_diff(target,before,after,occurrences=occurrences)
    return dict(report=source(target),**delta_summary(raw))


def audit_path(root):
    return root / "placement_evidence" / "cad_audit.json"


def historical_diffs(write=False):
    results = {}
    for name in ("N65b","N47b"):
        report = comparison("S0_to_"+name, DEFAULT_BASELINE, audit_path(PREVIOUS/name),write=write)
        ref, = [r for r in space.CAD["verified"] if r["copy"]==PREVIOUS.name+"/"+name]
        require(ref["identity_verified"] and report["sources"]["variant"]["sha256"]==ref["audit_sha256"]
                and report["variant_count"]==ref["interferences"] and report["baseline_count"]==156,
                "Historical pairing mismatch")
        results[name] = report
    return results


def check_database(root, ledger):
    saved = read(root/"placement_evidence/material_writes.json")
    path = root/saved["snapshot"]
    require(path.parent==root and path.resolve()==path and path.name==Path(saved["source"]).name,
            "Material snapshot must reside in the assembly copy")
    require(saved["database_sha256"]==digest(path), "Wrong study material library")
    writes = {(row["file"],row["config"]):row["material"] for row in saved["writes"]}
    require(len(writes)==len(saved["writes"]), "Duplicate material write")
    observed = {}
    for part in ledger["instances"]:
        key = (part["file"],part["configuration"])
        require(part["material"]==part["assigned_code"]==writes[key]
                and Path(part["database"]).stem.lower()==path.stem.lower(), "Material configuration mismatch")
        observed[key] = part["material"]
    require(writes==observed,"Missing material readback")
    props = {}
    catalog = material_cards()
    for item in ElementTree.parse(path).getroot().iter("material"):
        code = item.attrib["name"]
        if code not in writes.values():
            continue
        card = catalog[code.upper()]
        entry = {p.tag:float(p.attrib["value"]) for p in item.find("physicalproperties")}
        expected = dict(EX=card["elasticModulusMpa"]*1.e6, NUXY=card["poissonRatio"],
                        DENS=card["densityKgPerM3"], SIGYLD=card["yieldStrengthMpa"]*1.e6,
                        SIGXT=card["tensileStrengthMpa"]*1.e6)
        require(all(math.isclose(entry[k],x,rel_tol=1.e-9) for k,x in expected.items()),"Material SI mismatch")
        props[code] = entry
    require(set(props)==set(writes.values()),"Material library differs from the assembly")
    return dict(database=source(path),writes=source(root/"placement_evidence/material_writes.json"),
                configurations_by_material=dict(Counter(writes.values())),properties_si=props)


def check_mass(root, d, fea):
    ev = root/"placement_evidence"
    from native_mass import measurement_directory
    directory = measurement_directory(ev)
    table = ev/("concept/concept_extrema.tsv" if d.get("custom_outer_flat_mm") else reg.TSV)
    ledger = mass_replay(root,d,directory)
    require(ledger==read(directory/"cad_mass.json"), "Stale mass, faces or instances")
    validate_cad(ledger,d,table)
    accounts = reconcile(ledger,fea)
    counts = Counter(row["assigned_code"] for row in ledger["instances"])
    plates = ledger["plates"]
    report = dict(measurement=ledger["measurement"],materials_kg=ledger["materials_kg"],
                  material_readback_verified=ledger["material_readback_verified"],instance_materials=dict(counts),
                  assumed_accessories=ledger["accessory_assumptions"],accounting=accounts,
                  plate_readings=plates,
                  nominal_plate_mm_counts=dict(Counter(str(x["nominal_mm"]) for x in plates)),
                  plate_max_error_mm=max(abs(x["nominal_mm"]-x["measured_mm"]) for x in plates),
                  inputs={s:source(directory/s) for s in ("cad_mass.json","measured.json","mass_bodies.tsv")})
    if d.get("material_profile"):
        report["material_verification"]=check_database(root,ledger)
    return report

def verify_sections(folder, d, raw, post):
    """Replay the recorded macro and audit oblique webs, strong axes and physical mass attachments."""
    from fea_post_audit import _mesh, beam_properties, mass_attachments
    from wave2_geometry import archived_text
    settings=read(folder/"analysis.json")
    params=reg._params(d,settings,folder)
    commands,_=reg.ap.render_apdl_macro(params)
    old=folder.name in {r[1] for r in INITIAL_CASES} or folder.name=="g04_flat1150"
    legacy_nodes=old and folder.name!="n47h100_e"
    expected=archived_text(commands,legacy_nodes=legacy_nodes) if old else commands
    require(expected==(folder/"case.mac").read_text("ascii") and strong_axis(expected)
            and raw["meta"].get("oblique_web_basis")==(
                None if old else "HREC_projected_outer_and_inner_v2"),"Macro or web convention changed")
    if old:
        from ansys.mapdl import reader
        rst=reader.read_binary(str(folder/"case.rst"))
        try:
            mesh=_mesh(rst)
            properties=beam_properties(mesh,params.resolved(),enforce=False)
            attachments=mass_attachments(mesh)
        finally:
            del rst
    else:
        properties=post["beam_properties"]
        attachments=post["mass_attachments"]
    require(set(properties)=={"11","12","21","22"} and all(
        r["passed"]==(not old or k in ("11","12")) for k,r in properties.items())
        and all(not v["off_beam"] and not v["duplicates"] and v["count"]>0 for v in attachments.values()),
        "Section or mass attachment mismatch")
    mass=post["mass"]["by_section"]
    bias=0.
    for k,row in properties.items():
        require(math.isclose(mass[k]["section_area_mm2"],row["rst_area_mm2"],abs_tol=1.e-6),
                "Section ledger and RST disagree")
        if k in ("21","22"):
            bias+=mass[k]["mass_kg"]*(1.-row["expected_area_mm2"]/row["rst_area_mm2"])
    require(abs(bias)<1.e-6 if not old else bias>.01,"Unexpected oblique mass contribution")
    return dict(macro_reproduced=True,beam_properties=properties,projected_walls_verified=not old,
                selector="NSLE,S" if legacy_nodes else "NSLE,S,POS,1 + NSLE,A,POS,2",
                attachments=attachments,web_mass_bias_kg=bias,
                basis="original recorded web walls" if old else raw["meta"]["oblique_web_basis"])


def native_section_check(ev, met, d, two, sections):
    """Cross-check SW planes, rectangular chamber, arm dimensions and P34 wall edit."""
    from wave2_evidence import arm_errors
    arms=arm_errors(met,d)
    audit=read(ev/"cad_audit.json")
    rows={row["rel"]:row for row in audit["section_upgrades"]}
    tube=rows[r"桁架2\1-方管70×70×5-1159.SLDPRT"]
    b,h,t=d["chord_mm"]
    require(len(arms)==9 and tube["readback_mm"]=={
        "D3@草图2":b,"D1@草图2":h,"D2@草图2":b-2*t,"D4@草图2":h-2*t} and not tube["red"]
        and two["driver"]=="D5@拉伸-薄壁1" and Path(two["part"]).name.startswith("34-"),
        "Incomplete P1 chamber, arm or P34 witness")
    diagonals={"21":(r"桁架1\7-方管50×50×5×1748.SLDPRT",27.),
               "22":(r"桁架1\5-方管50×50×5-1603.SLDPRT",12.)}
    require(sorted(audit["solid_section_mismatches"])==sorted(a[0] for a in diagonals.values()),
            "Unexpected unaccounted SW section")
    observed={}
    for k,(part,angle) in diagonals.items():
        planes=sorted(rows[part]["solid_section"]["axes"],key=lambda a:a["outer_mm"])
        require(len(planes)==2 and not rows[part]["red"],"Missing oblique planes")
        co=math.cos(math.radians(angle))
        errors=[]
        for row,factor in zip(planes,(co,1.)):
            errors.extend([abs(row["outer_mm"]-50*factor), abs(row["inner_mm"]-(50.-2*d["web_mm"])*factor)])
            errors.extend(abs(x-d["web_mm"]*factor) for x in row["walls_mm"])
        area=math.prod(z["outer_mm"] for z in planes)-math.prod(z["inner_mm"] for z in planes)
        target=sections["beam_properties"][k]
        require(max(errors)<.002 and abs(area-target["expected_area_mm2"])<.1,"SW diagonal geometry changed")
        observed[k]=dict(part=part,angle_deg=angle,planes=planes,max_error_mm=max(errors),
                         sw_area_from_rounded_planes_mm2=area,rst_minus_sw_mm2=target["rst_area_mm2"]-area)
    return dict(arms=arms,maximum_arm_error_mm=max(abs(s["error_mm"]) for s in arms),
                chamber=tube,diagonals=observed,readback=source(ev/"cad_audit.json"))


def strength_review(material, response):
    """Evaluate the extra strength basis on the recorded main-beam envelope only."""
    truss = material["limits"]["zones"]["truss"]
    ref = truss["strength_reference"]
    checks = {}
    for combo, peak in response["stress_combinations"].items():
        limit = ref["allowable_mpa"][combo]
        require(truss["allowable_mpa"][combo] == peak["limit_mpa"]
                and material["limits"]["factors"][combo] == peak["n"],
                "Wrong material or safety factor in main stress check")
        checks[combo] = dict(peak_mpa=peak["peak_mpa"], step=peak["control_step"],
                             original_limit_mpa=peak["limit_mpa"], reference_limit_mpa=limit,
                             utilisation=peak["peak_mpa"]/limit, below_limit=peak["peak_mpa"] <= limit)
    return dict(section_ids=response["main_sections"], material=truss["code"], rule=ref["rule"],
                combinations=checks, engineering_release=False)


def verify_solve(case, run, tag=None, edit=None):
    """Verify receipts, re-derive all six reactions, EMS and clearances, and compare the sealed replay."""
    d, ev, record = evidence_for(case,tag,edit)
    folder = RUNS/run
    require(folder.parent==RUNS and folder.resolve()==folder, "Invalid analysis directory")
    proof = verify(folder,d,record)
    archive_readback = read(folder/"archive_readback.json")
    require(archive_readback==json.loads(reg._encode(proof)), "Archived replay changed")
    require(strong_axis((folder/"case.mac").read_text("ascii")), "Wrong H,B ordering")
    summary = proof["summary"]
    raw = read(folder/"apdl_audit.json")
    post = proof["fea_post_audit"]
    require(not summary["engineering_release"] and not summary["overall_pass"] and not post["failures"]
            and len(post["steps"])==11 and set(post["steps"])==set(summary["step_map"])
            and summary["mass"]==post["mass"] and summary["clearance"]==post["clearance"]
            and raw["meta"]["mac_sha256"]==digest(folder/"case.mac")
            and raw["meta"]["chord_guard"]["ok"] and not raw["meta"]["p12_backward_segments"],
            "Incomplete or inconsistent 11-step assessment")
    keys = ("step_map","returncode","ansys_errors","ansys_warnings","overall_pass","violations",
            "p16_support_verified","p16_weld_verified","static_stiffness","combined_response","task_specific",
            "stress_combinations","max_abs_residual","max_force_error_n","max_moment_error_nmm",
            "max_ems_error_mpa","min_rfy_n","min_rfy_step","min_rfy_node","modal_status","fatigue_status")
    outputs = ("case.mac","case.out","design.json","analysis.json","registration.json","summary.json",
               "archive_readback.json","apdl_audit.json")
    response = dict({k:summary[k] for k in keys},minimum_clearance=post["clearance"]["minimum"],
                    clearance_by_step_mm={k:v["clearance_mm"] for k,v in post["clearance"]["by_step"].items()},
                    component_order=post["component_order"], mass_centroid_mm=post["mass"]["centroid_mm"],
                    load_n=raw["params"]["live_total_n"],wind_q_pa=raw["params"]["wind_q_pa"],
                    strong_axis=True,ascii=True,independent_rst_verified=post["ok"],engineering_release=False)
    response.update(origin_mm=post["origin_mm"],fixed_stations=post["fixed_stations"],
                    section_check=verify_sections(folder,d,raw,post),
                    p16_plates=summary["p16"]["plates"],lc7_max_mpa=summary["lc7_max"],
                    ems_indices=post["ems_indices"],main_sections=post["main_sections"],contrasts=post["contrasts"],
                    gravity=post["gravity"],
                    peak_u_error_mm=max(row["max_u_error_mm"] for row in post["steps"].values()),
                    per_step={key:{k:v[k] for k in ("index","applied","reactions","live_and_wind","by_zone","residual","incremental_residual","supports",
                                                   "points","ems","max_u_error_mm")}
                              for key,v in post["steps"].items()},
                    negative_support_steps={key:min(i["reactions"][1] for i in row["supports"])
                        for key,row in post["steps"].items() if any(i["reactions"][1]<0. for i in row["supports"])},
                    hold_down_review=summary["min_rfy_n"]<0.,
                    min_clearance_limit_mm=d["bridge"]["min_clearance_mm"],
                    clearance_screen_pass=post["clearance"]["minimum"]["clearance_mm"]>=d["bridge"]["min_clearance_mm"])
    result = dict(case=case,run=run,design=d,analysis=read(folder/"analysis.json"),
                  design_sha256=design_hash(d),material=material_transfer(d,raw,folder/"case.mac",post),
                  files={p:source(folder/p) for p in outputs}, archive=proof["archive"],
                  status=proof["registration"]["status"],response=response,
                  section=section_screen((*d["chord_mm"],d["web_mm"],d["col70_mm"]),
                                         d.get("material_profile"),offset_mm=d.get("portal7_offset_mm",0.)),
                  concept_only=bool(d.get("custom_outer_flat_mm")),cad_verified=bool(ev),
                  scope="Parameter witness only" if ev else "APDL_CONCEPT",
                  whole_vehicle_verified=False,engineering_release=False)
    response["strength_reference"] = strength_review(result["material"], response)
    if not ev:
        return result,post["mass"]
    root = ev.parent
    mass = check_mass(root,d,post["mass"])
    require(mass["accounting"]==read(folder/"mass_accounts.json")
            and digest(folder/"cad_mass.json")==record["mass_sha256"]==post["mass"]["cad_mass_sha256"],
            "Incomplete per-instance mass evidence")
    result["mass"] = mass
    result["files"]["mass_accounts.json"] = source(folder/"mass_accounts.json")
    record.update(registration_sha256=proof["registration_sha256"],rst_sha256=proof["archive"]["case.rst"]["sha256"],
                  readback_sha256=digest(folder/"archive_readback.json"),mass_accounts_sha256=digest(folder/"mass_accounts.json"),
                  mass_bodies_sha256=mass["inputs"]["mass_bodies.tsv"]["sha256"],
                  measurement_sha256=mass["inputs"]["measured.json"]["sha256"],run=STUDY+"/"+run,
                  engineering_release=False)
    if d.get("material_profile"):
        record.update(material_database_sha256=mass["material_verification"]["database"]["sha256"])
    one = read(ev/"level1.json")
    two = read(ev/("edit_"+edit)/"level2.json")
    met = read(ev/"adaptive_metrology.json")
    projection = met["static_projection"]
    delta = replay_diff(root/"interference_diff.json",DEFAULT_BASELINE,audit_path(root))
    geometry = frame((ev/reg.TSV).read_text("utf16").splitlines())
    require(abs(geometry["gauge_mm"]-record["gauge_mm"])<.01 and all(abs(v-w)<.01 for v,w in
            zip([geometry["gaps_mm"][k] for k in ("fixed","moving")],result["section"]["portal7_gaps_mm"])),
            "Portal projections not reproduced")
    x1,x2=geometry["groups"]["truss_34"][0]
    lateral=[min(max(box[0][0]-x2,x1-box[0][1]) for name,box in geometry["local_boxes"].items()
                 if "/1-吊板" in name and name.startswith(prefix)) for prefix in ("固定","活动")]
    require(math.dist(lateral,result["section"]["hanger_lateral_gap_mm"])<.01, "Hanger projection changed")
    require(delta["variant_count"]==record["interferences"], "SW interference count mismatch")
    result["sw"] = dict(tag=tag,copy=str(root),version=one["revision"],level1_pid=one["solidworks_pid"],
        level2_pid=two["pid"],level1_identity=one["identity"],level2_passed=two["passed"],
        section_witness=native_section_check(ev,met,d,two,response["section_check"]),
        metrology={k:met[k] for k in ("feature_recheck","arm_dimensions","parts_with_solids","overall_width_mm",
                                      "overall_height_mm","fixed_platform_y_mm","hanger_centers_mm","portal_beam_centers_mm")},
        driver=two["driver"],part=two["part"],plate_wall_changes_mm=[s["wall_actual_mm"] for s in two["stages"]],
        assembly_volumes_mm3=[s["top_volume_mm3"] for s in two["stages"]],hash_unchanged=two["saved_cad_hashes_unchanged"],
        static_projection={k:projection[k] for k in ("status","lower_mm","upper_mm","limit_mm","body_count",
                                                  "full_3d_verified","critical_envelope")},
        portal_gaps_mm=geometry["gaps_mm"],hanger_lateral_gap_mm=lateral,gauge_mm=geometry["gauge_mm"],
        interference=dict(report=source(root/"interference_diff.json"),**delta_summary(delta)))
    if d.get("portal7_offset_mm"):
        result["linkage"] = linkage(ev,edit,raw,record,mass)
        checks=[item for row in post["steps"].values() for item in row["offset_check"]]
        require(len(checks)==44 and all(len(row["offset_check"])==4 for row in post["steps"].values()),
                "Missing rigid kinematics")
        result["linkage"]["compatibility"]=dict(checked=len(checks),
            translation_error_mm=max(r["max_translation_error_mm"] for r in checks),
            rotation_error_rad=max(r["max_rotation_error_rad"] for r in checks),
            supports=post["steps"]["LC6"]["offset_check"],method="CERIG,ALL with zero MASS21 DOF carriers")
    record["binding_sha256"] = space.record_digest(record)
    result["binding"] = record
    return result,post["mass"]

def linkage(ev, edit, raw, record, mass):
    path = ev/"portal7"
    before,after,saved=[read(path/(name+".json")) for name in ("before","after","saved")]
    verified = read(path/"verified.json")
    spec = verified["plan"]
    motion = raw["meta"]["p16_roof"]["section_motion"]
    transfer = raw["meta"]["portal7"]
    offsets = record["portal7_offset_mm"]
    require(verify_motion(before,after,spec)==verified["check"] and verify_motion(before,saved,spec)==verified["saved"]
            and all(transfer[k]==v for k,v in spec.items() if k!="increment_kg_each")
            and math.isclose(transfer["increment_kg_each"],spec["increment_kg_each"],rel_tol=1.e-13)
            and len(verified["end_bearings"])==8
            and math.isclose(4*spec["increment_kg_each"],
                             mass["accounting"]["by_section"]["R26"]["mass_kg"],rel_tol=1.e-7),
            "Wrong linkage or material increment")
    control_dir = ev/("edit_"+edit)
    unlinked = read(control_dir/"control.json")
    restored = read(control_dir/"linked.json")
    verify_motion(unlinked,saved,spec)
    verify_motion(unlinked,restored,spec)
    pre = replay_diff(path/"unshifted_diff.json",DEFAULT_BASELINE,path/"before_interference.json")
    delta = replay_diff(path/"offset_diff.json",path/"before_interference.json",ev/"cad_audit.json")
    require(transfer["support_delta_y_mm"]==-offsets and digest(path/"offset_diff.json")==record["offset_diff_sha256"]
            and all(min(math.dist(a,b) for b in transfer["native_centers_mm"])<.01
                    for a in transfer["increment_centers_mm"]),
            "Support datum or centroid mismatch")
    return dict(verified=verified,model=transfer,section_motion=motion,
                extra_metal_kg=4*spec["increment_kg_each"],
                feature_chain={s:source(path/(s+".json")) for s in ("before","after","saved","verified")},
                control={s:source(control_dir/(s+".json")) for s in ("control","linked")},
                before=dict(report=source(path/"unshifted_diff.json"),**delta_summary(pre)),
                offset_diff=dict(report=source(path/"offset_diff.json"),**delta_summary(delta)))


def improvement(current):
    """Paired, same-bridge displacement comparison. Do not compare unrelated LC IDs or meshes."""
    baseline = RUNS.parent/PREVIOUS.name/"n47_guard_pcg"
    prior = read(baseline/"design.json")
    d = current["design"]
    old = read(baseline/"summary.json")
    reg_old = reg.verify_registration(baseline)
    require(reg_old["status"]=="ARCHIVED" and prior["bridge"]==d["bridge"]
            and [prior["n1"],prior["n2"]]==[d["n1"],d["n2"]]==[4,7]
            and all(prior.get(k)==d.get(k) for k in ("arm_delta_mm","material","material_profile","fixed_span"))
            and prior["chord_mm"]==[70,70,5] and old["step_map"]==current["response"]["step_map"]
            and old["ansys_errors"]==old["ansys_warnings"]==0,"Not comparable to 2B N47b")
    config = read(baseline/"analysis.json")
    require({k:v for k,v in current["analysis"].items() if k!="p18_contact_sha256"}==config,
            "Different run settings")
    new = current["response"]
    result = {}
    for metric in ("global_down_mm","global_usum_mm","beam_tip_down_mm","beam_usum_mm"):
        a = old["combined_response"][metric]
        b = new["combined_response"][metric]
        result[metric] = dict(before=a,after=b,change_mm=b["value"]-a["value"],
                              reduction_percent=100.*(1.-b["value"]/a["value"]))
    return dict(reference={p:source(baseline/p) for p in ("design.json","summary.json","analysis.json","registration.json")},
                current_run=current["run"],metrics=result,reference_clearance=old["clearance"]["minimum"],
                current_clearance=new["minimum_clearance"],
                reference_fea_kg=old["mass"]["fea_kg"],current_fea_kg=current["mass"]["accounting"]["fea_kg"],
                reference_lc5=old["static_stiffness"],current_lc5=new["static_stiffness"],
                scope="Same bridge and load sequence. Includes section, bearing geometry and self-weight changes.")


def g13_rejection():
    """Preserve the originally requested bridge and its failing upper bound."""
    root=ROOT/"G13a"
    ev=root/"placement_evidence"
    d=design_for("G13_4200")
    a=read(ev/"level1.json")
    p=read(ev/"adaptive_metrology.json")["static_projection"]
    require((root/"design.json").read_bytes()==design_bytes(d) and a["identity"]["identity_match"]
            and a["datum"]["issues"]==["STATIC_POINT_BELOW_LIMIT"] and p["upper_mm"]<p["limit_mm"]
            and digest(root/TOP)==p["assembly_sha256"] and digest(ev/"projection.json")==p["proof_sha256"]
            and not space.mapping_review(d)["cad_verified_domain"],"Wrong rejected negative-arm case")
    diff=replay_diff(root/"interference_diff.json",DEFAULT_BASELINE,audit_path(root))
    return dict(design=d,level1=source(ev/"level1.json"),projection=source(ev/"projection.json"),
                native_identity=a["identity"],issues=a["datum"]["issues"],pid=a["solidworks_pid"],
                static_projection={k:p[k] for k in ("limit_mm","lower_mm","upper_mm","closest_observation","status")},
                interference=dict(report=source(root/"interference_diff.json"),**delta_summary(diff)),
                level2=False,cad_verified=False,solved=False,engineering_release=False)


def post_rejection():
    folder=ROOT/"H100b"/"placement_evidence"/"post_probe_a"
    trials={}
    for stage in ("before","forward","reverse"):
        path=folder/(stage+".json")
        data=read(path)
        rows=data["readings"]
        require(len(rows)==8 and all(not a["red"] and not a["yellow"] and a["rebuilt"]
                                     for a in data["audits"].values()),"End post rebuild failure")
        trials[stage]=dict(file=source(path),length_mm=rows[0]["length_mm"],
                           minimum_seat_mm=min(min(r["margins_mm"]) for r in rows),measurements=rows)
    require(trials["before"]["minimum_seat_mm"]<0 and trials["forward"]["minimum_seat_mm"]>0
            and read(folder/"unchanged.json")==cad_files(ROOT/"H100b"),"P2 forward adjustment not reproduced")
    delta=replay_diff(ROOT/"H100b/interference_diff.json",DEFAULT_BASELINE,folder/"interference.json")
    return dict(trials=trials,files_unchanged=source(folder/"unchanged.json"),cad_verified=False,engineering_release=False,
                interference=dict(report=source(ROOT/"H100b/interference_diff.json"),**delta_summary(delta)))


def concept_account(result,fea,tag):
    """A fixed take-off with no connection proof cannot upgrade a completed concept."""
    d=result["design"]
    root=ROOT/tag
    folder=root/"placement_evidence"/"concept"
    proof=read(folder/"concept.json")
    data=frame((folder/"concept_extrema.tsv").read_text("utf16").splitlines())
    require(proof["concept_only"] and not proof["cad_verified"] and not proof["engineering_release"]
            and proof["design_sha256"]==design_hash(d) and (root/"design.json").read_bytes()==design_bytes(d)
            and proof["files"]==cad_files(root) and proof["assembly_sha256"]==digest(root/TOP)
            and proof["frame"]==data and abs(data["gauge_mm"]-d["bridge"]["rail_gauge_mm"])<.01
            and proof["added_instances"]==42 and math.isclose(3*proof["pitch_mm"],d["custom_outer_flat_mm"])
            and all(abs(abs(z)-5120.)<.01 for z in data["groups"]["truss_35"][2]),
            "Incorrect G04 quantity take-off")
    mass=check_mass(root,d,fea)
    delta=replay_diff(root/"interference_diff.json",DEFAULT_BASELINE,folder/"interference.json")
    pair=replay_diff(folder/"unextended_diff.json",DEFAULT_BASELINE,folder/"unextended.json")
    result.update(mass=mass,cad_verified=False,concept_only=True,engineering_release=False,
        take_off=dict(copy=str(root),scope=proof["scope"],proof=source(folder/"concept.json"),
                      changed=source(folder/"change_plan.json"),measurement=source(folder/"concept_extrema.tsv"),
                      features=proof["features"],gauge_mm=data["gauge_mm"],deck_z_mm=data["groups"]["truss_35"][2],
                      new_instances=proof["added_instances"],pitch_mm=proof["pitch_mm"],
                      interference=dict(report=source(root/"interference_diff.json"),**delta_summary(delta)),
                      unextended=dict(report=source(folder/"unextended_diff.json"),**delta_summary(pair))))
    return result


def compare_linear_offsets(current):
    """Compare failed MPC diagnostic with its linear CE replacement, never accept the warning."""
    import csv
    path=RUNS/"h100_c"
    reg0=read(path/"registration.json")
    raw=(path/"case.err").read_text("ascii",errors="replace")
    end=RUNS/current["run"]
    require(reg0["status"]=="AUDIT_FAILED" and reg0["ansys_warnings"]==1 and not reg0["ansys_errors"]
            and not reg0["archive_receipt"] and "MPC184" in raw and "NLGEOM" in raw
            and all(digest(path/name)==digest(end/name) for name in ("analysis.json","design.json",reg.TSV,"cad_mass.json"))
            and digest(path/"case.mac")==reg0["macro_sha256"]
            and "ET,4,MPC184" in (path/"case.mac").read_text("ascii"),"Not the original linear diagnostic")
    current_mac=(end/"case.mac").read_text("ascii")
    require(all(f"CERIG,PI{i},PJ{i},ALL" in current_mac for i in range(1,5))
            and "R,27,0,0,0,0,0,0" in current_mac, "Incomplete small-rotation equations")
    with (path/"metrics.csv").open(encoding="ascii") as stream:
        before={r["metric"].strip():float(r["value"]) for r in csv.DictReader(stream)}
    now=read(end/"apdl_audit.json")["metrics"]
    fields=["mass_tot_kg"]+[key.lower()+"_"+field for key in current["response"]["step_map"]
                           for field in ("global_uymin_mm","global_usum_mm","smain_mpa","rfy_n","rfz_n")]
    differences={k:abs(now[k]-before[k]) for k in fields}
    return dict(sources={k:source(path/k) for k in ("registration.json","case.mac","case.err","metrics.csv","case.rst")},
                failures=dict(warning="MPC184 linearized under NLGEOM,OFF",errors=0,warnings=1),
                controls=fields,max_by_unit={suffix:max(v for k,v in differences.items() if k.endswith("_"+suffix))
                                           for suffix in ("kg","mm","mpa","n")},
                scope="Sensitivity comparison only. Warning case not eligible for domain promotion or archival.",
                admitted=False,engineering_release=False)


def material_transfer(d,raw,mac,post):
    """Compare section and material cards to the actual macro and independently read shell sections."""
    from mass_accounts import native_cards
    cards=native_cards(d)
    limits=material_limits(d.get("material_profile"))
    commands=mac.read_text("ascii").splitlines()
    variables={s.split(" = ")[0]:s.split(" = ")[1] for s in commands if " = " in s and not s.startswith(" ")}
    parameters=raw["params"]
    proof={}
    for code,group,prefix in ((1,"truss","TRUSS"),(2,"guard","GUARD"),(3,"plate","DK")):
        card=cards[group]
        expected=[card["elasticModulusMpa"],card["poissonRatio"],card["densityKgPerM3"]*1.e-12]
        names=[prefix+"_"+suffix for suffix in (("EX" if code==3 else "E"),"NU","RHO")]
        for label,var in zip(("EX","PRXY","DENS"),names):
            require(commands.count(f"MP,{label},{code},{var}")==1,"Unexpected explicit material association")
        if code==3 and not d.get("material_profile"):
            require(parameters["plate_mat_ratio"]==1. and float(variables["PLATE_MAT_RATIO"])==1.
                    and "DK_RHO = 7.85E-9*PLATE_MAT_RATIO" in commands,"Unexpected implicit plate density")
            start=commands.index("*IF,PLATE_MAT_RATIO,LT,0.50,THEN",commands.index("DK_IS_AL = 0"))
            defaults=commands[commands.index("*ELSE",start)+1:commands.index("*ENDIF",start)]
            fields={s.strip().split(" = ")[0]:s.split(" = ")[1] for s in defaults if " = " in s}
            actual=[float(fields["DK_EX"]),float(fields["DK_NU"]),7.85e-9]
        else:
            actual=[float(variables[s]) for s in names]
        require(all(math.isclose(v,w,rel_tol=1.e-8) for v,w in zip(expected,actual,strict=True)),
                "Mechanical inputs differ from the intended material")
        proof[group]=dict(material_id=code,code=card["code"],E_MPa=actual[0],nu=actual[1],density_t_mm3=actual[2])
    require(math.isclose(parameters["portal_rho"],cards["portal"]["densityKgPerM3"]*1.e-12),
            "External portal material mismatch")
    mid,step,kick=d.get("material_profile",{}).get("plate_mm",[4.,4.,4.])
    platform=d.get("material_profile",{}).get("p16_mm",step)
    measured={str(n):post["mass"]["by_section"][str(n)]["thickness_mm"] for n in range(31,36)}
    require(all(math.isclose(v,w,abs_tol=1.e-6) for v,w in zip(measured.values(),(mid,step,step,platform,step)))
            and parameters["t_plate_kick"]==kick, "Shell thickness mismatch")
    return dict(suspended_zones=proof,external_portal_code=cards["portal"]["code"],
                external_portal_in_fe_mesh=False,shell_thickness_mm=measured,kick_equivalent_mm=kick,
                limits=limits)


def validate_domain(results):
    """Read-only check of paired re-analyses and the independent negative-arm point."""
    raw=CONTRACT.read_bytes()
    data=json.loads(raw)
    accepted=data["cad_verified_domain"]["verified"]
    prior=[r for r in accepted if not r["copy"].startswith(STUDY+"/")]
    require(len(prior)==11 and prior==accepted[:11], "Prior domain was modified")
    new=[r["binding"] for r in results if not r.get("concept_only")]
    require(len(new)==len({row["copy"] for row in new}),"Duplicate witness name")
    for rec in new:
        require(rec["binding_sha256"]==space.record_digest(rec) and rec["identity_verified"]
                and not rec["engineering_release"] and rec["copy"].startswith(STUDY+"/")
                and rec["run"].startswith(STUDY+"/"),"Not a sealed domain witness")
    require(accepted==prior+new and len(new)==len(INITIAL_CASES)+1
            and all(space.previous_analysis(r) is not None for r in new[:-1])
            and "initial_analysis" not in new[-1] and new[-1]["copy"]==STUDY+"/BI_AminusS0C"
            and new[-1]["parameters"]==[4,5,0.,-150.,70.,70.,5.,5.,5.],
            "Incomplete or altered 2C binding set")
    for result in results:
        d=result["design"]
        record=space.cad_record(d["n1"],d["n2"],d.get("fixed_span",{}).get("inner_delta_mm",0.),
            d.get("arm_delta_mm",0.),(*d["chord_mm"],d["web_mm"],d["col70_mm"]),
            d.get("material_profile"),d.get("topology_tag",space.DEFAULT_TAG),d.get("portal7_offset_mm",0.))
        require(record==result.get("binding") and space.mapping_review(d)["cad_verified_domain"]==
                (not result["concept_only"]), "Witness lookup mismatch")
    return dict(contract_sha256=digest(CONTRACT),prior=len(prior),added=len(new),
                total=len(accepted),scope=data["cad_verified_domain"]["scope"],
                copies=[r["copy"] for r in new])



def inspect_attachments(path):
    """Independently recover I/J incidence and quantify unsupported MASS21 rows."""
    from ansys.mapdl import reader
    from fea_post_audit import _mesh,mass_attachments
    rst=reader.read_binary(str(path/"case.rst"))
    try:
        return mass_attachments(_mesh(rst))
    finally:
        del rst


def unsupported_mass_diagnosis(accepted):
    """The independent control exposes the unrestrained nodes in the failed PCG model."""
    c,d,end=[RUNS/name for name in ("n47h100_c","n47h100_d",accepted["run"])]
    error=(c/"case.err").read_text("ascii")
    direct=read(d/"apdl_audit.json")
    require("UY at node 1051" in error and "1.772688191E+15" in error
            and read(c/"registration.json")["status"]==read(d/"registration.json")["status"]=="AUDIT_FAILED"
            and not direct["ansys_warnings"] and not direct["ansys_errors"] and not direct["ok"]
            and direct["p16_error"].startswith("RFY balance failed"),"Unexpected 4x7 diagnostics")
    common=("design.json",reg.TSV,"stair_saved.tsv","cad_mass.json")
    require(all(digest(c/f)==digest(d/f)==digest(end/f) for f in common),"Changed 4x7 geometry")
    before=(c/"case.mac").read_text("ascii")
    after=(end/"case.mac").read_text("ascii")
    control=(d/"case.mac").read_text("ascii")
    require(before.replace("NSLE,S\nCM,ND_BEAM_ALL,NODE","NSLE,S,POS,1\nNSLE,A,POS,2\nCM,ND_BEAM_ALL,NODE")==after
            and before!=after and digest(c/"analysis.json")==digest(end/"analysis.json")
            and before.split("/SOLU")[0]==control.split("/SOLU")[0],"Unexpected changes to 4x7 commands")
    failed=inspect_attachments(d)
    success=inspect_attachments(end)
    require(failed["24"]["off_beam"]==list(range(1043,1052)) and failed["25"]["off_beam"]==list(range(1026,1035))
            and all(failed[k]["count"]==36 and success[k]["count"]==27 for k in ("24","25"))
            and all(not row["off_beam"] and not row["duplicates"] for row in success.values()),
            "Unexpected end-mass support data")
    lost=sum(13.015*len(failed[r]["off_beam"])/failed[r]["count"] for r in ("24","25"))
    m=direct["metrics"]
    actual=sum(m[f"lc2_rfy{i}_n"] for i in range(1,5))-m["mass_tot_kg"]*9.80665-20000.
    require(abs(actual+lost*9.80665)<.002 and abs(accepted["mass"]["accounting"]["fea_kg"]-m["mass_tot_kg"])<.001,
            "R24 and R25 do not explain the missing weight")
    return dict(pcg_failure=source(c/"case.err"),direct_control=source(d/"apdl_audit.json"),
                direct_rst=source(d/"case.rst"),macros={f.name:source(f/"case.mac") for f in (c,d,end)},
                solver_diagnostic="PCG UY 1.772688191E+15 at node 1051",direct_balance_failure=direct["p16_error"],
                before=failed,after=success,unsupported_kg=lost,missing_gravity_n=lost*9.80665,
                lc2_observed_balance_error_n=actual,command_change=["NSLE,S,POS,1","NSLE,A,POS,2"],
                same_total_mass=True,new_run=accepted["run"],engineering_release=False)


def rejection_log(name,token):
    path=ROOT/"_logs"/(name+".log")
    require(token in path.read_text("utf16"),"Unexpected failure mode in "+name)
    return dict(log=source(path),observed=token)


def diagnostic_scan(tag,attempt="diag1"):
    root=ROOT/tag
    folder=root/"placement_evidence"/("scan_"+attempt)
    status=read(folder/"status.json")
    require(not status["cad_verified"] and status["read_only"] and status["diagnostic_only"]
            and status["cad_files_sha256"]==cad_files(root) and not status["engineering_release"],
            "Unexpected change in diagnostic state")
    delta=replay_diff(root/"interference_diff.json",DEFAULT_BASELINE,folder/"interference.json")
    return dict(status=source(folder/"status.json"),pid=status["pid"],rebuilt=status["rebuild"],
                features=status["feature_audit"],scope="Read-only saved state. Failed generation, not a design point.",
                interference=dict(report=source(root/"interference_diff.json"),**delta_summary(delta)),
                cad_verified=False,engineering_release=False)


# Preserve publication order. The fourth column is the independent edit session.
INITIAL_CASES = (
    ("Aminus","aminus_b","AminusB","one"),
    ("H85","h85_b","H85a","two"),
    ("H100","h100_d","H100c","one"),
    ("Q460CH85","q460ch85_a","Q460CH85a","one"),
    ("N47H100","n47h100_e","N47H100c","one"),
    ("AlH85","alh85_a","AlH85a","one"),
)
# The previously completed flat remains immutable.
CASES = tuple((name,run.rsplit("_",1)[0]+"_axes",tag,edit) for name,run,tag,edit in INITIAL_CASES) + (
    ("AminusS0","aminus_s0","BI_AminusS0C","one"),
    ("G04_4200","g04_flat1150",None,None),
)
CONTROL = ("N47S0","n47s0_axes","N47S0a","one")
TAKEOFF = "G04massB"
CARD_COPIES = ("AminusB","BI_AminusS0C","H85a","H100c","N47H100c","N47S0a","LegacyBCa","LegacyDa",TAKEOFF)
FAILED_SAVED = ("H100a","N47H100a","N47H100b","Q460H85a")


def paired_binding(initial, current):
    """Retain the old seal and every historical SHA. Only the analysis may change."""
    previous=initial["binding"]
    ref=current["binding"].copy()
    require("initial_analysis" not in ref and ref["binding_sha256"]==space.record_digest(ref)
            and initial["design"]==current["design"] and initial["analysis"]==current["analysis"]
            and all(initial["sw"][k]==v for k,v in current["sw"].items() if k!="section_witness")
            and previous["parameters"]==ref["parameters"]
            and previous["mass_sha256"]==ref["mass_sha256"],"Changed native data between solvers")
    ref["initial_analysis"]={k:previous[k] for k in space.ANALYSIS_KEYS}
    ref["binding_sha256"]=space.record_digest(ref)
    require(space.previous_analysis(ref)==previous,"Lost original evidence seal")
    return ref


def sensitivity(initial, current):
    """Measure the effect of the web correction with the same physical attachments."""
    def web(r):
        return r["response"]["section_check"]
    a,b=web(initial),web(current)
    require(a["attachments"]==b["attachments"] and not a["projected_walls_verified"]
            and b["projected_walls_verified"] and initial["material"]==current["material"],
            "Confounded web comparison")
    old,new=[r["mass"]["accounting"] for r in (initial,current)]
    delta=new["fea_kg"]-old["fea_kg"]
    require(abs(delta+a["web_mass_bias_kg"])<1.e-6 and old["cad_total_kg"]==new["cad_total_kg"]
            and old["by_section"].keys()==new["by_section"].keys()
            and all(old["by_section"][k]==new["by_section"][k] for k in old["by_section"]
                    if k not in ("21","22")), "Unexpected non-web mass change")
    def metrics(r):
        return r["response"]["combined_response"]
    displacement={key:metrics(current)[key]["value"]-metrics(initial)[key]["value"]
                  for key in ("global_down_mm","global_usum_mm")}
    return dict(initial=initial["run"],current=current["run"],delta_fea_kg=delta,
                delta_response_mm=displacement,
                delta_clearance_mm=current["response"]["minimum_clearance"]["clearance_mm"]
                -initial["response"]["minimum_clearance"]["clearance_mm"],
                same_native_files=True,same_load_and_settings=True,same_attachment_counts=True,
                scope="Projected web walls and more digits. Selector also restricted to beam I/J where needed.")


def run_evidence(records=CASES):
    from wave2c_native import saved_trial
    results = {}
    for case, run, tag, edit in records:
        item, fe = verify_solve(case,run,tag,edit)
        if tag:
            original = saved_trial(ROOT/tag,item["design"])
            require(original["cad_total_kg"]==item["mass"]["accounting"]["cad_total_kg"]
                    and original["interference_diff_sha256"]==item["binding"]["diff_sha256"],
                    "Native entry and research replay disagree")
        else:
            concept_account(item,fe,TAKEOFF)
        results[case] = item
        print("RST and mass verified",run,flush=True)
    return results


def repeat_control(control, comparison):
    """Bind the independent 4x7 S0 control to the exact 2B S0 CAD and frozen static result."""
    from legacy_mass_evidence import compare_bounds
    from wave2_geometry import archived_text
    from wave2_cases import archived_files
    from fea_post_audit import audit_rst
    base=RUNS.parent/PREVIOUS.name/"n47_guard_pcg"
    old=PREVIOUS/"N47b"/"placement_evidence"
    fresh=ROOT/control["sw"]["tag"]/"placement_evidence"
    folder=RUNS/control["run"]
    settings=read(base/"analysis.json")
    d=control["design"]
    registration=reg.verify_registration(base)
    files=archived_files(base,registration)
    bounds=compare_bounds(old/reg.TSV,fresh/reg.TSV)
    raw=read(base/"apdl_audit.json")
    require(registration["design_sha256"]==control["design_sha256"]==digest(base/"design.json")
            and registration["cad_extremes_sha256"]==digest(old/reg.TSV)
            and control["binding"]["extremes_sha256"]==digest(fresh/reg.TSV)
            and bounds["body_count"]==746 and bounds["maximum_bound_difference_mm"]<.001
            and comparison["counts"]==dict(added=0,removed=0,changed=0,retained=172)
            and archived_text((folder/"case.mac").read_text("ascii"))==(base/"case.mac").read_text("ascii")
            and settings=={k:v for k,v in control["analysis"].items() if k!="p18_contact_sha256"},
            "4x7 repeat does not match the 2B assembly or command history")
    post=audit_rst(base/"case.rst",raw["meta"],raw["metrics"],reg._params(d,settings,base),
                   bridge=dict(d["bridge"],outline=d.get("outline")))
    require(post["ok"] and json.loads(reg._encode(post))==raw["fea_post_audit"],"Historical 4x7 RST changed")
    mass=reconcile(read(folder/"cad_mass.json"),post["mass"])
    return dict(comparison=comparison["report"],old=source(old/reg.TSV),new=source(fresh/reg.TSV),
                bounds=bounds,archive=files,registration=source(base/"registration.json"),
                mass_source=source(folder/"cad_mass.json"),historical_accounting=mass,
                macro_equal_after_legacy_conversion=True,registration_unchanged=True,
                same_design=True,same_settings_except_p18_evidence=True,
                scope="2B mass supplement only. Historical results are excluded from 2C archive totals.")


def arm_comparison(cases):
    """Hold the 4x5 bridge, solver and chord fixed. Change only the web wall."""
    s0, thick = cases["AminusS0"], cases["Aminus"]
    a,b = s0["design"],thick["design"]
    require(dict(a,web_mm=6.)==b and a["web_mm"]==5. and a["arm_delta_mm"]==-150.
            and s0["analysis"]==thick["analysis"] and s0["material"]==thick["material"]
            and s0["response"]["step_map"]==thick["response"]["step_map"]
            and not s0["section"]["search_blockers"] and s0["section"]["screen_passed"]
            and thick["section"]["search_blockers"]==["CHORD_THINNER_THAN_WEB"],
            "Negative-arm comparison changed")
    def delta(key):
        return (thick["response"]["combined_response"][key]["value"]-
                s0["response"]["combined_response"][key]["value"])
    return dict(reference_run=s0["run"],current_run=thick["run"],web_mm=[5.,6.],
                delta_global_down_mm=delta("global_down_mm"),delta_global_usum_mm=delta("global_usum_mm"),
                delta_suspended_kg=thick["mass"]["accounting"]["suspended_net_kg"]-
                                   s0["mass"]["accounting"]["suspended_net_kg"],
                delta_fea_kg=thick["mass"]["accounting"]["fea_kg"]-s0["mass"]["accounting"]["fea_kg"],
                direct_weld_review=thick["section"]["search_blockers"],engineering_release=False)


def negative_arm_entry(record):
    """Recreate the normal bridge request and bind the separate SW processes to its files."""
    from bridge_design import solve
    from wave2_native import PROTECTED
    from adaptive_layout import cad_blockers
    d,sw=record["design"],record["sw"]
    tag=sw["tag"]
    trial=RUNS/tag
    req=dict(bridge=d["bridge"],options=dict(n1=4,n2=5,spec="S0",arm_delta_mm=-150.))
    result=solve(req)
    require(tag=="BI_AminusS0C" and d==result["selected"]["design"]==design_for("AminusS0")
            and result["selected"]["spec"]=="S0" and result["selected"]["design_sha256"]==record["design_sha256"]
            and result["mapping"]["cad_parameter_witness"]==record["binding"]["copy"]
            and not result["engineering_release"] and not cad_blockers(d)
            and (trial/"design.json").read_bytes()==(ROOT/tag/"design.json").read_bytes()==design_bytes(d),
            "Main-entry negative-arm witness changed")
    logs={}
    for stage,pid,path,encoding in (
            ("build",sw["level1_pid"],trial/"cad_build.log","utf8"),
            ("edit",sw["level2_pid"],ROOT/"_logs"/(tag+"_edit1.log"),"utf16")):
        lines=path.read_text(encoding).splitlines()
        require(pid not in PROTECTED and lines[0]=="START_PRIVATE "+str(pid)
                and f"PRIVATE {pid} 26.0.0" in lines and f"EXIT_REQUESTED {pid}" in lines,
                "Missing private process log")
        logs[stage]=dict(pid=pid,**source(path))
    require(sw["level1_pid"]!=sw["level2_pid"],"Missing independent Level 2 session")
    return dict(options=req["options"],request_sha256=result["request_sha256"],files=logs,
                frozen=source(trial/"design.json"),selected=result["selected"]["spec"],
                design_sha256=record["design_sha256"],mapping=result["mapping"]["cad_parameter_witness"],
                route=["bridge_design.solve","variant_native.generate_native(native_trial=True)",
                       "adaptive_cad.py --native-trial","wave2c_native.run"],
                engineering_release=False)


def paired_improvement(control, current):
    """Same corrected HREC implementation, bridge, material, wind and eleven static steps."""
    a,b=control["design"],current["design"]
    same=lambda row:{k:v for k,v in row.items() if k not in ("chord_mm","portal7_offset_mm")}
    settings=lambda row:{k:v for k,v in row["analysis"].items() if k!="p18_contact_sha256"}
    require(same(a)==same(b) and settings(control)==settings(current) and a["chord_mm"]==[70.,70.,5.]
            and b["chord_mm"]==[80.,100.,6.] and b["portal7_offset_mm"]==20.
            and a["n1"]==4 and a["n2"]==7 and a["bridge"]["rail_gauge_mm"]==4200.
            and control["material"]==current["material"]
            and all(r["response"]["section_check"]["projected_walls_verified"]
                    and r["response"]["p16_support_verified"] and r["binding"]["p18_side_contact"]["contact_count"]==7
                    for r in (control,current)),"Invalid paired control or loading")
    old,new=control["response"],current["response"]
    require(old["step_map"]==new["step_map"],"Mismatched steps")
    result={}
    for key in ("global_down_mm","global_usum_mm","beam_tip_down_mm","beam_usum_mm"):
        before=old["combined_response"][key]
        after=new["combined_response"][key]
        result[key]=dict(before=before,after=after,change_mm=after["value"]-before["value"],
                         reduction_percent=100.*(1.-after["value"]/before["value"]))
    before,after=control["mass"]["accounting"],current["mass"]["accounting"]
    return dict(reference_run=control["run"],current_run=current["run"],metrics=result,
                reference_clearance=old["minimum_clearance"],current_clearance=new["minimum_clearance"],
                reference_fea_kg=before["fea_kg"],current_fea_kg=after["fea_kg"],
                delta_suspended_kg=after["suspended_net_kg"]-before["suspended_net_kg"],
                reference_lc5=old["static_stiffness"],current_lc5=new["static_stiffness"],
                scope="Same corrected web and solver basis. Includes section, linked portal, tower geometry and weight.")


def catalogue():
    from section_library import catalog_manifest
    table=audit_catalog()
    named,supported=catalog_manifest(table)
    require(named==space.SEARCH["catalogue"] and supported==space.APDL["catalogue"],
            "Offline macros or named sections changed")
    table.update(supported_count=len(supported["ids"]),screen_and_geometry_count=len(supported["also_screened"]),
                 macro_table_sha256=supported["macro_table_sha256"],
                 blocked=dict(Counter(v["reason"] for v in table["rows"].values() if not v["apdl_supported"])),
                 custom_example=section_screen((80,96,6,5,5),offset_mm=16.))
    return table


def check_blindzone():
    from blindzone import reconcile_hits
    path=DOCS/"wave2_2b_sw_blindzone.json"
    from wave2_evidence import corrected_replay, LOGS
    study=read(path)["replay_212"]
    require(corrected_replay(LOGS/"replay2b_3.json")==study,"Revised labels changed sealed 2B input data")
    rows=study["blindzone_rows"]
    result=reconcile_hits(rows)
    closure=study["closure"]
    independent=closure["independent"]
    hit=result["reconciliation"]
    selected={row["name"]:row["attempts"][row["first"]]["candidate"] for row in rows
              if row["name"] in hit["additional_joint_cases"]}
    require(len(rows)==111 and all(closure[k]==v for k,v in result.items())
            and independent["union"]==independent["flat_at_100"]==hit["independent_union"]==47
            and sum(bool(r["flat_only"]["hit"]) for r in rows)==47
            and hit["first_hit_total"]==51 and hit["flat_at_100_first"]==42 and not hit["flat_walkway_first"]
            and set(selected)=={"B07","B19","B31","B43"}
            and all(v["arm_delta_mm"]==-290. and v["custom_outer_flat_mm"]!=0. for v in selected.values()),
            "First-hit and independent-set accounting differs")
    return dict(**result,independent=independent,joint_cases=selected,source=source(path),
                original_2b_contract_sha256=study["contract_sha256"])


def all_comparisons(write=False):
    a=historical_diffs(write)
    def cad(tag):
        return audit_path((PREVIOUS if tag=="N47b" else ROOT)/tag)
    for left,right in (("N47b","N47S0a"),("N47S0a","N47H100c"),("H85a","H100c"),("H85a","Q460CH85a"),("Q460CH85a","AlH85a"),
                       ("N47b","N47H100c"),("H100b","H100c"),("BI_AminusS0C","AminusB")):
        first=(ROOT/left/"placement_evidence/post_probe_a/interference.json" if left=="H100b" else cad(left))
        key=left+"_to_"+right
        a[key]=comparison(key,first,cad(right),write=write)
    folder=ROOT/TAKEOFF/"placement_evidence/concept"
    first=ROOT/"G04massA/placement_evidence/concept/unextended.json"
    require(digest(first)==digest(folder/"unextended.json"),"Mass-only intermediate differs")
    replay_diff(ROOT/"G04massA/interference_diff.json",DEFAULT_BASELINE,first)
    name="G04_unextended_to_flat1150"
    a[name]=comparison(name,folder/"unextended.json",folder/"interference.json",write=write)
    a[name]["scope"]="Raw instance names after SW reinsertion. Use the insertion trace for physical differences."
    occurrences=takeoff_occurrences(folder)
    for key,baseline in ((name+"_tracked",folder/"unextended.json"), ("S0_to_G04_tracked",DEFAULT_BASELINE)):
        a[key]=comparison(key,baseline,folder/"interference.json",write=write,occurrences=occurrences)
        a[key]["mapping_sources"]=[source(folder/f) for f in ("top_before.tsv","t1_before.tsv","change_plan.json",
                                                            "insert_top_out.tsv","insert_truss_out.tsv")]
    return a


def historical_accounts():
    from legacy_mass_evidence import historical_ledgers
    results={}
    for series,tag in (("1B","LegacyBCa"),("1C","LegacyBCa"),("1D","LegacyDa")):
        rec=historical_ledgers(series,tag)
        root=ROOT/tag
        delta=replay_diff(root/"interference_diff.json",DEFAULT_BASELINE,root/"placement_evidence/interference.json")
        rec["interference"]=dict(report=source(root/"interference_diff.json"),**delta_summary(delta))
        rec["mass_instances"]=source(root/"placement_evidence/mass_one/cad_mass.json")
        results[series]=rec
        print("Historical mass verified",series,len(rec["cases"]),flush=True)
    require(sum(len(q["cases"]) for q in results.values())==11,"Historical ledger incomplete")
    return results


def card_confirmations():
    from material_confirmation import verify as verify_cards
    results={}
    for tag in CARD_COPIES:
        copy="Cards"+tag
        result=verify_cards(tag,copy)
        log=ROOT/"_logs"/(copy+".log")
        lines=log.read_text("utf16").splitlines()
        pid=int(lines[0].split()[-1])
        require(lines[0]=="START_PRIVATE "+str(pid) and "EXIT_REQUESTED "+str(pid) in lines
                and result["verification"]["absolute_difference_kg"]<1.e-6
                and result["verification"]["net_difference_kg"]<1.e-6,
                "Card confirmation or private session incomplete")
        result.update(pid=pid,log=source(log))
        results[tag]=result
    return results


def takeoff_occurrences(folder):
    """Replay the recorded delete/insert sequence on the new quantity copy only.

    The first insertion of an old P1-truss component is its relocated original.
    Later repetitions of that template are new members with no predecessor.
    """
    plan=read(folder/"change_plan.json")
    def mapping(level, source_file):
        def rows(name):
            raw=(folder/(name+".tsv")).read_text("utf16").splitlines()
            require(raw[-1].startswith("COMPLETE"),"Interrupted placement trace")
            return [v.split("\t") for v in raw]
        previous={r[1]:Path(r[2]) for r in rows(source_file) if r[0]=="ROOT"}
        inserted=[r for r in rows("insert_"+level+"_out") if r[0]=="INSERTED"]
        require(len(inserted)==len(plan[level]),"Insertion count mismatch")
        labels={}
        used=set()
        for k,(actual,operation) in enumerate(zip(inserted,plan[level],strict=True)):
            _,sequence,name,path=actual
            original=operation["source_name"]
            require(int(sequence)==k and Path(path)==Path(operation["path"]) and name not in labels
                    and original in previous,"Incorrect insertion reference")
            if original in used:
                require(level=="truss","Unexpected duplicate assembly")
                labels[name]="new-flat-"+name
            else:
                require(previous[original]==Path(path),"Different part at nominal station")
                labels[name]=original
                used.add(original)
        require(used==previous.keys() and len(set(labels.values()))==len(labels),"Incomplete placement map")
        return labels
    top=mapping("top","top_before")
    t1=mapping("truss","t1_before")
    observed=read(folder/"interference.json")["all_pairs_vol"]
    replacements={}
    for row in observed:
        for name in row["pair"]:
            root,part=name.split("/",1)
            label=top[root]
            replacements[name]=label+"/"+(t1[part] if label.startswith("桁架1-") else part)
    require(len(top)==7 and len(t1)==226 and sum(v.startswith("new-flat-") for v in t1.values())==42,
            "Unexpected number of concept instances")
    return replacements


def failure_evidence(results):
    interrupted=ROOT/"H100a/placement_evidence/interrupted.json"
    incident=read(interrupted)
    require(incident["pid"]==49308 and not incident["responding"] and incident["normal_cancel_and_close_requested"]
            and not incident["admission"],"Missing private-process interruption")
    mate_seed=PREVIOUS/"N47b/placement_evidence/stair_before.tsv"
    seedlog=ROOT/"_logs/N47H100c.log"
    require(digest(mate_seed)=="961fbcbe417a99560ade656cf8fdd15e5ed5172785064689c6b7293dec898054"
            and seedlog.read_text("utf16").count("STAIR_SEED ")==4,"End-mate provenance changed")
    placement=ROOT/"H100b/placement_evidence/placement_audit.json"
    failures=[v["name"] for v in read(placement)["checks"] if not v["pass"]]
    require(failures==["both_end_flange_mounting_regions"],"Changed post rejection")
    probes={}
    for name in ("MatProbeA","MatProbeB"):
        file=ROOT/name/"diagnostic.json"
        data=read(file)
        ok=[q for q in data if q["code"]==q["read"]]
        probes[name]=dict(input=source(file),attempts=len(data),successes=len(ok),
                          requested=dict(Counter(q["code"] for q in data)),
                          observed=dict(Counter(q["read"] for q in data)))
    require(probes["MatProbeA"]["successes"]==0 and probes["MatProbeB"]["successes"]==30,
            "Material probe changed")
    rejected={}
    for name in ("h100_c","n47h100_c","n47h100_d"):
        path=RUNS/name
        item=read(path/"registration.json")
        require(item["status"]=="AUDIT_FAILED" and not item["archive_receipt"],"Rejected case entered archive")
        raw={f.name:source(f) for f in sorted(path.iterdir()) if f.is_file() and
             (f.name in ("case.err","registration.json","design.json","case.mac","case.out","metrics.csv",
                         "apdl_audit.json","case.rst","case.esav","case.full","cad_mass.json","analysis.json"))}
        rejected[name]=dict(status=item["status"],errors=item["ansys_errors"],warnings=item["ansys_warnings"],
                            files=raw,archived=False,accepted=False,engineering_release=False)
    rejected["h100_c"]["diagnosis"]=compare_linear_offsets(results["H100"])
    rejected["n47h100_d"]["diagnosis"]=unsupported_mass_diagnosis(results["N47H100"])
    for bad,case in (("h100_c","H100"),("n47h100_d","N47H100")):
        # Count the mass declared by the rejected solve, without treating a
        # failed force balance or unsupported DOFs as valid structural output.
        import csv
        folder=RUNS/bad
        with (folder/"metrics.csv").open(encoding="ascii") as f:
            value,=[float(r["value"]) for r in csv.DictReader(f) if r["metric"].strip()=="mass_tot_kg"]
        src=results[case]
        ledger=src["mass"]["accounting"]
        require(digest(folder/"cad_mass.json")==src["binding"]["mass_sha256"]
                and abs(value-ledger["fea_kg"])<.001,"Different diagnostic mass")
        rejected[bad]["declared_mass_only"]=dict(cad_total_kg=ledger["cad_total_kg"],
            suspended_net_kg=ledger["suspended_net_kg"],fea_metrics_kg=value,
            unmapped_residual_kg=ledger["suspended_net_kg"]-value,accepted_case_for_comparison=src["run"],
            load_path_verified=False)
    require(not (RUNS/"n47h100_c/case.rst").exists(),"Unexpected terminated PCG result")
    rejected["n47h100_c"]["diagnosis"]="No RST. PCG aborted. See the direct control n47h100_d."
    pre=RUNS/"h85_a"
    require(not (pre/"case.mac").exists() and not (pre/"case.rst").exists()
            and digest(pre/"design.json")==results["H85"]["design_sha256"],"Unexpected pre-render state")
    rejected["h85_a"]=dict(status="PRE_RENDER_ONLY",files={p.name:source(p) for p in sorted(pre.iterdir()) if p.is_file()},
                            scope="Tower datum gate before macro creation. No solver results or registration.",
                            archived=False,accepted=False,engineering_release=False)
    previous={}
    for p in sorted((RUNS.parent/PREVIOUS.name).iterdir()):
        record=p/"registration.json"
        if record.is_file() and read(record)["status"]=="AUDIT_FAILED":
            previous[p.name]=source(record)
    require(len(previous)==7,"Missing 2B diagnostic folders")
    return dict(failed_mapdl_and_preflight=rejected,retained_2b_diagnostics=previous,
        G13a=g13_rejection(),H100b=post_rejection(),failed_end_check=dict(source=source(placement),checks=failures),
        source_for_4x7=dict(seed=source(mate_seed),log=source(seedlog),members=[13,11,17,14],
                           rotation_and_xy_seed_only=True,retained_current_z=True),
        interrupted=dict(record=source(interrupted),pid=incident["pid"],responding=incident["responding"],
                         normal_close_attempted=True,forced_private_exit=True,cad_verified=False),
        AminusA=dict(interrupted_by_host=True,preserved=True,reused=False,cad_verified=False),
        probe_parts=probes,diagnostic_scans={name:diagnostic_scan(name) for name in FAILED_SAVED},
        logs={name:rejection_log(name,token) for name,token in (
              ("H100a","-2147023170"),("H100b","Whole-assembly placement audit failed"),
              ("H100c_edit1","-2147023170"),("H100c_mass2","-2147023170"),
              ("N47H100a","End-step support relative height failed"),
              ("N47H100b","131.4328469353271"),("Q460H85a","Material assignment rejected"),
              ("G04massA","-2147023179"),("AminusB_edit1","TimeoutError"),
              ("H85a_edit1","未取得独立空白 SolidWorks 实例"),
              ("LegacyBCa_start","Historical extrema differ"),("LegacyBCa","ModuleNotFoundError"))},
        engineering_release=False)


def verified_sources():
    """Record the implementation used for replay, excluding products and mutable machine state."""
    from section_materials import CATALOG
    folder=CONTRACT.parent
    names=("wave2c_cases","wave2c_native","wave2c_evidence","native_edit_audit","native_mass","native_variant",
           "portal_interface","portal_fea","section_library","section_materials","design_contract",
           "design_space_contract","design_search","mass_accounts","legacy_mass_evidence","material_confirmation",
           "concept_mass_copy","interference_diff","diagnostic_diff","outer_flat","blindzone","reclassify_212",
           "project_loads","variant_native","adaptive_cad","run_section_design","build_parametric_apdl",
           "p16_roof_support","dynamic_case_registry","fea_post_audit","wave2_native","wave2_cases",
           "apdl_geometry_kernel","bridge_design","adaptive_layout","load_cases","wind_distribution",
           "design_status","closed_loop_runner","joint_candidates","decision_v4","design_memory","llm_closed_loop_engine",
           "wave2_geometry","wave2_evidence","native_scene","profile_report","research_pipeline","native_inner_bays","native_station_audit","end_flange",
           "layout_metrology","envelope_solver_v2","midspan_datum","fixed_span","material_probe","portal_probe",
           "native_gauge_audit","wave2_reference")
    root=DOCS.parent
    inputs=[folder/(name+".py") for name in names]+[CATALOG,CONTRACT,ROLE_FILE,
        root/"LlmWpfPrototype/Services/Design/CrossSectionClosedLoopBridgeService.cs",
        root/"LlmWpfPrototype/KnowledgeBase/JT_T_1430_2022/verified/02_deflection_and_load_capacity.md",
        root/"LlmWpfPrototype/KnowledgeBase/GB_T_3811_2008/verified/07_allowable_stress.md",
        root/"LlmWpfPrototype/KnowledgeBase/GB_T_1591_2018/verified/02_mechanical_properties_tensile_and_bending.md"]
    # Shared sources may have a later-wave working copy.  A mismatch is valid
    # only when the recorded digest is verified against a sealed Git blob.
    # 2C must validate against its own sealed implementation ledger.  The 2D
    # ledger includes later-wave source additions and cannot serve as the
    # baseline for this replay.
    sealed_2c = read(DOCS / "wave2_2c_section_material_portal.json").get("implementation_sha256", {})
    sealed_bases = ("0c66d00", "3ef1583")
    result = {}
    for p in inputs:
        name = p.relative_to(root).as_posix()
        current = digest(p)
        expected = sealed_2c.get(name)
        if expected is None or current == expected:
            result[name] = current
            continue
        variants = set()
        for base in sealed_bases:
            try:
                blob = subprocess.check_output(["git", "cat-file", "blob", base + ":" + name], cwd=root)
            except subprocess.CalledProcessError:
                continue
            variants.update((hashlib.sha256(blob).hexdigest(),
                             hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest()))
        require(expected in variants, "Current and sealed historical source both differ: " + name)
        result[name] = expected
    return result


def check_summary(data):
    """Fast invariants usable without running SW, the ANSYS reader or the storage tool."""
    cases=data["cases"]
    require(set(cases)=={c[0] for c in CASES} and data["convention_version"]=="0A-2C"
            and not data["engineering_release"] and not data["whole_vehicle_verified"],"Wrong study scope")
    original=data["initial_cases"]
    control=data["control_4x7_s0"]
    require({row["run"] for row in cases.values()}=={r[1] for r in CASES}
            and {row["run"] for row in original.values()}=={r[1] for r in INITIAL_CASES}
            and all(cases[k]["run"]==run for k,run,_,_ in CASES),"Case name changed")
    require(set(original)==set(data["axis_sensitivity"])=={c[0] for c in INITIAL_CASES}
            and control["case"]==CONTROL[0] and control["domain_promotion"] is False
            and data["comparison_4x7"]==paired_improvement(control,cases["N47H100"]),
            "Incorrect 4x7 comparison")
    entry=data["negative_arm_entry"]
    s0=cases["AminusS0"]
    require(data["comparison_negative_arm"]==arm_comparison(cases)
            and entry["frozen"]["sha256"]==entry["design_sha256"]==s0["design_sha256"]
            and entry["selected"]=="S0" and entry["mapping"]==s0["binding"]["copy"]
            and entry["files"]["build"]["pid"]==s0["sw"]["level1_pid"]
            and entry["files"]["edit"]["pid"]==s0["sw"]["level2_pid"]
            and s0["binding"] in space.CAD["verified"] and not entry["engineering_release"],
            "Invalid main-entry negative-arm evidence")
    for name,row in original.items():
        current=cases[name]
        require(space.previous_analysis(current["binding"])==row["binding"]
                and data["axis_sensitivity"][name]==sensitivity(row,current),
                "Invalid initial or corrected analysis pairing")
    files=[]
    for spec in (*CASES,*INITIAL_CASES,CONTROL):
        case,run,tag,_=spec
        r=control if spec==CONTROL else (original if spec in INITIAL_CASES else cases)[case]
        corrected=spec not in INITIAL_CASES and bool(tag)
        section=r["response"]["section_check"]
        require(section["macro_reproduced"] and section["projected_walls_verified"]==corrected
                and (abs(section["web_mass_bias_kg"])<1.e-6)==corrected
                and all(v["passed"]==(corrected or k in ("11","12"))
                        for k,v in section["beam_properties"].items())
                and all(v["count"]>0 and not v["off_beam"] and not v["duplicates"]
                        for v in section["attachments"].values()), "Section basis or attachments changed")
        response=r["response"]
        require(r["material"]["limits"] == material_limits(r["design"].get("material_profile"))
                and response["strength_reference"] == strength_review(r["material"], response),
                "Stale strength reference " + run)
        require(r["run"]==run and r["status"]=="ARCHIVED" and not r["engineering_release"]
                and not r["whole_vehicle_verified"] and not response["overall_pass"]
                and r["cad_verified"]==bool(tag) and r["concept_only"]==(not tag)
                and response["independent_rst_verified"] and response["strong_axis"] and response["ascii"]
                and response["ansys_errors"]==response["ansys_warnings"]==response["returncode"]==0
                and len(response["per_step"])==11 and response["max_force_error_n"]<=.01
                and response["max_moment_error_nmm"]<=2 and response["max_ems_error_mpa"]<=.001
                and r["analysis"]["p16_mode"]==("bearing" if tag else "perimeter_control")
                and r["analysis"]["p16_mesh_mm"]==40 and r["analysis"]["wind_cx"]==1.3
                and response["peak_u_error_mm"]<=.001 and not response["p16_weld_verified"]
                and response["wind_q_pa"]==125 and response["load_n"]==(20000. if tag else 15000.),
                "Invalid physics evidence "+run)
        if tag:
            require(r["sw"]["level2_passed"] and r["sw"]["hash_unchanged"]
                    and r["sw"]["level1_identity"]["evidence_complete"]
                    and r["binding"]["binding_sha256"]==space.record_digest(r["binding"])
                    and r["binding"]["rst_sha256"]==r["archive"]["case.rst"]["sha256"]
                    and r["sw"]["interference"]["variant_count"]==r["binding"]["interferences"],
                    "Failed CAD, RST or Diff binding "+run)
        else:
            require("binding" not in r and r["scope"]=="APDL_CONCEPT","Concept was promoted")
        if r["design"].get("portal7_offset_mm"):
            diff=r["linkage"]["offset_diff"]
            require(diff["counts"]["removed"]==4 and not diff["counts"]["added"]
                    and not diff["counts"]["changed"] and abs(diff["delta_mm3"]+74591.72)<.01
                    and r["linkage"]["compatibility"]["checked"]==44,
                    "Shifted portal control changed")
        files.extend(r["archive"].values())
        x=r["mass"]["accounting"]
        require(x["max_closure_error_kg"]<1.e-6 and not x["residual_applied_to_fea"]
                and abs(x["cad_total_kg"]-x["excluded_kg"]-x["suspended_net_kg"])<1.e-6
                and abs(x["suspended_net_kg"]-x["fea_kg"]-x["unmapped_residual_kg"])<1.e-6
                and abs(sum(x["by_element_kg"].values())-x["fea_kg"])<1.e-6
                and abs(sum(v["residual_kg"] for v in x["by_group"].values())-x["unmapped_residual_kg"])<1.e-6,
                "Inconsistent four accounts "+run)
        if r["design"].get("material_profile"):
            require(r["mass"]["material_readback_verified"]
                    and r["mass"]["plate_max_error_mm"]<.01,"Missing material or plate evidence")
        else:
            card=data["native_mass_confirmations"][tag or TAKEOFF]
            require(abs(card["verification"]["assigned_native_sw_kg"]-x["cad_total_kg"])<1.e-6
                    and card["original_to_material"]["retained"]==card["interferences"]
                    and not card["delta_mm3"],"Carded CAD quantity or shape changed")
    count=len(CASES)+len(INITIAL_CASES)+1
    native=sum(bool(tag) for _,_,tag,_ in CASES)
    require(len({f["receipt"] for f in files})==len(files)==data["archive"]["files"]
            and sum(f["bytes"] for f in files)==data["archive"]["bytes"]
            and data["archive"]["steps"]==11*count and data["archive"]["verified_cases"]==count
            and data["archive"]["corrected_native"]==native+1 and data["archive"]["initial"]==len(INITIAL_CASES)
            and data["archive"]["unchanged_concepts"]==1
            and data["archive"]["pending_at_verification"]==0,"Archive count or bytes mismatch")
    require(len(data["diagnostics"]["retained_2b_diagnostics"])==7
            and set(data["native_mass_confirmations"])==set(CARD_COPIES) and len(data["diagnostics"]["diagnostic_scans"])==4
            and data["domain"]["total"]==11+native and data["domain"]["added"]==native,
            "Study evidence coverage changed")
    repeated=data["repeat_4x7"]
    require(repeated["same_design"] and repeated["macro_equal_after_legacy_conversion"]
            and repeated["bounds"]["maximum_bound_difference_mm"]<.001
            and repeated["historical_accounting"]["fea_kg"]==data["original_comparison_4x7"]["reference_fea_kg"]
            and data["interference"]["comparisons"]["N47b_to_N47S0a"]["counts"]["retained"]==172,
            "Missing historical control")
    from mass_accounts import study_accounts
    require(instance_index(data)==data["instance_accounts"],"Inconsistent per-instance material, mass or SEC18 mapping")
    history = data["historical_mass"]
    require({k:len(x["cases"]) for k,x in history.items()} == {"1B":7, "1C":3, "1D":1}
            and len(study_accounts(data)) == data["archive"]["verified_cases"] + 12,
            "Incomplete current or historical mass review")
    for entry in history.values():
        card = data["native_mass_confirmations"][entry["copy"].replace("\\", "/").rsplit("/", 1)[1]]["verification"]
        for old in entry["cases"].values():
            ledger = old["accounting"]
            require(abs(card["assigned_native_sw_kg"] - ledger["cad_total_kg"]) < 1.e-6
                    and abs(card["suspended_net_kg"] - ledger["suspended_net_kg"]) < 1.e-6
                    and abs(old["metrics_kg"] - ledger["fea_kg"]) < .001,
                    "Historical CAD and RST mass measurements disagree")
    return True


def assemble(*,write_comparisons=False):
    from wave2_native import PROTECTED
    from section_materials import CATALOG
    from wave2_evidence import unchanged_sources
    initial=run_evidence(INITIAL_CASES)
    results=run_evidence()
    changes={}
    for name,prior in initial.items():
        current=results[name]
        current["binding"]=paired_binding(prior,current)
        changes[name]=sensitivity(prior,current)
    control=run_evidence((CONTROL,))[CONTROL[0]]
    control["domain_promotion"]=False
    control["scope"]="Independent repeat of the existing N47b parameter point. No duplicate domain row."
    domain=validate_domain(list(results.values()))
    comparisons=all_comparisons(write_comparisons)
    valid=(*results.values(),*initial.values(),control)
    archive=[f for r in valid for f in r["archive"].values()]
    require({p.parent for p in RUNS.glob("*/registration.json") if read(p)["status"]=="ARCHIVED"}
            =={RUNS/r["run"] for r in valid},"Missing or extra 2C archive registrations")
    cards=card_confirmations()
    legacy=historical_accounts()
    for item in legacy.values():
        tag=Path(item["copy"]).name
        require(all(abs(rec["accounting"]["cad_total_kg"]-cards[tag]["verification"]["assigned_native_sw_kg"])<1.e-6
                    for rec in item["cases"].values()),"Historical independent CAD check failed")
    diagnostics=failure_evidence(initial)
    data=dict(convention_version="0A-2C",study=STUDY,base_branch="feature-intelligent-design-v3",
        base_head="fbb48581a42599041f390864b08af9443bedab1e",repository=str(DOCS.parent),
        runs=str(RUNS),models=str(ROOT),protected_pids=sorted(PROTECTED),
        engineering_release=False,whole_vehicle_verified=False,
        domain=domain,sections=catalogue(),blindzone=check_blindzone(),
        cases=results,initial_cases=initial,axis_sensitivity=changes,control_4x7_s0=control,
        comparison_4x7=paired_improvement(control,results["N47H100"]),
        negative_arm_entry=negative_arm_entry(results["AminusS0"]),comparison_negative_arm=arm_comparison(results),
        original_comparison_4x7=improvement(initial["N47H100"]),readonly=unchanged_sources(),
        repeat_4x7=repeat_control(control,comparisons["N47b_to_N47S0a"]),
        archive=dict(files=len(archive),bytes=sum(x["bytes"] for x in archive),
                     verified_cases=len(valid),steps=sum(len(r["response"]["per_step"]) for r in valid),
                     initial=len(initial),corrected_native=sum(bool(t) for _,_,t,_ in CASES)+1,unchanged_concepts=1,
                     directory=r"F:\ANSYS_Archive\Auto",pending_at_verification=0,
                     checked=["WLB volume","receipt and registry","link","E-path size, SHA-256 and fresh RST audit"]),
        mass_basis=dict(cad="Resolved active leaf solids under declared material cards, independently weighed in SW.",
                        raw_mass="measurement.mass_kg is the raw SW value. Unassigned copies use default density.",
                        total="Use accounting.cad_total_kg. See native_mass_confirmations when cards needed a separate copy.",
                        suspension="Remove external portal, drive, counterweight and nonstructural parts when present.",
                        fea="BEAM188 + SHELL181 + MASS21. No total-residual correction.",
                        residual="Signed suspended net minus FEA. Not an added physical load.",
                        accessory_cards={"花纹铝板":"5052-H32","不锈钢":"304"},material_catalogue=source(CATALOG)),
        historical_mass=legacy,native_mass_confirmations=cards,
        interference=dict(baseline=source(DEFAULT_BASELINE),comparisons=comparisons,
            missing_historical_detail="3 to 16: no paired full region lists identified. Use the measured S0, H85 and H100 comparisons.",
            scope="Each SW region is counted once. Distinct instance pairs and grouped part families are counted separately.",
            tolerance_mm3=.01,manufacturing_release=False),
        diagnostics=diagnostics,implementation_sha256=verified_sources())
    data["instance_accounts"]=instance_index(data,rebuild=True)
    check_summary(data)
    return data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write",action="store_true",help="Rebuild the repository evidence JSON after a complete readback")
    parser.add_argument("--write-comparisons",action="store_true",help="Create only absent comparison files")
    parser.add_argument("--offline",action="store_true",help="Check sealed summary invariants without E/F evidence replay")
    args=parser.parse_args()
    if args.offline:
        if args.write or args.write_comparisons:
            parser.error("The offline mode is read only")
        data=read(DOC)
        check_summary(data)
        require(data["implementation_sha256"]==verified_sources() and data["domain"]["contract_sha256"]==digest(CONTRACT),
                "Code or contract changed. Full readback required.")
        print("OFFLINE summary only",digest(DOC))
        return
    data=assemble(write_comparisons=args.write_comparisons)
    from wave2_evidence import format_evidence
    blob=(format_evidence(data)+"\n").encode("utf8")
    require(json.loads(blob)==data,"Noncanonical JSON fields")
    if args.write:
        require(DOC.resolve()==DOC and DOC.parent==DOCS,"Unexpected report path")
        DOC.write_bytes(blob)
    else:
        require(read(DOC)==data,"Replayed report differs from repository evidence")
    print("FULL 2C REPLAY",len(data["cases"]),data["archive"]["bytes"],digest(DOC))


if __name__=="__main__":
    main()
