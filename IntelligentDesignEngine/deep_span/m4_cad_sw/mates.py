"""SolidWorks v26 assembly constraints. Selection mark 1 is the AddMate5 pair."""
from __future__ import annotations

from collections import Counter
import math

from .features import checked, get, ref
from .hierarchy import require
from .manufacturing import catalogue

COINCIDENT, CONCENTRIC, DISTANCE, LOCK = 0, 1, 5, 16
LABEL = {COINCIDENT:"Coincident", CONCENTRIC:"Concentric", DISTANCE:"Distance", LOCK:"Lock"}
FULLY_CONSTRAINED = 3

def safety_links(records, adj):
    """Replace incidental proximity by directed physical connections in place."""
    ids = {p["part_id"]:i for i,p in enumerate(records)}
    children = {i for i,p in enumerate(records) if p["kind"] in catalogue.BY_KIND}
    for i,edges in enumerate(adj):
        adj[i] = [] if i in children else [(k,d) for k,d in edges if k not in children]
    for i in sorted(children):
        row = records[i]
        parent = ids.get(row["mate_parent_id"])
        datum = parent is None and row["kind"]=="rail_end_seat"
        if datum:
            parent = ids.get(row["vehicle_datum_id"])
        require(parent is not None and records[parent]["kind"] in catalogue.SAFETY_PARENT[row["kind"]],
                "invalid safety mate parent "+row["part_id"])
        base = records[parent]
        gap = math.sqrt(sum(max(0.,a-d,c-b)**2 for a,b,c,d in zip(
            *row["world_bounds_mm"], *base["world_bounds_mm"])))
        if datum:
            # This constraint defines the surveyed operating position only.
            # The seat bears on the excluded rail in the bridge scene.
            require(abs(base["world_origin_mm"][0]-row["world_origin_mm"][0])<100.,
                    "rail end datum on wrong track")
        else:
            require(gap<=1.e-5,"separated mounting faces "+row["part_id"])
        row["mate_parent_id"] = base["part_id"]
        row["mate_note"] = ("fixed rail end station in registered track frame" if datum
                            else "safety equipment mounting interface")
        adj[parent].append((i,gap))


def add(doc, kind, first, second, *, interface, distance_mm=0., flip=False, lock_rotation=False):
    """Never accept an error flag, a positioning-only move or an untyped dispatch."""
    status = ref()
    d = abs(distance_mm)/1000.
    try:
        mate = doc.AddMate5(kind, 2, flip, d, d, d, 0., 0., 0., 0., 0.,
                            False, lock_rotation, 0, status)
        if mate is None or status.value != 1 or int(get(mate, "Type")) != kind:
            raise RuntimeError(f"AddMate5 {LABEL[kind]} {first}/{second} failed, "
                               f"status={status.value}, interface={interface}")
        return dict(method="AddMate5", type=LABEL[kind], status=status.value,
                    endpoints=[first, second], interface=interface, lock_rotation=lock_rotation,
                    distance_mm=distance_mm, flip=flip)
    finally:
        doc.ClearSelection2(True)


def lock(doc, left, right, first, second):
    """Weldment/rigid datum. The LOCK mate retains the exact non-orthogonal relative transform."""
    checked(left.SelectByMark(False, 1), "lock base "+first)
    checked(right.SelectByMark(True, 1), "lock target "+second)
    return add(doc, LOCK, first, second, interface="rigid relative pose")


def planes(obj):
    p = get(obj, "FirstFeature")
    out = []
    while p is not None:
        if get(p, "GetTypeName2") == "RefPlane":
            out.append(p)
            if len(out) == 3:
                return out
        p = get(p, "GetNextFeature")
    raise RuntimeError("A Front/Top/Right datum is missing")


def datums(doc, left, right, first, second):
    """Sibling assemblies share the R1 origin, rail centre datum and running plane offsets."""
    records = []
    for a, b, label in zip(planes(left), planes(right), ("Front/Z", "Top/Y", "Right/X")):
        checked(a.Select2(False, 1), "select source "+label)
        checked(b.Select2(True, 1), "select target "+label)
        records.append(add(doc, COINCIDENT, first, second, interface=label))
    return records


def cylinder(comp):
    """Pick the coaxial machining face, including split periodic cylinders."""
    body, = comp.GetBodies2(0)
    choices = []
    for face in get(body, "GetFaces"):
        surface = get(face, "GetSurface")
        if surface is None or not get(surface, "IsCylinder"):
            continue
        data = get(surface, "CylinderParams")
        if math.hypot(*data[:2]) < 1.e-7 and abs(abs(data[5])-1.) < 1.e-7:
            choices.append((float(data[6])*1000, face))
    if not choices:
        raise RuntimeError("Missing coaxial face "+str(get(comp, "Name2")))
    return min(choices, key=lambda entry:entry[0])


def journal(doc, left, right, a, b):
    """Lock rotation on a real pin/bore concentric mate. The Front datum sets axial position."""
    first, second = a.instance_id, b.instance_id
    mark = get(get(doc, "SelectionManager"), "CreateSelectData")
    mark.Mark = 1
    radii = []
    for component, append in ((left, False), (right, True)):
        radius, face = cylinder(component)
        checked(face.Select4(append, mark), f"journal cylinder {first}/{second}")
        radii.append(radius)
    require(radii[0] <= radii[1]+1.e-5, "Shaft larger than bore")
    rec = add(doc, CONCENTRIC, first, second, interface="pin and bore", lock_rotation=True)
    rec["radii_mm"] = radii
    delta = [b.world_origin_mm[i]-a.world_origin_mm[i] for i in range(3)]
    d = sum(x*y for x,y in zip(delta, a.world_axis_direction))
    checked(planes(left)[0].Select2(False, 1), "pin datum")
    checked(planes(right)[0].Select2(True, 1), "bore datum")
    axial = add(doc, DISTANCE if abs(d)>1.e-6 else COINCIDENT, first, second,
                interface="axial seat", distance_mm=d, flip=d < -1.e-6)
    return [rec, axial]


def endpoint(comp, reverse):
    # Assembly datum mates in v26 can point to the native root component.
    # Its transient localized title changes on SaveAs. Resolve only a true root
    # (or a document-level datum) to the assembly and reject unknown children.
    if comp is None or get(comp,"IsRoot"):
        return "$assembly"
    return reverse[str(get(comp,"Name2"))]


def actual_mates(doc, records, occurrence):
    """Count the native mate subfeatures independently of the construction log."""
    feat = get(doc, "FirstFeature")
    result = []
    reverse = {v:k for k,v in occurrence.items()}
    while feat is not None:
        if get(feat, "GetTypeName2") == "MateGroup":
            child = get(feat, "GetFirstSubFeature")
            while child is not None:
                tp = str(get(child, "GetTypeName2"))
                if tp.startswith("Mate") and tp not in ("MateGroup", "MateFolder"):
                    obj = checked(get(child, "GetSpecificFeature2"), "read mate "+tp)
                    num = int(get(obj, "GetMateEntityCount"))
                    kind = LABEL[int(get(obj, "Type"))]
                    require(not get(child, "IsSuppressed") and num == 2, "suppressed or incomplete mate "+tp)
                    names = []
                    for index in range(num):
                        entity = obj.MateEntity(index)
                        comp = get(entity, "ReferenceComponent")
                        names.append(endpoint(comp,reverse))
                    result.append(dict(name=str(get(child, "Name")), feature=tp, type=kind, endpoints=names))
                child = get(child, "GetNextSubFeature")
        feat = get(feat, "GetNextFeature")
    def signature(items):
        return Counter((m["type"], *sorted(m["endpoints"])) for m in items)
    a, b = signature(records), signature(result)
    require(a == b, f"Mate tree differs from AddMate5, missing={list((a-b).items())[:4]}, "
            f"extra={list((b-a).items())[:4]}")
    return result
