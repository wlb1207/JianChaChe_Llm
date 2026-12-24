"""Vector elevations and orthographic shaded views of OCCT STEP readback triangles."""
import numpy as np
import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Rectangle
from .nl_design_cli import ROOT
from ..ansys_compiler import read
from .walkability_gate import bounds
from .mfg_assembly import GROUPS

ORDER=("mfg_16_4m_mother","mfg_23_5m_coastal","mfg_34_0m_flagship","mfg_42_6m_multirail")
FIGS=("fig_mfg_cad_v2_4spans_profiles","fig_mfg_cad_v2_flagship34_details")
INK="#16334B"
BLUE="#1F4E79"
TEAL="#00887D"
RED="#D6453D"
GRAY="#CFD9DE"


def page(heading,subtitle,index=2):
    fig=plt.figure(figsize=(8.6,6),dpi=300)
    fig.text(.04,.965,heading,va="top",size=13,weight="bold",color=INK)
    fig.text(.04,.909,subtitle,va="top",size=7.6,color="#486071")
    fig.text(.964,.959,f"MFG    /    {index:02d}",ha="right",va="top",size=8,color=TEAL,weight="bold")
    return fig


def panel(fig,i,title,note):
    x=.04+(i%2)*.473
    y=.849-(i//2)*.405
    fig.text(x,y,chr(97+i).upper(),color=TEAL,weight="bold",size=10,va="top")
    fig.text(x+.028,y,title,color=INK,weight="bold",size=8.8,va="top")
    fig.text(x+.028,y-.04,note,color="#435E70",size=6.7,va="top")
    return fig.add_axes([x,y-.366,.446,.286])


def polygon(p):
    from scipy.spatial import ConvexHull
    k,a,d,*_=p["shape"]
    if k=="prism":
        points=np.unique(np.vstack((a,np.array(a)+d))[:,:2],axis=0)
        return points[ConvexHull(points).vertices]
    lo,hi=bounds(p)
    x,y=lo[:2]
    X,Y=hi[:2]
    return [(x,y),(x,Y),(X,Y),(X,y)]


def elevation(ax,folder,row):
    rows=read(folder/"index.json")["rows"]
    layout=row["layout"]
    g=row["gate"]
    for j,c in {11:GRAY,10:INK,1:BLUE,2:BLUE,3:INK,4:TEAL,5:TEAL,
                 6:BLUE,7:BLUE,8:RED,9:RED}.items():
        parts=[p for p in rows if p["group"]==GROUPS[j-1]]
        paths=[]
        for p in parts:
            if j==11:
                paths.append(np.array(p["shape"][1])[:,:2])
            elif p["kind"] not in ("traction bead",):
                paths.append(polygon(p))
        ax.add_collection(PolyCollection(paths,facecolor=c,edgecolor=c,lw=.32))
    trays=[polygon(p) for p in rows if p["kind"]=="trim ballast"]
    if trays:
        ax.add_collection(PolyCollection(trays,facecolor="#9F639B",edgecolor="#9F639B",lw=.62,zorder=2))
    sides=layout["sides"]
    x=sides["left"]["base_x"]-1500
    X=sides["right"]["base_x"]+1500
    y=-g["total_drop_mm"]
    Y=max(max(s["platform"]+1200,s["deck"]+s["barrier"]) for s in sides.values())
    W=X-x
    H=Y-y
    ax.set(xlim=(x-.035*W,X+.035*W),ylim=(y-.245*H,Y+.05*H))
    ax.set_axis_off()
    # Dimensions use the same horizontal transform as the drawing.
    rails=layout["rails"]
    at=Y*.44
    for r,R in zip(rails,rails[1:]):
        mid=(r+R)*.5
        ax.plot([r,R],[at,at],lw=.7,color=INK)
        ax.text(mid,at,f"{(R-r)/1000:g} m",ha="center",va="center",
                size=6.1,color=INK,bbox=dict(fc=GRAY,ec="none",pad=1.5))
    for u in rails:
        ax.plot([u,u],[0,at+.042*H],lw=.48,color=INK)
    bar=2000 if W<30000 else 5000
    yy=y-.13*H
    ax.plot([x,x+bar],[yy,yy],lw=1.05,marker="|",ms=4,color=INK)
    ax.text(x+bar+.02*W,yy,f"{bar/1000:g} m",size=6.2,va="center",color=INK)
    if trays and (len(rails)==3 or row["stock"]["portal_style"]=="a_frame"):
        tray=min(map(np.asarray,trays),key=lambda p:p[:,0].mean())
        ax.text(x+.31*W,yy,"配重托盘",va="center",ha="center",size=6.1,color="#784673")
        ax.annotate("",xy=tuple(tray.mean(0)),xytext=(x+.353*W,yy+.021*H),
                    va="center",ha="center",size=6.1,color="#784673",
                    arrowprops=dict(arrowstyle="-|>",lw=.75,color="#9F639B",
                                    shrinkA=2,shrinkB=0,connectionstyle="arc3,rad=-.14"))
    ax.text(X,yy,f"总下垂  {g['total_drop_mm']:.0f} mm    /    托盘  {g['trays']}    /    竖向比例  {(.286*6/.446/8.6)*(1.07*W/(1.295*H)):.2f}×",
            size=6.15,ha="right",va="center",color=INK)


def shaded(folder,center,span,eye,hide=(),size=(1720,770)):
    """Orthographic CPU triangle rasterization. Supersample then downsample at export."""
    def normalize(x):
        return np.array(x)/np.linalg.norm(x)
    width,height=size
    front=normalize(eye)
    right=normalize(np.cross(front,[0,1,0]))
    up=np.cross(right,front)
    tris=np.load(folder/"facets.npy")
    rows=read(folder/"index.json")["rows"]
    groups=np.array([int(r["group"][:2]) for r in rows])[tris[:,0].astype(int)]
    vertices=tris[:,1:].reshape(-1,3,3)
    if 10 in hide and span<2000:
        # Inspection cutaway. Only isolate the running gear and the header.
        groups[groups!=3]=11
        # Cut away only the observer-side cheek and blocks to expose flanges.
        remove=np.array([r["kind"] in ("truck cheek","bearing block") and
                         r["box"][1][0]<center[0] for r in rows])
        groups[remove[tris[:,0].astype(int)]]=11
    world=(vertices-np.array(center))@np.stack([right,-up,front]).T*height/span
    world+=np.array([width/2,height/2,0])
    low,high=world.min(1),world.max(1)
    normals=np.cross(world[:,1]-world[:,0],world[:,2]-world[:,0])
    mask=(~np.isin(groups,[11,*hide]))&(low[:,0]<width)&(low[:,1]<height)&(high[:,0]>0)&(high[:,1]>0)
    mask&=abs(normals[:,2])>1e-7
    v=world[mask]
    n=normals[mask]
    n*=np.sign(n[:,2,None])/np.linalg.norm(n,axis=1)[:,None]
    palette=["000000","1F4E79","3D6990","617D93","91AEAF","499B91","BDCED9","8CA7BB",
             "D6453D","D6453D","485E73","E8EBEE"]
    colors=np.array([list(bytes.fromhex(c)) for c in palette])[groups[mask]].astype(float)
    key=normalize([-.46,-.82,.54])
    light=.51+.66*np.clip(n@key,0,1)+.15*np.maximum(n@normalize([.8,-.2,.4]),0)
    colors=colors*light[:,None]+35*np.maximum(n@normalize(key+[0,0,1]),0)[:,None]**18
    # Enumerate horizontal scanlines only inside the projected triangle. The z buffer
    # is independent of STEP component order, including crossing rails and hollow tubes.
    zbuf=np.full(width*height,-1e8)
    flat=np.full(width*height,-1,dtype=int)
    def expand(starts,counts):
        i=np.repeat(np.arange(len(starts)),counts)
        return i,np.arange(len(i))+(starts+counts-np.cumsum(counts))[i]
    lo=np.clip(np.ceil(v[:,:,1].min(1)).astype(int),0,height)
    hi=np.clip(np.ceil(v[:,:,1].max(1)).astype(int),0,height)
    tid,y=expand(lo,hi-lo)
    left=np.full(len(y),np.inf)
    last=np.full(len(y),-np.inf)
    for k in range(3):
        a,b=v[tid,k,:2],v[tid,k-1,:2]
        valid=(a[:,1]<=y)!=(b[:,1]<=y)
        x=a[:,0]+(y-a[:,1])*(b[:,0]-a[:,0])/np.where(valid,b[:,1]-a[:,1],1)
        left=np.minimum(left,np.where(valid,x,np.inf))
        last=np.maximum(last,np.where(valid,x,-np.inf))
    starts=np.ceil(np.clip(left,0,width)).astype(int)
    widths=np.maximum(0,np.ceil(np.clip(last,0,width)).astype(int)-starts)
    for j in range(0,len(y),2000):
        idx,x=expand(starts[j:j+2000],widths[j:j+2000])
        if not len(idx):
            continue
        t=tid[idx+j]
        yy=y[idx+j]
        ids=x+width*yy
        z=v[t,0,2]-((x-v[t,0,0])*n[t,0]+(yy-v[t,0,1])*n[t,1])/n[t,2]
        np.maximum.at(zbuf,ids,z)
        hit=z>=zbuf[ids]
        flat[ids[hit]]=t[hit]
    depth=zbuf.reshape(height,width)
    occ=np.zeros_like(depth)
    for radius in (2,5,11,21):
        for dy,dx in ((1,0),(-1,0),(0,-1),(0,1)):
            diff=np.roll(depth,(dy*radius,dx*radius),(0,1))-depth
            occ+=np.clip(diff/radius-.25,0,1)*np.exp(-np.maximum(diff,0)/160)
    rgb=colors[flat].reshape(height,width,3)
    rgb*=np.clip(1-occ[:,:,None]*.072,.50,1)
    bg=(flat<0).reshape(height,width)
    bg_color=np.array([234,240,244])+np.linspace(-5,9,height)[:,None,None]
    rgb=np.where(bg[:,:,None],bg_color,rgb)
    return np.clip(rgb,0,255).astype("uint8")
def views(folder,l):
    r=l["sides"]["right"]
    s=l["sides"]["left"]
    a=l["rails"][-1]
    return [
        ("整车轴测","隐藏桥梁参考体，保留吊轨与四周防护",((s["base_x"]+r["base_x"])/2,1760,0),17550,(.47,.62,-1),()),
        ("右端工作塔","底托、分层交叉撑、五带护笼及 P16 平台",(r["base_x"]+750,r["base_y"]+2190,0),7260,(-.85,.54,-1),()),
        ("悬挂与行走机构","隐去吊轨、近侧板及轴承块，显示轮组及横向腋板",(a,-510,0),1340,(-1,.13,-.44),(10,)),
        ("臂根与运输接口","端板螺栓与 1∶3 渐变贴板，隐去吊轨",(s["toe"]+900,-1470,0),3900,(-.38,.40,-1),(10,))]


def render(cases,folder):
    with mpl.rc_context({"font.family":["Microsoft YaHei","sans-serif"],"svg.fonttype":"none",
                         "svg.hashsalt":"mfg2","axes.unicode_minus":False}):
        fig=page("下承式 U 形主桁  /  四桥断面","",1)
        for i,(color,text) in enumerate(((GRAY,"桥梁与屏障"),(BLUE,"桁架、护栏与塔架"),(TEAL,"走道与踏步"),
                                        (INK,"轨道与门架"),(RED,"节点与接头"),("#9F639B","配重块"))):
            pos=[.04,.193,.393,.548,.699,.851][i]
            fig.add_artist(Rectangle((pos,.891),.012,.016,color=color,transform=fig.transFigure))
            fig.text(pos+.017,.90,text,va="center",size=7,color=INK)
        for i,k in enumerate(ORDER):
            r=cases[k]
            a=r["parsed"]["fields"]
            left,right=[r["layout"]["sides"][side]["height"] for side in ("left","right")]
            ax=panel(fig,i,f"{a['span_mm']/1000:g} m   ·   "+("连续三轨" if a["rails"]==3 else "双轨 A 形门架" if r["stock"]["portal_style"]=="a_frame" else "双轨直门架"),
                f"左右塔高  {left/1000:.2f} / {right/1000:.2f} m    ·    侧距  400 mm    ·    梁底至走道  2.25 m")
            elevation(ax,ROOT/"cad"/r["folder"],r)
        fig.text(.04,.028,"横向标尺随图缩放，竖向按标注比例显示。桥内尺寸为相邻轨距。门架下净高 1 805 mm，34 m 桥右侧屏障高 2.2 m。",
                 fontsize=7,color=INK)
        figures={FIGS[0]:fig}
        r=cases[ORDER[2]]
        source=ROOT/"cad"/r["folder"]
        fig=page("34 m 偏心箱梁  /  总装与构造","由 AP214 回读实体三角化并进行深度遮挡计算。为便于观察，分组设色，隐藏桥体。")
        for i,(title,note,c,span,eye,hidden) in enumerate(views(source,r["layout"])):
            ax=panel(fig,i,title,note)
            pix=shaded(source,c,span,eye,hidden,(2280,1020))
            ax.imshow(pix,interpolation="lanczos")
            ax.set_axis_off()
            if i==0:
                front=np.array(eye)/np.linalg.norm(eye)
                right=np.cross(front,[0,1,0])
                right/=np.linalg.norm(right)
                up=np.cross(right,front)
                layout=r["layout"]
                for label,point,w,h,side in (
                        ("B",(layout["sides"]["right"]["base_x"]+740,3980,0),185,390,-1),
                        ("C",(layout["rails"][-1],-480,0),163,155,-1),
                        ("D",(layout["sides"]["left"]["toe"]+20,-1620,0),164,204,1)):
                    u,v=(np.array(point)-c)@np.stack([right,-up]).T*1020/span+[1140,510]
                    ax.add_patch(Rectangle((u-w/2,v-h/2),w,h,fill=False,ec=RED,
                                           lw=.83,linestyle=(0,(3,2))))
                    yy=v+side*h/2
                    direction=1 if yy<160 or label=="D" else side
                    if direction!=side:
                        yy=v+direction*h/2
                    ax.plot([u,u],[yy,yy+direction*65],color=RED,lw=.75)
                    ax.text(u,yy+direction*99,label,ha="center",va="center",size=7.1,
                            weight="bold",color="white",bbox=dict(boxstyle="circle,pad=.27",fc=RED,ec="none"))
                ax.set(xlim=(0,2280),ylim=(1020,0))
        fig.text(.04,.032,"构造审查用图    /    轨梁接口、焊接工艺、强度稳定性和人员作业安全均须专项复核。",fontsize=7.3,color=INK)
        figures[FIGS[1]]=fig
        for name,fig in figures.items():
            fig.canvas.draw()
            boxes=[t.get_window_extent(fig.canvas.get_renderer()) for t in [*fig.texts,*(x for ax in fig.axes for x in ax.texts)] if t.get_text()]
            if any(not fig.bbox.contains(*xy) for box in boxes for xy in box.get_points()) or any(
                    box.overlaps(other) for i,box in enumerate(boxes) for other in boxes[:i]):
                raise ValueError("caption collision")
            fig.savefig(folder/(name+".png"),dpi=300)
            fig.savefig(folder/(name+".svg"),metadata={"Date":None})
            plt.close(fig)

