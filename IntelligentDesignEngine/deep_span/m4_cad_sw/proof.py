"""R2 acceptance checks independent of the creating COM process."""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

from .bundle import read, digest, write
from .hierarchy import require, REF
from .r2_worker import VEHICLES, DOCS
from .views import R2_VIEWS, SCENE_VIEWS, detail_plan, orientation, projected_bounds, tower_extremes


def qualification(key,m,occt,raw=None):
    from .r2_worker import RUN_ID
    from ..m1_physics.stability_checks import RHS_STOCK
    a,stats = m["ssot"],m["metrics"]
    require(not m["failures"] and m["vehicle"]==VEHICLES[key],"M2 gates")
    dfm=m["dfm"]
    joints=m["splices"]
    require(m["run_id"]==RUN_ID and dfm["passed"] and stats["dfm_passed"]
            and 30.<=dfm["min_weld_angle_deg"]==min(v["weld_access_angle_deg"] for v in m["direct_welds"])
            and not m["angles_below_30"] and dfm["max_wall_thickness_ratio"]<=2.5
            and [s["x_mm"] for s in dfm["splice_stations"]]==m["cuts"][1:-1]
            and dfm["segment_lengths_mm"]==[b-a for a,b in zip(m["cuts"],m["cuts"][1:])]
            and max(dfm["segment_lengths_mm"])<=12500. and joints
            and all(sum(p["x_mm"]==x for p in joints)==4 for x in m["cuts"][1:-1])
            and all(min(p["kry_nmm_rad"],p["krz_nmm_rad"],p["mass_kg"])>0.
                    and len(p["hardware_ids"])==18 for p in joints)
            and m["splice_kg"]==math.fsum(p["mass_kg"] for p in joints),"DFM and flange gates")
    stability,support=stats["stability"],stats["support"]
    sizes=read(DOCS/"steel_schedule_source.json")
    schedule=m["stock"]["schedule"]
    def size_code(dims):
        h,b,t=dims
        return ("F" if h==b else "J")+f"{h:g}×{b:g}×{t:g}"
    require(sizes["standard"]=="GB/T 6728-2025"
            and {size_code(d) for d in RHS_STOCK}==set(sizes["matched_design_sizes"])
            and sum(r["count"] for r in schedule)==m["stock"]["count"]
            and all(tuple(r["size_mm"]) in RHS_STOCK and r["count"]>0 for r in schedule),
            "stock schedule gates")
    from ..m1_physics.stability_checks import slenderness_screen
    require(stability["slenderness"]==slenderness_screen(stability["members"]) and
            stability["slenderness"]["passed"] and not stability["slenderness"]["failed_parts"],
            "compression length check")
    require(stability["passed"] and len(stability["members"])==stability["cuts"]
            and all(0.<v["phi"]<=1. and 0.<=v["column_ratio"]<=1. and 0.<v["wall_ratio"]<=1.
                    for v in stability["members"]) and support["passed"]
            and [s["gap_mm"] for s in support["scenarios"]]==[0.,.5,1.,2.]
            and all(v["states"]==216 and not v["open_states"] and
                    v["worst_rail"]["min_rail_kn"]>=6. and v["worst_seat"]["min_seat_kn"]>0.
                    for v in support["scenarios"])
            and m["stock"]["passed"] and not m["stock"]["unlisted"]
            and all(v["listed"] for v in m["stock"]["schedule"])
            and a["truck"]["open_top"] and a["truck"]["wheel_strip_gap_mm"]==0.
            and a["truck"]["hanger_swept_clearance_mm"]>0 and max(a["finish"]["rear_toe_offsets_mm"])==0.
            and a["finish"]["shank_tip_to_seat_mm"]>=50.,"member, support or stock gates")
    require(len(stats["signed_static"])==216 and stats["wind"]["impact"]>1.
            and set(stats["wind"]["screens"])=={"1","-1"} and all(
                v["node_count"]==len(v["nodes"])>4 and 0<v["max_node_fraction"]<.1 and
                all(v["zone_fractions"][z]>0 for z in ("left tower","span","right tower"))
                for v in stats["wind"]["screens"].values()),"distributed wind coverage")
    effect=stats["wind_attribution"]
    parked=[c for c in stats["signed_static"] if c["impact"]==1.]
    require(len(parked)==len(effect["cases"])==12 and
            [c["sign"] for c in effect["audit"]]==[1,-1] and
            all(len(set(c["tower_nodes"]))==2 and len(c["residual_per_n"])==6
                and max(map(abs,c["residual_per_n"]))<1.e-8 and
                c["distributed_nodes"]==stats["wind"]["screens"][str(c["sign"])]["node_count"]
                for c in effect["audit"]) and
            all(a["state"]==b["state"] and a["wind_n"]==b["wind_n"] and a["pair_knm"]>0.
                and math.isclose(a["distributed_knm"],b["tower"]["moment_knm"],rel_tol=1.e-7)
                for a,b in zip(effect["cases"],parked,strict=True)) and
            all(effect[k]==max(c[k] for c in effect["cases"]) for k in ("pair_knm","distributed_knm")),
            "LC5 equal-wrench attribution")
    contacts=stats["signed_contacts"]
    order=[(s["gap_mm"],c["state"]) for s in support["scenarios"] for c in stats["signed_static"]]
    require([(r["gap_mm"],r["state"]) for r in contacts]==order and len(contacts)==864 and
            all(len(support["seat_node_ids"])==len(r["seat_kn"])==len(r["opening_mm"])==
                len(r["travel_mm"])==len(r["guide_kn"])==len(r["linear_seat_kn"])==2*len(r["rail_kn"])
                and min(r["seat_kn"])>0. and min(r["rail_kn"])>=6. and abs(r["net_change_n"])<.01
                and max(map(abs,r["opening_mm"]))<1.e-6 and max(map(abs,r["travel_mm"]))<=r["gap_mm"]+1.e-7
                and all(abs(total-sum(r["seat_kn"][2*i:2*i+2]))<1.e-8 for i,total in enumerate(r["rail_kn"]))
                for r in contacts),"incomplete signed contact history")
    eigen=stats["spatial_stability"]
    require(eigen["method"]==stats["kg_method"] and eigen["internal_dofs"]>0
            and eigen["states"]==216 and 0.<=eigen["condensation_error"]<1.e-6
            and eigen["root_residuals"].keys()==stats["kg_states"].keys()
            and all(0.<=v<1.e-5 for v in eigen["root_residuals"].values())
            and stats["kg_states"][stats["kg_state"]]==stats["lambda_cr"],
            "incomplete spatial buckling solution")
    size = a["total_parts"]
    require(m["vehicle"]==VEHICLES[key] and not m["failures"] and m["engineering_release"] is False
            and not a["engineering_release"] and m["spec"]["interface_lock"] is True
            and all(math.isfinite(v) and v<=1 for v in m["ratios"].values())
            and stats["peak"]<=(5.5 if key=="fish" else 6.) and stats["rail_kn"]>0 and stats["seat_kn"]>0
            and max(stats[k] for k in ("peak_util","live_arm","live_bay"))<=1
            and stats["k_nom"]>=1.50 and min(stats["k_105"],stats["k_park"])>=1.25
            and stats["lambda_cr"]>=2.2 and not stats["kg_screened"]
            and len(stats["kg_states"])==stats["states"]==216
            and stats["lambda_cr"]==min(stats["kg_states"].values())
            and m["deck"]["passed"] and m["loaded_clearance"]["clearance_pass"], "M2 gates")
    require(a["ends"]["checked_parts"]==size and a["ends"]["contact_coverage_pct"]==100.
            and 0<=a["ends"]["max_end_gap_mm"]<=.5 and a["artifacts"]["min_post_spacing_mm"]>=350.
            and a["artifacts"]["waist_brackets"]==a["artifacts"]["landing_brackets"]==0
            and a["artifacts"]["waist_clear_width_mm"]==1160. and a["artifacts"]["landing_toe_returns"]==4
            and a["ends"]["waist_post_seats"]>0 and a["ends"]["diaphragm_seats"]==64
            and a["flanges"]["minimum_rib_to_wrench_gap_mm"]>=50.
            and a["stays"]["a_frames"]==a["stays"]["longitudinal_z"]==2*len(m["rails"])
            and a["stays"]["transverse_x"]==4*len(m["rails"])
            and a["clash"]["zero_clash"] and not a["clash"]["clashes"]
            and a["clash"]["internal_mm3"]==a["clash"]["bridge_mm3"]==a["clash"]["clash_count"]==0
            and a["mapping"]["illegal_cerig_count"]==a["mapping"]["rhs_to_rect_count"]==0
            and a["mapping"]["connected_components"]==1,"R1 gates")
    require(m["physics_sha256"]==a["physics_sha256"]==occt["physics_sha256"] and
            m["parts_sha256"]==occt["occt"]["parts_sha256"] and occt["sizes"]==[size] and
            occt["occt"]["internal_mm3"]==occt["occt"]["bridge_mm3"]==occt["occt"]["reference_reference_mm3"]==0. and
            occt["engineering_release"] is False and all(occt["endpoints"]) and
            not occt["isolated"] and not occt["route_hits"],"OCCT gates")
    if key=="custom":
        require(raw and m["spec"]["bridge"]==raw["spec"]["bridge"] and
                m["spec"]["bridge"]["span"]==38000 and m["contours"]==raw["contours"] and
                len(m["contours"])==3 and len(a["access"]["duct_over_body_mm"])==2
                and min(a["access"]["duct_over_body_mm"])>0.
                and len(m["rails"])==4 and m["rails"]==raw["rails"] and
                m["spec"]["web_topology"]==["x_brace"]*3 and m["spec"]["portal_stays"]=="spatial_xz"
                and raw["metrics"]["peak"]>6. and raw["metrics"]["rail_kn"]<0
                and m["physics_sha256"]!=raw["physics_sha256"], "unverified custom bridge identity")


def audit_values(item, m, actual):
    """Reconstruct the comparison from the binary extraction ledger, including both FRF axes."""
    from .r2_physics import paired_metrics
    summary = dict(actual["summary"])
    frf = actual["frf_broadband"]
    require(item["log"] == {k:actual[k] for k in item["log"]} and
            item["frf"] == frf and frf["band_hz"] == [1.35, 3.30] and
            summary["broadband_peak_acc"] == max(frf[a+"2"]["m36"]["acc"] for a in "YZ")
            and summary["lambda_cr"] == min(row["lambda_cr"] for row in actual["cases"])
            and len(actual["native"]["walking"]["hz"]) == 36
            and len(actual["native"]["braking"]["hz"]) == 12, "RST summary mismatch")
    if item.get("modal_basis") == "M2_integrated_RHS":
        check = item["section_force_check"]
        cases = check["cases"]
        require([(row["case"], row["linearized_smisc_31_40"]) for row in cases] ==
                [(row["case"], row["stress_mpa"]) for row in actual["cases"]]
                and check["peak"] == max(cases, key=lambda c:c["stress_mpa"])
                and check["peak_util"] == max(row["peak_util"] for row in cases)
                and max(abs(c["stress_mpa"]-c["linearized_smisc_31_40"]) for c in cases)
                == check["max_linearized_difference_mpa"] < .001, "RST stress check")
        summary.update(stress_mpa=check["peak"]["stress_mpa"], peak_util=check["peak_util"])
    require(summary == item["summary"] and
            paired_metrics(m["metrics"],dict(actual,summary=summary)) == item["paired"],
            "comparison disagrees with RST extraction")


def verify_archive(item, *, verify_files=False):
    """Apply the same storage and provenance checks to accepted and rejected runs."""
    folder = Path(item["folder"])
    record = item["archive"]
    require(read(folder/"archive.json")==record and
            digest(folder/"audit.json")==record["audit_sha256"] and
            record["pending"]==item["wlb_after"]["pending"]==0 and item["wlb_after"]["wlb"] and
            record["files"] and all(f["readback"] for f in record["files"]), "solver archive record")
    if verify_files:
        expected = dict(item["files_sha256"])
        for f in record["files"]:
            path = folder/f["file"]
            require(path.is_symlink() and path.stat().st_size==f["bytes"] and
                    path.resolve().stem==f["slot"] and path.resolve().drive.upper()=="F:" and
                    expected.setdefault(f["file"], f["sha256"])==f["sha256"],
                    "WLB readback mismatch "+f["file"])
        for name,signature in expected.items():
            require(digest(folder/name)==signature, "RST or log changed "+name)


def replay_spectra(folder,graph,item,actual,response=None):
    """Read both load-step roots and both modal boundaries from native RSTs.

    This replay does not trust two ledgers agreeing with one another. Re-form
    the receptance from all 36 native modes at every requested damping level.
    """
    import numpy as np
    from ..m1_physics import results
    from .r2_physics import ac,screen
    g=dict(graph,nodes=np.asarray(graph["nodes"],dtype=float))
    for j,(a,b) in enumerate(zip(actual["cases"],item["signed_buckling"],strict=True),1):
        rs=results.reader.read_binary(str(folder/f"static{j}.rst"))
        require(a["case"]==b["state"] and a["set"]==j and
                np.array_equal(rs.time_values,a["roots"]) and
                0.<b["native"]==a["lambda_cr"]==rs.time_values[0]<=rs.time_values[1],
                "binary eigenbuckling history "+str(j))
        del rs
    for stem,state,n in (("modalpre","braking",12),("modal","walking",36)):
        rst=results.reader.read_binary(str(folder/(stem+".rst")))
        hz=rst.time_values
        require(len(hz)==n and np.array_equal(hz,actual["native"][state]["hz"]),
                "binary modal frequencies "+state)
    phi=np.stack([ac._dof(rst,j,len(g["nodes"])) for j in range(36)],axis=2)
    if response is not None:
        from .crosscheck import response_grid
        require(np.allclose(response_grid(g,hz,phi),response,rtol=0.,atol=1.e-9),
                "inspection plot differs from binary modes")
    extended=dict(results._frf_band(g,phi,hz,1.20,3.50),band_hz=[1.20,3.50])
    require(extended==item["extended_frf"] and results.frf_broadband(g,phi,hz)==item["frf"]
            and all(screen.widened(g,hz[:p],phi[:,:,:p])==item["native_on_m2_grid"][str(p)]
                    for p in (18,36)),"binary directional response")


def verify_native(item, m, *, verify_files=False,response=None):
    from ..m1_physics.signed_audit import static_agreement,deck_loads
    from .r2_physics import LIMITS
    from .r2_worker import absolute_gates
    absolute_gates(item)
    log = item["log"]
    folder = Path(item["folder"])
    require(item["vehicle"]==m["vehicle"] and item["physics_sha256"]==m["physics_sha256"] and
            item["parts_sha256"]==m["parts_sha256"] and not item["engineering_release"] and
            log["exit_code"]==log["warning_count"]==log["error_count"]==0 and
            item["input_sha256"]==digest(folder/"frame.inp"), "solver identity or archive")
    verify_archive(item,verify_files=verify_files)
    actual = read(folder/"audit.json")
    audit_values(item, m, actual)
    if item["vehicle"]=="C02_DEEP_TWIN_OBS_38M":
        c=actual["seat_check"]
        require(item["seat_check"]==c and c["segments"]==2 and c["n_seats"]==8 and
                c["k_each_n_mm"]/2==c["equivalent_n_mm"]==7500. and c["passed"] and
                [r["case"] for r in c["cases"]]==[r["case"] for r in actual["cases"]] and
                all(0.<=r["max_motion_error_mm"]<1.e-7 and 0.<=r["max_force_error_n"]<.01
                    for r in c["cases"]),"unverified seat subdivision")
    signed=m["metrics"]["signed_static"]
    require(item["run_id"]==m["run_id"] and item["deck_loads"]["passed"] and
            item["deck_loads"]["blocks"]==434 and
            item["signed_static"]==static_agreement(signed,actual),"signed load evidence")
    if verify_files:
        import numpy as np
        graph=read(folder/"graph.json")
        graph["cases"]={k:np.asarray(v) for k,v in graph["cases"].items()}
        graph["cases"]={key:graph["cases"][key] for key in
                        (name.split("/",1)[1] for name in graph["signed_order"])}
        require(deck_loads(graph,(folder/"frame.inp").read_bytes(),signed)==item["deck_loads"]
                and graph["splices"]==m["splices"] and graph["wind_screens"]==m["metrics"]["wind"]["screens"],
                "signed deck or model changed")
        replay_spectra(folder,graph,item,actual,response)
    require(actual["graph_sha256"]==item["graph_sha256"] and
            float((folder/"mass.txt").read_text("ascii"))*1000 == actual["mass_kg"] and
            actual["files_sha256"]==item["files_sha256"] and len(actual["cases"])==216 and
            len(item["signed_buckling"])==216 and all(
                r["error_pct"] == 100*abs(r["m2"]/r["native"]-1)<LIMITS["lambda_cr"]
                for r in item["signed_buckling"]) and
            {v["case"]:v["lambda_cr"] for v in actual["cases"]}==
            {v["state"]:v["native"] for v in item["signed_buckling"]} and
            {v["state"]:v["m2"] for v in item["signed_buckling"]}==m["metrics"]["kg_states"],
            "signed case inventory")
    pairs = item["paired"]
    require(set(pairs)==set(LIMITS), "incomplete comparison")
    for k,limit in LIMITS.items():
        row = pairs[k]
        value = m["metrics"]["hz"][int(k[-1])-1] if k in ("f1","f2","f3") else m["metrics"][k]
        diff = abs(row["m2"]/row["native"]-1.)*100.
        require(row["m2"]==value and row["native"]>0 and row["limit_pct"]==limit and
                row["error_pct"]==diff and row["passed"]==(diff<limit),"inconsistent delta "+k)
    require(item["all_passed"] and all(row["passed"] for row in pairs.values()),"false parity flag")
    require(all(item["signed_static"]["maxima"][key+"_error_pct"]<LIMITS[metric]
                for key,metric in (("stress","stress_mpa"),("seat","seat_kn"))),
            "per-state stress or bearing reaction tolerance")
    deck=(folder/"frame.inp").read_text("ascii")
    basis=item.get("modal_basis","RATED_prestress")
    require("BEAM,RECT" not in deck and deck.count("ANTYPE,BUCKLE,NEW")==216
            and deck.count("ANTYPE,MODAL,NEW\nPSTRES,"+("ON" if basis=="RATED_prestress" else "OFF"))==2,
            "deck provenance")
    if basis=="M2_integrated_RHS":
        from ..m1_physics.native import rhs_constants
        require(item["all_passed"] and len(item["section_force_check"]["cases"])==216 and
                all(tuple(row["properties"])==rhs_constants(row["section"]) for row in item["integrals"]),
                "integrated tube benchmark")
    return [k for k,v in pairs.items() if not v["passed"]]


def verify_node(b,node,receipt):
    name = node["name"]
    data = receipt["evidence"]
    require(data["name"]==name and data["anchor"]==node["anchor"] and
            data["children"]==node["children"] and data["engineering_release"] is False
            and data["reopened_from_disk"] and data["force_rebuild3"] and data["rebuild"]["clean"]
            and data["rebuild_warning_count"]==data["rebuild_error_count"]==0 and
            data["creation"]["sha256"]==receipt["sha256"] and data["creation"]["rebuild"]["clean"]
            and data["properties"]["engineering_release"]=="false", "reopen gate "+name)
    rows = data["components"]
    require(set(rows)==set(node["parts"]+node["children"]) and len(rows)==data["fully_constrained"]
            and [k for k,v in rows.items() if v["fixed"]]==[node["anchor"]]
            and data["fixed_count"]==1 and all(v["constraint_status"]==3 and
            v["translation_mm"]<.01 and v["rotation_delta"]<=1.e-7 and
            v["excluded"]==(k==REF) for k,v in rows.items()), "constraint gate "+name)
    expected = []
    for key in rows:
        if key==node["anchor"]:
            continue
        if key in node["journal_pairs"]:
            pin = node["journal_pairs"][key]
            a,bore = b.instances[pin],b.instances[key]
            axial = sum((x-y)*z for x,y,z in zip(a.world_origin_mm,bore.world_origin_mm,a.world_axis_direction))
            expected.extend([("Concentric",pin,key),("Distance" if abs(axial)>1.e-6 else "Coincident",pin,key)])
        elif key in node["children"]:
            anchor = node["anchor"] if node["anchor"] in node["children"] else "$assembly"
            expected.extend([("Coincident",anchor,key)]*3)
        else:
            expected.append(("Lock",node["anchor"],key))
    def signature(kind,a,c):
        return (kind,*sorted((a,c)))
    records = data["creation"]["records"]
    features = data["features"]
    require(data["mate_count"]==len(records)==len(features)==len(expected)
            and all(v["method"]=="AddMate5" and v["status"]==1 for v in records)
            and Counter(v["type"] for v in features)==data["mate_types"]
            and Counter(signature(*v) for v in expected)==
            Counter(signature(v["type"],*v["endpoints"]) for v in records)==
            Counter(signature(v["type"],*v["endpoints"]) for v in features), "AddMate5 parity "+name)
    for mate in records:
        if mate["type"]=="Concentric":
            shaft,bore=mate["radii_mm"]
            require(mate["lock_rotation"] and 0<shaft<=bore+1.e-5 and
                    mate["interface"]=="pin and bore", "journal geometry "+name)
        elif mate["type"]=="Distance":
            a,c = (b.instances[k] for k in mate["endpoints"])
            d = sum((x-y)*z for x,y,z in zip(c.world_origin_mm,a.world_origin_mm,a.world_axis_direction))
            require(mate["interface"]=="axial seat" and
                    abs(mate["distance_mm"] - d) < 1.e-6, "axial seat "+name)
    return dict(name=name, children=node["children"],anchor=node["anchor"],parts=len(node["parts"]),
                fixed=data["fixed_count"],fully_constrained=data["fully_constrained"],
                count=data["mate_count"],types=data["mate_types"],path=receipt["path"],
                sha256=receipt["sha256"],file_open_mask=data["open_warning_mask"],
                file_save_mask=data["creation"]["save"]["warning_mask"],
                force_rebuild3=data["force_rebuild3"],errors=data["rebuild_error_count"],
                warnings=data["rebuild_warning_count"],
                needs_rebuild_before=data.get("needs_rebuild_before"),
                needs_rebuild_after=data.get("needs_rebuild_after"),engineering_release=False)


def gap_proof(b, occt, pure, measured=None):
    """Re-evaluate R1 contact samples with measured transforms and native mitre planes.

    The underlying uncut sections are R1 profiles. For a miter the plane comes from
    the reopened solid. This is distinct from the native interference measurement.
    """
    import numpy as np
    from ..m1_physics import ssot_audit as ssot
    from .com_driver import sw_transform
    rows = ssot._vehicle(read(Path(occt["step"]).parent/"parts.json")["parts"])
    require(set(pure["leaves"])=={p["id"] for p in rows},"contact ID mismatch")
    count = 0
    for row in rows:
        key = row["id"]
        spec = b.instances[key]
        actual = pure["leaves"][key]
        ref = sw_transform(spec)
        trans = actual["transform"]
        rot = np.reshape(trans[:9],(3,3)).T
        nominal = np.reshape(ref[:9],(3,3)).T
        delta = rot@np.linalg.inv(nominal)
        center = 1000.*np.array(ref[9:12])
        origin = 1000.*np.array(trans[9:12])
        def world(x):
            return (np.asarray(x)-center)@delta.T + origin
        shape = row["shape"]
        shape[1] = world(shape[1])
        if shape[0]=="block":
            require(abs(delta-np.eye(3)).max()<1.e-9,"rotated axis-aligned plate "+key)
        else:
            shape[2] = delta@shape[2]
            if shape[0]=="prism" and len(shape)>3:
                shape[3] = [world(loop) for loop in shape[3]]
        for field in ("bores","vertical_bores"):
            if field in row:
                row[field] = [[*world(cut[:3]),*cut[3:]] for cut in row[field]]
        caps = pure["templates"][spec.part_key]["end_planes"]
        if measured is not None and "end_planes" in row:
            row["end_planes"]=[[np.array(v["point_mm"]),np.array(v["normal"])]
                               for v in measured["ends"][key]]
            count += 2
        elif caps:
            actual_planes = []
            for sign,cap in zip((-1,1),caps):
                n = rot@cap["normal"]
                if n@shape[2]*sign<0:
                    n = -n
                actual_planes.append([origin+rot@cap["point_mm"],n])
            row["end_planes"] = actual_planes
            count += len(caps)
        elif "end_planes" in row:
            row["end_planes"] = [[world(p),delta@n] for p,n in row["end_planes"]]
    checks = ssot._Contacts(rows).check()
    gap = max(c[3] for c in checks)
    require(len({c[0] for c in checks})==len(rows) and all(0<=c[3]<=.5 for c in checks),
            "reopened end gaps "+str(sorted(checks,key=lambda c:-c[3])[:8]))
    return dict(algorithm="R1 contact samples, reopened poses, native cut planes and nominal profiles",
                engineering_release=False, checks=checks, checked_parts=len(rows), max_end_gap_mm=gap,
                sample_groups=len(checks), measured_cut_planes=count)


def rectangle_intersection_area(vertices, rectangle):
    """Clip the R1 outer ring against one rectangular obstacle in the section plane."""
    xs,ys=zip(*rectangle)
    require(len(rectangle)==4 and len(set(xs))==len(set(ys))==2 and
            len({tuple(v) for v in rectangle})==4, "reference is not a rectangular obstacle")
    loop=vertices
    for k,values in enumerate((xs,ys)):
        for limit,sign in ((min(values),1.),(max(values),-1.)):
            output=[]
            for i,b in enumerate(loop):
                a=loop[i-1]
                u,v=sign*(a[k]-limit),sign*(b[k]-limit)
                if (u>=0)!=(v>=0):
                    output.append([x+(y-x)*u/(u-v) for x,y in zip(a,b)])
                if v>=0:
                    output.append(b)
            loop=output
    return .5*abs(math.fsum(a[0]*loop[i-1][1]-a[1]*loop[i-1][0] for i,a in enumerate(loop)))


def reference_pairs(occt, reference, scene):
    """Account for positive 11-to-11 volumes separately from vehicle acceptance."""
    from itertools import combinations
    rows=[r for r in read(Path(occt["step"]).parent/"parts.json")["parts"] if r["group"].startswith("11_")]
    hangers=[r for r in rows if r["kind"]=="duct hanger"]
    rows=[r for r in rows if r["kind"]!="duct hanger"]
    require(rows[0]["kind"]=="concrete" and all(r["kind"] in ("sound screen","suspended duct") for r in rows[1:])
            and all(r["shape"][0]=="prism" and r["shape"][2]==[0,0,3700] and not r["shape"][3]
                    and all(p[2]==-1850. for p in r["shape"][1]) for r in rows), "reference section")
    def xy(r):
        return [p[:2] for p in r["shape"][1]]
    ducts=[r for r in rows if r["kind"]=="suspended duct"]
    require(len(hangers)==4*len(ducts),"service hanger count")
    deck=xy(rows[0])
    seats=Counter()
    for strap in hangers:
        a,b,c,d=xy(strap)
        z=strap["shape"][1][0][2]
        require(strap["shape"][2]==[0,0,40] and z in (-1220.,1180.)
                and a[1]==b[1]<min(c[1],d[1]) and b[0]-a[0]==40.
                and a[0]==d[0] and b[0]==c[0],"invalid hanger")
        for x,y in (c,d):
            roof=min(v+(x-u)*(w-v)/(t-u) for (u,v),(t,w) in zip(deck,deck[1:]+deck[:1])
                     if min(u,t)<=x<=max(u,t) and t!=u)
            require(abs(roof-y)<1.e-6,"duct hanger soffit seat")
        duct,=[r for r in ducts if min(p[0] for p in xy(r))<a[0]<b[0]<max(p[0] for p in xy(r))
               and max(p[1] for p in xy(r))==a[1]]
        seats[duct["id"],z]+=1
    require(len(seats)==2*len(ducts) and all(n==2 for n in seats.values()),"duct support spacing")
    expected = {}
    for a,b in combinations(rows,2):
        vol=rectangle_intersection_area(xy(a),xy(b))*3700.
        if vol>0.:
            expected[tuple(sorted([a["id"],b["id"]]))]=vol
    def native(doc):
        result=Counter()
        for hit in doc["interference"]["all_pairs"]:
            require(hit["group"]=="reference_reference","vehicle interference")
            result[tuple(sorted(hit["ids"]))]+=hit["volume_mm3"]
        return result
    ref,all_hits = native(reference),native(scene)
    compare = [dict(ids=list(pair),analytic_mm3=expected.get(pair,0.),
                    reference_mm3=ref[pair],scene_mm3=all_hits[pair],
                    agrees=all(math.isclose(v,expected.get(pair,0.),abs_tol=.001,rel_tol=1.e-7)
                               for v in (ref[pair],all_hits[pair])))
               for pair in sorted(set(expected)|set(ref)|set(all_hits))]
    require(not expected and not ref and not all_hits and not compare,
            "reference intersections differ from the R1 extrusion")
    return dict(analytic_pairs=compare,all_agree=all(r["agrees"] for r in compare),
                pair_sum_mm3=math.fsum(expected.values()),engineering_release=False)


def hanger_seats(occt, scene):
    """Check the whole sole face against the flat segment of the actual bridge polygon."""
    parts = read(Path(occt["step"]).parent/"parts.json")["parts"]
    prism, = [p for p in parts if p["kind"]=="concrete"]
    vertices = prism["shape"][1]
    soffit = min(v[1] for v in vertices)
    faces = [sorted((a[0],b[0])) for a,b in zip(vertices,vertices[1:]+vertices[:1])
             if a[1]==b[1]==soffit]
    z0 = vertices[0][2]
    z1 = z0 + prism["shape"][2][2]
    leaves = scene["leaves"]
    supports = {h:c["rail"] for c in scene["contacts"] for h in c["hangers"]}
    require(set(supports)=={k for k,p in leaves.items() if p["kind"]=="hanger sole"},
            "unverified hanger")
    seats = []
    for key,rail in sorted(supports.items()):
        lo,hi = leaves[key]["box_mm"]
        a,b = leaves[rail]["box_mm"]
        gap = soffit-hi[1]
        dx = max(min(lo[0]-left,right-hi[0]) for left,right in faces)
        dz = min(lo[2]-z0,z1-hi[2])
        require(min(dx,dz)>=-1.e-6 and abs(gap)<.01 and
                lo[0]<=a[0]<b[0]<=hi[0] and a[2]<=lo[2]<hi[2]<=b[2] and abs(lo[1]-b[1])<.01,
                "hanger outside soffit or rail flange "+key)
        seats.append(dict(hanger=key,rail=rail,soffit_gap_mm=gap,top_flange_gap_mm=lo[1]-b[1],
                          transverse_margin_mm=dx,longitudinal_margin_mm=dz,engineering_release=False))
    return seats


def material_cards(database):
    """Parse the actual registered library separately from native density and optical readback."""
    from xml.etree import ElementTree as et
    from .features import MATERIALS,GRADE_DATA
    cards={}
    for row in et.parse(database).iter("material"):
        grade=row.attrib["name"]
        require(grade in GRADE_DATA and grade not in cards,"unexpected or duplicate material "+grade)
        props={p.tag:float(p.attrib["value"]) for p in row.find("physicalproperties")}
        e,nu,xt,yld,shader,rgb=GRADE_DATA[grade]
        optical=row.find("swatchcolor/{*}Optical")
        require(props==dict(DENS=MATERIALS[grade],EX=e,NUXY=nu,SIGXT=xt,SIGYLD=yld)
                and row.find("shaders/cgshader2").attrib["name"]==shader
                and "plastic" not in shader.lower() and
                row.find("swatchcolor").attrib["RGB"]==rgb and
                float(optical.attrib["Transparency"])==(.65 if grade=="reference" else 0.),
                "wrong native material card "+grade)
        cards[grade]=dict(si=props,shader=shader,rgb=rgb,description=row.attrib["description"],
                          optical={k:float(v) for k,v in optical.attrib.items()},engineering_release=False)
    require(set(cards)==set(MATERIALS),"missing material card")
    return cards


def document_summary(b,occt):
    from . import planes
    from .builder import rail_contacts, classify, appearance, optical_matches
    from .part_cache import validate_copy
    from .evidence import stock_evidence, _transport_evidence
    m = b.model
    documents, all_nodes, parts = {},[],{}
    factory = None
    database = b.root/"structural_grades.sldmat"
    db_sha = digest(database)
    optical = {}
    cache_hits = 0
    for key,spec in b.parts.items():
        rec = b.load(key,Path(spec.part_path))
        data = rec["evidence"]
        context=validate_copy(spec,rec,db_sha)
        cache_hits+=int(data["cache"]["hit"])
        if factory is None:
            factory=context
        require(context==factory and Path(data["database"]).stem=="structural_grades",
                "native material library "+key)
        require(data["part_sha256"]==spec.part_sha256 and data["rebuild"]["clean"] and
                data["save"]["ok"] and data["save"]["error_mask"]==data["save"]["warning_mask"]==0 and
                data["grade"]==spec.material_grade and not data["engineering_release"] and
                abs(data["volume_mm3"]/spec.volume_mm3-1.)<=1.e-4,"part inventory "+key)
        parts[key] = dict(path=rec["path"],sha256=rec["sha256"],grade=spec.material_grade,
                          count=spec.instance_count,kind=spec.kind,build=data)
    for node in b.nodes:
        name = node["name"]
        rec = b.load(name,b.paths[name])
        result = verify_node(b,node,rec)
        creation = rec["evidence"]["creation"]
        require(result["needs_rebuild_after"]==0 and result["file_save_mask"]==0
                and result["file_open_mask"] in (0,32)
                and creation["save"]["error_mask"]==0 and creation["post_save_rebuild"]["clean"]
                and creation["final_save"]==dict(errors=0, warnings=0, needs_rebuild=0),
                "pending rebuild or failed save "+name)
        all_nodes.append(result)
        documents[name]=rec["evidence"]
        for key in node["parts"]:
            inst=b.instances[key]
            target=appearance(inst,b.parts[inst.part_key])
            values=documents[name]["components"][key]["optical"]
            require(key not in optical and optical_matches(values,target),"optical readback "+key)
            optical[key]=values
    require(set(optical)==set(b.instances),"incomplete appearance coverage")
    vnames = {node["name"] for node in b.package["tree"]}
    pure,scene,ref = [documents[k] for k in (m.design_id,b.scene,REF)]
    refs={i.instance_id for i in b.reference.instances}
    cars={i.instance_id for i in m.instances}
    require(len(pure["children"]) in range(6,11) and scene["children"]==[REF,m.design_id] and
            scene["components"][REF]["excluded"] and scene["components"][REF]["fixed"] and
            not scene["components"][m.design_id]["fixed"],"scene hierarchy")
    require(all(abs(ref["components"][i.instance_id]["optical"][7]-.65)<1.e-5
                for i in b.reference.instances if i.kind=="concrete"), "concrete transparency")
    for model,ids in ((pure,cars),(ref,refs),(scene,cars|refs)):
        require(set(model["leaves"])==ids and
                set(model["templates"])=={b.instances[k].part_key for k in ids}, "incomplete leaves")
        for key,row in model["templates"].items():
            p=b.parts[key]
            require(row["part_sha256"]==p.part_sha256 and row["grade"]==p.material_grade
                    and abs(row["volume_mm3"]/p.volume_mm3-1.)<=1.e-4 and
                    row["relative_error"]<=1.e-4,"reopened volume "+key)
        aliases={v["component"]:key for key,v in model["leaves"].items()}
        require(len(aliases)==len(ids),"duplicate path")
        anchored=model["creation"]["occurrence"][model["anchor"]]
        for key,row in model["leaves"].items():
            require(row["part"]==b.instances[key].part_key and row["translation_mm"]<.01 and
                    row["extent_error_mm"]<=.05 and row["rotation_delta"]<=1.e-7,"pose "+key)
            require(row["root_context_fixed"]==(row["component"].split("/",1)[0]==anchored)
                    and row["owner_fixed"]==documents[row["document"]]["components"][key]["fixed"],
                    "wrong inherited or direct fixed state "+key)
        detection=model["interference"]
        require(detection==classify(detection["all_pairs"],aliases,refs),"detection settings")
        require(detection["volume_mm3"]["vehicle"]==detection["volume_mm3"]["vehicle_bridge"]==0.
                and detection["volume_mm3"]["reference_reference"]==0.
                and not detection["all_pairs"],"interference gate")
    require(scene["contacts"]==rail_contacts(scene["leaves"]),"running surface mismatch")
    kg=pure["physical"]["mass_kg"]
    mass_error_pct=100.*abs(kg/m.expected_mass_kg-1.)
    require(mass_error_pct<.0001,"readback mass")
    measured=planes.verify(b,occt,pure)
    gap=gap_proof(b,occt,pure,measured)
    gap["r1_end_planes"]=measured
    mats=Counter()
    for node in all_nodes:
        if node["name"] in vnames:
            mats.update(node["types"])
    stats=dict(
        vehicle=m.design_id,pure=str(b.paths[m.design_id]),scene=str(b.paths[b.scene]),
        cache=dict(files=len(parts),hits=cache_hits,built=len(parts)-cache_hits,context=factory,
                   independent_copies=True,engineering_release=False),
        materials=dict(database=str(database),sha256=db_sha,cards=material_cards(database),optical_readbacks=len(optical),
                       grades=dict(Counter(i.material_grade for i in b.instances.values())),
                       engineering_release=False),
        pure_root_children=pure["children"],vehicle_subassemblies=len(vnames)-1,
        documents=all_nodes,parts=len(cars),references=len(refs),
        vehicle_part_files=len(m.parts),reference_part_files=len(b.reference.parts),
        mate_count_pure=sum(mats.values()),mate_types_pure=dict(mats),
        mate_count_scene=sum(n["count"] for n in all_nodes),
        direct_scene_mates=scene["mate_count"],reference_mates=ref["mate_count"],
        fixed_counts={n["name"]:n["fixed"] for n in all_nodes},
        rebuild_errors=sum(n["errors"] for n in all_nodes),
        rebuild_warnings=sum(n["warnings"] for n in all_nodes),
        force_rebuild3_all=all(n["force_rebuild3"] for n in all_nodes),
        pure_self_interference_mm3=pure["interference"]["volume_mm3"]["vehicle"],
        vehicle_vs_bridge_interference_mm3=scene["interference"]["volume_mm3"]["vehicle_bridge"],
        reference_overlaps=scene["interference"]["all_pairs"],contacts=scene["contacts"],
        reference_reference_mm3=scene["interference"]["volume_mm3"]["reference_reference"],
        reference_comparison=reference_pairs(occt,ref,scene),hanger_seats=hanger_seats(occt,scene),
        max_gap_mm=gap["max_end_gap_mm"],r1_net_kg=m.expected_mass_kg,sw_kg=kg,mass_error_pct=mass_error_pct,
        end_planes={k:v for k,v in measured.items() if k not in ("templates","ends")},
        max_volume_relative_error=max(r["relative_error"] for r in scene["templates"].values()),
        max_cap_residual_mm=max(c["max_error_mm"] for p in scene["templates"].values()
                                for c in p["end_planes"]),
        max_extent_error_mm=max(r["extent_error_mm"] for r in scene["leaves"].values()),
        max_translation_mm=max(r["translation_mm"] for r in scene["leaves"].values()),
        max_rotation_delta=max(r["rotation_delta"] for r in scene["leaves"].values()),
        stock=stock_evidence(m),transport=_transport_evidence(m),engineering_release=False)
    return stats,dict(documents=documents,parts=parts,engineering_release=False),gap


def detail_framing(b,key,frame):
    """Check the native transform and the intended parts inside a close-up.

    The adjoining chords and the bridge may extend outside the close-up.
    For the portal, include both cheeks and the hanger soles at every Z.
    """
    f=frame["focus"]
    target=b.instances[f["focus"]]
    x,y,z=target.world_origin_mm
    ids=[target]
    if key in R2_VIEWS[4:6]:
        ids=[p for p in b.model.instances if p.kind=="bolted splice flange" and
             abs(p.world_origin_mm[0]-x)<60. and (key==R2_VIEWS[5] or (
             abs(p.world_origin_mm[1]-y)<60. and abs(p.world_origin_mm[2]-z)<60.))]
        require(len(ids)==(2 if key==R2_VIEWS[4] else 8),"incomplete visible flange group")
    if key==R2_VIEWS[8]:
        ids=[p for p in b.instances.values() if p.kind in (
             "machined wheel","wheel flange","truck cheek","side cheek cross plate",
             "hanger sole","HN200 rail") and abs(p.world_origin_mm[0]-f["center_mm"][0])<200.]
        require(Counter(p.kind for p in ids)=={"machined wheel":8,"wheel flange":16,
                "truck cheek":4,"side cheek cross plate":4,"hanger sole":3,"HN200 rail":1},
                "incomplete wheel and rail frame")
    if key==R2_VIEWS[-1]:
        ids=tower_extremes(b.model.instances)
        require(sum(p.kind=="P16 post cap" for p in ids)==4,"tower top caps")
    require(target in ids,"focus not in projected group")
    axes=orientation(f["eye"])
    tr=frame["transform"]
    w,h=f["output_px"]
    _,top,right,bottom=frame["box"]
    visible=bottom-top
    expected=[axes[a][j]*(1 if a==0 else -1) for j in range(3) for a in range(3)]
    center=[sum(v*d for v,d in zip(f["center_mm"],axis))/1000. for axis in axes]
    height=f["height_mm"]/1000.
    require(visible>0 and height>0 and max(abs(u-v) for u,v in zip(expected,tr[:9]))<1.e-6
            and abs(tr[9]+center[0]*tr[12]-(right*.5-3.5))<1.
            and abs(tr[10]-center[1]*tr[12]-visible*.5)<1.
            and abs(tr[12]*height/visible-(1.75 if w<h else 1.))<.004,
            "native detail transform "+key)
    (cx,dx),(cy,dy)=projected_bounds(ids,axes)
    rect=[.5+(cx-center[0]-dx*.5)/height*h/w,.5-(cy-center[1]+dy*.5)/height,
          .5+(cx-center[0]+dx*.5)/height*h/w,.5-(cy-center[1]-dy*.5)/height]
    require(min(rect[0],rect[1],1.-rect[2],1.-rect[3])>.02,"detail cropped "+key)
    audit=dict(projected_parts=len(ids),normalized_bounds=rect,engineering_release=False)
    if key==R2_VIEWS[8]:
        def span(kind):
            return projected_bounds([p for p in ids if p.kind==kind],axes)[1]
        mid,size=span("hanger sole")
        low=mid-size*.5
        mid,size=span("truck cheek")
        high=mid+size*.5
        require(low-high>.020,"hanger masks the truck opening")
        audit["projected_opening_mm"]=(low-high)*1000.
        audit["opening_y"]=.5-((low+high)*.5-center[1])/height
    return audit


def screenshots(b, publish=False):
    """Lossless native BMP to PNG. Verify all pixels and the separate documentation copy."""
    import shutil
    from PIL import Image, ImageChops, ImageStat
    from .schema import cad_path,DEFAULT_EXPORTS_DIR
    names = read(b.folder/"captures.json")
    require(set(names)==set(R2_VIEWS),"ten distinct v26 views required")
    plan = detail_plan(b.model)
    items = []
    shots = DOCS/"screenshots"
    if publish:
        shots.mkdir(parents=True,exist_ok=True)
    require(shots.drive.upper()=="E:" and shots.resolve()==shots,"redirected screenshot destination")
    for key in R2_VIEWS:
        frame=names[key]
        target=b.paths[b.scene] if key in SCENE_VIEWS else b.paths[b.model.design_id]
        require(frame["source"]==str(target) and frame["source_sha256"]==digest(target)
                and frame["mode"]==5 and frame["rebuild"]["clean"]
                and frame["engineering_release"] is False
                and frame["framing"]["pixels_per_m"]>0
                and abs(frame["transform"][12]-frame["framing"]["pixels_per_m"])<.001
                and max(map(abs,frame["framing"]["device_delta_px"]))<1.,
                "unverified native view "+key)
        path = cad_path(frame["bmp"],DEFAULT_EXPORTS_DIR,".bmp")
        require(path==b.folder/"screenshots"/(b.model.design_id+"_"+key+".bmp"),"misnamed BMP")
        png = path.with_suffix(".png")
        doc = shots/png.name
        with Image.open(path) as img:
            require(img.format=="BMP" and img.width>=2000 and img.height>=1200,"image size")
            pixels=img.convert("RGB")
            mask=ImageChops.difference(pixels, Image.new("RGB",pixels.size,(246,249,250)))
            mask=mask.convert("L").point(lambda x:255 if x>42 else 0)
            bounds=mask.getbbox()
            n=mask.histogram()[255]
            require(bounds and n>.003*img.width*img.height and min(ImageStat.Stat(pixels).stddev)>5.,
                    "blank native view "+key)
            x0,y0,x1,y1=bounds
            focus_check=None
            if key in R2_VIEWS[:4]:
                require(min(x0,y0,pixels.width-x1,pixels.height-y1)>=3
                        and x1-x0>pixels.width*.32 and y1-y0>pixels.height*.045,"full view framing "+key)
            else:
                focus = frame["focus"]
                require(focus==plan[key] and focus["focus"] in b.instances and
                        0<focus["height_mm"]<(6500 if key==R2_VIEWS[-1] else 2400)
                        and focus["output_px"]==list(img.size), "missing physical focus "+key)
                focus_check=detail_framing(b,key,frame)
                if key==R2_VIEWS[8]:
                    # Independent pixel witnesses either side of the dark rail.
                    for sign in (-1,1):
                        col=round(.5*img.width+sign*105.*img.height/focus["height_mm"])
                        row=round(focus_check["opening_y"]*img.height)
                        require(mask.crop((col-5,row-5,col+6,row+6)).getbbox() is None,
                                "open U truck obscured in native bitmap")
                if key==R2_VIEWS[-1]:
                    middle=mask.crop((int(.40*img.width),0,int(.80*img.width),img.height)).getbbox()
                    require(y0>=.02*img.height and img.width<img.height and middle and
                            middle[3]<=.98*img.height,"tower guard framing")
            if publish:
                tmp=png.with_suffix(".partial")
                pixels.save(tmp,format="PNG")
                tmp.replace(png)
            with Image.open(png) as check:
                require(check.format=="PNG" and check.size==pixels.size and
                        ImageChops.difference(check.convert("RGB"),pixels).getbbox() is None,
                        "native pixel mismatch "+key)
            if publish:
                tmp=doc.with_suffix(".partial")
                shutil.copyfile(png,tmp)
                tmp.replace(doc)
            require(doc.is_file() and digest(doc)==digest(png),"PNG copy mismatch "+key)
            items.append(dict(name=key,png=str(png),copy=doc.relative_to(DOCS).as_posix(),sha256=digest(doc),size_px=img.size,
                              source_bmp_sha256=digest(path),bounds_px=bounds,foreground_px=n,
                              camera=frame,focus_check=focus_check,engineering_release=False))
    require(len({x["sha256"] for x in items})==10,"duplicate native view")
    return items


def step_structure(b, raw):
    """Check all parent-child relations from the native STEP entity records."""
    import re
    def rows(entity):
        pattern = rb"#(\d+)\s*=\s*"+entity+rb"\s*\(([^;]+?)\)\s*;"
        return {int(i):value for i,value in re.findall(pattern,raw)}
    def ids(value):
        return [int(k) for k in re.findall(rb"#(\d+)",value)]
    products={i:value.split(b"'")[1].decode("ascii") for i,value in rows(b"PRODUCT").items()}
    refs={i:products[ids(v)[0]] for i,v in rows(b"PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE").items()}
    parts={i:refs[ids(v)[0]] for i,v in rows(b"PRODUCT_DEFINITION").items()}
    links=Counter((parts[a],parts[c]) for a,c in map(ids,rows(b"NEXT_ASSEMBLY_USAGE_OCCURRENCE").values()))
    expected=Counter((node["name"],b.paths[key].stem) for node in b.package["tree"]
                     for key in node["parts"]+node["children"])
    names={name for edge in expected for name in edge}
    count=len(rows(b"MANIFOLD_SOLID_BREP"))
    require(set(products.values())==names and len(names)==len(products)==len(parts)==len(refs)
            and count==len(b.model.parts) and links==expected, "STEP product or assembly structure differs")
    return dict(products=len(products), solids=count, links=sum(links.values()),
                vehicle_occurrences=len(b.model.instances), subassemblies=len(b.package["tree"])-1,
                matched_parent_child_multiplicities=True, engineering_release=False)


def step_evidence(b):
    path = Path(b.model.step_export_file)
    record = read(b.folder/"step.json")
    require(record["source"]==digest(b.model.assembly_file) and digest(path)==record["sha256"]
            and record["engineering_release"] is False,"stale STEP export")
    with path.open("rb") as stream:
        require(b"ISO-10303-21;" in stream.read(128),"STEP header")
        stream.seek(-256,2)
        require(b"END-ISO-10303-21;" in stream.read(),"STEP trailer")
    require(record["save"]["error_mask"]==record["save"]["warning_mask"]==0, "STEP save warning")
    return dict(path=str(path),sha256=record["sha256"],bytes=path.stat().st_size,
                structure=step_structure(b,path.read_bytes()),engineering_release=False)
