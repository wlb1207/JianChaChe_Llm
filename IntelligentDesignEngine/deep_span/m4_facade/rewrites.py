"""Envelope-bound Level-3 seeds and legal, composable engineering edits."""
from __future__ import annotations

from .contracts import canonical_sha256
from ..l4_benchmark.multi_budget.policy import recovery_moves

FRAMES = ("uniform", "haunched_root", "fish_belly")
WEBS = ("pratt", "warren", "x_brace", "k_brace")
STAYS = ("none", "transverse_x", "spatial_xz", "longitudinal_z")
DEPTHS = (1900, 1850, 1800, 1700)
WALLS = (4, 5, 6, 8, 10)
STOCK = {
    "root": ("root_140", "root_140_5", "root_120", "root_160", "root_180", "root_200"),
    "mid": ("mid_100_4", "mid_100", "mid_120", "mid_140", "mid_180"),
    "outer": ("outer_100_5", "outer_100", "outer_120", "outer_160"),
    "leg": ("leg_100", "leg_120", "leg_140", "leg_160"),
    "tie": ("tie_80", "tie_60", "tie_100"),
    "stay_section": ("stay_section_40x40x4", "stay_section_20x20x2", "stay_section_60x60x5"),
    "sway_bays": ("sway_4", "sway_12", "sway_100"),
    "sway_zones": ("sway_zones_all", "sway_zones_none"),
    "bottom_zones": ("bottom_zones_all", "bottom_zones_none"),
    "bottom": ("bottom_all", "bottom_portal", "bottom_ramps"),
}
STOCK_ACTIONS = frozenset(op for group in STOCK.values() for op in group)
FIELDS = {"root_truss": "root", "mid_truss": "mid", "outer_truss": "outer", "tower_column": "leg",
          "web_bracing": "web", "lower_tie": "tie", "stay_section": "stay_section"}
LOCK_FIELDS = {**FIELDS, "outer_chord": "outer", "inner_chord": "mid", "brace_topology": "web_topology"}


def _default(req):
    from .compilation import descriptor
    tags = descriptor(req)
    return dict(spring_kn_mm=50 if req.rail_count == 2 else 15, settlement_mm=.4,
                web_wall_mm=4 if req.rail_count == 2 else 6, depth_mm=1900,
                framing_mode=tags["framing_mode"], portal_stays=tags["portal_stays"],
                web_topology=tags["web_topology"] or tags["brace_topology"],
                material_zones=dict(req.material_zones or {}), actions=[])


def seeds(req, env):
    """Four distinct starts, retaining any explicit framing, web or stay locks."""
    base = _default(req)
    first = base["framing_mode"]
    other = [x for x in FRAMES if x != first]
    positions = env["rail_seats_mm"]
    reach = max(positions[0] - min(x for x, _ in env["polyline"]),
                max(x for x, _ in env["polyline"]) - positions[-1])
    longest = max(b-a for a, b in zip(positions, positions[1:]))
    long_arm = reach > 7000 or longest > 14000
    yield base
    for i, (frame, web, stay) in enumerate((
            (other[0], "warren", "spatial_xz" if long_arm else "transverse_x"),
            (other[1], "pratt", "longitudinal_z"),
            (first, "k_brace", "spatial_xz"))):
        yield dict(base, framing_mode=req.framing_mode or frame,
                   web_topology=req.web_topology or req.brace_topology or web,
                   portal_stays=req.portal_stays or stay,
                   web_wall_mm=(5, 6 if req.rail_count == 2 else 4, 8)[i],
                   depth_mm=(1900, 1850, 1900)[i] if long_arm else (1850, 1900, 1800)[i])


def grammar_actions(recipe):
    """Only stock structural actions can cross the JSON to grammar boundary."""
    from ..m2_core.active_mf_agent import T3_ACTIONS
    if (type(recipe["depth_mm"]) is not int or recipe["depth_mm"] not in DEPTHS
            or type(recipe["web_wall_mm"]) is not int or recipe["web_wall_mm"] not in WALLS
            or recipe["spring_kn_mm"] not in (10, 15, 25, 50, 80) or recipe["settlement_mm"] != .4):
        raise ValueError("Invalid search dimensions or support contract")
    result = ["depth_" + str(recipe["depth_mm"])]
    if "actions" not in recipe:  # Wave 2 receipts
        return result
    actions = recipe["actions"]
    if (not isinstance(actions, list) or any(op not in STOCK_ACTIONS for op in actions)
            or len({T3_ACTIONS[key][1] for key in actions}) != len(actions)):
        raise ValueError("Illegal or duplicate grammar operator")
    frame = recipe["framing_mode"].lower().replace("-", "_")
    if frame == "legacy":
        frame = "uniform"
    if frame not in FRAMES:
        raise ValueError("Unsupported search framing")
    result.extend(("framing_" + ("portal_straight" if frame == "uniform" else frame),
                   "root_depth_delta_0" if frame == "uniform" else "root_depth_delta_180",
                   "portal_stays_" + recipe["portal_stays"].lower()))
    web = recipe["web_topology"]
    if isinstance(web, str) and "web_topology_" + web.lower() in T3_ACTIONS:
        result.append("web_topology_" + web.lower())
    return result + actions


def _is_banned(code, entries):
    value = code.upper().replace("×", "X")
    return any(token.upper().replace("×", "X") in value for item in entries
               if item["target_kind"] in ("section", "profile_family")
               for token in [item["banned_code"], *item["match_prefixes"]] if token)


def _edit(req, parent, patch, entries, moves):
    """Lower a diagnostic suggestion, then reapply explicit user constraints."""
    from ..m2_core.active_mf_agent import T3_ACTIONS
    recipe = {**_default(req), **parent["recipe"]}
    actions = {T3_ACTIONS[op][1]: op for op in recipe.get("actions", ())}
    locks = patch["contract_caps"].get("locked_zones", ())
    locked_fields = {LOCK_FIELDS.get(k, k) for k in locks}
    for key in moves:
        if key.startswith("depth_") and key[6:].isdigit() and int(key[6:]) in DEPTHS:
            recipe["depth_mm"] = int(key[6:])
            continue
        if key == "web_topology_pratt":
            if "web_topology" not in locked_fields:
                recipe["web_topology"] = "pratt"
            continue
        if key not in T3_ACTIONS:
            continue
        _, locus, value = T3_ACTIONS[key]
        if locus in locked_fields:
            continue
        if key in STOCK_ACTIONS:
            actions[locus] = key
        elif locus == "web":
            recipe["web_wall_mm"] = value[2]
        elif locus == "kn_mm":
            recipe["spring_kn_mm"] = value
        elif locus == "framing_mode":
            recipe[locus] = "uniform" if value == "portal_straight" else value
        elif locus == "web_topology":
            recipe[locus] = value[0] if len(set(value)) == 1 else list(value)
        elif locus == "portal_stays":
            recipe[locus] = value
    for key in ("framing_mode", "portal_stays"):
        recipe[key] = patch.get(key) or getattr(req, key) or recipe[key]
    recipe["web_topology"] = (patch["contract_caps"].get("web_topology") or patch.get("brace_topology")
                              or req.web_topology or req.brace_topology or recipe["web_topology"])
    materials = dict(recipe.get("material_zones", {}))
    for entry in entries:
        if entry["target_kind"] == "material" and not entry["banned_code"].startswith("NON_"):
            from ..l4_steering import map_steering_zones_to_m1_zones
            targets = map_steering_zones_to_m1_zones(entry["affected_zones"])
            for zone, grade in parent.get("material_zones", {}).items():
                if (not targets or zone in targets) and grade == entry["banned_code"]:
                    materials[zone] = next(iter(entry["preferred_substitutes"]), "Q355B")
    recipe["material_zones"] = {**materials, **patch.get("material_zones", {})}

    # Change *all* uses of an unavailable family, not just the first matching zone.
    for zone, locus in FIELDS.items():
        if locus == "web":
            wall = recipe["web_wall_mm"]
            if _is_banned(f"RHS_50x80x{wall}", entries):
                recipe["web_wall_mm"] = next((n for n in sorted(WALLS, key=lambda v: abs(v-wall))
                                               if not _is_banned(f"RHS_50x80x{n}", entries)), wall)
        elif locus in STOCK:
            def rhs(op):
                return "RHS_" + "x".join(map(str, T3_ACTIONS[op][2]))
            current = rhs(actions[locus]) if locus in actions else parent.get("zones", {}).get(zone, "")
            if _is_banned(current, entries):
                for op in STOCK[locus]:
                    if not _is_banned(rhs(op), entries):
                        actions[locus] = op
                        break
    recipe["actions"] = [actions[k] for k in sorted(actions)]
    return recipe


def rewrites(req, parent, choice, diagnosis, recommendations):
    """Propose one unused child at a time. No pre-ranked pool of replacements."""
    patch = choice["facade_request_patch"]
    entries = choice["steering_contract"]["blacklist_entries"]
    regime = diagnosis["regime"]
    if regime == "clash" and choice["steering_contract"].get("temporary_obstacles"):
        # Re-cut the approach within the stock pitch interval and trim the truss
        # depth. Neither operation moves the fixed towers, seats or survey datum.
        # On the surveyed tower approaches a longer pitch opens the outside
        # corner. Test that extreme first, then probe both other stock pitches.
        for pitch in (270, 240, 255):
            for depth in (1700, 1800, 1850, 1900):
                child = _edit(req, parent, patch, entries, ("depth_" + str(depth),))
                child["elbow_pitch_mm"] = pitch
                yield child, "avoid_temporary_obstacle", None
    dfm_audit = parent.get("dfm_audit") or {}
    if dfm_audit.get("max_wall_thickness_ratio", 0.0) > 2.5:
        pair = dfm_audit.get("governing_wall_thickness_pair") or {}
        if "portal stay" in (pair.get("kind_i"), pair.get("kind_j")):
            yield _edit(req, parent, patch, entries, ("stay_section_60x60x5",)), "dfm_wall_thickness_ratio", None
    if regime == "dfm_weld_angle" and parent["recipe"].get("elbow_pitch_mm") == 240:
        # At minimum tread pitch the governing joint can move from the elbow
        # to the outer diagonal. Re-cut that bay and try a lighter outer chord
        # before another topology change. Recheck both dynamics and weld access.
        governing = parent.get("dfm_audit", {}).get("governing_weld_joint") or {}
        if {governing.get(k) for k in ("kind_i", "kind_j")} == {"outer chord", "gravity diagonal"}:
            for depth in (1800, 1700):
                for stock in (("outer_100_5",), ()):
                    moves = ("depth_" + str(depth), *stock)
                    yield _edit(req, parent, patch, entries, moves), "outer_diagonal_dfm", None
    for rec in recommendations:
        if rec.circuit_open or rec.is_placebo or not rec.matched_mechanism["failure_mode_match"]:
            continue
        moves = [op.split(":", 1)[-1] for op in rec.operator_sequence]
        yield _edit(req, parent, patch, entries, moves), "causal_transfer", rec
    if regime == "steering":
        yield _edit(req, parent, patch, entries, ()), "replace_locked_stock_or_material", None
    if diagnosis["failure_regime"] == "topological_switch_required" and regime not in (
            "clash", "dfm_weld_angle", "z_broadband_resonance"):
        for web in WEBS:
            yield _edit(req, parent, patch, entries, ("web_topology_" + web, "portal_stays_spatial_xz",
                        "framing_fish_belly", "mid_120")), "switch_load_path", None
    for label, moves in recovery_moves(regime):
        child = _edit(req, parent, patch, entries, moves)
        if label == "elbow_bay_dfm":
            child["elbow_pitch_mm"] = 240
        yield child, label, None
    primary = max(choice["weights"], key=choice["weights"].get)
    if primary in ("mass_lightweight", "cost_fab"):
        yield _edit(req, parent, patch, entries, ("tie_60", "root_140_5", "web_4")), "reduce_stock", None
    # Continue the failing lineage even if the preferred rewrite is already in the archive.
    # Each move changes one or more real graph parameters. Nothing changes interface loads.
    for wall in sorted(WALLS, key=lambda w: abs(w - parent["recipe"]["web_wall_mm"])):
        for depth in DEPTHS:
            for op in (None, "mid_120", "leg_120", "tie_60", "root_160"):
                varied = dict(parent, recipe=dict(parent["recipe"], web_wall_mm=wall, depth_mm=depth))
                yield _edit(req, varied, patch, entries, (op,) if op else ()), "resize_members", None


def recipe_key(recipe):
    return canonical_sha256(recipe)
