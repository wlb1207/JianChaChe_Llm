"""R1 module ownership. No native software is needed to compile or audit this tree."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import math

from .schema import canonical_sha256

REF = "SubAsm_Ref_Bridge_And_Rails"
SPANS = "SubAsm_01_MainSpan_Seg"
RAMPS = ("SubAsm_02_Ramp_Left", "SubAsm_03_Ramp_Right")
TOWERS = ("SubAsm_04_EndTower_Left", "SubAsm_05_EndTower_Right")
LADDERS = ("SubAsm_Ladder_Hatch_L", "SubAsm_Ladder_Hatch_R")
INNER = "SubAsm_06_InnerPortals"
BOLTS = ("M20 shank", "bolt head", "hex nut")
SLEEVES = {
    "lock bolt head":"lock bolt shank", "lock nut":"lock bolt shank",
    "bolt head": "M20 shank", "hex nut": "M20 shank", "guide roller": "guide pin",
    "wheel flange": "axle", "machined wheel": "axle", "bearing block": "axle",
    "fixed hinge knuckle":"flap hinge pin", "flap hinge knuckle":"flap hinge pin",
    "gate bearing lug": "gate pin", "spring hinge": "gate pin",
}
ANCHORS = ("root chord", "mid chord", "outer chord", "base sill", "ladder stile",
           "compact header", "M20 shank", "concrete")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def datum_axis(i):
    return max(range(3), key=lambda k: abs(i.world_axis_direction[k]))


def journal_pairs(instances):
    """Find the coaxial, axially overlapping shaft, independent of cut-list order."""
    pairs = {}
    shafts = defaultdict(list)
    for i in instances:
        if i.kind in SLEEVES.values():
            shafts[i.kind].append(i)
    for i in instances:
        if i.kind not in SLEEVES:
            continue
        axis = datum_axis(i)
        def fits(pin):
            lo, hi = pin.world_bounds_mm
            return (datum_axis(pin) == axis and
                    all(abs(pin.world_origin_mm[j]-i.world_origin_mm[j]) < 1e-4
                        for j in range(3) if j != axis)
                    and min(hi[axis], i.world_bounds_mm[1][axis]) >
                    max(lo[axis], i.world_bounds_mm[0][axis])+1e-5)
        pins = [j for j in shafts[SLEEVES[i.kind]] if fits(j)]
        require(len(pins) == 1, f"Ambiguous/missing shaft for {i.instance_id} ({i.kind})")
        pairs[i.instance_id] = pins[0].instance_id
    return pairs


def group(name, instances, children=(), anchor=None):
    instances = list(instances)
    pairs = journal_pairs(instances)
    def order(i):
        priority = ANCHORS.index(i.kind) if i.kind in ANCHORS else len(ANCHORS)
        return (i.instance_id in pairs, priority, i.instance_id)
    ids = [i.instance_id for i in sorted(instances, key=order)]
    members = [*ids, *children]
    require(members and len(set(members)) == len(members), "Empty/duplicate assembly "+name)
    anchor = anchor or members[0]
    require(anchor in members and anchor not in pairs, "Invalid assembly datum "+name)
    safety = {i.instance_id:i.mate_parent_id for i in instances if i.mate_parent_id}
    require(anchor not in safety and set(safety.values())<=set(ids) and
            all(pairs.get(k,v)==v for k,v in safety.items()), "invalid safety tree "+name)
    return dict(name=name, anchor=anchor, parts=ids, children=list(children),
                journal_pairs=pairs, safety_pairs=safety, engineering_release=False)


def tree_for(m):
    """A single owner per part, from R1 joints and actual cut abscissae in the rail frame."""
    source = m.preflight_summary["source_details"]
    if "modules_mm" not in source:
        return [group(m.design_id, m.instances, anchor=m.datum_anchor_id)]
    modules = sorted(source["modules_mm"])
    rails = source["rails_mm"]
    require(modules[0][2] and modules[-1][2] and all(not r[2] for r in modules[1:-1]),
            "Expected two ramps and horizontal modules")
    stations = sorted(source["transport"]["joint_stations_mm"])
    require(len(stations) == len(modules)+1 and all(0 < b-a <= 12500.000001 and
            abs(a-stations[k]) < 1e-5 and abs(b-stations[k+1]) < 1e-5
            for k, (a,b,_) in enumerate(modules)), "Transport boundary mismatch")
    spans = [SPANS+str(k) for k in range(1, len(modules)-1)]
    beam_owners = [TOWERS[0], RAMPS[0], *spans, RAMPS[1], TOWERS[1]]
    portals = [f"SubAsm_{6+k:02d}_Portal_Rail{k+1}" for k in range(len(rails))]
    bolts = [f"SubAsm_07_Splice_Bolts_J{k+1:02d}" for k in range(len(stations))]
    leaves, children = defaultdict(list), defaultdict(list)
    for tower, ladder in zip(TOWERS, LADDERS):
        children[tower].append(ladder)
    # At each joint the complete removable set nests on the inboard side.
    for k, name in enumerate(bolts):
        owner = beam_owners[k + int(stations[k] < (stations[0]+stations[-1])/2)]
        children[owner].append(name)
    for item in m.instances:
        x = item.world_origin_mm[0]
        side = int(x > (stations[0]+stations[-1])/2)
        if item.group.startswith("07_"):
            ladder = item.kind.startswith(("ladder ", "hatch ", "gate ", "cage ", "hinge ", "spring hinge"))
            owner = (LADDERS if ladder else TOWERS)[side]
        elif item.group.startswith("03_") or item.kind == "portal stay":
            owner = portals[min(range(len(rails)), key=lambda k: abs(rails[k]-x))]
        elif item.kind in BOLTS:
            station = min(range(len(stations)), key=lambda k: abs(stations[k]-x))
            require(abs(stations[station]-x) < 60, "Fastener remote from joint")
            owner = bolts[station]
        else:
            owner = beam_owners[sum(x > xx for xx in stations)]
        leaves[owner].append(item)
    bottom_up = [group(name, leaves[name], children[name])
                 for name in [*LADDERS, *bolts, *spans, *RAMPS, *TOWERS, *portals]]
    root = [*spans, *RAMPS, *TOWERS, *portals]
    if len(root) > 10 and len(portals) == 4:
        # Four distinct rail documents. The two adjacent inner portals share a
        # parent to keep ten root entries, without inventing a physical tie.
        bottom_up.append(group(INNER, [], portals[1:3]))
        root = [*spans, *RAMPS, *TOWERS, portals[0], INNER, portals[-1]]
    require(6 <= len(root) <= 10, "Invalid root inventory")
    bottom_up.append(group(m.design_id, [], root, spans[0]))
    verify_tree(m, bottom_up)
    return bottom_up


def verify_tree(m, tree):
    owners = Counter()
    references = Counter()
    names = set()
    for node in tree:
        name = node["name"]
        require(name not in names and set(node["children"]) <= names, "Recursive or missing document")
        require(node["anchor"] in node["parts"]+node["children"] and node["engineering_release"] is False,
                "Invalid datum or release")
        names.add(name)
        owners.update(node["parts"])
        references.update(node["children"])
    require(tree[-1]["name"] == m.design_id and references == Counter(names-{m.design_id}),
            "Assembly path is not a tree")
    require(owners == Counter(i.instance_id for i in m.instances), "R1 inventory mismatch")
    return len(owners)


def document_path(m, name):
    if name == m.design_id:
        return Path(m.assembly_file)
    require(name.startswith("SubAsm_") and Path(name).name == name, "invalid subassembly")
    return Path(m.assembly_file).parent/"subassemblies"/(name+".SLDASM")


def build_package(m, reference=None):
    tree = tree_for(m)
    verify_tree(m, tree)
    value = dict(manifest=m.manifest_sha256, tree=tree, engineering_release=False)
    if reference is not None:
        require(reference.design_id == REF and reference.physics_sha256 == m.physics_sha256
                and Path(reference.assembly_file) == document_path(m, REF), "foreign reference assembly")
        require(not ({i.instance_id for i in reference.instances} & {i.instance_id for i in m.instances}),
                "reference inventory overlaps vehicle")
        value.update(reference=reference.manifest_sha256, reference_tree=tree_for(reference),
                     scene=group(m.design_id+"_BridgeScene", [], [REF, m.design_id], REF))
    value["sha256"] = canonical_sha256(value)
    return value
