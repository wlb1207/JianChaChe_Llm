"""Credential-free replay. An existing seal cannot be silently refreshed."""
import os
for var in ("OMP_NUM_THREADS","MKL_NUM_THREADS","OPENBLAS_NUM_THREADS"):
    os.environ[var]="1"
import argparse
import io
from pathlib import Path
from statistics import median
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
from .ledger import RUN,DOC,VISION,NLP,ll,require,smoke,freeze
from . import adversarial_nlp as nlp, norm_retrieval_bench as norm, true_negotiation as nego
from ..m2_vision import renderer_3d as renderer

# T2 replaced A3's renderer and removed its drawing/critic APIs. A3's seal
# covers the verifier itself AND the exact source set. Import the original
# cohort privately, never regenerate a seal with current T2 code.
from functools import lru_cache


@lru_cache(maxsize=1)
def _import_a3():
    import importlib
    import sys
    from types import ModuleType

    sealed = ll.strict_loads((DOC / "deep_span_m2_vision_m3_nlp_evidence.json").read_text("utf8"))
    seal = sealed.pop("seal")
    require(ll.digest(sealed) == seal == "f6bcbabaaecde9718e722c123bfad1dcdb2319809a714b77506dc1150be803c2",
            "A3 evidence seal drift")
    roots = []
    if os.environ.get("JC_A3_FROZEN_ROOT"):
        roots.append(Path(os.environ["JC_A3_FROZEN_ROOT"]))
    else:
        # Read only worktree location markers. No version-control subprocess.
        for marker in (DOC.parent / ".git/worktrees").glob("*/gitdir"):
            roots.append(Path(marker.read_text("utf8").strip()).parent)
    for root in roots:
        sources = sealed["source_lf_sha256"]
        if not all((root / name).is_file() and ll.sha((root / name).read_bytes().replace(b"\r\n", b"\n")) == sha
                   for name, sha in sources.items()):
            continue
        if not all((root / name).is_file() and ll.sha((root / name).read_bytes()) == sha
                   for name, sha in sealed["artifact_sha256"].items()):
            continue
        prefix = "IntelligentDesignEngine._a3_replay"
        package = ModuleType(prefix)
        package.__path__ = [str(root / "IntelligentDesignEngine/deep_span")]
        sys.modules[prefix] = package
        for name in ("elevation_v1", "elevation_v1.mechanistic_diagnosis", "elevation_v1.free_repair_agent",
                     "step2_intel", "step2_intel.coop_chief_engine", "step2_intel.bridge_suite_22"):
            sys.modules[prefix + "." + name] = importlib.import_module("IntelligentDesignEngine.deep_span." + name)
        previous = sys.dont_write_bytecode
        try:
            sys.dont_write_bytecode = True
            ledger = importlib.import_module(prefix + ".m3_nlp_nego.ledger")
            ledger.DOC = root / "docs"
            ledger.NLP, ledger.VISION = ledger.DOC / "m3_nlp_nego", ledger.DOC / "m2_vision"
            return importlib.import_module(prefix + ".m3_nlp_nego.run_a3_verify")
        finally:
            sys.dont_write_bytecode = previous
    raise FileNotFoundError("Set JC_A3_FROZEN_ROOT to the original sealed A3 source and evidence checkout")


# Keep the T2 renderer available to current consumers. The old frame IDs are
# data only, and must match T2's SPECS. No replacement of rendering functions.
NAMES = tuple(spec.code for spec in renderer.SPECS)
renderer.NAMES = NAMES


EVIDENCE=DOC/"deep_span_m2_vision_m3_nlp_evidence.json"
REPORT=DOC/"deep_span_m2_vision_m3_nlp_report.md"


def files():
    for key,(turns,_) in nlp.fixtures().items():
        for j in range(len(turns)):
            yield f"{key}_{j+1}"
    yield from ["smoke","D03_focus","B04","B05","geometry"]
    yield from [c[0][:3] for c in _import_a3().drawing.CASES]
    yield from [n.split("_")[0] for n in NAMES]
    yield from ["blind"+str(j) for j in range(1,6)]


def inventory():
    calls=[]
    paths=[]
    labels=set(files())
    for name in ("record.json","stream.sse"):
        require({p.parent.name for p in RUN.glob("*/"+name)}==labels,"incomplete/unaccounted evidence")
    require(not list(RUN.glob("*/error.json")),"failed attempt present")
    for label in sorted(labels):
        path=RUN/label/"record.json"
        wire=path.with_name("stream.sse")
        paths.extend([path,wire])
        body=ll.strict_loads(path.read_text("utf8"))
        # Every expected request is independently rebuilt by its task-specific replay.
        row=ll.read_record(path,label,body["request"])
        u=row["usage"]
        require(row["request"]["stream"] is True and row["finish_reason"]=="stop" and
                row["previous_errors"]==[] and row["request"]["model"]==ll.MODEL and
                0<u["total_tokens"]==u["prompt_tokens"]+u["completion_tokens"],"SSE usage")
        stream=wire.read_bytes()
        ll.check_public(stream)
        require(stream.count(b"data: [DONE]")==1 and stream.rstrip().endswith(b"[DONE]"),"end event")
        calls.append({k:row[k] for k in ("call_id","timestamp_utc","response_model","seal",
            "request_sha256","raw_sha256","usage","latency_ms","chunk_count")} |
            dict(sse_sha256=ll.sha(stream),record_sha256=ll.sha(path.read_bytes())))
    paths.extend(RUN/(s+".frame.json") for s in NAMES)
    paths.extend(RUN/(c.name[:3]+".beam.json") for c in nego.CASES)
    buf=io.BytesIO()
    with ZipFile(buf,"w") as bundle:
        for p in paths:
            require(p.resolve()==p.absolute(),"redirected evidence")
            data=p.read_bytes()
            ll.check_public(data)
            bundle.writestr(ZipInfo(p.relative_to(RUN).as_posix()),data,compress_type=ZIP_DEFLATED)
    return dict(count=len(calls),calls=calls,median_latency_ms=median(r["latency_ms"] for r in calls),
                tokens={k:sum(r["usage"][k] for r in calls) for k in
                        ("prompt_tokens","completion_tokens","total_tokens")}),buf.getvalue()


def collect(repeat=True):
    archive = _import_a3()
    require(tuple(archive.NAMES) == NAMES, "A3 and T2 frame ID mismatch")
    return archive.collect(repeat=repeat)


def publish(result,public):
    body=report(result)
    result["report_sha256"]=ll.sha(body)
    sealed=dict(result,seal=ll.digest(result))
    data=ll.encode(sealed)
    ll.check_public(data)
    outputs={**public,REPORT:body,EVIDENCE:data}
    for p,b in outputs.items():
        require(p.resolve()==p.absolute() and (not p.exists() or p.read_bytes()==b),"seal drift "+p.name)
    for p,b in outputs.items():
        if not p.exists():
            freeze(p,b)
    return sealed["seal"]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--offline",required=True,action="store_true")
    parser.add_argument("--full",action="store_true")
    args=parser.parse_args()
    if args.full:
        nego.reproduce()
    archive = _import_a3()
    archive.verify_mechanics()
    data,public=collect()
    # Existing archive only. No new files or replacement receipts.
    require(all(path.read_bytes() == blob for path, blob in public.items()), "A3 artifact drift")
    require(REPORT.read_bytes() == report(data), "A3 report drift")
    seal=publish(data,public)
    print("PASS",data["transport"]["count"],data["transport"]["tokens"],seal)



def report(data):
    index,v,n,d,r=data["transport"],data["visual"],data["nlp"],data["drawings"],data["norm"]
    post=v["repair"]["post"]
    before=v["rows"][-1]["result"]
    after=post["result"]
    def rate(k):
        x=n["scores"][k+"_acc"]
        return f"{x['hits']}/{x['n']} ({x['ratio']:.2%})"
    def line(key):
        return " | ".join(rate(key+"_"+m) for m in ["field","exact_contract","routing"])
    lines=["# 桥梁检查车智能设计研究 · A3 验证记录","",
        "engineering_release: false","","仅评价研究样本，未取得合同变更授权。",
        "",f"模型为 {ll.MODEL}，图像通路为 {data['vision_mode']}。共 {index['count']} 次 SSE，"
        f"输入 {index['tokens']['prompt_tokens']}、输出 {index['tokens']['completion_tokens']}、合计 "
        f"{index['tokens']['total_tokens']} tokens。调用延迟中位数 {index['median_latency_ms']/1000:.3f} s。",
        "","## 图纸与整车","",
        f"三色图形探针顺序和形状均正确。6 张断面图首读双源数值全对 {sum(x['first_pass_exact'] for x in d)}/6，"
        f"冲突字段集合完全匹配 {sum(x['raw_issues_exact'] for x in d)}/6。"
        f"局部复读后精确定位 {sum(len(x['detected']) for x in d)}/{sum(len(x['expected']) for x in d)} 项。",
        "D02 轨距 4200/5800 mm。D03 文字未提，模型首读右屏障为 2200000 mm，超过桥宽，"
        "事后新增独立裁剪复读得到 2200 mm，仍阻断并提请确认。D04 文字未知，图注明确为零。"
        "D05 混合单位一致。D06 横坡 +2%/−2.5%，偏心 0/+700 mm。",
        "",f"带标注整图检出 {v['caught']}/3，健康误拒 {v['false_reject']}/2，定位 {sum(v['localized'])}/3。"
        "定位要求对应部位及测值，热点坐标容差 20 mm。V03 的净高为 1620 mm，V04 缺三级踏棍，"
        "最大步距 1200 mm，外柱悬空 1300 mm。两者为几何叠加，保留原端点与参考结构响应。",
        "",f"V05 右侧外弦壁厚降到 2 mm，根弦峰值在 x={v['rows'][-1]['peak']['x_mm']/1000:.3f} m。"
        "模型建议增大根弦截面和三角支撑。程序选 180×80×12 根弦、100×80×8 下横联及全跨抗摆 X 撑，"
        "同时恢复外弦、取消配重。多项联合变化无法分离单项贡献。",
        f"复算应力 {before['stress']:.2f} → {after['stress']:.2f} MPa，平台 Z/Y 峰值 "
        f"{before['frf_Z']:.2f}/{before['frf_Y']:.2f} → {after['frf_Z']:.2f}/{after['frf_Y']:.2f} mm/s²/N，"
        f"复审 {post['raw']['verdict']}。应力取梁极纤维单轴等效值，不含多轴节点应力。模态按 2% 阻尼、1.5–3 Hz 频响筛查。",
        "", "附加去数值标注盲测中，两健康样本均被提示疑点。模型指出低梁、右柱断点和右侧热区，"
        "对缺级仅描述踏棍分组。该轮未要求通过判定，不能用整图结果推断无标注图像性能。",
        "","## 自然语言合同","",
        "| 阶段 | 字段 | 完整合同 | 路由 |","|---|---|---|---|",
        "| 原始模型 | "+line("raw_llm")+" |","| 编译校核 | "+line("compiler_verified")+" |","",
        f"16 个独立案例，N12 同测缺参和屏障未说明。每份最终合同含 10 个非路由字段，含空值。"
        f"两个撤回各增加一次首轮调用，共 {n['prompt_count']} 次、{n['tokens']} tokens，延迟中位数 "
        f"{n['median_latency_ms']/1000:.4f} s。逐次用量和时延见证据。"
        "N2b 将可选范围判为缺轨距，N4b 漏引前半句。编译器核验区间、原句边界和最新变更。"
        "编译规则在此批数据上开发，未做独立泛化测试。",
        "","## 规范单因素扰动","",
        "从正式目录只读载入带哈希的 272 条记录、54 条规范，另加 4 条合成干扰。"
        "BM25 二元字符与稠密三元字符余弦用 RRF 融合。检索前按元数据筛选，非神经嵌入。"
        "八对结构化查询只覆盖 JT1430-01/02。钢与全铝、简支与连续支承由结构化上下文选择分支。",
        "","| 配对 | L1 命中前五 | L2 适用 | L3 数值单位与决策 | L4 漏项 |","|---|---|---|---|---|"]
    for a,b in zip(r["rows"][::2],r["rows"][1::2]):
        lines.append("| "+a["pair"]+" | "+" | ".join(str(a[k]+b[k])+("/2" if k!="L4" else "")
                                                     for k in ["L1","L2","L3","L4"])+" |")
    lines.extend(["",f"未过滤时前五命中 {r['unfiltered_recall']}/16，干扰进入前五 {r['distractor_exposure']}/16。"
        "L3 含两条连续支承暂停计算的预期空值。每题独立核查额定能力和净高两项，共 32 项。"
        "作业 12–13 kN 不降低额定 15 kN 底线。","", "## 锁定与合同协商","",
        "原合同下未找到可行设计，记为 NOT_FOUND_IN_CATALOG_AND_BUDGET。"
        "两案均先限定全钢，B05 再限定直立门架。每案只有一个可协商上限，权重 1、尺度取原上限。"
        "逐一重算锁定目录，剔除其他不合格项后最小化正超限量与原上限之比。上限向上取整到 0.01。","",
        "| 案例 | 锁前样本 | 锁后重算数 | 锁后上限 | 新增 | 复算可行数 / 前沿 | 扩展上限 |",
        "|---|---|---|---|---|---|---|"])
    for c in data["negotiation"]["contracts"]:
        lines.append(f"| {c['case'][:3]} ({c['contract']['C']['unit']}) | {c['before_lock']['cap']:.2f} | "
            f"{c['locked_count']} | {c['resolve_cap']:.2f} | {c['new_candidates']} | {c['feasible']} / "
            f"{len(c['pareto'])} | {c['expanded_minimum']['cap']:.2f} |")
    lines.extend(["","前沿按锁后样本上限计算，含重新求解的原最优候选。三轮新增截面可能进一步降低上限。"
        "上述最小值仅对各自已评估的有限集合精确。B05 锁前最低值使用 A 形门架，不能沿用。"
        "快梁沿用 step2 门槛，与 elevation 的净空及动态复核分开。协商状态始终为 PENDING_HUMAN_AUTHORIZATION。",
        "", "几何反证另计。固定梁底下探 445 mm、站立空间至少 1800 mm、踏面下探至多 2200 mm 时，"
        "要求同时满足 d ≥ 2245 mm 和 d ≤ 2200 mm，差 45 mm。变更横梁属于新构型，须另审。",
        "","## 复核","",
        "运行 python -B -X utf8 -m IntelligentDesignEngine.deep_span.m3_nlp_nego.run_a3_verify --offline。"
        "依赖本机正式知识库、原三种子编码和 A3 回执目录。--full 另重算全部候选。"
        "原始请求、SSE、梁计算和渲染数据副本见 [公开回执](m3_nlp_nego/public_receipts.zip)，"
        "图纸真值见 [矢量标注](m2_vision/annotations.json)。SHA-256 可检出变更，无第三方时间戳或签名。"
        "本批未启动 ANSYS、SolidWorks 或 OCCT。",""])
    return "\n".join(lines).encode("utf8")


if __name__=="__main__":
    main()
