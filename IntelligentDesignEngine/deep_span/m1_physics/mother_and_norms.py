"""Keep source geometries distinct. Reconcile units and support datum only."""
from dataclasses import dataclass,asdict
from math import isfinite
from ..elevation_v1.norm_compiler import NORM
from ..ansys_compiler import require


@dataclass(frozen=True)
class PhysicalSpec:
    source:str
    width_mm:float
    bottom_mm:float
    web_top_mm:float
    depth_mm:float
    support_x_mm:tuple
    operating_load_kn:float
    rated_capacity_kn:float
    walkway_mm:float
    original_walkway_mm:float


def canonical(source,width,bottom,web,depth,gauge,operating,rated,tread,unit='mm'):
    require(unit in ('m','mm'),'length units')
    s=1000 if unit=='m' else 1
    require(0<gauge<bottom<=web<=width and min(depth,tread)>0,'bridge support geometry')
    require(isfinite(rated) and 0<operating<=rated and rated>=15,'rated capacity')
    return PhysicalSpec(source,width*s,bottom*s,web*s,depth*s,(-gauge*s/2,gauge*s/2),operating,rated,2180,tread*s)


def references():
    return [asdict(canonical('BI_E2E_W16440_A10',16.44,7.4,11,3.4,4.2,15,15,2,'m')),
            asdict(canonical('C02',16410,6800,6800+2*(3200-450)/.69,3200,4200,15,15,2180))]


def rated_evidence(spec,rows):
    tested=[x for x in rows if x['live_kn']==spec.rated_capacity_kn and not x['proof']]
    return dict(operating_load_kn=spec.operating_load_kn,rated_capacity_kn=spec.rated_capacity_kn,
                tested_cases=len(tested),rated_load_exercised=bool(spec.rated_capacity_kn>=15 and
                {'LC2L','LC2R','LC3','LC4','LC6L','LC6R'}<={x['kind'] for x in tested}),
                certified=False)


def dual_norm(g,fields,delta,key):
    y=fields[delta,key][:,1]
    baseline=g['info'][key]['baseline']
    result=dict(total=NORM.limits(y,g,True))
    if baseline:
        result['live']=NORM.limits(y-fields[delta,baseline][:,1],g)
    return result


def stability(rows):
    def worst(proof):
        group=[x for x in rows if x['proof']==proof and x['k_ot'] is not None and x['live_kn']>0]
        case=min(group,key=lambda x:x['k_ot'])
        return dict(k=case['k_ot'],case=case['case'],rail_kn=case['rail_kn'],moments_nmm=case['moments_nmm'])
    nominal=worst(False)
    perturbed=worst(True)
    passed=nominal['k']>=1.55 and perturbed['k']>=1.5 and min(min(x['rail_kn']) for x in rows)>0
    return dict(nominal=nominal,plus5=perturbed,passed=bool(passed))
