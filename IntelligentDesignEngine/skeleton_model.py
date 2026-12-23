"""Step 2B centreline/plate exchange, in mm. Identical geometry for FE and STEP.

The contract is immutable. The design parameters are a proposal, so the critic
can inspect a valid but non-compliant candidate before admitting it.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any, Mapping

import numpy as np
from jsonschema import Draft202012Validator

from ._physics import Candidate
from .contract_and_negotiation import DesignContract
from .contract_schema import (ANGLE, NUMBER, POSITIVE, SECTION, SHA, STR, TOPOLOGY,
                              array, closed)
from .llm_adapter import strict_loads
from .section_geometry_parser import SHOULDER_MM, TIER_1, TIER_2, mother_layout, BridgeSectionEnvelope

Json = dict[str, Any]
GROUPS = ("upper_chord", "lower_chord", "vertical_web", "diag_web", "k_brace",
          "x_brace", "portal_frame", "tower", "transverse_tie", "guardrail")
WEB_GROUPS = GROUPS[2:6]
GROUP_NAMES = dict(zip((*GROUPS,"plate"),
                       ("上弦","下弦","竖腹杆","斜腹杆","K 撑","X 撑","门架","端塔","横联","护栏","铺板"),
                       strict=True))
GRADES = ("Q355B", "Q460C", "6061-T6", "6082-T6", "5052-H32", "5083-H116")
WIDTH = 1350.
LOWER, UPPER = -450., 1150.
WAISTS = (395., 755.)
TOWER_X, TOP_GUARD = 950., 1200.
LINTEL_DROP = 110.
CAP_HEIGHT = 1827.
KNEE_Z = 420.
CLEAR_HALF = 350.  # unobstructed strip inside the two portal haunches
LUG = (80., 80., 8.)
# Local details have their own sections, independent of the primary posts.
DETAILS = {
    "rail_lug": ("portal_frame", LUG),
    "portal_cap": ("portal_frame", (80., 40., 5.)),
    "portal_cheek": ("portal_frame", (80., 40., 5.)),
    "portal_longitudinal": ("portal_frame", (100.,100.,6.)),
    "portal_knee": ("portal_frame", (100., 100., 6.)),
    "portal_foot": ("portal_frame", (60.,60.,5.)),
    "floor_shear": ("transverse_tie", (50., 50., 4.)),
}
for _side in ("left","right"):
    for _role in ("tower_", "tower_diag_"):
        DETAILS[_role+_side] = ("tower",(40.,40.,3.))
P16 = ("p16_left", "p16_right")
DEFAULT_SECTIONS = {
    "upper_chord": [70, 70, 5], "lower_chord": [70, 70, 5],
    **{g: [50, 50, 5] for g in WEB_GROUPS},
    "portal_frame": [150, 150, 8], "tower": [60, 60, 5],
    "transverse_tie": [50, 70, 4], "guardrail": [40, 40, 3],
}
ID = {"type": "integer", "minimum": 1}
GRADE = {"enum": list(GRADES)}
TUBE = array(POSITIVE, 3)
BALLAST = closed({"mass_kg": {"type": "number", "minimum": 0}, "x_mm": NUMBER})
SPEC_SCHEMA = closed({
    "sections": closed(dict.fromkeys(GROUPS, TUBE)),
    "materials": closed(dict.fromkeys((*GROUPS, "plate"), GRADE)),
    "angle_deg": ANGLE, "topology": TOPOLOGY, "wheel_count": {"enum": [4, 6, 8]},
    "depth_mm": {"const": UPPER-LOWER},
    "plate_mm": POSITIVE, "counterweight": BALLAST, "dual_drive": {"type": "boolean"},
    "engineering_release": {"const": False},
    "sway_bracing": {"enum": ["cross_frames", "portal_knees", "combined"]},
    "tower_backstay": {"type": "boolean"},
}, optional=("sway_bracing", "tower_backstay"))
XYZ = {"x_mm": NUMBER, "y_mm": NUMBER, "z_mm": NUMBER}
NODE = closed({"id": ID, **XYZ, "zone": STR})
MEMBER = closed({"id": ID, "ni": ID, "nj": ID, "group": {"enum": list(GROUPS)},
                 "section_b_mm": POSITIVE, "section_h_mm": POSITIVE, "section_t_mm": POSITIVE,
                 "material": GRADE, "zone": STR})
PLATE = closed({"id": ID, "corner_node_ids": {**array(ID, 4), "uniqueItems": True},
                "bearing_node_ids": {**array(ID, 4), "uniqueItems": True},
                "thickness_mm": POSITIVE, "material": GRADE, "zone": STR})
SUPPORT = closed({"node_id": ID, **XYZ, "side": {"enum": ["L", "R"]},
                  "restraints": {**array({"enum": ["UX", "UY", "UZ"]}), "minItems": 1,
                                 "uniqueItems": True}})
AXES = "mm | x: rail midpoint, right + | y: soffit, up + | z: bridge longitudinal, centred"
LAYOUT = closed({"n1": ID, "n2_left": ID, "n2_right": ID, "left_arm_mm": POSITIVE,
                 "right_arm_mm": POSITIVE, "width_mm": POSITIVE, "walkway_y_mm": NUMBER,
                 "clearance_mm": NUMBER, "tower_top_mm": POSITIVE, "shoulder_mm": POSITIVE,
                 "tier": {"enum":[TIER_1,TIER_2]}, "left_tip": array(ID, 2), "right_tip": array(ID, 2),
                 "mid_nodes": array(ID, 2), "lower_y_mm": NUMBER, "upper_y_mm": NUMBER,
                 "waist_y_mm": array(NUMBER,2), "walkway_width_mm": POSITIVE,
                 "portal_headroom_mm": POSITIVE, "p16_size_mm": array(POSITIVE,2),
                 "tower_guard_height_mm": POSITIVE, "truss_guard_height_mm": POSITIVE})
SKELETON_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "title": "StructureSkeleton",
    **closed({"schema_version": {"const": "2B.2"}, "axes": {"const": AXES},
              "engineering_release": {"const": False}, "contract_sha256": SHA,
              "skeleton_sha256": SHA, "bridge_section_envelope": SECTION, "design": SPEC_SCHEMA,
              "layout": LAYOUT, "counterweight": BALLAST, "nodes": {**array(NODE), "minItems": 4},
              "members": {**array(MEMBER), "minItems": 3}, "plates": {**array(PLATE), "minItems": 1},
              "supports": array(SUPPORT, 4)}),
}
Draft202012Validator.check_schema(SKELETON_SCHEMA)
_VALIDATE = Draft202012Validator(SKELETON_SCHEMA)
_SPEC = Draft202012Validator(SPEC_SCHEMA)


def canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Node:
    id: int
    x_mm: float
    y_mm: float
    z_mm: float
    zone: str

    @property
    def xyz(self):
        return self.x_mm, self.y_mm, self.z_mm


@dataclass(frozen=True, slots=True)
class Member:
    id: int
    ni: int
    nj: int
    group: str
    section_b_mm: float
    section_h_mm: float
    section_t_mm: float
    material: str
    zone: str

    @property
    def tube(self):
        return self.section_b_mm, self.section_h_mm, self.section_t_mm


@dataclass(frozen=True, slots=True)
class Plate:
    id: int
    corner_node_ids: tuple[int, int, int, int]
    bearing_node_ids: tuple[int, int, int, int]
    thickness_mm: float
    material: str
    zone: str


@dataclass(frozen=True, slots=True)
class Support:
    node_id: int
    x_mm: float
    y_mm: float
    z_mm: float
    side: str
    restraints: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StructureSkeleton:
    nodes: tuple[Node, ...]
    members: tuple[Member, ...]
    plates: tuple[Plate, ...]
    supports: tuple[Support, ...]
    counterweight: Json
    bridge_section_envelope: Json
    layout: Json
    design: Json
    contract_sha256: str
    schema_version: str = "2B.2"
    axes: str = AXES
    engineering_release: bool = False

    @staticmethod
    def json_schema() -> Json:
        return strict_loads(canonical(SKELETON_SCHEMA))

    def node(self, i: int) -> Node:
        if not 1 <= i <= len(self.nodes) or self.nodes[i-1].id != i:
            raise ValueError(f"unbound node {i}")
        return self.nodes[i-1]

    def length(self, m: Member) -> float:
        return math.dist(self.node(m.ni).xyz, self.node(m.nj).xyz)

    def _body(self) -> Json:
        return {**{k: getattr(self, k) for k in ("schema_version", "axes", "engineering_release",
                "contract_sha256", "bridge_section_envelope", "design", "layout", "counterweight")},
                **{k: [asdict(x) for x in getattr(self, k)] for k in ("nodes", "members", "plates", "supports")}}

    @property
    def skeleton_sha256(self) -> str:
        return digest(self._body())

    def to_dict(self) -> Json:
        validate_skeleton_geometry(self)
        body = self._body()
        result = strict_loads(canonical({**body, "skeleton_sha256": digest(body)}))
        _VALIDATE.validate(result)
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n"

    @classmethod
    def from_dict(cls, data: Json) -> StructureSkeleton:
        obj = strict_loads(canonical(data))
        _VALIDATE.validate(obj)
        if obj.pop("skeleton_sha256") != digest(obj):
            raise ValueError("skeleton digest mismatch")
        obj["nodes"] = tuple(Node(**n) for n in obj["nodes"])
        obj["members"] = tuple(Member(**m) for m in obj["members"])
        obj["plates"] = tuple(Plate(**{**p, "corner_node_ids": tuple(p["corner_node_ids"]),
                                       "bearing_node_ids": tuple(p["bearing_node_ids"])})
                              for p in obj["plates"])
        obj["supports"] = tuple(Support(**{**s, "restraints": tuple(s["restraints"])})
                                for s in obj["supports"])
        skeleton = cls(**obj)
        validate_skeleton_geometry(skeleton)
        return skeleton

    @classmethod
    def from_json(cls, text: str) -> StructureSkeleton:
        return cls.from_dict(strict_loads(text))


def design_spec(contract: DesignContract, proposal: Candidate | Mapping | None = None) -> Json:
    """Expand sparse engineering inputs. No scaling of the prescribed dimensions."""
    data = contract.to_dict()
    locks = data["hard_locks"]
    opt = proposal.to_dict() if isinstance(proposal, Candidate) else dict(proposal or {})
    if set(opt) == set(Candidate.__dataclass_fields__):
        # A Step 2A screen supplies geometry only. Its old masses and conclusions
        # have no authority over a new mesh or a new critic verdict.
        if opt["engineering_release"] is not False or opt["gauge_mm"] != locks["rail_gauge_mm"]:
            raise ValueError("incompatible 2A screen")
        opt = {k: opt[k] for k in ("material", "chord_mm", "topology", "angle_deg", "wheels")}
    if "wheels" in opt:
        if "wheel_count" in opt and opt["wheels"] != opt["wheel_count"]:
            raise ValueError("inconsistent wheel count")
        opt["wheel_count"] = opt.pop("wheels")
    grade = opt.pop("material", None) or locks["material"] or "Q355B"
    common = opt.pop("chord_mm", None) or locks["chord_mm"]
    tubes = {**DEFAULT_SECTIONS}
    if common:
        tubes.update(upper_chord=common, lower_chord=common)
    tubes.update(opt.pop("sections", {}))
    for g in GROUPS:
        for key in (g, g+"_mm"):
            if key in opt:
                tubes[g] = opt.pop(key)
    mats = dict.fromkeys((*GROUPS, "plate"), grade)
    if not locks["material"] and grade != "Q355B":
        mats.update(portal_frame="Q355B", plate="Q355B")
    mats.update(opt.pop("materials", {}))
    spec = strict_loads(canonical(dict(
        sections=tubes, materials=mats, wheel_count=locks["wheel_count"],
        topology=locks["topology"], angle_deg=locks["angle_deg"] or data["section"]["recommended_angle_deg"],
        depth_mm=1600., plate_mm=5. if mats["plate"] != "Q355B" else 4.,
        counterweight={"mass_kg": 0., "x_mm": 0.}, dual_drive=False,
        engineering_release=False) | opt))
    _SPEC.validate(spec)
    for b, h, t in spec["sections"].values():
        if min(b, h) <= 2*t:
            raise ValueError("invalid hollow section")
    return spec


def _tier(s: Json, spec: Json):
    if (s["applicability_tier"] == TIER_1 and spec["angle_deg"] == s["nominal_angle_deg"]
            and spec["topology"] == "standard"):
        return TIER_1
    return TIER_2


def _stations(s: Json, spec: Json, min_arm: float):
    gauge, angle = s["rail_gauge_mm"], spec["angle_deg"]
    if not s["angle_range_deg"][0] <= angle <= s["angle_range_deg"][1]:
        raise ValueError("angle outside the confirmed envelope")
    mother = _tier(s,spec) == TIER_1
    arms = [max(min_arm, s[side+"_arm_mm"]) for side in ("left", "right")]
    if mother:
        source = BridgeSectionEnvelope(**{k: v for k, v in s.items()
                                         if k not in {"cad_verified", "engineering_release"}})
        n1, n2, delta = mother_layout(source)
        arms = [max(*arms, SHOULDER_MM+(6375+1220*(n2-5)+delta)*45/53)]*2
        counts = [n2, n2]
    else:
        n1 = max(2, round(gauge/1050))
        counts = [max(1, round((arm-SHOULDER_MM)/math.cos(math.radians(angle))/1220)) for arm in arms]
    if min(arms) <= SHOULDER_MM or (n1 < 3 and spec["topology"] == "FRXFR"):
        raise ValueError("insufficient room for prescribed shape")
    half = gauge/2
    def arm_points(side):
        a, n = arms[side], counts[side]
        sign = (-1, 1)[side]
        return [sign*(half+SHOULDER_MM/2)] + [sign*(half+SHOULDER_MM+(a-SHOULDER_MM)*i/n) for i in range(n+1)]
    central = [-half+gauge*i/n1 for i in range(n1+1)]
    return list(reversed(arm_points(0)))+central+arm_points(1), n1, counts, arms


def _clearance(s, spec, left, right):
    """Conservative static crossing screen, separate from the rail interface.

    The top face of an inclined RHS is offset in its normal direction. The
    signed distance is affine on each bridge edge, so vertices suffice here.
    """
    half = s["rail_gauge_mm"]/2
    top = -s["walkway_to_soffit_mm"]+UPPER
    radius = spec["sections"]["upper_chord"][1]/2
    a = math.radians(spec["angle_deg"])
    vertices = [v for c in s["contours"]+s["obstacles"] for v in c["vertices"]]
    slot = min(min(py-top, (py-top)*math.cos(a)-(abs(px)-half-SHOULDER_MM)*math.sin(a))
               for px, py in vertices)-radius
    tower = min(min(px for px,_ in vertices)-left,right-max(px for px,_ in vertices))
    return min(slot, tower-spec["sections"]["tower"][1]/2)


def tube_for(design,group,zone):
    if zone in DETAILS:
        expected,tube = DETAILS[zone]
        if group!=expected:
            raise ValueError("detail has wrong group")
        return tube
    return tuple(design["sections"][group])


def _half_track(spec):
    # Width is an OUTSIDE dimension. Use the same post centre at the four
    # wheel bearings, chord panel points and transverse floor beams.
    return (WIDTH-max(150., *(spec["sections"][g][0] for g in GROUPS)))/2


def member_z_range(sk, m):
    """Exact projection of a straight BEAM188 HREC swept in its local axes."""
    a,b = sk.node(m.ni),sk.node(m.nj)
    half = m.section_b_mm/2*math.hypot(b.x_mm-a.x_mm,b.y_mm-a.y_mm)/sk.length(m)
    return min(a.z_mm,b.z_mm)-half,max(a.z_mm,b.z_mm)+half


def bearing_chain(sk,i,j):
    """Actual welded rib segments beneath a transverse plate edge."""
    a,b = sk.node(i),sk.node(j)
    if a.x_mm==b.x_mm and a.y_mm==b.y_mm:
        inside = [n.id for n in sk.nodes if n.zone=="knee_foot" and n.xyz[:2]==a.xyz[:2]
                  and a.z_mm<n.z_mm<b.z_mm]
        if inside:
            return [i,*sorted(inside,key=lambda v:sk.node(v).z_mm),j]
    return [i,j]


def _p16_t(spec):
    return 4. if spec["materials"]["plate"].startswith("Q") else 5.


def build_skeleton(contract: DesignContract, candidate_spec: Candidate | Mapping | None = None) -> StructureSkeleton:
    data = contract.to_dict()
    s = data["section"]
    spec = design_spec(contract, candidate_spec)
    xs, n1, counts, arms = _stations(s, spec, data["hard_locks"]["minimum_arm_mm"])
    a = math.radians(spec["angle_deg"])
    half = s["rail_gauge_mm"]/2
    deck_y = -s["walkway_to_soffit_mm"]
    sections = spec["sections"]
    wall = _half_track(spec)
    tower_b, tower_h, _ = sections["tower"]
    tz = (WIDTH-tower_b)/2
    floor_drop = sections["transverse_tie"][1]/2+spec["plate_mm"]
    if not (CLEAR_HALF+sections["portal_frame"][0]/2 < wall-165 and wall < tz):
        raise ValueError("static interference")
    nodes, members, plates, supports = [], [], [], []
    by_pos = {}

    def point(x, y, z, zone):
        pos = tuple(round(float(v), 7) for v in (x, y, z))
        if pos not in by_pos:
            i = len(nodes)+1
            nodes.append(Node(i, *pos, zone))
            by_pos[pos] = i
        return by_pos[pos]

    def pair(x, level, zone, radius=wall):
        return tuple(point(x, level, z, zone) for z in (-radius,radius))

    def beam(i, j, group, zone):
        tube = tube_for(spec,group,zone)
        members.append(Member(len(members)+1, i, j, group, *tube, spec["materials"][group], zone))

    def join(l,r,group,zone):
        for i,j in zip(l,r,strict=True):
            beam(i,j,group,zone)

    def corners(l,r):
        return l[0],l[1],r[1],r[0]

    def plate(l,r,bl,br,zone):
        t = _p16_t(spec) if zone in P16 else spec["plate_mm"]
        plates.append(Plate(len(plates)+1,corners(l,r),corners(bl,br),t,spec["materials"]["plate"],zone))

    def y(x):
        return deck_y+max(0.,abs(x)-half-SHOULDER_MM)*math.tan(a)

    def rib(x, *, stiff=False):
        # The shell reference surface is distinct from the supporting frame.
        # Store both for an explicit offset coupling, including the roof overhang.
        floor = pair(x,y(x)-floor_drop,"rib")
        if stiff:
            feet = pair(x,y(x)-floor_drop,"knee_foot",KNEE_Z)
            beam(floor[0],feet[0],"transverse_tie","floor")
            beam(*feet,"transverse_tie","floor")
            beam(feet[1],floor[1],"transverse_tie","floor")
        else:
            beam(*floor,"transverse_tie","floor")
        return floor, pair(x,y(x),"walkway_surface")

    cols = []
    bracing = spec.get("sway_bracing")
    for k,x in enumerate(xs):
        zone = "mid" if abs(x)<=half else ("left" if x<0 else "right")
        portal = abs(abs(x)-half)<.001
        low = pair(x,y(x)+LOWER,zone)
        top = pair(x,y(x)+UPPER,zone)
        stiff = bracing=="combined" and half-.001<=abs(x)<=half+SHOULDER_MM+.001
        floor,surface = rib(x,stiff=stiff)
        if stiff:
            # A pair of triangular stiffeners at the two shoulder corners.
            # Each knee ends at a true split in the transverse floor beam.
            feet = pair(x,y(x)-floor_drop,"knee_foot",KNEE_Z)
            join(feet,low,"portal_frame","portal_foot")
            join(feet,top,"portal_frame","portal_foot")
        waist = [pair(x,y(x)+v,"waist") for v in WAISTS]
        rows = [low,floor,*waist,top]
        if k not in (0,len(xs)-1):
            for l,r in zip(rows,rows[1:]):
                join(l,r,"portal_frame" if portal else "vertical_web","portal_post" if portal else zone)
        beam(*low,"transverse_tie","bottom")
        if bracing in ("cross_frames","combined") or portal:
            beam(floor[k%2],low[1-k%2],"transverse_tie","below_deck")
        # Handrails are inset towards the occupant. Short cleats avoid running
        # a waist rail through the centre of a diagonal web.
        rails = []
        for row,v in zip(waist,WAISTS,strict=True):
            offset = (max(sections[g][0] for g in WEB_GROUPS)+sections["guardrail"][0])/2
            line = pair(x,y(x)+v,"guard",wall-offset)
            join(row,line,"guardrail","cleat")
            rails.append(line)
        cols.append(dict(low=low,top=top,waist=waist,floor=floor,surface=surface,rails=rails,rows=rows))

    for k,(x,u) in enumerate(zip(xs,xs[1:])):
        mid = (x+u)/2
        inside = abs(mid)<half
        zone = "mid" if inside else ("left" if mid<0 else "right")
        l,r = cols[k],cols[k+1]
        outer,inner = (l,r) if mid<0 else (r,l)
        for key,group in (("top","upper_chord"),("low","lower_chord")):
            join(l[key],r[key],group,zone)
        for row in (0,1):
            join(l["rails"][row],r["rails"][row],"guardrail",zone)
        n = 2*math.ceil(math.hypot(x-u,y(x)-y(u))/1260)
        prev,face = l["floor"],l["surface"]
        for i in range(1,n+1):
            v = x+(u-x)*i/n
            pp,ff = (r["floor"],r["surface"]) if i==n else rib(v)
            join(prev,pp,"transverse_tie","stringer")
            plate(face,ff,prev,pp,zone)
            prev,face = pp,ff
        if bracing in ("cross_frames","combined"):
            # Shear webs close both faces of the 450 mm deep bottom box.
            for start,end in ((l,r),(r,l)):
                join(start["low"],end["floor"],"transverse_tie","floor_shear")
        # A continuous bottom system; real X bracing on the two shoulder bays.
        if abs(abs(mid)-half)<SHOULDER_MM/2 and not inside:
            cr = point(mid,(y(x)+y(u))/2+LOWER,0.,"plan_x")
            for v in (*l["low"],*r["low"]):
                beam(v,cr,"transverse_tie","plan_x")
        else:
            beam(inner["low"][k%2],outer["low"][1-k%2],"transverse_tie","plan")
        for j in range(2):
            tag = spec["topology"] if inside else "standard"
            if tag=="K_BRACE":
                for row in ("top","low"):
                    beam(outer["waist"][0][j],inner[row][j],"k_brace",zone)
            elif tag in ("X_BRACE","FRXFR"):
                if tag=="FRXFR" and (abs(x+half)<.001 or abs(u-half)<.001):
                    continue
                cross = point(mid,deck_y+(LOWER+UPPER)/2,(-wall,wall)[j],"x_joint")
                for end in (l["top"],l["low"],r["top"],r["low"]):
                    beam(end[j],cross,"x_brace",zone)
            else:
                beam(inner["top"][j],outer["low"][j],"diag_web",zone)

    highest = max(p[1] for c in s["contours"]+s["obstacles"] for p in c["vertices"])
    roof = max(highest+250., max(y(xs[0]),y(xs[-1]))+2050.)
    roof_frame = roof-tower_h/2-_p16_t(spec)
    headroom = math.inf
    for idx,sign,name in ((0,-1,"left"),(-1,1,"right")):
        side = name[0].upper()
        pin_k = min(range(len(xs)),key=lambda i:abs(xs[i]-sign*half))
        pin_x = xs[pin_k]
        pin_y = s[name+"_rail_elevation_mm"]
        pins = pair(pin_x,pin_y,"rail_"+side)
        hy = pin_y-LINTEL_DROP
        lintel = pair(pin_x,hy,"portal")
        shoulder = pair(pin_x,hy,"portal",wall-165.)
        knee = pair(pin_x,hy-310.,"portal")
        headroom = min(headroom,hy-sections["portal_frame"][1]/2-deck_y)
        beam(*shoulder,"portal_frame","portal_header")
        join(lintel,shoulder,"portal_frame","portal_header")
        join(shoulder,knee,"portal_frame","portal_haunch")
        seat = pair(pin_x,hy-150.,"portal")
        join(lintel,seat,"portal_frame","portal_post")
        join(seat,knee,"portal_frame","portal_post")
        join(knee,cols[pin_k]["top"],"portal_frame","portal_post")
        join(pins,lintel,"portal_frame","rail_lug")
        for key in pins:
            supports.append(Support(key,*nodes[key-1].xyz,side,
                                    ("UX","UY","UZ") if sign<0 else ("UY","UZ")))
        if bracing in ("portal_knees","combined"):
            for dx in (-1,1):
                join(seat,cols[pin_k+dx]["top"],"portal_frame","portal_longitudinal")
            # Triangulate the short level shoulder on the outside of each rail
            # in X only. No head truss over the span or across a bridge pipe.
            # The diagonal stays land on the side posts, clear of the centre.
            if bracing=="portal_knees":
                join(shoulder,cols[pin_k]["floor"],"portal_frame","portal_knee")
            prev = pair(pin_x,deck_y+CAP_HEIGHT,"portal",wall-165.)
            join(shoulder,prev,"portal_frame","portal_cheek")
            prior = cols[pin_k]
            for i in (pin_k+sign,pin_k+2*sign):
                level = deck_y+CAP_HEIGHT
                cap = pair(xs[i],level,"portal",wall-165.)
                beam(*cap,"portal_frame","portal_cap")
                join(prev,cap,"portal_frame","portal_cap")
                for j in (0,1):
                    beam(prev[j],cap[1-j],"portal_frame","portal_cap")
                join(cap,cols[i]["top"],"portal_frame","portal_cheek")
                join(cap,cols[i]["floor"],"portal_frame","portal_cheek")
                join(prev,cols[i]["top"],"portal_frame","portal_cheek")
                join(cap,prior["top"],"portal_frame","portal_cheek")
                prev,prior = cap,cols[i]
            headroom = min(headroom,CAP_HEIGHT-DETAILS["portal_cap"][1][1]/2)

        # The two column pairs use true outside dimensions including the tube.
        # At the inner face only the bottom and roof cross the pedestrian path.
        x = xs[idx]
        outer_x = x+sign*(TOWER_X-tower_h)
        zone = "tower_"+name
        tip_col = cols[idx]
        base_levels = [nodes[row[0]-1].y_mm for row in tip_col["rows"]]
        levels = [base_levels[0],base_levels[1],base_levels[-1]]
        n = max(1,math.ceil((roof_frame-levels[-1])/1050.))
        levels.extend(np.linspace(levels[-1],roof_frame,n+1)[1:])
        rings = []
        for i,level in enumerate(levels):
            near = pair(x,level,zone,tz)
            far = pair(outer_x,level,zone,tz)
            is_top = i==len(levels)-1
            tag = "p16_frame_"+name if is_top else zone
            # Orient roof edges in increasing x / z for shell mesh mapping.
            first,last = (near,far) if sign>0 else (far,near)
            join(first,last,"tower",tag)
            beam(*far,"tower",tag)
            if is_top or level-y(x)>1850:
                beam(*near,"tower",tag)
            if i<3:
                join(tip_col["rows"][(0,1,4)[i]],near,"tower",zone)
            if rings:
                pin,pout = rings[-1]
                if i==2:
                    for anchor,v in zip(tip_col["waist"],base_levels[2:4],strict=True):
                        p = pair(x,v,zone,tz)
                        join(pin,p,"tower","tower_post_"+name)
                        join(anchor,p,"tower",zone)
                        pin = p
                join(pin,near,"tower","tower_post_"+name)
                join(pout,far,"tower","tower_post_"+name)
                # Two side braces and an outboard transverse brace. Keep
                # the inboard opening clear, including at the ramp landing.
                join(pout,near,"tower","tower_diag_"+name)
                beam(pout[i%2],far[1-i%2],"tower","tower_diag_"+name)
                if levels[i-1]-y(x)>1850:
                    beam(rings[-1][0][1-i%2],near[i%2],"tower","tower_diag_"+name)
                if spec.get("tower_backstay"):
                    join(rings[-1][0],far,"tower","tower_diag_"+name)
            rings.append((near,far))
        x0,x1 = sorted((x,outer_x))
        pl = pair(x0-tower_h/2,roof,"p16_"+name,WIDTH/2)
        pr = pair(x1+tower_h/2,roof,"p16_"+name,WIDTH/2)
        plate(pl,pr,first,last,"p16_"+name)
        prior = rings[-1]
        for level in (roof+TOP_GUARD/2,roof+TOP_GUARD-sections["guardrail"][1]/2):
            line = [pair(v,level,"p16_guard_"+name,tz) for v in (x,outer_x)]
            for lower,upper in zip(prior,line,strict=True):
                join(lower,upper,"guardrail","p16_guard_"+name)
                beam(*upper,"guardrail","p16_guard_"+name)
            join(*line,"guardrail","p16_guard_"+name)
            prior = line
    layout = dict(n1=n1,n2_left=counts[0],n2_right=counts[1],left_arm_mm=arms[0],right_arm_mm=arms[1],
                  width_mm=WIDTH,walkway_y_mm=deck_y,walkway_width_mm=wall*2,
                  lower_y_mm=deck_y+LOWER,upper_y_mm=deck_y+UPPER,waist_y_mm=[deck_y+v for v in WAISTS],
                  clearance_mm=_clearance(s,spec,xs[0],xs[-1]),portal_headroom_mm=headroom,
                  tower_top_mm=roof,p16_size_mm=[TOWER_X,WIDTH],tower_guard_height_mm=TOP_GUARD,
                  truss_guard_height_mm=UPPER+sections["upper_chord"][1]/2,
                  shoulder_mm=SHOULDER_MM,tier=_tier(s,spec),left_tip=list(cols[0]["floor"]),
                  right_tip=list(cols[-1]["floor"]),mid_nodes=[by_pos[(0.,deck_y-floor_drop,z)] for z in (-wall,wall)])
    result = StructureSkeleton(tuple(nodes),tuple(members),tuple(plates),tuple(supports),
                               dict(spec["counterweight"]),s,layout,spec,contract.sha256)
    validate_skeleton_geometry(result)
    return result


def validate_skeleton_geometry(sk: StructureSkeleton) -> Json:
    """Exact kinematic check for welded 3-D frames with positive EA, EI and GJ.

    A zero-energy displacement restricts to a rigid twist on each member.
    At a welded common node all six components agree. A connected frame thus
    has only six possible free twists. Test all six against the actual supports,
    independently of shell bracing. This theorem does not apply to pin releases.
    """
    def check(ok, why):
        if not ok:
            raise ValueError(why)
    check(sk.engineering_release is False and sk.axes == AXES and sk.schema_version == "2B.2",
          "exchange contract changed")
    _SPEC.validate(sk.design)
    envelope, layout = sk.bridge_section_envelope, sk.layout
    check(layout["tier"] == _tier(envelope,sk.design) and layout["width_mm"] == WIDTH
          and layout["walkway_y_mm"] == -envelope["walkway_to_soffit_mm"]
          and layout["shoulder_mm"] == SHOULDER_MM, "inconsistent bridge datums")
    low, high = envelope["angle_range_deg"]
    check(low <= sk.design["angle_deg"] <= high, "angle outside the confirmed envelope")
    check(math.isfinite(sk.counterweight["mass_kg"]) and math.isfinite(sk.design["plate_mm"]),
          "non-finite dimensions")
    check(sk.design["engineering_release"] is False and sk.bridge_section_envelope["engineering_release"] is False,
          "research use only")
    check(sk.counterweight == sk.design["counterweight"] and sk.counterweight["mass_kg"] >= 0
          and abs(sk.counterweight["x_mm"]) <= sk.bridge_section_envelope["rail_gauge_mm"]/2,
          "counterweight must lie between the rails")
    pos = set()
    adj = defaultdict(set)
    for i, p in enumerate(sk.nodes, 1):
        check(i == p.id and all(math.isfinite(v) for v in p.xyz), "invalid coordinates or node ID")
        key = tuple(round(v, 5) for v in p.xyz)
        check(key not in pos, "coincident independent nodes")
        pos.add(key)
    for i, m in enumerate(sk.members, 1):
        b, h, t = m.tube
        check(i == m.id and m.group in GROUPS and m.material in GRADES, "member identity")
        check(all(math.isfinite(v) for v in m.tube) and 0 < 2*t < min(b, h), "invalid hollow section")
        check(tube_for(sk.design,m.group,m.zone) == m.tube and sk.design["materials"][m.group] == m.material,
              "section or grade differs from design")
        check(m.ni != m.nj and sk.length(m) > .01, "zero length member")
        check(max(map(abs,member_z_range(sk,m)))<=WIDTH/2+1.e-6,"solid exceeds vehicle width")
        check(m.nj not in adj[m.ni], "duplicate member")
        adj[m.ni].add(m.nj)
        adj[m.nj].add(m.ni)
    check(len(sk.supports) == len({p.node_id for p in sk.supports}) == 4, "missing supports")
    skin = {j for p in sk.plates for j in p.corner_node_ids}
    check(not skin.intersection(adj) and set(adj)|skin == set(range(1,len(sk.nodes)+1)),"isolated node")
    seen, stack = set(), [sk.supports[0].node_id]
    while stack:
        v = stack.pop()
        if v not in seen:
            seen.add(v)
            stack.extend(adj[v]-seen)
    check(len(seen) == len(adj), "disconnected frame")
    span = sk.bridge_section_envelope["rail_gauge_mm"]
    rows, bearings = [], set()
    for p in sk.supports:
        x, y, z = sk.node(p.node_id).xyz
        check((x, y, z) == (p.x_mm, p.y_mm, p.z_mm) and p.side in ("L", "R"), "orphan bearing")
        name = "left" if p.side == "L" else "right"
        check(abs(x-(-1 if name == "left" else 1)*span/2) < 1e-5 and
              abs(y-sk.bridge_section_envelope[name+"_rail_elevation_mm"]) < 1e-5
              and abs(z) == _half_track(sk.design) and "UY" in p.restraints, "invalid rail datum")
        bearings.add((x, z))
        x, y, z = x/span, y/span, z/span
        motions = {"UX": (1, 0, 0, 0, z, -y), "UY": (0, 1, 0, -z, 0, x), "UZ": (0, 0, 1, y, -x, 0)}
        check(set(p.restraints) <= motions.keys() and len(set(p.restraints)) == len(p.restraints),
              "invalid bearing restraint")
        rows.extend(motions[k] for k in p.restraints)
    check(len(bearings) == 4 and np.linalg.matrix_rank(rows) == 6, "unrestrained rigid motion")
    check(all(len(adj[n]) >= 2 or n in {p.node_id for p in sk.supports} for n in adj),
          "unsupported dangling member")
    degree = 6*(len(sk.members)-len(adj))+len(rows)
    check(degree > 0 and sk.plates, "insufficient frame redundancy")
    last = None
    deck_edges = set()
    ramp = math.tan(math.radians(sk.design["angle_deg"]))
    wall = _half_track(sk.design)
    sections = sk.design["sections"]
    deck,roof = layout["walkway_y_mm"],layout["tower_top_mm"]
    th = sections["tower"][1]
    tz = (WIDTH-sections["tower"][0])/2
    head = min(p.y_mm for p in sk.supports)-LINTEL_DROP-sections["portal_frame"][1]/2-deck
    if sk.design.get("sway_bracing") in ("combined","portal_knees"):
        head = min(head,CAP_HEIGHT-DETAILS["portal_cap"][1][1]/2)
    check(layout["lower_y_mm"]==deck+LOWER and layout["upper_y_mm"]==deck+UPPER
          and layout["waist_y_mm"]==[deck+v for v in WAISTS] and layout["walkway_width_mm"]==2*wall
          and layout["portal_headroom_mm"]==head and head>=1800. and layout["p16_size_mm"]==[TOWER_X,WIDTH]
          and layout["truss_guard_height_mm"]==UPPER+sections["upper_chord"][1]/2
          and layout["tower_guard_height_mm"]==TOP_GUARD,"inconsistent U truss or portal")
    check([p.zone for p in sk.plates if p.zone in P16]==list(P16),"missing P16 pair")
    for i,p in enumerate(sk.plates,1):
        face, support = p.corner_node_ids, p.bearing_node_ids
        a,b,c,d = support
        platform = p.zone in P16
        check(p.id==i and len(set(face+support))==8 and p.thickness_mm>0 and
              p.thickness_mm==(_p16_t(sk.design) if platform else sk.design["plate_mm"])
              and p.material==sk.design["materials"]["plate"],"invalid plate")
        for j,k in ((a,b),(b,c),(d,c),(a,d)):
            line = bearing_chain(sk,j,k)
            check(all(u in adj[v] for u,v in zip(line,line[1:])), "unsupported plate edge")
        pa,pb,pc,pd = (sk.node(v) for v in face)
        width = WIDTH/2 if platform else wall
        check(pa.xyz[:2]==pb.xyz[:2] and pd.xyz[:2]==pc.xyz[:2] and pa.x_mm<pd.x_mm and
              pa.z_mm==pd.z_mm==-width and pb.z_mm==pc.z_mm==width,"warped/inverted deck")
        for n,(j,k) in enumerate(zip(face,support,strict=True)):
            pt,bearing = sk.node(j),sk.node(k)
            dx = (th/2 if n<2 else -th/2) if platform else 0.
            dz = (tz if platform else wall)*(-1 if n in (0,3) else 1)
            drop = (th if platform else sections["transverse_tie"][1])/2+p.thickness_mm
            check(math.dist((pt.x_mm+dx,pt.y_mm-drop,dz),bearing.xyz)<1e-5,"plate bearing mismatch")
        if platform:
            name = p.zone.split("_")[1]
            check(pa.y_mm==pd.y_mm==round(roof,7) and abs(pd.x_mm-pa.x_mm-TOWER_X)<1.e-5
                  and ((pa.x_mm>0)==(name=="right")),"invalid P16 plate envelope")
            check({(m.ni,m.nj) for m in sk.members if m.zone=="p16_frame_"+name}==
                  {(a,b),(b,c),(d,c),(a,d)},"roof frame is not closed")
            columns = [m for m in sk.members if m.zone=="tower_post_"+name]
            check({m.nj for m in columns if m.nj in support}==set(support) and
                  all(sk.node(m.ni).xyz[::2]==sk.node(m.nj).xyz[::2] for m in columns) and
                  len({sk.node(m.nj).xyz[::2] for m in columns})==4,"P16 four-column support")
            check(sum(m.zone=="p16_guard_"+name for m in sk.members)==16,"incomplete P16 guard")
            continue
        check(p.zone in ("left","mid","right"),"unknown deck zone")
        for node in (pa,pd):
            rise = max(0.,abs(node.x_mm)-span/2-SHOULDER_MM)*ramp
            check(abs(node.y_mm-deck-rise)<1.e-5,"deck slope mismatch")
        deck_edges.update(((a,b),(d,c)))
        check((a,b)==(last or tuple(layout["left_tip"])),"noncontinuous deck")
        last = (d,c)
    check(last == tuple(sk.layout["right_tip"]), "incomplete deck")
    mid = tuple(layout["mid_nodes"])
    check(mid in deck_edges and all(abs(sk.node(i).x_mm) < 1.e-5 for i in mid), "invalid midspan load point")
    left, right = (sk.node(layout[name+"_tip"][0]).x_mm for name in ("left","right"))
    check(abs(-left-span/2-layout["left_arm_mm"]) < 1.e-5 and
          abs(right-span/2-layout["right_arm_mm"]) < 1.e-5, "arm length mismatch")
    check(abs(_clearance(envelope,sk.design,left,right)-layout["clearance_mm"]) < 1.e-5,
          "clearance mismatch")
    check(abs(max(p.y_mm for p in sk.nodes)+sections["guardrail"][1]/2-roof-TOP_GUARD)<1.e-5,
          "tower height mismatch")
    counts = {"mid":layout["n1"],"left":layout["n2_left"]+2,"right":layout["n2_right"]+2}
    for g,offset in (("lower_chord",LOWER),("upper_chord",UPPER)):
        chord = [m for m in sk.members if m.group==g]
        for name,count in counts.items():
            check(sum(m.zone==name for m in chord)==2*count,"panel count mismatch")
        for m in chord:
            for i in (m.ni,m.nj):
                p = sk.node(i)
                rise = max(0.,abs(p.x_mm)-span/2-SHOULDER_MM)*ramp
                check(abs(p.y_mm-deck-rise-offset)<1.e-5 and abs(p.z_mm)==wall,"truss depth mismatch")
    for m in sk.members:
        if m.group=="guardrail" and not m.zone.startswith("p16_guard_"):
            for v in (m.ni,m.nj):
                p = sk.node(v)
                h = p.y_mm-deck-max(0.,abs(p.x_mm)-span/2-SHOULDER_MM)*ramp
                check(min(abs(h-w) for w in WAISTS)<1.e-5,"waist outside truss")
        if m.group=="portal_frame":
            p,q = sk.node(m.ni),sk.node(m.nj)
            r = m.section_b_mm/2
            if min(p.z_mm,q.z_mm)-r<CLEAR_HALF and max(p.z_mm,q.z_mm)+r>-CLEAR_HALF:
                check(min(p.y_mm,q.y_mm)-m.section_h_mm/2-deck>=1800.,"portal obstructs walkway")
    for g, expected in (("k_brace",4*layout["n1"] if sk.design["topology"]=="K_BRACE" else 0),
                        ("x_brace",8*{"X_BRACE":layout["n1"],"FRXFR":layout["n1"]-2}.get(sk.design["topology"],0))):
        check(sum(m.group==g for m in sk.members)==expected, "brace pattern mismatch")
    check(sk.layout["clearance_mm"]+1e-6 >= sk.bridge_section_envelope["min_clearance_mm"], "static interference")
    return dict(connected=True, rigid_body_rank=6, welded_frame_redundancy=degree,
                nodes=len(sk.nodes), members=len(sk.members), plates=len(sk.plates), engineering_release=False)
