"""按图号生成 180 mm 中文三面板图。无参数时重建全部六图并逐幅执行四项审计。"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import io
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import warnings

if Path(sys.executable).resolve() != Path(r"E:\python3.12.0\python.exe").resolve():
    raise RuntimeError("请使用指定的 Python 3.12 解释器")
sys.dont_write_bytecode = True
HOME = Path(__file__).resolve().parent
# Isolate the font cache and all transient audit files in the output folder.
_scratch = TemporaryDirectory(dir=HOME, prefix=".plot-")
os.environ.update(MPLCONFIGDIR=str(Path(_scratch.name)/"fonts"), MPLBACKEND="Agg",
                  TEMP=_scratch.name, TMP=_scratch.name, PYTHONUTF8="1",
                  PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                  JC_M4_OFFLINE="1", JC_DISABLE_WEB_FALLBACK="1")
import tempfile
tempfile.tempdir = _scratch.name

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle
from matplotlib.transforms import ScaledTranslation
from PIL import Image

from figure_sources import STEMS, check, fmt, prepare

SKILL = Path.home()/".gemini"/"config"/"skills"/"nature-figure"/"scripts"
sys.path.insert(0, str(SKILL))
from audit_panel_alignment import require_matplotlib_panel_alignment

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams.update({
    "svg.fonttype": "none",
    "pdf.fonttype": 42, "ps.fonttype": 42, "axes.unicode_minus": False,
    "font.size": 7.2, "axes.labelsize": 7.2, "xtick.labelsize": 6.8, "ytick.labelsize": 6.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.8,
    "axes.facecolor": "white", "figure.facecolor": "white", "savefig.facecolor":"white",
    "text.usetex": False, "text.parse_math": False, "legend.frameon": False,
    "svg.hashsalt": "thesis-figures-cn", "savefig.bbox": None, "path.simplify": False,
    "figure.autolayout": False, "figure.constrained_layout.use": False,
})
warnings.filterwarnings("error", message=r"Glyph .* missing from font.*")
for weight in ("normal", "bold"):
    font_manager.findfont(font_manager.FontProperties(family="Microsoft YaHei",weight=weight),
                          fallback_to_default=False)

INK, MUTED, STEEL, GRAY = "#192B3C", "#475B70", "#4A7C9B", "#64748B"
BLUE, SLATE, SILVER, GRID = "#6B9AC4", "#94A3B8", "#CBD5E1", "#E2E8F0"
TEAL, PALE, CLOUD, WHITE, ALERT = "#0F766E", "#E5F3F1", "#F1F5F9", "#FFFFFF", "#C2410C"
width_mm = 180
PT = 72/25.4
BODY, SMALL, TICK = 7.2, 6.8, 6.6


@dataclass(frozen=True)
class Scale:
    """A data-to-point scale for quantitative marks inside one composite panel."""
    a: float
    b: float
    low: float
    high: float

    def __call__(self, x):
        check(self.low-1e-7 <= x <= self.high+1e-7, f"数据越界 {x} ∉ [{self.low}, {self.high}]")
        return self.a+(x-self.low)/(self.high-self.low)*(self.b-self.a)

    @property
    def mid(self):
        return (self.a+self.b)/2


class Panel:
    """The plotting coordinates are physical points, measured from the upper left."""
    def __init__(self, ax, letter, title):
        self.ax, self.letter = ax, letter
        fig = ax.figure
        box = ax.get_position()
        self.w = fig.get_figwidth()*72*box.width
        self.h = fig.get_figheight()*72*box.height
        ax.set_gid(letter)
        ax.set_xlim(0, self.w)
        ax.set_ylim(self.h, 0)
        ax.set_axis_off()
        offset = ScaledTranslation(0, -5.5/72, fig.dpi_scale_trans)
        ax.text(0, 1, letter, transform=ax.transAxes+offset, fontsize=9, fontweight="bold",
                color=INK, va="center", ha="left", clip_on=False)
        self.text(13, 5.5, title, 8, bold=True)

    def text(self, x, y, text, size=BODY, color=INK, ha="left", bold=False):
        family = "DejaVu Sans" if "⁻" in str(text) else "sans-serif"
        return self.ax.text(x, y, str(text), fontsize=size, fontfamily=family, fontweight="bold" if bold else "normal",
                            color=color, ha=ha, va="center", clip_on=False, zorder=8)

    def mid(self, x, y, text, size=BODY, color=INK, bold=False):
        return self.text(x, y, text, size, color, "center", bold)

    def end(self, x, y, text, size=BODY, color=INK, bold=False):
        # Leave space for the difference between PDF glyph widths and font advances.
        return self.text(min(x,self.w-.55), y, text, size, color, "right", bold)

    def rule(self, x1, y1, x2, y2, color=GRID, lw=0.52, style="-", z=1):
        self.ax.plot([x1,x2], [y1,y2], color=color, linewidth=lw, linestyle=style,
                     solid_capstyle="butt", dash_capstyle="butt", clip_on=False, zorder=z)

    def rect(self, x, y, w, h, color, z=0):
        check(w >= 0 and h >= 0, "矩形宽高不能为负")
        self.ax.add_patch(Rectangle((x,y),w,h,facecolor=color,edgecolor="none",linewidth=0,
                                    clip_on=False,zorder=z))

    def mark(self, x, y, color=TEAL, marker="o", size=4.5, filled=True, *, rim=None, lw=0.7):
        edge = rim if rim is not None else color
        self.ax.plot([x],[y],marker=marker,markersize=size,linestyle="none",color=color,
                     markerfacecolor=color if filled else WHITE,markeredgecolor=edge,
                     markeredgewidth=lw,zorder=5,clip_on=False)

    def grid(self, scale, top, bottom, ticks, *, labels=None, y=None, fmt_tick=None, zero=None):
        """Calibrated vertical guides and tick labels, outside the data envelope."""
        for i,t in enumerate(ticks):
            x = scale(t)
            strong = zero is not None and abs(t-zero) < 1e-8
            self.rule(x,top,x,bottom,SLATE if strong else GRID,0.75 if strong else 0.45)
            text = labels[i] if labels is not None else (fmt_tick(t) if fmt_tick else str(t))
            self.mid(x,bottom+8 if y is None else y,text,TICK,MUTED)

    def ci(self, scale, y, metric, color=TEAL, marker="o", filled=True, size=4.4, lw=1.05):
        left, right = scale(metric["lo"]), scale(metric["hi"])
        check(left <= right, "区间次序不符")
        self.rule(left,y,right,y,color,lw,z=3)
        for x in (left,right):
            self.rule(x,y-1.7,x,y+1.7,color,0.72,z=3)
        self.mark(scale(metric["p"]),y,color,marker,size,filled,lw=0.75)

    def pair(self, scale, y, a, b, *, first=GRAY, last=TEAL):
        l, r = scale(a), scale(b)
        self.rule(l,y,r,y,SLATE,1.1,z=3)
        self.mark(l,y,first,"o",5.8,False,lw=0.85)
        self.mark(r,y,last,"o",3.45 if abs(l-r)<.1 else 4.5,True,lw=.4)

    def key(self, x, y, color, label, marker="o", filled=True, size=4.6):
        self.mark(x+3,y,color,marker,size,filled)
        self.text(x+10,y,label,SMALL,MUTED)

    def cell(self, x, y, w, h, color, symbol=""):
        self.rect(x-w/2,y-h/2,w,h,color,2)
        if symbol == "x":
            r = min(w,h)*.20
            for direction in (-1,1):
                self.rule(x-r,y-r*direction,x+r,y+r*direction,GRAY,0.85,z=4)
        elif symbol in ("+", "−"):
            r = min(w,h)*.25
            self.rule(x-r,y,x+r,y,WHITE,1.02,z=4)
            if symbol == "+":
                self.rule(x,y-r,x,y+r,WHITE,1.02,z=4)
        elif symbol == "dot":
            self.mark(x,y,WHITE, size=2.1, lw=.35)
        elif symbol == "ring":
            self.mark(x,y,STEEL, size=3.2, filled=False, lw=.8)
        elif symbol == "diamond":
            self.mark(x,y,WHITE,"D",3.1,lw=.35)

    def cellkey(self,x,y,style,label):
        self.cell(x+4.1,y,8.2,8.2,*style)
        self.text(x+12.7,y,label,SMALL,MUTED)


def layout(height_mm, titles, kind, ratios=(1,1), gap=17, margin=10):
    """Every panel is an audited GridSpec axes. No inset, exclusion or tolerance override."""
    fig = plt.figure(figsize=(width_mm/25.4,height_mm/25.4),dpi=600,layout="none")
    width, height = width_mm*PT, height_mm*PT
    inner_w, inner_h = width-2*margin, height-2*margin
    bounds = dict(left=margin/width, right=1-margin/width, top=1-margin/height, bottom=margin/height)
    if kind == "stack":
        g = fig.add_gridspec(3,1,**bounds,height_ratios=ratios,hspace=3*gap/(inner_h-2*gap))
        slots = [g[i,0] for i in range(3)]
    else:
        widths, heights = ratios
        g = fig.add_gridspec(2,2,**bounds,width_ratios=widths,height_ratios=heights,
                             wspace=2*gap/(inner_w-gap),hspace=2*gap/(inner_h-gap))
        slots = {"left":[g[:,0],g[0,1],g[1,1]], "top":[g[0,:],g[1,0],g[1,1]],
                 "bottom":[g[0,0],g[0,1],g[1,:]]}[kind]
    panels = [Panel(fig.add_subplot(slot),letter,title)
              for slot,letter,title in zip(slots,"abc",titles,strict=True)]
    return fig, *panels


def positions(a, b, n):
    return [a+i*(b-a)/(n-1) for i in range(n)] if n>1 else [(a+b)/2]


def rate_text(r):
    return f"{r['k']}/{r['n']}"


def percent(x, places=1):
    return fmt(x*100,places).rstrip("0").rstrip(".")+"%" if places else fmt(x*100,0)+"%"


def norm_figure(d):
    fig,a,b,c = layout(123, ("规范条款检索精度","规范裁决与多跳检索","规范包的主控规则分布"),
                       "left", ((1.08,1),(.42,.58)), gap=17)
    base, hybrid = d["methods"]
    total = d["total"]
    a.end(a.w,5.5,f"{len(d['packs'])} 套规范，{total['n']} 条查询",SMALL,MUTED)
    a.key(0,22,GRAY,"关键词匹配",filled=False,size=5.4)
    a.key(66,22,TEAL,"结构化混合检索")
    a.pair(Scale(a.w-64,a.w-56,0,1),22,.5,.5)
    a.text(a.w-53,22,"两者相同",SMALL,MUTED)
    scales = [Scale(69,a.w*.61,.60,1),Scale(a.w*.72,a.w-8,.8,1)]
    a.text(0,39,"规范域",SMALL,MUTED,bold=True)
    for s,title,ticks,labels in ((scales[0],"首位命中率（%）",(.6,.8,1),("60","80","100")),
                                 (scales[1],"平均倒数排名",(.8,.9,1),("0.8","0.9","1.0"))):
        a.mid(s.mid,39,title,SMALL,INK,bold=True)
        a.grid(s,58,a.h-47,ticks,labels=labels,y=51)
    rows = positions(64,a.h-69,len(d["packs"]))
    a.rect(-1,a.h-60,a.w+2,15,PALE)
    for p,y in zip(d["packs"]+[total],rows+[a.h-52.5],strict=True):
        overall = p is total
        tie = p[base] == p[hybrid]
        a.text(0,y,p["label"],7 if not overall else 7.5,
               TEAL if overall else MUTED if tie else INK,bold=overall or not tie)
        for i,s in enumerate(scales):
            a.pair(s,y,p[base][i],p[hybrid][i])
    b0,m0 = total[base]
    b1,m1 = total[hybrid]
    a.text(0,a.h-31,f"R@1  {b0:.2%} → {b1:.2%}",7.4,TEAL,bold=True)
    a.end(a.w,a.h-31,f"MRR  {m0:.4f} → {m1:.4f}",7.4,TEAL,bold=True)
    w = d["w"]
    a.text(0,a.h-15,f"威尔科克森符号秩检验    p = {fmt(w['p_value'])}",7.2,INK)
    a.end(a.w,a.h-15,f"{w['wins']} 升   {w['ties']} 平   {w['losses']} 降",7.1,MUTED)

    b.end(b.w,5.5,"威尔逊 95% 置信区间",SMALL,MUTED)
    rate = Scale(64,b.w-45,.6,1)
    b.grid(rate,22,b.h-39,(.6,.7,.8,.9,1),labels=("60","70","80","90","100"))
    for i,(y,r) in enumerate(zip(positions(29,b.h-46,len(d["tests"])),d["tests"])):
        b.text(0,y,r["label"],7.1)
        col = TEAL if i<2 else STEEL
        b.ci(rate,y,r,col,marker="o" if i<2 else "s",size=4.8)
        b.end(b.w,y,rate_text(r),7.3,col,bold=i<2)
    b.mid(rate.mid,b.h-18,"通过率（%）",SMALL,MUTED)
    b.text(0,b.h-4.5,"采纳率与特异度基于同一批加严请求。",SMALL,MUTED)

    c.end(c.w,5.5,f"共 {sum(p['n'] for p in d['packs'])} 条",SMALL,MUTED)
    half = (c.w-14)/2
    for j,layer in enumerate(dict.fromkeys(p["layer"] for p in d["packs"])):
        block = [p for p in d["packs"] if p["layer"] == layer]
        x0 = j*(half+14)
        s = Scale(x0+32,x0+half-6,0,20)
        c.text(x0,21,layer,SMALL,STEEL if j else GRAY,bold=True)
        c.grid(s,29,c.h-76,(0,10,20),zero=0)
        for y,p in zip(positions(33,c.h-80,len(block)),block):
            c.text(x0,y,p["short"],TICK,MUTED)
            c.rect(s.a,y-2.4,s(p["n"])-s.a,4.8,BLUE if j else SLATE,z=3)
    c.rule(0,c.h-60,c.w,c.h-60,SILVER)
    c.text(0,c.h-49,"ISO 12944 腐蚀等级",7,INK,bold=True)
    c.mid(c.w*.617,c.h-49,"环境",SMALL,MUTED)
    c.end(c.w,c.h-49,"项目干膜厚度下限",SMALL,MUTED)
    for y,(v,name,grades) in zip(positions(c.h-34,c.h-6,len(d["mapping"])),d["mapping"]):
        c.text(0,y,grades,7,INK)
        c.mid(c.w*.617,y,name,7,MUTED)
        c.end(c.w,y,f"{v} μm",7.2,STEEL,bold=True)
    return fig

def suite_figure(d):
    fig,a,b,c = layout(123, ("五组方案的需求解析与校核","非法放宽拦截","逐题匹配与补救"),
                       "bottom", ((2.1,1),(1.14,1.07)),gap=17)
    a.end(a.w,5.5,f"{len(d['cases'])} 题    威尔逊 95% 置信区间",SMALL,MUTED)
    b.end(b.w,5.5,f"违规 {d['groups'][0]['recall']['n']} 题",SMALL,MUTED)
    ys = positions(44,a.h-45,len(d["groups"]))
    w = (a.w-41)/len(d["metrics"])
    axes = [Scale(41+i*w+9,41+(i+1)*w-9,.5,1) for i in range(len(d["metrics"]))]
    for s, title in zip(axes,d["metrics"]):
        a.mid(s.mid,24,title+"（%）",SMALL,INK,bold=True)
        a.grid(s,34,a.h-36,(.5,.75,1), labels=("50","75","100"),y=a.h-26)
    rec = Scale(42,b.w-40,0,1)
    b.mid(rec.mid,24,"召回率（%）",SMALL,INK,bold=True)
    b.grid(rec,34,b.h-36,(0,.5,1),labels=("0","50","100"),y=b.h-26)
    f1x = b.w-11
    b.mid(f1x,24,"F1",7,INK,bold=True)
    for idx,(g,y) in enumerate(zip(d["groups"],ys)):
        color = TEAL if g["hybrid"] else STEEL if idx else GRAY
        marker = "o" if g["hybrid"] else "s" if idx else "D"
        for p in (a,b):
            p.text(0,y,g["label"],7.05,color if g["hybrid"] else INK,bold=g["hybrid"])
        for x,r in zip(axes,g["ci"]):
            a.ci(x,y,r,color,marker,filled=g["hybrid"],size=4.25,lw=1.12)
        b.ci(rec,y,g["recall"],color,marker,filled=g["hybrid"],size=4.25,lw=1.12)
        b.mid(f1x,y,fmt(g["f1"],3),7.05,color,bold=g["hybrid"])
    rule, pure_a, mix_a, pure_b, mix_b = d["groups"]
    def shift(i):
        return f"{rule['ci'][i]['p']:.1%} → {mix_a['ci'][i]['p']:.1%}"
    a.text(0,a.h-6,f"纯规则与混合甲    严格匹配 {shift(0)}    下游通过 {shift(-1)}",6.95,TEAL,bold=True)
    recall_values = "、".join(percent(g["recall"]["p"]) for g in (pure_a,pure_b))
    b.text(0,b.h-6,f"纯模型甲、乙的召回率为 {recall_values}。",SMALL,MUTED)
    styles = {"严格通过":("#BDD2E2",""), "补救通过":(TEAL,"+"), "仅下游通过":(CLOUD,"ring"),
              "仅纠正漏拦":(STEEL,"diamond"), "未通过":(CLOUD,"x"), "漏拦":(ALERT,"−")}
    for x,(label,sty) in zip((110,173,237,309,372,435),styles.items()):
        c.cellkey(x,5.5,sty,label)
    n, split = len(d["cases"]), d["base"]
    gap, start = 7, 41
    pitch = (c.w-start-gap)/n
    xs = [start+(i+.5)*pitch+(gap if i>=split else 0) for i in range(n)]
    for left,right,label in ((0,split-1,"基础题组含混合单位、多轮撤回等"),
                             (split,n-1,"扩展题组含口语否定、违规放宽与加严")):
        x1,x2 = xs[left]-pitch*.45,xs[right]+pitch*.45
        c.mid((x1+x2)/2,25,f"{label}（{right-left+1} 题）",7.1,INK,bold=True)
        c.rule(x1,33,x2,33,SILVER,.8)
    for x,cid in zip(xs,d["cases"]):
        c.mid(x,41,cid.rsplit("P",1)[-1],TICK,MUTED)
    rows = positions(55,c.h-30,len(d["groups"]))
    for y,g in zip(rows,d["groups"]):
        c.text(0,y,g["label"],7.05,TEAL if g["hybrid"] else INK,bold=g["hybrid"])
        for x,state in zip(xs,g["states"]):
            c.cell(x,y,pitch-1.5,min(pitch-1.4,rows[1]-rows[0]-1.7),*styles[state])
    m,nm = d["models"]
    c.text(0,c.h-7,f"甲  {m}     乙  {nm}",SMALL,MUTED)
    c.end(c.w,c.h-7,"混合组先用大模型解析语义，再由本地规则裁决。仅纠正漏拦的题目仍未严格匹配。",SMALL,MUTED)
    return fig


def bridge_figure(d):
    fig,a,b,c = layout(123,("跨桥修复的首次可行轮次","修复率与首次可行计分","因果记忆相对各对照组的配对差值"),
                       "top",((.84,1.22),(1.12,1)),gap=16)
    groups, samples = d["groups"], d["samples"]
    styles = {1:(TEAL,""), 2:("#77A6C3",""), 3:("#C7D9E8",""), None:(CLOUD,"x")}
    for x,(k,sty) in zip((224,288,352,417),styles.items()):
        a.cellkey(x,5.5,sty,f"第 {k} 轮" if k else "未修复")
    start = 65
    pitch = (a.w-start)/len(samples)
    yhead = [24,36,48,60]
    for y,label in zip(yhead,("桥号","跨度（m）","初始失效项数","可行解数")):
        a.text(0,y,label,SMALL,MUTED,bold=label=="桥号")
    for i,s in enumerate(samples):
        x = start+(i+.5)*pitch
        for y,value in zip(yhead,(s["id"],fmt(s["span"],1),s["fail"],s["feasible"])):
            a.mid(x,y,value,7 if y==yhead[0] else SMALL,INK if y==yhead[0] else MUTED,bold=y==yhead[0])
    a.rule(0,68,a.w,68,SILVER)
    row_y = positions(77,a.h-22,len(groups))
    for j,(g,y) in enumerate(zip(groups,row_y)):
        a.text(0,y,g["label"],7.2,TEAL if j==0 else INK,bold=j==0)
        for i,r in enumerate(g["times"]):
            a.cell(start+(i+.5)*pitch,y,pitch-2.2,row_y[1]-row_y[0]-1.85,*styles[r])
    a.text(0,a.h-4.7,f"各桥初始方案均失效。可行解数按每桥 {d['pool']} 种候选动作统计。",SMALL,MUTED)
    g0 = groups[0]
    a.end(a.w,a.h-4.7,f"因果记忆组首轮修复 {g0['first']}/{len(samples)}，最终修复 {rate_text(g0['rate'])}。",7,TEAL,bold=True)

    b.end(b.w,5.5,"威尔逊 95% 区间",TICK,MUTED)
    s = Scale(49,b.w-63,0,1)
    b.mid(s.mid,23,"修复率（%）",SMALL,INK,bold=True)
    b.mid(b.w-38,23,"成功",SMALL,INK,bold=True)
    b.end(b.w,23,"均分",SMALL,INK,bold=True)
    b.grid(s,32,b.h-35,(0,.5,1),labels=("0","50","100"))
    yb = positions(39,b.h-42,len(groups))
    for j,(g,y) in enumerate(zip(groups,yb)):
        col = TEAL if j==0 else STEEL if j in (1,2) else GRAY
        fg = TEAL if j==0 else INK
        b.text(0,y,g["label"],SMALL,fg,bold=j==0)
        b.ci(s,y,g["rate"],col,marker="s" if j>2 else "o",filled=j==0)
        b.mid(b.w-38,y,rate_text(g["rate"]),SMALL,fg,bold=j==0)
        b.end(b.w,y,fmt(g["avg"],2),7,fg,bold=j==0)
    b.text(0,b.h-12,f"含初始评估，至多 {d['budget']} 次。未修复记 {d['penalty']} 分，越低越好。",SMALL,MUTED)

    c.end(c.w,5.5,"配对自助法 95% 区间",TICK,MUTED)
    rf, sc = Scale(73,122,0,100), Scale(143,c.w-91,-3,0)
    rawx, adjustx = c.w-61, c.w-21
    for x,label in ((rf.mid,"修复率差"),(sc.mid,"计分差"),(rawx,"原始 p"),(adjustx,"霍尔姆校正 p")):
        c.mid(x,23,label,SMALL,INK,bold=True)
    c.text(0,23,"对照组",SMALL,INK,bold=True)
    c.grid(rf,32,c.h-42,(0,50,100),zero=0)
    c.grid(sc,32,c.h-42,(-3,-2,-1,0),labels=("−3","−2","−1","0"),zero=0)
    yc = positions(40,c.h-50,len(d["tests"]))
    for i,(r,y) in enumerate(zip(d["tests"],yc)):
        exploratory = r["adj"] is None
        col = GRAY if exploratory else TEAL
        c.text(0,y,r["tag"],TICK,col,bold=not exploratory)
        c.text(18,y,r["name"],SMALL)
        for x,data,primary in ((rf,r["success"],r["binary"]),(sc,r["score"],not r["binary"])):
            c.ci(x,y,data,col if primary else SLATE,marker="o" if primary else "s",filled=primary,
                 size=4.25 if primary else 3.5,lw=1.15 if primary else .78)
        c.mid(rawx,y,fmt(r["raw"]),SMALL)
        c.mid(adjustx,y,"—" if exploratory else fmt(r["adj"]),SMALL,MUTED if exploratory else INK)
        if i>0 and d["tests"][i-1]["adj"] is not None and exploratory:
            c.rule(0,(yc[i-1]+y)/2,c.w,(yc[i-1]+y)/2,SILVER,.52,"--")
    c.mid(rf.mid,c.h-22,"百分点",TICK,MUTED)
    c.mid(sc.mid,c.h-22,"分",TICK,MUTED)
    c.key(0,c.h-6,TEAL,"检验终点",size=4.1)
    c.key(50,c.h-6,SLATE,"补充指标",marker="s",filled=False,size=3.7)
    adjusted = [r["adj"] for r in d["tests"] if r["adj"] is not None]
    significant = sum(v < d["alpha"] for v in adjusted)
    note = (f"{len(adjusted)} 项主检验校正后均未达显著水平。" if not significant else
            f"校正后有 {significant} 项主检验达到显著水平。")
    c.end(c.w,c.h-6,note,SMALL,MUTED)
    return fig


def steering_figure(d):
    fig,a,b,c = layout(124,("设计变更的正确处理与冲突拦截","各场景的处理结果","混合组成功重构前后的质量与净距"),
                       "stack",(1.04,.88,1.27),gap=14)
    comparison = d["comparisons"]["Compiler_Only"]
    other = d["comparisons"]["LLM_SinglePass"]
    a.end(a.w,5.5,"点和线段分别表示实测比例与威尔逊 95% 置信区间",SMALL,MUTED)
    p1,p2 = Scale(61,185,0,1),Scale(266,348,0,1)
    for s,title in ((p1,"正确处理率（%）"),(p2,"冲突拦截率（%）")):
        a.mid(s.mid,23,title,7.2,INK,bold=True)
        ticks = (0,.25,.5,.75,1) if s is p1 else (0,.5,1)
        a.grid(s,32,a.h-17,ticks,fmt_tick=lambda x:str(round(x*100)),y=a.h-7)
    rows = positions(39,a.h-24,len(d["groups"]))
    for i,(g,y) in enumerate(zip(d["groups"],rows)):
        color = (GRAY, STEEL, TEAL)[i]
        a.text(0,y,g["label"],7.15,TEAL if i==2 else INK,bold=i==2)
        for s,r,x in ((p1,g["passed"],203),(p2,g["veto"],365)):
            a.ci(s,y,r,color,marker=("D","s","o")[i],filled=i==2,size=4.9,lw=1.25)
            a.mid(x,y,rate_text(r),7.05,color,bold=i==2)
        a.end(244,y,percent(g["passed"]["p"],2),7.05,color,bold=i==2)
    a.rule(385,17,385,a.h-3,SILVER)
    column = 392
    alpha = 0.05  # Nominal significance threshold specified for this comparison.
    adj = comparison["holm_adjusted_p"]
    sign = "<" if adj < alpha else "≥"
    a.text(column,23,"混合组与仅编译器组",7.1,INK,bold=True)
    a.text(column,39,f"原始 p = {fmt(comparison['p_value'])}",7.1,MUTED)
    a.text(column,55,f"霍尔姆校正 p = {fmt(adj)} {sign} {alpha:g}",6.85,TEAL,bold=True)
    a.text(column,73,"混合组与单轮模型组",7.1,INK,bold=True)
    a.text(column,88,f"霍尔姆校正 p = {fmt(other['holm_adjusted_p'])}",7.1,MUTED)

    styles = {"重构完成":(TEAL,""),"安全拦截":(ALERT,"−"),
              "工装冲突":(STEEL,"diamond"),"未识别":(CLOUD,"x")}
    for x,(label,sty) in zip((185,260,335,410),styles.items()):
        b.cellkey(x,5.5,sty,label)
    n, split, gap = len(d["ids"]), d["split"], 8
    left = 61
    pitch = (b.w-left-gap)/n
    xs = [left+(i+.5)*pitch+(gap if i>=split else 0) for i in range(n)]
    for x0,x1,label in ((0,split-1,"基础变更"),(split,n-1,"口语、撤销与复合变更")):
        start, end = xs[x0]-pitch*.46,xs[x1]+pitch*.46
        b.mid((start+end)/2,21,label,7.2,INK,bold=True)
        b.rule(start,28,end,28,SILVER,.7)
    for x,cid in zip(xs,d["ids"]):
        b.mid(x,36,cid,SMALL,MUTED)
    ys = positions(49,b.h-7,len(d["groups"]))
    for i,(g,y) in enumerate(zip(d["groups"],ys)):
        b.text(0,y,g["label"],7.15,TEAL if i==2 else INK,bold=i==2)
        for x,state in zip(xs,g["states"]):
            b.cell(x,y,pitch-2.1,ys[1]-ys[0]-1.9,*styles[state])

    success = d["results"]
    grouped = defaultdict(list)
    for row in success:
        grouped[tuple(row[k] for k in ("before","after","delta","n","k","gap"))].append(row["case"])
    # Identical repeated outcomes share a row. All contributing case codes stay visible.
    lo, = {r["lo"] for r in success}
    hi, = {r["hi"] for r in success}
    c.key(203,5.5,GRAY,"变更前",filled=False,size=5.6)
    c.key(251,5.5,TEAL,"变更后")
    c.end(c.w,5.5,f"重构 {len(success)} 项，拦截后无效评估 {d['groups'][-1]['wasted']} 次",SMALL,MUTED)
    mass = Scale(104,221,10000,13000)
    count = Scale(366,c.w-34,0,max(r["n"] for r in success))
    c.text(0,23,"场景编号",SMALL,INK,bold=True)
    for x,title in ((mass.mid,"质量（kg）"),(257,"质量变化（kg）"),(323,"右塔余量（mm）"),(421,"合规候选数 / 评估数")):
        c.mid(x,23,title,SMALL,INK,bold=True)
    c.grid(mass,31,c.h-33,(10000,11000,12000,13000),labels=("10 000","11 000","12 000","13 000"))
    ys = positions(37,c.h-39,len(grouped))
    for y,(fields,cases) in zip(ys,grouped.items()):
        before,after,delta,n,k,gap = fields
        c.text(0,y,"、".join(cases),SMALL)
        c.pair(mass,y,before,after)
        c.mid(257,y,fmt(delta,1).replace("-","−") if delta else "0",7,TEAL if delta<0 else MUTED)
        c.mid(323,y,"—" if gap is None else fmt(gap,2),7,MUTED if gap is None else INK)
        c.rect(count.a,y-2.8,count(n)-count.a,5.6,GRID)
        c.rect(count.a,y-2.8,count(k)-count.a,5.6,STEEL,2)
        c.end(c.w-3,y,f"{k}/{n}",7,INK)
    c.text(0,c.h-5.5,f"全部重构场景的最小净距均为 {lo:g} → {hi:g} mm。右塔余量为可用净距扣除障碍物所需净距，横线表示未设该项。",SMALL,MUTED)
    return fig


def flange_figure(d):
    fig,a,b,c = layout(117,("加劲拼接法兰的利用率","螺栓轴力增量与法兰张开","接触与平衡校核"),
                       "top",((1.39,1),(.91,1.04)),gap=18)
    a.key(185,5.5,ALERT,"简化撬力法超限",marker="s",filled=False,size=5)
    a.key(282,5.5,TEAL,"采用 SHELL181 复核值",size=5)
    a.key(408,5.5,GRAY,"维持简化值",marker="D",filled=False)
    u = Scale(92,354,.5,1.15)
    a.text(0,24,"车型与站号",SMALL,INK,bold=True)
    a.mid(62,24,"站点类型",SMALL,INK,bold=True)
    a.mid(187,24,"利用率  U",7.2,INK,bold=True)
    a.mid(u(1),24,"限值 U = 1.0",7.05,ALERT,bold=True)
    a.mid(392,24,"简化值",SMALL,INK,bold=True)
    a.mid(460,24,"复核后",SMALL,INK,bold=True)
    a.grid(u,33,a.h-31,(.5,.6,.7,.8,.9,1.1),fmt_tick=lambda t:f"{t:.1f}")
    a.rule(u(1),33,u(1),a.h-31,ALERT,.85,"--")
    a.mid(u(1),a.h-23,"1.0",TICK,ALERT)
    rows = positions(42,a.h-39,len(d["stations"]))
    for y,st in zip(rows,d["stations"]):
        a.text(0,y,st["model"]+"  "+st["station"],7.1)
        a.mid(62,y,st["name"],SMALL,MUTED)
        x1, x2 = u(st["before"]), u(st["after"])
        col = ALERT if st["before"]>1 else GRAY
        if st["used"]:
            a.rule(x1,y,x2,y,SLATE,1.45,z=2)
            a.mark(x1,y,col,"s",5.2,False,lw=1.05)
            a.mark(x2,y,TEAL,"o",5.65)
        else:
            a.mark(x1,y,GRAY,"D",5.1,False,lw=.95)
        a.mid(392,y,fmt(st["before"],3),7.3,col)
        a.mid(460,y,fmt(st["after"],3) if st["used"] else "未替换",7.4,
              TEAL if st["used"] else MUTED,bold=st["used"])
    ref = next(st for st in d["stations"] if not st["used"])
    a.text(0,a.h-5.5,f"{ref['model']} 控制站的简化利用率低于限值，未采用子模型替换。",SMALL,MUTED)
    a.end(a.w,a.h-5.5,f"M1 仍有 {d['pending']} 个拼接站待核。",7.1,ALERT,bold=True)

    b.key(b.w-127,5.5,TEAL,"第 1、3 栓",size=4.05)
    b.key(b.w-60,5.5,STEEL,"第 2、4 栓",marker="s",filled=False,size=4.05)
    x12,x34,gap = Scale(60,112,-.03,.06),Scale(132,185,-.4,8.4),Scale(205,b.w-30,0,.32)
    b.text(0,25,"站号与荷载",SMALL,INK,bold=True)
    b.mid(x12.mid,25,"第 1、2 栓（kN）",TICK,INK,bold=True)
    b.mid(x34.mid,25,"第 3、4 栓（kN）",TICK,INK,bold=True)
    b.mid((gap.a+b.w)/2,25,"峰值张开（mm）",TICK,INK,bold=True)
    low = b.h-44
    b.grid(x12,35,low,(-.03,0,.03,.06),labels=("−0.03","0","0.03","0.06"),zero=0)
    b.grid(x34,35,low,(0,4,8),zero=0)
    b.grid(gap,35,low,(0,.15,.3),zero=0)
    yy = positions(44,low-9,len(d["observations"]))
    previous = ""
    for i,(y,row) in enumerate(zip(yy,d["observations"])):
        if row["station"] != previous:
            b.text(0,y,row["station"],SMALL,INK,bold=True)
            if i:
                b.rule(0,(y+yy[i-1])/2,b.w,(y+yy[i-1])/2,GRID,.58)
        previous = row["station"]
        b.end(48,y,row["load"],TICK,MUTED)
        for j,v in enumerate(row["delta"]):
            s = x12 if j<2 else x34
            sy = y+(-2.45 if j%2==0 else 2.45)
            col = TEAL if j%2==0 else STEEL
            b.rule(s(0),sy,s(v),sy,col,.85,z=3)
            b.mark(s(v),sy,col,"o" if j%2==0 else "s",3.3,filled=j%2==0)
        b.rect(gap.a,y-2.5,gap(row["gap"])-gap.a,5,BLUE,2)
        b.end(b.w,y,fmt(row["gap"],3),SMALL,INK)
    comp,*tens = d["observations"]
    positive = [r["peak"] for r in tens]
    b.text(0,b.h-21,f"受拉站单栓最大增量为 +{min(positive):.1f} 至 +{max(positive):.1f} kN。",7,TEAL,bold=True)
    b.text(0,b.h-6,f"受压站最大正增量为 {comp['peak']:g} kN。装配预紧状态为增量基准。",SMALL,MUTED)

    c.end(c.w,5.5,f"{d['n']} 个拼接工况",SMALL,MUTED)
    c.text(0,25,"校核量",SMALL,INK,bold=True)
    c.mid(c.w*.54,25,"最大值",SMALL,INK,bold=True)
    c.end(c.w,25,"限值",SMALL,INK,bold=True)
    c.rule(0,34,c.w,34,SILVER,.65)
    exps = str.maketrans("-0123456789","⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
    for i,(y,m) in enumerate(zip((45,63,81),d["residuals"])):
        value = m["high"]
        if value < .0001:
            mantissa,exponent = f"{value:.2e}".split("e")
            disp = mantissa+" × 10"+str(int(exponent)).translate(exps)
        else:
            disp = fmt(value,6 if i==0 else 4)
        c.text(0,y,m["title"],7)
        c.mid(c.w*.54,y,disp+(" " if m["unit"]=="mm" else "")+m["unit"],7.05,TEAL,bold=True)
        c.end(c.w,y,m["limit"],7.05,MUTED)
    c.rule(0,91,c.w,91,SILVER,.65)
    c.text(0,103,f"受拉站 {d['nr']} 个工况的 RST 轴力最大读回差",SMALL,MUTED)
    c.end(c.w,103,f"{d['axial']:g} N",7.2,TEAL,bold=True)
    c.text(0,121,"壳单元数",SMALL,MUTED)
    c.end(c.w,121,f"{min(d['mesh']):,}–{max(d['mesh']):,}".replace(","," "),7.1,INK)
    c.text(0,c.h-17,"记录中缺少同站同工况的多级网格数据，",SMALL,MUTED)
    c.text(0,c.h-5,"尚不能判定网格收敛性。",SMALL,MUTED)
    return fig


def drawing_figure(d):
    fig,a,b,c = layout(116,("三路二维出图质量","整车制造包的下料修正与图样复用","出图耗时与计时范围"),
                       "top", ((.96,1.08),(1.16,1)), gap=18)
    groups = d["groups"]
    colors = (SILVER, BLUE, TEAL)
    a.text(111,5.5,f"{d['n']} 种零件及 {d['assemblies']} 套子装配",SMALL,MUTED)
    for x,color,g in zip((258,337,412),colors,groups):
        a.rect(x,2,10,7,color)
        a.text(x+14,5.5,g["label"],SMALL,INK)
    start, top, bottom = 32,36,a.h-37
    a.text(0,21,"通过率（%）",SMALL,MUTED)
    yscale = Scale(bottom,top,0,1)
    for v in (0,.25,.5,.75,1):
        y = yscale(v)
        a.end(start-8,y,str(round(v*100)),SMALL,MUTED)
        a.rule(start,y,a.w,y,SLATE if v==0 else GRID,.7 if v==0 else .45)
    pitch = (a.w-start)/len(groups[0]["scores"])
    width = 15
    for i,metric in enumerate(groups[0]["scores"]):
        xc = start+(i+.5)*pitch
        a.mid(xc,bottom+12,metric["label"],7.3,INK,bold=True)
        for j,(group,col) in enumerate(zip(groups,colors)):
            item = group["scores"][i]
            centre = xc+(j-1)*(width+2.1)
            y = yscale(item["p"])
            if item["k"]:
                a.rect(centre-width/2,y,width,bottom-y,col,2)
            else:
                a.rule(centre-width/2,bottom,centre+width/2,bottom,col,2.3,z=3)
            if (i,j) in {(1,1),(3,1),(4,2)}:
                a.mid(centre,top-9,rate_text(item),7.1,TEAL if j==2 else STEEL,bold=True)
    part = groups[1]["parts"]
    a.text(0,a.h-5,
           f"原生关联的零件尺寸完整率为 {part['numerator']}/{part['denominator']}，柱图计入子装配。",SMALL,MUTED)
    a.end(a.w,a.h-5,f"制造包有 {groups[-1]['missing']} 项缺图，无重叠率仅按有图样本计算。",SMALL,MUTED)

    b.text(0,24,"车型",SMALL,INK,bold=True)
    addon, design = Scale(28,110,0,150),Scale(143,b.w-8,0,60)
    b.mid(addon.mid,24,"斜切毛坯最大补长（mm）",SMALL,INK,bold=True)
    b.mid(design.mid,24,"法兰件数与图样数",SMALL,INK,bold=True)
    for scale,ticks in ((addon,(0,50,100,150)),(design,(0,20,40,60))):
        b.rule(scale.a,b.h-48,scale.b,b.h-48,SLATE,.6)
        b.rule(scale.a,38,scale.a,b.h-48,SLATE,.6)
        b.grid(scale,b.h-50.5,b.h-47.5,ticks,zero=0)
    for y,v in zip(positions(53,b.h-59,len(d["vehicles"])),d["vehicles"]):
        b.text(0,y,v["name"],7.1,INK,bold=True)
        x = addon(v["max_mm"])
        b.rect(addon.a,y-3.8,x-addon.a,7.6,TEAL,2)
        b.mid(addon.mid,y-10.5,"+"+fmt(v["max_mm"],2),7.05,TEAL,bold=True)
        b.pair(design,y,v["nplate"],v["ndrawing"])
        b.mid(design.mid,y-10.5,f"{v['nplate']} 件 → {v['ndrawing']} 种",SMALL,INK,bold=True)
    b.key(0,b.h-22,GRAY,"法兰实例",filled=False,size=5.4)
    b.key(61,b.h-22,TEAL,"独立图样")
    b.text(0,b.h-5,"补长为锯切毛坯长与杆件轴线长之差。",SMALL,MUTED)

    s = Scale(41,c.w-112,-2,3)
    c.text(0,24,"出图方式",SMALL,INK,bold=True)
    c.mid(s.mid,24,"累计耗时（对数轴）",SMALL,INK,bold=True)
    c.mid(c.w-85,24,"累计（s）",SMALL,INK,bold=True)
    c.mid(c.w-51,24,"计时件数",SMALL,INK,bold=True)
    c.end(c.w,24,"均值（s）",SMALL,INK,bold=True)
    c.grid(s,33,c.h-54,(-2,-1,0,1,2,3),labels=("0.01","0.1","1","10","100","1 000"))
    for j,(y,g,col) in enumerate(zip(positions(41,c.h-62,len(groups)),groups,(GRAY,STEEL,TEAL))):
        c.text(0,y,g["label"],SMALL,col,bold=j==2)
        seconds = g["seconds"]
        if not 0 < seconds < math.inf:
            raise ValueError("对数轴要求计时为有限正数")
        x = s(math.log10(seconds))
        c.mark(x,y,col,("D","s","o")[j],4.8,filled=j==2)
        c.mid(c.w-85,y,fmt(seconds,5 if seconds<1 else 2),7.05,col,bold=j==2)
        c.mid(c.w-51,y,g["timed"],SMALL,INK)
        c.end(c.w-2,y,fmt(g["avg"],5 if g["avg"]<1 else 2),7.1,col,bold=j==2)
    c.rule(0,c.h-37,c.w,c.h-37,SILVER)
    c.text(0,c.h-26,"整批用时",SMALL,INK,bold=True)
    c.end(c.w,c.h-26,f"原生关联 {d['batch']:.2f} s    两台整车制造包 {d['full']:.2f} s",SMALL,INK)
    c.text(0,c.h-8,"计时环节各异。外部基线仅报告逐图累计，未单列整批计时。",SMALL,MUTED)
    return fig


PLOTTERS = (norm_figure, suite_figure, bridge_figure, steering_figure, flange_figure, drawing_figure)


def pixels_proof(fig, stem):
    """Independently encode a lossless 600 dpi print proof in memory and compare the PNG."""
    with io.BytesIO() as proof:
        proof.name = stem+".tiff"
        fig.savefig(proof, format="tiff", dpi=600)
        proof.seek(0)
        with Image.open(proof) as img:
            check(img.format=="TIFF", "内存印刷样张无法读回")
            return hashlib.sha256(img.convert("RGBA").tobytes()).hexdigest()


def render(index):
    from figure_audit import source_check, final_gates
    stem = STEMS[index-1]
    counts = source_check(SKILL,stem)
    data, evidence = prepare(index)
    fn = PLOTTERS[index-1]
    fig = fn(data)
    try:
        alignment = require_matplotlib_panel_alignment(
            fig, json_out=HOME/(stem+".alignment.json"), overlay_svg=HOME/(stem+".alignment.svg"),
            tolerance_pt=1.5, gutter_tolerance_pt=1.5, require_panel_labels=True, strict=True)
        check(alignment["verdict"]=="PASS" and len(fig.axes)==3,"面板对齐未通过")
        check([ax.get_gid() for ax in fig.axes] == list("abc"), "缺少面板")
        artist_text = [t.get_text() for ax in fig.axes for t in ax.texts if t.get_visible() and t.get_text()]
        fig.savefig(HOME/(stem+".pdf"),dpi=600,metadata={"CreationDate":None,"ModDate":None})
        fig.savefig(HOME/(stem+".svg"),dpi=600,metadata={"Date":None})
        fig.savefig(HOME/(stem+".png"),dpi=600)
        proof = pixels_proof(fig,stem)
        final_gates(SKILL,index,alignment,counts,width_mm,fig.get_figheight()*25.4,
                    artist_text,proof,evidence)
    finally:
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("figures",nargs="*",type=int,help="选填图号，按输入顺序生成")
    args = parser.parse_args()
    indices = args.figures or list(range(1,len(STEMS)+1))
    check(all(1 <= i <= len(STEMS) for i in indices),"图号超出范围")
    for index in indices:
        render(index)



if __name__=="__main__":
    try:
        main()
    finally:
        _scratch.cleanup()
