"""Merkle stage keys. Parse is an upstream operation already supplied to plan_recompute.
Cache CAD centre lines separately from section-specific fabrication/BOM data.
"""

from .identities import digest

STAGES = (
    "requirement_parse",
    "layout",
    "cad_geometry",
    "mass_bom",
    "joints",
    "stiffness_loads",
    "fea_solve",
    "deformed_clearance",
    "norm_verdict",
    "pareto_selection",
)
DEPENDENCIES = {s: STAGES[max(0, i - 1) : i] for i, s in enumerate(STAGES)}
NORM_FIELDS = {
    "wheel_kn",
    "wheel_load_limit_kn",
    "wheel_limit_kn",
    "max_wheel_load_kn",
    "wheel_load_upper_bound_kn",
    "mass_cap",
    "mass_cap_kg",
    "clearance_limit_mm",
    "stress_limit_mpa",
    "preference",
    "norm_contract_id",
}
LOAD_FIELDS = {
    "wind_pa",
    "storm_pa",
    "payload_kn",
    "operating_load_kn",
    "rated_capacity_kn",
    "braking_kn",
}
STOCK_FIELDS = {"material", "material_grade", "section_H_B_t", "wall_mm", "section", "deck"}


def cache_keys(req, phys, comp):
    parts = {s: {} for s in STAGES}
    for k, v in req.constraints.items():
        stage = (
            "norm_verdict"
            if k in NORM_FIELDS
            else "stiffness_loads"
            if k in LOAD_FIELDS
            else "mass_bom"
            if k in STOCK_FIELDS
            else "layout"
        )
        parts[stage][k] = v
    inputs = {
        "requirement_parse": req.requirement_sha256,
        "layout": (phys.bridge_profile, phys.supports, phys.nodes),
        "cad_geometry": [(m.member_id, m.group, m.panel, m.end_nodes) for m in phys.members],
        "mass_bom": (
            phys.attachments,
            [(m.family, m.section_H_B_t, m.flange_mm, m.material_grade) for m in phys.members],
        ),
        "joints": (phys.joint_details, phys.rigid_links),
        "stiffness_loads": (
            [(m.mode, m.local_axis_angle_deg, m.local_z) for m in phys.members],
            comp.load_case_schema,
        ),
        "fea_solve": (comp.fidelity, comp.boundary, comp.solver_version),
        "deformed_clearance": comp.measurement_protocol,
        "norm_verdict": (comp.norm_contract_id, comp.mandatory_margins),
        "pareto_selection": (),
    }
    keys = {}
    for stage in STAGES:
        # Only the projected engineering fields flow through parse edges. A changed
        # sentence changes provenance, never a downstream numerical input by itself.
        parents = [keys[p] for p in DEPENDENCIES[stage] if p != "requirement_parse"]
        keys[stage] = digest(("m1/v1", stage, parents, parts[stage], inputs[stage]))
    return keys


def plan_recompute(old_req, new_req, old_phys, new_phys, old_comp, new_comp):
    a = cache_keys(old_req, old_phys, old_comp)
    b = cache_keys(new_req, new_phys, new_comp)
    invalid = [s for s in STAGES[1:] if a[s] != b[s]]
    return {
        "invalidated": invalid,
        "parse_changed": a[STAGES[0]] != b[STAGES[0]],
        "hits": len(STAGES) - 1 - len(invalid),
        "misses": len(invalid),
        "total_key_misses": sum(a[k] != b[k] for k in STAGES),
        "physics_misses": sum(s in invalid for s in STAGES[1:8]),
        "cad_recomputes": int("cad_geometry" in invalid),
        "fea_recomputes": int("fea_solve" in invalid),
        "old_keys": a,
        "new_keys": b,
    }


def trace_cache(turns):
    """Unlimited content-addressed cache, cold start, successful stages only.

    Model key reuse independently from adjacent invalidation. A restored design
    may reuse an older key even when the previous turn has a different key.
    """
    known = set()
    trace = []
    for name, q, p, c in turns:
        keys = cache_keys(q, p, c)
        misses = [s for s in STAGES[1:] if keys[s] not in known]
        trace.append(
            {
                "turn": name,
                "parse_hit": keys[STAGES[0]] in known,
                "hits": len(STAGES) - 1 - len(misses),
                "misses": len(misses),
                "recompute": misses,
                "keys": keys,
            }
        )
        known.update(keys.values())
    return trace
