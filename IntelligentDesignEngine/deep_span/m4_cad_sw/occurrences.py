"""One occurrence per R1 cut. Compare the actual native readback directly to the STEP reimport."""
from __future__ import annotations

from collections import Counter
import csv
import io
import math
from pathlib import Path

from .bundle import read, digest
from .hierarchy import REF, SPANS, RAMPS, require


def owner_map(b):
    owners = {key:node["name"] for node in b.nodes for key in node["parts"]}
    require(Counter(key for node in b.nodes for key in node["parts"])==Counter(b.instances.keys()),
            "duplicate or omitted R1 ownership")
    for key,inst in b.instances.items():
        require((owners[key]==REF)==inst.group.startswith(("10_","11_")), "BOM role "+key)
    return owners


def angle_map(graph, flags, leaves, stations, *, qualified=False):
    """Recover each weld angle from both member axes and locate the two native cuts."""
    records = []
    masters=dict(graph.get("rigid",()))
    for flag in flags:
        node = flag["node_i"]
        other=flag["node_j"]
        require(masters.get(node,node)==masters.get(other,other) and
                min(node,other)>=1 and max(node,other)<=len(graph["nodes"]),
                "DFM node is not shared")
        point = graph["nodes"][node-1]
        rays, pair = [], []
        for side in ("i", "j"):
            index = flag["beam_"+side]
            require(0 <= index < len(graph["beams"]), "invalid DFM beam index")
            beam = graph["beams"][index]
            part = beam["part"]
            start=flag["node_"+side]
            require(start in (beam["i"], beam["j"]) and part in leaves and
                    flag.get("part_"+side,part)==part and
                    beam["kind"] == flag["kind_"+side] == leaves[part]["kind"],
                    "DFM beam to cut mapping")
            tip = beam["i"] + beam["j"] - start
            require(1 <= tip <= len(graph["nodes"]), "invalid DFM end")
            vector = [v-u for u, v in zip(graph["nodes"][start-1], graph["nodes"][tip-1])]
            length = math.hypot(*vector)
            require(length > 0, "zero length DFM ray")
            rays.append([x/length for x in vector])
            pair.append(dict(part=part, owner=leaves[part]["document"], kind=beam["kind"],
                             occurrence=leaves[part]["component"], beam_index=index))
        cosine = abs(math.fsum(a*b for a,b in zip(*rays)))
        acute = math.degrees(math.acos(min(1.,cosine)))
        require(abs(acute-flag["weld_access_angle_deg"]) < 1.e-7 and
                (acute>=30. and flag["connection"]=="direct tube weld" if qualified else 0.<acute<30.),
                "DFM angle disagrees with native graph")
        records.append(dict(node=node,other_node=other,xyz_mm=point,beams=pair,engineering_release=False,
                            angle_deg=flag["weld_access_angle_deg"], replay_deg=acute,
                            transport_station=any(abs(point[0]-x) < 1.e-6 for x in stations)))
    pairs = {tuple(sorted(b["part"] for b in r["beams"])) for r in records}
    return dict(rows=records, fe_pairs=len(records), distinct_part_pairs=len(pairs),
                at_transport_station=sum(r["transport_station"] for r in records),
                engineering_release=False)


def splice_readback(b, leaves):
    """Compare posed bore centres and native planar seating extents at every R1 split."""
    from .hierarchy import BOLTS, TOWERS
    stations = b.model.preflight_summary["source_details"]["transport"]["joint_stations_mm"]
    spans = [n["name"] for n in b.nodes if n["name"].startswith(SPANS)]
    sequence = [TOWERS[0], RAMPS[0], *spans, RAMPS[1], TOWERS[1]]
    require(len(sequence)==len(stations)+1, "splice path")
    nodes = {n["name"]:n for n in b.nodes}
    groups = [[] for x in stations]
    for key,leaf in leaves.items():
        if leaf["kind"] in (*BOLTS, "bolted splice flange", "flange rib", "tower backing diaphragm"):
            x = leaf["transform"][9]*1000.
            groups[min(range(len(stations)),key=lambda i:abs(stations[i]-x))].append(key)
    result = []
    for i,(x,keys) in enumerate(zip(stations,groups)):
        module = f"SubAsm_07_Splice_Bolts_J{i+1:02d}"
        hardware = nodes[module]
        def parts(kind):
            return sorted(k for k in keys if leaves[k]["kind"]==kind)
        def pos(k):
            return tuple(q*1000. for q in leaves[k]["transform"][9:12])
        def face(k,side):
            return leaves[k]["box_mm"][side][0]
        stacks = parts("M20 shank")
        require(set(hardware["parts"])=={k for kind in BOLTS for k in parts(kind)} and
                all(leaves[k]["document"]==module for k in hardware["parts"]) and
                all(len(parts(kind))==16 for kind in BOLTS), "split fastener ownership")
        gaps, offsets, sides = [], [], []
        for side in (0,1):
            owner = sequence[i+side]
            plates,ribs,diaphragms = [[k for k in parts(kind) if leaves[k]["document"]==owner]
                           for kind in ("bolted splice flange","flange rib","tower backing diaphragm")]
            tower=owner in TOWERS
            require(len(plates)==4 and (len(ribs),len(diaphragms))==((0,8) if tower else (8,0)),
                    "flange side "+owner)
            seats = {}
            backing,clearances = {},[]
            def mid(k,axis):
                lo,hi=leaves[k]["box_mm"]
                return (lo[axis]+hi[axis])/2.
            def plate_for(k):
                return min(plates,key=lambda p:math.hypot(mid(k,1)-mid(p,1),mid(k,2)-mid(p,2)))
            require(Counter(map(plate_for,ribs+diaphragms))==Counter({k:2 for k in plates}),
                    "reinforcement pairing "+owner)
            for k in plates:
                mat = leaves[k]["transform"]
                spec = b.parts[leaves[k]["part"]]
                require(len(spec.holes_mm)==4 and abs(mat[6]-1.)<1.e-8, "flange orientation")
                gaps.append(abs(face(k,1-side)-x))
                for u,v,d,depth in spec.holes_mm:
                    yz = [mat[a]*u+mat[a+3]*v+mat[a+9]*1000. for a in (1,2)]
                    pin = min(stacks,key=lambda s:math.dist(pos(s)[1:],yz))
                    require(pin not in seats and d==22. and
                            b.parts[leaves[pin]["part"]].section_width_mm==20. and
                            abs(face(k,1)-face(k,0)-depth)<.01, "flange bore")
                    offsets.append(math.dist(pos(pin)[1:],yz))
                    sleeve, = [s for s,p in hardware["journal_pairs"].items() if p==pin and
                               leaves[s]["kind"]==("bolt head","hex nut")[side]]
                    gaps.append(abs(face(sleeve,1-side)-face(k,side)))
                    seats[pin]=k
            require(set(seats)==set(stacks), "unmatched flange bore")
            for rib in ribs:
                k=plate_for(rib)
                gaps.append(abs(face(rib,1-side)-face(k,side)))
                lo,hi=leaves[rib]["box_mm"]
                gaps.extend([abs(mid(rib,2)-mid(k,2)),abs(hi[2]-lo[2]-10.)])
                for pin,plate in seats.items():
                    if plate==k:
                        z=pos(pin)[2]
                        clearances.append(max(lo[2]-z,z-hi[2])-25.)
            if clearances:
                require(len(clearances)==32 and min(clearances)>49.99,"M20 tool access "+owner)
            for key in diaphragms:
                k=plate_for(key)
                lo,hi=leaves[key]["box_mm"]
                receiver,=[j for j,v in leaves.items() if v["document"]==owner and
                           v["kind"] in ("tower post","sill end shoe") and
                           abs(mid(j,0)-mid(key,0))<.01 and abs(mid(j,2)-mid(key,2))<.01 and
                           v["box_mm"][0][1]<=lo[1] and hi[1]<=v["box_mm"][1][1]]
                backing[key]=receiver
                wall=b.parts[leaves[receiver]["part"]].wall_thickness_mm
                gaps.extend([abs(face(receiver,1-side)-face(k,side)),
                             abs(abs(mid(key,1)-mid(k,1))-60.),abs(hi[1]-lo[1]-10.)])
                require(0.<wall<40.,"missing RHS wall")
                for axis in (0,2):
                    a,bound=leaves[receiver]["box_mm"]
                    gaps.extend([abs(lo[axis]-a[axis]-wall),abs(bound[axis]-hi[axis]-wall)])
            sides.append(dict(owner=owner,flanges=plates,ribs=ribs,seats=seats,
                              diaphragms=backing,tool_clearance_mm=min(clearances,default=None)))
        for pin in stacks:
            left,right = [s["seats"][pin] for s in sides]
            gaps.append(abs(face(left,1)-face(right,0)))
        require(max(gaps)<.01 and max(offsets)<.01, "splice alignment "+module)
        result.append(dict(x_mm=x,module=module,sides=sides,stacks=len(stacks),
                           max_seat_error_mm=max(gaps),max_bore_offset_mm=max(offsets),
                           engineering_release=False))
    return result


def compare(b, occt, documents):
    owners = owner_map(b)
    root = Path(occt["step"]).parent
    cut = read(root/"cut.json")
    ledger = cut["items"]+cut["references"]
    reference = {p["id"] for p in cut["references"]}
    require(digest(root/"cut.json")==occt["occt"]["cut_sha256"] and
            cut["step_sha256"]==occt["occt"]["step_sha256"] and
            Counter(row["id"] for row in ledger)==Counter(owners.keys()),"unverified STEP ledger")
    index = read(root/"index.json")
    boxes = {r["id"]:r["box"] for r in index["rows"]}
    require(len(boxes)==len(index["rows"])==len(owners) and index["step"]==cut["step_sha256"],
            "unverified STEP extents")
    pure,ref,scene = (documents[key] for key in (b.model.design_id,REF,b.scene))
    buf = io.StringIO(newline="")
    writer = csv.writer(buf,lineterminator="\n")
    writer.writerow(["vehicle","r1_id","role","subassembly","part","kind","material","callout",
                     "direct_datum","constraint_status","pure_occurrence","scene_occurrence",
                     "r1_net_mm3","step_mm3","sw_mm3","sw_step_volume_rel","sw_step_bounds_mm",
                     "r1_net_kg","step_kg","sw_kg","sw_part_path","engineering_release"])
    losses, drift, masses, steps, widths = [],[],[],[],{}
    for row in sorted(ledger,key=lambda p:p["id"]):
        key = row["id"]
        owner = owners[key]
        excluded = key in reference
        require((owner==REF)==excluded and row["quantity"]==1, "reference mixing "+key)
        part = b.parts[b.instances[key].part_key]
        local = ref if excluded else pure
        leaf,outer = local["leaves"][key], scene["leaves"][key]
        readback = local["templates"][part.part_key]
        state = documents[owner]["components"][key]
        require(outer["component"].endswith("/"+leaf["component"]) and
                leaf["document"]==outer["document"]==owner and
                leaf["owner_fixed"]==outer["owner_fixed"]==state["fixed"] and
                row["material"]==readback["grade"]==part.material_grade and
                leaf["part"]==outer["part"]==part.part_key and row["kind"]==leaf["kind"],
                "inconsistent assembly path, material or part "+key)
        error = max(abs(o["templates"][part.part_key]["volume_mm3"]/row["volume_mm3"]-1.)
                    for o in (local,scene))
        delta = max(abs(a[i][j]-boxes[key][i][j]) for a in (leaf["box_mm"],outer["box_mm"])
                    for i in range(2) for j in range(3))
        require(error<=1.e-4 and delta<=.05, f"STEP mismatch {key}, volume {error}, bounds {delta}")
        losses.append(error)
        drift.append(delta)
        if not excluded:
            masses.append(readback["mass_kg"])
            steps.append(row["unit_mass_kg"])
        if owner.startswith(SPANS) or owner in RAMPS:
            lo,hi=leaf["box_mm"]
            bounds=widths.setdefault(owner,[lo[0],hi[0]])
            bounds[0]=min(bounds[0],lo[0])
            bounds[1]=max(bounds[1],hi[0])
        writer.writerow([b.model.design_id,key,"reference" if excluded else "vehicle",owner,
                         part.part_key,row["kind"],part.material_grade,row["section"],state["fixed"],
                         state["constraint_status"],"" if excluded else leaf["component"],outer["component"],
                         part.volume_mm3,row["volume_mm3"],readback["volume_mm3"],error,delta,
                         part.unit_mass_kg,row["unit_mass_kg"],readback["mass_kg"],readback["path"],False])
    spans = {name:hi-lo for name,(lo,hi) in widths.items()}
    require(spans and max(spans.values())<=12500.+1.e-6 and
            abs(math.fsum(masses)/pure["physical"]["mass_kg"]-1.)<1.e-6 and
            abs(math.fsum(steps)/b.model.expected_mass_kg-1.)<1.e-6,"transport or net mass parity")
    return dict(total=len(owners), vehicle=len(masses), reference=len(reference),
                direct_member_span_x_mm=spans, step_max_volume_relative_error=max(losses),
                step_max_extent_error_mm=max(drift),sum_native_vehicle_kg=math.fsum(masses),
                sum_step_vehicle_kg=math.fsum(steps),engineering_release=False), buf.getvalue()
