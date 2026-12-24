"""Versioned, source-excluding transfer memory and a separate calibration bank."""
from dataclasses import dataclass,asdict,field
import numpy as np
from .receipts import *
from ..unified.validation import kernel,METRICS
from ..unified.genome import VehicleDesign
from .bridge_suite_22 import ALL,STREAM

def dist(a,b):
    return float(np.linalg.norm((np.array(a)-b)/[3,1,.04,.65,.65,.45]))

def prescription(v):
    r=v.record()
    del r['fields']
    for k in ['root_chord','mid_chord','outer_chord','portal_leg','lower_tie','ballast_bearer']:
        h,b,t=r[k]
        r.setdefault('relative_I',{})[k]=(b*h**3-(b-2*t)*(h-2*t)**3)/(80*140**3-64*124**3)
    r['ballast_fraction']=v.ballast_layers/12
    return r

@dataclass
class DesignRule:
    source:str
    z:list
    recipe:dict
    step:int
    code:list=field(default_factory=list)
    alpha:float=1.5
    beta:float=1.5
    radius:float=1.55
    archived:bool=False
    @property
    def trust(self):
        return self.alpha/(self.alpha+self.beta)
    def weight(self,c):
        d=dist(self.z,c.z)
        if self.archived or c.name==self.source or self.trust<.35 or d>self.radius:return 0.
        return float(np.exp(-d*d/2)*self.trust)
    def update(self,success):
        require(not self.archived,'archived')
        if success:self.alpha+=1
        else:self.beta+=1
        self.archived=self.trust<.35 and self.alpha+self.beta>=4

@dataclass
class FailureAntiPattern:
    source:str
    z:list
    step:int
    trigger:dict
    action:dict
    radius:float=1.55

class Memory:
    def __init__(self,data=None):
        d=data or {}
        self.rules=[DesignRule(**r) for r in d.get('rules',[])]
        self.failures=[FailureAntiPattern(**r) for r in d.get('failures',[])]
        self.history=d.get('history',[])
    def snapshot(self):
        return dict(rules=list(map(asdict,self.rules)),failures=list(map(asdict,self.failures)),
                    history=self.history,engineering_release=False)
    @classmethod
    def load(cls,track,k):
        require(1<=k<=21,'index')
        if k==1 or track=='Amnesic_Cold':return cls()
        data=read(DATA/track/f'{k-1:02}.json')
        m=cls(data)
        require(m.history==[c.name for c in STREAM[:k-1]],'noncausal prefix')
        for r in m.rules+m.failures:
            require(0<r.step<k and m.history[r.step-1]==r.source,'future source')
        return m
    def save(self,track,k):
        p=DATA/track/f'{k:02}.json'
        p.parent.mkdir(exist_ok=True)
        put(p,self.snapshot())
    def recall(self,c,flat=False):
        if flat:
            return [(1.,r) for r in self.rules[::-1] if r.source!=c.name][:3],[]
        rules=sorted([(r.weight(c),r) for r in self.rules if r.weight(c)],key=lambda x:-x[0])
        errors=[e for e in self.failures if e.source!=c.name and dist(e.z,c.z)<=e.radius]
        return rules[:3],errors[-3:]

def prior(c):
    # External, previously verified Step 1 only. Never used in stream B.
    m=Memory()
    for item in read(DOC/'deep_span_unified_step1_evidence.json')['vehicles'].values():
        v=VehicleDesign(**item['design'])
        source=next(x for x in ALL.values() if x.fields['span_mm']==v.fields['span_mm'])
        if source.fields['span_mm']!=c.fields['span_mm']:
            m.rules.append(DesignRule(source.name,list(source.z),prescription(v),0,alpha=2.,beta=1.))
    return m

class OnlineGPBank:
    def __init__(self):
        self.anchors=read(DATA.parent/'unified_step1_ansys_anchors.json')['anchors']
        self.curve=[]
        self.fit()
    def append(self,pair):
        require(pair['graph_sha256'] not in {p['graph_sha256'] for p in self.anchors},'duplicate')
        self.anchors.append(pair)
        self.fit()
    def fit(self):
        x,lo,hi=[np.array([p[k] for p in self.anchors]) for k in ('features','python','ansys')]
        n=len(x)
        K=kernel(x,x)+.12**2*np.eye(n)
        y=np.log(hi/lo)
        self.alpha=np.linalg.solve(K,y)
        pred=[]
        intervals=[]
        for i in range(n):
            j=np.arange(n)!=i
            inv=np.linalg.inv(K[j][:,j])
            k=K[i,j]
            a=inv@y[j]
            mu=k@a
            sd=np.sqrt((K[i,i]-k@inv@k)*np.mean(y[j]*a,axis=0))
            pred.append(lo[i]*np.exp(mu))
            intervals.append(lo[i]*np.exp(mu+np.array([[-1.96],[1.96]])*sd))
        l,u=np.array(intervals).transpose(1,0,2)
        for i,key in enumerate(METRICS):
            self.curve.append(dict(n=n,metric=key,rmse=np.mean((hi-pred)**2,0)[i]**.5,
                raw=np.mean((hi-lo)**2,0)[i]**.5,width=np.mean(u-l,0)[i],
                coverage=np.mean((l<=hi)&(hi<=u),0)[i]))
    def save(self):
        put(DATA/f'gp_{len(self.anchors)}.json',dict(anchors=self.anchors,curve=self.curve,
            alpha=self.alpha,engineering_release=False))

    def predict(self,features,low):
        """Posterior median and observation interval in the six original units."""
        x,lo,hi=[np.array([p[k] for p in self.anchors]) for k in ('features','python','ansys')]
        y=np.log(hi/lo)
        K=kernel(x,x)+.12**2*np.eye(len(x))
        k=kernel(np.asarray(features).reshape(1,-1),x)[0]
        mean=k@self.alpha
        scale=np.sqrt(max(0.,1+.12**2-k@np.linalg.solve(K,k))*np.mean(y*self.alpha,axis=0))
        return np.asarray(low)*np.exp(mean+np.array([[-1.96],[0],[1.96]])*scale)

    @classmethod
    def load(cls,path):
        record=read(path)
        bank=cls()
        require(seal(record['anchors'][:5])==seal(bank.anchors),'seed mismatch')
        for item in record['anchors'][5:]:
            bank.append(item)
        require(np.allclose(bank.alpha,record['alpha']) and all(
            a['metric']==b['metric'] and all(np.isclose(a[k],b[k]) for k in ('n','rmse','raw','width','coverage'))
            for a,b in zip(bank.curve,record['curve'],strict=True)),'posterior drift')
        return bank
