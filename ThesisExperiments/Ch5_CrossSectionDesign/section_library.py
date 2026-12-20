"""Ch5 nominal RHS/SHS options and separate design screens, in mm.

This is a project shortlist, not a stock list or product certificate. Radius
and fit inputs can be replaced with the supplier and joint drawing data.
"""
import math

from section_materials import resolve_profile, ZONES

# B, H, available project thicknesses. No result, score or training label.
SQUARES = {40:(3,4),50:(3,4,5),60:(4,5),70:(4,5,6),80:(4,5,6),90:(5,6),
           100:(4,5,6,8),120:(5,6,8),140:(6,8),150:(6,8,10),160:(6,8,10),
           180:(6,8,10),200:(6,8,10,12)}
RECTANGLES = {(40,60):(3,4), (40,80):(3,4,5), (50,80):(4,5), (50,100):(4,5,6),
              (60,80):(4,5), (60,100):(4,5,6), (60,120):(4,5,6), (70,100):(5,6),
              (80,100):(5,6,8), (80,120):(5,6,8), (80,140):(5,6,8),
              (80,160):(6,8), (100,120):(5,6,8), (100,150):(5,6,8),
              (100,160):(6,8), (100,200):(6,8,10), (120,160):(6,8), (120,180):(6,8),
              (120,200):(6,8,10), (150,200):(6,8,10)}
# Existing boundary geometry is an engineering size, not represented as commodity stock.
ENGINEERING = {(80,85):(5,6)}


def library():
    table = {}
    for family,items in (("SHS",{(b,b):ts for b,ts in SQUARES.items()}),("RHS",RECTANGLES),("ENG",ENGINEERING)):
        for (b,h), thicknesses in items.items():
            for t in thicknesses:
                table[f"{family}-{b}x{h}x{t}"] = (float(b),float(h),float(t),5.,5.)
    return table


def section_screen(dims, profile=None, *, offset_mm=0., outer_radius_mm=None, seat_width_mm=30.,
                   bore_diameter_mm=22., edge_ligament_mm=10., hanger_bore_mm=52.):
    """Conservative flat width and axial-compression wall check. No postbuckling credit."""
    from design_space_contract import validate_section
    b,h,t,web,col=validate_section(dims)
    radius=2*t if outer_radius_mm is None else outer_radius_mm
    for v in (offset_mm,radius,seat_width_mm,bore_diameter_mm,edge_ligament_mm,hanger_bore_mm):
        if type(v) not in (float,int) or not math.isfinite(v) or v<0:
            raise ValueError("Invalid interface dimension")
    if radius<t or min(seat_width_mm,bore_diameter_mm,edge_ligament_mm,hanger_bore_mm)<=0:
        raise ValueError("Invalid corner, bore or seat")
    cards=resolve_profile(profile or dict.fromkeys(ZONES,"Q355B"))
    card=cards["truss"]
    fy=card["yieldStrengthMpa"]
    ratio=[(b-2*t)/t,(h-2*t)/t]
    steel=card["family"]=="Steel"
    limit=40.*math.sqrt(235./fy) if steel else None
    # GB 50017 13.1.2 uses the outside dimension, independently of the
    # clear box-wall ratio in 7.3. This is a static tubular-joint screen.
    outside_ratio=max(b,h)/t
    # 13.2.1(1) applies only to direct welded branches. Check the joint
    # drawing before applying the rule to plated or reinforced connections.
    direct_review=[]
    if steel and t<web:
        direct_review.append("CHORD_THINNER_THAN_WEB")
    if steel and min(b,h)<50.:
        direct_review.append("CHORD_SMALLER_THAN_WEB50")
    min_wall=card["minWallModerateMm"]
    flat=min(b,h)-2*radius
    # Two slots on P17: 18 mm straight length, end centres at +/-50
    # on the 180 mm edge. The hanger pin itself is on the separate P1.
    pin_margin=min((120.-18.)/2.,90.-50.)-bore_diameter_mm/2.-edge_ligament_mm
    # P1 hanger bore centre lies 65 mm below the upper extremity. Its
    # projected x clearance is independent of P17's two obround slots.
    # At B=70 the moving portal is 6.743 mm off the deck centre. The
    # original face mate follows half of the change in chord width.
    hanger_edge=65.-hanger_bore_mm/2.-edge_ligament_mm
    lateral=950.-210./2.-640.-b
    hanger_clear=[lateral,lateral-abs(.5*(b-70.)-6.743)]
    from portal_interface import projected_gaps
    gaps=projected_gaps(h,offset_mm)
    reasons=[]
    if min(t,web,col)<min_wall:
        reasons.append("WALL_BELOW_CARD_MINIMUM")
    if profile and min(*profile["plate_mm"],profile.get("p16_mm",profile["plate_mm"][1]))<cards["plate"]["minWalkwayPlateMm"]:
        reasons.append("PLATE_BELOW_CARD_MINIMUM")
    if steel and max(ratio)>limit:
        reasons.append("BOX_WALL_SLENDERNESS")
    if steel and outside_ratio>limit:
        reasons.append("TUBE_JOINT_SLENDERNESS")
    if direct_review:
        reasons.extend(direct_review)
    if not steel:
        reasons.append("ALUMINUM_LOCAL_STABILITY_REVIEW")
    if flat<seat_width_mm:
        reasons.append("INSUFFICIENT_FLAT_SEAT")
    if pin_margin<0 or hanger_edge<0:
        reasons.append("PIN_EDGE_REVIEW")
    if min(hanger_clear)<0:
        reasons.append("HANGER_PROJECTION_REVIEW")
    if gaps[0]<-1.e-6:
        reasons.append("PORTAL7_OFFSET_REQUIRED")
    if steel and max(t,web,col)>16:
        reasons.append("THICKNESS_GRADE_REVIEW")
    # Pending aluminium checks remain visible on research candidates. A steel
    # wall limit does not certify a welded aluminium tube.
    blockers=[code for code in reasons if code!="ALUMINUM_LOCAL_STABILITY_REVIEW"]
    return dict(search_blockers=blockers,chord_mm=[b,h,t], area_mm2=b*h-(b-2*t)*(h-2*t),
                steel_rule="GB 50017-2017 7.3.1-3, box wall under axial compression" if steel else None,
                yield_mpa=fy,clear_width_thickness=ratio,limit=limit,wall_min_mm=min_wall,
                tubular_joint=dict(rule="GB 50017-2017 13.1.2" if steel else None,
                    outside_ratio=outside_ratio,limit=limit,ratio_passed=outside_ratio<=limit if steel else None,
                    direct_weld_review=direct_review if steel else None,
                    scope="Static screen only. Confirm 13.1.1 applicability and 13.2.1 direct weld details."),
                local_passed=(max(ratio)<=limit if steel else None),outside_radius_mm=radius,flat_mm=flat,
                seat_width_mm=seat_width_mm, slot_diameter_mm=bore_diameter_mm,hanger_pin_bore_mm=hanger_bore_mm,
                edge_min_mm=edge_ligament_mm,hanger_edge_margin_mm=hanger_edge,
                hanger_lateral_gap_mm=hanger_clear,slot_edge_margin_mm=pin_margin,
                pin_envelope_margin_mm=min(pin_margin,hanger_edge), portal7_gaps_mm=gaps, portal7_offset_mm=offset_mm,
                requires_contact_review=abs(gaps[0])<1e-6,reasons=reasons,screen_passed=not reasons,
                scope="Connection pre-screen only. Verify actual hole centres, corners, welds and the load path.",
                engineering_release=False)


def strong_axis(commands):
    """Only accept the explicit BEAM188 HREC section declarations with the correct local axes."""
    if not commands.isascii():
        return False
    lines=[s.strip().replace(" ","").upper() for s in commands.splitlines()]
    for ident,zone in ((11,"UPPER"),(12,"LOWER")):
        start=f"SECTYPE,{ident},BEAM,HREC"
        expected=f"SECDATA,{zone}_H,{zone}_B"+4*f",{zone}_T"
        if lines.count(start)!=1 or lines[lines.index(start)+1:lines.index(start)+2]!=[expected]:
            return False
    return True


def audit_catalog():
    """Render each catalogue point in the same reference frame. No MAPDL or CAD session."""
    import hashlib
    import json
    from bridge_design import SPECS
    from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
    from design_space_contract import _geometry
    from portal_interface import offset_for
    rows = {}
    for name,dims in SPECS.items():
        b,h,t,web,col = dims
        offset = offset_for(h)
        section = section_screen(dims,offset_mm=offset)
        reason, detail = _geometry(4,5,dims,0.,0.,"null",0.,offset)
        row = dict(dims=list(dims), portal7_offset_mm=offset, screen=section, apdl_supported=reason is None)
        if reason:
            row.update(reason=reason, detail=detail)
        else:
            commands,meta = render_apdl_macro(ApdlDesignParams(4,5,upper_b=b,upper_h=h,upper_t=t,
                lower_b=b,lower_h=h,lower_t=t,web_t=web,col70_t=col,
                measured_web_override=True,do_fatigue=0,portal7_offset_mm=offset))
            if not strong_axis(commands) or not meta["chord_guard"]["ok"] or meta["p12_backward_segments"]:
                raise ValueError("Inconsistent reference render")
            row.update(ascii=True, h_before_b=True, chord_guard=True, backward_segments=0,
                       ascii_lf_sha256=hashlib.sha256(commands.encode("ascii")).hexdigest())
        rows[name]=row
    accepted = [k for k,v in rows.items() if v["apdl_supported"]]
    selected = [k for k in accepted if rows[k]["screen"]["screen_passed"]]
    return dict(reference=dict(n1=4,n2=5,material="Q355B",arm_mm=0.,inner_delta_mm=0.,
                              scope="offline render with section-dependent portal offset. Recheck each layout."),
                library_count=len(library()),total_count=len(rows),supported=accepted,
                screen_and_geometry=selected, rows=rows,
                dimensions_sha256=hashlib.sha256(json.dumps(SPECS,sort_keys=True).encode()).hexdigest(),
                engineering_release=False)

def catalog_manifest(audit):
    """Return the catalogue only when the current render is byte-identical."""
    import hashlib
    import json
    from pathlib import Path
    rows = audit["rows"]
    ids = list(rows)
    supported = [k for k in ids if rows[k].get("apdl_supported") and rows[k].get("ascii")
                 and rows[k].get("h_before_b") and rows[k].get("chord_guard")
                 and rows[k].get("backward_segments")==0]
    if supported != audit["supported"]:
        raise ValueError("Missing offline section evidence")
    renders = {k:rows[k]["ascii_lf_sha256"] for k in supported}
    current_macro_table_sha256 = hashlib.sha256(json.dumps(renders,sort_keys=True).encode()).hexdigest()
    contract = json.loads((Path(__file__).with_name("design_space_contract.json")).read_bytes())
    sealed_macro_table_sha256 = contract["apdl_supported_domain"]["catalogue"]["macro_table_sha256"]
    audit["current_macro_table_sha256"] = current_macro_table_sha256
    if current_macro_table_sha256 != sealed_macro_table_sha256:
        raise ValueError("Current rendered macro table differs from the sealed 2C table")
    return (dict(ids=ids, dimensions_sha256=audit["dimensions_sha256"], custom=True,
                 dimensions="B,H,t,web_t,col70_t (mm); B>2t and H>2t",
                 scope="Nominal project sizes including bespoke and legacy options. Confirm stock and corners."),
            dict(reference=audit["reference"], ids=supported, also_screened=audit["screen_and_geometry"],
                 macro_table_sha256=current_macro_table_sha256,
                 requires_ascii=True, HREC="SECDATA,H,B,t,t,t,t", real_solve_implied=False))
