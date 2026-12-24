"""Independent streaming trials, verified native batches and offline replay."""
from __future__ import annotations

import os
import re
from pathlib import Path

import subprocess
from functools import lru_cache
from jsonschema import Draft202012Validator, ValidationError
from .llm_adapter import StructuredOutputError
from . import ROOT

BASELINE = '532fb00edb163f08f814149403c4a5835a1caed3'

def check_baseline():
    for args in (['merge-base','--is-ancestor',BASELINE,'HEAD'],['diff','--quiet','HEAD']):
        if subprocess.run(['git',*args],cwd=ROOT,capture_output=True).returncode:
            raise RuntimeError('untrusted or dirty revision')


from . import live_llm_provider as ll
from .step3b_physics import RUN
from .step3b_visual_critic import vision_payload, vision_status
from .step3_stats import fisher_exact, mcnemar_exact, wilson

_PATH = re.compile(r"(?i)(?<![a-z0-9_])[a-z]:[\\/]|\\\\[^\\/\s]+[\\/]|/(?:users|home|mnt|tmp|var|opt)/")
TEXT = dict(model=ll.MODEL, temperature=0., stream=True, max_tokens=1024, messages=[
    dict(role="user", content='Return only valid JSON for one read-only catalog tool call. '
         'Use exactly {"thought":"查目录","action":"query_catalog","arguments":'
         '{"material":"Q355B","group":"upper_chord"}}.')])


def check_safe(obj):
    ll.check_public(ll.encode(obj))
    def visit(value):
        if isinstance(value, str):
            if _PATH.search(value):
                raise ll.IntegrityError("local path blocked")
        elif isinstance(value, (list, tuple)):
            for v in value:
                visit(v)
        elif isinstance(value, dict):
            for k, v in value.items():
                visit(k)
                visit(v)
        if isinstance(value, dict) and value.get("engineering_release", False) is not False:
            raise ll.IntegrityError("release flag blocked")
    visit(obj)


def _guarded(post):
    def send(body, timeout, token):
        result = post(body, timeout, token)
        check_safe(result)
        try:
            parsed = ll.strict_loads(ll.strip_fence(result["raw"]))
        except ValueError:
            return result
        check_safe(parsed)
        return result
    return send


class SafeProvider(ll.StreamingOpenAICompatibleProvider):
    def __init__(self, prefix, *, live=False, root=RUN, transport=None):
        super().__init__(prefix, live=live, root=root, transport=_guarded(transport or ll._post))

    def complete(self, request, **options):
        check_safe(ll.outbound(request))
        return super().complete(request, **options)


def _read(path, key, payload):
    if path.resolve() != path.absolute() or path.is_symlink():
        raise ll.IntegrityError("redirected smoke file")
    data = ll.strict_loads(path.read_text("utf8"))
    check_safe(data)
    if data.get("failed"):
        seal = data.pop("seal")
        if (ll.digest(data) != seal or data["call_id"] != key or data["request_sha256"] != ll.digest(payload)
                or data["engineering_release"] is not False):
            raise ll.IntegrityError("failure seal mismatch")
        return dict(data, seal=seal)
    row = ll.read_record(path, key, payload)
    if row["previous_errors"]:
        raise ll.IntegrityError("unexpected retry")
    return row


def double_smoke(*, live=False, root=RUN, transport=None):
    """Exclusive attempt markers also close the crash window before transcript creation."""
    from .step3b_react_agent import VALIDATOR
    folder = Path(root)/"transcripts"
    if folder.resolve() != folder.absolute():
        raise ll.IntegrityError("redirected run root")
    if live:
        ll.resolve_credential()
        folder.mkdir(parents=True, exist_ok=True)
    calls = 0
    records = {}
    for key, payload in (("smoke_text", ll.outbound(TEXT)), ("smoke_vision", vision_payload())):
        check_safe(payload)
        path = folder/(key+".json")
        if live and not os.path.lexists(path):
            marker = folder/("."+key+".attempt")
            with marker.open("xb") as out:
                out.write(ll.encode(dict(request_sha256=ll.digest(payload), engineering_release=False)))
            try:
                calls += 1
                ll.transmit(payload, key, path, retries=0, transport=_guarded(transport or ll._post))
            except ll.LiveError as exc:
                code = re.match(r"HTTP [0-9]{3}", str(exc))
                failure = dict(call_id=key, failed=True, request_sha256=ll.digest(payload),
                               error=code[0] if code else "SSE_UNAVAILABLE", engineering_release=False)
                ll.write_atomic(path, ll.encode(dict(failure, seal=ll.digest(failure))))
        row = _read(path, key, payload)
        ok = False
        if not row.get("failed") and row["finish_reason"] == "stop":
            if key == "smoke_vision":
                ok = vision_status(row)
            else:
                try:
                    action = ll.strict_loads(ll.strip_fence(row["raw"]))
                    ok = (VALIDATOR.is_valid(action) and action["action"] == "query_catalog"
                          and action["arguments"] == dict(material="Q355B", group="upper_chord"))
                except ValueError:
                    pass
        records[key] = dict(ok=ok, seal=row["seal"], chunks=row.get("chunk_count", 0),
                            error=row.get("error"), latency_ms=row.get("latency_ms"))
    supported = records["smoke_vision"]["ok"]
    return dict(calls=calls, records=records, image_url=supported,
                vision_mode="image_url" if supported else "geometric_topology",
                vision_evidence="pixel_order_verified" if supported else "not_confirmed",
                engineering_release=False)


def paired_statistics(pairs):
    pairs = [tuple(row) for row in pairs]
    if not pairs or any(type(x) is not bool for row in pairs for x in row):
        raise ValueError("expected paired Boolean outcomes")
    n = len(pairs)
    a, b = (sum(col) for col in zip(*pairs, strict=True))
    return dict(n=n, ci95=[wilson(a, n), wilson(b, n)], fisher=float(fisher_exact(a,n-a,b,n-b)),
                mcnemar=float(mcnemar_exact(pairs.count((True,False)), pairs.count((False,True)))),
                engineering_release=False)


def trial(compiled, prefix, *, live=False, locks=None, memory=None, callback=None, root=RUN):
    from .step3b_react_agent import ToolAgent
    from .step3b_tools import EngineeringTools
    provider = SafeProvider(prefix, live=live, root=root)
    agent = ToolAgent(provider.adapter(), EngineeringTools(compiled, locks), memory, callback)
    result = (agent.run_negotiation() if compiled.status == "CONFLICT_NEGOTIATION_REQUIRED" else agent.run())
    result["transcript_seals"] = [r["seal"] for r in provider.records]
    check_safe(result)
    trace = Path(root)/"agent_trace"/(prefix+".json")
    if trace.resolve() != trace.absolute():
        raise ll.IntegrityError("redirected trace")
    if live and not os.path.lexists(trace):
        ll.write_atomic(trace, ll.encode(result))
    if trace.read_bytes() != ll.encode(result):
        raise ll.IntegrityError("trace mismatch")
    return result


def run_case(case_id, arm, repeat, *, live=False, root=RUN, callback=None):
    """Explicit, independently replayable unit of the second-leg matrix."""
    from .bridgecar_bench_spec import BENCHMARKS
    from .step3b_blind_bench import BLIND, FROZEN_SHA256, blind_digest, direct_prompt
    from .step3b_physics import compile_case
    from .step3b_react_agent import ARGS, delivery_route
    from .step3b_tools import EngineeringTools
    from . import skeleton_model as sm
    if blind_digest() != FROZEN_SHA256 or repeat not in (1,2,3):
        raise ll.IntegrityError("benchmark drift")
    case = next(c for c in (*BENCHMARKS,*BLIND) if c.case_id == case_id)
    compiled = compile_case(case)
    if compiled.contract is None:
        raise ValueError("missing adjudicated contract")
    if arm == "B4-Cold":
        return trial(compiled, f"cold_{case_id}_{repeat}", live=live, root=root, callback=callback)
    if arm != "B1-Direct" or compiled.status != "CONTRACT_READY":
        raise ValueError("direct arm requires a designable task")
    provider = SafeProvider(f"direct_{case_id}_{repeat}",live=live,root=root)
    schema = ARGS["submit_verified_proposal"]
    try:
        action = provider.adapter().extract(direct_prompt(case),schema,name="direct_design")
        Draft202012Validator(schema).validate(action)
        check_safe(action)
        verdict = EngineeringTools(compiled).submit_verified_proposal(**action)
    except (StructuredOutputError,ValidationError):
        action = None
        verdict = dict(passed=False,code="schema_error",engineering_release=False)
    except (ValueError,KeyError,TypeError,OverflowError):
        verdict = dict(passed=False,code="invalid_candidate",engineering_release=False)
    route = delivery_route(sm.build_skeleton(compiled.contract,action["spec"])) if verdict["passed"] else None
    result = dict(arm=arm, proposal=action, observation=verdict, delivery_route=route,
                  transcript_seals=[r["seal"] for r in provider.records],engineering_release=False)
    result["agent_trace"] = [dict(action="submit_verified_proposal" if action else "schema_error", observation=verdict)]
    check_safe(result)
    return result


SIX = ("L1_01","L1_02","L2_01","L2_02","L4_01","L4_02")


def schedule():
    """One fixed pass per independent warm library. Every other unit is independent."""
    for i in (1,2,3):
        yield [("warm",c,i) for c in SIX]
    for c in ("L4_01","L3_02","L3_01","H1","H2","L1_01","L1_02","L2_01","L2_02","L4_02"):
        for i in ([1] if c.startswith("H") else (1,2,3)):
            yield [("l3" if c.startswith("L3") else "cold",c,i)]
    for i in (1,2,3):
        yield [("preference","L4_01",i)]
        for c in ("L4_01","L4_02"):
            yield [("lock",c,i)]
    for c in ("L4_01","L2_02"):
        for i in (1,2,3):
            yield [("material",c,i)]
    for i in (1,2,3):
        for c in SIX:
            yield [("direct",c,i)]


def tag(unit):
    return "_".join(map(str,unit))


@lru_cache(None)
def context_for(unit_case, preference=0):
    from .bridgecar_bench_spec import BENCHMARKS
    from .step3b_blind_bench import BLIND, preference_contracts
    from .step3b_physics import compile_case
    if preference:
        return list(preference_contracts().values())[preference-1]
    return compile_case(next(c for c in (*BENCHMARKS,*BLIND) if c.case_id==unit_case))


def settings(unit):
    arm,c,i = unit
    locks = None
    if arm=="lock":
        locks = dict(chord_mm=[100,100,6] if c=="L4_01" else [80,100,6])
    if arm=="material":
        locks = dict(materials=(dict.fromkeys(("upper_chord","lower_chord"),"Q460C") if c=="L4_01"
                                else dict.fromkeys(("tower","guardrail"),"Q355B")))
    return context_for(c,i if arm=="preference" else 0), locks


def run_unit(unit, memory, live):
    arm,c,i = unit
    if arm=="direct":
        data = run_case(c,"B1-Direct",i,live=live)
        data.update(steps=1,submissions=1,passed=data["observation"]["passed"])
        path = RUN/"agent_trace"/(tag(unit)+".json")
        if path.resolve()!=path.absolute():
            raise ll.IntegrityError("redirected direct trace")
        if live and not path.exists():
            ll.write_atomic(path,ll.encode(data))
        if path.read_bytes()!=ll.encode(data):
            raise ll.IntegrityError("direct trace drift")
        return data
    compiled,locks = settings(unit)
    return trial(compiled,tag(unit),locks=locks,memory=memory,live=live)


def matrix(*,live=False,workers=6):
    from concurrent.futures import ThreadPoolExecutor
    from .step3b_causal_reflexion import CausalMemory
    from .step3b_blind_bench import blind_digest,FROZEN_SHA256
    check_baseline()
    if blind_digest()!=FROZEN_SHA256 or not double_smoke()["records"]["smoke_text"]["ok"]:
        raise ll.IntegrityError("preflight")
    def group(units):
        memory = CausalMemory() if units[0][0]=="warm" else None
        results = {}
        for unit in units:
            try:
                result=run_unit(unit,memory,live)
            except Exception as exc:
                print("blocked",tag(unit),type(exc).__name__,flush=True)
                break
            results[tag(unit)]=result
            print(tag(unit),result["steps"],result["passed"],flush=True)
        return results
    groups=list(schedule())
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows={k:v for batch in pool.map(group,groups) for k,v in batch.items()}
    check_baseline()
    if len(rows)!=sum(map(len,groups)):
        raise ll.IntegrityError("incomplete matrix")
    return rows


CAD_NAME = "L4_01_step3b_b4_with_bridge.step"


def cad_export(sk, *, live=False):
    """Pinned, isolated PEP 723 export and dependency-free product/mesh replay."""
    import gzip
    from . import step_generator as gen
    from .step3b_physics import inventory, knowledge, _bind
    from ._step2b_fem import require, file_sha
    inv=inventory(sk)
    parent=RUN/("cad_"+sk.skeleton_sha256[:20])
    stage=parent/"cad_step"
    step=stage/CAD_NAME
    dest=ROOT/"docs"/"cad_step"/CAD_NAME
    key="L4_01"
    sources={key:dict(skeleton_sha256=sk.skeleton_sha256,layout=sk.layout,
                structural_kg=inv["structural_kg"],engineering_release=False)}
    check_safe(sources)
    if live and not parent.exists():
        gen.local(parent).mkdir()
        export=_bind(gen.generate,RUNS=RUN,STEPS={CAD_NAME:key},knowledge=knowledge)
        export(stage,{key:sk},sources)
    gen.local(parent)
    gen.local(stage)
    record=ll.strict_loads(gen.local(parent/"occt_receipt.json").read_text("utf8"))
    check_safe(record)
    require(record["sources"]==sources and file_sha(gen.local(stage/gen.MESH))==record["mesh_sha256"],
            "CAD source or readback mismatch")
    parts=gen.read_mesh(stage)["files"][CAD_NAME]
    row=record["files"][CAD_NAME]
    data=gen.local(step).read_bytes()
    require(row["sha256"]==ll.sha(data) and row["intersection_mm3"]==0 and
            row["non_interface_closest"]["distance_mm"]>=150 and
            row["crossing_closest"]["distance_mm"]>=150 and row["valid_count"]==len(parts)
            and row["skeleton_sha256"]==sk.skeleton_sha256,"STEP identity or clearance")
    gen.check_assembly(data,CAD_NAME,row,parts)
    require(ll.digest([{k:p[k] for k in ("name","xyz","triangles")} for p in parts if p["group"]!="bridge"])
            ==row["geometry_sha256"],"geometry drift")
    portal = min((p for p in parts if p["group"]=="portal_frame" and not p["interface"]),
                 key=lambda v:v["distance_mm"])
    ll.check_public(data)
    require(not _PATH.search(data[:2048].decode("ascii")),"STEP header privacy")
    gen.local(dest.parent)
    if live and not os.path.lexists(dest):
        gen.create(dest,data)
    require(gen.local(dest).read_bytes()==data,"published STEP differs")
    return dict(record, shoulder_portal_mm=portal["distance_mm"],shoulder_member=portal["name"])


def reconstruct(unit,row):
    from .step3b_tools import EngineeringTools
    from .skeleton_model import build_skeleton
    from ._step2b_fem import require
    compiled,locks=settings(unit)
    if not row["passed"]:
        # Only an actual submitted, physically evaluated candidate can be audited for failure.
        h=next(x for x in reversed(row["agent_trace"]) if x["action"]=="submit_verified_proposal"
               and x["observation"].get("skeleton_sha256"))
        spec=h["arguments"]["spec"]
        expected=h["observation"]["skeleton_sha256"]
    elif row.get("pending"):
        decision=row["pending"]
        args=decision["command"]["arguments"]
        tools=EngineeringTools(compiled,locks)
        probe=tools.probe_relaxation(**args)
        require(probe["passed"] and probe["changes"]==decision["changes"],"proposal binding")
        compiled=tools.proposed_context(probe["changes"]).compiled
        candidate=args["candidate_value"]
        spec=candidate.get("spec",{}) if isinstance(candidate,dict) else {}
        expected=probe["skeleton_sha256"]
    else:
        route=row["delivery_route"]
        spec,expected=route["design"],route["skeleton_sha256"]
    sk=build_skeleton(compiled.contract,spec)
    require(sk.skeleton_sha256==expected,"changed skeleton")
    return sk,compiled,locks


def native_result(unit,row,*,live=False,p17=False,refined=False):
    from .step3b_physics import native_batch,review_v3b
    sk,c,locks=reconstruct(unit,row)
    r=native_batch(sk,c.contract,live=live,p17=p17,refined=refined)
    verdict=review_v3b(sk,r,c.contract,c.receipt,locks)
    return r,native_summary(r,sk,verdict,tag(unit),row["passed"])


def native_summary(r,sk,verdict,source,accepted):
    register=ll.strict_loads((RUN/"ansys"/r.receipt["case_id"]/"archive.json").read_text("utf8"))
    if register["pending"] or not all(f["readback"] for f in register["files"]):
        raise ll.IntegrityError("pending archive")
    audit=r.whole_vehicle
    values={k:audit[k] for k in ("mass_kg","kq","wheel_max_kn","f1_hz","clearance_mm",
        "stress_utilization","buckling_utilization","checked_crossfall_pct","fabrication_rmb",
        "required_brake_kn","adhesion_kn","tip_mm","midspan_mm","margins","lc10_sensitivity_3pct")}
    values.update(max_usum_mm=r.max_usum_mm,frequencies_hz=r.modal["frequencies_hz"],
                  joint_eta=audit["joints"]["eta"],clearance=audit["directional_clearance"])
    out=dict(source=source,accepted_online=accepted,design=sk.design,receipt=r.receipt,archive=register,metrics=values,
             passed=verdict["passed"],violations=verdict["violations"],advisories=verdict["advisories"],
             objectives=r.objectives,score=r.score,badge=r.badge,engineering_release=False)
    check_safe(out)
    return out


# Independent follow-up. Only failed original trajectories are eligible as starting points.
FOLLOWUP = {
    "rail": (("l3","L3_02",3),8),
    "alloy": (("l3","L3_01",2),6),
    "barrier": (("cold","L2_02",1),8),
    "twin": (("cold","L4_02",2),8),
    "fixed": (("lock","L4_02",1),8),
    "rigidity": (("preference","L4_01",2),8),
    "wheel": (("preference","L4_01",3),8),
}
FROZEN_MATRIX = "1923cd8a17a78e592353cefd77456a124fe15d32b4e31843dec7dd5354753406"
SUP_TX = RUN/"transcripts"/"supplement"
SUP_TRACE = RUN/"agent_trace"/"supplement"


def followup_anchor():
    from ._step3b_publication import read,EVIDENCE,manifest
    check_baseline()
    base=read(EVIDENCE)
    if base.pop("evidence_sha256")!=FROZEN_MATRIX or ll.digest(base)!=FROZEN_MATRIX or base["files_sha256"]!=manifest():
        raise ll.IntegrityError("frozen matrix mismatch")
    return base


def _single_attempt(name,step,body,live):
    """Reserve before network access. A transport failure consumes its own slot too."""
    from ._step3b_publication import read
    if name not in FOLLOWUP or step not in range(1,9):
        raise ValueError("unknown attempt")
    call=f"supplement_{name}_{step:02}"
    file=SUP_TX/(call+".json")
    marker=SUP_TX/(call+".attempt")
    error=SUP_TX/(call+".failure")
    payload=ll.outbound(body)
    check_safe(payload)
    reservation=dict(call_id=call,request_sha256=ll.digest(payload),engineering_release=False)
    if SUP_TX.resolve()!=SUP_TX.absolute():
        raise ll.IntegrityError("redirected wire")
    if live and not os.path.lexists(marker):
        SUP_TX.mkdir(exist_ok=True)
        if os.path.lexists(file) or os.path.lexists(error):
            raise ll.IntegrityError("orphan supplement")
        with marker.open("xb") as out:
            out.write(ll.encode(reservation))
            out.flush()
            os.fsync(out.fileno())
        try:
            ll.transmit(payload,call,file,retries=0,transport=_guarded(ll._post))
        except ll.LiveError as exc:
            status=re.match(r"HTTP [0-9]{3}",str(exc))
            failure=dict(reservation,error=status[0] if status else "transport_error")
            ll.write_atomic(error,ll.encode(dict(failure,seal=ll.digest(failure))))
    if read(marker)!=reservation or file.exists()==error.exists():
        raise ll.IntegrityError("incomplete or duplicate attempt")
    if error.exists():
        failed=read(error)
        seal=failed.pop("seal")
        if ll.digest(failed)!=seal or {k:failed[k] for k in reservation}!=reservation:
            raise ll.IntegrityError("invalid failure receipt")
        check_safe(failed)
        return dict(failed,seal=seal)
    row=ll.read_record(file,call,payload)
    if row["previous_errors"]:
        raise ll.IntegrityError("wire retry")
    check_safe(row)
    return row


def _compact_observation(obs):
    values={k:obs[k] for k in ("passed","metrics","beta_range","modal_peak","sene_peak",
            "code","objectives","changes","bridge_crossing_clearance","shoulder_portal_clearance") if k in obs}
    issues={}
    for v in obs.get("violations",[]):
        issues.setdefault(v["code"],{k:v[k] for k in ("code","actual","limit","gap","unit","sense") if k in v})
    return dict(values,violations=list(issues.values()))


def followup_trial(name,base,*,live=False,continuation=False):
    """A frozen failed iterate plus model-authored JSON patches. Never search or auto-repair."""
    from copy import deepcopy
    from .step3_baselines import public_contract
    from .step3b_tools import TUBES,EngineeringTools
    from .step3b_react_agent import SPEC,VALIDATOR,delivery_route
    from .step3b_visual_critic import geometric_review
    from .skeleton_model import build_skeleton
    from ._step3b_publication import read
    unit,offset=FOLLOWUP[name]
    arm,c,i=unit
    src=tag(unit)
    original=read(RUN/"agent_trace"/(src+".json"))
    initial=original["agent_trace"][offset-1]
    if (original["passed"] or initial["observation"]["passed"] or
            ll.digest(original)!=base["trials"][src]["trace_sha256"]):
        raise ll.IntegrityError("invalid starting point")
    talk=arm=="l3"
    args=initial["arguments"]
    seed=deepcopy(args["candidate_value" if talk else "spec"])
    if talk:
        seed=seed["spec"]
    compiled,locks=settings(unit)
    tools=EngineeringTools(compiled,locks)
    contract=public_contract(compiled)
    contract.pop("evidence",None)
    changes=initial["observation"].get("changes",{})
    obs=_compact_observation(initial["observation"])
    actions=["probe_relaxation"] if talk else ["run_fast_diagnosis","submit_verified_proposal"]
    props=dict(action=dict(enum=actions),summary=dict(type="string",minLength=1,maxLength=140),patch=SPEC)
    if talk:
        props["changes"]=dict(type="object",additionalProperties=False,minProperties=1,
            properties=dict(rail_gauge=dict(type="number",exclusiveMinimum=0),wheel_count=dict(enum=[4,6,8]),
                            material=dict(enum=["6061-T6","Q355B","Q460C"])))
    schema=dict(type="object",properties=props,required=list(props),additionalProperties=False)
    validator=Draft202012Validator(schema)
    trace=[]
    history=[]
    receipts=[]
    pending=route=visual=None
    submissions=0
    accepted=False
    guide=("你是桥检车结构设计师。独立补试，从自己失败的试算继续，每步只给一个符合schema的JSON。"
           "summary只写公开工程动作。patch是相对于current的增量，sections和materials逐组覆盖，"
           "其余字段整体覆盖。初始方案的错误必须修正，只用目录整数管，B,H,t顺序。"
           "频率禁区1.5至3Hz，考虑快筛误差，尽量>3.10或<1.40且保证全部静力约束。"
           "若大刚度仍落在禁区下半段，可减小门架抗侧刚度探索低频侧。反之可用combined加强肩部、减轻塔顶。"
           "combined与portal_knees的肩部顶盖可能使净距不足，取决于可用净高。cross_frames无顶盖。"
           "门架B<160，最大管宽至少150以留通道，塔宽小于最大管宽。护栏有效高度=1150+上弦H/2。"
           "腹杆宽不要超弦管宽，壁厚不大于弦管，注意管节点宽比。板的局部踏载应力随板厚平方反比，"
           "铝焊接区折减明显。黏着和抗倾覆不足时减小迎风投影，压缩护栏、腹杆、塔截面，"
           "减轻高位质量并视自重余量在两轨之间加配重。轮压过大可增轮。尽量保留已过项。"
           "软目标按objective_weights最小化，确保硬约束。"
           +("仅用probe_relaxation。changes必须每次写出相对原合同完整变更，包括有变化的轮数，"
              "只可变更获许可项目；材料变更须逐组一致，铝管t至少4。通过立即转待批。"
             if talk else "先诊断再提交。过关后立即用空patch原样submit_verified_proposal。剩最后一步时直接提交。"
             "最多提交三次，不改变合同或locks。"))
    start=1
    parent=None
    if continuation:
        if name!="fixed":
            raise ValueError("no native rejection on this trial")
        original_result=followup_trial(name,base)
        rejection=read(SUP_TRACE/(name+".native.json"))
        if (rejection["badge"]!="REJECTED_EQUILIBRIUM" or rejection["passed"] or
            original_result["delivery_route"]["skeleton_sha256"]!=rejection["receipt"]["skeleton_sha256"]):
            raise ll.IntegrityError("not a rejected submission")
        seed=deepcopy(original_result["delivery_route"]["design"])
        start=original_result["steps"]+1
        submissions=original_result["submissions"]
        parent=dict(trace_sha256=ll.digest(original_result),native_sha256=ll.digest(rejection))
        obs=_compact_observation(original_result["agent_trace"][-1]["observation"])
        obs.update(passed=False,native_rejection=dict(code="moment_residual_nmm",
            actual=rejection["receipt"]["max_moment_residual_nmm"],limit=2))
        guide+=("当前方案快筛通过但两次ANSYS读回力矩残差均超出验收上限，不能接受或重复提交。"
                "双弦锁不变，提出不同方案并验证。可考虑减轻塔与非主承力组、减小偏载、"
                "调整门架的B/H/t及横向支撑改善数值条件，注意保留频率裕度和几何净距。")
    for step in range(start,9):
        brief=dict(contract=contract,locks=tools.locks,current=seed,current_changes=changes,
                   last=obs,past=history,catalog=TUBES,schema=schema,remaining=9-step,
                   submissions_left=3-submissions,engineering_release=False)
        body=dict(model=ll.MODEL,temperature=.2,stream=True,max_tokens=2300,
                  messages=[dict(role="user",content=guide+ll.encode(brief).decode())])
        row=_single_attempt(name,step,body,live)
        receipts.append({k:row[k] for k in ("call_id","seal","latency_ms","usage","error") if k in row})
        failure="transport_error" if "error" in row else "schema_error"
        try:
            if row.get("finish_reason")!="stop":
                raise ValueError("incomplete")
            reply=ll.strict_loads(ll.strip_fence(row["raw"]))
            check_safe(reply)
            validator.validate(reply)
            candidate=deepcopy(seed)
            for k,v in reply["patch"].items():
                if k in ("sections","materials"):
                    candidate.setdefault(k,{}).update(v)
                else:
                    candidate[k]=v
            action=reply["action"]
            params=dict(spec=candidate)
            if talk:
                update=reply["changes"]
                params=dict(constraint_key=list(update),candidate_value=dict(value=list(update.values()),spec=candidate))
            elif action=="submit_verified_proposal":
                params.update(rationale=reply["summary"],targets=["满足原合同与目标权重"])
            command=dict(thought=reply["summary"],action=action,arguments=params)
            VALIDATOR.validate(command)
        except (ValidationError,ValueError,TypeError,KeyError):
            trace.append(dict(action=failure,observation=dict(code=failure,passed=False,engineering_release=False)))
            history.append(dict(step=step,error=failure))
            continue
        if action=="submit_verified_proposal":
            submissions+=1
        try:
            out=getattr(tools,action)(**params)
        except (ValidationError,ValueError,KeyError,TypeError,OverflowError):
            out=dict(passed=False,violations=[dict(code="invalid_candidate")],engineering_release=False)
        trace.append(dict(**command,patch=reply["patch"],observation=out))
        obs=_compact_observation(out)
        history.append(dict(step=step,patch=reply["patch"],changes=reply.get("changes"),
                            violations=obs["violations"],passed=out["passed"]))
        seed=candidate
        if talk:
            changes=update
        if out["passed"] and (talk or action=="submit_verified_proposal"):
            approved=tools.proposed_context(out["changes"]).compiled if talk else compiled
            sk=build_skeleton(approved.contract,candidate)
            if sk.skeleton_sha256!=out["skeleton_sha256"]:
                raise ll.IntegrityError("supplement binding")
            visual=geometric_review(sk)
            if visual["passed"]:
                if talk:
                    pending=dict(command=command,changes=out["changes"],status="PENDING_APPROVAL")
                else:
                    route=delivery_route(sk)
                accepted=True
                break
            obs["visual"]=visual
        if submissions>=3:
            break
    result=dict(name=name,origin=src,origin_step=offset,origin_sha256=ll.digest(original),
                attribution="SUPPLEMENT_MODEL_PATCH",frozen=FROZEN_MATRIX,excluded_from_matrix=True,
                receipts=receipts,agent_trace=trace,steps=len(trace),submissions=submissions,visual=visual,
                pending=pending,delivery_route=route,passed=accepted,engineering_release=False)
    if continuation:
        result.update(continuation_of=parent,first_step=start)
    check_safe(result)
    dest=SUP_TRACE/(name+(".resume" if continuation else "")+".json")
    if dest.resolve()!=dest.absolute():
        raise ll.IntegrityError("redirected trace")
    if live and not os.path.lexists(dest):
        SUP_TRACE.mkdir(exist_ok=True)
        ll.write_atomic(dest,ll.encode(result))
    if dest.read_bytes()!=ll.encode(result):
        raise ll.IntegrityError("follow-up replay mismatch")
    return result

