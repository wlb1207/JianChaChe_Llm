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


def selection_table(info):
    path=Path(info["location"])
    require(digest(path)==info["sha256"], "screen log changed")
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    columns=("kg","peak","rail_kn","seat_kn","wheel_kn","stress_mpa","peak_util","live_arm",
             "live_bay","k_nom","k_105","k_park")
    writer.writerow(["row","used_in_r2","physics_sha256","preliminary_failures",*columns,
                     "screen_hz","recipe","engineering_release"])
    lines=path.read_text("utf8").splitlines()
    for index,row in enumerate((json.loads(s) for s in lines if s.strip()),1):
        require(row["engineering_release"] is False,"prohibited candidate status")
        writer.writerow([index,index==info["selected_row"],row["physics"]," ".join(row["failures"]),
                         *(row[k] for k in columns)," ".join(map(str,row["freq"])),
                         " ".join(row["recipe"]),False])
    return buf.getvalue()


def pct(value):
    return f"{value:.6f}" if value>=.0001 else f"{value:.5g}"


def native_section(rows):
    lines=[
        "## Native verification",
        "",
        "Both models use the locked R1 geometry and net cut inventory. Each full deck solves "
        "216 signed static cases and 216 prestressed buckling states, with 36 walking and 12 braking "
        "modes. The absolute percentage difference is 100 × |M2 / native − 1|. "
        "[Full precision for each comparison](ansys_vs_m2.csv) is retained.",
        "",
        "### Matched cross-code benchmark",
        "",
        "The following results use the same integrated hollow-section properties in both solvers. "
        "BEAM188 uses quadratic interpolation and the original per-beam density multiplier. "
        "The ASEC inputs are computed from the original HREC width, height and uniform wall. "
        "They include net area, both bending inertias and the thin-wall torsion constant. "
        "The native deck keeps the material modulus and Poisson ratio, sets kGA to GA/2 in each "
        "direction and uses an unstressed linear modal basis. ANSYS retains its distributed mass matrix. "
        "M2 lumps member mass at its ends. The peak uses the larger response from the two landings "
        "and the Y and Z directions. A separate diagnostic recomputes the response from the "
        "first 18 binary modes on M2’s grid.",
        "",
        "Normal stress comes from axial force and both bending moments at each end of every native beam, "
        "using the hollow section moduli and all four corner combinations. "
        "The critical multiplier is the lowest positive native buckling root over all signed cases. "
        "The full list of signed comparisons is stored with each run.",
        "",
        "| Quantity | M1 M2 | M1 native | Δ % | C02 M2 | C02 native | Δ % | Limit % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for key,label in LABELS.items():
        a,b=[v["physics"]["studies"]["integrated"]["paired"][key] for v in rows.values()]
        lines.append(f"| {label} | {a['m2']:.9f} | {a['native']:.9f} | {pct(a['error_pct'])} | "
                     f"{b['m2']:.9f} | {b['native']:.9f} | {pct(b['error_pct'])} | < {a['limit_pct']:g} |")
    lines+=["","### Driving frequencies and directional response","",
            "These values are the R1 frequency-response metric at 2% damping. The main comparison "
            "uses the native 36-mode sweep. The two right-hand columns also evaluate the saved native "
            "modes on M2’s own grid. The M1 peak is at the lower band edge. The C02 peak lies near "
            "the third mode.","",
            "| Vehicle | Axis | M2 peak | Drive Hz | Native peak | Drive Hz | Landing | Native 18 on M2 grid | Native 36 on M2 grid |",
            "|---|---|---:|---:|---:|---:|---|---:|---:|"]
    for v in rows.values():
        p=v["physics"]
        study=p["studies"]["integrated"]
        for axis in "ZY":
            m2,native=p["metrics"]["frf"][axis],study["directional_peaks"][axis]
            grid=study["modal_grid"]
            lines.append(f"| {v['vehicle']} | {axis} | {m2['acc']:.9f} | {m2['drive']:.6f} | "
                         f"{native['acc']:.9f} | {native['hz']:.6f} | {native['side']} | "
                         f"{grid['18'][axis]['acc']:.9f} | {grid['36'][axis]['acc']:.9f} |")
    lines+=["","### Buckling by signed case","",
            "The design comparison uses the minimum positive root over the 216 cases in each solver. "
            "The [state-by-state comparison](signed_buckling.csv) also pairs roots from the same load "
            "and settlement. Both governing multipliers agree to within 6%. "
            "Individual non-governing states have larger differences.","",
            "| Vehicle | M2 controlling state | Native controlling state | Highest same-state Δ % | Cases ≥ 10% |",
            "|---|---|---|---:|---:|"]
    for v in rows.values():
        result=v["physics"]["studies"]["integrated"]["buckling"]
        lines.append(f"| {v['vehicle']} | `{result['m2_min']['state']}` | `{result['native_min']['state']}` | "
                     f"{result['max_error']['error_pct']:.7f} | {len(result['outside_10_pct'])} |")
    lines+=["","For M1, opposite settlements of the same load combination give nearly identical "
            "minimum roots. For C02, the following non-governing states exceed 10% and remain open.","",
            "| State | M2 | Native | Δ % |","|---|---:|---:|---:|"]
    for r in rows["custom"]["physics"]["studies"]["integrated"]["buckling"]["outside_10_pct"]:
        lines.append(f"| `{r['state']}` | {r['m2']:.8f} | {r['native']:.8f} | {r['error_pct']:.8f} |")
    lines+=["","### Sensitivity to assumed damping","",
            "The R1 gate specifies 2% damping. These are the 36-mode maxima across both axes "
            "and both landings over 1.35–3.30 Hz for the same native integrated sections.","",
            "| Vehicle | 1% | 2% (gate) | 3% | Density cards |",
            "|---|---:|---:|---:|---:|"]
    for v in rows.values():
        record=v["physics"]["studies"]["integrated"]
        d=record["damping_pct_peaks"]
        lines.append(f"| {v['vehicle']} | {d['1']:.8f} | {d['2']:.8f} | {d['3']:.8f} | "
                     f"{record['material_cards']} |")
    lines+=["","C02 exceeds 6.0 at 1% damping. Actual damping needs measurement before any "
            "operational conclusion can be drawn. The comparison uses the original 2% requirement.",
            "",
            "The offline verifier regenerates the deck bytes from R1, checks the density card assignments "
            "and load cases against the retained solver input, and reconstructs the comparison from "
            "the RST extraction records and the native MTOT,X output.",
            "","### Geometric-section checks and diagnostic history","",
            "The original HREC calculation retains the native section mesh, rated prestress and the solver’s "
            "section stiffnesses. The independent cubic HREC study uses a linear modal basis and GA/2 shear. "
            "These results are reported separately because the response at the lower band edge is sensitive "
            "to small shifts of the second mode. A successful property-level comparison leaves any HREC "
            "difference open for engineering review.","",
            "| Vehicle | Study | f₂ Hz | Peak | Δ % | λcr | Exit | Errors | Warnings | Archived | Pending | Failed comparisons |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    labels={"native":"HREC, rated","paired":"HREC, cubic","integrated":"RHS integrals"}
    for key,v in rows.items():
        short="M1" if key=="fish" else "C02"
        for tag,r in v["physics"]["studies"].items():
            metrics=r["paired"]
            log=r["log"]
            failed=", ".join(r["failed_comparisons"]) or "None"
            lines.append(f"| {short} | [{labels[tag]}]({key}_{tag}.json) | "
                         f"{metrics['f2']['native']:.8f} | {metrics['peak']['native']:.8f} | "
                         f"{metrics['peak']['error_pct']:.6f} | {metrics['lambda_cr']['native']:.8f} | "
                         f"{log['exit_code']} | {log['error_count']} | {log['warning_count']} | "
                         f"{len(r['archive']['files'])} | {r['archive']['pending']} | {failed} |")
    bad=rows["custom"]["physics"]["rejected_cubic"]
    lines+=["",f"The [C02 cubic diagnostic](custom_cubic_rejected.json) exited {bad['exit_code']} "
            f"with {bad['error_count']} errors and {bad['err_messages']} warnings about a coefficient "
            "ratio exceeding 10⁸. The standard solver check rejected that study. Its completed binary results "
            "and the unchanged logs were retained for traceability. It contributes no acceptance metrics.",
            "",
            "The v18 command layout is documented in the "
            "[section data reference](https://www.mm.bme.hu/~gyebro/files/ans_help_v182/ans_cmd/Hlp_C_SECDATA.html) "
            "and the [section shear controls](https://www.mm.bme.hu/~gyebro/files/ans_help_v182/ans_cmd/Hlp_C_SECCONTROL.html). "
            "The local 18.0 executable, decks, counts, RST hashes and WLB receipts provide the execution evidence.","",
        "The [M1 modal projection](fish_projections.json) and [C02 modal projection](custom_projections.json) "
        "evaluate the original native eigenvectors on the M2 stiffness and mass matrices. These diagnostics "
        "do not adjust any native frequency, mode shape or comparison value.",
            ""]
    for key,v in rows.items():
        lines+=[f"**{v['vehicle']}**",""]
        for tag,r in v["physics"]["studies"].items():
            lines.append(f"- {labels[tag]} at `{r['folder']}`")
        lines.append("")
    return lines



def publish():
    from ..l4_delivery.schema import find_vendor_markers
    from .chronology import trace
    import re
    from .r2_worker import bundle_for
    lock_temp()
    serial=serialized_gate()
    history=trace()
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
    write_doc("C02_candidate_screen.csv",selection_table(cases["custom"]["physics"]["screen"]))
    page=inspection_page(cases)
    write_doc("R2_inspection.html",page)
    lines=["# R2 · Two bridge inspection vehicles","",
           "**For native inspection only. Engineering release is false.**","",
           "The two selected designs pass R1 geometry and the signed M2 structural gates. "
           "Both pass the native matched hollow-section-property benchmark. The separate geometric "
           "HREC model exceeds the 5% M1 broadband agreement target. That discrepancy and the DFM "
           "angle flags remain open. The C02 cubic sensitivity run was rejected and is identified below.","",
           "[Compare the 20 native views](R2_inspection.html) · "
           "[Machine-readable evidence](r2_flagships_evidence.json) · "
           "[All native comparisons](ansys_vs_m2.csv)",""]
    lines+=design_section(cases)+native_section(cases)+cad_section(cases,controls)+issues(cases,tests,storage)
    lines+=["### Storage and processes","",
            "All accepted cases exited with zero errors and zero warnings. Each archived binary was "
            "hash-checked and read back at its original path. The WLB queue is empty. "
            "The private CAD sessions have exited. No active native solver or CAD application remains.",""]
    rows=history["intervals"]
    attempts=sum(1 for r in rows if r.get("completed") is False)
    superseded=sum(r.get("delivered") is False for r in rows)
    lines+=[f"The [serial evidence ledger](serial_history.json) records {history['archive_files']} "
            f"large solver files ({history['archive_bytes']:,} bytes), including retained diagnostics. "
            f"The last ANSYS archive receipt was written at {rows[7]['end_utc']}. The first CAD "
            f"worker checked the empty queue at {rows[8]['start_utc']}. The ledger checks the "
            "order of OCCT and solver artifact timestamps together with the CAD start gates and "
            f"private process exits. It includes {attempts} interrupted or rejected CAD attempts, "
            "separate from the completed sessions. Solver file timestamps bound the evidence "
            "intervals and are not exact process launch times.",""]
    if superseded:
        lines+=[f"The ledger also identifies {superseded} completed export session(s) whose results "
                "were superseded. The first M1 framing trial used unprojected coordinates and view 09 "
                "was blank. The first C02 tower view left two pixels above the guardrail. "
                "The delivered views were recaptured in camera coordinates with more headroom "
                "for the compact tower. Each PNG was "
                "checked pixel by pixel against its native viewport capture.",""]
    if "external_observations" in history["logs"]["custom"]:
        observed=history["logs"]["custom"]["external_observations"]["record"]
        ids=", ".join(str(i["pid"]) for i in observed["instances"] if not i["owned"])
        lines+=[f"During the C02 build, additional SolidWorks processes were observed (PIDs {ids}). "
                "The R2 worker did not launch or close them. The longer-lived session displayed "
                "the M1 assembly. The worker continued only with C02. The serial ledger includes "
                "a separate Windows exit observation for the private C02 process. No solver or "
                "OCCT run was started during CAD work.",""]
    dead=[p for p in serial["processes"] if not p["active"]]
    if dead:
        lines+=["The Windows process snapshot retains terminated objects. Each has a signaled wait "
                "handle and zero threads. Their PIDs are "+", ".join(str(p["pid"]) for p in dead)+".",""]
    lines+=gallery(cases)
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
    sources.extend([ROOT/"IntelligentDesignEngine/deep_span/m1_physics/native.py",
                    ROOT/"IntelligentDesignEngine/tests/test_m4_cad_sw.py",
                    ROOT/"IntelligentDesignEngine/tests/test_r2_flagships.py"])
    summary=dict(stage="R2",engineering_release=False,inspection_required=True,
                 status="native inspection package with open engineering items",vehicles=cases,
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
          "Portal, wheel and axle","Tower landing, ladder and gate")


def inspection_page(rows):
    """Local comparison index. Each photograph links directly to the verified native pixels."""
    from .views import R2_VIEWS
    template=Path(__file__).with_name("inspection.html").read_text("utf8")
    tabs=("Pure iso","Elevation","Bridge iso","Bridge front","Flanges","Doorway",
          "Web node","Lower ties","Bogie","Hatch")
    nav,selectors,panels,files=[],[],[],[]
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
            cards.append(f'<article><div class="row"><h3>{title}</h3>'
                         f'<small>{w} × {h}</small></div><figure>'
                         f'<a href="{path}" target="_blank" rel="noopener"><img src="{path}" '
                         f'width="{w}" height="{h}" alt="{title}, {caption}"></a></figure>'
                         f'<div class="data">{label}</div></article>')
        panels.append(f'<section class="view" id="v{tag}"><div class="row"><h2>{tag} · {caption}</h2>'
                      '<small>Select an image for the full-resolution PNG.</small></div>'
                      '<div class="pair">'+''.join(cards)+'</div></section>')
    for key in ("fish","custom"):
        v=rows[key]
        sw=v["solidworks"]
        paths=[("Pure assembly",sw["pure"]),("Bridge scene",sw["scene"]),("STEP",v["step"]["path"])]
        block="".join(f'<small>{label}</small><code>{escape(p)}</code>' for label,p in paths)
        links=" · ".join(f'<a href="{escape(v["evidence_files"][k]["relative_path"])}">{label}</a>'
                         for k,label in [("occurrences","Cut list"),("mates_gaps","Mates and gaps"),
                                         ("sw_readback","Readback")])
        files.append(f'<article><h3>{escape(v["vehicle"])}</h3>{block}{links}</article>')
    for token,data in [("SELECTORS",",".join(selectors)),("NAV","".join(nav)),("VIEWS","".join(panels)),
                       ("FILES","".join(files))]:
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


def design_section(rows):
    p=rows["custom"]["physics"]
    raw=p["raw_seed"]
    q=raw["metrics"]
    tuned=p["metrics"]
    screen=p["screen"]
    return [
        "## R1 design selection","",
        "M1 retains the insulated 6082-T6 walkway. The C02 raw seed and the selected Level 3 design "
        "share the same bridge polygon, obstacles and locked interface. The four rail centres "
        "are at −8,515, −3,325, 1,865 and 7,055 mm in the R1 frame. "
        "All three C02 web zones use in-plane X bracing. The selected design uses spatial stays, "
        "the steel walkway, lower and sway bracing and zero added ballast.","",
        "C02 has a nominal span parameter of 38,000 mm. Its eight-vertex outer contour covers "
        "30,450 mm in X, from -15,125 to +15,325 mm after the original +730 mm translation. "
        "The supplied R1 section is an exterior prism. It contains no inferred internal cells. "
        "R1 includes two offset obstacle contours and the two original rectangles. They are "
        "preserved as four reference occurrences. Their ownership requires review before release.","",
        "| C02 | Peak | Minimum rail kN | Minimum seat kN | Mass kg |",
        "|---|---:|---:|---:|---:|",
        f"| [Raw R1 seed](raw_m2.json) | {q['peak']:.9f} | {q['rail_kn']:.9f} | {q['seat_kn']:.9f} | {q['kg']:.6f} |",
        f"| [Selected R1](custom_m2.json) | {tuned['peak']:.9f} | {tuned['rail_kn']:.9f} | "
        f"{tuned['seat_kn']:.9f} | {tuned['kg']:.6f} |","",
        f"The selected design adds {tuned['kg']-q['kg']:.3f} kg "
        f"({100*(tuned['kg']/q['kg']-1.):.3f}%) and reduces the 2% peak by "
        f"{100*(1.-tuned['peak']/q['peak']):.3f}%. Both minimum reactions change sign.","",
        f"The existing champion table contained no C02 entry. The first available search recipe "
        f"produced a peak of {screen['initial']['peak']:.9f}. The selected recipe is record "
        f"{screen['selected_row']} of [the {screen['records']} preliminary screening records](C02_candidate_screen.csv). "
        f"{screen['preliminary_clear']} rows cleared that preliminary screen. Rows "
        +", ".join(map(str,screen["preliminary_lower_mass_and_peak"]))+
        " had lower preliminary mass and peak. Only the selected C02 recipe advanced through "
        "the full combination of signed geometric stiffness, OCCT, ANSYS and SolidWorks checks. "
        "Those other rows remain unqualified. This stage establishes feasibility without a claim of optimality.","",
        "`"+" → ".join(p["recipe"])+"`","",
        "| R1 check | M1 | C02 raw | C02 selected |","|---|---:|---:|---:|",
        *[f"| {label} | {rows['fish']['physics']['metrics'][k]:.8f} | "
          f"{q[k]:.8f} | {tuned[k]:.8f} |" for label,k in (("Peak normal stress, MPa","stress_mpa"),
          ("Peak utilization","peak_util"),("Arm ratio","live_arm"),
          ("Bay ratio","live_bay"),("Nominal overturning factor","k_nom"),("105% factor","k_105"),
          ("Parked factor","k_park"),("Consistent K_G multiplier","lambda_cr"))],"",
        "See [M1 mechanics and DFM](fish_m2.json), [C02 mechanics and DFM](custom_m2.json), "
        "[M1 STEP readback](fish_occt.json) and [C02 STEP readback](custom_occt.json).",""]


def cad_section(rows, controls):
    lines=["## SolidWorks 2018 SP0 readback","",
           "The pure assembly contains only vehicle inventory. The bridge scene has two children. "
           "The BOM-excluded reference module is fixed and the exact pure assembly is mated to it. "
           "All direct components are checked for their fixed flag, fully constrained status, path and pose. "
           "For a nested occurrence, v26 reports the fixed status of the root branch when queried "
           "from the root. The audit records that inherited flag and checks the individual fixed flag "
           "again in the direct owning document. Each document has one fixed datum. "
           "Each document is closed, reopened from disk, then subjected to `ForceRebuild3(False)` "
           "and a feature-tree check. The mate record matches native feature types and endpoints "
           "to successful AddMate5 calls. In the tables below, an OpenDoc6 mask of 32 means "
           "[swFileLoadWarning_NeedsRegen](https://help.solidworks.com/2018/english/api/swconst/"
           "SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swFileLoadWarning_e.html?id=2.10.1.323). "
           "This file-load request remains visible separately from "
           "the post-rebuild feature errors and warnings. The final regeneration status is checked "
           "with `IModelDocExtension.NeedsRebuild2` on each production assembly.","",
           "The smoke fixture reproduced load mask 32 in six isolated trials, including a normal "
           "save and a save with the rebuild mark. In each trial the rebuild request changed from "
           "1 to 0 after regeneration. Save masks and feature warnings were checked separately.","",
           "The detector traverses leaf bodies with `TreatSubAssembliesAsComponents = False` and "
           "coincidences excluded. It includes hidden bodies. Every pair is classified and retained. "
           "The R1 end-gap audit uses native poses, measured cut planes and the nominal section profiles. "
           "The interference detector measures positive intersection volume separately.","",
           f"The SMOKE_3 control read {controls['smoke']['volume_mm3']:.9f} mm³. "
           f"The deliberate 80 × 50 × 2 mm overlap read {controls['control']['volume_mm3']:.9f} mm³. "
           "A third witness has independent end slopes (0.25, −0.38) and (−0.42, 0.18). "
           f"Its hollow stock read {next(iter(controls['compound']['native_templates'].values()))['volume_mm3']:.6f} mm³ "
           "against 390,000 mm³.","",
           "| Measure | M1 | C02 |","|---|---:|---:|"]
    for label,field,fmt in (
        ("Vehicle leaves","parts","d"),("Reference leaves","references","d"),
        ("Unique vehicle SLDPRTs","vehicle_part_files","d"),
        ("Pure subassemblies, all depths","vehicle_subassemblies","d"),
        ("Pure tree AddMate5 features","mate_count_pure","d"),
        ("Additional reference mates","reference_mates","d"),
        ("Additional scene mates","direct_scene_mates","d"),
        ("Complete scene tree mates","mate_count_scene","d"),
        ("Rebuild errors","rebuild_errors","d"),("Rebuild warnings","rebuild_warnings","d"),
        ("Pure self-interference mm³","pure_self_interference_mm3",".6f"),
        ("Vehicle against bridge / rails mm³","vehicle_vs_bridge_interference_mm3",".6f"),
        ("Largest posed R1 end gap mm","max_gap_mm",".10g"),
        ("Largest origin drift mm","max_translation_mm",".8g"),
        ("Largest world bound drift mm","max_extent_error_mm",".8g"),
        ("Largest template volume relative error","max_volume_relative_error",".8g"),
        ("Largest native cap residual mm","max_cap_residual_mm",".8g"),
        ("SolidWorks mass kg","sw_kg",".9f"),("R1 net kg","cut_mass_kg",".9f")):
        lines.append("| "+label+" | "+" | ".join(format(v["solidworks"][field],fmt)
                                                for v in rows.values())+" |")
    for key,v in rows.items():
        sw,p=v["solidworks"],v["physics"]
        ss=p["r1"]
        maxseat=max(abs(c["gap_mm"]) for c in sw["contacts"])
        maxcenter=max(abs(c["transverse_offset_mm"]) for c in sw["contacts"])
        hangers=sw["hanger_seats"]
        gap=max(max(abs(c["soffit_gap_mm"]),abs(c["top_flange_gap_mm"])) for c in hangers)
        types=", ".join(f"{name} {n}" for name,n in sorted(sw["mate_types_pure"].items()))
        inventory=sw["inventory"]
        planes=sw["end_planes"]
        transport=sw["transport"]
        lengths=", ".join(f"{d:,.3f}" for d in transport["segment_extents_mm"])
        spans=", ".join(f"{d:,.3f}" for name,d in sorted(inventory["direct_member_span_x_mm"].items())
                        if "MainSpan" in name)
        lines+=["",f"### {v['vehicle']}","",f"- Pure vehicle `{sw['pure']}`",
                f"- Bridge scene `{sw['scene']}`",f"- Vehicle STEP `{v['step']['path']}`",
                f"- [All parts, poses and native feature receipts]({v['vehicle']}_sw_readback.json)",
                f"- [Each R1 cut, owner, occurrence path and STEP comparison]({v['vehicle']}_occurrences.csv)",
                f"- [Mate tree and R1 contact groups]({v['vehicle']}_mates_gaps.json)","",
                f"The {len(sw['pure_root_children'])} root modules contain {sw['parts']} R1 parts once each. "
                f"The vehicle mate inventory is {types}. "
                f"All {len(sw['contacts'])} wheels match the native running strips within "
                f"{maxseat:.8g} mm vertically and {maxcenter:.8g} mm transversely. "
                "The 3,700 mm reference section uses 0.65 component transparency. "
                f"All {len(hangers)} sole plates lie fully under the flat segment of the R1 soffit. "
                f"The smallest transverse and longitudinal edge margins are "
                f"{min(r['transverse_margin_mm'] for r in hangers):.3f} and "
                f"{min(r['longitudinal_margin_mm'] for r in hangers):.3f} mm. "
                f"The largest vertical gap at a sole, above or below, is {gap:.6g} mm.","",
                f"R1 transport envelopes from left to right measure {lengths} mm. The horizontal "
                f"subassemblies alone span {spans} mm in X across their direct members. "
                f"The maximum stock member length is {transport['maximum_member_length_mm']:.3f} mm. "
                f"The cut list contains {transport['coaxial_fasteners']} coaxial fastener stacks. "
                "The transport check covers inventory and extents. A removal sequence has not been simulated.","",
                f"The R1 loaded-clearance calculation covers {p['clearance']['cases']} states including "
                f"the unloaded geometry. Its lower bounds are "
                f"{p['clearance']['certified_lower_mm']['truck']:.5f} mm at the truck and "
                f"{p['clearance']['certified_lower_mm']['structure']:.5f} mm for the structure. "
                "These come from the M2 displacements. Native CAD interference uses the unloaded pose.","",
                f"The largest SolidWorks versus OCCT volume difference across all "
                f"{inventory['total']} occurrences was {inventory['step_max_volume_relative_error']:.9g} "
                f"relative. The largest world extent difference was {inventory['step_max_extent_error_mm']:.9g} mm. "
                f"The sum of individual native vehicle masses is {inventory['sum_native_vehicle_kg']:.9f} kg. "
                f"The STEP inventory sums to {inventory['sum_step_vehicle_kg']:.9f} kg.","",
                f"A second cold load measured all {planes['face_count']} R1 end planes, including "
                f"square ends. {planes['nonparallel_members']} of {planes['occurrences']} members have "
                f"nonparallel end faces. The largest normal offset at an inner or outer profile vertex "
                f"was {planes['max_vertex_error_mm']:.10g} mm. The number with two nonzero local slope "
                f"components was {planes['two_local_slope_members']}. The compound-cut witness exercises "
                "both local slope components on each end.","",
                f"Nominal R1 end gap {ss['ends']['max_end_gap_mm']:.10g} mm over "
                f"{ss['ends']['end_checks']} groups. Minimum post spacing "
                f"{ss['artifacts']['min_post_spacing_mm']:.3f} mm. "
                "The audit returned zero clashes, illegal CERIG links and hollow-to-solid substitutions. "
                "The reimported OCCT vehicle is a single connected component with zero internal and bridge volume.",""]
        ref=sw["reference_overlaps"]
        proposed=", ".join(f"{x:,.3f}" for x in p["dfm_proposed_splices_mm"])
        lines+=["The independent DFM routine proposes transport splits at X = "+proposed+
                " mm from the moment envelope. Only the R1 physical flange stations below "
                "define the actual assembly breaks. At each station the two adjacent modules "
                "each own four flanges and eight ribs. A separate child owns the sixteen "
                "M20 stacks. The audit transforms the two sets of 22 mm bore centres into "
                "the native rail frame and compares each to the 20 mm shank axis. Seating "
                "uses the X extents of the flange, ribs, head and nut. The two error columns "
                "take the larger measurement from the pure and bridge documents.","",
                "| Joint | X mm | Left owner | Right owner | M20 stacks | Seat Δ mm | Axis Δ mm |",
                "|---|---:|---|---|---:|---:|---:|"]
        for j,s in zip(sw["splices"]["pure"],sw["splices"]["scene"]):
            left,right = [side["owner"] for side in j["sides"]]
            lines.append(f"| {j['module']} | {j['x_mm']:.6f} | {left} | {right} | {j['stacks']} | "
                         f"{max(j['max_seat_error_mm'],s['max_seat_error_mm']):.6g} | "
                         f"{max(j['max_bore_offset_mm'],s['max_bore_offset_mm']):.6g} |")
        lines.append("")
        if ref:
            lines+= [f"The full scene detector also returned **{len(ref)} reference-only intersections**, "
                     f"totalling {sum(r['volume_mm3'] for r in ref):.6f} mm³. These remain in the scene "
                     "and the pair ledger. The locked R1 contour inventory is preserved. "
                     "The total includes overlapping reference solids and must not be treated as vehicle "
                     "interference or as a zero-intersection scene.",""]
        comparison=sw["reference_comparison"]
        if comparison["analytic_pairs"]:
            lines+=["An independent check clips each R1 section polygon to the corresponding "
                    "rectangular obstacle and multiplies the intersecting area by 3,700 mm. "
                    "The volumes below apply to each pair. Summing them counts shared regions "
                    "more than once.","",
                    "| R1 reference pair | Section calculation mm³ | Reference assembly mm³ | Scene mm³ | Agreement |",
                    "|---|---:|---:|---:|---|"]
            for pair in comparison["analytic_pairs"]:
                lines.append(f"| {' / '.join(pair['ids'])} | {pair['analytic_mm3']:.4f} | "
                             f"{pair['reference_mm3']:.4f} | {pair['scene_mm3']:.4f} | "
                             f"{'Yes' if pair['agrees'] else 'Review'} |")
            lines.append("")
        lines+=["| Saved assembly | Children | Direct parts | Fixed | Fully constrained | Mates | Errors / warnings | Open / save masks |",
                "|---|---|---:|---:|---:|---:|---:|---:|"]
        for d in sw["documents"]:
            children=", ".join(d["children"]) or "—"
            lines.append(f"| {d['name']} | {children} | {d['parts']} | {d['fixed']} | "
                         f"{d['fully_constrained']} | {d['count']} | {d['errors']} / {d['warnings']} | "
                         f"{d['file_open_mask']} / {d['file_save_mask']} |")
        lines+=["","#### Native view exports","",
                "| PNG copy | Pixels | Original export |","|---|---:|---|"]
        for image in v["views"]:
            size=" × ".join(map(str,image["size_px"]))
            lines.append(f"| [{image['name']}]({image['copy']}) | {size} | `{image['png']}` |")
    return lines+[""]


def issues(rows, tests, storage):
    lines=["## Inspection items","",
           "The DFM angle screen remains open. The R1 geometry models end flanges and fasteners, "
           "and an acute bar-axis angle can occur at a bolted transition. The angle screen alone "
           "does not qualify weld access, fabrication sequence or the connection. "
           "The [joint map](dfm_joint_map.csv) lists every flagged pair, unrounded angles, coordinates "
           "and both part paths in the reopened pure assembly. Coordinates are in the R1 rail frame. "
           "Beam indices start at zero and node numbers start at one. Each angle was recomputed from "
           "the member ends in the native graph. Adjacent mesh elements can flag the same two parts.","",
           "| Vehicle | Flagged FE pairs | Distinct part pairs | Flags at transport stations |",
           "|---|---:|---:|---:|"]
    for v in rows.values():
        d=v["physics"]["dfm_joint_map"]
        lines.append(f"| {v['vehicle']} | {d['fe_pairs']} | {d['distinct_part_pairs']} | "
                     f"{d['at_transport_station']} |")
    lines+=["","For M1, inspect the bolted chord changes at X = −10,260, −8,550, 9,650 and "
            "11,360 mm. For C02, the smallest angles occur at the two X-brace crossings at "
            "(−8,710, −2,020, ±650) mm. View 07 shows the positive-Z crossing. The other C02 flags "
            "occur between diagonals and chords.","",
           "| Vehicle | Joint | Access angle (degrees, grouped) | Occurrences |",
           "|---|---|---:|---:|"]
    from collections import Counter
    for key,v in rows.items():
        angles=Counter((" / ".join(sorted((a["kind_i"],a["kind_j"]))),round(a["weld_access_angle_deg"],7))
                       for a in v["physics"]["dfm_acute"])
        for (k,angle),count in sorted(angles.items(),key=lambda r:r[0][1]):
            lines.append(f"| {v['vehicle']} | {k} | {angle:.7f} | {count} |")
    lines+=["","The maximum wall thickness ratio equals the 2.5 limit on both vehicles. All "
            f"{rows['fish']['physics']['dissimilar_material_checks']} M1 steel-to-aluminium interface "
            "checks met the R1 insulation callout, bolt pitch and end plate clearance conditions. "
            "This is a design check. Actual isolation and installation require inspection.","",
            "The scene geometry is for inspection. Rigid mates and a wheel contact check do not "
            "establish articulation, installed wheel load sharing or operational safety. "
            "Review joint access, the independent HREC broadband difference, reference contour ownership "
            "and the native assembly trees before any follow-on work.","",
            "## Verification","",
            f"The [pytest run](pytest.xml) passed {tests['passed']} with zero skipped and zero failures. "
            +", ".join(f"`{k}` {v}" for k,v in sorted(tests["files"].items()))+".","",
            "The additional [offline storage checks](storage_checks.json) recorded "
            + " and ".join(f"{storage[k]['passed']}/{storage[k]['total']} for `{k}`"
                           for k in ("archive_checks","storage_entry_checks"))+".",""]
    entries=storage["storage_entry_checks"]
    if entries["failed_tests"]:
        lines+=["The repository inventory check flagged "
                +" and ".join(f"`{p}`" for p in entries["flagged_sha256"])+". "
                "These files predate the work and remain outside the R2 write scope.",""]
        if set(storage["authoritative_recheck"].values()) & set(entries["flagged_sha256"].values()):
            lines+=["The published recheck copy has the same SHA-256 as its source.",""]
    lines+=[
            "The offline replay entry is `IntelligentDesignEngine/deep_span/m4_cad_sw/run_m4_cad_sw_verify.py --offline`. "
            "It reads saved evidence and checks file hashes, signed states, R1, assembly constraints, "
            "interference classifications, wheel contacts and lossless PNG copies without launching native software.","",
            "Engineering release remains false. R3 awaits inspection. No WPF, Wave 1 or Step 2.1 reruns were performed.",""]
    return lines


if __name__=="__main__":
    publish()
