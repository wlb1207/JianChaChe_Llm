"""Only the warm and rescue events have network capability."""
from .coop_chief_engine import *
from .bayesian_memory import prior,Memory

def permitted(c):
    return [i for i in range(len(FRAMES)) if not (i==6 and c.fields['q355_only'])]

def request(c,seed,memory,live,flat=False,rescue=None):
    b=read(RUN/'baseline'/(c.name+'.json'))
    rules,fail=memory.recall(c,flat)
    details=[dict(source=r.source,score=w,recipe=r.recipe,code=r.code) for w,r in rules]
    data=dict(task='根据业主、实算探针及邻域经验合成三个互异完整离散方案，兼顾应力、模态、抗倾覆、刚度和轻量化。每项六个整数，顺序为构型编号、根/中/外弦壁厚、腹杆壁厚、门架壁厚。禁止重复探针。只返回JSON对象，键codes为三行二维数组。' if rescue is None else
        '仅用两项针对性修复停滞，不重复已评估项。每项六个整数，构型编号、根/中/外弦壁厚、腹杆壁厚、门架壁厚。只返回JSON对象，键codes为两行二维数组。',
        frames={str(i):FRAMES[i] for i in permitted(c)},rails=c.fields['rails'],
        frame_columns='portal,family,zoning,depth,H,tie_index,bottom,layers,joint,sway',
        ties=TIES,allowed_thickness=GAUGES,brief=c.brief,z=c.z,trial=b,seed=seed,
        rules=details,avoid=[dict(source=e.source,trigger=e.trigger,action=e.action) for e in fail],
        limits='steel235 Al160 arm,bay<=1 f1 or EMPF>=10% outside 1.5-3 Hz; work/storm K>=1.5/1.25',rescue=rescue)
    ref=[]
    blocked={tuple(b['code'])} if not rescue else set(map(tuple,rescue['used']))
    for attempt in range(6):
        if attempt==3:
            data["constraint_reminder"]="第6列门架壁厚只能是6、8、10、12。采用全新组合，不可重复已列项。"
            # Preserve original public bytes when replaying the recorded C09 retry.
            if c.name=='C09' and seed==1 and rescue:
                for p in sorted((RUN/'receipts').glob('rescue_C09_*.json')):
                    recorded=json.loads(read(p)['request']['messages'][-1]['content'])
                    if recorded.get('retry')==2 and recorded.get('seed')==seed and 'constraint_reminder' in recorded:
                        data['constraint_reminder']=recorded['constraint_reminder']
                        break
        reply,receipt=ask(('warm' if not rescue else 'rescue')+'_'+c.name,data,live)
        ref.append(receipt)
        try:
            codes=list(map(tuple,reply['codes']))
            if len(codes)==len(set(codes))==(3 if not rescue else 2) and not blocked.intersection(codes):
                if rescue and rescue.get('ignore_mid_wall'):
                    physical=lambda x:(*x[:2],*x[3:])
                    require(len(set(map(physical,codes)))==2 and not set(map(physical,codes)).intersection(map(physical,blocked)),'inactive mid')
                for code in codes:
                    require(code[0] in permitted(c),'frame')
                    vehicle(c,code)
                return codes,ref
        except (TypeError,KeyError,ValueError):
            pass
        data['invalid']=reply
        data['retry']=attempt+1
    raise ValueError('invalid discrete response')

def prewarm(k):
    name,seed=k
    c=ALL[name]
    try:
        request(c,seed,prior(c) if seed<3 else Memory(),True)
        print(name,seed,flush=True)
    except Exception as ex:print('error',name,seed,type(ex).__name__,str(ex)[:65],flush=True)

if __name__=='__main__':
    import concurrent.futures as cf
    jobs=[(c.name,i) for i in range(3) for c in CORE_16]
    with cf.ThreadPoolExecutor(5) as pool:
        list(pool.map(prewarm,jobs))
