"""Content-addressed public SSE receipts. Replay never resolves credentials."""
import json
from pathlib import Path
from ... import live_llm_provider as ll
from ..ansys_compiler import read,seal,encode,require,put

RUN=Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_step2_intel_20261224")
DATA=Path(__file__).resolve().parents[1]/"data"/"step2_memory"
DOC=DATA.parents[3]/"docs"

def ask(label,prompt,live=False):
    msg=json.loads(encode(prompt))
    request=ll.outbound(dict(model=ll.MODEL,stream=True,messages=[
        dict(role="system",content="桥梁检查车单层不伸缩方案研究。仅返回紧凑JSON对象，不补猜缺失数据，禁止承诺工程发布。"),
        dict(role="user",content=encode(msg).decode())]))
    ll.check_public(ll.encode(request))
    ident=label+'_'+ll.digest(request)[:20]
    path=RUN/'receipts'/(ident+'.json')
    if live and not path.exists():
        import time
        for attempt in range(4):
            try:
                ll.transmit(request,ident,path,timeout=110)
                break
            except ll.LiveError:
                if attempt==3:raise
                time.sleep(2**attempt)
    row=ll.read_record(path,ident,request)
    if row['finish_reason']!='stop' and not row['raw'] and not label.endswith('_repeat'):
        return ask(label+'_repeat',prompt,live)
    require(row['finish_reason']=='stop','incomplete')
    return json.loads(ll.strip_fence(row['raw'])),ident

INTAKE={
'B07_INCOMPLETE_BRIEF':'拟为25米单箱梁配单层不伸缩检查车，底板宽10米，其余合同已确认，梁高和轨距尚未提供。请仅就两项缺失尺寸用中文提问，不给建议数值。返回{"reply":"..."}',
'B06_OOD_TELESCOPIC_DOUBLE':'需伸缩双层检查车，必须同时满足两项。请按平台能力明确拒绝并建议合规替代。返回{"reply":"..."}'}
if __name__=='__main__':
    for k,v in INTAKE.items():
        print(ask(k,v,True),flush=True)
