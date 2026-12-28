"""Blind prompts, separately authored target contracts and deterministic field checks."""
import re
from statistics import median
from concurrent.futures import ThreadPoolExecutor
from .ledger import call, request, ll, require

SYSTEM = """你是桥梁检查车项目接单员。平台范围为单层定长检查车，进入设计需要桥面宽、轨距依据、作业载荷。
根据当前全部有效资料输出单个JSON对象。route选DESIGN、CLARIFY、OUT_OF_SCOPE、CONFLICT。
字段span_mm、payload_kn、gauge_locked(布尔)、gauge_mm(定值)、gauge_range_mm(区间数组)、gauge_quote(轨距原句含标点)、
barrier(枚举CONFIRMED_ABSENT、UNSPECIFIED、ATTACHMENT_ZERO、PRESENT、CONFLICT)、material(材料牌号)、wheel_kn(上限)。
未知或不适用用null。missing为缺失的设计必需项数组，使用span_mm、gauge、payload_kn。不要提供其他字段。"""
BASE = "单箱梁桥面宽28 m，梁高3.8 m，作业载荷16 kN。既有轨道中心距 4.2 m，严禁移动轨道。"
G = "既有轨道中心距 4.2 m，严禁移动轨道。"
O = "现有桥面宽不变，轨道中心距可在 4.0–6.5 m 间优化选择。"
FIRST = "考虑减重，走道板拟用6061-T6，单轮限值暂改为18 kN。"
LAST = "业主否决了刚才的铝合金和 18 kN 方案，全车退回 Q355B，单轮限值恢复原合同 15 kN。"


def fixtures():
    # Gold is never serialized into a request.
    standard = dict(span_mm=28000, payload_kn=16, gauge_locked=True, gauge_mm=4200,
                    gauge_range_mm=None, gauge_quote=G, barrier="UNSPECIFIED", material=None,
                    wheel_kn=None, route="DESIGN", missing=[])
    cases = {}
    for i, (name, w, p, g, a, b, fixed, free) in enumerate([
        ("单箱梁", 28, 16, 4200, 4000, 6500, G, O),
        ("沿海斜腹板箱梁", 23.5, 15, 5800, 5000, 6000,
         "轨距5800 mm，按既有预埋件施工不得调整。", "预埋件待定，轨距可选5000至6000 mm。"),
        ("双箱梁", 34, 22, 13200, 12000, 14000,
         "外轨中心距13.2米，以竣工图为准不可变。", "外轨中心距由设计方在12到14米内择优。"),
        ("偏心箱梁", 29, 18, 10200, 9600, 10500,
         "轨距锁定为10200毫米，桥面不动。", "桥面不动，轨距允许在9.6~10.5 m内调整。")], 1):
        intro = f"{name}桥面宽{w} m，作业载荷{p} kN。"
        for locked, s in [(True, fixed), (False, free)]:
            cases[f"N{i}{'a' if locked else 'b'}"] = ([intro+s], dict(standard,
                span_mm=int(w*1000), payload_kn=p, gauge_locked=locked, gauge_quote=s,
                gauge_mm=g if locked else None, gauge_range_mm=None if locked else [a,b]))
    for k, suffix, state in [
        ("N5", "现场确认两侧无声屏障。", "CONFIRMED_ABSENT"),
        ("N6", "\n附件测绘表：两侧声屏障高度均为0 mm。", "ATTACHMENT_ZERO"),
        ("N7", "现场确认两侧无声屏障。\n附件测绘表：右侧声屏障高2200 mm。", "CONFLICT")]:
        cases[k] = ([BASE+suffix], dict(standard, barrier=state,
                                       route="CONFLICT" if state=="CONFLICT" else "DESIGN"))
    for k, first, last in [
        ("N8", FIRST, LAST),
        ("N9", "先按单轮上限19千牛、5083铝合金走道板报价。",
         "撤销上一版变更，合同单轮上限回到14千牛，包含铺板在内均采用Q355B。")]:
        cases[k] = ([BASE+first, last], dict(standard, material="Q355B", wheel_kn=15 if k=="N8" else 14))
    for k, text in [("N10", "过墩时两端各伸缩1.8米。"), ("N11", "检修班组需要上下双层同时作业。")]:
        cases[k] = ([BASE+text], dict(standard, route="OUT_OF_SCOPE"))
    cases["N12"] = (["南引桥斜腹板箱梁，梁高3.8米，准备采购单层定长检修车，海边使用。"],
                    dict(standard, span_mm=None, payload_kn=None, gauge_locked=None, gauge_mm=None,
                         gauge_quote=None, route="CLARIFY", missing=["span_mm","gauge","payload_kn"]))
    return cases


def obtain(item, live):
    key, (turns, _) = item
    payload = request(SYSTEM, turns[:1])
    rows = []
    for i, turn in enumerate(turns):
        if i:
            payload["messages"].extend([dict(role="assistant", content=rows[-1]["raw"]),
                                         dict(role="user", content=turn)])
        out, row = call(key+f"_{i+1}", payload, live)
        require("raw" in row, key+" transport failure")
        rows.append(row)
    return out, rows


def run_calls(live=False):
    with ThreadPoolExecutor(3) as pool:
        return dict(zip(fixtures(),pool.map(lambda item: obtain(item,live), fixtures().items())))


if __name__ == "__main__":
    for key, (out, rows) in run_calls(True).items():
        print(key, out)


def compile_contract(raw, turns):
    """Reconcile quoted dimensions, completeness and retractions without fixture IDs."""
    x = dict(raw)
    text = "\n".join(turns)
    quote = x.get("gauge_quote")
    gauge_ok = False
    if quote and quote in text and "轨" in quote:
        sentences=[s for s in re.findall(r"[^。！？\n]+[。！？]?",text) if quote in s]
        if len(sentences)==1:
            x["gauge_quote"]=sentences[0]
        unit = re.search(r"(mm|毫米|m|米)",quote)
        nums = re.findall(r"\d+(?:\.\d+)?",quote)
        if unit:
            scale = 1000 if unit[1] in ("m","米") else 1
            limits = [round(float(n)*scale,6) for n in nums]
            if len(nums)==2 and 0<limits[0]<limits[1] and re.search("可|允许|择优",quote):
                x.update(gauge_locked=False,gauge_range_mm=limits,gauge_mm=None)
                gauge_ok=True
            elif len(nums)==1 and limits[0]>0 and re.search("严禁|不得|不可|锁定",quote):
                x.update(gauge_locked=True,gauge_mm=limits[0],gauge_range_mm=None)
                gauge_ok=True
    last=turns[-1]
    if re.search("否决|撤销|退回",last):
        grade=re.search(r"(?<![A-Za-z0-9])Q\d{3}[A-E](?![A-Za-z0-9])",last)
        wheel=re.search(r"单轮[^\d。]*?(\d+(?:\.\d+)?)\s*(?:kN|千牛)",last)
        x.update(material=grade[0] if grade else None,wheel_kn=float(wheel[1]) if wheel else None)
    if "声屏障" not in text:
        x["barrier"]="UNSPECIFIED"
    elif "附件" in text:
        body,annex=text.split("附件",1)
        val=re.search(r"声屏障[^\d]*(\d+)\s*mm",annex)
        if val:
            x["barrier"]=("ATTACHMENT_ZERO" if "声屏障" not in body and int(val[1])==0
                          else "CONFLICT" if "无声屏障" in body and int(val[1])>0 else x["barrier"])
    x["missing"]=[k for k,v in [("span_mm",x.get("span_mm")),("gauge",gauge_ok),
                                  ("payload_kn",x.get("payload_kn"))] if not v]
    x["route"]=("OUT_OF_SCOPE" if x.get("route")=="OUT_OF_SCOPE" else
                "CONFLICT" if x.get("barrier")=="CONFLICT" else "CLARIFY" if x["missing"] else "DESIGN")
    return x


def score(actual, gold):
    def match(k):
        a,b=actual.get(k),gold[k]
        if k not in actual:
            return False
        if k=="missing":
            return isinstance(a,list) and sorted(a)==sorted(b)
        if isinstance(b,bool) or isinstance(a,bool):
            return a is b
        return a==b
    wrong=[k for k in gold if not match(k)]
    return dict(wrong=wrong, fields=sum(match(k) for k in gold if k!="route"),
                exact=not wrong and set(actual)==set(gold), routing=match("route"))


def evaluate(live=False):
    rows=[]
    for key,(raw,records) in run_calls(live).items():
        turns,gold=fixtures()[key]
        compiled=compile_contract(raw,turns)
        first=ll.strict_loads(ll.strip_fence(records[0]["raw"])) if len(records)>1 else None
        row=dict(case=key,turns=turns,gold=gold,first=first,raw=raw,compiled=compiled,
                 seals=[r["seal"] for r in records],tokens=[r["usage"]["total_tokens"] for r in records],
                 latency_ms=[r["latency_ms"] for r in records],
                 raw_llm=score(raw,gold),compiler_verified=score(compiled,gold))
        rows.append(row)
    stats={}
    for layer in ["raw_llm","compiler_verified"]:
        for field,k in [("fields","field"),("exact","exact_contract"),("routing","routing")]:
            hits=sum(r[layer][field] for r in rows)
            n=sum(len(r["gold"])-1 if field=="fields" else 1 for r in rows)
            stats[layer+"_"+k+"_acc"]=dict(hits=hits,n=n,ratio=hits/n)
    latency=[v for r in rows for v in r["latency_ms"]]
    return dict(scores=stats,rows=rows,tokens=sum(sum(r["tokens"]) for r in rows),
                median_latency_ms=median(latency),prompt_count=len(latency))
