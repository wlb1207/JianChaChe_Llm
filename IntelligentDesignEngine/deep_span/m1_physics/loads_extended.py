"""Matched wind/slope tare states and explicit force/moment transport."""
from itertools import product
import numpy as np
from scipy.spatial import cKDTree
from ..unified.loads_gb3811 import G,FAMILY,projection
from ..ansys_compiler import require
from .graph_dsl import h
from .wind import exposure
from ..mfg.safety_modules import BY_KIND, summary

# GB/T 3811-2008 4.2.1.1.6.3 b), Eq. (9). Design assumptions for a
# general rail joint, pending a survey and a measured travel speed.
TRAVEL_M_S = .20
JOINT_STEP_MM = 1.
PHI4 = 1.1 + .058 * TRAVEL_M_S * np.sqrt(JOINT_STEP_MM)


def safety_weight_audit(g,items):
    """Reconcile cut masses with the actual nodal load ledger, once per ID."""
    records = {p["id"]:p for p in g["ledger"]}
    require(len(records)==len(g["ledger"]), "duplicate ledger ID")
    rows = [p for p in items if p["kind"] in BY_KIND]
    require(len({p["id"] for p in rows})==len(rows),"duplicate safety equipment")
    require(set(records)=={p["id"] for p in items} and
            not any(p.get("ref_only") or p.get("bom_exclude") or
                    p["group"].startswith(("10_","11_")) for p in items),
            "FE mass inventory differs from vehicle")
    lumped = np.zeros(len(g["nodes"]))
    for item in records.values():
        if not item["beam"]:
            for node,w in item["distribution"]:
                lumped[node-1]+=item["kg"]*w
    require(np.allclose(lumped,g["masses"],atol=1.e-7,rtol=0),"nodal mass drift")
    forces = np.zeros((len(g["nodes"]),6))
    target = np.zeros(6)
    for p in rows:
        entry = records[p["id"]]
        require(not entry["beam"] and len(entry["distribution"])==1 and
                abs(entry["kg"]-p["total_mass_kg"])<1.e-7 and
                np.allclose(entry["pos"],p["centroid_mm"],rtol=0,atol=1.e-6),
                "safety mass or CG drift")
        (node,weight), = entry["distribution"]
        x,y,z = g["nodes"][node-1]
        require(node in g["supports"] and weight==1. and abs(x-p["rail_x_mm"])<100.
                and abs(z-np.copysign(845.,p["centroid_mm"][2]))<1.e-5,
                "invalid safety load path")
        f = np.array([0.,-G*entry["kg"],0.])
        target += np.r_[f,np.cross(entry["pos"],f)]
        forces[node-1] += np.r_[f,np.cross(entry["pos"]-g["nodes"][node-1],f)]
    recovered = forces.sum(0)
    recovered[3:] += np.cross(g["nodes"],forces[:,:3]).sum(0)
    require(np.allclose(recovered,target,atol=1.e-6,rtol=1.e-12),"safety force/moment imbalance")
    return dict(parts=len(rows), mass_kg=sum(p["total_mass_kg"] for p in rows),
                rail_fixed_mass_kg=sum(p["total_mass_kg"] for p in rows if p.get("rail_fixed")),
                gravity_n=-float(recovered[1]), gravity_moment_nmm=recovered[3:].tolist(),
                safety_modules_summary=summary(rows), engineering_release=False)


def load_book(spec,g,l,items):
    xyz=g['nodes']
    tree=cKDTree(xyz)
    seats=np.asarray(g['supports'])-1
    b=spec.bridge
    kg=g['kg']
    if 'wind_screens' not in g:
        g['wind_screens']=exposure(g,l,items)
        g['silhouette']=projection(items)  # independent single-shadow comparison
    ledger=g['ledger']
    cg=np.average([p['pos'] for p in ledger],axis=0,weights=[p['kg'] for p in ledger])
    ids=np.array([i-1 for p in ledger for i,w in p['distribution']])
    weights=np.array([w*p['kg'] for p in ledger for i,w in p['distribution']])
    arms=np.repeat([p['pos'] for p in ledger],[len(p['distribution']) for p in ledger],0)-xyz[ids]
    def dead(d):
        forces=weights[:,None]*d
        out=np.zeros((len(xyz),6))
        np.add.at(out,ids,np.c_[forces,np.cross(arms,forces)])
        return out
    D=np.stack([dead(axis) for axis in np.eye(3)])
    loads,info={},{}
    def state(tag,wind,slope,kind,kn,brake=0,async_sign=0,baseline=None,proof=False):
        angle=np.arctan(slope*b.slope/100)
        impact=1. if kind=='LC5' else PHI4
        # Scale gravity in the inclined frame, including the matched tare.
        # Braking, drive mismatch and wind are independent horizontal loads.
        acc=G*np.array([impact*np.sin(angle),-impact*np.cos(angle),brake])
        F=np.einsum('i,ijk->jk',acc,D)
        def apply(p,f):
            j=tree.query(p)[1]
            F[j]+=np.r_[f,np.cross(p-xyz[j],f)]
        forces=[(cg,kg*acc)]
        live=[]
        if kind=='patch':
            # eccentric local panel centre, 200x200 patch transferred via adjacent joists
            js=np.unique([xyz[e['i']-1,0] for e in g['beams'] if e['kind']=='floor joist'
                          and l['rails'][0]<xyz[e['i']-1,0]<l['rails'][-1]])
            j=np.argmax(np.diff(js))
            for x in js[j:j+2]:
                for z in (-650,650):
                    live.append(([x,l.get('floor_mm',h.FLOOR),z],kn*500*(.5+np.sign(z)*237.5/1300)))
        elif kn:
            mid,left,right=FAMILY[kind]
            for z,frac in zip((-650,650),(.8,.2) if kind=='LC4' else (.5,.5)):
                if mid:
                    for x in np.linspace(l['rails'][0]/2,l['rails'][-1]/2,9):
                        live.append(([x,l.get('floor_mm',h.FLOOR),z],1000*kn*mid*frac/9))
                for side,fraction in zip(l['sides'].values(),(left,right)):
                    if fraction:
                        for u in (40,side['width']-40):
                            live.append(([side['base_x']+side['sign']*u,side['platform']-70,z],
                                         500*kn*fraction*frac))
        for p,w in live:
            f=w*acc/G
            apply(p,f)
            forces.append((p,f))
        screen=g['wind_screens'][str(wind or 1)]
        area,cp,zcp=screen['area_m2'],screen['cp_y'],screen['cp_z']
        pressure=wind*(b.park_pa if kind=='LC5' else b.work_pa)
        q=pressure*screen['drag']
        hx=q*area
        if hx:
            for row in screen['nodes']:
                i=row['node']-1
                F[i,0]+=q*row['area_m2']
                F[i,4]+=q*row['my']
                F[i,5]+=q*row['mz']
            # Keep restoring and destabilizing wind on opposite sides of
            # the wheel datum separate when forming the overturning ratio.
            for plane in screen['planes']:
                forces.append(([plane['x_mm'],plane['cp_y'],plane['cp_z']],
                               np.array([q*plane['area_m2'],0,0])))
        if async_sign:
            for i,sign in ((0,1),(-1,-1)):
                apply([l['rails'][i],-206,0],np.array([0,0,sign*async_sign*.025*kg*G]))
        # Guide resultant acts at wheel level. Translate the reaction couple to beam seats.
        dy=-206-xyz[seats,1]
        F[seats,5]+=dy*F[:,0].sum()/len(seats)
        if brake:
            F[seats,3]-=dy*F[:,2].sum()/len(seats)
        elif async_sign:
            # zero resultant drive pair already applied at wheel elevation
            require(abs(F[:,2].sum())<1e-6,'drive couple')
        require(abs(sum(w for p,w in live)-1000*kn)<1e-6,'payload sum')
        moments=[]
        for pivot,sense in ((l['rails'][0],1),(l['rails'][-1],-1)):
            m=np.array([-(p[0]-pivot)*f[1]+(p[1]+206)*f[0] for p,f in forces])*sense
            moments.append((sum(m.clip(min=0)),sum((-m).clip(min=0))))
        ratios=[x/y for x,y in moments if y>1e-6]
        loads[tag]=F
        info[tag]=dict(kind=kind,live_kn=kn,slope_rad=angle,wind_n=hx,area_m2=area,cp_y=cp,
                       cp_z=zcp,wind_pa=pressure,drag=screen['drag'],impact=impact,
                       wind_nodes=screen['node_count'] if hx else 0,
                       brake_g=brake,drive_g=.025*async_sign,baseline=baseline,proof=proof,
                       boundary='braking' if brake or kind=='LC5' else 'walking',
                       moments_nmm=moments,k_ot=min(ratios) if ratios else None)
    rated=spec.rated_capacity_kn
    state('D',0,0,'LC1',0)
    state('RATED',0,0,'LC3',rated,baseline='D')
    state('PATCH',0,0,'patch',h.NORM.patch_kn,baseline='D')
    if spec.operating_load_kn<rated:
        state('OPERATE',0,0,'LC3',spec.operating_load_kn,baseline='D')
    for sign in (-1,1):
        d=f'BRAKE{sign:+}'
        state(d+'D',0,0,'LC1',0,.05*sign)
        state(d,0,0,'LC3',rated,.05*sign,baseline=d+'D')
        d=f'ASYNC{sign:+}'
        state(d+'D',0,0,'LC1',0,async_sign=sign)
        state(d,0,0,'LC3',rated,async_sign=sign,baseline=d+'D')
    for wind,slope in product((-1,1),(-1,1) if b.slope else (0,)):
        suffix=f'W{wind:+}S{slope:+}'
        tare='D'+suffix
        state(tare,wind,slope,'LC1',0)
        for kind in list(FAMILY)[1:]:
            park=kind=='LC5'
            state(kind+suffix,wind,slope,kind,0 if park else rated,baseline=None if park else tare)
            if b.span==16410 and not park:
                state('105'+kind+suffix,wind,slope,kind,1.05*rated,baseline=tare,proof=True)
    return loads,info


def governing_member(g,mode,axial):
    """Dominant destabilizing work in the eigenvector. Aggregate split elements by cut ID."""
    i,j=np.array([(b['i']-1,b['j']-1) for b in g['beams']]).T
    d=g['nodes'][j]-g['nodes'][i]
    L=np.linalg.norm(d,axis=1)
    t=d/L[:,None]
    du=mode[j,:3]-mode[i,:3]
    du-=t*(du*t).sum(1)[:,None]
    a=np.cross(mode[i,3:6],t)
    b=np.cross(mode[j,3:6],t)
    # integrate squared Hermite slope by three-point Gauss quadrature
    w=np.zeros(len(i))
    for u,c in zip(*np.polynomial.legendre.leggauss(3)):
        x=(u+1)/2
        grad=6*x*(1-x)*du/L[:,None]+(1-4*x+3*x*x)*a+(3*x*x-2*x)*b
        w+=c*.5*L*np.sum(grad**2,axis=1)*np.maximum(-axial,0)
    work={}
    for e,v in zip(g['beams'],w):
        work[e['part']]=work.get(e['part'],0)+v
    part=max(work,key=work.get)
    k=max((k for k,e in enumerate(g['beams']) if e['part']==part),key=lambda k:w[k])
    require(w[k]>0,'no compression work')
    return dict(part=part,kind=g['beams'][k]['kind'],element=k+1,axial_n=axial[k],
                work_share=work[part]/w.sum(),max_compression_element=int(axial.argmin()+1),
                max_compression_n=-axial.min())
