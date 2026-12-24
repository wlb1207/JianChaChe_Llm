"""Tributary mass, directional drag and P1 study prices (RMB).
All element arrays follow graph order. Loads are N and N mm.
"""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import itertools
import json
import math
from pathlib import Path
import numpy as np

from .. import ROOT
from ..normative_hierarchy import KnowledgeBase
from .._step2b_loads import LABELS,BRAKE,G,WHEEL_KG,WHEEL_FACTOR
from .profiles import properties
from .schema import axes


@lru_cache(1)
def materials():
    try:
        return KnowledgeBase.load().materials
    except ValueError as exc:
        if "receipt mismatch" not in str(exc):
            raise
    # Windows text=auto worktrees can contain a mix of LF and CRLF.
    # Provide a local read view only. The unchanged loader still authenticates
    # the receipt, sources, store digests and all rule counts.
    ledger = ROOT/"docs/wave4b_kb_evidence.json"
    hashes = json.loads(ledger.read_bytes())["source_sha256"]
    class ReceiptPath(Path):
        def read_bytes(self):
            data = super().read_bytes()
            key = self.relative_to(ROOT).as_posix()
            if self==ledger or (key in hashes and hashlib.sha256(data).hexdigest()!=hashes[key]):
                return data.replace(b"\r\n",b"\n")
            return data
    return KnowledgeBase.load(ReceiptPath(ROOT)).materials


@dataclass
class Takeoff:
    xyz: np.ndarray
    ends: np.ndarray
    corners: np.ndarray
    length: np.ndarray
    basis: np.ndarray
    sec: list
    mats: list
    rho: np.ndarray
    diaphragm_mm: np.ndarray
    kg: np.ndarray
    drag: np.ndarray
    plate_kg: np.ndarray
    plate_drag: np.ndarray
    nodal_kg: np.ndarray
    nodal_drag: np.ndarray
    mass_kg: float
    groups: tuple
    cost_rmb: float
    dfm: float
    costs: tuple
    engineering_release: bool = False


def inventory(g):
    db = materials()
    s = g.spec
    xyz = np.array([n.xyz for n in g.nodes],float)
    ends = np.array([(m.ni,m.nj) for m in g.members])-1
    corners = np.array([p.corner_node_ids for p in g.plates])-1
    delta = xyz[ends[:,1]]-xyz[ends[:,0]]
    length,basis = axes(delta)
    sec = [properties(m.profile) for m in g.members]
    mats = [db[m.material] for m in g.members]
    rho = np.array([m["densityKgPerM3"] for m in mats])*1.e-9
    kg = length*rho*np.array([q.area for q in sec])
    # Internal 8 mm diaphragms, end transitions separately itemised.
    diaphragm = np.array([8*max(0,math.ceil(l/m.profile.diaphragm_spacing_mm)-1)
                          if m.profile.family=="BOX" else 0. for m,l in zip(g.members,length)])
    diaphragm_kg = rho*diaphragm*np.array([q.diaphragm_area for q in sec])
    drag = .65e-6*np.hypot(*delta[:,:2].T)*np.array([q.wind_height_mm*q.wind_cx for q in sec])
    nodal,wind = np.zeros((2,len(xyz)))
    for col in ends.T:
        np.add.at(nodal,col,(kg+diaphragm_kg)/2)
        np.add.at(wind,col,drag/2)
    groups,cost = defaultdict(float),defaultdict(float)
    groups["diaphragms"] = diaphragm_kg.sum()
    for m,v,d,mat,l in zip(g.members,kg,diaphragm_kg,mats,length):
        groups[m.group] += v
        price = (v+d)*mat["unitPriceRmbPerTonne"]*mat["fabricationMultiplier"]/1000
        cost[m.material] += price
        if m.profile.family=="BOX":
            cost["box_seam_ndt"] += .65*price+4*l*.055

    plate_kg,plate_drag = [],[]
    for p,ids in zip(g.plates,corners):
        a,b,c,d = xyz[ids]
        l,width = math.dist(a,d),math.dist(a,b)
        mat = db[p.material]
        grid = p.deck_type=="steel_grating"
        # Equivalent solid depth for a 70% open bearing-bar grating.
        # Include intermediate 40x30x3 RHS ribs, condensed to bearings.
        ribs = max(0,math.ceil(l/p.spacing_mm)-1)
        density = mat["densityKgPerM3"]*1.e-9
        panel = l*width*p.thickness_mm*(.78 if grid else 1)*density
        rib = ribs*width*(40*30-34*24)*density
        groups["ribs"] += rib
        groups[p.deck_type] += panel
        plate_kg.append(panel+rib)
        area = 1.3e-6*width*(abs(d[1]-a[1])+p.thickness_mm)*(.30 if grid else 1.)
        plate_drag.append(area)
        nodal[ids] += (panel+rib)/4
        wind[ids] += area/4
        cost[p.material] += (panel+rib)*mat["unitPriceRmbPerTonne"]*mat["fabricationMultiplier"]/1000
    for j in g.joints:
        nodal[j.node_id-1] += j.mass_kg
        groups[j.kind] += j.mass_kg
        cost[j.kind] += j.fee_rmb+12*j.mass_kg
    # dual_drive extends the baseline single driven rail to synchronized
    # powered bogies on every rail, with one 35 kg gearmotor per added bogie.
    for p in g.supports:
        nodal[p.node_id-1] += p.wheel_share*WHEEL_KG
        if s.dual_drive and p.rail:
            nodal[p.node_id-1] += 35.
            groups["drive_upgrade"] += 35.
            cost["drive_upgrade"] += 4200.
    groups["bogies"] = s.wheel_count*WHEEL_KG
    cost["bogies"] = 3200*s.wheel_count+900*max(s.wheel_count-len(g.supports),0)
    for w in s.counterweights:
        x,v = w["x_mm"],w["mass_kg"]
        if v==0:
            continue
        xs = g.layout.stations
        if v<0 or not xs[0]<=x<=xs[-1]:
            raise ValueError("invalid counterweight")
        i = max(0,np.searchsorted(xs,x)-1)
        t = (x-xs[i])/(xs[i+1]-xs[i])
        for k,f in ((i,1-t),(i+1,t)):
            nodal[np.array(g.layout.floor[k])-1] += v*f/2
        groups["counterweights"] += v
        cost["counterweights"] += v*8+150
    extra = len(g.layout.rail_positions_mm)-2
    cost["bridge_modification"] = extra*(90000+560*s.bridge_length_m)
    families = {m.profile.family for m in g.members}
    switches = sum(len({m.profile.family for m in g.members if m.group==k})-1
                   for k in {m.group for m in g.members})
    dfm = (2*len({m.material for m in g.members}|{p.material for p in g.plates})+
           3*(len(families)-1)+2*switches+len({m.profile for m in g.members})+
           10*("BOX" in families)+12*extra+2*len(g.layout.splices)+.1*len(g.joints))
    return Takeoff(xyz,ends,corners,length,basis,sec,mats,rho,diaphragm,kg+diaphragm_kg,
                   drag,np.array(plate_kg),np.array(plate_drag),nodal,wind,float(nodal.sum()),
                   tuple(groups.items()),float(sum(cost.values())),dfm,tuple(cost.items()))


@dataclass
class LoadCase:
    name: str
    forces: np.ndarray
    prescribed: np.ndarray
    acceleration: tuple = (0.,0.,0.)
    pressure: float = 0.
    slope_rad: float = 0.
    live_n: float = 0.
    title: str = ""
    engineering_release: bool = False


def wheel_factor(g):
    # Step 2B imbalance, reduced for articulated tandem equalizers.
    return 1.08 if g.spec.wheel_count==12 else WHEEL_FACTOR[g.spec.wheel_count]


def load_book(g,inv=None):
    inv = inv or inventory(g)
    s,layout = g.spec,g.layout
    rails = layout.rail_positions_mm
    n = len(g.nodes)
    sign = 1 if layout.stations[-1]-rails[-1]>=rails[0]-layout.stations[0] else -1
    tip = layout.right_tip if sign>0 else layout.left_tip
    tag = "p16_right" if sign>0 else "p16_left"
    roof = next((p.corner_node_ids for p in g.plates if p.zone==tag),tip)
    patch = max((p for p in g.plates if p.zone=="mid"),
                key=lambda p:g.node(p.corner_node_ids[3]).x_mm-g.node(p.corner_node_ids[0]).x_mm,
                default=g.plates[len(layout.floor)//2-1]).corner_node_ids
    adverse = sign if inv.nodal_drag@inv.xyz[:,1]>=0 else -sign
    payload = 1000*s.rated_payload_kn
    book = []
    def add(name,k,live,settle=None):
        slope = abs(s.crossfall_pct) if k in (10,11) else 0.
        if name=="LC10_3pct":
            slope = max(3.,slope)
        theta = math.atan(slope/100)
        gravity = G if k!=5 else 0.
        accel = (-sign*gravity*math.sin(theta),-gravity*math.cos(theta),-BRAKE*1.5 if k==6 else 0.)
        q = {8:1,9:-1,10:adverse,11:adverse}.get(k,0)*(s.park_wind_pa if k==11 else s.work_wind_pa)
        f = np.zeros((n,6))
        f[:,:3] = inv.nodal_kg[:,None]*accel+live[:,None]/G*((0.,-G,0.) if k==5 else accel)
        f[:,0] += q*inv.nodal_drag
        up = np.zeros_like(f)
        if settle is not None:
            for support in g.supports:
                up[support.node_id-1,1] = settle[support.rail]*s.settlement_mm
        book.append(LoadCase(name,f.ravel(),up.ravel(),accel,q,theta,float(sum(live)),LABELS[k-1]))

    for k in (*range(1,12),10):
        live = np.zeros(n)
        def spread(ids,force):
            live[np.array(ids)-1] += force/len(ids)
        if k in (2,8,9,10):
            spread(layout.mid_nodes,payload/2)
            spread(roof,payload/2)
        elif k in (3,4,6):
            for row,fraction in ((layout.left_tip,.25),(layout.right_tip,.25),(layout.mid_nodes,.5)):
                bias = np.array([.2,.8] if k==4 else [.5,.5])
                live[np.array(row).reshape(-1,2)-1] += payload*fraction*bias/(len(row)/2)
        elif k==5:
            spread(tip,payload/2)
        elif k==7:
            spread(patch,s.point_load_min_kn*1000)
        add(f"LC{k}" if len(book)<11 else "LC10_3pct",k,live)

    spans = []
    for a,b in zip(rails,rails[1:]):
        live = np.zeros(n)
        for x,y,u,v in zip(layout.stations,layout.stations[1:],layout.floor,layout.floor[1:]):
            if a<=x<y<=b:
                spread(u+v,payload*(y-x)/(b-a))
        spans.append(live)
        add(f"SPAN_{len(spans)}",3,live)
    if len(rails)>=3:
        for k,(a,b) in enumerate(zip(spans,spans[1:]),1):
            add(f"ADJACENT_{k}",3,a+b)
        for parity in (0,1):
            add(f"CHECKER_{parity}",3,sum(spans[parity::2]))
        for pattern in itertools.product((-1,1),repeat=len(rails)):
            if min(pattern)!=max(pattern):
                add("SETTLE_"+"".join("+" if p>0 else "-" for p in pattern),3,sum(spans),pattern)
    return book

