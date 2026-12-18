"""Wind on the two side frames. Tributary widths distribute a separately specified resultant."""
import csv
import math
from collections import defaultdict

PLANES = (0., 1350.)


def nominal_widths(p):
    return {11: p.upper_b, 12: p.lower_b, 112: p.lower_b, 212: p.lower_b, 13: 50., 113: 50.,
            213: 50., 14: 50., 15: p.guard_b, 16: 230., 17: 210., 18: 70., 19: 50.,
            21: 50., 22: 50., 23: 50., 123: 50.}


def face_factors(direction):
    if direction not in (1, -1):
        raise ValueError("Expected +Z or -Z wind")
    return (1., .70) if direction == 1 else (-.70, -1.)


def schedule(p, kps, lines, *, precision=(3,3,3)):
    """First moments from the unmeshed line endpoints as emitted by the K commands."""
    widths = nominal_widths(p)
    planes = {}
    for plane, z in enumerate(PLANES, 1):
        groups = defaultdict(list)
        area = mx = my = 0.
        for lid, (i, j, sec, _) in enumerate(lines, 1):
            a, b = (tuple(round(v, k) for v,k in zip(kps[n-1],precision,strict=True)) for n in (i, j))
            if max(abs(a[2]-z), abs(b[2]-z)) > .01:
                continue
            width = widths.get(sec, 0.)
            weight = width * math.hypot(b[0]-a[0], b[1]-a[1])
            if not math.isfinite(weight) or weight <= 0:
                raise ValueError(f"Invalid wind member {lid}, section {sec}")
            groups[width].append(lid)
            area += weight
            mx += weight * (a[0]+b[0]) / 2
            my += weight * (a[1]+b[1]) / 2
        if not area:
            raise ValueError(f"Empty wind plane {plane}")
        planes[str(plane)] = dict(z_mm=z, weight_mm2=area, centroid_xy_mm=[mx/area, my/area],
            groups=[dict(width_mm=float(w), lines=g) for w, g in sorted(groups.items())])
    return dict(method="tributary", planes=planes, forward=list(face_factors(1)), reverse=list(face_factors(-1)),
                includes_pins=True, coefficient_verified=False)


def _ranges(ids):
    first = last = ids[0]
    for lid in ids[1:]:
        if lid != last+1:
            yield first, last
            first = lid
        last = lid
    yield first, last


def apdl_table(plan):
    """Accumulate half of each BEAM188 projected segment weight at each physical end."""
    out = ["! BEAM188 projected wind weights", "ALLSEL,ALL", "*GET,NMAXW,NODE,0,NUM,MAX",
           "*DIM,WRAW,ARRAY,NMAXW,2", "*DIM,WNID,ARRAY,NMAXW,2",
           "*DIM,WCOUNT,ARRAY,2", "*DIM,WSUM,ARRAY,2"]
    for k, face in plan["planes"].items():
        for group in face["groups"]:
            out.append("LSEL,NONE")
            out.extend(f"LSEL,A,LINE,,{a},{b}" for a, b in _ranges(group["lines"]))
            out.extend(["ESLL,S", "ESEL,R,TYPE,,1", "*GET,NEWIND,ELEM,0,COUNT",
                        "*GET,IWEL,ELEM,0,NUM,MIN", "*DO,IWW,1,NEWIND",
                        "IWNA=NELEM(IWEL,1)", "IWNB=NELEM(IWEL,2)",
                        "WXAB=NX(IWNA)-NX(IWNB)", "WYAB=NY(IWNA)-NY(IWNB)",
                        f"WSEG=SQRT(WXAB**2+WYAB**2)*{group['width_mm']*.5:.9f}",
                        f"WRAW(IWNA,{k})=WRAW(IWNA,{k})+WSEG",
                        f"WRAW(IWNB,{k})=WRAW(IWNB,{k})+WSEG", "IWEL=ELNEXT(IWEL)", "*ENDDO"])
    out.extend(["ALLSEL,ALL", "CMSEL,S,ND_BEAM_ALL", "*GET,NWB,NODE,0,COUNT",
                "*CFOPEN,wind_faces,csv", "*DO,IWF,1,2", "*GET,IWN,NODE,0,NUM,MIN",
                "*DO,IWJ,1,NWB", "WNVAL=WRAW(IWN,IWF)", "*IF,WNVAL,GT,0,THEN",
                "WNX=NX(IWN)", "WNY=NY(IWN)", "WNZ=NZ(IWN)", "WCOUNT(IWF)=WCOUNT(IWF)+1",
                "WNID(WCOUNT(IWF),IWF)=IWN", "WSUM(IWF)=WSUM(IWF)+WNVAL",
                "*VWRITE,IWF,IWN,WNX,WNY,WNZ,WNVAL", "(F3.0,',',F10.0,4(',',F20.9))",
                "*ENDIF", "IWN=NDNEXT(IWN)", "*ENDDO", "*ENDDO", "*CFCLOS", "ALLSEL,ALL",
                "N_WIND_NODES=WCOUNT(1)+WCOUNT(2)"])
    return out


def apply_wind(direction, mode):
    out = ["ALLSEL,ALL"]
    for k, (factor, face) in enumerate(zip(face_factors(direction), ("FRONT", "REAR")), 1):
        force = f"FZ_WIND_TOT*({factor:.2f}/1.70)"
        if mode == "tributary":
            out.extend([f"*DO,IWJ,1,WCOUNT({k})", f"IWN=WNID(IWJ,{k})",
                        f"F,IWN,FZ,{force}*WRAW(IWN,{k})/WSUM({k})", "*ENDDO"])
        elif mode == "node_equal":
            out.extend([f"CMSEL,S,ND_WIND_{face}", f"F,ALL,FZ,{force}/N_WIND_{face}"])
        else:
            raise ValueError("Unknown wind distribution")
    return out


def wind_rows(csv_path):
    seen = set()
    with open(csv_path, encoding="ascii", newline="") as stream:
        for row in csv.reader(stream):
            if not row:
                continue
            plane, node, x, y, z, weight = map(float, row)
            if (not all(map(math.isfinite, (node, x, y, z, weight))) or plane not in (1, 2)
                    or node <= 0 or not node.is_integer() or node in seen or weight <= 0
                    or abs(z-PLANES[int(plane)-1]) >= .01):
                raise ValueError("Invalid or duplicate wind node")
            seen.add(node)
            yield int(plane), int(node), x, y, z, weight


def check_wind_faces(csv_path, plan):
    """Independently recover zeroth and first moments from the solver mesh."""
    rows = list(wind_rows(csv_path))
    result = []
    for plane in (1, 2):
        face = plan["planes"][str(plane)]
        group = [r for r in rows if r[0] == plane]
        area = math.fsum(r[5] for r in group)
        if not group or abs(area-face["weight_mm2"]) >= .02:
            raise ValueError(f"Wind weight mismatch on plane {plane}")
        center = [math.fsum(r[i]*r[5] for r in group)/area for i in (2, 3)]
        error = math.dist(center, face["centroid_xy_mm"])
        if not error < .001:
            raise ValueError(f"Wind centroid mismatch on plane {plane}")
        result.append(dict(plane=plane, nodes=len(group), weight_mm2=area, centroid_xy_mm=center,
                           centroid_error_mm=error, weight_error_mm2=area-face["weight_mm2"]))
    return result
