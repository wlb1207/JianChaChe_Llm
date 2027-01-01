"""Native chart specifications. X offsets are category slots, never offsets to a measured variable."""
from __future__ import annotations
from dataclasses import dataclass,field
from collections import Counter
import math
from evidence import (rag_stats, suite_stats, suite_names, arm_stats, learning, p_holm, actions, prior_anti, tot,
                      front, regrets, factor, nlabels, groups, steer_stats, steer_p, m1, gate, vv, metric_names,
                      draw_labels, draw_rate, times, rawtime, draw_names, bpath,npath,ids,static_max,trace,chosen,
                      R, ragn, il, sids, bridges, D, common, neg, nkeys, cases, obstacles)

BLUE='#0F4D92'
RED='#B64342'
GREEN='#2A8C82'
ICE='#A9C8E2'
PURPLE='#7C3AED'
BLACK='#000000'
WHITE='#FFFFFF'
INKS=(BLUE,RED,GREEN,ICE,PURPLE)
PALETTE=[*INKS,BLACK,WHITE]
W=518.4
H=213.6
HH=235.2
SIDE=259.2
TICK=7.35
AXIS=8.4
@dataclass
class Plot:
    name:str
    x:list
    y:list
    kind:str='line'
    color:str=BLUE
    colors:list|None=None
    marker:int=2
    width:float=1.02
    ms:float=4.6
    dash:int=0
    right:bool=False
    unit:str=''
    role:str='observation'
    bar_indices:tuple=()
    def __post_init__(self):
        assert self.color in INKS or (self.color==WHITE and self.role=='knockout')
        assert len(self.x)==len(self.y) and self.x
        assert not self.colors or len(self.colors)==len(self.y)
        assert not self.colors or all(c in INKS for c in self.colors)
        assert all(y is None or math.isfinite(y) for y in self.y)
@dataclass
class Chart:
    id:str
    tag:str
    heading:str
    source:str
    xlim:tuple
    ylim:tuple
    ylabel:str
    xlabel:str=''
    xlabels:list=field(default_factory=list)
    rlim:tuple=()
    rlabel:str=''
    ylog:bool=False
    ydec:int=-1
    w:float=SIDE
    h:float=H
    left:float=36.
    top:float=41.
    pw:float=211.
    ph:float=135.
    tick:float=TICK
    xtick:float=TICK
    xtick2:float=7.
    notes:list=field(default_factory=list)
    legend:list=field(default_factory=list)
    plots:list=field(default_factory=list)
    @property
    def right(self):return self.left+self.pw
    @property
    def bottom(self):return self.top+self.ph
    @property
    def cx(self):return self.left+self.pw*.5
    @property
    def cy(self):return self.top+self.ph*.5
    def fx(self,x):return self.left+self.pw*(x-self.xlim[0])/(self.xlim[1]-self.xlim[0])
    def fy(self,y,r=False):
        a,b,_=self.rlim if r else self.ylim
        if self.ylog and not r:a,b,y=map(math.log10,[a,b,y])
        return self.top+self.ph*(b-y)/(b-a)
    def series(self,*args,**opts):
        p=Plot(*args,**opts)
        for x,y in zip(p.x,p.y):
            if y is not None:
                assert self.left-.01<=self.fx(x)<=self.right+.01 and self.top-.01<=self.fy(y,p.right)<=self.bottom+.01,(self.id,p.name,x,y)
        self.plots.append(p)
        return self
    def note(self,x,y,s,fs=7.5,color=BLACK,align='center',angle=0,bold=False):
        self.notes.append([x,y,s,fs,color,align,angle,bold])
        return self

def values(lim,log=False):
    a,b,d=lim
    if log:
        return [10.**i for i in range(round(math.log10(a)),round(math.log10(b))+1)]
    return [round(d*i,9) for i in range(math.ceil(a/d-1e-7),math.floor(b/d+1e-7)+1)]

def tick_lab(v,dec=-1):
    return (f'{v:.{dec}f}' if dec>=0 else f'{v:g}').replace('-','−')

def hatch_segments(cx,top,bottom,span,slant,pitch=5.1,pad=.55):
    """Clip parallel strokes in physical points, retaining the measured bar height."""
    x0,x1=cx-span*.5+pad,cx+span*.5-pad
    y0,y1=top+pad,bottom-pad
    assert x0<x1 and y0<y1 and slant in (-1,1)
    t=y0-(x1-x0)+pitch*.5
    while t<y1:
        lo=max(0.,y0-t)
        hi=min(x1-x0,y1-t)
        if hi-lo>.68:
            def at(z):return ((x0+z if slant==1 else x1-z),t+z)
            yield at(lo),at(hi)
        t+=pitch

def add_hatching(b,data,indices,span,slant,ink,name):
    # Decorative coordinates have no scientific interpretation.
    segs=[]
    for idx in indices:
        x,y=data[idx][:2]
        segs.extend(hatch_segments(b.fx(x),b.fy(y),b.fy(0),span,slant))
    xx,yy=[],[]
    for seg in segs:
        for u,v in seg:
            xx.append(b.xlim[0]+(u-b.left)/b.pw*(b.xlim[1]-b.xlim[0]))
            yy.append(b.ylim[1]-(v-b.top)/b.ph*(b.ylim[1]-b.ylim[0]))
        xx.append(None);yy.append(None)
    b.series(name,xx,yy,'line',ink,width=.55,role='hatch',bar_indices=tuple(indices))
    return b

def bars(b,data,unit='%',ci=False,caps=.05):
    b.series('分组观测',[r[0] for r in data],[r[1] for r in data],'column',colors=[r[2] for r in data],unit=unit)
    if b.id=='G41b':
        add_hatching(b,data,(1,4,7),18.05,-1,ICE,'单模型斜纹')
    if b.id=='G51a':
        add_hatching(b,data,(1,),25.85,-1,BLUE,'混合搜索斜纹')
        add_hatching(b,data,(2,),25.85,1,ICE,'无记忆反斜纹')
    if ci:
        xx,yy=[],[]
        for x,y,c,lo,hi in data:
            if lo is None:continue
            xx.extend([x-caps,x+caps,x,x,x-caps,x+caps,None])
            yy.extend([lo,lo,lo,hi,hi,hi,None])
        # White paper knockout preserves contrast against both dark and light fills.
        b.series('区间留白',xx,yy,'line',WHITE,width=1.55,role='knockout')
        b.series('威尔逊区间',xx,yy,'line',BLUE,width=.72,unit='%',role='interval')
    return b

def blocks(title,colors,shapes=None):
    return [(('box' if not shapes else shapes[i]),col,txt) for i,(col,txt) in enumerate(zip(colors,title,strict=True))]
PAGES={}
def new(*args,**kw):
    b=Chart(*args,**kw);PAGES[b.id]=b;return b

# 4-1. Neither continuous MRR nor a missing baseline is assigned a binomial interval.
b=new('G41a','a',f'规范检索与非法放宽拦截','RAG',(.5,3.5,1),(0,115,20),'检索得分或拦截率 (%)',
      xlabels=['首位命中','平均倒数排名','放宽拦截'])
b.legend=blocks(['词项重叠','规范检索','约束仲裁'],[ICE,BLUE,GREEN])
data=[]
for j,row in enumerate(rag_stats[:2]):
    x1=1+(j-.5)*.465
    data.append([x1,row[3],[ICE,BLUE][j],row[4],row[5]])
for j,row in enumerate(rag_stats[:2]):
    data.append([2+(j-.5)*.465,row[-1]*100,[ICE,BLUE][j],None,None])
data.append([3,rag_stats[-1][3],GREEN,*rag_stats[-1][4:6]])
bars(b,data,ci=True,caps=.073)
for x,y,co,lo,hi in data:
    b.note(b.fx(x),b.fy(hi if hi is not None else y)-6.2,f'{y:.2f}' if y!=100 else f'{y:g}',7.0)
b.note(b.cx,202,f'{R["pack_count"]} 套规范，{ragn} 道查找题，{il["attempts"]} 次放宽请求',7.75,BLACK)
b=new('G41b','b','需求解析的分项通过率','Suite',(.5,3.5,1),(0,115,20),'通过率 (%)',
      xlabels=['严格匹配','下游通过','规范仲裁'])
cols=[GREEN,RED,BLUE]
b.legend=blocks(suite_names,cols,['box','hatch','box'])
data=[]
for ix,lab in enumerate(b.xlabels,1):
    for j,method in enumerate(suite_names):
        row=next(r for r in suite_stats if r[:2]==[lab,method])
        x=ix+(j-1)*.29
        data.append([x,row[4],cols[j],row[5],row[6]])
        if j==2:b.note(b.fx(x),b.fy(row[6])-6.8,f'{row[4]:.1f}',7.15,BLUE,bold=True)
bars(b,data,ci=True,caps=.055)
b.note(b.cx,202,f'每组 {suite_stats[0][3]} 题，误差棒为威尔逊 95% 区间',7.7,BLACK)

# 5-1. Right-hand quantities remain on a true second native axis.
b=new('G51a','a','六臂配对消融','Arms',(.5,6.5,1),(0,120,20),'可行率 (%)',xlabels=['自由提案','NSGA-II','无记忆','打乱记忆','在线因果','强规则'],
      rlim=(0,8,2),rlabel='首次可行均分',left=32,pw=195,h=226.8,xtick=7.0)
cols=[RED,ICE,PURPLE,ICE,BLUE,GREEN]
b.legend=[('box',BLUE,'可行率'),('line4',RED,'首次可行均分（右轴）')]
bars(b,[[i,r[3],col] for i,(r,col) in enumerate(zip(arm_stats,cols),1)])
b.series('首次可行均分',list(range(1,7)),[r[4] for r in arm_stats],'series',RED,marker=4,width=.92,ms=4.45,right=True)
for i,r in enumerate(arm_stats,1):
    mid=abs(b.fy(r[3])-b.fy(r[4],True))<15
    y=b.fy(r[3])-7 if not mid else b.fy(r[3])+10
    b.note(b.fx(i),y,(f'{r[3]:.1f}' if r[3] not in (0,100) else f'{r[3]:g}'),7.15,
           RED if i==1 else WHITE if mid and cols[i-1]!=ICE else BLACK,bold=(i==5))
b.note(b.cx,202,f'在线因果与自由提案配对，霍尔姆校正 p = {p_holm:.5f}',7.35)
b.note(b.cx,216,f'双环无效动作率    V5.0  {actions[0][-1]:.1f}%   →   V5.1  {actions[1][-1]:.1f}%',7.9,BLUE)
# Each X value is an ordinal category. Only the first category needs a dodge.
B01_SHIFT={2:-.06,3:.20,8:-.20,10:.12}
b=new('G51b','b','跨桥知识积累与 PI-GP 内环实评','Learning',(.5,len(bridges)+.5,1),(0,150,30),'在线因果知识条数',
      xlabels=[x.split('-')[1] for x in bridges],rlim=(0,75,15),rlabel='双环累计次数',left=32,pw=195,h=226.8,xtick=6.55)
b.legend=[('line2',BLUE,'活跃边'),('line1',RED,'反模式'),('line3',PURPLE,'触发（右）'),('line4',GREEN,'通过（右）')]
for j,nm,c,sy,sty,rt in [(2,'活跃因果边',BLUE,2,0,False),(3,'反模式',RED,1,1,False),
                          (8,'累计触发',PURPLE,3,0,True),(10,'累计通过',GREEN,4,1,True)]:
    xx=[u[1]+(B01_SHIFT[j] if not i else 0) for i,u in enumerate(learning)]
    b.series(nm,xx,[u[j] for u in learning],'series',c,marker=sy,width=.73,ms=2.70,dash=sty,right=rt)
b.note(b.cx,202,f'反模式先验 {prior_anti} 条，首桥后 {learning[0][3]} 条，末桥后 {learning[-1][3]} 条',7.4)
b.note(b.cx,216,f'三臂共触发 {tot[0]} 次，实评通过 {tot[2]}/{tot[1]}（{100*tot[2]/tot[1]:.1f}%）',7.85,PURPLE)

# 5-2. Distinct scenarios can share the exact location in the 2D projection.
selected={r[0][-3:]:r for r in front if r[2]}
selected_xy={(r[3],r[5]) for r in selected.values()}
frequency=Counter((r[3],r[5]) for r in front)
other_xy=sorted(set(frequency)-selected_xy)
shared_xy=[u for u in other_xy if frequency[u]>1]
single_xy=[u for u in other_xy if frequency[u]==1]
b=new('G52a','a','五目标前沿的二维投影','Front',(11250,14750,500),(29.5,40.5,2),'采购运输费用 (万元)',
      xlabel='整车质量 (kg)',left=35,pw=211,xtick=7.0)
b.legend=[('dot2',GREEN,'单场景'),('dot1',RED,'多场景重合'),('dot4',BLUE,'谈判选中'),('dot3',PURPLE,'N03 选中')]
def frontplot(b):
    use=lambda x,y:b.xlim[0]<=x<=b.xlim[1] and b.ylim[0]<=y<=b.ylim[1]
    zoom=b.id!='G52a'
    # X and Y are never displaced. Two small-multiple insets show the dense bands.
    def band(p):
        x,y=p
        if 12885<=x<=13245 and 31.50<=y<=31.695:return 1
        if 13105<=x<=13365 and 33.967<=y<=34.121:return 2
        return 0
    for n,c,sy,ms,rs in [('单场景候选',GREEN,2,3.65,single_xy),
                         ('多场景同坐标候选',RED,1,3.25,shared_xy),
                         ('谈判选中',BLUE,4,5.2,[(r[3],r[5]) for key,r in selected.items() if key!='N03']),
                         ('谈判选中 N03',PURPLE,3,4.65,[(selected['N03'][3],selected['N03'][5])])]:
        cluster={}
        for u in rs:
            if not use(*u):continue
            group=0 if zoom else band(u)
            cluster.setdefault(group,[]).append(u)
        for group,pairs in cluster.items():
            size=ms
            if group==1:size={1:.8,2:.85,3:2.1,4:1.2}[sy]
            if group==2:size=1.15
            b.series(n+('' if group==0 else '（密集区 '+str(group)+'）'),
                     [x for x,y in pairs],[y for x,y in pairs],'scatter',c,marker=sy,ms=size,unit='万元')
frontplot(b)
for key,dx,dy in [('N01',-5,-8),('N02',-1,-9)]:
    r=selected[key];b.note(b.fx(r[3])+dx,b.fy(r[5])+dy,key,7.5,BLUE,bold=True)
b.note(b.fx(13050),b.fy(30.50),'N03–N05',7.25,BLACK)
bi=new('G52zoom','','选中解局部放大','Front',(12885,13245,100),(31.50,31.695,.05),'',left=27,pw=96,top=13,ph=42,
       w=130.8,h=69.6,tick=6.25,xtick=6.25,ydec=2)
frontplot(bi)
for key,dx,dy in [('N04',.2,-9.0),('N05',4,10.0),('N03',-11,6.6)]:
    r=selected[key];bi.note(bi.fx(r[3])+dx,bi.fy(r[5])+dy,key,6.5,PURPLE if key=='N03' else BLUE,bold=True)
bc=new('G52cost','','34 万元附近放大','Front',(13105,13365,100),(33.967,34.121,.05),'',left=27,pw=60,top=15,ph=40,
       w=94.8,h=72.0,tick=6.25,xtick=6.25,ydec=2)
frontplot(bc)
b=new('G52b','b','共同推荐场景的决策后悔值','Regret',(.5,3.5,1),(.0001,1.,1),'平均后悔值（对数刻度）',
      xlabels=nlabels,left=40,pw=211,ylog=True)
b.note(b.cx,27,f'规则加权和固定算法分别为谈判的 {factor[1]:.1f} 倍和 {factor[2]:.1f} 倍',7.5)
bars(b,[[i,v,c] for i,(v,c) in enumerate(zip(regrets,[BLUE,GREEN,PURPLE]),1)],unit='')
for i,y in enumerate(regrets,1):
    b.note(b.fx(i),b.fy(y)-7.3,f'{y:.6f}',7.65,BLUE if i==1 else BLACK,bold=i==1)
b.note(b.cx,202,'N01–N05 等权平均，N06 单列于表',7.7,BLACK)

# 5-3. Eight post-hoc semantic groupings plus the sealed overall result.
b=new('G53','', '设计变更的分组处理率','Steer',(.5,len(groups)+1.5,1),(0,118,20),'正确处理率 (%)',
      xlabels=[*groups,'总体'],w=W,left=38,pw=467,top=32,ph=131,h=201.6,xtick=8)
b.legend=[('box',GREEN,'固定规则'),('box',BLUE,'V4.3 神经符号热重构'),('error',BLUE,'威尔逊 95% 区间')]
data=[]
for i,lab in enumerate(b.xlabels,1):
    for j,c in enumerate([GREEN,BLUE]):
        r=steer_stats[(i-1)*3+j]
        x=i+(j-.5)*.424
        data.append([x,r[4],c,r[5],r[6]])
        b.note(b.fx(x),b.fy(r[6])-7,f'{r[2]}/{r[3]}',7.45 if i<=8 else 8.,c,bold=i==9)
bars(b,data,ci=True,caps=.087)
b.note(b.cx,190,f'总体    固定规则 {steer_stats[-3][4]:.2f}%     热重构 {steer_stats[-2][4]:g}%     霍尔姆校正 p = {steer_p:.5f}',8.4)


# 5-4. The screening threshold and calibrated contact metric both use the archival definition.
b=new('G54a','a','法兰站升级前后的利用率','Stations',(.5,len(m1)+.5,1),(.45,1.16,.1),'利用率',
      xlabel='拼接法兰站序',ydec=1)
b.legend=[('line3',RED,'简化公式'),('line2',BLUE,'SHELL181 精算'),('dash',RED,'升级门槛')]
b.series('升级门槛',[.5,len(m1)+.5],[gate,gate],'line',RED,width=.88,dash=1)
for ix,key,col,sy in [(2,'简化公式',RED,3),(3,'单栓综合利用率',BLUE,2)]:
    b.series(key,[r[0] for r in m1],[r[ix] for r in m1],'series',col,marker=sy,width=1.02,ms=4.8)
b.note(b.cx,b.fy(.851),f'{len(m1)} 个站点均触发升级',8.0,RED)
b.note(b.cx,b.fy(.772),'接触精算后单栓综合利用率均低于 1.0',7.8,BLUE)
b=new('G54b','b','原生求解相对评估器的偏差','VV',(.5,5.5,1),(-7.45,1.25,1),'有符号相对误差 (%)',
      xlabels=['质量','峰值应力','悬臂挠度','屈曲系数','步行基频'])
b.legend=blocks(ids,[BLUE,GREEN])
rows=[]
for i,met in enumerate(metric_names,1):
    for j,cid in enumerate(ids):
        r=next(r for r in vv if r[0]==cid and r[1]==met)
        x=i+(j-.5)*.424
        rows.append([x,r[-1],[BLUE,GREEN][j]])
        if i==4 or i==5 and j==0:b.note(b.fx(x),b.fy(r[-1])+7,f'{r[-1]:.2f}'.replace('-','−'),7.0)
b.series('零偏差',[.5,5.5],[0.,0.],'line',BLUE,width=.35,role='reference')
bars(b,rows)
walk_x,walk_err,_=rows[-1]
assert walk_err==next(q[-1] for q in vv if q[0]==ids[1] and q[2]=='f1_walk_hz')
walk_label=f'{walk_err:.3f}%'.replace('-','−')
b.note(b.fx(4.47),b.fy(.68),walk_label,7.25,GREEN,bold=True)
# The leader ends at the top of the unscaled N05 bar. The bar retains its measured height.
b.series('步行基频引线',[4.86,walk_x,walk_x,walk_x-.043,walk_x,walk_x+.043],
         [.68,.68,.019,.204,.019,.204],'line',GREEN,width=.58,role='leader')
assert all(abs(row[-1])<1.e-6 for row in vv if row[2]=='mass_kg')
b.note(b.fx(1),b.fy(.54),'≈ 0',7.55,BLACK)
b.note(b.cx,202,f'应力与挠度的最大绝对偏差为 {static_max:.3f}%',7.6,BLACK)

b=new('G54zoom','','静力偏差放大 (%)','VV',(.5,2.5,1),(-.52,.32,.2),'',xlabels=['峰值应力','悬臂挠度'],
      left=24,pw=81,top=15,ph=54,w=113.4,h=84.0,tick=6.55,xtick=6.7,ydec=1)
b.series('零偏差',[.5,2.5],[0.,0.],'line',BLUE,width=.39,role='reference')
bars(b,[[x-1,y,c] for x,y,c in rows if 1.5<x<3.5])

# 6-1. Individual dots use ordered slots within a category, not additional measurements.
b=new('G61a','a','出图质量与属性一致性','Drawing',(.5,4.5,1),(0,115,20),'通过率 (%)',
      xlabels=['几何保真','尺寸完整','无重叠','BOM 一致'])
b.legend=blocks(['原生关联','STEP 三视图','语义 IR'],[GREEN,ICE,BLUE])
data=[]
for i,met in enumerate(draw_labels,1):
    for j,c in enumerate([GREEN,ICE,BLUE]):
        row=next(z for z in draw_rate if z[:2]==[met,draw_names[j]])
        x=i+(j-1)*.29
        data.append([x,row[4],c])
        if row[4]==0:b.note(b.fx(x),b.fy(0)-9,'0',7.45)
bars(b,data)
b.note(b.cx,202,f'{D["part_count"]} 个零件与 {D["subassembly_count"]} 个子装配，按各指标有效分母统计',7.4,BLACK)
b=new('G61b','b','单目标出图耗时分布','Time',(.5,3.5,1),(.001,100.,1),'单目标耗时 (s)',xlabels=draw_names,
      ylog=True,left=40,pw=211)
b.legend=[('open2',GREEN,'原生关联'),('open1',ICE,'STEP 三视图'),('open4',BLUE,'语义 IR'),('line',RED,'算术均值')]
for i,row in enumerate(times,1):
    b.series(row[0]+'均值',[i-.43,i+.43],[row[5],row[5]],'line',RED,width=.42,unit='s',role='mean')
for i,(row,col,sy) in enumerate(zip(times,[GREEN,ICE,BLUE],[2,1,4]),1):
    vals=[r[-1] for r in rawtime if r[0]==row[0]]
    xs=[i-.397+.794*k/(len(vals)-1) for k in range(len(vals))]
    b.series(row[0],xs,vals,'scatter',col,marker=sy,ms=1.23 if sy!=1 else 1.43,unit='s',role='open')
    b.note(b.fx(i),b.fy(max(vals))-8.0,f'{row[5]:.3f} s' if i!=3 else f'{row[5]*1000:.3f} ms',7.55,
           BLUE if col==ICE else col,bold=True)
b.note(b.cx,202,f'计时目标分别为 {times[0][2]}、{times[1][2]}、{times[2][2]} 个，语义路径缺图 {times[2][3]} 个',7.6,BLACK)

# 5-5. Additional native graphs for the two trajectories in the mixed-media figure.
b=new('G55a','a','右塔管槽的失效消除','B12',(.55,6.45,1),(12500,16500,1000),'候选质量 (kg)',
      xlabel='实评槽号',rlim=(-.5,7.5,1),rlabel='失效项数',left=39,pw=165,top=41,ph=123,w=235.2,h=199.2)
b.legend=[('line2',BLUE,'候选质量'),('line3',RED,'失效项数（右轴）'),('dot4',PURPLE,'保留解')]
b.series('实评质量',[r[0] for r in bpath],[r[2] for r in bpath],'series',BLUE,marker=2,ms=4.3,width=1.12,unit='kg')
b.series('失效项数',[r[0] for r in bpath],[r[3] for r in bpath],'series',RED,marker=3,ms=4.45,dash=1,width=.96,right=True)
b.series('保留解',[r[0] for r in bpath if r[5]],[r[2] for r in bpath if r[5]],'scatter',PURPLE,marker=4,ms=6.5,unit='kg')
b.note(b.fx(3.7),b.fy(14350),'缩窄端塔并增设空间支撑',7.55,BLACK)
b.note(b.fx(3.7),b.fy(13950),'调整支承并加强弦杆',7.55,BLACK)
b.note(b.fx(3.7),b.fy(13550),f'第 {trace["selected_slot"]} 槽消除 {bpath[0][3]} 项失效',7.65,BLUE)
b=new('G55b','b','双障碍下的候选权衡','N05',(12860,13260,100),(31.05,34.65,.5),'采购运输费用 (万元)',
      xlabel='整车质量 (kg)',left=39,pw=165,top=41,ph=123,w=235.2,h=199.2,ydec=1)
b.legend=[('dot3',RED,'基线失效'),('dot2',GREEN,'可行候选'),('dot4',BLUE,'选中解')]
b.series('按候选实评序号连接',[r[4] for r in npath],[r[5] for r in npath],'line',BLUE,dash=1,width=.62)
for nm,c,s,rows in [('净空失效',RED,3,[npath[0]]),('前沿候选',GREEN,2,[r for r in npath if r[2] and not r[3]]),
                   ('谈判选中',BLUE,4,[r for r in npath if r[3]])]:
    b.series(nm,[r[4] for r in rows],[r[5] for r in rows],'scatter',c,marker=s,ms=5.8,unit='万元')
for r,lab,dx,dy,c in zip(npath,['基线','避障','选中','加腋'],[-1,0,-1,-2],[-9,-9,9,-9],[RED,GREEN,BLUE,GREEN]):
    b.note(b.fx(r[4])+dx,b.fy(r[5])+dy,f'{r[0]}  {lab}',7.25,c)
b.note(b.fx(12976),b.fy(33.89),'虚线为实评次序',7.2,BLACK)
b.note(b.fx(12976),b.fy(33.50),f'偏好输入 {len(chosen["preference_turns"])} 轮',7.2,BLACK)

GROUPS={'41':['G41a','G41b'],'51':['G51a','G51b'],'52':['G52a','G52b'],'53':['G53'],'54':['G54a','G54b'],'61':['G61a','G61b']}
if __name__=='__main__':
    print({k:len(p.plots) for k,p in PAGES.items()})
