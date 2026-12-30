"""Shared drawing attributes for native documents and the shop package."""
from __future__ import annotations

# The private CAD worker loads m4_cad_sw directly on the deep_span path,
# avoiding the scientific dependencies in deep_span.__init__.
if __package__=="m4_cad_sw":
    from mfg import catalogue, norm_gates
else:
    from ..mfg import catalogue, norm_gates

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


def attributes(part, profile, angles, *, corrosion_env="inland"):
    """Specify applicable processes. Never imply a weld rating on bought parts."""
    k, mat, stock = part["kind"],part["material"],part["section"]
    ref = part["group"].startswith(("10_","11_"))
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
        dft = {"inland":240, "coastal":320, "industrial":280}[corrosion_env]
        coating = f"{COATING} / {corrosion_env} DFT {dft} um"
        clauses.append(COATING)
    if weld!="N/A":
        clauses.append(weld.split(" / ")[0])
    if fastener!="N/A":
        clauses.append(BOLT if fastener==M20 else STAINLESS)
    if not ref:
        clauses.extend(TOLERANCE.split(" / "))
    return dict(standard_code=standard, section_spec=f"{stock} / {standard}",
                cut_angles_deg=tuple(round(float(v),6) for v in angles),
                weld_grade=weld, coating_spec=coating, fastener_grade=fastener,
                tolerance_spec=TOLERANCE if not ref else "N/A",
                norm_clause_ids=tuple(dict.fromkeys(clauses)), ref_only=ref, bom_exclude=ref,
                reference_name=name, stock_length_mm=round(float(part["length_mm"]),6),
                fixing_count=len(part.get("fixing_pattern",{}).get("centers_mm",())))


def flags(reference):
    return {"RefOnly":str(reference),"BOMExclude":str(reference),
            "Ref_Only":str(reference),"BOM":"Exclude" if reference else "Include"}


def part_properties(p):
    return dict(part_key=p.part_key, part_sha256=p.part_sha256, material_grade=p.material_grade,
                section_callout=p.section_callout, engineering_release="false", units="MMGS",
                PartNo=p.part_no, MaterialGrade=p.material_grade, SectionSpec=p.section_spec,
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
                CoatingSpec=join(p.coating_spec for p in parts),
                FastenerGrade=join(p.fastener_grade for p in parts),
                ToleranceSpec="N/A" if reference else TOLERANCE,
                NormClauseIds=join(c for p in parts for c in p.norm_clause_ids),
                **flags(reference))
