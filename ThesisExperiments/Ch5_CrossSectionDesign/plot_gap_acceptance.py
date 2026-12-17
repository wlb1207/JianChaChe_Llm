"""Draw fixed-budget paired comparisons from the completed benchmark, with no synthetic values."""
import argparse
import csv
import json
from pathlib import Path
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

SKILL=Path.home()/".codex/skills/nature-figure/scripts"
sys.path.insert(0,str(SKILL))
from audit_panel_alignment import require_matplotlib_panel_alignment

plt.rcParams.update({"font.family":"sans-serif","font.sans-serif":["Arial","DejaVu Sans"],
    "font.size":9,"axes.labelsize":9,"xtick.labelsize":8,"ytick.labelsize":8,
    "legend.fontsize":8,"legend.frameon":False,"pdf.fonttype":42,"svg.fonttype":"none",
    "axes.spines.top":False,"axes.spines.right":False,"axes.linewidth":.8})
COLORS={"ascending_catalogue":"#555555","random":"#5D85A8","llm":"#CE8245"}
LABELS={"ascending_catalogue":"Ordered catalogue","random":"Random order","llm":"LLM feedback"}


def export(fig,out,name):
    fig.tight_layout(pad=1.2)
    fig.canvas.draw()
    require_matplotlib_panel_alignment(fig,json_out=str(out/(name+".alignment.json")),
        overlay_svg=str(out/(name+".alignment.svg")),tolerance_pt=1.5,gutter_tolerance_pt=1.5,strict=True)
    fig.savefig(out/(name+".pdf"))
    fig.savefig(out/(name+".svg"))
    fig.savefig(out/(name+".png"),dpi=600)
    fig.savefig(out/(name+".tiff"),dpi=600,pil_kwargs={"compression":"tiff_lzw"})
    plt.close(fig)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    out=args.output.resolve()
    summary=json.loads((out/"验收摘要.json").read_bytes())
    if not summary["benchmark_complete"]:
        raise RuntimeError("Complete the frozen benchmark before making a final comparison figure")
    def rows(name):
        with (out/name).open(encoding="utf-8-sig",newline="") as f:
            return list(csv.DictReader(f))
    curves=rows("公平搜索预算曲线.csv")
    trials=rows("公平搜索逐次指标.csv")
    physical=rows("名义与实测截面对照.csv")
    ids=[r["task"] for r in summary["reference_solutions"]]
    contract={"claim":"Within the frozen catalogue, equal-budget trajectories quantify any observed search benefit; nominal sections can hide a physical failure.",
        "archetype":"Four separate single-panel quantitative comparisons", "backend":"Python/matplotlib",
        "size_mm":[180,95],"glyph_floor_pt":5,"data_inclusion":"All five cases and all completed paired trajectories",
        "statistics":"Descriptive only; ordered baseline once per case, random/LLM three runs per case. LLM seed labels do not control remote sampling.",
        "source_data":["公平搜索预算曲线.csv","公平搜索逐次指标.csv","名义与实测截面对照.csv"],
        "limits":"Previously demonstrated constructed cases; fixed-layout finite-catalogue FEA reference, not independent external generalization or manufacturing release."}
    (out/"figure_contract.json").write_text(json.dumps(contract,ensure_ascii=False,indent=2),encoding="utf-8")
    fig,ax=plt.subplots(figsize=(180/25.4,95/25.4))
    for policy,marker,style in [("ascending_catalogue","s",":"),("random","^","--"),("llm","o","-")]:
        rates=[]
        for b in range(1,8):
            per_case=[]
            for task in ids:
                rr=[r for r in curves if r["task"]==task and r["policy"]==policy and int(r["budget_candidates"])==b]
                per_case.append(np.mean([r["success"]=="True" for r in rr]))
            rates.append(100*np.mean(per_case))
        ax.plot(range(1,8),rates,label=LABELS[policy],color=COLORS[policy],marker=marker,
            linestyle=style,linewidth=1.6,markersize=5,markerfacecolor="white" if policy!="llm" else COLORS[policy])
    ax.set(xlabel="Candidate evaluation budget (initial S0 included)",ylabel="FEA-feasible search rate (%)",
        xticks=range(1,8),yticks=range(0,101,20),ylim=(-4,106),xlim=(.7,7.3))
    ax.legend(loc="lower center",bbox_to_anchor=(.5,1.02),ncol=3,frameon=False,borderaxespad=0)
    ax.grid(axis="y",alpha=.15)
    export(fig,out,"equal_budget_success")

    fig,ax=plt.subplots(figsize=(180/25.4,95/25.4))
    for policy,marker,style in [("ascending_catalogue","s",":"),("random","^","--"),("llm","o","-")]:
        rates=[]
        for budget in range(1,8):
            per_case=[]
            for task in ids:
                records=[r for r in curves if r["task"]==task and r["policy"]==policy and int(r["budget_candidates"])==budget]
                per_case.append(np.mean([r["gap_percent"]!="" and float(r["gap_percent"])<=.0002 for r in records]))
            rates.append(100*np.mean(per_case))
        ax.plot(range(1,8),rates,label=LABELS[policy],color=COLORS[policy],marker=marker,
            linestyle=style,linewidth=1.6,markersize=5,markerfacecolor="white" if policy!="llm" else COLORS[policy])
    ax.set(xlabel="Candidate evaluation budget (initial S0 included)",ylabel="Catalogue-reference attainment rate (%)",
        xticks=range(1,8),yticks=range(0,101,20),ylim=(-4,106),xlim=(.7,7.3))
    ax.legend(loc="lower center",bbox_to_anchor=(.5,1.02),ncol=3,frameon=False,borderaxespad=0)
    ax.grid(axis="y",alpha=.15)
    export(fig,out,"equal_budget_reference_attainment")

    fig,ax=plt.subplots(figsize=(180/25.4,95/25.4))
    for offset,policy,marker in [(-.2,"ascending_catalogue","s"),(0,"random","^"),(.2,"llm","o")]:
        for i,task in enumerate(ids):
            group=[r for r in trials if r["task"]==task and r["policy"]==policy]
            values=[int(r["first_reference_optimal_budget"]) for r in group if r["first_reference_optimal_budget"]]
            if len(values)!=len(group):
                raise RuntimeError("A run did not reach the reference optimum; plot failures explicitly before export")
            mean=np.mean(values)
            ax.errorbar(i+offset,mean,yerr=[[mean-min(values)],[max(values)-mean]],color=COLORS[policy],
                fmt=marker,capsize=3,markersize=5,elinewidth=1,label=LABELS[policy] if i==0 else None)
    ax.set(xlabel="Paired design task",ylabel="Budget to first reach the catalogue reference",
        xticks=range(len(ids)),xticklabels=ids,yticks=range(1,8),ylim=(.5,7.5),xlim=(-.6,len(ids)-.4))
    ax.legend(loc="lower center",bbox_to_anchor=(.5,1.02),ncol=3,frameon=False,borderaxespad=0)
    ax.grid(axis="y",alpha=.15)
    export(fig,out,"budget_to_reference")

    rr=[r for r in physical if r["task"]=="T2"]
    x=range(len(rr))
    fig,ax=plt.subplots(figsize=(180/25.4,95/25.4))
    ax.plot(x,[float(r["nominal_deflection_mm"]) for r in rr],"s--",color=COLORS["ascending_catalogue"],label="Nominal sections",markersize=5)
    ax.plot(x,[float(r["measured_deflection_mm"]) for r in rr],"o-",color=COLORS["llm"],label="Measured oblique sections",markersize=5)
    limit=float(rr[0]["limit_mm"])
    ax.axhline(limit,color="#8B6B91",linewidth=1,linestyle=":",label="Deflection limit")
    ax.set(xlabel="Frozen section specification",ylabel="Cantilever deflection (mm)",
        xticks=list(x),xticklabels=[r["spec_id"] for r in rr])
    ax.legend(loc="lower center",bbox_to_anchor=(.5,1.02),ncol=3,frameon=False,borderaxespad=0)
    export(fig,out,"nominal_measured_counterfactual")
    caption="""# Figure captions and statistical definitions

0. equal_budget_reference_attainment: Fraction of tasks reaching the fixed-layout catalogue FEA reference by each candidate budget. Unsuccessful searches remain in the denominator, avoiding a conditional-on-success quality comparison. The weighting and repeated-run definitions match the feasibility plot. A 0.0002 percent numerical tolerance corresponds to less than 0.02 kg across the observed mass range.


1. equal_budget_success: Rate of finding a measured-section mechanically feasible design by each candidate budget. All five previously demonstrated constructed tasks are included. The initial S0 counts as one candidate. Each task contributes equal weight; random and LLM rates within a task average three trajectories. No inferential confidence interval or significance test is claimed. Ordered-catalogue and LLM curves overlap exactly in this dataset.

2. budget_to_reference: Candidate budget at which the trajectory first reaches the lightest feasible FEA solution in the frozen seven-section catalogue for its selected layout. Points show the mean over one ordered trajectory or three random/LLM trajectories; whiskers show the observed minimum and maximum. A repeated minimum/maximum is a descriptive range, not a confidence interval. Remote LLM sampling seeds were not controlled.

3. nominal_measured_counterfactual: All seven T2 section candidates at 25 kN, with identical topology, boundary conditions and loads. S3 passes the nominal-section check but fails after representing the measured oblique sections; this is a physical-model correspondence effect, not a measured optimization gain.

The methods use the same feasible-layout contract, material, load cases, fatigue/modal settings, candidate catalogue and budget accounting. Cached solver audits were verified against the full parameter set and current macro bytes. Reference-library preprocessing makes these plots unsuitable for a wall-clock speedup claim. Final assembly acceptance and current interference counts are audited separately. Figures are 180 x 95 mm, with editable PDF/SVG text, 600 dpi PNG previews and LZW-compressed TIFF exports. No observations were excluded.
"""
    (out/"figure_captions.md").write_text(caption,encoding="utf-8")
    print("Exported four evidence figures")


if __name__=="__main__":
    main()
