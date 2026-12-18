"""Portable, solver-free command-stream evidence for Wave 2B."""
import hashlib
import json
from collections import Counter
from itertools import product
from pathlib import Path

from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
from design_space_contract import parameters
from dynamic_case_registry import OPTIONS, _params


END_NODES = "NSLE,S,POS,1\nNSLE,A,POS,2\nCM,ND_BEAM_ALL,NODE"
LEGACY_NODES = "NSLE,S\nCM,ND_BEAM_ALL,NODE"


def archived_text(commands, *, legacy_nodes=True):
    """Read-only reconstruction of the pre-2C node component for sealed hashes.

    Never use this representation for execution. Independent RST replay
    checks physical I/J attachments on each archived analysis.
    """
    if commands.count(END_NODES) != 1 or LEGACY_NODES in commands:
        raise ValueError("Unexpected beam component definition")
    # Historical diagonal walls were assigned to the opposite sides.
    # Rebuild that exact serialization only for comparison with sealed inputs.
    lines = commands.split("\n")
    for number in (21,22,23):
        label=f"SECTYPE,{number},BEAM,HREC"
        if number==23 and label not in lines:
            continue
        if lines.count(label)!=1:
            raise ValueError("Unexpected diagonal declarations")
        i=lines.index(label)+1
        cmd,w1,w2,t1,t2,t3,t4=lines[i].split(",")
        if cmd!="SECDATA" or float(w2)!=50. or t1!=t2 or t3!=t4 or abs(float(t1)*50-float(w1)*float(t3))>1.e-6:
            raise ValueError("Unexpected projected diagonal")
        if number==23:
            wall=str(float(t3))
            lines[i]=f"SECDATA,{w1},50,{wall},{wall},{t1},{t2}"
        else:
            t,c=f"{float(t3):.3f}",f"{float(t1):.3f}"
            lines[i]=f"SECDATA,{float(w1):.3f},50.000,{t},{t},{c},{c}"
    old="\n".join(lines)
    return old.replace(END_NODES, LEGACY_NODES) if legacy_nodes else old


def macro_proof(params, *, historical=False, grid_scan=False):
    """Audit the emitted beam connectivity as well as the requested parameters."""
    text, m = render_apdl_macro(params, _historical_2b_grid=historical and grid_scan)
    stream = (archived_text(text) if historical else text).encode("ascii")
    pins = [m["x_pin_l_mm"], m["x_pin_r_mm"]]
    # audit_beams has already verified one drop at each end of both sets of rungs.
    links = 4*len(m["stair_mapping"]["rung_xy_left_mm"])
    if (m["p12_backward_segments"] or not m["chord_guard"]["ok"]
            or len(m["p12_stringers"]) != 4 or m["chord_guard"]["paths"] != 8
            or m["p12_seats"].get("link_count",links) != links
            or any(abs(x-y) > 1.e-6 for x,y in zip(pins,m["fixed_span"]["pin_x_mm"],strict=True))
            or not all("SECDATA,"+s+"_H,"+s+"_B," in text for s in ("UPPER","LOWER"))
            or len(m["step_map"])!=11):
        raise ValueError("Inconsistent 2B geometry evidence")
    roots = m["root_registration"]
    if roots and (len(roots) != 4 or len({x["order"] for x in roots})!=1
                  or min(x["min_pitch_mm"] for x in roots) <= .6):
        raise ValueError("Unverified root station order")
    return dict(ascii_lf_sha256=hashlib.sha256(stream).hexdigest(), steps=len(m["step_map"]),
                pins_mm=pins, keypoints=m["kps"], beams=m["lines"], chord_paths=m["chord_guard"]["paths"],
                chord_min_dx_mm=m["chord_guard"]["min_dx_mm"],
                root_order=roots[0]["order"] if roots else "unchanged",
                root_min_pitch_mm=min((r["min_pitch_mm"] for r in roots),default=None),
                root_one_face=roots[0] if roots else None,
                guard_stub_count=len(m["guard_stub_registration"]),
                max_guard_correction_mm=max((abs(s["after_mm"][1]-s["before_mm"][1])
                                             for s in m["guard_stub_registration"]), default=0.),
                p12_reverse=m["p12_backward_segments"], p12_links=links,
                contacts=m["p12_seats"].get("contact_registration",[]), custom_outer_flat=m["custom_outer_flat"],
                live_total_n=params.live_total_n, wind_q_pa=params.wind_q_pa,
                p16_mode=params.p16_mode, solved=False)


def proposal(d, *, historical=False):
    """No bearing TSV, no disk writes and no MAPDL. Use the profile's actual load."""
    result = macro_proof(_params(d,OPTIONS,None),historical=historical)
    n1,_,_,_,delta,gauge,_,_,_ = parameters(d)
    mapped = result["pins_mm"][1]-result["pins_mm"][0]
    if abs(mapped-1050*n1-2*delta)>1.e-6 or (gauge is not None and abs(mapped-gauge)>2.e-6):
        raise ValueError("Proposal moved the rails")
    return result


def grid(before=None, *, historical=False):
    """Repeat 2A's 189 geometries with an additional complete 11-step rendering."""
    sealed = Path(__file__).resolve().parents[2]/"docs"/"wave2_2a_212_reclass.json"
    saved = json.loads(sealed.read_bytes())["probes"]["failures"]
    failures = {(r["n2"],r["h"],r["arm"]): r for r in saved}
    if len(failures)!=38:
        raise ValueError("Unexpected 2A probe history")
    rows = []
    for n,h,a in product((4,5,6),(70,80,85),range(-100,101,10)):
        old = failures.get((n,h,a),dict(n2=n,h=h,arm=a,code=None,detail=None))
        b = min(h,80)
        result = macro_proof(ApdlDesignParams(4,n,upper_b=b,upper_h=h,upper_t=5.,
                    lower_b=b,lower_h=h,lower_t=5.,web_t=5.,col70_t=5.,arm_delta_mm=a,
                    measured_web_override=True,do_fatigue=0,full_envelope=True,
                    live_total_n=20000.,wind_q_pa=125.,wind_cx=1.30),historical=historical,grid_scan=True)
        rows.append(dict(n1=4,b=b,**old,after="PASS",evidence=result))
    if before is not None:
        prior = json.loads(Path(before).read_bytes())
        if len(prior)!=len(rows) or any(any(row[k]!=r[k] for k in ("n2","h","arm","code","detail"))
                                      for row,r in zip(rows,prior,strict=True)):
            raise ValueError("The before snapshot differs from the sealed 2A evidence")
    return dict(count=len(rows),before_counts=dict(Counter(r["code"] or "PASS" for r in rows)),
                after_passed=len(rows),rows=rows)
