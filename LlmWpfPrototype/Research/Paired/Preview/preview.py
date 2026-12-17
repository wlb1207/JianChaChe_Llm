"""Offline v3 numeric preview. No CAD, solver, historical results or service access.
Use the v3 form. This module accepts exactly 12 numbers and an optional export digest.
"""
from pathlib import Path
import sys,os,json,hashlib,io,re,math,copy,tempfile
from dataclasses import replace
from collections import Counter
from contextlib import redirect_stdout
HERE=Path(__file__).resolve().parent
if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode:
    raise RuntimeError('Use the v3 isolated Python runner.')
sys.path.insert(0,str(HERE))
from preview_checks import sig,sha,require
from scope_review import review,validate_loads
from design_contract import normalize_design,design_hash
from adaptive_layout import cad_blockers
from bridge_design import solve,present
from span_plan import propose,bridge_context
import build_parametric_apdl
from chord_guard import audit_file

STORAGE=Path(r'E:\Codex\ChatGPT\main-code-20261215\artifacts\host_design_20261217')
LOCAL=STORAGE/'replan'
KEYS=('rail_gauge_mm','deck_total_width_mm','bottom_width_mm','web_top_width_mm','girder_height_mm',
      'walkway_to_soffit_mm','wing_root_thick_mm','wing_tip_thick_mm','max_reach_mm','min_clearance_mm')
REV3='ebfbc46f298e0c87a810d15e87f9788b1d5a3df3c3babf7ccf8577a692dd81a1'
def read(p):return json.loads(p.read_text('utf-8-sig'))
def signed(v):return dict(v,signature=sig(v))
def valid(v):return isinstance(v,dict)and v.get('signature')==sig({k:x for k,x in v.items()if k!='signature'})
def checked(p):
    require(p.resolve()==p and p.is_relative_to(LOCAL),'预检路径异常')
    r=read(p);require(valid(r),'保存内容已经改变')
    return r
def freeze(p,value):
    require(p.resolve()==p and p.is_relative_to(LOCAL),'预检输出位置异常')
    with p.open('x',encoding='utf8')as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)
def init():
    require(LOCAL==LOCAL.resolve()and LOCAL.drive=='E:'and HERE.resolve()==HERE,'预检路径异常')
    for k in ['TEMP','TMP','TMPDIR','ANSYS_TMP','ANSYS_SCRATCH']:
        p=Path(os.environ[k]);require(p.resolve()==p and p.drive=='E:' and p.is_dir(),'预检临时目录异常')
    require(Path(tempfile.gettempdir()).resolve().drive=='E:','请在 E 盘生成命令流')
def request(values,*,new_load=False):
    require(type(values)is list and len(values)==12 and all(type(v)in (int,float) and math.isfinite(v)and
        0<=v<10000000 and round(v,6)==v for v in values),'请核对表单中的 12 项数值，最多保留六位小数。')
    require(all(v>0 for v in values[:11])and values[0]<values[1]and values[2]<=values[3]<=values[1]and values[7]<=values[6]<values[4],
        '请核对轨距、宽度、梁高及翼缘厚度。')
    require(type(new_load)is bool and (new_load or values[10:]==[20,125]),'变更载荷或风压请启用新工况预检。')
    validate_loads(*values[10:])
    return dict(edits=dict(zip(KEYS,map(float,values[:10]),strict=True)),kn=float(values[10]),pa=float(values[11]),
        step=10,section=None,arm=None,bays=None,outline=None)
def numeric_brief(t):return [t['edits'][k]for k in KEYS]+[t['kn'],t['pa']]
def generators():return REV3
def seed_template():
    # Only the fixed construction choices survive. All ten dimensions, working
    # pressure and live load are taken from this request before the first solve.
    return read(HERE/'template.json')

def params(d):
    from project_loads import candidate_params
    b=d['bridge'];u,v,w=d['chord_mm'];delta=(b['rail_gauge_mm']-1050*d['n1'])/2
    require(abs(delta-d.get('fixed_span',{}).get('inner_delta_mm',0))<1e-6,'支承轨距和内节长不符')
    spec=dict(chord_b_mm=u,chord_h_mm=v,chord_t_mm=w,web_t_mm=d['web_mm'],col70_t_mm=d['col70_mm'],
        inner_delta_mm=delta,arm_delta_mm=d.get('arm_delta_mm',0.),wind_q_pa=b['wind_q_pa'])
    return replace(candidate_params(d['n1'],d['n2'],spec,b['rated_load_kn'],True),do_modal=0,modal_prestress=0,do_fatigue=0)

def try_plan(d,cache,*,checks=None):
    from build_parametric_apdl import generate_apdl_macro
    p=params(d)
    from dataclasses import asdict
    version=sig(generators());k=sig(dict(inputs=asdict(p),protocol=version))
    if k not in cache:
        try:
            with tempfile.TemporaryDirectory(dir=os.environ['TEMP'],prefix='geometry_') as tmp:
                out=Path(tmp)/'nominal.mac';meta=generate_apdl_macro(p,out)
                ties=meta['p12_seats'].get('registered_stations',[])
                require(len(ties)in(0,4) and len(meta['p12_stringers'])==4 and not any(x['reverse_count'] for x in meta['p12_stringers'])
                  and all(x['projected_separation_mm']<=.05 for x in ties) and abs(meta['l_span_mm']-d['bridge']['rail_gauge_mm'])<1e-6,
                  '拟合或轨距未复核')
                cache[k]=dict(ok=True,signature_input=k,sha256=sha(out),anchor_count=len(ties),points=meta['kps'],lines=meta['lines'],
                    largest_projection_mm=max((x['projected_separation_mm']for x in ties),default=0),reason='')
                if checks is not None:
                    from chord_guard import audit_file
                    checks[k]=audit_file(out)
        except (ValueError,RuntimeError,AssertionError) as e:
            cache[k]=dict(ok=False,signature_input=k,anchor_count=None,reason=str(e)[:250])
    return cache[k]

def generate(task):
    from bridge_design import solve
    d=seed_template()
    trials=[];pool={};blocked=[];summary=[]
    for b in ([task['section']] if task['section'] else [70,80]):
        seed=copy.deepcopy(d);seed['chord_mm']=[float(b),float(b),5.]
        args=dict(allow_arm=True,require_corner=True,arm_mm=task['arm'],arm_bays=task['bays'],outline=task['outline'])
        p=propose(seed,task['edits'],task['kn'],task['pa'],**args)
        require(p['status'] not in ('INVALID_INPUT','INPUT_INCOMPLETE'),p['message'])
        if task['step'] and task['arm'] is None:
            request=copy.deepcopy(p['request']);request['options']['step_mm']=task['step']
            z=solve(request,trace=True);p.update(request=z.get('request',request),evaluation=z.get('trace',[]),message=z['message'],status=z['status'])
        summary.append(dict(section=b,status=p['status'],message=p['message']))
        for row in p['evaluation']:
            pp=None;issues=[]
            if not row['errors']:
                pp=present(p['request'],row)['design']
                issues=review(pp)['issues']+cad_blockers(pp)
                if issues:blocked.append(dict(issues=issues,design=design_hash(pp),alternatives=review(pp)['alternatives']))
            trials.append(dict(section=b,n1=row['n1'],n2=row['n2'],arm=row['arm_mm'],rail=row['rail_mm'],
                static=row['clearance_mm'],reach=row['worst_reach_mm'],landing=row['radial_margin_mm'],
                issues=issues,errors=[e['label']for e in row['errors']]))
            if row['errors'] or issues:continue
            spec=normalize_design(pp);key=design_hash(spec)
            require(key not in pool and spec['bridge']['rated_load_kn']==task['kn'] and spec['bridge']['wind_q_pa']==task['pa']
               and all(spec['bridge'][k]==val for k,val in task['edits'].items()) and spec['chord_mm']==seed['chord_mm'],
               '生成参数与设计任务不符')
            pool[key]=dict(design=spec,key=key,section=b,arm=float(row['arm_mm']),n1=pp['n1'],n2=pp['n2'],
                width=row['width_mm'],static=row['clearance_mm'],reach=row['worst_reach_mm'],landing=row['radial_margin_mm'])
    require(len(set(bridge_context(o['design'])for o in pool.values()))<=1,'候选来自不同断面')
    return dict(pool=pool,screen=trials,blocked=blocked,summary=summary,
        geometry_pass=sum(not t['errors']for t in trials),tried=len(trials),mapped=len(pool),engineering_release=False)

def local(values,*,new_load=False):
    task=request(values,new_load=new_load)
    require(numeric_brief(task)[:12]==values,'尺寸精度超过六位小数，请核对。')
    z=generate(task);cache={};guards={};blocked=[];ready=[]
    for k,car in z['pool'].items():
        rec=try_plan(car['design'],cache,checks=guards)
        note=guards.get(rec['signature_input'])
        if not(rec['ok'] and note and note['ok'] and note['paths']==8 and note['sha256']==rec['sha256']):
            blocked.append(k);continue
        design=car['design']
        p=propose(design,task['edits'],task['kn'],task['pa'],allow_arm=True,require_corner=True,arm_mm=car['arm'],
            arm_bays=car['n2'],outline=None)
        fig=solve(p['request']);sel=fig.get('selected')
        require(sel and design_hash(sel['design'])==design_hash(design)==k and abs(sel['clearance_mm']-car['static'])<1e-5
            and abs(sel['width_mm']-car['width'])<1e-4 and values[0]==sel['rail_mm'] and not fig['whole_vehicle_verified'],
            '断面与候选方案不对应')
        ready.append(dict(design=k,section=car['section'],n1=car['n1'],n2=car['n2'],arm=car['arm'],width=car['width'],
            clearance=car['static'],reach=car['reach'],landing=car['landing'],macro=rec['sha256'],figure=fig))
    ready.sort(key=lambda row:(row['section'],row['n1'],row['n2'],row['arm']))
    reasons=Counter(reason for t in z['screen']for reason in t['issues']+t['errors'])
    if blocked:reasons['名义命令流或支承路径未通过预检']+=len(blocked)
    return signed(dict(version='numeric-form-1',inputs=values,geometry=z['geometry_pass'],tried=z['tried'],ready=ready,
        rejected=len(blocked),issues=[dict(reason=r,count=n)for r,n in reasons.most_common(6)],
        protocol=REV3,apdl='nominal-only',model_calls=0,cad_built=False,solves=0,engineering_release=False))

def save_nominal(data,key):
    require(valid(data)and re.fullmatch('[0-9a-f]{64}',key)and not data['model_calls']and not data['solves'],'名义记录校验错误')
    selected,=[x for x in data['ready']if x['design']==key]
    d=selected['figure']['selected']['design']
    require(design_hash(d)==key and LOCAL.resolve()==LOCAL and LOCAL.drive=='E:','输出路径或设计标识变化')
    out=LOCAL/data['signature']/key
    require(out.resolve()==out and out.is_relative_to(LOCAL),'输出目录有变')
    file=out/'nominal.mac'
    if not out.exists():
        out.mkdir(parents=True,exist_ok=False)
        freeze(out/'design.json',d)
        build_parametric_apdl.generate_apdl_macro(params(d),file)
        freeze(out/'info.json',signed(dict(preview=data['signature'],design=key,numbers=data['inputs'],
            scope='nominal_only',macro=selected['macro'],cad_built=False,solves=0,requests=0,engineering_release=False)))
    info=checked(out/'info.json')
    require(file.resolve()==file and sha(file)==selected['macro']==info['macro'] and info['design']==key and info['numbers']==data['inputs']
        and data['signature']==info['preview']and not info['solves']and not info['requests']and read(out/'design.json')==d,'预检输入不一致')
    return dict(path=str(out),macro=info['macro'],scope='nominal_only',engineering_release=False,solves=0,requests=0)

def cli():
    with redirect_stdout(io.StringIO()):
        init()
        raw=sys.stdin.buffer.read(1025)
        require(len(raw)<=1024 and len(sys.argv)==1,'输入异常')
        q=json.loads(raw)
        require(type(q)is dict and set(q)=={'values','save','newLoad'}and type(q['save'])is str and (not q['save']or re.fullmatch('[a-f0-9]{64}',q['save'])),'格式错误')
        data=local(q['values'],new_load=q['newLoad'])
        if q['save']:data=save_nominal(data,q['save'])
    return dict(ok=True,report=data)
if __name__=='__main__':
    try:r=cli()
    except (ValueError,AssertionError,KeyError,TypeError,ArithmeticError) as e:
        msg=str(e)[:138]
        r=dict(ok=False,error=msg if not re.search(r'[\\/:]',msg)else '这组数值超出当前模板能处理的范围。')
    print(json.dumps(r,ensure_ascii=False,allow_nan=False,separators=(',',':')))
