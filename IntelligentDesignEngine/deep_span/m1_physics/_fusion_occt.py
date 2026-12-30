# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "manifold3d==3.3.2"]
# ///
"""Independent OCCT fusion audit for the load-bearing and full assemblies.

Every reported intersection comes from the stock OCCT Boolean operation on
the actual STEP solids. The moving frame, stationary rail end assemblies
and complete mechanical inventory have separate physical boundaries.
"""
from pathlib import Path
from collections import Counter
import hashlib
import json
import math
import time
import sys
import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.TopTools import TopTools_ListOfShape

GATE_KINDS=frozenset(("gate pin","spring hinge","hinge leaf",
                      "hatch safety bar","gate latch","gate hinge stile",
                      "gate latch stile","gate toe"))
STOP_KINDS=frozenset(("rail_end_seat","rail_end_buffer_bracket","rail_end_rubber_buffer"))


def _fuse_once(shapes):
    if not shapes:
        return None
    args=TopTools_ListOfShape()
    args.Append(shapes[0].wrapped)
    tools=TopTools_ListOfShape()
    for shape in shapes[1:]:
        tools.Append(shape.wrapped)
    op=BRepAlgoAPI_Fuse()
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetRunParallel(False)
    op.SetNonDestructive(False)
    op.Build()
    if not op.IsDone():
        raise ArithmeticError("OCCT Boolean failed")
    return cq.Shape.cast(op.Shape())


def union(shapes):
    return _fuse_once(list(shapes))


def _layer(rows, solids, predicate):
    return [(s,r) for s,r in zip(solids,rows) if predicate(r)]


def _pairwise_overlap(shapes):
    """Measure actual solid-solid volumetric intersections independently."""
    boxes=[s.BoundingBox() for s in shapes]
    total=0.0
    # Sweep the exact AABBs along X before invoking the OCCT Boolean.  This
    # changes only candidate enumeration.  Every pair with intersecting
    # volumes remains in the candidate set and every reported volume still
    # comes from the actual solid intersection.
    order=sorted(range(len(shapes)),key=lambda i:boxes[i].xmin)
    active=[]
    for i in order:
        bi=boxes[i]
        active=[j for j in active if boxes[j].xmax>=bi.xmin]
        first=shapes[i]
        for j in active:
            bj=boxes[j]
            if (bi.ymax<bj.ymin or bj.ymax<bi.ymin or
                    bi.zmax<bj.zmin or bj.zmax<bi.zmin):
                continue
            volume=float(first.intersect(shapes[j]).Volume())
            if volume>0.0:
                total+=volume
        active.append(i)
    return total


def _fuse_report(items, label):
    if not items:
        return dict(layer=label,input_solids=0,volume_in=0.0,output_solids=0,
                    volume_out=0.0,boolean_overlap_mm3=0.0,
                    declared_contact_volume_mm3=0.0,unclassified_overlap_mm3=0.0,
                    relative_volume_error=0.0,valid=True,internal_mm3=0.0,
                    one_solid=True,error=None,solid_centres=[],solid_attribution=[])
    start=time.monotonic()
    source=[s for s,_ in items]
    rows=[r for _,r in items]
    volume_in=math.fsum(s.Volume() for s in source)
    pairwise_overlap=_pairwise_overlap(source)
    try:
        merged=union(source)
        output=len(merged.Solids())
        valid=bool(merged.isValid())
        volume_out=float(merged.Volume())
        volume_balance_residual=volume_in-volume_out
        boolean_overlap=volume_balance_residual
        # Face-to-face weld contacts have zero volume.  No contact ledger,
        # tolerance, or kind-based exemption is allowed to alter this value.
        rel=abs(volume_balance_residual)/max(volume_in,1.0)
        centres=[list(map(float,(x.Center().x,x.Center().y,x.Center().z)))
                 for x in merged.Solids()]
        attribution=[]
        for index,shape in enumerate(merged.Solids()):
            centre=shape.Center()
            candidates=[]
            for s,row in items:
                b=s.BoundingBox()
                if (b.xmin-1e-7<=centre.x<=b.xmax+1e-7 and
                    b.ymin-1e-7<=centre.y<=b.ymax+1e-7 and
                    b.zmin-1e-7<=centre.z<=b.zmax+1e-7):
                    candidates.append(row)
            if not candidates:
                candidates=[min(rows,key=lambda r:sum((float(a)-float(b))**2
                    for a,b in zip(r.get("centroid_mm",(0,0,0)),centre.toTuple())))]
            kinds=Counter(r.get("kind") for r in candidates)
            attribution.append(dict(solid_index=index+1,centroid_mm=centres[index],
                                    candidate_part_ids=[r["id"] for r in candidates[:20]],
                                    candidate_kind_counts=dict(kinds),
                                    candidate_count=len(candidates)))
        result=dict(layer=label,input_solids=len(source),volume_in=volume_in,
                    output_solids=output,volume_out=volume_out,
                    boolean_overlap_mm3=boolean_overlap,
                    pairwise_overlap_mm3=pairwise_overlap,
                    volume_balance_residual_mm3=volume_balance_residual,
                    declared_contact_volume_mm3=0.0,
                    declared_contact_records=0,
                    unclassified_overlap_mm3=pairwise_overlap,
                    relative_volume_error=rel,valid=valid,
                    internal_mm3=pairwise_overlap,
                    one_solid=bool(valid and output==1 and pairwise_overlap==0.0 and rel<=1e-6),
                    error=None,solid_centres=centres,
                    solid_attribution=attribution)
    except Exception as ex:
        result=dict(layer=label,input_solids=len(source),volume_in=volume_in,
                    output_solids=None,volume_out=None,boolean_overlap_mm3=None,
                    declared_contact_volume_mm3=None,declared_contact_records=0,
                    unclassified_overlap_mm3=None,relative_volume_error=None,
                    valid=None,internal_mm3=None,one_solid=False,
                    error=type(ex).__name__+": "+str(ex),solid_centres=[],
                    solid_attribution=[])
    result["elapsed_s"]=time.monotonic()-start
    return result


def audit(cad):
    cad=Path(cad)
    path=next(cad.glob("*.step"))
    index=json.loads((cad/"index.json").read_bytes())
    rows=index["rows"]
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    proof=json.loads((cad/"occt.json").read_bytes())
    if proof["step_sha256"]!=sha:
        raise ValueError("STEP/clearance proof mismatch")
    solids=cq.importers.importStep(str(path)).solids().vals()
    if sha!=index["step"] or len(solids)!=len(rows):
        raise ValueError("STEP/index mismatch")
    vehicle=lambda r: r.get("group","")[:2] not in ("10","11")
    contacts=json.loads((cad/"contacts.json").read_bytes()) if (cad/"contacts.json").exists() else {}
    fixed=[r for r in rows if vehicle(r) and r.get("rail_fixed")]
    if {r["id"] for r in fixed}!={r["id"] for r in rows if r["kind"] in STOP_KINDS}:
        raise ValueError("unclassified rail stop")
    stops={}
    if fixed:
        # A stationary stop is connected via the rail. Verify each complete
        # unit separately, and retain it in the full overlap audit.
        paths={seat:rail for seat,rail,strip,wheel in contacts["rail_contact_paths"]}
        seats=[r for r in fixed if r["kind"]=="rail_end_seat"]
        if len(fixed)!=3*len(seats) or paths!={r["id"]:r["mate_parent_id"] for r in seats}:
            raise ValueError("missing rail stop path")
        for seat in seats:
            bracket,=[r for r in fixed if r["mate_parent_id"]==seat["id"]]
            block,=[r for r in fixed if r["mate_parent_id"]==bracket["id"]]
            if {seat["kind"],bracket["kind"],block["kind"]}!=STOP_KINDS:
                raise ValueError("invalid rail stop chain")
            ids={seat["id"],bracket["id"],block["id"]}
            result=_fuse_report(_layer(rows,solids,lambda r:r["id"] in ids),"fixed_"+seat["id"])
            if not result["one_solid"]:
                raise ValueError("disconnected or interfering rail stop "+seat["id"])
            stops[seat["id"]]=result
    layer_a=_fuse_report(_layer(rows,solids,
                       lambda r: vehicle(r) and not r.get("rail_fixed") and r.get("kind") not in GATE_KINDS),
                       "A_load_bearing_vehicle_structure")
    layer_b=_fuse_report(_layer(rows,solids,vehicle),
                         "B_full_vehicle_mechanical_assembly")
    non_weld=[r for r in rows if vehicle(r) and r.get("joint")!="weld"]
    breakdown=Counter((r.get("kind"),r.get("joint")) for r in non_weld)
    gate_parts=[]
    for index,(row,shape) in enumerate(zip(rows,solids)):
        if vehicle(row) and row.get("kind") in GATE_KINDS:
            gate_parts.append(dict(id=row["id"],kind=row["kind"],joint=row.get("joint"),
                                   centroid_mm=list(map(float,shape.Center().toTuple()))))
    diagnosis=dict(contact_graph_components=len(contacts.get("sizes",[])),
        contact_graph_sizes=contacts.get("sizes",[]),
        movable_gate_kinds=sorted(GATE_KINDS),movable_gate_parts=gate_parts,
        stationary_parts=[r["id"] for r in fixed],layer_a_exclusion_count=len(gate_parts)+len(fixed),
        non_welded_breakdown={f"{k[0]}|{k[1]}":v for k,v in breakdown.items()},
        solid_attribution={"layer_a":layer_a.get("solid_attribution",[]),
                           "layer_b":layer_b.get("solid_attribution",[])})
    return dict(engineering_release=False,source=sha,
        criterion="Layer A checks the moving frame without the entrance gates. Each fixed rail stop must be a single valid solid. Layer B includes the complete inventory.",
        stationary_rail_stops=stops,
        gate_kinds=sorted(GATE_KINDS),layer_a=layer_a,layer_b=layer_b,
        welded_primary=layer_a,welded_primary_solids=layer_a.get("output_solids"),
        welded_primary_valid=layer_a.get("valid"),
        welded_primary_relative_volume_error=layer_a.get("relative_volume_error"),
        welded_primary_internal_mm3=layer_a.get("internal_mm3"),
        full_vehicle=layer_b,full_vehicle_solids=layer_b.get("output_solids"),
        full_vehicle_internal_mm3=layer_b.get("internal_mm3"),bridge_mm3=proof["bridge_mm3"],
        reference_reference_mm3=proof.get("reference_reference_mm3"),
        contact_graph_components=len(contacts.get("sizes",[])),
        components=len(contacts.get("sizes",[])) or 1,diagnosis=diagnosis,
        worker=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


def run(cad):
    result=audit(cad)
    path=Path(cad)/"fusion_t1.json"
    path.write_text(json.dumps(result,ensure_ascii=False,sort_keys=True,allow_nan=False),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    return result


if __name__=="__main__":
    run(sys.argv[1])
