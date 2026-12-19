"""Independent bridge solids in signed X, Y relative to the user-declared soffit datum.

Rings have implicit closure. Edge i starts at vertex i, so references are stable
under validation. Positive X is to the right of the rail midpoint.
"""
import math
import re

from bridge_outline import SIDES, ZONES, LABELS, ensure, scalar

KINDS = ("double_box", "t_girder", "streamlined", "polyline")
EPS = 1.e-7


def edges(ring):
    return zip(ring, ring[1:]+ring[:1])


def turn(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def area2(ring):
    return sum(a[0]*b[1]-a[1]*b[0] for a,b in edges(ring))


def touches(a, b, c, d):
    if any(max(a[i],b[i])+EPS < min(c[i],d[i]) or max(c[i],d[i])+EPS < min(a[i],b[i]) for i in (0,1)):
        return False
    def straddles(p,q,r,s):
        x,y = turn(p,q,r), turn(p,q,s)
        return min(x,y) <= EPS and max(x,y) >= -EPS
    return straddles(a,b,c,d) and straddles(c,d,a,b)


def simple_ring(vertices):
    ensure(isinstance(vertices, (tuple,list)) and 3 <= len(vertices) <= 256,
           "每个闭合轮廓需要 3 至 256 个点")
    ring = []
    for p in vertices:
        ensure(isinstance(p, (tuple,list)) and len(p)==2, "顶点需要两个坐标")
        ring.append([scalar(p[0]),scalar(p[1])])
    if ring[0] == ring[-1]:
        ring.pop()
    ensure(len(ring) >= 3 and abs(area2(ring)) > EPS, "轮廓面积为零")
    for i,(a,b) in enumerate(edges(ring)):
        ensure(math.dist(a,b) > EPS, "轮廓存在重复点")
        c = ring[i-1]
        if abs(turn(c,a,b)) <= EPS:
            ensure(sum((a[j]-c[j])*(b[j]-a[j]) for j in (0,1)) > 0, "相邻轮廓边发生回折")
        for j in range(i+2, len(ring)):
            if i == 0 and j == len(ring)-1:
                continue
            ensure(not touches(a,b,ring[j],ring[(j+1)%len(ring)]), "轮廓自交或自接触")
    return ring


def convex_cells(ring):
    """Ear clipping for the existing convex CAD projection code. Never close a void."""
    work = list(ring if area2(ring)>0 else reversed(ring))
    total = abs(area2(ring))
    cells = []
    while len(work) > 3:
        for i,b in enumerate(work):
            a,c = work[i-1],work[(i+1)%len(work)]
            cross = turn(a,b,c)
            if abs(cross) <= EPS:
                work.pop(i)
                break
            if cross < 0:
                continue
            if any(min(turn(a,b,p),turn(b,c,p),turn(c,a,p)) >= -EPS
                   for p in work if p != a and p != b and p != c):
                continue
            cells.append([a,b,c])
            work.pop(i)
            break
        else:
            raise ValueError("无法将轮廓分解为独立凸区")
    if area2(work)>EPS:
        cells.append(work)
    ensure(math.isclose(sum(area2(c) for c in cells), total, rel_tol=1.e-10, abs_tol=1.e-5),
           "凸区分解面积不守恒")
    return cells


def identifier(value):
    ensure(isinstance(value,str) and re.fullmatch(r"[\w.-]{1,56}",value) and value not in (".",".."),
           "轮廓编号需为 1 到 56 位文字、数字、点、横线或下划线")
    return value


def obstacles(raw, reserved=()):
    ensure(isinstance(raw,(tuple,list)) and len(raw)<=32, "障碍物最多 32 个")
    seen = set(reserved)
    result = []
    for i,item in enumerate(raw):
        if isinstance(item,dict):
            ensure(set(item)=={"id","vertices_mm"}, "多边形障碍物需要 id 和 vertices_mm")
            name = identifier(item["id"])
            result.append(dict(id=name,vertices_mm=simple_ring(item["vertices_mm"])))
        else:
            ensure(isinstance(item,(tuple,list)) and len(item)==4, "矩形障碍物需要四条边界")
            a,b,c,d = map(scalar,item)
            ensure(a<c and b<d, "障碍物上下界或左右界顺序有误")
            name = f"obstacle_{i}"
            result.append([a,b,c,d])
        ensure(name not in seen, "障碍物或桥体编号重复")
        seen.add(name)
    return result


def place_obstacles(result, entries, h):
    for i,item in enumerate(entries):
        if isinstance(item,dict):
            name = item["id"]
            poly = [(x,y+h) for x,y in item["vertices_mm"]]
            result["cells"].extend(convex_cells(poly))
        else:
            a,b,c,d = item
            name = f"obstacle_{i}"
            poly = [(a,b+h),(c,b+h),(c,d+h),(a,d+h)]
            result["cells"].append(poly)
        result["obstacles"].append(poly)
        result.setdefault("obstacle_ids",[]).append(name)


def side_targets(raw, bridge):
    ensure(isinstance(raw,dict) and set(raw)==set(SIDES), "两侧目标必须分别列出")
    result = {}
    for side, zones in raw.items():
        ensure(isinstance(zones,list) and all(isinstance(k,str) and k in ZONES and k!="skip" for k in zones)
               and len(zones)==len(set(zones)), "检修目标分区错误或重复")
        result[side] = sorted(zones)
    union = set(result["left"]+result["right"])
    ensure(union and (not bridge.get("inspection_targets") or union == set(bridge["inspection_targets"])),
           "左右检修目标和总目标不一致")
    return result


def dimensions(outline):
    pts = [p for loop in outline["contours"] for p in loop["vertices_mm"]]
    xs, ys = zip(*pts)
    ensure(min(xs)<0<max(xs) and max(ys)>0, "桥体必须跨过轨道中线且桥面高于基准")
    return dict(deck_total_width_mm=max(xs)-min(xs),girder_height_mm=max(ys))


def canonical(outline, bridge):
    from envelope_solver import _point_in_poly
    ensure(not set(outline)-{"kind","contours","rail_supports","obstacles","targets_by_side"},
           "多轮廓输入含未知字段或混用半断面")
    kind = outline.get("kind")
    ensure(kind in KINDS, "须指定 double_box、t_girder、streamlined 或 polyline")
    raw = outline.get("contours")
    ensure(isinstance(raw,list) and 1<=len(raw)<=16, "请给出 1 至 16 个独立桥体")
    if kind in ("double_box","t_girder","streamlined"):
        ensure(len(raw)==(2 if kind=="double_box" else 1), "桥型与闭合桥体数量冲突")
    loops = {}
    for item in raw:
        ensure(isinstance(item,dict) and set(item)=={"id","vertices_mm","zones"}, "桥体须包含编号、顶点及逐边段名")
        name = identifier(item["id"])
        ensure(name not in loops, "桥体编号重复")
        ring = simple_ring(item["vertices_mm"])
        labels = item["zones"]
        ensure(isinstance(labels,list) and len(labels)==len(ring) and all(isinstance(v,str) for v in labels),
               "每条有向边必须指定一个段名")
        labels = [LABELS.get(v,v) for v in labels]
        ensure(all(v in ZONES for v in labels), "无法识别轮廓段名")
        for previous in loops.values():
            other = previous["vertices_mm"]
            ensure(not (_point_in_poly(*ring[0],other) or _point_in_poly(*other[0],ring)
                        or any(touches(a,b,c,d) for a,b in edges(ring) for c,d in edges(other))),
                   "独立桥体不能相交、接触或嵌套")
        loops[name] = dict(id=name,vertices_mm=ring,zones=labels)
    seats = outline.get("rail_supports")
    ensure(isinstance(seats,dict) and set(seats)==set(SIDES), "须分别指定左右挂轨支承边")
    result = dict(kind=kind,contours=list(loops.values()),rail_supports={})
    for side,seat in seats.items():
        ensure(isinstance(seat,dict) and set(seat)=={"contour_id","edge"} and
               isinstance(seat["contour_id"],str) and seat["contour_id"] in loops, "挂轨支承轮廓编号无效")
        item, i = loops[seat["contour_id"]], seat["edge"]
        ring = item["vertices_mm"]
        ensure(type(i) is int and 0<=i<len(ring) and item["zones"][i]=="soffit", "须指定真实梁底支承边序号")
        a,b = ring[i],ring[(i+1)%len(ring)]
        ensure(abs(a[1]-b[1])<=EPS and (b[0]-a[0])*area2(ring)>0, "挂轨面须为朝下的水平梁底")
        if kind=="t_girder":
            ensure(min(ring[i-1][1],ring[(i+2)%len(ring)][1]) > a[1]+EPS,
                   "T 梁挂轨边须位于向下凸出的肋底")
        result["rail_supports"][side] = dict(contour_id=item["id"],edge=i)
    if kind=="double_box":
        ensure(seats["left"]["contour_id"]!=seats["right"]["contour_id"], "双箱须分别指定左右箱体")
    for k,v in dimensions(result).items():
        ensure(bridge.get(k) is None or abs(scalar(bridge[k])-v)<1.e-6, "实测轮廓与桥梁尺寸冲突 "+k)
    if "targets_by_side" in outline:
        result["targets_by_side"] = side_targets(outline["targets_by_side"], bridge)
    obs = obstacles(outline.get("obstacles",[]),loops)
    if obs:
        result["obstacles"] = obs
    return result


def _on_side(a, b, sign):
    """Split only target segments at the rail plane. Never split, mirror or cap a solid."""
    if max(sign*a[0], sign*b[0]) <= 0:
        return None
    if a[0]*b[0] < 0:
        cross = (0., a[1]-a[0]*(b[1]-a[1])/(b[0]-a[0]))
        if sign*a[0] < 0:
            a = cross
        else:
            b = cross
    return [(sign*x,y) for x,y in (a,b)]


def geometry(bridge, outline, h):
    result = dict(sides={}, obstacles=[], cells=[], datum_mm=h, kind=outline["kind"], contours=[])
    for item in outline["contours"]:
        poly = [(x,y+h) for x,y in item["vertices_mm"]]
        result["contours"].append(dict(item,vertices_mm=poly))
        result["cells"].extend(convex_cells(poly))
    for side,sign in zip(SIDES,(-1,1)):
        selected = outline.get("targets_by_side",{}).get(side,bridge.get("inspection_targets") or [])
        points = [p for loop in result["contours"] for p in loop["vertices_mm"]]
        end = max(sign*p[0] for p in points)
        top = max(y for x,y in points if sign*x==end)
        target, found = {},set()
        support = outline["rail_supports"][side]
        for index,loop in enumerate(result["contours"]):
            ring = loop["vertices_mm"]
            for i,((a,b),zone) in enumerate(zip(edges(ring),loop["zones"],strict=True)):
                if support["contour_id"] == loop["id"] and i == support["edge"]:
                    xs = sorted([a[0],b[0]])
                    seat = dict(support,contour=index,interval_mm=xs,y_mm=a[1],
                                level_above_datum_mm=a[1]-h)
                if zone in selected:
                    segment = _on_side(a,b,sign)
                    if segment:
                        target[f"{zone}_{index}.{i}"] = segment
                        found.add(zone)
        missing = sorted(set(selected)-found)
        ensure(not missing, f"{side} 侧缺少指定检修段 {missing}")
        result["sides"][side] = dict(sign=sign, poly=[], targets=target, zones=[],
                                     end=end, deck=top, rail_support=seat)
    place_obstacles(result,outline.get("obstacles",[]),h)
    return result


def seat_check(side, car, margin, geometry):
    seat = side["rail_support"]
    x = side["sign"]*car["rail_s_mm"]
    lo,hi = seat["interval_mm"]
    left, right = x-lo,hi-x
    # Check a vertical hanger line independently of the two vehicle polygons.
    # Exclude only the endpoint on its designated support surface.
    y0,y1 = car["lug_top_y_mm"],seat["y_mm"]
    blocked = []
    for loop in geometry["contours"] + [dict(id=i,vertices_mm=p) for i,p in
                                        zip(geometry.get("obstacle_ids",[]),geometry["obstacles"])]:
        for edge,(a,b) in enumerate(edges(loop["vertices_mm"])):
            if loop["id"] == seat["contour_id"] and edge == seat["edge"]:
                continue
            if y1 > y0 and touches((x,y0),(x,y1-1.e-5),a,b):
                blocked.append(dict(id=loop["id"],edge=edge))
    return dict(seat,x_mm=x,edge_distances_mm=[left,right],required_edge_mm=margin,
                signed_margin_mm=min(left,right)-margin,vertical_span_mm=y1-y0,blocked_by=blocked)


def penetration(a,b):
    """A signed interior witness on colliding polygon boundaries, not a separation vector."""
    from envelope_solver import _dist_pt_to_seg, _point_in_poly
    from continuous_envelope import _crossing
    best = None
    for poly,solid,reverse in ((a,b,False),(b,a,True)):
        sides = list(edges(solid))
        for p,q in edges(poly):
            length = math.dist(p,q)
            if length <= EPS:
                continue
            cuts = {0.,1.}
            for u,v in sides:
                point = _crossing(p,q,u,v)
                if point is not None:
                    cuts.add(math.dist(p,point)/length)
            cuts = sorted(cuts)
            for t in [0.]+[(lo+hi)/2 for lo,hi in zip(cuts,cuts[1:])]:
                point = (p[0]+t*(q[0]-p[0]),p[1]+t*(q[1]-p[1]))
                if _point_in_poly(*point,solid):
                    depth,near = min(_dist_pt_to_seg(*point,*u,*v) for u,v in sides)
                    if depth>EPS and (best is None or -depth < best[0]):
                        best = (-depth,near,point) if reverse else (-depth,point,near)
    return best


def collision(side, car_polygons, geometry):
    from bridge_design import poly_gap
    loops = [("gap",item["id"],item["vertices_mm"]) for item in geometry["contours"]]
    loops.extend(("obstacle",name,p) for name,p in zip(geometry.get("obstacle_ids",[]), geometry["obstacles"]))
    minimum = None
    for index,(label,name,points) in enumerate(loops):
        ring = [(side["sign"]*x,y) for x,y in points]
        for component,poly in zip(("body","portal"), car_polygons):
            gap = poly_gap(poly,ring)
            if gap[0] <= EPS:
                gap = penetration(poly,ring) or gap
            if minimum is None or gap[0] < minimum[0][0]:
                minimum = gap, label, dict(contour=index,contour_id=name,component=component)
    return minimum
