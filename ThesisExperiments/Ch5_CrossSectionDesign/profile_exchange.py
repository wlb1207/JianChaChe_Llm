"""Full-ring CSV/DXF interchange. No unit, arc, rail origin or support inference."""
from collections import defaultdict
import math
import re

from bridge_outline import ensure, SIDES, ZONES
from profile_solids import canonical, dimensions, edges, KINDS

HEADER = ["kind","unit","rail_mid_x","soffit_y","role","id","index","x","y","zone","support"]
UNITS = {"mm":1., "cm":10., "m":1000.}


def imported(kind, bodies, obs, seats, origin, unit):
    def relative(paths):
        for item in paths:
            item["vertices_mm"] = [[round(v-origin[i],8) for i,v in enumerate(point)]
                                   for point in item["vertices_mm"]]
        return paths
    result = canonical(dict(kind=kind, contours=relative(bodies), obstacles=relative(obs),
                            rail_supports=seats), {})
    return dict(outline=result, **dimensions(result), source_unit=unit, datum_xy_mm=origin,
                pending=0, message=f"已导入 {len(bodies)} 个桥体、{len(obs)} 个障碍物及左右挂轨边。请核对轨距与检修目标。")


def from_csv(rows):
    items = {}
    seats = {}
    reference = None
    for row in rows:
        if not row:
            continue
        ensure(len(row)==len(HEADER), "多轮廓 CSV 列数错误")
        kind,unit,x0,y0,role,name,index,x,y,label,seat = row
        ensure(unit in UNITS and kind in KINDS, "桥型或长度单位缺失")
        ensure(x0.strip() and y0.strip(), "必须显式提供轨道中线及梁底基准")
        scale = UNITS[unit]
        origin = [float(x0)*scale,float(y0)*scale]
        ensure(all(map(math.isfinite,origin)), "导入基准必须为有限数值")
        current = kind,unit,origin
        ensure(reference is None or current==reference,"桥型、比例或基准不一致")
        reference = current
        ensure(role in ("bridge","obstacle") and name, "须指定桥体或障碍物及编号")
        item = items.setdefault((role,name),dict(id=name,vertices_mm=[]))
        i = len(item["vertices_mm"])
        ensure(int(index)==i, "逐轮廓顶点序号应从 0 连续递增")
        item["vertices_mm"].append([float(x)*scale,float(y)*scale])
        if role=="obstacle":
            ensure(not label and not seat, "障碍物不允许指定检修段或支承边")
            continue
        item.setdefault("zones",[]).append(label)
        ensure(seat in ("","left","right","both"),"未知布轨侧别")
        for side in (SIDES if seat=="both" else [seat] if seat else []):
            ensure(side not in seats, "挂轨支承面重复")
            seats[side] = dict(contour_id=name,edge=i)
    ensure(reference is not None,"无轮廓测点")
    bodies = [v for (role,_),v in items.items() if role=="bridge"]
    obs = [v for (role,_),v in items.items() if role=="obstacle"]
    return imported(kind,bodies,obs,seats,origin,unit)


def csv_rows(geometry):
    def rows(role,name,points,labels):
        for i,(x,y) in enumerate(points):
            seats = [k for k,side in geometry["sides"].items()
                     if (side["rail_support"]["contour_id"],side["rail_support"]["edge"])==(name,i)]
            yield [geometry["kind"],"mm",0,0,role,name,i,x,round(y-geometry["datum_mm"],8),
                   labels[i] if labels else "","both" if len(seats)==2 else next(iter(seats),"")]
    for body in geometry["contours"]:
        yield from rows("bridge",body["id"],body["vertices_mm"],body["zones"])
    for name,poly in zip(geometry.get("obstacle_ids",[]),geometry["obstacles"],strict=True):
        yield from rows("obstacle",name,poly,None)


def encode_layer(name):
    """Write AC1015 symbol names as ASCII with four-digit Unicode escapes."""
    if name.isascii():
        return name
    raw = name.encode("utf-16-be")
    units = (int.from_bytes(raw[i:i+2],"big") for i in range(0,len(raw),2))
    return "".join(chr(v) if v<128 else f"\\U+{v:04X}" for v in units)


def decode_layer(name):
    if "\\U+" not in name:
        return name
    decoded = re.sub(r"\\U\+([0-9a-fA-F]{4})",lambda m:chr(int(m[1],16)),name)
    ensure("\\" not in decoded, "DXF 图层 Unicode 转义无效")
    # Join surrogate pairs while rejecting unpaired codes.
    return decoded.encode("utf-16-be","surrogatepass").decode("utf-16-be")


def from_dxf(items, datum, unit):
    ensure(len(datum)==1,"多轮廓 DXF 须用唯一的 DATUM_桥型 点标记轨道中线及梁底基准")
    kind,origin = datum[0]
    bodies,obs = [],[]
    axes = []
    segments = defaultdict(list)
    annotations = []
    named_layers = set()
    for layer,points,linear,closed in items:
        upper = layer.upper()
        if upper.startswith(("BRIDGE_", "OBSTACLE_")) or upper in ("BRIDGE","OBSTACLE"):
            ensure(linear and closed, "桥体和障碍物须为闭合平面直线多段线")
            if points and points[0]==points[-1]:
                points = points[:-1]
            role,_,name = layer.partition("_")
            ensure(name and layer.casefold() not in named_layers, "多轮廓桥体与障碍物图层必须有唯一编号")
            named_layers.add(layer.casefold())
            item = dict(id=name,vertices_mm=points)
            if role.upper()=="BRIDGE":
                item["zones"] = [None]*len(points)
                bodies.append(item)
                for i,(a,b) in enumerate(edges(points)):
                    segments[tuple(sorted((a,b)))].append((item,i))
            else:
                obs.append(item)
        elif upper.startswith(("SURF_","RAIL_")):
            ensure(linear and len(points)==2 and not closed, "轮廓标注须为开口直线段")
            annotations.append((upper,tuple(sorted(points))))
        elif upper=="HANGER_AXIS":
            ensure(linear and not closed and len(points)==2 and points[0][0]==points[1][0]
                   and points[0]!=points[1],"吊点轴线须为竖直开口线段")
            axes.append(points[0][0])
        else:
            raise ValueError("未知断面标注 "+layer)
    seats = {}
    for layer,key in annotations:
        matches = segments.get(key,[])
        ensure(len(matches)==1,"标注未能唯一对应一条完整桥体边")
        item,i = matches[0]
        label = layer.partition("_")[2].lower()
        if layer.startswith("SURF_"):
            ensure(label in ZONES and item["zones"][i] is None, "未知或重复的目标段")
            item["zones"][i] = label
        else:
            ensure(label in SIDES and label not in seats, "挂轨支承标注错误或重复")
            seats[label] = dict(contour_id=item["id"],edge=i)
    ensure(all(None not in b["zones"] for b in bodies), "轮廓每条边须标注 SURF_ 段名，不检修的边标为 SURF_SKIP")
    data = imported(kind,bodies,obs,seats,origin,unit)
    if axes:
        ensure(len(axes)==2 and min(axes)<max(axes) and abs(sum(axes)-2*origin[0])<1.e-6,
               "吊点轴线与轨道中线冲突")
        data["rail_gauge_mm"] = max(axes)-min(axes)
        for side,x in zip(SIDES,sorted(axes)):
            seat = seats[side]
            ring = next(item["vertices_mm"] for item in bodies if item["id"]==seat["contour_id"])
            i = seat["edge"]
            lo,hi = sorted((ring[i][0], ring[(i+1)%len(ring)][0]))
            ensure(lo-1.e-6<=x-origin[0]<=hi+1.e-6,"吊点轴线与挂轨支承边冲突")
    return data


def dxf_layers(geometry):
    for body in geometry["contours"]:
        ring = body["vertices_mm"]
        yield "BRIDGE_"+body["id"],ring,True
        for i,((a,b),zone) in enumerate(zip(edges(ring), body["zones"],strict=True)):
            yield "SURF_"+zone.upper(),[a,b],False
            for side,info in geometry["sides"].items():
                mount = info["rail_support"]
                if (mount["contour_id"],mount["edge"]) == (body["id"],i):
                    yield "RAIL_"+side.upper(),[a,b],False
    for name,poly in zip(geometry.get("obstacle_ids",[]),geometry["obstacles"],strict=True):
        yield "OBSTACLE_"+name,poly,True
