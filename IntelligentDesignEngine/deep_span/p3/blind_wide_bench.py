"""Boundary data only. Freeze before any planning or search."""
from dataclasses import dataclass, replace
from .. import CANONICAL_P1_CASES, DeepSpanSpec
from ..graph_builder import _arms, _panels, box_section
from ..ansys_compiler import seal, put, read, require, prior
from .semantic_contract import ROOT, Contract, Session, intake, obj


@dataclass(frozen=True)
class Brief:
    bridge: object
    base: DeepSpanSpec
    owner: Contract
    obstacle: float = 0.

    def text(self):
        s = self.owner
        yes = lambda b:"yes" if b else "no"
        return (f"Size a single deck fixed bridge inspection vehicle. Bridge width {s.span_mm/1000:g} m, "
                f"outer rail gauge {s.gauge_mm/1000:g} m, maximum {s.max_rails} rails, "
                f"work wind {s.wind_pa:g} Pa, obstacle {self.obstacle:g} mm, crossfall {s.slope_pct:g}%, "
                f"rated live load {s.payload_kn:g} kN, wheel limit {s.wheel_kn:g} kN, "
                f"clearance at least {s.clearance_mm:g} mm. Aluminum permitted {yes(s.aluminum)}, "
                f"hybrid topology permitted {yes(s.hybrid)}, RHS only {yes(s.rhs_only)}, "
                f"Q355B only {yes(s.q355_only)}. Mass cap {s.mass_kg:g} kg, cost cap {s.cost_rmb:g} RMB "
                f"(zero means uncapped). Owner preference {s.preference}.")

    def record(self):
        b = self.bridge
        return obj(owner=self.owner.public(),brief=self.text(),section=b.source_sha256,
                   spec=self.base.to_dict(),bottom=b.bottom_segments_mm,soffit=b.walkway_to_soffit_mm,
                   obstacle=self.obstacle)


def make(width,bottom,height,gauge,walk,*,offset=0.,obstacle=0.,wind=125.,payload=15.,
         wheel=33.,maximum=3,rise=1950.,**locks):
    b = box_section(deck_total_width_mm=width,bottom_width_mm=bottom,girder_height_mm=height,
        rail_gauge_mm=gauge,walkway_to_soffit_mm=walk,obstacle_height_mm=obstacle,
        center_offset_mm=offset,web_top_width_mm=(bottom+width)/2)
    owner = Contract(width,gauge,wind,payload,wheel,2.,maximum,**locks)
    # Even panel counts put the centre rail on a node.
    arm = max(5,round((width-gauge)/4100))
    spec = DeepSpanSpec(rail_positions_mm=(-gauge/2,gauge/2),wheel_count=12,dual_drive=True,
                        segment_topology=_panels(max(4,2*round(gauge/4500)),arm,arm),
                        arm_profiles=_arms(rise,rise+min(200.,offset/3)),work_wind_pa=wind,
                        park_wind_pa=max(562.5,wind*2.6),rated_payload_kn=payload,
                        wheel_limit_kn=wheel,horizontal_bracing="bottom_x")
    return Brief(b,spec,owner,obstacle)


def original(b,s):
    return Brief(b,s,Contract(b.deck_total_width_mm,b.rail_gauge_mm,s.work_wind_pa,
                             s.rated_payload_kn,s.wheel_limit_kn,s.crossfall_pct,4))


TRAIN = {k:original(*v) for k,v in CANONICAL_P1_CASES.items()}
BLIND = {
    "H_WIDE_28":make(28000,11000,3650,8200,2700,offset=550,obstacle=1800,wind=310,wheel=30,rise=2200),
    "H_WIDE_38":make(38000,15000,4400,10800,3000,payload=22,wheel=34,rise=2150),
    "H_WIDE_46":make(46000,34000,4750,31000,2700,wheel=32,rise=2300)}
WALL = {
    "L3_NARROW_27":make(17400,7800,3200,2700,2250,wind=310,wheel=27,maximum=2,
                        mass_kg=6200,q355_only=True,aluminum=False,rise=1850),
    "L3_EXTREME_38M_2RAIL":make(38000,20500,4400,6400,3000,payload=22,wheel=22,maximum=2,
                        hybrid=False,rhs_only=True,q355_only=True,aluminum=False),
    "L3_COASTAL_LOCK_CONFLICT":make(24000,9000,3800,5800,2350,wind=310,wheel=15,maximum=2,
                        rhs_only=True,hybrid=False,cost_rmb=75000)}
ALL = {**TRAIN,**BLIND,**WALL}


def freeze(live):
    path = ROOT/"frozen.json"
    rows = {k:v.record() for k,v in ALL.items()}
    if live and not path.exists():
        prior.storage().nt.real_directory(ROOT,create=True)
        put(path,obj(rows=rows,sha256=seal(rows)))
    require(seal(read(path))==seal(obj(rows=rows,sha256=seal(rows))),"frozen brief drift")
    return seal(rows)


def parse(name,live):
    case = ALL[name]
    return intake(Session(name,live),case.text(),case.owner,case.bridge)


def grid():
    for span in range(14,47,4):
        for ratio in (.18,.26,.34):
            width = span*1000
            yield span,ratio,make(width,.75*width,3900,round(width*(1-2*ratio)),2700)

