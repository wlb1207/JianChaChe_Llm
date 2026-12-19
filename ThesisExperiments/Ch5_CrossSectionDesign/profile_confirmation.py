"""Explicit drawing/image confirmation. No OCR, model call or guessed dimension."""
from copy import deepcopy

from bridge_outline import ensure, outline_data, scalar
from profile_exchange import UNITS
from profile_solids import dimensions, KINDS


class Incomplete(ValueError):
    def __init__(self, missing=(), conflicts=()):
        self.missing = list(dict.fromkeys(missing))
        self.conflicts = [k for k in dict.fromkeys(conflicts) if k not in self.missing]
        super().__init__("请明确或复核图纸输入 " + "、".join(self.missing+self.conflicts))


REQUIRED = ("source_kind","confirmed","unit","scale","soffit_y","kind","contours","rail_supports","obstacles")
ALLOWED = {*REQUIRED,"rail_centers","rail_gauge","rail_mid_x","targets_by_side"}


def _outline(form):
    if not isinstance(form, dict):
        raise Incomplete(["confirmation", *REQUIRED, "rail_centers or rail_gauge+rail_mid_x"])
    missing = [k for k in REQUIRED if form.get(k) is None]
    conflicts = sorted(str(k) for k in set(form)-ALLOWED)
    if form.get("confirmed") is not True and "confirmed" not in missing:
        missing.append("confirmed=True")
    if "source_kind" not in missing and form["source_kind"] not in ("image","drawing"):
        conflicts.append("source_kind")
    if "kind" not in missing and form["kind"] not in KINDS:
        conflicts.append("kind")
    if not isinstance(form.get("contours"),list) or not form["contours"]:
        missing.append("contours")
    else:
        for i,body in enumerate(form["contours"]):
            for key in ("id","vertices","zones"):
                if not isinstance(body,dict) or not body.get(key):
                    missing.append(f"contours[{i}].{key}")
    if form.get("obstacles") is not None:
        if not isinstance(form["obstacles"],list):
            conflicts.append("obstacles")
        else:
            for i,body in enumerate(form["obstacles"]):
                for key in ("id","vertices"):
                    if not isinstance(body,dict) or not body.get(key):
                        missing.append(f"obstacles[{i}].{key}")
    for side in ("left","right"):
        seat = (form.get("rail_supports") or {}).get(side) if isinstance(form.get("rail_supports"),dict) else None
        for key in ("contour_id","edge"):
            if not isinstance(seat,dict) or seat.get(key) is None:
                missing.append(f"rail_supports.{side}.{key}")
    if form.get("rail_centers") is None:
        missing.extend(k for k in ("rail_mid_x","rail_gauge") if form.get(k) is None)
    unit = form.get("unit")
    if unit is not None and (not isinstance(unit,str) or
            (unit not in UNITS and not (unit=="px" and form.get("source_kind")=="image"))):
        conflicts.append("unit")
    if missing or conflicts:
        raise Incomplete(missing,conflicts)
    # scale is actual drawing units per coordinate unit; for px it is mm/pixel.
    factor = scalar(form["scale"],"scale",positive=True)*UNITS.get(unit,1.)
    y0 = scalar(form["soffit_y"],"soffit_y")
    if form.get("rail_centers") is not None:
        pair = form["rail_centers"]
        ensure(isinstance(pair,list) and len(pair)==2,"rail_centers")
        left,right = (scalar(x,"rail_centers") for x in pair)
        ensure(right>left,"rail_centers")
        center, gauge = (left+right)/2.,right-left
        for key,value in (("rail_mid_x",center),("rail_gauge",gauge)):
            if key in form:
                ensure(abs(scalar(form[key],key)-value)*factor<1.e-6,key)
    else:
        center = scalar(form["rail_mid_x"],"rail_mid_x")
        gauge = scalar(form["rail_gauge"],"rail_gauge",positive=True)
    def convert(row, is_body):
        keys = {"id","vertices","zones"} if is_body else {"id","vertices"}
        ensure(isinstance(row,dict) and set(row)==keys,"contours or obstacles")
        ensure(isinstance(row["vertices"],list),"vertices")
        pts=[]
        for v in row["vertices"]:
            ensure(isinstance(v,list) and len(v)==2, "vertices")
            pts.append([(scalar(v[0])-center)*factor,(scalar(v[1])-y0)*factor])
        return dict(id=row["id"],vertices_mm=pts,**(dict(zones=row["zones"]) if is_body else {}))
    outline = dict(kind=form["kind"], contours=[convert(v,True) for v in form["contours"]],
                   rail_supports=form["rail_supports"],
                   obstacles=[convert(v,False) for v in form["obstacles"]])
    if "targets_by_side" in form:
        outline["targets_by_side"] = form["targets_by_side"]
    return outline, scalar(gauge*factor,"rail_gauge_mm",positive=True)


def confirmed_request(request):
    """Idempotently verify the original form even when a frozen outline accompanies it."""
    if not (isinstance(request,dict) and ("source_kind" in request or "confirmation" in request)):
        return request
    try:
        req = deepcopy(request)
        form = req.get("confirmation")
        body,gauge = _outline(form)
        source = req.pop("source_kind", form["source_kind"])
        ensure(source==form["source_kind"], "source_kind")
        b = req.get("bridge")
        if not isinstance(b,dict):
            raise Incomplete(["bridge"])
        missing = [k for k in ("walkway_to_soffit_mm","inspection_targets","rated_load_kn",
                               "min_clearance_mm","max_reach_mm") if b.get(k) is None]
        if missing:
            raise Incomplete(["bridge."+k for k in missing])
        ensure(b.get("rail_mode","fixed")=="fixed", "bridge.rail_mode")
        if b.get("rail_gauge_mm") is not None:
            ensure(abs(scalar(b["rail_gauge_mm"])-gauge)<1.e-6, "bridge.rail_gauge_mm")
        outline = outline_data(body,b)
        # A confirmed pair cannot lie outside the explicitly annotated support edges.
        for side,x in (("left",-gauge/2),("right",gauge/2)):
            support=outline["rail_supports"][side]
            ring=next(c["vertices_mm"] for c in outline["contours"] if c["id"]==support["contour_id"])
            i=support["edge"]
            a,z=sorted((ring[i][0],ring[(i+1)%len(ring)][0]))
            ensure(a-1.e-7<=x<=z+1.e-7,"rail_supports."+side)
        if "outline" in req:
            ensure(outline==outline_data(req["outline"],b), "outline")
        b.update(rail_mode="fixed",rail_gauge_mm=gauge,**dimensions(outline))
        from bridge_outline import custom_bridge, section_geometry
        # Input and frozen designs must validate the same labelled target edges.
        section_geometry(custom_bridge(b,outline), outline)
        req["outline"] = outline
        return req
    except Incomplete:
        raise
    except (ValueError, TypeError, ArithmeticError, KeyError, IndexError) as exc:
        raise Incomplete(conflicts=[str(exc)]) from exc


def refusal(error):
    import design_status as level
    fields = error.missing + error.conflicts
    decision = level.verdict(level.INPUT_INCOMPLETE, ["PROFILE_CONFIRMATION_REQUIRED"],
                             dict(evaluated=0), actions=[dict(action="CONFIRM_DRAWING",fields=fields)])
    decision.update(missing_fields=error.missing, conflicting_fields=error.conflicts)
    return level.attach(dict(status=level.INPUT_INCOMPLETE, message=str(error),
                             cad_status="NOT_RUN",mechanics="NOT_RUN",whole_vehicle_verified=False),decision)
