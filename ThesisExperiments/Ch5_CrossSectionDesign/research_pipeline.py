"""Closed-loop execution from the same normalized request shown by the UI."""
from pathlib import Path
import sys,json,time,os
from bridge_design import solve,verified_selection,SPECS,ensure
from variant_native import RUNS, MODELS, model_path, bound_model, solve_fe, generate_native, save, load, fresh_tag, valid_tag

def postcheck(trial,a,options):
    stiffness=a["static_stiffness"]
    ensure(stiffness["step"]=="LC5", "须提供纯额定活载静刚度记录")
    capacity=stiffness["cant_limit_mm"]
    response=stiffness["cant_mm"]
    from math import isfinite
    ensure(all(type(v) in (int,float) and isfinite(v) for v in (response,capacity)) and capacity>0,
           '挠度限值或响应值无效')
    limit=capacity*(1.-options.get("deflection_reserve_pct",0.)/100.)
    trial.update(lc5_cant_mm=abs(response),limit_mm=capacity,required_limit_mm=limit,
                 remaining_mm=capacity-abs(response),remaining_pct=100*(capacity-abs(response))/capacity)
    if abs(response)>limit and a["overall_pass"]:
        trial.update(status="PREFERENCE_REJECTED",violations=[*trial["violations"],f"用户要求的挠度限值 {limit:.3f} mm 未满足"])
        return False
    return a["overall_pass"]

def adjust_from_readback(req,selected,projection,measured_width):
    """One empirical search retry only. Never weaken a user-specified boundary."""
    opts=dict(req["options"],spec=selected["spec"])
    hard_gap=req["bridge"]["min_clearance_mm"]+opts["min_reserve_mm"]
    shortage=hard_gap-projection["lower_mm"]
    width=opts.get("max_width_mm")
    if shortage>0 or projection["status"]!="LOWER_BOUND_AT_LEAST_LIMIT":
        opts["min_reserve_mm"]+=max(.02,selected["clearance_mm"]-projection["lower_mm"]+.02)
    if width is not None and measured_width>width:
        opts["max_width_mm"]=max(0.,width-max(.02,measured_width-selected["width_mm"]+.02))
    update=solve(dict(req,options=opts))
    if not update.get("selected") or update["selected"]["design_sha256"]==selected["design_sha256"]:return None
    return update

def recover_initial(series):
    """Resume a single verified FE round only before any CAD process or file was created."""
    from design_contract import design_bytes,design_hash
    from variant_native import params_for,EXPORT
    from dataclasses import asdict
    import hashlib
    series=valid_tag(series)
    folder=RUNS/series
    initial=load(folder/'initial.json')
    tag=series+'_v1';raw=initial['selected']['design']
    d=RUNS/tag
    ensure(not any(f.exists() for f in [folder/'result.json',d/'cad_build.log',d/'joint_acceptance.json',MODELS/tag,model_path(raw,tag),EXPORT/(tag+'_audit.json')]),'只支持尚未进入 CAD 的中断算例')
    ensure(load(folder/(tag+'.json'))==initial and (d/'design.json').read_bytes()==design_bytes(raw),'历史输入不一致')
    audit=load(d/'apdl_audit.json')
    ensure(audit['design_sha256']==design_hash(raw) and audit['ok'] and audit['ansys_errors']==0 and audit['audit']['overall_pass'] and audit['params']==asdict(params_for(raw,True).resolved()),'复核记录不一致')
    for name in ('nominal','calibrated'):
        for k,suffix in [('macro','mac'),('out','out')]:
            check=(d/name/('bi_'+name+'.'+suffix)).read_bytes()
            ensure(hashlib.sha256(check).hexdigest()==audit['runs'][name][k+'_sha256'],'求解证据已改变')
    return execute(initial['request'],initial['selected']['design_sha256'],initial['request_sha256'],native=True,series=series,_saved=audit)

def execute(req,selection_id,request_id,*,native=False,series=None,progress=None,_saved=None,export_figures=False):
    first=verified_selection(req,selection_id,request_id)
    inp=first['request']
    series=valid_tag(series or fresh_tag())
    directory=RUNS/series
    if _saved is None:
        ensure(len(series)<=44 and not directory.exists(),'需要一个新算例编号')
        directory.mkdir()
        save(directory/'initial.json',first)
    else:
        ensure(first['selected']['design_sha256']==_saved['design_sha256'],'重启输入不同')
    def emit(msg):
        print(msg,flush=True)
        with (directory/'progress.txt').open('a',encoding='utf8') as f:f.write(msg+'\n')
        if progress:progress(msg)
    def finish(state,msg):
        result.update(status=state,message=msg)
        save(directory/'result.json',result)
        emit(msg)
        return result
    result={'request_sha256':request_id,'selection_sha256':selection_id,'trials':[],
            'case':series,'path':str(directory),'whole_vehicle_verified':False,'cad_status':'NOT_RUN'}
    best=first['selected']
    choices=list(inp["options"].get("spec_ids",SPECS))
    pending=choices[choices.index(best['spec']):] if inp['options']['spec']=='auto' else [best['spec']]
    emit('启动本地研究算例 '+series)
    repeat=None;retried=False
    for i,spec in enumerate(pending,1):
        s=repeat or (first if i==1 else solve(dict(inp,options=dict(inp['options'],spec=spec))))
        repeat=None
        if not s.get('selected'):
            result['trials'].append({'spec':spec,'status':'GEOMETRY_REJECTED','reason':s['message']})
            continue
        selected=s['selected']
        d=selected['design']
        if not s['mapping']['apdl_geometry_passed']:
            result.update(s['level_c'])
            return finish('MAPPING_REVIEW_REQUIRED','该方案尚未通过命令流几何审计，保留候选待复核。')
        tag=series+'_v'+str(i)
        if not (i==1 and _saved):save(directory/(tag+'.json'),s)
        trial={'spec':spec,'tag':tag,'sha256':selected['design_sha256'],'n1':d['n1'],'n2':d['n2'],
               'arm_mm':selected['arm_mm'],'chord_mm':d['chord_mm'],'web_mm':d['web_mm'],'col70_mm':d['col70_mm'],
               'clearance_mm':selected['clearance_mm'],'load_kn':d['bridge']['rated_load_kn']}
        result['trials'].append(trial)
        emit(f"第 {i} 轮 {spec}，对 {d['bridge']['rated_load_kn']:g} kN 执行名义截面和修正截面计算。")
        try:
            if i==1 and _saved:emit('续算已核对原始数据与双模型求解文件摘要，直接进入原生建模。')
            fe=_saved if i==1 and _saved else solve_fe(d,tag,export_figures=export_figures)
        except Exception as exc:
            trial.update(status='SOLVER_ERROR',reason=str(exc))
            return finish('SOLVER_ERROR','求解程序未正常完成，保留日志，不把它当成结构不合格。')
        a=fe['audit']
        trial.update(status='MECHANICS_PASSED' if a['overall_pass'] else 'MECHANICS_REJECTED',
                     runs=fe['runs'],key_responses=a['key_responses'],checks=a['checks'],violations=a['violations'],
                     fe_path=str(RUNS/tag/'apdl_audit.json'))
        try:
            passed=postcheck(trial,a,inp['options'])
        except (ValueError,KeyError,TypeError) as exc:
            trial.update(status='SOLVER_ERROR',reason=str(exc),key_responses={})
            return finish('SOLVER_ERROR','悬臂响应或限值不可用，请核对本轮求解记录。')
        if not passed:
            emit(spec+' 未满足计算判据或要求的挠度余量，保留原因并复核下一规格。')
            continue
        if fe['runs']['nominal']['status']!=fe['runs']['calibrated']['status']:
            trial['comparison_review']=True
        result['final_selection']=selected
        result['fe_path']=trial['fe_path']
        if not native:
            return finish('FE_PASSED_REVIEW','修正截面计算判据通过，未运行三维装配。')
        emit('开始隔离生成 SolidWorks 原生装配、干涉检测和只读重开。')
        try:
            if s["mapping"]["native_blockers"]:
                result.update(s["level_c"])
                return finish("MAPPING_REVIEW_REQUIRED","已完成力学初筛，原生映射待核。")
            check=generate_native(d,tag)
        except Exception as exc:
            trial.update(native_error=str(exc))
            return finish('CAD_ERROR','建模或重开核查未完成，请检查本算例的 cad_build.log。')
        receipt=load(RUNS/tag/'native_joined.json')
        metrology=receipt['brep_metrology']
        result.update(cad_status=check['status'],joint=check,assembly=str(bound_model(tag,receipt)/'总装配/总装配体.SLDASM'),
                      cad_audit=str(RUNS/tag/'native_joined.json'),projection=metrology['static_projection'],
                      readback={k:metrology[k] for k in ['body_count','overall_width_mm','overall_height_mm','portal_gauge_mm',
                                                       'towers','arm_dimensions','stair_to_apdl']})
        result['reserve_met']=result['projection']['lower_mm']>=d['bridge']['min_clearance_mm']+inp['options']['min_reserve_mm']
        result['width_met']=metrology['overall_width_mm']<=inp['options'].get('max_width_mm',float('inf'))
        if (not retried and (not result['reserve_met'] or not result['width_met'] or
                result['projection']['status']!='LOWER_BOUND_AT_LEAST_LIMIT')):
            repeat=adjust_from_readback(inp,selected,result['projection'],metrology['overall_width_mm'])
            if repeat:
                retried=True
                trial.update(status='NATIVE_GEOMETRY_REJECTED',cad_audit=result['cad_audit'],
                             projection_lower_mm=result['projection']['lower_mm'],width_read_mm=metrology['overall_width_mm'])
                result['readback_retry']=dict(from_tag=tag,search_settings=repeat['request']['options'])
                for k in ('joint','assembly','cad_audit','projection','readback','reserve_met','width_met','final_selection','fe_path'):
                    result.pop(k,None)
                result['cad_status']='PREVIOUS_GEOMETRY_REJECTED'
                pending[i:]=[spec]
                emit('重开实测未满足尺寸要求，按实测差值加严内部搜索边界，使用同一需求生成新的独立变体。')
                continue
        if not check['cad_cae_correspondence_verified'] or not result['reserve_met'] or not result['width_met']:
            return finish('NATIVE_REVIEW','已生成原生模型，存在尚未满足或未核实的对应关系或尺寸约束。')
        return finish('NATIVE_REVIEW','原生装配已重开并核对，仍需审查内部干涉、登临动作及工程适用性。')
    return finish('NO_FE_PASS','没有满足本次要求的最终截面。保留各轮记录，载荷与原始要求不变。')

if __name__=='__main__':
    request=load(Path(sys.argv[1]))
    initial=solve(request)
    if not initial.get('selected'):raise ValueError(initial['message'])
    execute(request,initial['selected']['design_sha256'],initial['request_sha256'],
            native='--native' in sys.argv,series=sys.argv[2])
