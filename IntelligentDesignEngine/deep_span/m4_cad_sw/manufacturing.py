"""Shared drawing attributes for native documents and the shop package."""
from __future__ import annotations

from .fabrication import stock_cut

# The private CAD worker loads m4_cad_sw directly on the deep_span path,
# avoiding the scientific dependencies in deep_span.__init__.
if __package__=="m4_cad_sw":
    from mfg import catalogue, norm_gates
else:
    from ..mfg import catalogue, norm_gates
    from .. import v4_norms

HOLLOW = "GB/T 6728—2025"
H_BEAM = "GB/T 11263—2024"
ALUMINUM = "GB/T 6892—2023"
BOLT = "GB/T 1231—2024"
STAINLESS = "GB/T 3098.6—2023"
IP = "GB/T 4208—2017"
WELD = "GB 50661—2011"
COATING = "JT/T 722—2023"
TOLERANCE = "GB/T 1804—2000 m/K / GB/T 19804—2005 B/F"
M20 = "10.9S / "+BOLT
A4 = "A4-70 / "+STAINLESS
WELD_DETAIL = WELD+" / WPS and inspection grade subject to approval"
M20_PARTS = {"M20 shank","hex nut","bolt head","lock bolt shank","lock bolt head","lock nut"}
M12_PARTS = {"M12 bolt","M12 nut","M12 socket head"}
BOUGHT = M20_PARTS | M12_PARTS | {
    "drive_motor_envelope","rail_end_rubber_buffer","machined wheel","wheel flange",
    "bearing block","guide roller","spring hinge","insulating sleeve","insulating washer",
    "coupler bolt","coupler nut","hold down bolt","hold down nut","hold down head",
}
DFT_UM = {"inland": 240, "industrial": 280, "coastal": 320}
_ENV_ALIASES = {
    **dict.fromkeys(("c2", "c3", "inland", "内陆", "一般大气"), "inland"),
    **dict.fromkeys(("c4", "industrial", "工业", "工业大气"), "industrial"),
    **dict.fromkeys(("c5", "c5-m", "c5-i", "c5m", "c5i", "cx", "coastal", "沿海", "海洋"), "coastal"),
}


def normalize_corrosion_env(value) -> str:
    """Return the canonical shop environment, keeping the private worker stdlib-only."""
    shared = None if __package__ == "m4_cad_sw" else getattr(v4_norms, "normalize_corrosion_env", None)
    if shared:
        profile = shared(value)
        # Older providers returned the environment directly. V4 returns a profile.
        env = profile if isinstance(profile, str) else profile["corrosion_env"]
        if not isinstance(env, str) or env not in DFT_UM:
            raise ValueError("unknown corrosion_env")
        return env
    key = value.strip().casefold() if isinstance(value, str) else None
    if key not in _ENV_ALIASES:
        raise ValueError("unknown corrosion_env")
    return _ENV_ALIASES[key]


def corrosion_from(*sources):
    """Read the most specific declaration first, including contract.request."""
    for src in sources:
        if not src:
            continue
        for data in (src, src.get("metadata"), src.get("request")):
            if data and "corrosion_env" in data:
                return normalize_corrosion_env(data["corrosion_env"])
    return "inland"


def attributes(part, profile, angles, *, corrosion_env=None, geometry=None):
    """Specify applicable processes. Never imply a weld rating on bought parts."""
    k, mat, stock = part["kind"],part["material"],part["section"]
    ref = part["group"].startswith(("10_","11_"))
    corrosion_env = corrosion_from(part, part.get("norm_contract"), part.get("contract"),
                                   {"corrosion_env": corrosion_env} if corrosion_env is not None else None)
    if geometry is None:
        geometry = stock_cut(part, profile, fabricated=not ref and k not in BOUGHT)
    if geometry["cut_angles_deg"] != tuple(round(float(v), 6) for v in angles):
        raise ValueError("angles disagree with projected miter planes")
    name = part.get("reference_name", catalogue.NAMES.get(k,"Ref_Rail_Track" if ref else ""))
    if (part.get("ref_only",ref) is not ref or part.get("bom_exclude",ref) is not ref
            or part.get("Ref_Only",ref) is not ref
            or part.get("BOM","Exclude" if ref else "Include")!=("Exclude" if ref else "Include")):
        raise ValueError("inconsistent reference and BOM flags")
    if k in M20_PARTS:
        standard = BOLT
    elif k in M12_PARTS or k in ("coupler bolt","coupler nut"):
        standard = STAINLESS
    elif k=="drive_motor_envelope":
        standard = IP
    elif k=="HN200 rail":
        standard, stock = H_BEAM, "HN200x100x5.5x8"
    elif part["group"].startswith("11_"):
        standard = catalogue.BRIDGE_CLAUSE if name==catalogue.PARAPET else "JTG D60—2015"
    elif k=="aluminum checker":
        standard = "GB/T 3618—2006"
    elif " grate " in k and mat.startswith("Q"):
        standard = "YB/T 4001.1—2019"
    elif mat in ("6061-T6","6082-T6","5052-H32"):
        standard = ALUMINUM
    elif profile in ("RHS","BOX") or stock.startswith("CHS "):
        standard = HOLLOW
    elif profile=="I_BEAM":
        standard = H_BEAM
    elif k in BOUGHT or mat=="G10":
        standard = "JT/T 1430—2022"
    elif mat=="304_SS":
        standard = STAINLESS
    else:
        standard = "GB/T 1591—2018"
    clauses = [standard]
    if k in catalogue.BY_KIND:
        clauses.append(catalogue.MODULES[catalogue.BY_KIND[k]][0])
    if k in M20_PARTS or k in ("bolted splice flange","matched flange"):
        clauses.append(norm_gates.FLANGE)
    if k.startswith(("ladder ","cage ")):
        clauses.append(norm_gates.LADDER)
    if (part["group"].startswith("06_") or k.startswith("gate ") or k=="hatch safety bar" or
            k.endswith((" rail"," return"," toe"," guard")) and not ref):
        clauses.append(norm_gates.GUARD)
    fastener = "N/A"
    if k in M20_PARTS or part.get("joint")=="M20" or k in (
            "anti_derail_hook","truck node gusset","drive_motor_mount","rail_end_buffer_bracket"):
        fastener = M20
    elif k in M12_PARTS or "insulated" in part.get("joint","") or part.get("joint")=="M10":
        fastener = A4
    welded = part.get("joint")=="weld" and not ref and k not in BOUGHT
    weld = (WELD_DETAIL if mat.startswith("Q") else "GB 50429—2007 / WPS to approve") if welded else "N/A"
    coating = "N/A"
    if mat.startswith("Q") and not ref and k not in BOUGHT:
        dft = DFT_UM[corrosion_env]
        coating = f"{COATING} / {corrosion_env} DFT {dft} um"
        clauses.append(COATING)
    if weld!="N/A":
        clauses.append(weld.split(" / ")[0])
    if fastener!="N/A":
        clauses.append(BOLT if fastener==M20 else STAINLESS)
    if not ref:
        clauses.extend(TOLERANCE.split(" / "))
    return dict(standard_code=standard, section_spec=f"{stock} / {standard}",
                corrosion_env=corrosion_env, **geometry,
                weld_grade=weld, coating_spec=coating, fastener_grade=fastener,
                tolerance_spec=TOLERANCE if not ref else "N/A",
                norm_clause_ids=tuple(dict.fromkeys(clauses)), ref_only=ref, bom_exclude=ref,
                reference_name=name,
                fixing_count=len(part.get("fixing_pattern",{}).get("centers_mm",())))


def r2_attributes(p, geometry):
    """Classify an old sketch under the current rules without changing its receipt.

    R2 recorded the shop instruction in joint_callout and had no process
    columns. A WPS denotes a weld. Insulated joints and pins retain their
    original callouts. Never choose between ambiguous drawing datums.
    """
    joint = "weld" if p.joint_callout.startswith("WPS ") else p.joint_callout
    row = dict(kind=p.kind, group=p.group, section=p.section_callout,
               material=p.material_grade, joint=joint)
    props = attributes(row, p.section_profile, geometry["cut_angles_deg"],
                       corrosion_env=p.corrosion_env or None, geometry=geometry)
    props["part_no"] = p.part_key  # R2 had only the native template key
    if p.kind in norm_gates.DRAWING_PLATES:
        candidates = []
        for axis in (0,1):
            try:
                norm_gates.drilled_plate_gate(p.kind,p.contours_mm[0],p.holes_mm,p.extrusion_mm,axis)
            except ValueError:
                continue
            candidates.append(axis)
        if len(candidates) == 1:
            props["plate_end_axis"] = candidates[0]
    return props


def flags(reference):
    return {"RefOnly":str(reference),"BOMExclude":str(reference),
            "Ref_Only":str(reference),"BOM":"Exclude" if reference else "Include"}


def part_properties(p):
    return dict(part_key=p.part_key, part_sha256=p.part_sha256, material_grade=p.material_grade,
                section_callout=p.section_callout, engineering_release="false", units="MMGS",
                PartNo=p.part_no, MaterialGrade=p.material_grade, SectionSpec=p.section_spec,
                MfgDrawingId=p.mfg_drawing_id or "N/A", CorrosionEnv=p.corrosion_env,
                AxisLengthMm=f"{p.axis_length_mm:.6f}", MiterOrientation=p.miter_orientation,
                FinishedOverallLengthMm=f"{p.finished_overall_length_mm:.6f}",
                SawBlankLengthMm=f"{p.saw_blank_length_mm:.6f}", StockLengthMm=f"{p.stock_length_mm:.6f}",
                CutAnglesDeg=" / ".join(f"{a:.6f}" for a in p.cut_angles_deg),
                WeldGrade=p.weld_grade, CoatingSpec=p.coating_spec, FastenerGrade=p.fastener_grade,
                ToleranceSpec=p.tolerance_spec, NormClauseIds=" | ".join(p.norm_clause_ids),
                **({"ReferenceName":p.reference_name} if p.ref_only else {}), **flags(p.ref_only))


def assembly_properties(name, parts, reference):
    """Summarize only the members of this native document."""
    def join(values):
        return " | ".join(sorted({s for s in values if s and s!="N/A"})) or "N/A"
    return dict(PartNo=name, MaterialGrade=join(p.material_grade for p in parts),
                SectionSpec=join(p.standard_code for p in parts), CutAnglesDeg="See component drawings",
                WeldGrade=join(p.weld_grade for p in parts),
                CorrosionEnv=join(p.corrosion_env for p in parts),
                CoatingSpec=join(p.coating_spec for p in parts),
                FastenerGrade=join(p.fastener_grade for p in parts),
                ToleranceSpec="N/A" if reference else TOLERANCE,
                NormClauseIds=join(c for p in parts for c in p.norm_clause_ids),
                **flags(reference))
