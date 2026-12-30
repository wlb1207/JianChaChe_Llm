"""MPa, tonne/mm^3 and RMB/kg. Conservative A (unwelded where HAZ is separate)."""
from dataclasses import dataclass,asdict
from .norm_compiler import KnowledgeBase,MAIN,NORM
import numpy as np
import re

@dataclass(frozen=True)
class Material:
    family:str
    E_mpa:float
    nu:float
    rho_t_mm3:float
    fy_mpa:float
    allowable_mpa:float
    price_rmb_per_kg:float
    haz_factor:float
    def limit(self,weld):
        return self.allowable_mpa*(self.haz_factor if weld else 1)

class MaterialRegistry(dict):
    def __init__(self):
        raw=KnowledgeBase.load(MAIN).materials
        for name in 'Q235B Q355B Q420B Q460C 5052-H32 6061-T6 6082-T6 304_SS'.split():
            r=raw[name.split('_')[0]]
            fy=r['yieldStrengthMpa']
            haz=r['weldedHazStrengthMpa']/fy
            allow=r['conservativeComboAMpa']/(haz if name.endswith('-T6') else 1)
            self[name]=Material('aluminum' if '-' in name else 'steel',r['elasticModulusMpa'],
                r['poissonRatio'],r['densityKgPerM3']*1e-12,fy,allow,r['unitPriceRmbPerTonne']/1000,haz)
        self['Q690D']=Material('steel',206000,.30,7.85e-9,690,450,10.8,1)
        # Density-only purchased stop. Never a structural beam or selectable zone.
        from ..mfg.safety_modules import RUBBER_DENSITY_KG_M3
        self['EPDM']=Material('nonstructural',0,0,RUBBER_DENSITY_KG_M3*1.e-12,0,0,0,1)
        self['G10']=Material('isolator',20000,.20,1.85e-9,200,80,45,1)

    def register_custom_material(self,name,**kw):
        try:
            m=Material(**kw)
        except TypeError as exc:
            raise ValueError('all eight isotropic properties are required') from exc
        vals=[v for k,v in asdict(m).items() if k!='family']
        if (not name or name in self or not m.family or not np.isfinite(vals).all() or
            not (-1<m.nu<.5 and 0<m.haz_factor<=1 and m.fy_mpa>=m.allowable_mpa>0
                 and min(m.E_mpa,m.rho_t_mm3,m.price_rmb_per_kg)>0)):
            raise ValueError('duplicate material or invalid isotropic property')
        self[name]=m
        return m

    def parse_brief(self,text):
        for name,props in re.findall(r'(?:material|材料)\s*([\w.-]+)\s*[:：]([^;\n；]+)',text,re.I):
            pairs=re.findall(r'(\w+)\s*[=:：]\s*([\w.+-]+)',props)
            self.register_custom_material(name,**{k:v if k=='family' else float(v) for k,v in pairs})
        return ZoneMaterialMap(**dict(re.findall(r'('+'|'.join(ZONES)+r')\s*(?:uses?|采用|=|:)\s*([\w.-]+)',text))).validate(self)

REG=MaterialRegistry()
register_custom_material=REG.register_custom_material

@dataclass(frozen=True)
class ZoneMaterialMap:
    portal:str='Q355B'
    root_truss:str='Q355B'
    mid_truss:str='Q355B'
    outer_truss:str='Q355B'
    end_tower:str='Q355B'
    deck_walkway:str='Q355B'
    ballast_cradle:str='Q355B'
    def validate(self,registry=REG):
        for k,v in asdict(self).items():
            if v not in registry or registry[v].family in ('isolator','nonstructural'):
                raise ValueError(f'{k}: {v} not qualified for structural use. Try Q355B')
        return self
ZONES=tuple(ZoneMaterialMap.__annotations__)

def resolve_joint_rule(a,b,registry=REG):
    x,y=registry[a],registry[b]
    if {x.family,y.family}=={'steel','aluminum'}:
        return dict(weld=False,pad_mm=4,adapter_mm=8,trim_steel_mm=4,
            shop_callout='NO direct weld / 4 mm G10 + 8 mm Al adapter + M12 insulated sleeve set')
    if x.family==y.family=='aluminum':
        return dict(weld=True,allowable_mpa=min(x.limit(True),y.limit(True)),
                    shop_callout='GB 50429 / Eurocode 9 HAZ reduced, verify WPS')
    if x.family==y.family=='steel' and '304_SS' not in (a,b):
        return dict(weld=True,shop_callout=f'WPS low hydrogen filler match weaker parent Fy >= {min(x.fy_mpa,y.fy_mpa):g} MPa')
    return dict(weld=False,shop_callout='mechanical bolted flange / isolate unlike metals')

def deck_plate_gate(material,t,a=570.,b=475.,registry=REG):
    """Navier SSSS, central patch. Both centre moments, not a beam strip."""
    if min(a,b)<200 or t<=0: raise ValueError('plate geometry')
    mat=registry[material]
    n=np.arange(1,122,2)
    x,y=n[:,None]*np.pi/a,n*np.pi/b
    D=mat.E_mpa*t**3/(12*(1-mat.nu**2))
    W=4*NORM.patch_kn*1000*np.sinc(100*x/np.pi)*np.sinc(100*y/np.pi)/(a*b*D*(x*x+y*y)**2)
    stress=max(abs((W*(i*i+mat.nu*j*j)).sum()) for i,j in ((x,y),(y,x)))*D*6/t**2
    ratio=max(W.sum()/10,stress/mat.allowable_mpa)
    return dict(sag_mm=W.sum(),stress_mpa=stress,ratio=ratio,passed=bool(ratio<=1))

def interface_schedule(z,registry=REG):
    """Per-interface fabrication requirements independent of the APDL material number."""
    z.validate(registry)
    result=[]
    for a,b in (('portal','root_truss'),('root_truss','mid_truss'),('mid_truss','outer_truss'),
                ('outer_truss','end_tower'),('outer_truss','deck_walkway'),
                ('mid_truss','deck_walkway'),('root_truss','deck_walkway'),('root_truss','ballast_cradle')):
        x,y=getattr(z,a),getattr(z,b)
        rule=resolve_joint_rule(x,y,registry)
        result.append(dict(zones=[a,b],grades=[x,y],rule=rule,required_items=
            ['G10 4 mm','Al adapter 8 mm','M12 insulated bolt set'] if 'pad_mm' in rule else []))
    return result


def joint_kit(steel,alloy,steel_cut_mm,face_mm,registry=REG):
    """A stock-cut and purchase schedule for one insulated end, before CAD placement."""
    if registry[steel].family!='steel' or registry[alloy].family!='aluminum':
        raise ValueError('need steel and aluminum endpoints')
    rule=resolve_joint_rule(steel,alloy,registry)
    h,w=face_mm
    length=steel_cut_mm-rule['trim_steel_mm']
    if min(length,h,w)<=0:raise ValueError('no bearing face or residual steel cut')
    rows=[]
    for grade,t in (('G10',rule['pad_mm']),(alloy,rule['adapter_mm'])):
        rows.append(dict(grade=grade,quantity=1,plate_mm=[t,h,w],
            gross_kg=registry[grade].rho_t_mm3*1000*t*h*w))
    rows.append(dict(item='M12 insulated sleeve, washers and bolt set',quantity=1))
    return dict(steel=steel,cut_mm=length,items=rows,shop_callout=rule['shop_callout'])
