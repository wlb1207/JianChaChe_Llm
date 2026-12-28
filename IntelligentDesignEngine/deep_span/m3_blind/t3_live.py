"""Live-only single-backbone transport and independently replayable wire receipts."""
import io
import json
from pathlib import Path
import stat
from dataclasses import asdict
from ... import live_llm_provider as ll
from . import RUN,ac,require,protocol
from ..m2_core.active_mf_agent import T3_ACTIONS
from ..m2_core.diagnostic_tools import TOOLS

CONTRACT="""You are a bridge inspection vehicle structural engineer. Return one JSON object only.
The recipes array contains arrays of action IDs, each applied from the ORIGINAL brief, never cumulatively.
Return a parallel hypotheses array of short mechanical explanations, one for each recipe.
Use only supplied action IDs, with at most one action per locus and at most 18 actions per recipe.
Keep boarding height, rise, pitch, landing and arms locked. No approval or release authority.
The 1.35-3.30 Hz Z and Y acceleration limits are both 6 at 2% damping. Respect every stated limit.
Aim for diverse feasible structures, then reduce mass, stress and peak acceleration together."""
BLIND=CONTRACT+"""
Propose 12 different coupled recipes (at least 10). No external context is available."""
CHIEF=CONTRACT+"""
As Chief, return five distinct coupled surgeries (at least three) to probe the measured mechanisms.
Use each diagnostic and the measured 2x2 contrast. A PI-GP abstention requires exact verification.
Correct intercepted proposals in corresponding slots on the next turn and avoid physical duplicates.
For a topological switch, try changes to the actual web, portal stays, bracing or frame, not only wall sizes.
Consider separating lateral yaw below the band from vertical flexure above it, as well as overall stiffening.
Control mode participation as well as frequency. Watch rail unloading, compression work and overturning
while changing chord weight, seat stiffness and bracing. Where trim or tower collisions are measured,
address their geometry in each alternative. Improve the simultaneous uncertainty corner if possible.
Treat prior lessons as fallible hypotheses. Never rule out a legal action based on memory.
Return short physical hypotheses grounded in measured changes. Include all necessary baseline corrections
in every recipe. Unchanged or inactive loci can produce identical physical graphs."""


def clean(value):
    """Bound numerical precision in the prompt, retaining full resolution in the trace."""
    if isinstance(value,dict):
        return {k:clean(v) for k,v in value.items()}
    if isinstance(value,list):
        return [clean(v) for v in value]
    if isinstance(value,float):
        return float(f'{value:.7g}')
    return value


def prompt(base,cap,seed,turn=None,diagnostics=None,patient=None,history=None,feedback=None,priors=None):
    user=dict(bridge_brief=dict(graph=asdict(base),mass_cap_kg=cap,seed=seed,
             limits=dict(stress_mpa=250,peak_util=1.,live_arm=1.,live_bay=1.,lambda_cr_min=2.,
                 rail_min_kn=6.,seat_min_exclusive_kn=0.,k_nom_min=1.5,k_105_min=1.5,k_park_min=1.25,
                 standing_min_mm=1825,width_min_mm=880,zero_clash=True,loaded_clearance_min_mm=150,
                 deck_plate_required=True,engineering_release=False)),
             action_vocabulary={k:[v[1],v[2]] for k,v in T3_ACTIONS.items()})
    if turn is not None:
        require(set(diagnostics)==set(TOOLS),'incomplete surgical feedback')
        user.update(turn=turn,diagnostics=diagnostics,patient=patient,
                    measured_history=history,previous_errors=feedback,
                    soft_causal_memory=[{k:v for k,v in item.items() if k not in
                        ('recipe_source','recipe_memory_id')} for item in priors])
    content=ac.encode(clean(json.loads(ac.encode(user)))).decode()
    request=ll.outbound(dict(model=protocol.MODEL,stream=True,temperature=.2,
            max_tokens=4096 if turn is None else 2600,
            messages=[dict(role='system',content=BLIND if turn is None else CHIEF),
                      dict(role='user',content=content)]))
    require(request['model']==ll.MODEL==protocol.MODEL and request['stream'] is True,'live backbone')
    return request


def receipt(call_id,request):
    root=RUN/'sse'/call_id
    path,wire=root/'record.json',root/'stream.sse'
    for file in (path,wire):
        require(file.is_file() and file.resolve()==file and not file.stat().st_mode&stat.S_IWRITE,
                'receipt missing or writable')
    data=ll.read_record(path,call_id,request)
    parsed=ll.parse_sse(io.BytesIO(wire.read_bytes()))
    require(all(data[k]==v for k,v in parsed.items()),'wire mismatch')
    usage=data['usage']
    require(usage and usage['prompt_tokens']>0 and usage['completion_tokens']>0 and
            usage['total_tokens']==usage['prompt_tokens']+usage['completion_tokens'],'token receipt')
    return data


def live(call_id,request):
    folder=RUN/'sse'/call_id
    require(folder.resolve()==folder and folder.parent==RUN/'sse','receipt path')
    folder.mkdir(parents=True,exist_ok=True)
    path,wire=folder/'record.json',folder/'stream.sse'
    if not path.exists():
        require(not wire.exists(),'orphan wire, inspect before resumption')
        def transport(body,timeout,secret):
            req=ll.Request(ll.BASE+'/chat/completions',body,{
                'Content-Type':'application/json','Accept':'text/event-stream',
                'Authorization':'Bearer '+secret},method='POST')
            with ll.build_opener(ll._NoRedirect()).open(req,timeout=timeout) as response:
                raw=response.read()
            ll.check_public(raw,secret)
            parsed=ll.parse_sse(io.BytesIO(raw))
            ll.write_atomic(wire,raw)
            wire.chmod(0o444)
            return parsed
        ll.transmit(request,call_id,path,timeout=240,retries=3,transport=transport)
        path.chmod(0o444)
    data=receipt(call_id,request)
    summary=dict(call_id=call_id,usage=data['usage'],seal=data['seal'],record_sha256=ac.sha(path),
                 wire_sha256=ac.sha(wire),request_sha256=data['request_sha256'],timestamp_utc=data['timestamp_utc'],
                 latency_ms=data['latency_ms'],finish_reason=data['finish_reason'],engineering_release=False)
    return decode_answer(data['raw']),summary


def decode_answer(raw):
    try:
        answer=ll.strict_loads(ll.strip_fence(raw))
    except (ValueError,TypeError):
        return dict(error='malformed_json')
    if not isinstance(answer,dict) or not isinstance(answer.get('recipes'),list):
        return dict(error='missing_array_of_recipes')
    return answer
