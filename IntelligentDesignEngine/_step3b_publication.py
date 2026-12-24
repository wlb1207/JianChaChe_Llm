"""Sealed Step 3B observations, paired inference and publication graphics."""
from __future__ import annotations
import os
from collections import Counter
from itertools import product
from statistics import mean
from . import step3_stats as stats
from .step3b_runner import (ROOT, RUN, ll, SIX, CAD_NAME, check_safe, check_baseline,
    schedule, tag, matrix, native_summary, settings, context_for, reconstruct, native_result, cad_export, double_smoke)
from .step3b_blind_bench import blind_digest, compare_routes, AXES, PREFERENCES
from .step3b_visual_critic import geometric_review, negative_control
from .step3b_physics import summarize_mechanisms
from ._step2b_fem import require

DOC = ROOT/"docs"
REPORT = DOC/"wave5_step3b_agent_report.md"
EVIDENCE = DOC/"wave5_step3b_agent_evidence.json"
FIG = ["fig_wave5_step3b_"+s for s in ("tool_agent_ablation","causal_memory_and_pareto","mechanism_and_visual_audit")]
BRIDGES = (*SIX,"H1","H2")
ARMS = ("B0","B1","B2","B3","direct","cold","warm")
LABEL = dict(B0="B0",B1="B1",B2="B2",B3="B3-NoTool",direct="B1-Direct",cold="B4-Cold",warm="B4-Warm")
METRICS = ("direct1","direct3","tools","submissions","seconds","tokens")


def read(path):
    require(path.absolute()==path.resolve(), "redirected record")
    return ll.strict_loads(path.read_text("utf8"))


def trial_data(unit,d,transcripts):
    key=tag(unit)
    arm,case,i=unit
    trace=d["agent_trace"]
    proposals=[x for x in trace if x["action"]=="submit_verified_proposal"]
    calls=[transcripts[f"{key}_{j:02}"] for j in range(1,len(trace)+1)]
    require([x["seal"] for x in calls]==d["transcript_seals"] and len(trace)<=8
            and len(proposals)<=3 and d["steps"]==len(trace),"trace or budget mismatch")
    errors=sum(x["action"]=="schema_error" for x in trace)
    failcodes=Counter(code for x in trace for code in
                      sorted({v["code"] for v in x["observation"].get("violations",[])}))
    locks=settings(unit)[1]
    route=d.get("delivery_route")
    if locks and route:
        design=route["design"]
        for g,m in locks.get("materials",{}).items():
            require(design["materials"][g]==m,"material drift")
        if "chord_mm" in locks:
            require(all(list(design["sections"][g])==locks["chord_mm"] for g in
                        ("upper_chord","lower_chord")),"section drift")
    return dict(arm=arm,case=case,repeat=i,direct1=bool(d["passed"] and len(proposals)==1),
        direct3=d["passed"],calls=len(trace),tools=0 if arm=="direct" else len(trace)-errors,
        submissions=d["submissions"],schema_errors=errors,failcodes=dict(failcodes),
        injections=sum(bool(h.get("injected")) for h in trace),locks=locks,
        seconds=sum(x["latency_ms"] for x in calls)/1000,
        tokens=sum(x["usage"]["total_tokens"] for x in calls) if all(x["usage"] for x in calls) else None,
        pending=d.get("pending"),design=route and route["design"],trace_sha256=ll.digest(d),
        actions=[x["action"] for x in trace],transcript_seals=d["transcript_seals"],engineering_release=False)


def spread(xs):
    a=list(xs)
    return dict(mean=mean(a),low=min(a),high=max(a),values=a)


def paired_changes(groups,k):
    differences=[sum((1 if a=="warm" else -1)*r[k] for a in ("warm","cold")
                     for r in groups[a] if r["case"]==c)/3 for c in SIX]
    null=[abs(sum(x*s for x,s in zip(differences,t))) for t in product((-1,1),repeat=len(SIX))]
    return dict(by_task=differences,delta=mean(differences),
                two_sided=sum(x>=abs(sum(differences))-1e-10 for x in null)/len(null))


def analysis(trials):
    old=read(DOC/"wave5_step3_benchmark_evidence.json")
    seal=old.pop("evidence_sha256")
    require(seal==ll.digest(old),"historical evidence changed")
    groups={}
    summary={}
    for arm in ARMS:
        source=old["observations"] if arm.startswith("B") else list(trials.values())
        rows=groups[arm]=[r for r in source if r["arm"]==arm and r["case"] in SIX]
        require(len(rows)==18,"unbalanced panel")
        summary[arm]={k:spread(mean(float(r[k]) for r in rows if r["repeat"]==i) for i in (1,2,3))
                      for k in METRICS if all(r.get(k) is not None for r in rows)}
        for k in METRICS[:2]:
            summary[arm][k].update(stats.rate(sum(r[k] for r in rows),18))
        summary[arm]["tasks"]={c:[int(r["direct3"]) for r in sorted(rows,key=lambda x:x["repeat"])
                                  if r["case"]==c] for c in SIX}
    pairs={a+"_vs_"+b:{k:stats.compare(groups[a],groups[b],k) for k in METRICS[:2]}
           for a,b in [*(("cold",x) for x in ARMS[:5]),("warm","cold")]}
    return dict(historical_sha256=seal,summary=summary,paired=pairs,changes={
        k:paired_changes(groups,k) for k in METRICS if all(k in summary[a] for a in ("warm","cold"))})


def transcripts_for(rows):
    tx={}
    for key,d in rows.items():
        for j,seal in enumerate(d["transcript_seals"],1):
            name=f"{key}_{j:02}"
            r=read(RUN/"transcripts"/(name+".json"))
            check_safe(r)
            require(r["seal"]==seal and r["call_id"]==name and r["request"]["stream"] is True
                    and r["request"]["model"]==ll.MODEL,"wire mismatch")
            tx[name]=r
    return tx


def audit_one(unit,row,p17=False,live=False):
    report,out=native_result(unit,row,live=live,p17=p17)
    out["mechanism"]=summarize_mechanisms({unit[1]:report})["rows"][0]
    return out


def checkpoint(unit,p17=False):
    """Stage a freshly read native audit during a long publication run."""
    row=read(RUN/"agent_trace"/(tag(unit)+".json"))
    print("checking",tag(unit),p17,flush=True)
    data=audit_one(unit,row,p17,True)
    check_safe(data)
    print(data["receipt"]["case_id"],data["passed"],[x["code"] for x in data["violations"]][:4],flush=True)
    file=RUN/("checked_"+tag(unit)+("_p17" if p17 else "")+".json")
    if not file.exists():
        ll.write_atomic(file,ll.encode(data))
    require(file.read_bytes()==ll.encode(data),"checkpoint drift")


def route_analysis(native):
    from .step3b_tools import EngineeringTools
    tools=EngineeringTools(context_for("L4_01"))
    routes=[]
    keys={}
    for label in ("经济快交","L4_01","截面锁"):
        entry=native[label]
        local=tools.run_fast_diagnosis(entry["design"])
        require(local["passed"] and entry["passed"],"ineligible comparison")
        identity=local["skeleton_sha256"]
        keys[identity]=label
        routes.append(dict(skeleton_sha256=identity,contract_sha256=local["contract_sha256"],
                      passed=True,violations=[],objectives=entry["objectives"]))
    return dict(labels=keys,weights=PREFERENCES,comparisons={
        label:compare_routes(routes,dict(zip(AXES,[x/100 for x in weights])))
        for label,weights in PREFERENCES.items()},engineering_release=False)


def selection(rows):
    chosen={}
    for c in BRIDGES:
        attempts=[("cold",c,i) for i in ((1,) if c.startswith("H") else (1,2,3))]
        # Failed cases remain failures. For physics only, take the first trial with
        # a substantive final submission that reached the 11-case screen.
        eligible=[u for u in attempts if rows[tag(u)]["passed"]]
        reviewed=[u for u in attempts if any(x["action"]=="submit_verified_proposal"
                  and "skeleton_sha256" in x["observation"] for x in rows[tag(u)]["agent_trace"])]
        chosen[c]=(eligible or reviewed)[0]
    chosen.update(材料锁=("material","L2_02",2),P17=chosen["L4_01"],经济快交=("preference","L4_01",1),截面锁=("lock","L4_01",1))
    return chosen


def mechanism(native):
    rows=[native[c]["mechanism"] for c in BRIDGES]
    transitions=[]
    for a,b in zip(rows,rows[1:]):
        x,y=a["lc2_sene_pct"],b["lc2_sene_pct"]
        transitions.append(dict(before=a["bridge"],after=b["bridge"],
            delta_pct_points={g:y.get(g,0)-x.get(g,0) for g in sorted(x.keys()|y.keys())}))
    return dict(rows=rows,transitions=transitions,engineering_release=False)


def build(rows,*,live=False,staged=False):
    units={tag(u):u for group in schedule() for u in group}
    require(units.keys()==rows.keys(),"missing units")
    tx=transcripts_for(rows)
    require({p.stem for p in (RUN/"transcripts").glob("*.json")}==
            set(tx)|{"smoke_text","smoke_vision"},"unindexed transcript")
    trials={k:trial_data(u,rows[k],tx) for k,u in units.items()}
    audit={}
    for key,u in units.items():
        if u[0]!="direct" and rows[key]["passed"]:
            sk,_,_=reconstruct(u,rows[key])
            audit[key]=geometric_review(sk)
            require(audit[key]["passed"],"unexpected visual rejection")
    chosen=selection(rows)
    base=chosen["L4_01"]
    sk,_,_=reconstruct(base,rows[tag(base)])
    negative=negative_control(sk)
    negative_audit=geometric_review(negative)
    require(not negative_audit["passed"],"negative unexpectedly accepted")
    native={}
    for label,u in chosen.items():
        print("audit",label,tag(u),flush=True)
        if staged:
            path=RUN/("checked_"+tag(u)+("_p17" if label=="P17" else "")+".json")
            out=read(path)
        else:
            out=audit_one(u,rows[tag(u)],label=="P17",live)
        require(out["source"]==tag(u) and out["accepted_online"]==rows[tag(u)]["passed"]
                and out["badge"]=="ANSYS_VERIFIED","native attribution drift")
        native[label]=out
    native["移轨敏感性"]=rail_sensitivity(rows["l3_L3_02_3"],live=live,staged=staged)
    smoke=double_smoke()
    smoke.update(observed=ll.strict_loads(read(RUN/"transcripts/smoke_vision.json")["raw"])["colors"])
    data=dict(engineering_release=False,model=ll.MODEL,blind_sha256=blind_digest(),smoke=smoke,
              trials=trials,stats=analysis(trials),wire=stats.telemetry(list(tx.values())),
              visual=dict(positives=audit,negative=negative_audit,parent=tag(base),
                          negative_sha256=negative.skeleton_sha256,engineering_release=False),
              native=native,mechanism=mechanism(native),pareto=route_analysis(native),
              cad=cad_export(sk,live=live))
    check_safe(data)
    return data


def rail_sensitivity(original,*,live=False,staged=False):
    """Post hoc engineering control. The negotiation and its failure remain immutable."""
    from copy import deepcopy
    from .step3b_tools import EngineeringTools
    from .skeleton_model import build_skeleton
    from .step3b_physics import native_batch,review_v3b
    h=original["agent_trace"][-1]
    require(h["action"]=="probe_relaxation" and not original["passed"],"expected failed probe")
    args=deepcopy(h["arguments"])
    tools=EngineeringTools(context_for("L3_02"))
    changes=h["observation"]["changes"]
    edits=dict(upper_chord=[80,100,5],lower_chord=[80,100,5],vertical_web=[40,40,4],
               diag_web=[40,40,4],guardrail=[30,30,3],tower=[50,50,4])
    spec=args["candidate_value"]["spec"]
    spec["sections"].update(edits)
    check=tools.probe_relaxation(**args)
    require(check["passed"] and check["changes"]==changes,"rail sensitivity drift")
    revised=tools.proposed_context(changes).compiled
    sk=build_skeleton(revised.contract,spec)
    require(sk.skeleton_sha256==check["skeleton_sha256"],"rail design mismatch")
    file=RUN/"checked_rail_sensitivity.json"
    if staged:
        return read(file)
    report=native_batch(sk,revised.contract,live=live)
    verdict=review_v3b(sk,report,revised.contract,revised.receipt,None)
    out=native_summary(report,sk,verdict,"l3_L3_02_3",False)
    out.update(attribution="POST_HOC_SECTION_STUDY",approval="PENDING_APPROVAL",changes=changes,
               section_edits=edits,original_violations=h["observation"]["violations"],
               geometric_review=geometric_review(sk),probe=check)
    check_safe(out)
    if live and not file.exists():
        ll.write_atomic(file,ll.encode(out))
    return out


BLUE,ORANGE,TEAL,INK="#285A87","#B54822","#007666","#1E3245"
ROUTES=("经济快交","L4_01","截面锁")
SHORT=("经济组","冷启动","截面锁")
P17_FIELDS=("mass_kg","wheel_max_kn","kq","f1_hz","max_usum_mm","shoulder")
P17_NAMES=("质量 / kg","轮压 / kN","Kq","基频 / Hz","位移 / mm","肩部 / mm")


def p17_pairs(n):
    def items(x):
        m=n[x]["metrics"]
        return [m[k] for k in P17_FIELDS[:-1]]+[m["clearance"]["shoulder_portal_clearance"]]
    return list(zip(items("L4_01"),items("P17")))


def grid(titles):
    from matplotlib import pyplot as plt
    fig,ax=plt.subplots(2,2,figsize=(8.6,6))
    fig.subplots_adjust(left=.131,right=.973,bottom=.104,top=.90,wspace=.46,hspace=.57)
    for letter,a,title in zip("abcd",ax.flat,titles):
        a.text(-.31,1.17,letter,transform=a.transAxes,fontsize=13,weight="bold",color=INK)
        a.text(-.17,1.17,title,transform=a.transAxes,weight="bold",fontsize=10,color=INK)
        a.tick_params(length=0,pad=5)
        a.set_axisbelow(True)
        a.grid(axis="x",color="#DEE6ED",lw=.65)
        for spine in a.spines.values():
            spine.set_visible(False)
    return fig,ax.flat


def ranges(ax,labels,sets,unit="通过率 / %",percent=True):
    for j,(name,values,color) in enumerate(sets):
        for i,x in enumerate(values):
            y=i+(j-.5*(len(sets)-1))*.32
            v=spread(x)
            ax.hlines(y,v["low"],v["high"],lw=1.6,color=color)
            ax.plot([v["low"],v["high"]],[y,y],"|",ms=5,color=color)
            ax.plot(v["mean"],y,marker="os"[j],ms=5.5,color=color,mec="white",mew=.55,
                    linestyle="none",label=name if not i else None)
    ax.set_yticks(range(len(labels)),labels)
    ax.set_ylim(len(labels)-.46,-.57)
    if percent:
        ax.set_xlim(-5,105)
        ax.set_xticks([0,25,50,75,100])
    ax.set_xlabel(unit,labelpad=4)
    if len(sets)>1:
        ax.legend(loc="lower center",bbox_to_anchor=(.5,.987),ncol=2,frameon=False,
                  borderaxespad=0,handletextpad=.2,columnspacing=1.2,fontsize=8)


def cells(ax,x,y,values,labels,maximum,*,threshold=None):
    from matplotlib.colors import LinearSegmentedColormap
    cmap=LinearSegmentedColormap.from_list("bluegreen",["#F0F5F7","#ACD7D4","#086776","#153F62"])
    ax.grid(False)
    ax.imshow(values,vmin=0,vmax=maximum,cmap=cmap,aspect="auto",interpolation="none")
    ax.set_xticks(range(len(x)),x)
    ax.set_yticks(range(len(y)),y)
    for i,row in enumerate(values):
        for j,v in enumerate(row):
            ax.text(j,i,labels[i][j],ha="center",va="center",fontsize=8.3,
                    color="white" if v>maximum*.54 else INK)
    ax.hlines([i+.5 for i in range(len(y)-1)],-.5,len(x)-.5,color="white",lw=1)
    ax.vlines([i+.5 for i in range(len(x)-1)],-.5,len(y)-.5,color="white",lw=1)


def ablation(d):
    fig,(a,b,c,e)=grid(["五级消融及单轮基线","按题比较三次提交内通过率",
                       "协商与锁定复解","冻结盲题的原生复核"])
    s=d["stats"]["summary"]
    arms=("B0","B1","direct","B2","B3","cold")
    ranges(a,[LABEL[k] for k in arms],[(name,[[100*z for z in s[x][m]["values"]] for x in arms],color)
                for m,name,color in (("direct1","Pass@1",BLUE),("direct3","Pass@3",ORANGE))])
    ranges(b,SIX,[(LABEL[k],[[100*z for z in s[k]["tasks"][q]] for q in SIX],color)
                   for k,color in (("B3",BLUE),("cold",ORANGE))])
    labels,groups=[],[]
    for key,text,items in (("l3","协商",("L3_01","L3_02")),("lock","截面",SIX[4:]),
                           ("material","材料",("L4_01","L2_02"))):
        for q in items:
            labels.append(q+" "+text)
            groups.append([100*d["trials"][tag((key,q,i))]["direct3"] for i in range(1,4)])
    ranges(c,labels,[("",groups,TEAL)],"成功率 / %")
    m=[d["native"][k]["metrics"] for k in ("H1","H2")]
    vals=[[100*x["wheel_max_kn"]/l,100*x["stress_utilization"],100*x["buckling_utilization"]]
          for x,l in zip(m,(22,38))]
    cells(e,["轮压","应力","屈曲"],["H1","H2"],vals,[[f"{v:.1f}%" for v in row] for row in vals],100)
    e.set_xlabel("各项占上限比例",labelpad=5)
    return fig


def memory_plot(d):
    fig,(a,b,c,e)=grid(["逐题实际工具调用","逐题模型请求累计耗时","同桥三路线的制造费与轮压","偏好加权损失与路线取舍"])
    for ax,key,unit in ((a,"tools","工具步数"),(b,"seconds","累计耗时 / s")):
        ranges(ax,SIX,[(LABEL[x],[[d["trials"][tag((x,q,i))][key] for i in (1,2,3)] for q in SIX],color)
                       for x,color in (("cold",BLUE),("warm",ORANGE))],unit,False)
    a.set_xlim(0,8.4)
    a.set_xticks([0,2,4,6,8])
    b.set_xlim(left=0)
    for i,k in enumerate(ROUTES):
        m=d["native"][k]["metrics"]
        x,y=m["fabrication_rmb"]/10000,m["wheel_max_kn"]
        c.scatter(x,y,s=52,color=(ORANGE,BLUE,TEAL)[i],marker="osD"[i])
        c.annotate(SHORT[i],(x,y),xytext=(-8 if i else 8,0),textcoords="offset points",
                   ha="right" if i else "left",va="center",color=INK)
    c.grid(False)
    c.margins(x=.28,y=.18)
    c.set_xlabel("制造费 / 万元")
    c.set_ylabel("最大轮压 / kN")
    vals=[[r["score"] for r in d["pareto"]["comparisons"][k]["routes"]] for k in PREFERENCES]
    cells(e,SHORT,["经济快交","刚度安全","低轮压"],[[int(v==min(row)) for v in row] for row in vals],
          [[f"{v:.3f}" for v in row] for row in vals],1)
    e.set_xlabel("深色为行内最小值",labelpad=5)
    return fig


def energy(row,key):
    x=row[key]
    return [x.get("upper_chord",0),x.get("lower_chord",0),
            sum(x.get(g,0) for g in ("diag_web","vertical_web","k_brace","x_brace")),
            x.get("portal_frame",0),x.get("transverse_tie",0)]


GOV={"frequency":"频率","clearance":"净距","wheel":"轮压"}


def mechanisms_plot(d):
    fig,(a,b,c,e)=grid(["LC2 应变能占比 / %","主控项与一阶模态能量占比 / %",
                        "踏步等效质量的影响","多视图构型检查通过数"])
    rows=d["mechanism"]["rows"]
    for ax,key in ((a,"lc2_sene_pct"),(b,"modal_pct")):
        vals=[energy(x,key) for x in rows]
        y=[x["bridge"]+(" · "+GOV[x["controlling"]] if ax is b else "") for x in rows]
        cells(ax,["上弦","下弦","腹撑","门架","横联"],y,vals,
              [[f"{v:.1f}" for v in row] for row in vals],max(50,max(map(max,vals))))
    vals=[100*(v/u-1) for u,v in p17_pairs(d["native"])]
    c.grid(False)
    c.axvline(0,color="#96A5B4",lw=.85)
    for i,v in enumerate(vals):
        if abs(v)<1e-9:
            v=0
        color=ORANGE if v<0 else BLUE
        c.plot([0,v],[i,i],color=color,lw=1.6)
        c.scatter(v,i,s=24,color=color)
        c.text(v+(.32 if v>=0 else -.32),i,f"{v:+.2f}" if v else "0.00",
               va="center",ha="left" if v>=0 else "right",fontsize=8.2)
    c.set_xlim(-5.5,7)
    c.set_ylim(5.5,-.55)
    c.set_yticks(range(6),["整车质量","单轮轮压","抗倾覆 Kq","一阶基频","最大位移","肩部净距"])
    c.set_xlabel("相对无踏步基准的变化 / %")
    positive=list(d["visual"]["positives"].values())
    keys=("lower_deck","portal_within_shoulder","towers_complete","passage_clear")
    vals=[[sum(int(v["checks"][k]) for v in g) for k in keys] for g in
          ([d["visual"]["negative"]],positive)]
    cells(e,["下承","门架","端塔","通道"],["负对照","B4 终案"],vals,
          [[f"{v}/{n}" for v in row] for n,row in zip((1,len(positive)),vals)],len(positive))
    e.set_xlabel("按试验单元计数，负对照为缺陷重建")
    return fig


def figures(data):
    import sys
    from pathlib import Path
    import matplotlib as mpl
    mpl.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.font_manager import findfont
    from matplotlib.ft2font import FT2Font
    qa=RUN/"qa"
    qa.mkdir(exist_ok=True)
    sys.path.insert(0,str(Path.home()/".codex/skills/nature-figure/scripts"))
    from audit_panel_alignment import require_matplotlib_panel_alignment
    font="Microsoft YaHei"
    require(0x4E0A in FT2Font(findfont(font,fallback_to_default=False)).get_charmap(),"missing CJK font")
    mpl.rcParams.update({"font.family":"sans-serif","font.sans-serif":[font,"Arial"],"font.size":9,"text.color":INK,"axes.labelcolor":INK,
        "xtick.color":INK,"ytick.color":INK,"axes.unicode_minus":False,"xtick.labelsize":8.3,
        "ytick.labelsize":8.3,"svg.fonttype":"none","svg.hashsalt":"step3b","pdf.fonttype":42,
        "savefig.dpi":300,"savefig.facecolor":"white"})
    for i,plot in enumerate((ablation,memory_plot,mechanisms_plot)):
        fig=plot(data)
        fig.canvas.draw()
        alignment=require_matplotlib_panel_alignment(fig,require_panel_labels=True)
        alignment["engineering_release"]=False
        check_safe(alignment)
        (qa/f"panels{i}.json").write_bytes(ll.encode(alignment))
        fig.savefig(qa/f"panel{i}.pdf",metadata={"CreationDate":None})
        fig.savefig(DOC/(FIG[i]+".svg"),metadata={"Date":None,"Description":"engineering_release=false"})
        fig.savefig(DOC/(FIG[i]+".png"),dpi=300,metadata={"Description":"engineering_release=false"})
        plt.close(fig)


def manifest():
    from .step3b_runner import _PATH
    import re
    paths=[REPORT,DOC/"cad_step"/CAD_NAME]+[DOC/(k+"."+ext) for k in FIG for ext in ("svg","png")]
    files={}
    for path in paths:
        require(path.resolve()==path.absolute(),"redirected publication")
        raw=path.read_bytes()
        if path.suffix in (".svg",".md",".step"):
            ll.check_public(raw)
            text=raw.decode("utf8")
            require(not _PATH.search(text),"local path in publication")
            if path.suffix==".svg":
                require("<text" in text,"editable text missing")
        else:
            from PIL import Image
            with Image.open(path) as pic:
                require(min(pic.info["dpi"])>=299.9,"insufficient resolution")
                check_safe({k:str(v) for k,v in pic.info.items()})
                pic.verify()
        files[path.relative_to(ROOT).as_posix()]=ll.sha(raw.replace(b"\r\n",b"\n") if path.suffix in (".md",".svg") else raw)
    return files


def publish(data):
    check_baseline()
    check_safe(data)
    figures(data)
    text=report(data)
    check_safe(text)
    REPORT.write_bytes(text.encode())
    body=dict(data,files_sha256=manifest())
    EVIDENCE.write_bytes(ll.encode(dict(body,evidence_sha256=ll.digest(body))))
    check_baseline()


def execute(*,live=False):
    from unittest.mock import patch
    from contextlib import ExitStack
    with ExitStack() as guards:
        if not live:
            for name in ("resolve_credential","transmit","_post"):
                guards.enter_context(patch.object(ll,name,side_effect=AssertionError("network disabled")))
        data=build(matrix(live=live),live=live)
    if live:
        publish(data)
    frozen=read(EVIDENCE)
    check_safe(frozen)
    seal=frozen.pop("evidence_sha256")
    require(ll.digest(frozen)==seal and frozen.pop("files_sha256")==manifest(),"publication digest mismatch")
    require(ll.encode(data)==ll.encode(frozen),"replayed results differ")
    check_baseline()
    return dict(status="PASS",mode="live" if live else "offline",evidence_sha256=seal,
                trials=len(data["trials"]),transcripts=data["wire"]["completed"],
                native=len(data["native"]),pending=sum(r["archive"]["pending"] for r in data["native"].values()),
                engineering_release=False)


def report(d):
    lines=[]
    def p(t):
        lines.extend([t,""])
    def table(header,rows):
        lines.append("|"+"|".join(header.split())+"|")
        lines.append("|"+"---|"*len(header.split()))
        for row in rows:
            require(len(row)==len(header.split()),"column count")
            lines.append("|"+"|".join(str(x) for x in row)+"|")
        lines.append("")
    trials=d["trials"]
    w=d["wire"]
    n=d["native"]
    s=d["stats"]["summary"]
    p("# 桥梁检查车工具智能体的配对试验与原生复核")
    p("## 1　研究设计与主要结果")
    p("在六道设计题的 18 次试验中，B4-Cold 与 B4-Warm 均有 6 次通过，B3-NoTool 有 4 次通过。"
      "工具组的点估计提高 11.1 个百分点，双侧精确检验未显示显著差异。冷、暖启动的总体比例相同，"
      "病根记忆没有缩短平均请求时间。两道冻结盲题均通过，六次冲突协商均未生成自主可行的待批提案。")
    p(f"模型 {d['model']} 采用流式接口。共 {len(trials)} 个在线试验单元，封存 {w['completed']} 份完整 SSE 回执，"
      f"累计 {w['token_totals']['total_tokens']:,} Token。输入 {w['token_totals']['prompt_tokens']:,}，"
      f"输出 {w['token_totals']['completion_tokens']:,}。Warm 的 L2_01 第 1 遍、Cold 的 L4_02 第 1 次与低轮压偏好"
      "各发生一次未形成完整回执的传输中断，按原请求断点续跑。耗时为各完整回执延迟之和，不含中断等待、工具计算和求解。"
      "回执数不代表底层连接总次数。")
    p("历史四组沿用 Step 3 封存判定。B0 为规则输出，B1-Direct 综合原文、断面附件及离散目录单次提交。"
      "B4-PureAgent 不调用兜底器，最多 8 步、3 次提交，格式错误消耗步骤。Pass@1 指首份实质提交通过，"
      "允许提交前诊断，Pass@3 指预算内通过。单轮组两列共用一次结果。无有效提交计失败。"
      "历史判官与本次四项修正存在版本差异，跨组结果不能单独识别工具的因果效应。")
    p("## 2　消融与小样本不确定性")
    def pct(x):
        lo,hi=x["ci95"]
        return f"{x['k']}/{x['n']}　{x['p']:.1%} [{100*lo:.1f}, {100*hi:.1f}]"
    table("组别 Pass@1及Wilson区间(%) Pass@3及Wilson区间(%) 三遍通过数",
          [(LABEL[a],pct(s[a]["direct1"]),pct(s[a]["direct3"]),"/".join(str(round(v*6)) for v in s[a]["direct3"]["values"])) for a in ARMS])
    table("桥型 "+" ".join(LABEL[a] for a in ARMS),[(q,*[f"{sum(s[a]['tasks'][q])}/3" for a in ARMS]) for q in SIX])
    p("区间为 Wilson 95% 区间。按题与重复序号配对，Fisher 为独立列联表参照，McNemar 仅使用不一致对。"
      "三次重复共享题目，另按题聚合差值并遍历 64 种符号翻转。下表均为双侧原始 p 值，多重比较仅作探索。")
    pairs=[]
    for pair,test in d["stats"]["paired"].items():
        left,right=pair.split("_vs_")
        for k in METRICS[:2]:
            v=test[k]
            pairs.append((LABEL[left]+" / "+LABEL[right],"@"+k[-1],v["left_only"],v["right_only"],
                          *[f"{v[x]:.5f}" for x in ("fisher","mcnemar","task_block_signflip_p")]))
    table("比较 指标 仅左 仅右 Fisher McNemar 题块翻转",pairs)
    p(f"![工具消融、冲突及盲测]({FIG[0]}.png)")
    p("图 1　点为三遍均值，横线为实测最小值至最大值。逐题二值结果的范围可能覆盖 0 至 100%。盲测每题一次。")
    p("## 3　病根记忆与复解")
    p("每遍按 L1_01、L1_02、L2_01、L2_02、L4_01、L4_02 顺序从空库开始，仅从验证轨迹学习。"
      f"Warm 有 {sum(r['injections'] for r in trials.values())} 个有效动作收到同类病根建议。"
      "L1_01 的首题差异发生在尚无跨题经验时，不能归因于迁移。")
    def span(x):
        return f"{x['mean']:.2f} [{x['low']:.2f}, {x['high']:.2f}]"
    table("单题均值及三遍范围 Cold Warm 暖减冷 题块翻转p",
          [(name,span(s["cold"][k]),span(s["warm"][k]),f"{v['delta']:+.3f}",f"{v['two_sided']:.5f}")
           for k,name in zip(METRICS,("Pass@1","Pass@3","有效工具步","提交数","请求耗时/s","Token"))
           for v in [d["stats"]["changes"][k]]])
    def count(a,q):
        rows=[r for r in trials.values() if r["case"]==q and r["arm"]==a]
        return f"{sum(x['direct3'] for x in rows)}/{len(rows)}"
    table("任务 约束或探测 在线通过",[(q,label,count(a,q)) for a,q,label in (
            ("lock","L4_01","双弦 100×100×6 mm"),("lock","L4_02","双弦 80×100×6 mm"),
            ("material","L4_01","双弦 Q460C"),("material","L2_02","端塔及护栏 Q355B"),
            ("l3","L3_01","换材与轮组"),("l3","L3_02","移轨与轮组"))])
    p("实际锁值在终案设计中复核。L2_02 材料锁第 2 次快筛通过，原生基频 1.5117 Hz，"
      "进入 1.5–3.0 Hz 避让带，保留为快筛假阳性。")
    p("### 协商后的独立截面敏感性")
    p("L3_02 第 3 次第 8 步提出轨距 7000 mm、8 轮。其原案质量超出 360.73 kg，黏着不足 0.722 kN。"
      "固定模型提出的移轨与轮数组合，事后将上下弦改为 80×100×5，竖腹杆、斜腹杆改为 40×40×4，"
      "护栏改为 30×30×3，端塔改为 50×50×4，尺寸均为 mm。调整后通过原生复核。"
      "该独立工程算例只说明此协商组合存在可行截面，未获移轨审批，未计入模型成功数。")
    p("## 4　同桥偏好与三路线比选")
    table("原始偏好 单次在线结果 末步未过项",[(k,"通过" if r["direct3"] else "未通过",
         "、".join(sorted({x["code"] for x in read(RUN/"agent_trace"/(tag(("preference","L4_01",i))+".json"))["agent_trace"][-1]["observation"].get("violations",[])})) or "—")
         for i,k in enumerate(PREFERENCES,1) for r in [trials[tag(("preference","L4_01",i))]]])
    p("原始三偏好只有经济组产生可行终案。另取同桥冷启动与首个截面锁通过案，复核相同硬约束，"
      "按原生七项目标损失比较。三案在这三个候选中均非支配，权重最低损失决定推荐。"
      "该事后比选与独立偏好生成试验分开统计。")
    table("路线 来源 成本 交期 质量 刚度 抗倾覆 轮压 越障",[(name,n[k]["source"],*[f"{n[k]['objectives'][a]:.3f}" for a in AXES])
         for k,name in zip(ROUTES,SHORT)])
    table("偏好 七项权重(%) 经济组 冷启动 截面锁 选取",[(k,"/".join(map(str,PREFERENCES[k])),
        *[f"{x['score']:.4f}" for x in v["routes"]],d["pareto"]["labels"][v["recommended"]])
        for k in PREFERENCES for v in [d["pareto"]["comparisons"][k]]])
    p("经济组的交期与成本损失较低，刚度安全权重下也以较小差值胜出。冷启动抗倾覆表现较好，"
      "成本和质量削弱综合排序。截面锁组最大轮压最低，在护桥偏好下抵消成本与交期劣势。")
    p(f"![记忆与同桥路线]({FIG[1]}.png)")
    p("图 2　工具步扣除格式错误，耗时包含已封存的格式错误请求。前两图为均值和实测范围，后两图展示单案实测点及重加权结果。")
    return finish_report(d,p,table,lines)


def finish_report(d,p,table,lines):
    n=d["native"]
    receipts=[r["receipt"] for r in n.values()]
    def peak(key):
        return max(r[key] for r in receipts)
    p("## 5　ANSYS 18.0 原生复核")
    p(f"{len(n)} 批采用 11 个静力工况、LC2 预应力与六阶模态。全部日志为 0 ERROR、0 WARNING。"
      f"最大力残差 {peak('max_force_residual_n'):.6f} N，最大矩残差 {peak('max_moment_residual_nmm'):.6f} N·mm。"
      f"ETABLE SENE 与 RST 单元能量的最大相对 L1 差为 {peak('sene_max_relative_l1'):.3g}。"
      f"归档并读回 {sum(len(x['archive']['files']) for x in n.values())} 个大型文件，批内待归档数为零。"
      "ANSYS_VERIFIED 表示完成原生验真，约束判断另列。LC10 按合同横坡计算，3% 敏感性单列于证据。")
    p("各题选择按重复号排序的首个 Cold 通过案。L2_02 和 L4_02 均无通过案，取最早有完整物理提交的试验做失效复核。"
      "H1 为城市高架窄底限载箱梁，H2 为宽幅非对称带障碍 X 撑箱梁。两题冻结摘要一致，各独立试验一次。")
    table("标识 来源 质量/kg 轮压/kN Kq 基频/Hz 最大位移/mm 横坡/% 判定",
          [(k,x["source"],*[f"{m[q]:.3f}" for q in ("mass_kg","wheel_max_kn","kq","f1_hz","max_usum_mm","checked_crossfall_pct")],
            "通过" if x["passed"] else "、".join(sorted({y["code"] for y in x["violations"]}))) for k,x in n.items() for m in [x["metrics"]]])
    p("### 载荷路径与主控迁移")
    p("按固定桥型顺序列示最小裕度项目、报告控制工况、LC2 各组应变能占比及一阶模态门架占比。腹撑合并竖腹、斜腹和 K/X 撑。"
      "表中省略塔、护栏和板等组，未重新归一。模态频率由预应力求解得到，表中的静力工况不代表模态载荷。")
    table("桥型 主控 工况 上弦% 下弦% 腹撑% 门架% 横联% 模态门架%",
          [(r["bridge"],GOV[r["controlling"]],r["governing_case"],*[f"{x:.2f}" for x in energy(r,"lc2_sene_pct")],
            f"{r['modal_pct']['portal_frame']:.2f}") for r in d["mechanism"]["rows"]])
    p("L1_01 到 L1_02 的上弦份额从 25.8% 增至 36.5%，主控仍为净距。L2_01 的一阶模态能量有 53.5% 集中于门架，"
      "主控转向频率。L2_02 轮压超过 36 kN 上限，同时频率落入避让带。L4_01 的上、下弦合计约 71%，L4_02 门架静力份额仅约 2%，"
      "一阶模态却约占 55%，提示仅按静力能量减薄门架可能损失频率裕度。H1 与 H2 分别由频率、净距控制。"
      "截面、桥型和荷载同时变化，组间迁移为描述性观察。")
    p("### P17 等效踏步")
    p("将左 26 级与右 31 级共 609.136 kg 分配至斜臂走道板节点，只计附加质量。肩部初始净距为 153.000 mm，"
      "由 LC5 控制，受载后两案在六位小数内一致。这里的动态净距取 11 工况位移包络。")
    table("量纲 基准 含P17 变化",[(name.replace(" ",""),f"{x:.6f}",f"{y:.6f}",f"{y-x:.6f}" if abs(y-x)>1e-9 else "0.000000")
         for name,(x,y) in zip(P17_NAMES,p17_pairs(n))])
    p("踏步使抗倾覆系数提高，轮压和最大位移同步增加。一阶频率从 3.1121 Hz 降至 3.0344 Hz，距离避让带上界仅 0.0344 Hz，主控从净距转为频率。")
    p("## 6　构型对照与同源实体")
    v=d["visual"]
    p("既有 smoke_vision.json 的四色带顺序为蓝、红、绿、黄，中转回复蓝、绿、黄、红。"
      "未通过像素顺序校验，本轮沿用 geometric_topology 的 XY、XZ、YZ 投影与拓扑检查。"
      "从数值通过的 L4_01 母案重建上承走道、外伸 2.95 m 门架及缺失四柱封闭端塔与 P16 的负对照。"
      "负例被拦截 1/1。数值通过属于母案，缺陷骨架未独立求解，不能据此判定负例本身力学合格。")
    def checks(x):
        return ["通过" if x["checks"][k] else "拦截" for k in ("lower_deck","portal_within_shoulder","towers_complete","passage_clear")]
    table("骨架 下承 门架 端塔 通道",[("缺陷重建",*checks(v["negative"])),
          *((k,*checks(x)) for k,x in sorted(v["positives"].items()))])
    cad=d["cad"]
    r=cad["files"][CAD_NAME]
    p(f"同源 [AP214 实体](cad_step/{CAD_NAME}) 由 Cold 第 3 次 L4_01 骨架导出。"
      f"共 {r['component_count']} 个顶级组件、{r['valid_count']} 个有效实体，车体 #C2CDD8，桥梁 #E8EBEE。"
      f"OpenCASCADE 车桥交集 {r['intersection_mm3']:.1f} mm³，越障净距 {r['crossing_closest']['distance_mm']:.3f} mm，"
      f"肩部门架净距 {cad['shoulder_portal_mm']:.3f} mm。吊挂接触界面不计入非接口净距。")
    p(f"![能量份额与构型审查]({FIG[2]}.png)")
    p("图 3　静力与模态能量分别归一化。构型按在线通过单元计数，不用于估计外部样本的分类准确率。")
    p("## 7　在线记录与复核索引")
    p("下表按单元列出通过标记、完整回执数、格式错误、实际工具步、提交、建议注入步及资源消耗。直接组的一次输出计作一次提交。")
    table("单元 通过 回执 格式错 工具 提交 注入 Token 秒",[(k,int(x["direct3"]),x["calls"],x["schema_errors"],x["tools"],x["submissions"],
        x["injections"],x["tokens"],f"{x['seconds']:.2f}") for k,x in sorted(d["trials"].items())])
    p("完整 SHA-256 索引见 [结构化证据](wave5_step3b_agent_evidence.json)。trials 含逐步回执封签和轨迹摘要，"
      "native 含算例文件、位移与能量、归档回读凭据。files_sha256 绑定报告、图及实体，文本按 LF 归一。")
    table("对象 SHA-256",[("冻结盲题",d["blind_sha256"]),("Step3证据",d["stats"]["historical_sha256"]),
         ("四色探针",d["smoke"]["records"]["smoke_vision"]["seal"]),("STEP",r["sha256"]),
         *((k,x["receipt"]["receipt_sha256"]) for k,x in n.items())])
    p("本研究保留工程审批边界，engineering_release=false。")
    return "\n".join(lines)


# This appendix and its ledger are independent of the 77-unit primary publication.
APPENDIX=DOC/"wave5_step3b_supplement_report.md"
LEDGER=DOC/"wave5_step3b_supplement_evidence.json"


def supplemental_native(name,result,*,live=False):
    from .step3b_runner import FOLLOWUP
    unit,_=FOLLOWUP[name]
    require(result["passed"] and result["excluded_from_matrix"],"unaccepted follow-up")
    sk,compiled,locks=reconstruct(unit,result)
    require(geometric_review(sk)==result["visual"],"visual drift")
    from .step3b_physics import EquilibriumRejected
    rejects=[]
    for refined in (False,True):
        try:
            _,out=native_result(unit,result,live=live,refined=refined)
            break
        except EquilibriumRejected as failure:
            require(not failure.archive["pending"],"failed batch archive pending")
            rejects.append(dict(receipt=failure.receipt,archive=failure.archive,engineering_release=False))
    else:
        out=dict(receipt=rejects[-1]["receipt"],archive=rejects[-1]["archive"],passed=False,
                 badge="REJECTED_EQUILIBRIUM",violations=[dict(code="equilibrium")],engineering_release=False)
        rejects.pop()
    out.update(refined=refined,rejected_attempts=rejects)
    out.update(source="supplement_"+name,origin=result["origin"],
               approval="PENDING_APPROVAL" if result["pending"] else "RESEARCH_ONLY")
    require(out["receipt"]["skeleton_sha256"]==sk.skeleton_sha256,"changed native candidate")
    check_safe(out)
    return out


FOLLOW_NAMES=dict(rail="L3_02 移轨",alloy="L3_01 换材",barrier="L2_02 声屏障",
                  twin="L4_02 双箱梁",fixed="L4_02 截面锁",rigidity="L4_01 刚度安全",wheel="L4_01 轮压")
PREF_NAMES=("经济快交","高刚度高安全","低轮压护桥")


def supplementary_routes(base,native):
    from .step3b_tools import EngineeringTools
    tools=EngineeringTools(context_for("L4_01"))
    refs={}
    rows=[]
    for key,x in zip(PREF_NAMES,[base["native"]["经济快交"],native["rigidity"],native["wheel"]]):
        require(x["passed"] and x["badge"]=="ANSYS_VERIFIED","unverified route")
        fast=tools.run_fast_diagnosis(x["design"])
        require(fast["passed"],"different hard constraint")
        identity=fast["skeleton_sha256"]
        refs[identity]=dict(preference=key,source=x["source"],native_sha256=x["receipt"]["receipt_sha256"],
                            metrics=x["metrics"],objectives=x["objectives"])
        rows.append(dict(skeleton_sha256=identity,contract_sha256=fast["contract_sha256"],
                         objectives=x["objectives"],passed=True,violations=[]))
    return dict(candidates=refs,ranking={k:compare_routes(rows,dict(zip(AXES,[x/100 for x in weights])))
                for k,weights in PREFERENCES.items()},engineering_release=False)


def collect_supplement(*,staged=False):
    from .step3b_runner import FOLLOWUP,SUP_TX,SUP_TRACE,followup_anchor,followup_trial,FROZEN_MATRIX
    base=followup_anchor()
    trials={}
    native={}
    files=set()
    for name in FOLLOWUP:
        attempts=[]
        rows=[]
        for resume in ([False,True] if name=="fixed" else [False]):
            key=name+(".resume" if resume else "")
            r=followup_trial(name,base,continuation=resume)
            attempts.extend(r["receipts"])
            require(len(attempts)<=8 and r["submissions"]<=3,"budget")
            summary={k:r[k] for k in ("origin","origin_step","origin_sha256","steps","submissions","visual",
                                      "pending","passed","receipts","engineering_release")}
            summary.update(trace_sha256=ll.digest(r),events=[dict(action=h["action"],
                    observation=_result_fields(h["observation"]),patch=h.get("patch")) for h in r["agent_trace"]])
            rows.append(summary)
            if r["passed"]:
                print("native",key,flush=True)
                path=SUP_TRACE/(key+".native.json")
                raw=read(path)
                if not staged:
                    verified=supplemental_native(name,r)
                    require(ll.encode(verified)==ll.encode(raw),"native follow-up mismatch")
                native[key]=raw
                require(not raw["archive"]["pending"] and raw["receipt"]["skeleton_sha256"]==
                        r["agent_trace"][-1]["observation"]["skeleton_sha256"],"unbound batch")
        for j,attempt in enumerate(attempts,1):
            stem=f"supplement_{name}_{j:02}"
            require(stem==attempt["call_id"],"sequence gap")
            files.update({stem+".attempt",stem+(".failure" if "error" in attempt else ".json")})
        trials[name]=dict(calls=len(attempts),segments=rows,engineering_release=False,
            accepted=any(native[k]["passed"] for k in (name,name+".resume") if k in native),
            tokens=sum(x["usage"]["total_tokens"] for x in attempts if x.get("usage")),
            transport_failures=sum("error" in x for x in attempts))
    require(files=={p.name for p in SUP_TX.iterdir()},"unindexed wire attempt")
    data=dict(engineering_release=False,frozen_matrix_sha256=FROZEN_MATRIX,model=ll.MODEL,
              excluded_from_primary=True,excluded_from_blind=True,units=trials,native=native,
              routes=supplementary_routes(base,native),max_calls_per_unit=8,
              wire_calls=sum(x["calls"] for x in trials.values()),tokens=sum(x["tokens"] for x in trials.values()))
    check_safe(data)
    return data


def _result_fields(obs):
    from .step3b_runner import _compact_observation
    return dict(_compact_observation(obs),skeleton_sha256=obs.get("skeleton_sha256"),engineering_release=False)


def supplement_text(data):
    units=data["units"]
    lines=["# Step 3B 独立补充试验记录","",
        "本附录接续[主试验报告](wave5_step3b_agent_report.md)。原 77 个单元、449 份完整回执、通过率、检验与盲测结果均冻结。"
        "补试使用同一模型和 11 工况判官，从各自既有失败迭代出发，提供缺口、目录及一般工程提示，"
        "由模型逐步提出 JSON 增量修改。每个缺案总计最多 8 次联网尝试、3 次实质提交。"
        "未使用自动调参器。补试受起点和提示变化影响，不合并估计原矩阵的成功概率。","",
        f"本轮 {data['model']} 共 {data['wire_calls']} 次 SSE 调用、{data['tokens']:,} Token。"
        "7 个缺案中，3 个形成通过原生校核的补试终案。","","## 单元账本","",
        "|单元|失败起点及步号|调用|提交|Token|结果|","|---|---|---:|---:|---:|---|"]
    for key,label in FOLLOW_NAMES.items():
        u=units[key]
        first,last=u["segments"][0],u["segments"][-1]
        status="原生复核通过" if u["accepted"] else ("原生平衡未过，续试无提交" if key=="fixed"
                    else "未形成待批方案" if key in ("rail","alloy") else "提交未通过")
        lines.append(f"|{label}|{first['origin']} 第 {first['origin_step']} 步|{u['calls']}|"
                     f"{last['submissions']}|{u['tokens']:,}|{status}|")
    lines.extend(["","### 协商与未通过项","",
        "两道 L3 均进行 8 次真实松弛探测，无通过提案，未启动 L3 补试求解。原矩阵的自主谈判仍为 0/6。"
        "主报告的移轨截面敏感性算例仍单独归属工程研究。","",
        "|任务|步号|协商变更|未过项|","|---|---:|---|---|"])
    for key in ("alloy","rail","barrier"):
        events=units[key]["segments"][0]["events"]
        for i,event in enumerate(events,1):
            obs=event["observation"]
            changes="、".join(f"{k}={v}" for k,v in sorted(obs.get("changes",{}).items()))
            issues="、".join(v["code"]+(f" (差 {v['gap']:.4g} {v.get('unit','')})" if "gap" in v else "")
                            for v in obs["violations"])
            lines.append(f"|{FOLLOW_NAMES[key]}|{i}|{changes or '—'}|{issues or obs.get('code','—')}|")
    lines.extend(["","## 原生复核与平衡门限","",
        "各批包含 11 个静力工况和 6 阶预应力模态。力残差小于 0.01 N、矩残差小于 2 N·mm 是必要条件。"
        "下表残差为绝对值最大的分量。原生完成、物理判定和 WLB 读回分别核对。","",
        "|任务|质量/kg|轮压/kN|Kq|基频/Hz|最大位移/mm|力残差/N|矩残差/N·mm|判定|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|"])
    batches=[]
    for key in ("twin","fixed","rigidity","wheel"):
        x=data["native"][key]
        for a in [*x["rejected_attempts"],x]:
            r=a["receipt"]
            batches.append(a)
            label=FOLLOW_NAMES[key]+("（细化坐标）" if a is x and x["refined"] else "")
            m=a.get("metrics",{})
            nums="|".join(f"{m[k]:.4f}" if k in m else "—" for k in ("mass_kg","wheel_max_kn","kq"))
            lines.append(f"|{label}|{nums}|{r['f1_hz']:.4f}|{r['max_usum_mm']:.4f}|{r['max_force_residual_n']:.7f}|"
                         f"{r['max_moment_residual_nmm']:.6f}|{'通过' if a.get('passed') else '平衡不通过'}|")
    lines.extend(["",
        "L4_02 双弦锁为 80×100×6 mm。首个已提交方案快筛通过，原生矩残差超限。保留骨架、材料和网格连接，"
        "将插值节点坐标从小数点后 7 位提高至 11 位另算一次，矩残差仍超限。两批均标为 REJECTED_EQUILIBRIUM，"
        "归档仅依据求解与结果文件完整性。原生拒绝反馈后，模型剩余 6 次调用均为快筛，未再次提交。"
        "未将诊断结果提升为终案。","",
        f"本轮 {len(batches)} 批求解的日志均为 0 ERROR、0 WARNING。ETABLE 与二进制 SENE 的最大相对 L1 差为 "
        f"{max(a['receipt']['sene_max_relative_l1'] for a in batches):.4g}。"
        f"已归档并读回 {sum(len(a['archive']['files']) for a in batches)} 个大型结果，待归档为零。","",
        "## L4_01 三个偏好来源的独立路线","",
        "保留主试验经济快交组，加入刚度安全与低轮压补试通过案。以同一硬约束复筛后，按三组权重重新评价原生七目标损失。"
        "各路线标签指生成时的目标。三者在该候选集中均非支配。","",
        "|生成偏好|制造费/元|质量/kg|轮压/kN|Kq|最大位移/mm|基频/Hz|","|---|---:|---:|---:|---:|---:|---:|"])
    routes=data["routes"]
    for label in PREF_NAMES:
        m=next(v["metrics"] for v in routes["candidates"].values() if v["preference"]==label)
        lines.append("|"+label+"|"+"|".join(f"{m[k]:.3f}" for k in
            ("fabrication_rmb","mass_kg","wheel_max_kn","kq","max_usum_mm","f1_hz"))+"|")
    lines.extend(["","|评估权重|经济快交组|刚度安全组|低轮压组|最低损失路线|","|---|---:|---:|---:|---|"])
    for label in PREF_NAMES:
        v=routes["ranking"][label]
        lines.append("|"+label+"|"+"|".join(f"{x['score']:.4f}" for x in v["routes"])+"|"+
                     routes["candidates"][v["recommended"]]["preference"]+"|")
    lines.extend(["",
        "刚度安全组的成本与轮压最低，但一阶基频处于避让带下方，刚度损失偏高。低轮压组的最大位移最小，"
        "在刚度安全权重下更优。经济快交组的抗倾覆系数最高，在三种权重下均未取得最低损失。"
        "生成偏好和实际排序并不一致，故不能从三条可行路线推出模型已稳定遵循偏好。","",
        "## 验签","",f"原矩阵证据摘要为 `{data['frozen_matrix_sha256']}`。"
        "[补试证据](wave5_step3b_supplement_evidence.json)包含各步请求封签、轨迹摘要、失败原因、原生回执及归档凭据。"
        "使用 `--offline --supplement` 独立回放。engineering_release=false。",""])
    return "\n".join(lines)


def supplement_bundle(data,*,publish=False):
    from .step3b_runner import FROZEN_MATRIX
    text=supplement_text(data)
    check_safe(text)
    body=dict(data,report_lf_sha256=ll.sha(text.encode()))
    result=dict(body,evidence_sha256=ll.digest(body))
    check_safe(result)
    for file,content in ((APPENDIX,text.encode()),(LEDGER,ll.encode(result))):
        require(file.resolve()==file.absolute(),"redirected supplement")
        if publish and not os.path.lexists(file):
            with file.open("xb") as out:
                out.write(content)
        require(file.read_bytes().replace(b"\r\n",b"\n")==content,"supplement publication drift")
    return dict(status="PASS",frozen=FROZEN_MATRIX,wire_calls=data["wire_calls"],units=len(data["units"]),
                native_accepted=sum(x["accepted"] for x in data["units"].values()),
                evidence_sha256=result["evidence_sha256"],engineering_release=False)


def replay_supplement():
    from contextlib import ExitStack
    from unittest.mock import patch
    with ExitStack() as stack:
        for attr in ("transmit","resolve_credential","_post"):
            stack.enter_context(patch.object(ll,attr,side_effect=AssertionError("network disabled")))
        result=supplement_bundle(collect_supplement())
    check_baseline()
    return result

