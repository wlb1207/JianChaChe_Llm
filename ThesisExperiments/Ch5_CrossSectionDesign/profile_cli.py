"""One JSON request on stdin. Only a final prefixed line is machine data.
Using stdin avoids persisting or putting natural language on the command line."""
from pathlib import Path
import json, sys

if __name__ == "__main__":  # Desktop uses isolated Python (-I -B).
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from bridge_design import solve, verified_selection
from profile_requirements import extract, SYSTEM
from bridge_outline import ensure

def respond(message):
    operation=message['op']
    if operation=='import':
        from profile_import import import_profile
        return import_profile(message['text'],message['format'])
    if operation=='prompt':
        return {'system':SYSTEM}
    if operation=='extract':
        return extract(message['text'],message.get('model'))
    if operation=='height_study':
        from bridge_design import norm_request
        req=norm_request(message['request'])
        ensure('walkway_range_mm' not in req['options'],'已设置允许范围，请在表单里核对上下限。')
        start=req['bridge']['walkway_to_soffit_mm']
        ensure(1800<=start<=2200,'起始高度超出模板研究范围')
        for step in (10,20,30):
            r=[max(1800,start-step),min(2200,start+step)]
            alt=solve(dict(req,options=dict(req['options'],walkway_range_mm=r)))
            if alt['status']=='GEOMETRY_CANDIDATE':
                s=alt['selected']
                return {'range':r,'height':s['installation_mm'],'clearance':s['clearance_mm'],
                        'arm':s['arm_mm'],'rail':s['rail_mm'],'request_id':alt['request_sha256']}
        return {'message':'附近 ±30 mm 内按 10 mm 网格试算，仍未同时满足断面和桥缘半径要求。原始输入未改变。'}
    if operation=='scene':
        from variant_native import RUNS,valid_tag,load,fresh_tag
        from native_scene import capture_many,solver_execution_lock
        from scene_review import build
        from tempfile import TemporaryDirectory
        case=valid_tag(message['run_id'])
        base=RUNS/case
        result=load(base/'result.json')
        ensure(result['case']==case and result['request_sha256']==message['request_id'] and
               result.get('readback') and result.get('cad_audit'),'原生模型未完成或与输入不符')
        tag=valid_tag(Path(result['cad_audit']).parent.name)
        ensure(tag.startswith(case+'_v') and load(RUNS/tag/'native_joined.json')['design_sha256']==result['final_selection']['design_sha256'],
               '轮次与所选的装配不符')
        dest=Path.home()/'Documents/桥梁检查车设计'/fresh_tag()
        dest.mkdir(parents=True,exist_ok=False)
        print('正在独立的 SolidWorks 实例中只读提取三维图形。',flush=True)
        with TemporaryDirectory(dir=dest) as tmp:
            with solver_execution_lock(RUNS/'_bridge_native_serial'):
                capture_many([tag],Path(tmp))
            return build(Path(tmp)/tag,base/'initial.json',dest/'三维查看.html')
    if operation in ('validate','confirm'):
        from bridge_design import norm_request
        from profile_confirmation import Incomplete,refusal
        request=message['request']
        drawing=operation=='confirm' or 'source_kind' in request or 'confirmation' in request
        if operation=='confirm' and 'confirmation' not in request:
            request=dict(request,confirmation=None)
        try:
            return norm_request(request)
        except Incomplete as exc:
            return refusal(exc)
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            if drawing:
                return refusal(Incomplete(conflicts=[str(exc)]))
            raise
    if operation=='solve':
        return solve(message['request'])
    if operation=='export':
        from profile_report import dossier
        check=verified_selection(message['request'],message['design_id'],message['request_id'])
        return dossier(check,message.get('run_id'))
    if operation in ('fe','native'):
        from research_pipeline import execute
        if operation=='native':
            ensure(Path(r'E:\SolidWorks_CAD_Workspace\models\generate_car.py').is_file(),'本机缺少建模脚本')
        return execute(message['request'],message['design_id'],message['request_id'],native=operation=='native')
    if operation=='case':
        from variant_native import RUNS,valid_tag,load
        base=RUNS/valid_tag(message['run_id'])
        initial=load(base/'initial.json')
        outcome=load(base/'result.json')
        ensure(initial['request_sha256']==outcome['request_sha256'],'需求摘要不符')
        return {'initial':initial,'outcome':outcome}
    if operation=='plot':
        from bridge_outline import section_geometry
        return section_geometry(message['bridge'],message.get('outline'))
    raise ValueError('不支持的操作')

def _unique(pairs):
    obj=dict(pairs)
    ensure(len(obj)==len(pairs),'JSON 字段重复，请消除输入冲突')
    return obj


def main():
    try:
        body=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'),object_pairs_hook=_unique)
        data=respond(body)
        payload=json.dumps({'ok':True,'data':data},ensure_ascii=False,allow_nan=False)
    except Exception as exc:
        # No key or model response is ever returned as a diagnostic.
        error='请核对输入，模型返回的内容不符合格式要求。' if isinstance(exc,json.JSONDecodeError) else str(exc)
        payload=json.dumps({'ok':False,'error':error[:380]},ensure_ascii=False)
    print('@@BRIDGE@@'+payload,flush=True)

if __name__=='__main__':main()
