"""Canonical incremental measurements. LC5+/- is parking wind, not the payload test."""
from dataclasses import dataclass
from functools import lru_cache
from ...normative_hierarchy import KnowledgeBase,NormativeHierarchy
from . import MAIN
import numpy as np

@dataclass(frozen=True)
class CompiledNormContract:
    sources:tuple
    steel:tuple
    aluminum:tuple
    tread:tuple
    guard:float
    patch_kn:float
    clear:float=1800
    total_arm:float=250
    total_bay:float=400
    rail_kn:float=6
    def divisors(self,families):
        if not families: raise ValueError('missing truss materials')
        return self.aluminum if set(families)=={'aluminum'} else self.steel

    def limits(self,y,g,total=False):
        x=g['nodes'][:,0]
        rails=g['rails']
        arm,bay=(self.total_arm,self.total_bay) if total else self.divisors(g['families'])
        a=max((abs(y[mask]).max()*arm/L,abs(y[mask]).max(),L) for mask,L in
            zip((x<rails[0],x>rails[-1]),g['arms']))
        b=max((abs(y[(x>=l)&(x<=r)]).max()*bay/(r-l),abs(y[(x>=l)&(x<=r)]).max(),r-l)
            for l,r in zip(rails,rails[1:]))
        return dict(arm_ratio=a[0],arm_mm=a[1],arm_length=a[2],bay_ratio=b[0],bay_mm=b[1],bay_length=b[2])

    def measure(self,g,Y):
        result={}
        for label,y in Y.items():
            prefix,lc=label.rsplit('/',1)
            if lc!='LC5_live':
                result[label]=dict(total=self.limits(y,g,True))
            if lc.startswith(('LC2','LC3','LC4','LC6','LC5_live')):
                dy=y if lc=='LC5_live' else y-Y[prefix+'/LC1']
                result.setdefault(label,{})['live']=self.limits(dy,g)
        return result

@lru_cache(None)
def compile_norms():
    kb=KnowledgeBase.load(MAIN)
    keys=('JT1430-01','JT1430-02','JT1430-05','GB3811-07','GB50017-05','GB50429-03')
    limit=NormativeHierarchy(kb).adjudicate().limit
    return CompiledNormContract(tuple((k,kb.get(k).Provenance) for k in keys),
        (limit('cantilever_divisor'),limit('midspan_divisor')),
        (limit('al_cantilever_divisor'),limit('al_midspan_divisor')),
        (limit('headroom_min_mm'),limit('headroom_max_mm')),limit('guard_height_mm'),limit('point_load_min_kn'))

NORM=compile_norms()
