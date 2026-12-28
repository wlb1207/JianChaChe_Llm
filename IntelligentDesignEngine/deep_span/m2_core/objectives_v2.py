"""Design-study estimating basis. No implied vendor quote, WPS or life certification."""
from collections import defaultdict,Counter
import math
import numpy as np
from scipy.stats import rankdata
from ..m1_governance.identities import require

BARS=(6000,9000,12000)
SHEET=(6000,1500)
KERF=3.
NAMES=('procurement_transport_rmb','fab_maint_hours','disturbance_risk')


def nest_bars(lengths):
    """Best-fit decreasing on maximum blanks, then buy shortest sufficient stock per bin."""
    bins=[]
    for n in sorted(lengths,reverse=True):
        require(0<n<=max(BARS),'unspliced oversize bar')
        j=max((j for j,v in enumerate(bins) if v+n+KERF<=max(BARS)),key=bins.__getitem__,default=None)
        if j is None:
            bins.append(n)
        else:
            bins[j]+=n+KERF
    return [(min(b for b in BARS if b>=n),n) for n in bins]


def nest_plate(rects,sheet=SHEET):
    """Non-overlapping guillotine packing with a kerf between adjacent blanks, rotation permitted."""
    free=[]
    count=0
    for w,h in sorted(rects,key=lambda p:-math.prod(p)):
        def choices():
            for j,(a,b) in enumerate(free):
                for x,y in ((w,h),(h,w)):
                    if x<=a and y<=b:
                        yield a*b-x*y,min(a-x,b-y),j,x,y
        fit=min(choices(),default=None)
        if fit is None:
            free.append(sheet)
            count+=1
            fit=min(choices(),default=None)
        require(fit and min(w,h)>0,'plate blank out of range')
        _,_,j,x,y=fit
        a,b=free.pop(j)
        scraps=[(a-x-KERF,b),(x,b-y-KERF)] if a-x>b-y else [(a-x-KERF,y),(a,b-y-KERF)]
        free.extend(p for p in scraps if min(p)>0)
    return count


def blank(p):
    """Return bar section area and extreme cut length or plate thickness and rectangular blank."""
    typ,a,d,*extra=p.get('shape',p.get('cut_geometry'))
    if typ=='block':
        t,b,c=sorted(d)
        return 'plate',t,(b,c)
    L=np.linalg.norm(d)
    if typ in ('pipe','round'):
        return 'bar',np.pi*(extra[0]**2-extra[1]**2),L
    if p['section'].startswith(('RHS','BOX','I ','CHS')):
        return 'bar',p['volume_mm3']/L,L+np.ptp(np.asarray(a)@(d/L))
    if p['section'].startswith('M'):
        return 'bought',0,0
    # Folded tread is developed along the two thin legs. Tapered/contoured plates use bounding stock.
    if p['kind']=='P17 folded tread':
        extent=sorted(np.ptp(a,axis=0))
        t=min(x for x in np.linalg.norm(np.diff(a,axis=0),axis=1) if x>0)
        return 'plate',t,(L,max(sum(extent),p['volume_mm3']/L/t))
    if p['section'].startswith('flat'):
        edges=np.linalg.norm(np.diff(a,axis=0),axis=1)
        t=min(edges)
        return 'plate',t,(L+np.ptp(np.asarray(a)@(d/L)),p['volume_mm3']/L/t)
    dims=np.ptp(np.vstack((a,a+d if isinstance(a,np.ndarray) else np.add(a,d))),axis=0)
    t,b,c=sorted(dims)
    return 'plate',t,(b,c)


def f1_procurement_transport_rmb(spec,items,layout):
    reg=spec.registry()
    stock=defaultdict(list)
    net=Counter()
    for p in items:
        cat,u,size=blank(p)
        grade=p['material']
        group=(cat,grade,p['section'] if cat=='bar' else '',round(float(u),6))
        stock[group].append(size)
        net[group]+=p['total_mass_kg']
    lots=[]
    for key,blanks in sorted(stock.items()):
        cat,grade,profile,u=key
        mat=reg[grade]
        if cat=='bar':
            bins=nest_bars([v for v in blanks if v<=max(BARS)])
            bins.extend((1000*math.ceil(v/1000),v) for v in blanks if v>max(BARS))
            purchases={str(k):v for k,v in Counter(b for b,n in bins).items()}
            vol=sum(b for b,n in bins)*u
        elif cat=='plate':
            size=(max(6000,1000*math.ceil(max(map(max,blanks))/1000)),1500)
            if 6000<size[0]<12000:
                size=(12000,1500)
            sheets=nest_plate(blanks,size)
            purchases={'sheets':sheets,'size_mm':size}
            vol=sheets*math.prod(size)*u
        else:
            purchases={'pieces':len(blanks)}
            vol=net[key]/mat.rho_t_mm3/1000
        kg=vol*mat.rho_t_mm3*1000
        require(kg+1e-3>=net[key],str(key)+' stock deficit')
        factor=(1.18 if mat.family=='aluminum' else 1.10 if mat.fy_mpa>=460 else 1)
        if cat=='bar' and max(blanks)>12000 or cat=='plate' and size[0]>12000:
            factor*=1.25  # exceptional overlength mill order, no unmodelled splice
        if grade in dict(spec.materials):
            factor*=1.12
        lots.append(dict(grade=grade,kind=cat,section=profile,area_or_thickness=u,purchased=purchases,
                         net_kg=net[key],offcut_kg=max(0,kg-net[key]),rmb=kg*mat.price_rmb_per_kg*factor))
    n=len(layout['rails'])
    kg=np.zeros(len(layout['cuts'])-1)
    for p in items:
        j=np.searchsorted(layout['cuts'][1:-1],p['centroid_mm'][0])
        kg[j]+=p['total_mass_kg']
    lengths=np.diff(layout['cuts'])
    # Modules as lifted, no fictitious extra splice. Rated 5 t crane pick or heavy lift.
    oversize=int((lengths>12000).sum())
    tall=sum(s['height']>3000 for s in layout['sides'].values())
    components=dict(material=sum(x['rmb'] for x in lots),bogies=12500*n,
                    equalizers=(4800*n if spec.rails.kn_mm else 0),
                    haul=2100*len(kg)+4200*oversize+1800*tall,lifts=850*len(kg)+2400*int((kg>5000).sum()))
    return dict(rmb=sum(components.values()),components=components,lots=lots,segment_mm=lengths,
                lift_kg=kg,waste_kg=sum(x['offcut_kg'] for x in lots))


def seam_mm(p):
    """Specified seam paths, no blanket conversion from member mass. Two tube-end perimeter welds,
    two long fillets on flat bars, accessible edges on contour plates and intermittent grate welds.
    """
    if p['joint']!='weld':
        return 0.
    typ,a,d,*extra=p.get('shape',p.get('cut_geometry'))
    kind=p['kind']
    if typ in ('round','pipe'):
        return 4*math.pi*extra[0]
    if typ=='block':
        t,b,c=sorted(d)
        if kind=='portal diaphragm':
            return 2*(b+c)
        if 'grate' in kind or 'rib' in kind or kind in ('checker','traction bead'):
            return 2*math.ceil(c/150)*min(c,30)
        return 2*c
    edges=np.linalg.norm(np.subtract(a,np.roll(a,1,axis=0)),axis=1)
    if p['section'].startswith(('RHS','BOX','I ','flat')):
        return 2*sum(edges)
    if kind=='knee':
        return 2*(sum(edges)-max(edges))
    if 'doubler' in kind:
        return 2*(max(edges)+np.linalg.norm(d))
    return sum(edges)


def f2_fab_maint_hours(spec,items,visits=10):
    reg=spec.registry()
    ledger=defaultdict(Counter)
    for p in items:
        k=p['kind']
        row=ledger[k]
        mat=reg[p['material']]
        restricted=('portal' in k or k in ('compact header','knee','truck cheek'))
        difficulty=(1+.55*restricted+.85*('diaphragm' in k)+.65*('doubler' in k)
                    +.45*(k in ('sway X','bottom X','node gusset','gravity diagonal','vertical web')))
        seam=seam_mm(p)
        factor=1.6 if mat.family=='aluminum' else 1.25 if mat.fy_mpa>=460 else 1
        # Net arc rate 4 mm/s, 30% duty. Separate preparation, insulated fitting and service cycles.
        arc=seam/4320*factor*difficulty
        insulated=k=='M12 bolt'
        pad=mat.family=='isolator'
        bolt=k in ('M20 shank','coupler bolt','hold down bolt')
        shop=arc+.055*(seam>0)*difficulty+.24*insulated+.085*pad+.10*bolt
        access=1+.75*restricted+.5*(abs(p['centroid_mm'][0])>max(map(abs,spec.rails.positions)))
        service=visits*access*(.0025+.007*seam/1000+.015*bolt+.040*insulated+.01*pad)
        service+=access*(.16*pad+.32*insulated) # one scheduled dielectric renewal
        row.update(dict(pieces=1,seam_mm=seam,shop_h=shop,service_h=service,arc_h=arc))
    totals=sum(ledger.values(),Counter())
    return dict(hours=totals['shop_h']+totals['service_h'],totals=dict(totals),by_kind=dict(ledger))


def utilization(spec,m,cap=None):
    ratio=dict(strength=m['peak_util'],arm=m['live_arm'],bay=m['live_bay'],buckling=2/m['lambda_cr'],
               rail=6/max(1.e-6,m['rail_kn']),wheel=m['wheel_kn']/spec.bridge.wheel_kn,
               seat=0. if m['seat_kn']>0 else 1.+max(.001,-m['seat_kn']/6),
               overturn=(1.55 if spec.bridge.span==16410 else 1.50)/m['k_nom'],
               overload=1.50/m['k_105'],park=1.25/m['k_park'],
               **{'FRF_'+a:m['frf'][a]['acc']/6 for a in 'ZY'})
    if cap is not None:
        ratio['mass']=m['kg']/cap
    require(np.isfinite(list(ratio.values())).all() and min(ratio.values())>=0,'invalid ratios')
    return ratio


def f3_disturbance_risk(ratios):
    return 1-min(1-v for v in ratios.values())


def frontier(points):
    p=np.asarray(points)
    return [i for i,x in enumerate(p) if not np.any(np.all(p<=x,axis=1)&np.any(p<x,axis=1))]


def audit(points):
    X=np.asarray(points,float).reshape(-1,3)
    base=set(frontier(X))
    ranks=rankdata(X,axis=0)
    def rho(a,b):
        if len(X)<2 or min(np.ptp(ranks[:,a]),np.ptp(ranks[:,b]))==0:
            return None
        return float(np.corrcoef(ranks[:,a],ranks[:,b])[0,1])
    drops=[]
    for i in range(3):
        keep=base.intersection(frontier(np.delete(X,i,axis=1)))
        drops.append(dict(dropped=NAMES[i],retained=len(keep),fraction=len(keep)/len(base) if base else None))
    return dict(n=len(X),front=len(base),rho=[[rho(i,j) for j in range(3)] for i in range(3)],drops=drops)
