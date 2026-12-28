"""Lossless section conventions for the two graph families. Node IDs start at one."""

from dataclasses import asdict

from .identities import Member, PhysicalDesignVersion, Support, require


def envelope_geometry(e):
    d = asdict(e)
    return {
        k: d[k]
        for k in (
            "kind",
            "soffit_y",
            "rail_mid_x",
            "deck_total_width_mm",
            "bottom_width_mm",
            "bottom_segments_mm",
            "girder_height_mm",
            "rail_gauge_mm",
            "walkway_to_soffit_mm",
            "left_rail_elevation_mm",
            "right_rail_elevation_mm",
            "support_edges",
            "contours",
            "obstacles",
            "obstacle_envelopes",
            "guardrail_envelopes",
            "wind_nose_envelopes",
        )
    }


def panel(nodes, i, j):
    a, b = sorted((nodes[i - 1][0], nodes[j - 1][0]))
    return f"x=[{a:.6f},{b:.6f}] mm"


def canonical_graph(case):
    from .. import CANONICAL_P1_CASES, build_graph

    if isinstance(case, str):
        case = CANONICAL_P1_CASES[case]
    g = build_graph(*case)
    nodes = [p.xyz for p in g.nodes]
    members = []
    for m in g.members:
        p = m.profile
        members.append(
            Member(
                str(m.id),
                m.group,
                m.zone + " " + panel(nodes, m.ni, m.nj),
                (m.ni, m.nj),
                (p.h or p.d, p.b or p.d, p.tw or p.t),
                0,
                m.material,
                p.family,
                p.tf or None,
                mode=m.mode,
            )
        )
    supports = [Support(s.node_id, nodes[s.node_id - 1][0], s.restraints) for s in g.supports]
    details = {
        "joints": [(j.node_id, j.kind, j.mass_kg, j.capacity_factor) for j in g.joints],
        "end_factors": [(m.id, m.alpha_j) for m in g.members],
        "reinforcement": g.spec.local_reinforcements,
    }
    return PhysicalDesignVersion(
        envelope_geometry(g.bridge), nodes, members, supports, details, attachments=g.plates
    )


def unpack(section):
    kind, a, b, *tail = section
    if kind == "CTUBE":
        return "CHS", (2 * b, 2 * b, b - a)
    if kind == "RECT":
        return "RECT", (b, a, 0)
    if kind == "I":
        require(a == b and len(set(tail[1:])) == 1, "asymmetric I")
        return "I", (tail[0], a, tail[1])
    require(kind == "HREC" and len(set(tail)) == 1, "nonuniform wall")
    # Unified APDL local z is recorded separately. SECDATA for this model is H,B.
    return "RHS", (a, b, tail[0])


def vehicle_graph(vehicle, case, graph):
    from ..mfg.auto_envelope import inferred_section

    env = case.envelope if case is not None else inferred_section(vehicle.fields)
    if case is not None:
        require(
            all(
                vehicle.fields[k] == case.fields[k]
                for k in (
                    "span_mm",
                    "bottom_mm",
                    "height_mm",
                    "gauge_mm",
                    "rails",
                    "offset_mm",
                    "left_barrier_mm",
                    "right_barrier_mm",
                )
            ),
            "case/design mismatch",
        )
    if graph is None:
        # Algebraic stock takeoff and line intersection only. No CAD kernel.
        from ..unified.search import assembly, mesh, takeoff

        layout = vehicle.layout(env)
        graph = mesh(takeoff(assembly(vehicle, layout)["parts"]), layout["rails"], False)
    else:
        require(graph["design_sha256"] == vehicle.digest(), "graph/design mismatch")
    nodes = graph["nodes"]
    members = []
    for n, b in enumerate(graph["beams"], 1):
        i, j = b["i"], b["j"]
        family, dims = unpack(b["section"])
        members.append(
            Member(
                f"{b['part']}/E{n}",
                b["kind"],
                panel(nodes, i, j),
                (i, j),
                dims,
                0,
                {1: "Q355B", 2: "6061-T6"}[b["mat"]],
                family,
                local_z=b["z"],
            )
        )
    supports = [
        Support(i, nodes[i - 1][0], ("UX", "UY", "UZ") if n == 0 else ("UX", "UY"))
        for n, i in enumerate(graph["supports"])
    ]
    attachments = tuple(
        (p["id"], p["kg"], p["pos"], p["distribution"]) for p in graph["ledger"] if not p["beam"]
    )
    return PhysicalDesignVersion(
        dict(envelope_geometry(env), slope_pct=vehicle.fields["slope_pct"]),
        nodes,
        members,
        supports,
        asdict(vehicle.joint_details),
        graph["rigid"],
        ((vehicle.fields["deck"], vehicle.ballast_layers, vehicle.material_zoning), *attachments),
    )
