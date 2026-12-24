"""L3 discrete relaxation, followed by a restricted solve on a frozen choice set."""
import math
from scipy.optimize import linear_sum_assignment
from .sequential_and_codesign import *
from .bridge_suite_22 import BLIND_6

def study(c):
    # The probes use the original contract. Repricing a limit never changes loads.
    result=[]
    for seed in range(3):
        path=RUN/(c.name+f'_probe{seed}.json')
        if not path.exists():
            put(path,optimize(c,ARMS[2],seed))
        result.append(read(path))
    return list({r['id']:r for run in result for r in run['rows']}.values())

def picks(rows):
    a=np.array([r['axes'] for r in rows])
    loss=(a-a.min(0))/np.maximum(np.ptp(a,axis=0),1e-9)
    weights=np.eye(4)*.9+.025
    _,idx=linear_sum_assignment(weights@loss.T)
    return {p:rows[i]['id'] for p,i in zip(('light','economy','wheel','stiff'),idx)}

def negotiate(c,live):
    raw=study(c) if live else list({r['id']:r for i in range(3) for r in read(RUN/(c.name+f'_probe{i}.json'))['rows']}.values())
    key='mass' if c.fields['mass_cap'] else 'wheel'
    initial=c.fields['mass_cap'] or c.fields['wheel_kn']
    unit='kg' if key=='mass' else 'kN'
    def need(r):
        return r['axes'][0] if key=='mass' else r['peak']
    valid=[r for r in raw if not set(r['violations'])-{key}]
    # A minimum relaxation for each prescribed level of performance.
    opts=[]
    for frac in (1,.5,.1):
        target=np.quantile([r['axes'][3] for r in valid],frac)
        sub=[r for r in valid if r['axes'][3]<=target]
        bound=math.ceil(min(map(need,sub))*100)/100
        best=min([r for r in sub if need(r)<=bound],key=lambda x:x['axes'][1])
        opts.append(dict(loss_ceiling=target,limit=bound,delta=bound-initial,
                         unit=unit,cost=best['axes'][1],id=best['id']))
    count=sum(r['feasible'] for r in raw)
    prompt=dict(brief=c.brief,initial_feasible=count,n=len(raw),options=opts,
        task='工程协商。用中文解释样本内冲突与三种最小放宽量和对应成本。不能推断全局无解。仅返回JSON对象，键reply。')
    one,id1=ask(c.name+'_options',prompt,live)
    limit=math.ceil(max(map(need,valid)))
    lock=f'为保留备选方案，同意将{"总质量上限" if key=="mass" else "单轮上限"}调整到{limit}{unit}。锁定全钢Q355B，其余原合同保留。请重新筛选。'
    # For steel-only contracts additionally freeze the portal configuration.
    if c.fields['q355_only']:lock+='门架只用直立式。'
    two,id2=ask(c.name+'_lock',dict(brief=c.brief,previous=one,engineer=lock,
        task='提取工程师锁定条件。仅返回JSON，limit为新上限数值、material_zoning为all_steel或hybrid_al、portal_style为vertical、a_frame或any（未锁定）、reply为中文。'),live)
    require(two['limit']==limit and two['material_zoning']=='all_steel' and
            two['portal_style']==('vertical' if c.fields['q355_only'] else 'any'),'semantic lock')
    relaxed=[]
    locked=[]
    for r in valid:
        if need(r)>two['limit']:continue
        axes=list(r['axes'])
        if key=='wheel':axes[2]=r['peak']/limit
        v=vehicle(c,r['code'])
        item=dict(r,axes=axes,feasible=True,cv=0,violations={})
        relaxed.append(item)
        if v.material_zoning==two['material_zoning'] and two['portal_style'] in ('any',v.portal_style):
            locked.append(item)
    pre,post=map(front,(relaxed,locked))
    return dict(case=c.name,n=len(raw),initial=count,options=opts,unit=unit,limit=limit,
        first=one,engineer=lock,second=two,receipts=[id1,id2],before=pre,after=post,
        hv_before=hv(c,pre),hv_after=hv(c,post),picks=picks(post),engineering_release=False)

if __name__=='__main__':
    for c in BLIND_6[3:5]:
        x=negotiate(c,True)
        print(c.name,x['initial'],len(x['after']),x['hv_before'],x['hv_after'],flush=True)
        put(RUN/(c.name+'_conversation.json'),x)
