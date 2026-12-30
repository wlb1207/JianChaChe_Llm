"""Assemble long multi-rail surveys while retaining the R1 document and inventory checks.

The dedicated CAD interpreter imports this file directly without the numerical
stack. Both interpreters independently rebuild the tree from the sealed inventory.
"""
from __future__ import annotations

from collections import defaultdict
from types import FunctionType

if __package__:
    from ..m4_cad_sw import hierarchy as h
    from ..m4_cad_sw.bundle import Bundle
else:
    from m4_cad_sw import hierarchy as h
    from m4_cad_sw.bundle import Bundle


def _survey_tree(model):
    source = model.preflight_summary["source_details"]
    modules = sorted(source.get("modules_mm", ()))
    rails = source.get("rails_mm", ())
    # The standard R1 adapter already groups the two inner portals on four rails.
    if not modules or len(modules) - 2 + 4 + min(len(rails), 3) <= 10:
        return h.tree_for(model)

    stations = sorted(source["transport"]["joint_stations_mm"])
    h.require(2 <= len(rails) <= 4 and all(a < b for a, b in zip(rails, rails[1:])), "Invalid rail grid")
    h.require(modules[0][2] and modules[-1][2] and all(not r[2] for r in modules[1:-1]),
              "Expected two ramps and horizontal modules")
    h.require(len(stations) == len(modules) + 1 and all(
        0 < b-a <= 12500.000001 and abs(a-stations[i]) < 1e-5 and abs(b-stations[i+1]) < 1e-5
        for i, (a, b, _) in enumerate(modules)), "Transport boundary mismatch")

    # Retain each physical owner, mating datum, flange and fastener set.
    # Only the directory of main-span subassemblies gains a common parent.
    spans = [h.SPANS + str(i) for i in range(1, len(modules)-1)]
    portals = [f"SubAsm_{i+6:02d}_Portal_Rail{i+1}" for i in range(len(rails))]
    bolts = [f"SubAsm_07_Splice_Bolts_J{i+1:02d}" for i in range(len(stations))]
    owners = [h.TOWERS[0], h.RAMPS[0], *spans, h.RAMPS[1], h.TOWERS[1]]
    mid = (stations[0] + stations[-1]) / 2
    children, parts = defaultdict(list), defaultdict(list)
    for tower, ladder in zip(h.TOWERS, h.LADDERS, strict=True):
        children[tower].append(ladder)
    for i, station in enumerate(stations):
        children[owners[i + int(station < mid)]].append(bolts[i])
    for part in model.instances:
        x = part.world_origin_mm[0]
        if part.group.startswith("07_"):
            ladder = part.kind.startswith(("ladder ", "hatch ", "gate ", "cage ", "hinge ", "spring hinge"))
            owner = (h.LADDERS if ladder else h.TOWERS)[int(x > mid)]
        elif part.group.startswith("03_") or part.kind == "portal stay":
            owner = portals[min(range(len(rails)), key=lambda i: abs(rails[i] - x))]
        elif part.kind in h.BOLTS:
            idx = min(range(len(stations)), key=lambda i: abs(stations[i] - x))
            h.require(abs(stations[idx]-x) < 60, "Fastener remote from joint")
            owner = bolts[idx]
        else:
            owner = owners[sum(x > p for p in stations)]
        parts[owner].append(part)
    tree = [h.group(name, parts[name], children[name])
            for name in (*h.LADDERS, *bolts, *spans, *h.RAMPS, *h.TOWERS, *portals)]
    span_group = "SubAsm_01_MainSpan"
    tree.append(h.group(span_group, [], spans, spans[0]))
    root = [span_group, *h.RAMPS, *h.TOWERS, *portals]
    h.require(6 <= len(root) <= 10, "Invalid root inventory")
    tree.append(h.group(model.design_id, [], root, span_group))
    h.verify_tree(model, tree)
    return tree


def _bind(function, **adapters):
    # Local bindings preserve the original package/Bundle checks and avoid
    # mutating the stock CAD module or another concurrent facade instance.
    return FunctionType(function.__code__, {**function.__globals__, **adapters},
                        function.__name__, function.__defaults__, function.__closure__)


build_package = _bind(h.build_package, tree_for=_survey_tree)


class SurveyBundle(Bundle):
    __init__ = _bind(Bundle.__init__, build_package=build_package)
