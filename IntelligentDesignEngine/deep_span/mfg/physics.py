"""Shared 3-D model for manufacturing screening. All results in N and mm."""
import numpy as np
from ..p3.semantic_contract import obj
from ..ansys_compiler import require
from ..unified.genome import VehicleDesign


def screen(items,layout,fields,stock):
    from ..unified.ansys_verifier import build,mesh
    from ..unified.fast_solver import evaluate
    v=VehicleDesign(**stock)
    require(v.fields==fields,"brief/vehicle mismatch")
    g=build(mesh(items,layout["rails"],False),v,layout,items,"manufacturing")
    result=evaluate(g)
    cases=result["cases"]
    first=cases["LC1"]
    peak=result["wheel_n"]/1000
    return obj(cases=cases,dead_mass_kg=g["kg"],peak_wheel_kn=peak,wheel_limit_kn=fields["wheel_kn"],
               min_reaction_kn=min(c["min_rail_kn"] for c in cases.values()),
               rail_y_mm=-206,centroid_mm=first["cg_mm"],lever_mm=abs(first["wind_cp_y_mm"]+206),
               k_ot_work=min(c["k_ot"] for k,c in cases.items() if not k.startswith("LC5")),
               k_ot_storm=min(c["k_ot"] for k,c in cases.items() if k.startswith("LC5")),
               wheel_screen=bool(peak<=fields["wheel_kn"] and all(c["k_ot"]>=c["k_required"]
                   and c["min_rail_kn"]>=c["contact_floor_kn"] and c["min_contact_kn"]>0 for c in cases.values())),
               nominal_chord_stress_mpa=result["stress_mpa"],wheels=sum(p["kind"]=="machined wheel" for p in items))
