"""Native chart specifications. X offsets are category slots, never offsets to a measured variable."""
from __future__ import annotations
from dataclasses import dataclass,field
from collections import Counter
import math
import evidence as ev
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
    legend_y:float=26.0
    custom_keys:list=field(default_factory=list)
    legend_fs:float=7.45
    title_fs:float=9.55
    extra_source:str=""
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


# Axis lengths, typographic measurements and offsets below are all in points.
# No drawing coordinate replaces an observation. Only categorical slots are dodged.
GROUPS={'51':['P51A','P51B','P51C'],'52':['P52A','P52B','P52C'],
        '53':['P53A','P53R','P53B'],'54':['P54A','P54R','P54B','P54F','P54C','P54S'],'55':['P55A','P55B']}
HEIGHT={'51':418.8,'52':439.2,'53':418.8,'54':630.,'55':619.2}
OFFSETS={'P51A':(0,0),'P51B':(0,205.2),'P51C':(SIDE,205.2),
         'P52A':(0,0),'P52B':(0,207.6),'P52C':(SIDE,207.6),
         'P53A':(0,0),'P53R':(SIDE,0),'P53B':(0,208.8),
         'P54A':(0,0),'P54R':(SIDE,0),'P54B':(0,210.),'P54F':(SIDE,210.),
         'P54C':(0,420.),'P54S':(SIDE,420.),
         'P55A':(SIDE,103.2),'P55B':(SIDE,410.4)}
def chart(id,tag,heading,src,xlim,ylim,yl,xl='',cats=None,wide=False,**kw):
    opts=dict(w=W if wide else SIDE,h=210.,left=36.,pw=470.4 if wide else 211.2,top=39.6,ph=123.6,
              tick=7.45,xtick=7.55,legend_fs=8.2 if wide else 7.45)
    opts.update(kw)
    return new(id,tag,heading,src,xlim,ylim,yl,xl,cats or [],**opts)
def fmt(v,n=2,signed=False):
    return (f'{v:+.{n}f}' if signed else f'{v:.{n}f}').replace('-','−')
def bar(b,ys,inks,hatch=None):
    data=[[i,val,c] for i,(val,c) in enumerate(zip(ys,inks,strict=True),1)]
    bars(b,data,unit='%' if '%' in b.ylabel else '')
    if hatch:
        i,col= hatch
        add_hatching(b,data,(i,),b.pw/(b.xlim[1]-b.xlim[0])*.782,-1,col,'区分类别的斜纹')
def dots(b,name,X,Y,c=BLUE,marker=2,size=5.2,op=False,unit=''):
    b.series(name,list(X),list(Y),'scatter',c,marker=marker,ms=size,role='open' if op else 'observation',unit=unit)
def ref(b,name,y,col=RED,style=1,th=.78):
    a,z,_=b.xlim
    b.series(name,[a+(z-a)*.02,z-(z-a)*.02],[y,y],'line',col,width=th,dash=style,role='reference')
def xylabel(b,x,y,val,dy=-9,fs=7.55,color=BLACK,bold=False,dx=0):
    b.note(b.fx(x)+dx,b.fy(y)+dy,val,fs,color,bold=bold)

# Fig. 5-1. Original Wilson limits, including an observed zero.
b=chart('P51A','a',f'V5.2 六组公平消融（{len(ev.cases)}/{ev.V["technical_outcomes"]["evolution_bridges"]} 桥）','Arms',(.5,6.5,1),(-6,118,20),'可行率 (%)',
        cats=[r[1] for r in ev.arm_stats],wide=True,xtick=8.15,ph=119.4,extra_source='Paired Holm')
b.legend=[('error',BLUE,'Wilson 95% 置信区间')]
colors=[GREEN,BLUE,ICE,ICE,PURPLE,RED]
data=[[i,r[4],col,r[5],r[6]] for i,(r,col) in enumerate(zip(ev.arm_stats,colors),1)]
bars(b,data,ci=True,caps=.077)
for i,row in enumerate(ev.arm_stats,1):
    xylabel(b,i,row[6],f'{row[2]}/{row[3]}   ({row[4]:.1f}%)',-8.65,8.1,BLUE if i==2 else BLACK,i==2)
b.note(b.cx,188.2,f'协同与自由提案的配对比较    Holm 校正 p = {ev.p_holm:.3f}    （{len(ev.tests)} 项探索性比较）',8.6)
b=chart('P51B','b','PI-GP 接收条件与严格改善','Inner',(.5,4.5,1),(0,119,20),'比例 (%)',
        cats=['旧版增重','无收益接收','两组改善','协同改善'],extra_source='InnerLog')
b.legend=[('box',RED,'V5.1 在线因果'),('box',BLUE,'V5.2 两组'),('box',GREEN,'V5.2 协同')]
bar(b,[r[4] for r in ev.pi[:4]],[RED,BLUE,BLUE,GREEN])
for i,row in enumerate(ev.pi[:4],1):
    xylabel(b,i,row[4],f'{row[2]}/{row[3]}',-17,7.7)
    xylabel(b,i,row[4],f'{row[4]:.2f}%',-7.8,7.45,RED if i==1 else GREEN if i==4 else BLUE,True)
b.note(SIDE/2,190.2,'旧版统计过门槛后的增重，新版以全部实评为分母。',7.65)
b.note(SIDE/2,202.4,'新版仅接收合格且五维效用严格降低的候选。',7.65,BLUE)
b=chart('P51C','c','跨桥原子归因构成','Attribution',(.5,2.5,1),(0,100,20),'占比 (%)',
        cats=[f'{r[0]}   ({r[7]} 项)' for r in ev.attr],xtick=8.0)
b.legend=[('line2',BLUE,'直接反事实'),('dash1',GREEN,'条件加性估计')]
for ix,col,mk,name in [(8,BLUE,2,'直接归因'),(9,GREEN,1,'加性估计')]:
    b.series(name,[1,2],[r[ix] for r in ev.attr],'series',col,marker=mk,width=1.16,ms=5.5,dash=int(ix==9),unit='%')
    for i,r in enumerate(ev.attr,1):xylabel(b,i,r[ix],f'{r[ix]:.2f}%',10.0 if ix==8 else -10.0,8.6,col,True)
b.note(SIDE/2,190.2,f'直接归因由 {ev.attr[0][5]}/{ev.attr[0][7]} 增至 {ev.attr[1][5]}/{ev.attr[1][7]}。',7.85)
b.note(SIDE/2,202.4,f'直接反事实占比增加 {ev.rise:.2f} 个百分点',8.45,BLUE)

# Fig. 5-2. Failure descriptions occupy a separate text band. No surrogate utility is placed on the axis.
b=chart('P52A','a','六座未见桥的均衡意图盲测','Balanced',(.5,6.5,1),(-1,.2,.2),'综合效用（越低越好）',
        cats=ev.blindcases,wide=True,xtick=8.1,ph=117.6,ydec=1,extra_source='Blind')
b.legend=[('dot1',GREEN,f'固定规则   {ev.vb["rule_pass"]}/{len(ev.balanced)} 可行'),
          ('dot2',BLUE,f'均衡协同   {ev.vb["adaptive_pass"]}/{len(ev.balanced)} 可行')]
for j,c,m,dx,dy in [(1,GREEN,1,-.087,9.4),(2,BLUE,2,.087,-9.4)]:
    points=[(i+dx,r[j]) for i,r in enumerate(ev.balanced,1) if r[j] is not None]
    dots(b,'固定规则' if j==1 else '均衡协同',[x for x,y in points],[y for x,y in points],c,m,5.55)
    for x,y in points:xylabel(b,x,y,fmt(y,4),-9.4 if y<-.8 else dy,8.05,BLACK)
badcases=[r[0] for r in ev.balanced if not r[5]]
b.note(W/2,184.0,f'{badcases[0]} 竖向频响未过，{badcases[1]} 轨道与支座未过。两案均不计协同效用。',8.1,RED)
b.note(W/2,196.8,f'共同可行 {ev.vb["balanced_joint_feasible"]} 桥，协同胜出 {ev.vb["balanced_wins"]} 桥。',8.1)
b=chart('P52B','b',ev.rep+' 的四意图实测','FiveAxes',(.5,5.5,1),(10,150,20),'相对指数（规则为 100）',
        cats=['质量','采购运输费','制造工时','安全储备','受载净距'],top=53.4,ph=121.2,h=230.4,extra_source='IntentScores')
col4=[PURPLE,BLUE,GREEN,RED]
mk4=[1,2,3,4]
for j,(r,c,mk) in enumerate(zip(ev.axes,col4,mk4)):
    xs=[i+(j-1.5)*.19 for i in range(1,6)]
    dots(b,r[0],xs,r[6:],c,mk,5.35)
    b.custom_keys.append([b.cx+(-54 if j%2==0 else 52),25.4+12.1*(j//2),f'dot{mk}',c,f'{r[0]}  {r[1]:,.0f} kg',7.5])
b.note(SIDE/2,201.25,'前三轴越低越好，后两轴越高越好。',7.65)
b.note(SIDE/2,214.25,'均衡被拦截，其余三案按各自权重均未胜过规则。',7.55,RED)
b=chart('P52C','c','含障碍方案的静载净距包络','GapMin',(.5,len(ev.gaps)+.5,1),(0,265,50),'受载净距下界 (mm)',
        cats=[r[0] for r in ev.gaps],xtick=7.0,top=53.4,ph=121.2,h=230.4,extra_source='Obstacles LoadIDs')
b.legend=[('dot1',GREEN,'固定规则'),('dot2',BLUE,'协同方案'),('dash',RED,f'{ev.blimit:g} mm 限值')]
b.legend_y=31.6
ref(b,'静力净距下限',ev.blimit)
for a,col,mk in [(ev.rule,GREEN,1),(ev.collab,BLUE,2)]:
    points=[(i,r[6]) for i,r in enumerate(ev.gaps,1) if r[2]==a]
    dots(b,'固定规则' if a==ev.rule else '协同方案',[x for x,y in points],[y for x,y in points],col,mk,5.3,unit='mm')
    for x,y in points:xylabel(b,x,y,fmt(y),-8.55,7.2,BLUE if y==ev.lowest else BLACK,y==ev.lowest)
b.note(SIDE/2,201.25,f'每案 {ev.nstates} 个静载工况，图示 {len(ev.gaps)} 个方案各自的最小值。',7.65)
b.note(SIDE/2,214.25,f'最小下界 {ev.lowest:.2f} mm，超过限值 {ev.lowest-ev.blimit:.2f} mm。',7.7,BLUE)


# Fig. 5-3. Project the actual N03 shared front without joining projected neighbors.
b=chart('P53A','a1','N03 五目标共用前沿投影','Front',(11.95,15.75,.5),(550,630,20),'制造工时 (h)','屈曲系数 λ₁',
        extra_source='Synthesis',top=39.6,ph=114.,ydec=0)
b.legend=[('dot2',GREEN,'其他候选'),('dot1',BLUE,'协商选中'),('dot3',RED,'菜单外合成')]
for label,c,mk,points in [('其他前沿候选',GREEN,2,[r for r in ev.n03 if not r[9] and not r[10]]),
                         ('协商选择',BLUE,1,[ev.chosen]),('自主合成',RED,3,[ev.newpoint])]:
    dots(b,label,[r[6] for r in points],[r[4] for r in points],c,mk,5.5 if mk==2 else 6.4,unit='h')
xylabel(b,ev.chosen[6],ev.chosen[4],ev.chosen[1],10.1,7.9,BLUE,True,-5.4)
xylabel(b,ev.newpoint[6],ev.newpoint[4],'新结构',-10.5,7.8,RED,False,4.5)
xylabel(b,ev.other[6],ev.other[4],ev.other[1],-10,7.8,BLACK)
b.note(SIDE/2,195.7,'空间斜撑 '+'×'.join(map(str,ev.op_list['stay_section']))+' mm，进入三组前沿，均未选中。',7.6)
b=chart('P53R','a2','共同推荐场景的帕累托遗憾','Regret',(.5,6.5,1),(-.065,.79,.2),'标量遗憾（越低越好）',
        cats=[r[0][-3:] for r in ev.regrets],top=39.6,ph=114.,ydec=1,extra_source='Negotiation')
b.legend=[('dot1',GREEN,'规则加权'),('dot3',PURPLE,'固定 NSGA-II'),('dot2',BLUE,'开放协商')]
for j,c,mk in [(1,GREEN,1),(2,PURPLE,3),(3,BLUE,2)]:
    xs=[i+(j-2)*.243 for i in range(1,len(ev.regrets)+1)]
    dots(b,b.legend[j-1][2],xs,[r[j] for r in ev.regrets],c,mk,4.85)
for i,row in enumerate(ev.regrets,1):
    if max(row[1:])>0:
        for j,vv in enumerate(row[1:],1):
            if vv>0 and vv not in row[1:j]:
                dx=0.
                # Use the true midpoint of the two horizontally separated categorical slots.
                if row[0].endswith('N03') and j==1:
                    assert row[1]==row[2]
                    slots=[b.fx(s.x[i-1]) for s in b.plots[:2]]
                    dx=sum(slots)/len(slots)-b.fx(i)
                if i==3 and j==3:dx=10.2
                if i==6:dx=-3.4
                xylabel(b,i,vv,f'{vv:.4f}',-9.1,7.1,BLUE if j==3 else BLACK,False,dx)
b.note(SIDE/2,181.6,'六场景均值（按图例顺序）',7.65)
b.note(SIDE/2,195.7,'     /     '.join(f'{m:.5f}' for m in ev.means),8.6,BLUE,bold=True)
b=chart('P53B','b','N06 需求反转与实测复选','Turns',(.5,3.5,1),(11100,14100,500),'方案质量 (kg)',
        cats=[f'第 {r[0]} 轮    {r[1]}' for r in ev.turns],wide=True,xtick=8.25,
        top=35.4,ph=116.4,extra_source='Boundary')
b.series('逐轮候选质量',[r[0] for r in ev.turns],[r[3] for r in ev.turns],'line',BLUE,width=1.06,unit='kg')
for i,(r,c,mk) in enumerate(zip(ev.turns,[GREEN,RED,BLUE],[1,3,2])):
    dots(b,r[1],[r[0]],[r[3]],c,mk,6.5,unit='kg')
    xylabel(b,r[0],r[3],f'{r[3]:,.1f} kg',-11.2 if i!=1 else -10.3,8.75,BLACK,True,23.5 if i==2 else 0.)
    legend=['初选，工时优先',f'转为减重，增重 {r[-1]:.2f}% 被拦截',f'按新约束复选，质量 {fmt(r[-1])}%'][i]
    xylabel(b,r[0],r[3],legend,19.2 if i==0 else 29 if i==1 else -34.8,8.5,c,False,[0,-13,11][i])
b.note(W/2,23.2,'前两轮提取偏好，第三轮从实测候选中复选',8.0)
b.note(W/2,182.2,'N07    规范否决放宽请求，模型调用与物理评价均为零。',8.25,RED)
b.note(W/2,196.65,'N08    无可行推荐，转交业主决策    '+ev.stop8,8.25,BLUE)

# Fig. 5-4. The net equal-parameter beam difference is not a unique causal attribution.
b=chart('P54A','a1','ANSYS 与 Python 屈曲偏差分解','Buckling',(.5,5.5,1),(-8,1.9,2),'偏差分量（百分点）',
        cats=['同参梁','剪切','支座','泊松比','总偏差'],top=38.4,ph=122.4)
b.legend=[('dot2',BLUE,ev.buck_rows[0][0]),('dot1',RED,ev.buck_rows[1][0])]
for j,(r,c,mk) in enumerate(zip(ev.buck_rows,[BLUE,RED],[2,1])):
    xs=[i+(-.105 if j==0 else .105) for i in range(1,6)]
    dots(b,r[0],xs,r[6:11],c,mk,5.25,unit='pp')
    for i,yy in enumerate(r[6:11],1):
        txt=fmt(yy,5 if i==3 else 3,signed=i==3)+('%' if i==5 else '')
        xylabel(b,xs[i-1],yy,txt,-9.85 if j==0 else 9.85,7.35 if i!=3 else 7.05,c,i==5)
b.note(SIDE/2,187.7,f'控制态首阶 MAC    {ev.buck_rows[0][11]:.4f}  /  {ev.buck_rows[1][11]:.4f}',8.15,BLUE)
b.note(SIDE/2,200.,'同参梁净差含尚未分离的梁算子差异。',7.4)
b=chart('P54R','a2','屈曲根比值与样本内折减线','PairedRoots',(-5,225,50),(.82,1.014,.05),'原生与 Python 屈曲根之比',
        ydec=2,top=38.4,ph=122.4,extra_source='Screening')
b.legend=[('line',BLUE,ev.buck_rows[0][0]),('dash',GREEN,ev.buck_rows[1][0])]
ref(b,'逐车最小包络系数',ev.fenv,RED,1)
tail=ev.ratios['V5-N05']
last_x,last_y=len(tail),tail[-1]
turn_rank=max(range(1,last_x),key=lambda i:tail[i-1]-tail[i])
assert last_y==min(tail) and last_x==132 and last_y>ev.fpoint
# Leave a paper gap in the reference stroke only. The continuous sample trace
# and the marker are never displaced from the measured rank or ordinate.
a,z,_=b.xlim
b.series('逐工况覆盖系数',[a+(z-a)*.02,last_x-7,None,last_x+7,z-(z-a)*.02],
         [ev.fpoint,ev.fpoint,None,ev.fpoint,ev.fpoint],'line',PURPLE,width=.78,dash=1,role='reference')
for j,(cid,ys) in enumerate(ev.ratios.items()):
    xs=list(range(1,len(ys)+1))
    if cid=='V5-N05':
        # Join two native strokes at just one shared vertex. The largest drop
        # and the whole low tail stay visible. No change to x, y or line weight.
        b.series(cid+' 逐点取低',xs[:turn_rank],ys[:turn_rank],'line',GREEN,width=1.04,dash=1)
        b.series(cid+' 末段',xs[turn_rank-1:],ys[turn_rank-1:],'line',GREEN,width=1.04)
    else:b.series(cid+' 逐点取低',xs,ys,'line',BLUE,width=1.04)
dots(b,'V5-N05 最小值',[last_x],[last_y],GREEN,2,5.4)
xylabel(b,179,ev.fenv,f'包络  {ev.fenv:.3f}',10.2,7.5,RED)
xylabel(b,169,last_y,f'min = {last_y:.4f}',-10.2,8.1,GREEN,True)
xylabel(b,179,ev.fpoint,f'逐点  {ev.fpoint:.3f}',10.1,7.5,PURPLE)
b.note(b.cx,187.7,'车内降序位次',8.2)
b.note(SIDE/2,200.,f'仅限两车 {len(ev.paired_states)} 组，本轮与历史逐点取低。',7.55)
b=chart('P54B','b1',f'M1 法兰站统一 NLGEOM,{ev.m1["NLGEOM"]}','Stations',(.5,len(ev.stations)+.5,1),(0,1.2,.2),'撬力系数与利用率',
        cats=[r[0][2:] for r in ev.stations],xtick=6.95,ydec=1,top=38.4,ph=122.4,extra_source='BoltGroups')
b.legend=[('line1',BLUE,'撬力系数'),('dot2',GREEN,'回填后螺栓利用率')]
b.series('撬力系数',list(range(1,len(ev.stations)+1)),[r[4] for r in ev.stations],'series',BLUE,marker=1,ms=4.55,width=.94)
dots(b,'回填利用率',range(1,len(ev.stations)+1),[r[5] for r in ev.stations],GREEN,2,5.05)
b.note(b.cx,187.7,'站号（省略前缀 P0）',8.1)
b.note(SIDE/2,200.,f'{len(ev.stations)}/{ev.m1["unified_station_target"]} 站撬力系数均取下限 {ev.m1["q_floor"]:.1f}。',7.65,BLUE)
b=chart('P54F','b2','全车出厂计算规则','Factory',(.5,5.5,1),(0,1.2,.2),'利用比',
        cats=ev.xnames,xtick=7.4,ydec=1,top=38.4,ph=122.4,extra_source='BoltGroups')
b.note(b.cx,25.,f'全车 {len(ev.grows)} 组螺栓，{ev.cgroup[0]} 主控',7.7,BLUE)
bar(b,ev.util,[ICE,ICE,BLUE,ICE,GREEN])
for i,val in enumerate(ev.util,1):xylabel(b,i,val,fmt(val,4),-8.65,7.45,BLUE if i==3 else BLACK,i==3)
b.note(SIDE/2,187.7,'吊挂抗拔取要求值与实算安全系数之比。',7.5)
b.note(SIDE/2,200.,f'{ev.m1["passed_count"]}/{ev.m1["total_checks"]} 项计算规则无条件通过，未作实物验收。',7.55,BLUE)
b=chart('P54C','c1','预紧步相对矩差','Sensitivity',(.5,4.5,1),(0,17,3),'相对矩差 (10⁻⁴)',
        cats=ev.slabels,xtick=7.25,top=38.4,ph=122.4,extra_source='Diagnostics')
b.note(b.cx,25.,f'{ev.sensname}    基准预紧 {ev.sens[0][3]/1000:g} kN',7.7)
bar(b,[r[4]*1.e4 for r in ev.sens],[ICE,BLUE,ICE,ICE])
for i,r in enumerate(ev.sens,1):
    val=r[4]*1.e4
    xylabel(b,i,val,f'{val:.3f}',-7.7,7.45)
    if i>1:xylabel(b,i,val,fmt(r[9],2,True)+'%',-18.4,7.75,BLUE,i==2)
b.note(SIDE/2,187.7,f'网格加密后相对矩差变化 {fmt(ev.sens[1][9])}%。',7.9,BLUE)
b.note(SIDE/2,200.,f'统一样本中 {ev.moment["above_1e_minus4"]}/{ev.moment["count"]} 组预紧步矩差高于诊断线 10⁻⁴。',7.3,RED)
b=chart('P54S','c2','法兰角点与名义应力','Sensitivity',(.5,4.5,1),(0,65,10),'应力 (MPa)',
        cats=ev.slabels,xtick=7.25,top=38.4,ph=122.4)
b.legend=[('dot3',RED,'角点峰值'),('dot2',BLUE,'名义应力')]
for j,col,mk in [(8,RED,3),(7,BLUE,2)]:
    dots(b,'角点峰值' if j==8 else '名义应力',range(1,5),[r[j] for r in ev.sens],col,mk,5.3,unit='MPa')
    for i,r in enumerate(ev.sens,1):xylabel(b,i,r[j],fmt(r[j]),-9.15 if j==8 else 9.5,7.6,BLACK,i==2 and j==8)
b.note(SIDE/2,187.7,f'加密后角点峰值变化 {fmt(ev.sens[1][10],2,True)}%，未证明收敛。',7.8,RED)
b.note(SIDE/2,200.,f'预紧减、增各 10% 时峰值变化 {fmt(ev.sens[2][10],3,True)}% 与 {fmt(ev.sens[3][10],3,True)}%。',7.35)

# Fig. 5-5. Two editable quantitative panels accompany the four photographic views.
b=chart('P55A','a','上下弦轴线间距','Depth',(-23,23,10),(1400,2000,100),'桁架高度 (mm)','纵向坐标 (m)',
        left=42.,pw=204.,top=47.4,ph=111.6,extra_source='Views Structures MaterialGate')
b.series('实测弦间高度',[r[0] for r in ev.trace_depth],[r[1] for r in ev.trace_depth],'series',BLUE,marker=2,ms=2.85,width=1.04,unit='mm')
xylabel(b,0,ev.dmax,f'{ev.dmax:.0f} mm',13,8.75,BLUE,True)
xylabel(b,0,ev.dmin,f'端部  {ev.dmin:.0f} mm',0,8.4)
b=chart('P55B','b','电缆槽静态净距与受载下界','Cable',(.5,2.5,1),(0,250,50),'净距 (mm)',
        cats=['原生静态净距',f'{ev.mixrow[12]} 工况下界'],left=42.,pw=204.,top=47.4,ph=111.6,extra_source='Views Structures Witness')
dots(b,'静距',[1],[ev.static],BLUE,1,6.55,unit='mm')
dots(b,'受载下界',[2],[ev.loaded],GREEN,2,6.55,unit='mm')
ref(b,'静载净距限值',ev.limit,RED)
xylabel(b,1,ev.static,f'{ev.static:.2f} mm',-10.6,8.65,BLUE,True)
xylabel(b,2,ev.loaded,f'{ev.loaded:.2f} mm',-10.6,8.65,BLACK,True)
xylabel(b,1.5,ev.limit,f'限值  {ev.limit:g} mm',10.6,7.9,RED)
xylabel(b,1.5,(ev.loaded+ev.limit)/2,f'下界比静距低 {ev.inward:.2f} mm',0,8.15)
assert list(PAGES)==sum(GROUPS.values(),[])
for item in PAGES.values():
    assert item.source in ev.tables and all(z in ev.tables for z in item.extra_source.split())
    assert not item.xlabels or len(item.xlabels)==len(values(item.xlim)),item.id

