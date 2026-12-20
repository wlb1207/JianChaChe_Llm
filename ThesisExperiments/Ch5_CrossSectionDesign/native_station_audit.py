"""Independent member counts and positioning from the saved assembly B-rep (mm)."""
from collections import defaultdict
import math


def extrema(tsv):
    parts = defaultdict(list)
    rows = tsv.read_text("utf16").splitlines()
    if not rows[0].startswith("DOCUMENT\t") or rows[-1] != "COMPLETE\t1":
        raise ValueError("Incomplete CAD extraction")
    for line in rows:
        r = line.split("\t")
        if r[0] == "EXTREME":
            point = tuple(map(float, r[3:6]))
            if len(point) != 3 or not all(map(math.isfinite, point)):
                raise ValueError("Bad CAD point")
            parts[r[1]].append(point)
    if not parts or any(len(v) % 6 for v in parts.values()):
        raise ValueError("Missing solid extrema")
    return parts


def centres(parts):
    return {k: tuple((min(q)+max(q))/2 for q in zip(*pts)) for k, pts in parts.items()}


def check_stations(tsv, plan):
    """One side brace per bay and face plus one plan brace per bay.

    Use bay membership for oblique cuts, not bounding-box centre equality.
    On an inclined arm check the measured 1220 mm pitch on *both* faces.
    """
    coords = centres(extrema(tsv))
    (x0, _, z0), = [pt for k, pt in coords.items() if k.startswith("桁架1") and "/35-花" in k]
    stations = [-plan["rail_generated_mm"]/2]
    for length in plan["rail_bays_mm"]:
        stations.append(stations[-1]+length)
    groups = {"mid_front": [], "mid_back": [], "mid_plan": []}
    arms = {side+face: [] for side in ("left", "right") for face in ("_front", "_back")}
    for name, (x,y,z) in coords.items():
        face = "_front" if x>x0 else "_back"
        if name.startswith("桁架1"):
            if "/7-方管" in name or "/7-central-bay" in name:
                groups["mid"+face].append(z-z0)
            if "/21-方管" in name or "/21-central-bay" in name:
                groups["mid_plan"].append(z-z0)
        if name.startswith("桁架2") and "/7-方管" in name:
            # 2E follows the P16 convention. The older equal-arm tables retain their original labels.
            left = z>z0 if plan.get("sides_2e") else z<z0
            arms[("left" if left else "right")+face].append([abs(z-z0), y])
    issues = []
    for key, group in groups.items():
        group.sort()
        if len(group) != len(stations)-1 or not all(a<x<b for x,a,b in zip(group,stations,stations[1:])):
            issues.append(key)
    for key, group in arms.items():
        group.sort()
        nominal = plan.get("sides_2e", {}).get(key.split("_")[0],plan)["n2"]
        if len(group) != nominal-1 or any(abs(math.dist(a,b)-1220)>.1 for a,b in zip(group,group[1:])):
            issues.append(key)
    for wing in ("left","right"):
        if any(math.dist(a,b) > .1 for a,b in zip(arms[wing+"_front"],arms[wing+"_back"])):
            issues.append(wing+"_faces")
    return dict(issues=issues, boundaries_mm=stations, mid_mm=groups, arm_mm=arms)
