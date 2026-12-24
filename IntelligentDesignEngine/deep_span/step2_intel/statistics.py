"""Paired tests on fixed-precision endpoints, including ties and zero deltas."""
from collections import Counter
import numpy as np
from scipy.stats import rankdata
from .coop_chief_engine import ARMS,CORE_16,require

METRICS=('hv36','hv60','first','hv96','rate')
def measures(r):
    a=r['checkpoints']
    return dict(hv36=a[2]['hv'],hv60=a[4]['hv'],first=a[-1]['first'],hv96=a[-1]['hv'],rate=a[-1]['rate'])

def sums(a):
    s=np.zeros(1,dtype=np.int64)
    for v in a:s=np.concatenate((s,s+v))
    return s

def two_sided(x):
    """Count |sum(sign_i * x_i)| >= |sum(x)|. Zeros cancel in numerator/denominator."""
    x=np.asarray(x,dtype=np.int64)
    obs=abs(int(x.sum()))
    if not obs:return 1.
    a=np.abs(x[x!=0])
    bound=(int(a.sum())-obs)//2
    # Repeated weights: count the subset-sum polynomial with exact integers.
    if len(a)<=16:
        s=sums(a)
        count=int(np.count_nonzero(s<=bound))
    elif len(set(a))<=12 or a.sum()<=50000:
        h=Counter({0:1})
        for y in a:
            h.update({i+int(y):n for i,n in h.items() if i+y<=bound})
        count=sum(h.values())
    else:
        # Exact meet-in-the-middle on the 48 paired data, memory bounded.
        a=np.sort(a)[::-1]
        half=sums(a[::2])
        half.sort()
        other=a[1::2]
        lo=sums(other[:17])
        count=0
        for t in sums(other[17:]):
            count+=int(np.searchsorted(half,bound-t-lo,side='right').sum())
    return 2*count/2**len(a)

def paired(x):
    x=np.asarray(x,dtype=np.int64)
    nonzero=x[x!=0]
    # Twice the mid-rank is integral. Conditional signed-rank distribution.
    ranked=np.sign(nonzero)*np.rint(2*rankdata(abs(nonzero))).astype(np.int64)
    return dict(w=int((x>0).sum()),t=int((x==0).sum()),l=int((x<0).sum()),
        permutations=2**len(x),permutation_p=two_sided(x),wilcoxon_p=two_sided(ranked))

def ablation_stats(runs):
    table={(r['case'],r['arm'],r['seed']):measures(r) for r in runs}
    require(len(table)==192,'A count')
    stats=[]
    for arm in ARMS[:-1]:
        for key in METRICS:
            def scores(method):
                return np.array([[table[c.name,method,s][key] for s in range(3)] for c in CORE_16])
            a,b=scores(ARMS[-1]),scores(arm)
            # Use integer feasible counts; twelve decimal places for inference only.
            factor=96 if key=='rate' else 1 if key=='first' else 10**12
            d=(np.rint(a*factor)-np.rint(b*factor)).astype(np.int64)*(-1 if key=='first' else 1)
            bridge=d.sum(1)
            stats.append(dict(comparator=arm,metric=key,chief_mean=a.mean(),control_mean=b.mean(),
                bridges=paired(bridge),runs=paired(d.ravel()),outcomes=''.join('W' if x>0 else 'L' if x<0 else 'T' for x in bridge)))
    return stats

def stage_stats(runs,tracks):
    out=[]
    for track in tracks:
        for start in range(1,21,5):
            group=[r for r in runs if r['arm']==track and start<=r['k']<start+5]
            require(len(group)==5,'stage')
            mean={key:float(np.mean([measures(r)[key] for r in group])) for key in METRICS}
            for key in ('active','promoted','archived','failures'):
                mean[key]=max(group,key=lambda r:r['k'])[key]
            for key in ('positive','adverse'):
                mean[key]=sum(r[key] for r in group)/5
            out.append(dict(track=track,stage=f'{start:02}-{start+4:02}',**mean))
    return out
