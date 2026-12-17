"""Geometry verification on original drawing primitives, without fitting the bridge.

All positions are mm in s=X_dwg-center, y=Y_dwg-floor. The bridge is a
versioned vector set, not an equivalent-width/depth trapezoid. Only identified
plate regions are used for local material overlap tests. Undetermined lines
and incomplete walking mechanisms cannot produce a whole-vehicle PASS.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np
from scipy.spatial import ConvexHull

VERSION = "2.2.0-original-drawing"
SOURCE_DIR = Path("E:/SolidWorks_CAD_Workspace/exports/stage3_bridge_car_overlay_20261211")
STAGE1 = SOURCE_DIR.parent / "stage1_dimension_function_20261211"
DRAWING_DIR = SOURCE_DIR.parent / "drawing_reference_20261211"
NUMERICAL_EPS_MM = 1e-5
DRAWING_CONSISTENCY_REVIEW_MM = 1.0  # numerical/drawing review, NOT installation tolerance


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def convex_hull(points):
    points = np.unique(np.asarray(points, dtype=float), axis=0)
    if len(points) < 3:
        return points.tolist()
    return points[ConvexHull(points).vertices].tolist()


def signed_area(points):
    if len(points) < 3:
        return 0.0
    return .5 * sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(points, points[1:]+points[:1]))


def convex_intersection(subject, clipper):
    """Sutherland-Hodgman intersection; endpoint tolerance is numerical only."""
    output = np.asarray(subject, dtype=float).tolist()
    cp = np.asarray(clipper, dtype=float).tolist()
    if signed_area(cp) < 0:
        cp.reverse()
    for a, b in zip(cp, cp[1:]+cp[:1]):
        if not output:
            break
        inp, output = output, []
        def cross(p):
            return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
        for start, end in zip(inp, inp[1:]+inp[:1]):
            ds, de = cross(start), cross(end)
            inside_s, inside_e = ds >= -1e-7, de >= -1e-7
            if inside_s and inside_e:
                output.append(end)
            elif inside_s != inside_e:
                t = ds/(ds-de)
                output.append([start[j]+t*(end[j]-start[j]) for j in (0,1)])
                if inside_e:
                    output.append(end)
    return output


def polygon_center(points):
    area = signed_area(points)
    if abs(area) < 1e-10:
        return np.mean(points, axis=0).tolist()
    pairs = list(zip(points, points[1:]+points[:1]))
    return [sum((a[j]+b[j])*(a[0]*b[1]-b[0]*a[1]) for a,b in pairs)/(6*area) for j in (0,1)]


def _local(point, cx, fy):
    return [float(point[0])-cx, float(point[1])-fy]


def load_original_bundle():
    """Revalidate provenance before consuming a previously extracted snapshot."""
    paths = [SOURCE_DIR / n for n in ("oem_overlay_source_geometry.json", "oem_portal_side_geometry.json", "compact_native_vertices.json", "native_readonly_verification.json")]
    paths += [STAGE1 / "drawing_dimensions.json", DRAWING_DIR / "source_manifest.json"]
    extraction_manifest = {r['relative_path']:r['sha256'] for r in read_json(SOURCE_DIR/'交付文件SHA256.json')}
    for path in paths[:4]:
        if sha(path) != extraction_manifest[path.name]:
            raise ValueError('Extracted source snapshot differs from its delivered checksum: '+str(path))
    stage1_manifest=read_json(STAGE1/'交付文件SHA256.json')
    dimension_hash=stage1_manifest.get('files',{}).get('drawing_dimensions.json')
    if dimension_hash and sha(STAGE1/'drawing_dimensions.json')!=dimension_hash:
        raise ValueError('Drawing-dimension snapshot checksum mismatch')
    paths += [SOURCE_DIR/'交付文件SHA256.json',STAGE1/'交付文件SHA256.json']
    source = read_json(paths[0])
    paths.append(Path(source["source_dxf"]))
    if sha(paths[-1]) != source["source_sha256"]:
        raise ValueError("Drawing DXF no longer matches the extracted source snapshot")
    original_manifest = read_json(DRAWING_DIR / "source_manifest.json")
    dwg_provenance = []
    for record in original_manifest:
        if record["tag"] not in ("truss_main", "portal"):
            continue
        for role in ("source", "copy"):
            path = Path(record[role])
            current = sha(path)
            if current != record["sha256"]:
                raise ValueError("Original DWG/copy changed: " + str(path))
            paths.append(path)
            dwg_provenance.append({"role": role, "path": str(path), "sha256": current})
    native_check = read_json(SOURCE_DIR / "native_readonly_verification.json")
    compact_hashes = next(g["file_hashes"] for g in native_check if g["tag"] == "compact")
    for path, expected in compact_hashes.items():
        if sha(path) != expected:
            raise ValueError("Native compact model changed since vertex capture: " + path)
        paths.append(Path(path))

    all_dimensions = read_json(STAGE1 / "drawing_dimensions.json")
    dimensions = {r["handle"]:r for r in all_dimensions["truss_main"]}
    portal_dimensions = {r['handle']:r for r in all_dimensions['portal']}
    mount_dimensions = [deepcopy(portal_dimensions[h]) for h in ('31A8AB','31AA68')]
    nominal_mount_heights = [float(re.match(r'\d+(?:\.\d+)?',r['display_text'][0]).group()) for r in mount_dimensions]
    if len(set(nominal_mount_heights)) != 1:
        raise ValueError('Nominal portal installation heights are inconsistent')
    width_dim = dimensions["2EC707"]["attrs"]
    cx = (width_dim["defpoint2"][0]+width_dim["defpoint3"][0])/2
    floor_dim = dimensions["2EC75A"]["attrs"]
    fy = floor_dim["defpoint3"][1]
    segments = source["bridge_segments"]
    by_handle = {}
    for index, row in enumerate(segments):
        by_handle.setdefault(row["block_source_handle"], []).append((index,row))

    def line(handle):
        rows = by_handle[handle]
        if len(rows) != 1:
            raise ValueError("Expected one original straight edge: " + handle)
        return {"source_handle":handle, "source_segment_index":rows[0][0],
                "points_mm":[_local(p,cx,fy) for p in rows[0][1]["segment"]]}

    # Match identified outer/inner surfaces by source handles, not fitted angles.
    plates = []
    for name, side, outside, inside in [
        ("web",-1,"286583","286586"),("web",1,"2866A5","2866A8"),
        ("soffit",-1,"28658D","286592"),("soffit",1,"2866AA","2866AF"),
        ("deck_plate",-1,"286582","286596"),("deck_plate",1,"2866A4","2866B3")]:
        outer, inner = line(outside), line(inside)
        plates.append({"region":name,"side":side,"outer":outer,"inner":inner,
                       "polygon_mm":convex_hull(outer["points_mm"]+inner["points_mm"]),
                       "scope":"identified plate-edge strip; endpoint closures inferred from paired edges"})
    tracks = []
    for handle in ("288118","288120"):
        rows = by_handle[handle]
        profile = [[_local(p,cx,fy) for p in r["segment"]] for _,r in rows]
        p = np.asarray(profile)
        bounds = [float(p[:,:,j].min()) for j in (0,1)] + [float(p[:,:,j].max()) for j in (0,1)]
        tracks.append({"source_handle":handle,"profile_segments_mm":profile,"bounds_mm":bounds,
                       "center_s_mm":(bounds[0]+bounds[2])/2,"width_mm":bounds[2]-bounds[0],
                       "height_mm":bounds[3]-bounds[1],"source_segment_indices":[i for i,_ in rows]})
    tracks.sort(key=lambda r:r["center_s_mm"])
    if any(abs(t["height_mm"]-280)>NUMERICAL_EPS_MM or abs(t["width_mm"]-124)>NUMERICAL_EPS_MM for t in tracks):
        raise ValueError("Identified 28b rail profiles no longer match the captured drawing")
    side_source = read_json(SOURCE_DIR / "oem_portal_side_geometry.json")
    pins = []
    for insert in ("2EC6F0","2EC6EF"):
        # Cross-sectional pin axis is the long horizontal segment between the
        # two pin outlines. Its midpoint is retained, not snapped to the rail.
        selected = [r["points"] for r in side_source[insert] if r["type"] == "LINE"
                    and abs(r["points"][0][1]-r["points"][1][1]) < NUMERICAL_EPS_MM
                    and 174 < abs(r["points"][0][0]-r["points"][1][0]) < 176]
        if len(selected) != 1:
            raise ValueError("Suspension reference line is not uniquely identified")
        a,b = selected[0]
        center = _local([(a[0]+b[0])/2,a[1]],cx,fy)
        pins.append({"source_insert":insert,"point_mm":center,
                     "basis":"drawing pin-side-view centerline midpoint; full mechanism still unverified"})
    pins.sort(key=lambda r:r["point_mm"][0])
    bridge = {"schema":"original_drawing_geometry_v2_2","unit":"mm","scale":1.0,
              "coordinate_system":{"s":"DWG X minus original center","y":"DWG Y minus original floor datum",
                                   "center_drawing_x_mm":cx,"floor_drawing_y_mm":fy},
              "source_insert":source["bridge_insert"],"source_dxf_sha256":source["source_sha256"],
              "curve_flattening_tolerance_mm":source["curve_flattening_tolerance_mm"],
              "segments":[{"points_mm":[_local(p,cx,fy) for p in r["segment"]],"layer":r["layer"],
                            "source_handle":r["block_source_handle"]} for r in segments],
              "identified_material_regions":plates,"tracks":tracks,"suspension_references":pins,
              "nominal_rail_gauge_mm":float(dimensions["2ECD8F"]["display_text"][0]),
              "rail_dimension_endpoint_projection_mm":dimensions["2ECD8F"]["attrs"]["actual_measurement"],
              "local_dimensions":{h:deepcopy(dimensions[h]) for h in ("2EC707","2ECD93","2EC75A","2EC9E8","2EC9E7","2EC972","2ECD8F")},
              "complete_material_boundary_verified":False,
              "mounting_height_basis":{"nominal_hole_to_base_mm":nominal_mount_heights[0],
                  "source_dimensions":mount_dimensions,
                  "source_dimension_projection_mm":[r['attrs']['actual_measurement'] for r in mount_dimensions],
                  "basis":"use explicit dimension text nominal value; dimension-line projection differs and remains pending"},
              "known_geometry_scope":"all original bridge vectors retained; six identified plate strips used for local collision; no filled all-bridge substitute"}
    return {"bridge":bridge,"drawing_car_segments":[{"points_mm":[_local(p,cx,fy) for p in r["segment"]],
                                                     "layer":r["layer"],"top_handle":r["top_handle"]}
                                                    for r in source["oem_car_segments"] if r["top_handle"] != "2EC793"],
            "auxiliary_boundary_segments":[[_local(p,cx,fy) for p in r["segment"]] for r in source["oem_car_segments"] if r["top_handle"] == "2EC793"],
            "native":read_json(SOURCE_DIR / "compact_native_vertices.json"),
            "source_hashes":{str(p):sha(p) for p in sorted(set(paths))},
            "dwg_provenance":dwg_provenance,"native_files_revalidated":len(compact_hashes)}


def build_cases(bundle):
    bridge = bundle["bridge"]
    pins = deepcopy(bridge["suspension_references"])
    positive = {"id":"OEM_ORIGINAL_REFERENCE","kind":"original_drawing_reference","scale":1.0,
                "mount_points_mm":[r["point_mm"] for r in pins],"floor_y_mm":0.0,
                "drawing_segments":deepcopy(bundle["drawing_car_segments"]),"post_polygons":[],
                "placement":{"type":"unchanged original drawing coordinates","rotation_deg":0.0,"scale":1.0}}
    components = bundle["native"]["components"]
    hole_to_base = bridge['mounting_height_basis']['nominal_hole_to_base_mm']
    portals = []
    for name in ("活动门架图总装配-1","固定门架图总装配-1"):
        points = np.asarray([p for n,c in components.items() if n.startswith(name+"/") and "/7-型钢H150" in n
                             for b in c["bodies"].values() for p in b["vertices_world_mm"]+b["extremes_world_mm"]])
        if not len(points):
            raise ValueError("Native portal base reference missing")
        portals.append({"name":name,"center_world_z_mm":float((points[:,2].min()+points[:,2].max())/2),
                        "base_bottom_world_y_mm":float(points[:,1].min()),
                        "inferred_pin_world_y_mm":float(points[:,1].min()+hole_to_base),
                        "basis":"native H150 base bottom + nominal drawing 2026mm (31A8AB/31AA68); projection discrepancy pending"})
    center_z = sum(p["center_world_z_mm"] for p in portals)/2
    active_target_y = pins[0]["point_mm"][1]
    dy_local = active_target_y-portals[0]["inferred_pin_world_y_mm"]
    def project(p):
        return [float(p[2])-center_z,float(p[1])+dy_local]
    polygons, posts = [], []
    for name, comp in components.items():
        for body_id, body in comp["bodies"].items():
            points = [project(p) for p in body["vertices_world_mm"]+body["extremes_world_mm"]]
            if len(points) < 3:
                continue
            try:
                polygon = convex_hull(points)
            except Exception as exc:
                # Do not silently drop a body used in the verification domain.
                raise ValueError("Cannot construct captured body projection: " + name) from exc
            record = {"component":name,"body":body_id,"polygon_mm":polygon,
                      "longitudinal_world_x_range_mm":[min(p[0] for p in body['vertices_world_mm']+body['extremes_world_mm']),
                                                       max(p[0] for p in body['vertices_world_mm']+body['extremes_world_mm'])]}
            polygons.append(record)
            if name.startswith(("桁架3-1/","桁架3右-1/")) and "/2-方管50×50×5-3370-" in name:
                posts.append(record)
    floors = [p for n,c in components.items() if "/35-花纹板" in n for b in c["bodies"].values()
              for p in b["vertices_world_mm"]+b["extremes_world_mm"]]
    negative = {"id":"COMPACT_EXISTING_NATIVE","kind":"native_compact_projection","scale":1.0,
                "mount_points_mm":[[p["center_world_z_mm"]-center_z,p["inferred_pin_world_y_mm"]+dy_local] for p in portals],
                "floor_y_mm":max(p[1] for p in floors)+dy_local if floors else None,
                "post_polygons":posts,"display_body_hulls":polygons,"native_document":bundle["native"]["document"],
                "portals":portals,"placement":{"type":"rigid centerline translation and active-side pin-height alignment only",
                    "world_axes_to_projection":["world Z -> s","world Y -> y"],"center_world_z_mm":center_z,
                    "vertical_translation_local_mm":dy_local,"rotation_deg":0.0,"scale":1.0,
                    "fit_bridge":False,"tilt_car_to_remove_residual":False}}
    return positive, negative


PENDING_ITEMS = [
    {"id":"T1","item":"正常出入、应急返回及翻板/踏板/竖梯启闭次序","status":"PENDING","effect":"不输出完整通行通过"},
    {"id":"T2","item":"完整行走机构、销轴与门架安装链；固/动门架20mm标高差","status":"PENDING","effect":"紧凑车销轴标高由底梁+2026推算；不是完整孔轴/轮轨实测"},
    {"id":"T3","item":"行走机构实际横向偏置或转接调节能力","status":"PENDING","effect":"反例拒判限于沿用原厂接口映射且无新增偏置转接"},
    {"id":"T4","item":"纵桥向位置、三维实体、运动扫掠与受载变形","status":"NOT_RUN","effect":"二维投影交叠不等于三维实体穿透"},
    {"id":"T5","item":"原型项目与采用标准的适用关系","status":"PENDING","effect":"不默认公路标准已适用于该铁路原型"},
    {"id":"T6","item":"全车净距预算、有效防护、人员可达性","status":"PENDING","effect":"150/3300等研究阈值不用于本轮原厂整体通过"},
    {"id":"T7","item":"附加边界块2EC793及其开口/构造含义","status":"PENDING","effect":"仅作背景，不填成实心障碍"},
    {"id":"T8","item":"完整断面材料拓扑、局部端部连接与纵向所属面","status":"PARTIALLY_IDENTIFIED","effect":"保存全部原图矢量，仅对已识别板带/凸直柱作局部筛查"},
    {"id":"T9","item":"门架31A8AB/31AA68标注2026±1与尺寸对象实量约2022mm的界线/文字覆盖差异","status":"PENDING","effect":"本轮沿用标注明确的名义2026推算；不把2022认定为实体孔高，也不悄悄移动4mm消差"},
]


def verify_case(bridge, car):
    """Read-only gate: never resize/recenter the bridge or hide residuals."""
    before = digest(bridge)
    if bridge.get("unit") != "mm" or bridge.get("scale") != 1.0 or car.get("scale") != 1.0:
        raise ValueError("Only original mm geometry at scale 1 is accepted")
    mounts = car.get("mount_points_mm")
    if not mounts or len(mounts) != 2:
        return {"case_id":car.get("id"),"status":"INPUT_INCOMPLETE","missing":["two installation references"],"bridge_sha256":before}
    mounts = sorted(mounts,key=lambda p:p[0])
    targets = [r["point_mm"] for r in bridge["suspension_references"]]
    tracks = bridge["tracks"]
    residuals = [{"side":side,"car_reference_mm":point,"original_pin_reference_mm":target,
                  "horizontal_residual_mm":point[0]-track["center_s_mm"],
                  "residual_to_original_pin_s_mm":point[0]-target[0],"vertical_residual_mm":point[1]-target[1],
                  "rail_center_s_mm":track["center_s_mm"],"original_pin_to_rail_offset_mm":target[0]-track["center_s_mm"]}
                 for side,point,target,track in zip((-1,1),mounts,targets,tracks)]
    clashes = []
    for post in car.get("post_polygons",[]):
        for plate in bridge["identified_material_regions"]:
            polygon = convex_intersection(post["polygon_mm"],plate["polygon_mm"])
            area = abs(signed_area(polygon))
            if area > 1e-6:
                clashes.append({"component":post["component"],"body":post['body'],"region":plate["region"],"side":plate["side"],
                                "longitudinal_world_x_range_mm":post.get('longitudinal_world_x_range_mm'),
                                "bridge_source_handles":[plate["outer"]["source_handle"],plate["inner"]["source_handle"]],
                                "intersection_polygon_mm":polygon,"area_mm2":area,"center_s_y_mm":polygon_center(polygon),
                                "vertical_projection_span_mm":max(p[1] for p in polygon)-min(p[1] for p in polygon),
                                "classification":"2D projected material overlap; not 3D penetration"})
    max_x = max(abs(r["horizontal_residual_mm"]) for r in residuals)
    max_y = max(abs(r["vertical_residual_mm"]) for r in residuals)
    reference = car["kind"] == "original_drawing_reference"
    incompatible = max_x > DRAWING_CONSISTENCY_REVIEW_MM or max_y > DRAWING_CONSISTENCY_REVIEW_MM or bool(clashes)
    status = "REFERENCE_RELATIONS_REPRODUCED_PENDING_3D_AND_ACCESS" if reference and not incompatible else "INCOMPATIBLE_UNDER_DECLARED_MAPPING" if incompatible else "NO_IDENTIFIED_LOCAL_CONFLICT_PENDING_FULL_VERIFICATION"
    # Distinct longitudinal posts can coincide in this transverse projection.
    # Retain every instance pair and group only the displayed 2D locations.
    grouped = {}
    for hit in clashes:
        key = (hit['region'],hit['side'],*[round(v,3) for v in hit['center_s_y_mm']],round(hit['area_mm2'],3))
        if key not in grouped:
            grouped[key] = {k:deepcopy(v) for k,v in hit.items() if k not in ('component','body','longitudinal_world_x_range_mm')}
            grouped[key]['component_instances'] = []
        grouped[key]['component_instances'].append({k:hit[k] for k in ('component','body','longitudinal_world_x_range_mm')})
    after = digest(bridge)
    if after != before:
        raise AssertionError("Bridge geometry changed during verification")
    return {"case_id":car["id"],"status":status,"bridge_sha256":before,"bridge_unchanged":True,
            "nominal_rail_gauge_mm":bridge["nominal_rail_gauge_mm"],
            "actual_rail_profile_center_distance_mm":tracks[1]["center_s_mm"]-tracks[0]["center_s_mm"],
            "original_pin_reference_distance_mm":targets[1][0]-targets[0][0],
            "car_reference_distance_mm":mounts[1][0]-mounts[0][0],"installation_residuals":residuals,
            "drawing_consistency_review_mm":DRAWING_CONSISTENCY_REVIEW_MM,
            "review_tolerance_role":"source drawing/coordinate consistency only; not manufacturing/installation allowance",
            "local_post_plate_overlap_count":None if reference else len(clashes),"local_post_plate_overlaps":clashes,
            "unique_projected_overlap_zone_count":None if reference else len(grouped),
            "unique_projected_overlap_zones":list(grouped.values()),
            "local_collision_scope":"identified convex 50x50 tower posts vs six source plate strips" if not reference else "NOT_EVALUATED: no native OEM post solids in this reference case",
            "whole_vehicle_clearance":"NOT_VERIFIED","three_dimensional_interference":"NOT_RUN",
            "inspection_reach":"NOT_VERIFIED","boarding_access":"NOT_VERIFIED",
            "pending_items":deepcopy(PENDING_ITEMS)}
