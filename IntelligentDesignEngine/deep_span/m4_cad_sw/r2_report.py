"""Generate the two-vehicle inspection bundle from actual native receipts."""
from __future__ import annotations

import csv
from html import escape
import io
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .bundle import digest,read
from .hierarchy import require
from .r2_campaign import (validate_control, verify_case, write_doc, check_engineering_release,
                          VEHICLES, DOCS, serialized_gate, ROOT, check_idle)
from .session import lock_temp

LABELS = dict(kg="MTOT,X · kg", f1="f₁ · Hz", f2="f₂ · Hz", f3="f₃ · Hz",
              peak="1.35–3.30 Hz peak · 2% damping",stress_mpa="Peak normal stress · MPa",
              arm_mm="Live arm · mm",bay_mm="Live bay · mm",live_arm="Live arm / limit",
              live_bay="Live bay / limit",rail_kn="Minimum rail · kN",seat_kn="Minimum seat · kN",
              lambda_cr="Consistent K_G / ANTYPE,BUCKLE")


def pytest_record():
    path=DOCS/"pytest.xml"
    suite=ET.parse(path).getroot()
    files={}
    for case in suite.iter("testcase"):
        name=case.get("classname").split(".")[-1]
        require(not any(case.find(k) is not None for k in ("skipped","failure","error")),
                "test did not pass "+case.get("name"))
        files[name]=files.get(name,0)+1
    require({"test_m4_cad_sw","test_r1_ssot_geom_fea","test_m1_physics","test_r2_flagships"}<=set(files),
            "missing test suite")
    return dict(files=files,passed=sum(files.values()),failed=0,skipped=0,
                xml_sha256=digest(path),engineering_release=False)


def storage_record():
    checks=read(DOCS/"storage_checks.json")
    for key in ("archive_checks","storage_entry_checks"):
        test=checks[key]
        require(digest(ROOT/test["suite"])==test["sha256"] and
                test["total"]==test["passed"]+len(test["failed_tests"])+test["skipped"]
                and all(digest(ROOT/p)==v for p,v in test["flagged_sha256"].items()),
                "stale offline storage checks "+key)
    return checks


def physics_table(rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    writer.writerow(["vehicle","study","metric","m2","native_rst","error_pct",
                     "limit_pct_exclusive","passed","engineering_release"])
    for v in rows.values():
        for name,record in v["physics"]["studies"].items():
            for key in LABELS:
                r=record["paired"][key]
                writer.writerow([v["vehicle"],name,key,r["m2"],r["native"],r["error_pct"],
                                 r["limit_pct"],r["passed"],False])
    return buf.getvalue()


def signed_table(rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    writer.writerow(["vehicle","study","signed_state","m2","native_rst","error_pct",
                     "m2_minimum","native_minimum","engineering_release"])
    for key,v in rows.items():
        for name,record in v["physics"]["studies"].items():
            states=read(DOCS/(key+"_"+name+".json"))["signed_buckling"]
            summary=record["buckling"]
            for r in states:
                writer.writerow([v["vehicle"],name,r["state"],r["m2"],r["native"],r["error_pct"],
                                 r==summary["m2_min"],r==summary["native_min"],False])
    return buf.getvalue()


def dfm_table(rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    fields=("beam_index","part","kind","owner","occurrence")
    writer.writerow(["vehicle","node","x_mm","y_mm","z_mm","angle_deg","replay_deg",
                     "transport_station",*(f+"_"+s for s in "ij" for f in fields),"engineering_release"])
    for vehicle in rows.values():
        for r in vehicle["physics"]["dfm_joint_map"]["rows"]:
            writer.writerow([vehicle["vehicle"],r["node"],*r["xyz_mm"],r["angle_deg"],r["replay_deg"],
                             r["transport_station"],*(b[f] for b in r["beams"] for f in fields),False])
    return buf.getvalue()


STUDIES = {"native":"Rated HREC","paired":"Linear HREC","integrated":"Integrated RHS"}
NAMES = {"fish":"M1","custom":"C02"}


def peak(v):
    return max(study["paired"]["peak"]["native"] for study in v["physics"]["studies"].values())


def max_open_mask(sw):
    return sum(d["file_open_mask"]!=0 for d in sw["documents"])


def high_errors(study):
    return len(study["buckling"]["outside_10_pct"])


def headline(rows):
    out=["# R2-R2 · Bridge inspection vehicles","",
         "**Both vehicles pass the geometry, structural comparison and assembly checks. "
         "Engineering release remains false.** The 30° weld-access screen still flags both "
         "designs. Review the flagged pairs against their actual bolted or welded connections.","",
         "[Inspect 20 native views](R2_inspection.html) · [Evidence and hashes](r2_flagships_evidence.json) · "
         "[Test results](pytest.xml) · [Serial run history](serial_history.json)","",
         "The response limit is 6.0 in the 1.35–3.30 Hz band at 2% damping. "
         "The native peak below is the highest of three separate 36-mode studies.","",
         "| Vehicle | R1 mass (kg) | M2 peak | Highest native peak | Margin to 6.0 | "
         "Minimum native λcr | Wheels seated | Largest R1 gap after reopen (mm) |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for key,v in rows.items():
        p,s=v["physics"],v["solidworks"]
        n=len(s["contacts"])
        capacity=min(st["paired"]["lambda_cr"]["native"] for st in p["studies"].values())
        out.append(f'| {NAMES[key]} | {s["r1_net_kg"]:,.4f} | {p["metrics"]["peak"]:.4f} | '
                   f'{peak(v):.4f} | {6.-peak(v):.4f} | {capacity:.4f} | {n}/{n} | {s["max_gap_mm"]:.4g} |')
    return out+[""]


def design_section(rows,extra):
    m1=rows["fish"]["physics"]
    c=rows["custom"]["physics"]
    seed=c["raw_seed"]
    out=["## Geometry and fabrication","",
         "The fabrication rows supply the cut list, the analysis axes, the STEP solids and the native part "
         "templates. The placement and contact audit uses the returned native transforms and measured end "
         "planes. A joint with a missing seat fails even when its interference volume is zero.","",
         "| Check | M1 · 35.4 m | C02 · 38 m |","|---|---:|---:|"]
    checks=[
        ("Net vehicle occurrences",lambda p:p["r1"]["total_parts"]),
        ("Waist-rail contacts on posts",lambda p:p["r1"]["ends"]["waist_post_seats"]),
        ("Remaining waist brackets",lambda p:p["r1"]["artifacts"]["waist_brackets"]),
        ("Landing returns",lambda p:p["r1"]["artifacts"]["landing_toe_returns"]),
        ("Direct width between waist rails (mm)",lambda p:p["r1"]["artifacts"]["waist_clear_width_mm"]),
        ("A-frames / X stays / Z stays",lambda p:" / ".join(str(p["r1"]["stays"][k]) for k in ("a_frames","transverse_x","longitudinal_z"))),
        ("Rib seats / diaphragm edges",lambda p:f'{p["r1"]["ends"]["rib_seats"]} / {p["r1"]["ends"]["diaphragm_seats"]}'),
        ("Flange plates / M20 stacks",lambda p:f'{p["r1"]["flanges"]["flanges"]} / {p["r1"]["flanges"]["m20"]}'),
        ("Shortest post pitch (mm)",lambda p:f'{p["r1"]["artifacts"]["min_post_spacing_mm"]:.1f}'),
        ("Longest transport module (mm)",lambda p:f'{p["r1"]["transport"]["max_segment_mm"]:.2f}'),
        ("R1 end checks",lambda p:p["r1"]["ends"]["end_checks"]),
        ("Connected components in STEP",lambda p:len(p["occt"]["sizes"])),
        ("OCCT internal / vehicle–bridge / reference–reference (mm³)",
         lambda p:" / ".join(f'{p["occt"]["occt"][k]:.1f}' for k in ("internal_mm3","bridge_mm3","reference_reference_mm3"))),
        ("Loaded clearance lower bounds, truck / structure (mm)",
         lambda p:" / ".join(f'{p["clearance"]["certified_lower_mm"][k]:.2f}' for k in ("truck","structure"))),
        ("Min. angle / pairs below 30°",lambda p:f'{p["min_weld_angle_deg"]:.2f}° / {p["dfm_joint_map"]["fe_pairs"]}'),
    ]
    for title,fn in checks:
        out.append(f"| {title} | {fn(m1)} | {fn(c)} |")
    out+=["","### Rails, landings and flange seats","",
          "The 30 × 30 × 3 mm rails are centred at Z = ±595 mm. Their outer faces bear on the posts "
          "at ±610 mm. The change from ±540 mm increases the distance between the two inside faces "
          "from 1,050 to 1,160 mm. Other features can still govern the swept walking envelope. "
          "The ramps meet the towers directly. Each 4 mm landing toe plate fills |Z| = 606–610 mm, "
          "with an end return to the ramp skirt. The door rails share the ramp miter plane.","",
          "Each PL10 triangular rib follows a chord skin for 75 mm and bears on the flange back. "
          "The 10 mm thickness is centred across the chord. The gap from this strip to a 50 mm "
          "diameter wrench envelope around each M20 centre is 50 mm. The tower faces use two "
          "internal PL10 diaphragms per plate at the bolt levels. The four post walls support each "
          "diaphragm. Tool access for a particular socket, weld preparation and diaphragm installation "
          "sequence still require shop review.","",
          "### Bridge and access options","",
          "C02 keeps the two supplied rectangular inserts in the rail coordinate system. Each replaces "
          "a 1,000 × 350 mm pocket in the concrete section. The union is unchanged. The original "
          "vertices remain in the bridge input. Including both coordinate systems and leaving the "
          "concrete uncut previously produced six positive-volume pairs. The section clipping check, "
          "STEP reimport and both native reference checks now agree on zero.","",
          "At C02’s left elbow, the rail post at −8,515 mm now serves as the end frame. "
          "The next post is at −7,139.86 mm, giving the first full horizontal X bay 1,375.14 mm. "
          f'C02’s minimum '
          f'angle rises from 13.71° in the preceding revision to {c["min_weld_angle_deg"]:.2f}°. '
          f'M1’s minimum is {m1["min_weld_angle_deg"]:.2f}°. The [joint ledger](dfm_joint_map.csv) '
          "maps each flagged beam pair to its actual part, owner and occurrence. A beam-axis angle "
          "does not establish a weld preparation angle.",""]
    proto=extra["cases"]["prototype"]
    out+=[f'Both delivered assemblies use 1,500 mm towers with the flap disabled. The separate '
          f'950 mm M1 variant includes two inward flaps, two pins, fourteen knuckles and four '
          f'chains of 21 links each. Its deployed STEP has one component of {proto["components"][0]:,} '
          f'vehicle solids, zero internal and bridge overlap and {proto["occt"]["including_bogie_mm"]:.1f} mm '
          "minimum measured clearance including the bogie. The deployed check leaves hinge travel, "
          "chain tension, handover to the bridge and personnel loading unqualified. "
          "[Supplemental STEP cases](additional_occt.json) also include the raw C02, F06 and legacy P5.","",
          "## Bracing and response","",
          "Each leg has equal X reaches on either side of the rail, with matching frames front and rear. "
          "The spatial option adds header braces along Z. The lower-plane section can be set independently "
          "by zone. The following comparisons retain the same damping, frequency band and excitation. "
          "Only the selected rows were carried through all three native studies.","",
          "| Vehicle | Configuration | Stay RHS (mm) | Lower sway RHS (mm) | Mass (kg) | f₂ (Hz) | Z peak | Y peak |",
          "|---|---|---|---|---:|---:|---:|---:|"]
    for key,v in rows.items():
        for r in v["physics"]["bracing"]["rows"]:
            stay=" × ".join(map(str,r["stay_section"]))
            section=" × ".join(map(str,r["sway_section"])) or "Base"
            out.append(f'| {NAMES[key]} | {r["label"]} | {stay} | {section} | {r["kg"]:,.3f} | '
                       f'{r["hz"][1]:.5f} | {r["frf"]["Z"]["acc"]:.5f} | {r["frf"]["Y"]["acc"]:.5f} |')
    out+=["",f'With the selected portal sections held fixed, the lower-brace change shifts the '
          f'Z peak by {m1["bracing"]["relative_change_pct"]:+.2f}% on M1 and '
          f'{c["bracing"]["relative_change_pct"]:+.2f}% on C02. M1’s second mode is close to the low '
          "end of the band. Moving a mode into the band can increase response even when stiffness "
          "increases. The selected M1 stay avoids relying on a peak just outside the scan. "
          "[Reproducible bracing comparisons](bracing_comparison.json)","",
          f'The raw C02 has a peak of {seed["metrics"]["peak"]:.4f}, minimum rail reaction '
          f'{seed["metrics"]["rail_kn"]:.3f} kN and minimum seat reaction {seed["metrics"]["seat_kn"]:.3f} kN. '
          "The tuned graph retains the same bridge profile and four rail positions. The recorded "
          "base recipe is followed by the spatial bracing operator. The earlier C02 search CSV "
          "and rejected cubic run are retained as historical files only.",""]
    return out


def native_section(rows):
    out=["## ANSYS 18.0 and M2","",
         "Three native runs per vehicle share the signed 216-state inventory. Rated HREC includes "
         "rated prestress in the modal analysis. Linear HREC uses the same unprestressed modal "
         "basis as M2. Integrated RHS uses section integrals of the same hollow tubes. All three "
         "use quadratic BEAM188. The integrated stress check recovers axial force and both bending "
         "moments at each element end from the binary result and compares the extreme fibre stress "
         "with the solver’s linearized output.","",
         "The peak is the larger of Y and Z over 1.35–3.30 Hz. The 2% value controls the 6.0 "
         "limit. Values at 1% and 3% show sensitivity. Each buckling minimum uses all signed "
         "states, including the three settlement signs. The percentage criterion applies to the "
         "minimum. The last column separately counts individual states differing by at least 10%.","",
         "| Vehicle | Model | Errors / warnings | Mass Δ (%) | Y / Z at 2% | Peak at 1% / 3% | λcr | States ≥10% |",
         "|---|---|---:|---:|---:|---:|---:|---:|"]
    for key,v in rows.items():
        p=v["physics"]
        for tag,label in STUDIES.items():
            a=p["studies"][tag]
            d,b,m=a["directional_peaks"],a["damping_pct_peaks"],a["paired"]
            out.append(f'| {NAMES[key]} | {label} | {a["log"]["error_count"]} / {a["log"]["warning_count"]} '
                       f'| {m["kg"]["error_pct"]:.6g} | {d["Y"]["acc"]:.4f} / {d["Z"]["acc"]:.4f} '
                       f'| {b["1"]:.4f} / {b["3"]:.4f} | {m["lambda_cr"]["native"]:.4f} | {high_errors(a)} |')
    out+=["","[All 78 comparisons](ansys_vs_m2.csv) · [1,296 signed buckling comparisons](signed_buckling.csv)","",
          "Relative differences use the native value as denominator. The upper bounds are exclusive. "
          "Mass must agree within 0.0001%, the first three frequencies within 2%, stress, live "
          "deflections, reactions and response within 5%, and the critical load factor within 10%. "
          "The material density factors in the beam cards conserve the mass of the actual trimmed "
          "stock. They do not modify the native CAD grade library.",""]
    for key,v in rows.items():
        p=v["physics"]
        m=p["metrics"]
        out+=[f'### {NAMES[key]} · {v["vehicle"]}',"",
              "| Metric | M2 | Rated HREC | Linear HREC | Integrated RHS | Max Δ (%) | Limit (%) |",
              "|---|---:|---:|---:|---:|---:|---:|"]
        for field,title in LABELS.items():
            row=[p["studies"][s]["paired"][field] for s in STUDIES]
            nums=" | ".join(f'{r["native"]:.6f}' for r in row)
            out.append(f'| {title} | {row[0]["m2"]:.6f} | {nums} | '
                       f'{max(r["error_pct"] for r in row):.5g} | {row[0]["limit_pct"]:g} |')
        out+=["",f'M2 controls at {m["kg_state"]} for λcr. The governing stress utilization is '
              f'{m["peak_util"]:.4f}. The deck check gives {p["deck"]["stress_mpa"]:.3f} MPa and '
              f'{p["deck"]["sag_mm"]:.3f} mm sag. The nominal, overload and parked factors are '
              f'{m["k_nom"]:.3f}, {m["k_105"]:.3f} and {m["k_park"]:.3f}.',
              "",f'[M2 and DFM]({key}_m2.json) · [Rated HREC]({key}_native.json) · '
              f'[Linear HREC]({key}_paired.json) · [Integrated RHS]({key}_integrated.json) · '
              f'[Modal projection]({key}_projections.json) · [OCCT]({key}_occt.json)',""]
        for tag,label in STUDIES.items():
            a=p["studies"][tag]
            capacity=a["buckling"]
            highest=capacity["max_error"]
            total=a["total_deflection"]
            out.append(f'- {label} has total arm / bay deflection {total["arm"]["mm"]:.3f} / '
                       f'{total["bay"]["mm"]:.3f} mm and first braking frequency {a["f1_brake_hz"]:.4f} Hz. '
                       f'It reaches minimum λcr at {capacity["native_min"]["state"]}. '
                       f'The largest individual difference is {highest["error_pct"]:.3f}% '
                       f'at {highest["state"]}. The run directory is `{a["folder"]}`.')
        out.append("")
    return out


def material_section():
    from .features import GRADE_DATA, MATERIALS
    out=["## Native material library","",
         "The library stores SI values. The assembly uses per-occurrence appearance settings. "
         "Structural members use painted grey, the aluminium deck uses brushed silver, guards and ladders "
         "use safety yellow, running surfaces use contrasting steel blues and G10 uses amber. "
         "The concrete reference has 65% transparency. The saved grade, density and optical properties "
         "are read back independently of the shaded images.","",
         "| Grade | Density (kg/m³) | E (GPa) | ν | Tensile (MPa) | Yield or equivalent (MPa) | Shader |",
         "|---|---:|---:|---:|---:|---:|---|"]
    for grade,(e,nu,xt,yld,shader,_) in GRADE_DATA.items():
        out.append(f'| {grade} | {MATERIALS[grade]} | {e/1e9:g} | {nu:g} | {xt/1e6:g} | {yld/1e6:g} | {shader} |')
    out+=["","The steel rows use nominal thin-stock strengths from "
          "[GB/T 1591, strength by thickness](https://www.narsei.com/wp-content/uploads/2022/03/GB-T-1591-2018.pdf#page=14). "
          "The [T6 profile data](https://erules.veristar.com/dy/data/bv/pdf/561-NR_2021-06.pdf#page=49) "
          "and [304 sheet values](https://info.ornl.gov/sites/publications/Files/Pub175791.pdf#page=141) "
          "are reference-grade inputs. Verify thickness, product form and weld condition before design use. "
          "The G10 card uses a nominal 40 ksi tensile value and an isotropic equivalent with the project "
          "limit in the yield field. The concrete card uses the mean and lower-fractile tensile strengths "
          "of [C30/37](https://eurocodeapplied.com/design/en1992/concrete-design-properties). Neither "
          "nonmetal has a ductile steel yield point. The concrete never enters the vehicle mass.",""]
    return out


def cad_section(rows, controls):
    out=["## SolidWorks 2018 SP0","",
         f'The interference positive control measured {controls["control"]["volume_mm3"]:,.3f} mm³ '
         f'for an expected 8,000 mm³. The three-part and compound-cut controls measured '
         f'{controls["smoke"]["volume_mm3"]:.1f} and {controls["compound"]["volume_mm3"]:.1f} mm³. '
         f'The first splice pilot reopened with {controls["splice_pilot"]["components"]} components '
         f'and {controls["splice_pilot"]["mates"]} mates.',"",
         "| Check | M1 | C02 |","|---|---:|---:|"]
    checks=[
        ("Vehicle parts / references",lambda s:f'{s["parts"]} / {s["references"]}'),
        ("Assembly documents with exactly one fixed child",lambda s:f'{sum(n==1 for n in s["fixed_counts"].values())} / {len(s["documents"])}'),
        ("ForceRebuild3 errors / warnings",lambda s:f'{s["rebuild_errors"]} / {s["rebuild_warnings"]}'),
        ("File-open warning mask 32 (documents)",max_open_mask),
        ("Pure / entire scene mate totals",lambda s:f'{s["mate_count_pure"]} / {s["mate_count_scene"]}'),
        ("Pure self-interference (mm³)",lambda s:f'{s["pure_self_interference_mm3"]:.1f}'),
        ("Vehicle–bridge interference (mm³)",lambda s:f'{s["vehicle_vs_bridge_interference_mm3"]:.1f}'),
        ("Reference–reference interference (mm³)",lambda s:f'{s["reference_reference_mm3"]:.1f}'),
        ("Running wheels / maximum gap (mm)",lambda s:f'{len(s["contacts"])} / {max(abs(x["gap_mm"]) for x in s["contacts"]):.6f}'),
        ("Hanger soles on the soffit",lambda s:len(s["hanger_seats"])),
        ("Native part files / cache hits",lambda s:f'{s["cache"]["files"]} / {s["cache"]["hits"]}'),
        ("Direct optical property readbacks",lambda s:s["materials"]["optical_readbacks"]),
        ("Reopened pure mass (kg)",lambda s:f'{s["sw_kg"]:.6f}'),
        ("SW vs R1 mass difference (%)",lambda s:f'{s["mass_error_pct"]:.5g}'),
        ("Reimported STEP stock mass (kg)",lambda s:f'{s["inventory"]["sum_step_vehicle_kg"]:.6f}'),
        ("Measured cut planes / max residual (mm)",lambda s:f'{s["end_planes"]["face_count"]} / {s["end_planes"]["max_vertex_error_mm"]:.4g}'),
        ("Maximum pose drift (mm)",lambda s:f'{s["max_translation_mm"]:.4g}'),
        ("Maximum flange or tool-seat residual (mm)",lambda s:f'{max(k["max_seat_error_mm"] for a in s["splices"].values() for k in a):.4g}'),
    ]
    for label,fn in checks:
        out.append(f'| {label} | {fn(rows["fish"]["solidworks"])} | {fn(rows["custom"]["solidworks"])} |')
    out+=["","Each document has one fixed child. The bridge scene fixes the reference group. "
          "The vehicle stays separate and constrained. All readbacks use the reopened assembly, "
          "including the two faces of the running interface and the split fastener ownership. "
          "OpenDoc6 warning masks are reported separately from the subsequent ForceRebuild3 result. "
          "A zero interference volume does not validate rolling contact, travel or braking behaviour.","",
          "The part cache keys cover local part geometry, material properties, native template, "
          "version and feature implementation. Copies have independent file identities. Each hit "
          "requires a hash match, cold open, rebuild, dimension and mass check. The original save "
          "receipt is retained for reused files.",""]
    for key,v in rows.items():
        s=v["solidworks"]
        out+=[f'### {NAMES[key]} files',"",f'- Pure assembly  `{s["pure"]}`',
              f'- Bridge scene  `{s["scene"]}`',
              f'- Exported pure STEP  `{v["step"]["path"]}`',
              f'- Grade library  `{s["materials"]["database"]}`',
              f'- Independent OCCT STEP  `{v["physics"]["occt"]["step"]}`',"",
              " · ".join(f'[{label}]({v["evidence_files"][suffix]["relative_path"]})'
                         for suffix,label in (("occurrences","Cut and occurrence ledger"),
                                              ("mates_gaps","Mates and gaps"),("sw_readback","Cold readback"))),""]
    return out


def verification_section(cases,tests,storage,history,serial):
    rows=history["intervals"]
    fe=[r for r in rows if r["engine"]=="ANSYS 18.0"]
    cad=[r for r in rows if r["engine"]=="SolidWorks 2018"]
    active=[p for p in serial["processes"] if p["active"]]
    require(not active and fe and cad and serial["pending"]==0 and serial["wlb"],"active process or queue")
    out=["## Verification and limits","",
         f'The four requested suites passed {tests["passed"]} tests with {tests["skipped"]} skips and '
         f'{tests["failed"]} failures. The [XML ledger](pytest.xml) records each test.',"",
         "| Suite | Passed |","|---|---:|"]
    for name,n in sorted(tests["files"].items()):
        out.append(f'| {name}.py | {n} |')
    out+=["",f'The [serial ledger](serial_history.json) includes {sum(r["engine"]=="OCCT" for r in rows)} '
          f'STEP checks, {len(fe)} native solver runs and {len(cad)} private CAD sessions. '
          f'The last solver archive receipt was written at {fe[-1]["end_utc"]}. '
          f'The first CAD worker entered its gate at {cad[0]["start_utc"]}. '
          "Solver and STEP intervals use file timestamps. CAD intervals use the worker gate and "
          "process-stop events.","",
          f'The E-drive runs submitted {history["archive_files"]} large result files '
          f'({history["archive_bytes"]:,} bytes) through the archive adapter. SHA-256 and readback '
          "through the original paths were verified. WLB is connected with zero pending entries. "
          "No active CAD or solver process remained at the final check.",""]
    if serial["processes"]:
        out+=["Windows still listed terminated process objects with signalled handles and zero threads. "
              "The PIDs were "+", ".join(str(p["pid"]) for p in serial["processes"])+".",""]
    if any(s["completed"] is False or s.get("delivered") is False for s in cad):
        out+=[f'The ledger includes {sum(s["completed"] is False for s in cad)} interrupted attempts and '
              f'{sum(s.get("delivered") is False for s in cad)} superseded capture or export sessions. '
              "Only the final verified files are linked below.",""]
    out+=["The [storage suite record](storage_checks.json) is separate from the requested vehicle tests. "
          +storage.get("scope","It predates the current vehicle run.")+" "
          +", ".join(f'{k} {storage[k]["passed"]}/{storage[k]["total"]}'
                      for k in ("archive_checks","storage_entry_checks"))+".",""]
    if storage["storage_entry_checks"]["failed_tests"]:
        out+=["The repository-wide storage inventory flags "
              +", ".join(storage["storage_entry_checks"]["failed_tests"])+". "
              "The affected files are outside the vehicle modules. This result is excluded from the "
              "four-suite vehicle count.",""]
    if max(study["damping_pct_peaks"]["1"] for row in cases.values()
           for study in row["physics"]["studies"].values())>6.0:
        out+=["At 1% damping at least one study exceeds 6.0. The 2% acceptance result depends on its "
              "damping assumption. Physical damping, connection flexibility and actual wheel load "
              "sharing remain unmeasured.",""]
    out+=["The evidence covers linear beam models, geometric checks and the documented configurations. "
          "Local stresses in welds, ribs and cutouts, fabrication sequence, fatigue, fail-safe access "
          "and full-scale validation remain open. Engineering release is false.",""]
    return out


def publish():
    from ..l4_delivery.schema import find_vendor_markers
    from .chronology import trace
    from .r2_geometry_checks import verify as extra_verify
    import re
    from .r2_worker import bundle_for
    lock_temp()
    serial=serialized_gate()
    history=trace()
    extra=extra_verify()
    write_doc("serial_history.json",history)
    tests=pytest_record()
    storage=storage_record()
    controls={key:validate_control(key) for key in ("smoke","control","compound")}
    cases={}
    for key in VEHICLES:
        print("Checking",key,flush=True)
        cases[key]=verify_case(key,publish=True)
    for rec in cases.values():
        check_engineering_release(rec)
    pilot=bundle_for("fish")
    ev=pilot.load("SubAsm_07_Splice_Bolts_J01",pilot.paths["SubAsm_07_Splice_Bolts_J01"])["evidence"]
    require(ev["interference"]["volume_mm3"]["vehicle"]==0. and len(ev["leaves"])==48,
            "missing 48-component pilot")
    controls["splice_pilot"]=dict(mates=ev["mate_count"],fixed_count=ev["fixed_count"],
                                   interference_mm3=ev["interference"]["volume_mm3"]["vehicle"],
                                   components=len(ev["leaves"]),engineering_release=False)
    write_doc("ansys_vs_m2.csv",physics_table(cases))
    write_doc("signed_buckling.csv",signed_table(cases))
    write_doc("dfm_joint_map.csv",dfm_table(cases))
    require(sum(r["solidworks"]["cache"]["hits"] for r in cases.values())>0,"template reuse unproven")
    page=inspection_page(cases)
    write_doc("R2_inspection.html",page)
    lines=(headline(cases)+design_section(cases,extra)+native_section(cases)+
           cad_section(cases,controls)+material_section()+verification_section(cases,tests,storage,history,serial)+
           gallery(cases))
    md="\n".join(lines)
    write_doc("R2_report.md",md)
    for link in re.findall(r"\]\(([^)]+)\)",md):
        if not link.startswith("https://"):
            require((DOCS/link).is_file() or link=="r2_flagships_evidence.json","bad link "+link)
    filenames=[p for p in DOCS.iterdir() if p.is_file() and p.suffix in (".json",".md",".xml",".csv",".html")
               and p.name!="r2_flagships_evidence.json"]
    pictures=list((DOCS/"screenshots").glob("*.png"))
    require(len(pictures)==20 and len({digest(p) for p in pictures})==20,"expected 20 unique views")
    require(sorted(re.findall(r'<img src="([^"]+)"',page))==
            sorted(p.relative_to(DOCS).as_posix() for p in pictures), "missing comparison image")
    for url in re.findall(r'<a href="([^"]+)"',page):
        if url.startswith("#"):
            require(f'id="{url[1:]}"' in page, "broken internal view link")
        else:
            require((DOCS/url).resolve().is_relative_to(DOCS) and
                    ((DOCS/url).is_file() or url=="r2_flagships_evidence.json"), "bad evidence link "+url)
    for p in filenames:
        require(not find_vendor_markers(p.read_text("utf8")), "vendor-specific delivery "+p.name)
        if p.suffix==".json":
            check_engineering_release(read(p))
    sources=[p for p in Path(__file__).parent.glob("*.py")]
    sources.append(Path(__file__).with_name("inspection.html"))
    engine=ROOT/"IntelligentDesignEngine"
    for module in ("m1_physics","mfg","elevation_v1"):
        sources.extend((engine/"deep_span"/module).glob("*.py"))
    sources.extend(engine/"tests"/(name+".py") for name in tests["files"])
    summary=dict(stage="R2-R2",additional_occt=extra,engineering_release=False,inspection_required=True,
                 status="native inspection complete, weld-access review open",vehicles=cases,
                 controls=controls,serial=serial,pytest=tests,
                 storage_checks=storage,
                 active_processes=[p for p in check_idle() if p["active"]],
                 file_hashes={p.relative_to(DOCS).as_posix():digest(p) for p in filenames+pictures},
                 source_hashes={p.relative_to(ROOT).as_posix():digest(p) for p in sources})
    check_engineering_release(summary)
    write_doc("r2_flagships_evidence.json",summary)
    print("Published",len(summary["file_hashes"]),"artifacts",DOCS,flush=True)


CAPTIONS=("Pure assembly, isometric","Pure assembly, front elevation",
          "Bridge and rails, isometric","Bridge and rails, front elevation",
          "Elbow flanges, ribs and fasteners","Ramp and tower doorway",
          "Web cuts and crossing plate","Lower ties and bottom bracing",
          "Double-flanged wheels on the HN200 rail","Tower landing, ladder and gate")

HINTS=(
    "Compare the inclined approaches, split truss modules and mirrored portal frames.",
    "Trace each ramp directly to the tower. The short horizontal landing box has been removed.",
    "Follow the dark track beneath the translucent concrete. The reference group is separate from the vehicle.",
    "C02 retains two inserts in the bridge crown. The concrete profile has a matching recess for each.",
    "Check the PL10 rib against the actual chord slope and the four M20 positions on the plate.",
    "Follow both yellow waist rails through the doorway. The landing kick plate returns to the ramp skirt.",
    "Check the crossing plate and the trimmed split web. C02 now has a wider first bay beyond the elbow.",
    "Look along the lower chord to the transverse tie and the two cut diagonal ends.",
    "Look along the track between the cheeks. Both wheel flanges straddle the running strip above the lower flange.",
    "Trace the stair landing to the ladder, the gate and the upper platform. These are the 1,500 mm towers.")



def inspection_page(rows):
    """Local comparison index. Each photograph links directly to the verified native pixels."""
    from .views import R2_VIEWS
    template=Path(__file__).with_name("inspection.html").read_text("utf8")
    tabs=("Pure iso","Elevation","Bridge iso","Bridge front","Flanges","Doorway",
          "Web node","Lower ties","Bogie","Hatch")
    nav,selectors,panels,files=[],[],[],[]
    overview,reviews=[],[]
    for i,(caption,tab) in enumerate(zip(CAPTIONS,tabs)):
        tag=f"{i+1:02d}"
        nav.append(f'<a href="#v{tag}"><span>{tag}</span>{tab}</a>')
        selectors.append(f'main:has(#v{tag}:target) nav a[href="#v{tag}"]')
        cards=[]
        for key in ("fish","custom"):
            v=rows[key]
            sw=v["solidworks"]
            shot=v["views"][i]
            require(shot["name"]==R2_VIEWS[i],"wrong inspection order")
            path=escape(shot["copy"])
            w,h=shot["size_px"]
            title=escape(v["vehicle"])
            if i<2:
                label=f'{sw["parts"]:,} parts · {sw["mate_count_pure"]:,} mates · {sw["sw_kg"]:,.3f} kg'
            elif i<4:
                label=(f'{len(sw["contacts"])} wheels · {sw["vehicle_vs_bridge_interference_mm3"]:.1f} mm³ '
                       f'vehicle interference · {len(sw["reference_overlaps"])} reference overlaps')
            else:
                focus=shot["camera"]["focus"]
                label=f'{escape(focus["focus"])} · {escape(focus["kind"])}'
            source="BridgeScene" if shot["camera"]["source"]==sw["scene"] else "Pure vehicle"
            if i==8:
                require(source=="BridgeScene","bogie image must include rail")
                label=f'{len(sw["contacts"])} seated wheels · max gap {max(abs(r["gap_mm"]) for r in sw["contacts"]):.3f} mm'
            cards.append(f'<article><div class="row"><h3>{title}</h3>'
                         f'<small>{w} × {h}</small></div><figure>'
                         f'<a href="{path}" target="_blank" rel="noopener"><img src="{path}" '
                         f'width="{w}" height="{h}" alt="{title}, {caption}"></a></figure>'
                         f'<div class="data"><span>{source}</span><span>{label}</span></div></article>')
        panels.append(f'<section class="view" id="v{tag}"><div class="row"><h2>{tag} · {caption}</h2>'
                      '<small>Select an image for the full-resolution PNG.</small></div>'
                      f'<p class="hint">{escape(HINTS[i])}</p><div class="pair">'+''.join(cards)+'</div></section>')
    for key in ("fish","custom"):
        v=rows[key]
        sw=v["solidworks"]
        p=v["physics"]
        native_peak=peak(v)
        name=NAMES[key]
        overview.append(f'<div class="metrics"><strong>{name}</strong><span>{sw["sw_kg"]/1000:.3f} t</span>'
                        f'<span>Peak at 2% <b>{native_peak:.3f}</b> / 6.000</span>'
                        f'<span>Clash <b>{sw["vehicle_vs_bridge_interference_mm3"]:.1f} mm³</b></span>'
                        f'<span>{len(sw["documents"])} assemblies</span></div>')
        one=max(s["damping_pct_peaks"]["1"] for s in p["studies"].values())
        reviews.append(f'<article><h3>{name}</h3><p>The minimum beam-axis angle is '
                       f'{p["min_weld_angle_deg"]:.2f}°. Inspect {p["dfm_joint_map"]["distinct_part_pairs"]} '
                       f'flagged part pairs against the 30° shop screen. At 1% damping the largest native peak '
                       f'is {one:.3f}. The 2% limit applies only to the assessed damping case.</p>'
                       f'<p>{max_open_mask(sw)} documents had an open warning mask. '
                       f'ForceRebuild3 returned {sw["rebuild_errors"]} errors and '
                       f'{sw["rebuild_warnings"]} warnings.</p></article>')
        paths=[("Pure assembly",sw["pure"]),("Bridge scene",sw["scene"]),("STEP",v["step"]["path"]),
               ("Grade library",sw["materials"]["database"])]
        block="".join(f'<small>{label}</small><code>{escape(p)}</code>' for label,p in paths)
        links=" · ".join(f'<a href="{escape(v["evidence_files"][k]["relative_path"])}">{label}</a>'
                         for k,label in [("occurrences","Cut list"),("mates_gaps","Mates and gaps"),
                                         ("sw_readback","Readback")])
        files.append(f'<article><h3>{escape(v["vehicle"])}</h3>{block}{links}</article>')
    for token,data in [("SELECTORS",",".join(selectors)),("NAV","".join(nav)),("VIEWS","".join(panels)),
                       ("FILES","".join(files)),("OVERVIEW","".join(overview)),("REVIEWS","".join(reviews))]:
        require(template.count("@@"+token+"@@")==1,"inspection template "+token)
        template=template.replace("@@"+token+"@@",data)
    return template


def gallery(rows):
    """Use only the native, pixel-verified PNGs. Link each preview to the full-size local file."""
    lines=["## Native inspection views","",
           "Select a view to open the full-resolution PNG. The originals and pixel dimensions "
           "are listed with the corresponding assembly above.","",
           "| Detail | M1 | C02 |","|---|---|---|"]
    for number,caption in enumerate(CAPTIONS):
        row=[f"{number+1:02d} · {caption}"]
        for key,short in (("fish","M1"),("custom","C02")):
            path=rows[key]["views"][number]["copy"]
            row.append(f"[![{short} {caption}]({path})]({path})")
        lines.append("| "+" | ".join(row)+" |")
    return lines+[""]


if __name__=="__main__":
    publish()
