"""Step 2C manuscript rendering from post-import planes and signed RST fields."""
from __future__ import annotations

import io
# Text remains editable in SVG. The plotting backend is imported lazily.
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import numpy as np

from ._step2b_fem import require
from .step_generator import STEPS, STEEL, CONCRETE

INK, SLATE, RULE = '#132F43','#476174','#CDDAE1'
BASE, RIB, ALERT = '#235886','#00786E','#B65023'
LABELS = {'coarse':'粗网格','fine':'细网格','refined':'复核网格',
          'reinforced':'补强细网格','reinforced_refined':'补强复核'}
FIG = 'fig_wave5_step2c_step_and_p16'
TITLE = '结构实体净距与端塔焊趾应力'
DESCRIPTION = 'L4_01 同源实体与 P16 壳子模型。研究算例，engineering_release: false'
L4, BOTH, L1 = STEPS


def text(ax,x,y,s,size=10,color=INK,ha='left',bold=False):
    ax.text(x,y,str(s),ha=ha,va='center',fontsize=size,color=color,
            fontweight='bold' if bold else 'normal',clip_on=False,zorder=15)


def line(ax,x1,y1,x2,y2,c=RULE,w=.6,style='-',z=2):
    ax.plot([x1,x2],[y1,y2],lw=w,ls=style,color=c,zorder=z,solid_capstyle='round')


def title(ax,letter,heading):
    ax.set(xlim=(0,100),ylim=(0,74))
    ax.set_axis_off()
    ax.set_gid(f'panel_{letter}')
    text(ax,0,70.6,letter,15.5,RIB,bold=True)
    text(ax,6,70.6,heading,12.8,bold=True)
    line(ax,.2,66.7,99.8,66.7,INK,.8)


def project(ax,mesh,view,x,y,w,h,detail=None):
    """Project only re-imported STEP triangles. Detail views isolate real bodies."""
    from matplotlib.collections import PolyCollection
    from matplotlib.colors import to_rgb
    records = mesh['files'][BOTH]
    palette = {p['group']: STEEL for p in records}
    palette['bridge'] = CONCRETE
    axes = np.asarray(mesh['projections'][view])
    tag = detail or view
    if detail=='tower':
        # Upright equal-foreshortening view of the roof bay.
        axes = np.array([[1.,0.,-1.],[-1.,2.,-1.]])/np.sqrt([[2.],[6.]])
        records = [p for p in records if p['zone'] in ('p16_right','p16_frame_right','p16_guard_right')
                   or (p['zone'] in ('tower_post_right','tower_diag_right') and
                       max(t[1] for t in p['xyz'])>5600.)
                   or (p['zone']=='tower_right' and min(t[1] for t in p['xyz'])>4800.)]
    if detail=='portal':
        axes = np.array([[0,0,-1.],[0,1.,0]])
        def through_rail(p):
            xs = [v[0] for v in p['xyz']]
            return min(xs)<3150.01 and max(xs)>3149.99 and (
                p['zone'] in ('floor','bottom','portal_header','portal_post','portal_haunch','rail_lug')
                or (p['zone']=='mid' and p['group'] in ('plate','upper_chord','lower_chord','guardrail')))
        records = [p for p in records if through_rail(p)]
    camera = np.cross(*axes)
    def projected(p):
        return np.array(p['xyz'])@axes.T if detail else np.asarray(p['projection_mm'][view])
    all_xy = np.vstack([projected(p) for p in records])
    lo,hi = all_xy.min(axis=0),all_xy.max(axis=0)
    scale_y = ax.get_position().height*ax.figure.get_figheight()/74
    scale_x = ax.get_position().width*ax.figure.get_figwidth()/100
    scale = min(w*scale_x/(hi[0]-lo[0]),h*scale_y/(hi[1]-lo[1]))
    def layout(xy):
        return (xy-(lo+hi)/2)*scale/[scale_x,scale_y]+[x+w/2,y+h/2]
    for is_bridge in (True,False):
        polys,colors,edges,widths,order = [],[],[],[],[]
        for p in records:
            if (p['group']=='bridge')!=is_bridge:
                continue
            tri = np.asarray(p['triangles'])
            xyz = np.asarray(p['xyz'])[tri]
            normal = np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0])
            visible = normal@camera>1e-7
            normals = normal[visible]
            if not len(normals):
                continue
            normals /= np.linalg.norm(normals,axis=1)[:,None]
            light = normals@np.asarray([.10,.88,.55])
            # Shade the unlit STEP colour once. Keep fill light on the underside.
            shade = .994+.014*light if is_bridge else .74+.40*light
            rgb = np.array(to_rgb(palette[p['group']]))
            faces = np.clip(shade[:,None]*rgb,0.,1.)
            if not is_bridge:
                faces = np.clip(faces,to_rgb('#6A747E'),to_rgb('#D4E0EC'))
            xy = layout(projected(p))
            depth = xyz[visible].mean(axis=1)@camera
            # Remove coplanar triangulation seams. Draw each crease after its nearer
            # visible face, interleaving thin two-point paths with the depth-sorted fills.
            outlines = {}
            for t,normal_i,face,z in zip(tri[visible],normals,faces,depth,strict=True):
                polys.append(xy[t])
                colors.append(face)
                edges.append(face)
                widths.append(.24 if is_bridge else .18 if detail or p['group'] in ('plate','p17') else .08)
                order.append(z)
                for a,b in ((t[0],t[1]),(t[1],t[2]),(t[2],t[0])):
                    key = (min(a,b),max(a,b))
                    if key in outlines:
                        other,prev = outlines[key]
                        if other@normal_i > .999999:
                            del outlines[key]
                            continue
                        z_edge = max(prev,z)
                    else:
                        z_edge = z
                    outlines[key] = (normal_i,z_edge)
            for (a,b),(_,z) in outlines.items():
                polys.append(xy[[a,b]])
                colors.append('none')
                edges.append('#C8D0D8' if is_bridge else '#1E252C')
                widths.append(.12 if is_bridge else .24 if detail else .14)
                order.append(z)
        if not order:
            continue
        sort = np.argsort(order,kind='stable')
        group = PolyCollection([polys[i] for i in sort],facecolors=[colors[i] for i in sort],
                               linewidths=np.asarray(widths)[sort],edgecolors=[edges[i] for i in sort],
                               closed=True,joinstyle='round',antialiaseds=True,zorder=3 if is_bridge else 4)
        group.set_gid(tag+('_reference' if is_bridge else '_vehicle'))
        ax.add_collection(group)


def geometry_panel(ax,mesh):
    title(ax,'a','L4_01 下承式 K 撑检查车与桥梁包络')
    project(ax,mesh,'front',0.,37.7,76.,27.2)
    project(ax,mesh,'isometric',.1,5.8,75.7,25.8)
    project(ax,mesh,'isometric',79.5,38.,19.,25.9,'tower')
    project(ax,mesh,'front',79.5,6.,19.,25.,'portal')
    for x,y,label in ((38.,35.,'正视　中跨 K 撑与斜臂踏步'),(89.,35.,'四柱塔与 P16'),
                      (38.,2.6,'轴测　浅灰为桥梁包络'),(89.,2.6,'门架端视')):
        text(ax,x,y,label,9.3,SLATE,'center')


def dims(row):
    b = row['vehicle_bbox_mm']
    return ' × '.join(f'{b[i+3]-b[i]:,.0f}' for i in range(3))


def geometry_check(ax,cad):
    title(ax,'b','STEP 重读结果与分区净距')
    rows = cad['files'][L1],cad['files'][L4]
    for x,s in ((1,'纯车装配'),(49,'L1_01 母型'),(84,'L4_01 锁定版')):
        text(ax,x,62.6,s,10.1,SLATE,'left' if x==1 else 'center',True)
    values = [('组件 / 有效实体',lambda v:f"{v['component_count']} / {v['valid_count']}"),
              ('外廓 / mm',dims),
              ('骨架毛重 / kg',lambda v:f"{v['skeleton_gross_mass_kg']:,.2f}"),
              ('踏步增量 / kg',lambda v:f"+{v['p17_increment_kg']:.2f}"),
              ('车桥交集 / mm³',lambda v:f"{v['intersection_mm3']:.1f}")]
    for j,(s,fn) in enumerate(values):
        y = 57.9-j*4.55
        text(ax,1,y,s,9.6)
        for x,r in zip((49,84),rows):
            text(ax,x,y,fn(r),8.8 if j==1 else 9.9,INK,'center')
    line(ax,.5,36.6,99,36.6)
    text(ax,1,32.9,'静态三维最小净距 / mm',10.2,bold=True)
    text(ax,99,32.9,'越障下限 150 mm',9.7,RIB,'right',True)
    for j,(label,key) in enumerate((('吊耳接触面','closest'),('门架横梁','non_pin_closest'),
                                    ('吊挂接口以外','non_interface_closest'),('主桁与端塔越障区','crossing_closest'))):
        y = 27.5-5.55*j
        text(ax,1,y,label,9.6)
        for x,r in zip((49,84),rows,strict=True):
            text(ax,x,y,f"{r[key]['distance_mm']:.2f}",9.9,SLATE if j<2 else RIB,'center',j>=2)
    line(ax,.5,7.4,99,7.4)
    comb = cad['files'][BOTH]
    text(ax,1,3.,f"含桥版共 {comb['component_count']} 个组件、{comb['solid_count']} 个实体",9.4,SLATE)
    text(ax,99,3.,f"通行净高 {comb['portal_headroom_mm']:.0f} mm",9.4,BASE,'right')


def convergence(ax,p):
    title(ax,'c','焊趾结构应力外推与网格收敛')
    jobs = p['jobs']
    path_key = jobs['fine']['hotspot']['path']
    state = jobs['fine']['hotspot']['amplitude_state']
    text(ax,1,62.2,'垂直焊趾的管壁外表面正应力 / MPa',10.2,bold=True)
    text(ax,99,62.2,state+'   ·   '+path_key,10.1,SLATE,'right')
    X = lambda v:9.+4.72*v
    Y = lambda v:54.+1.405*v
    for t in range(-25,1,5):
        line(ax,X(0),Y(t),X(10),Y(t),RULE)
        text(ax,7,Y(t),str(t).replace('-','−'),9.,SLATE,'right')
    for q in (0,2,5,7,10):
        text(ax,X(q),14.8,str(q),9.,SLATE,'center')
    for q,lab in ((2,'0.4t'),(5,'1.0t')):
        line(ax,X(q),Y(-25),X(q),Y(0),SLATE,.7,':')
        text(ax,X(q),57.5,lab,9.,SLATE,'center')
    text(ax,32,10.4,'距焊趾的距离 / mm',9.6,INK,'center')
    line(ax,X(0),Y(-25),X(0),Y(0),SLATE,.7)
    for k,marker,c in (('fine','o',BASE),('reinforced','D',RIB)):
        r = jobs[k]['fields'][state]['toe'][path_key]
        data = r['sy_mpa']
        xx = [2.,3.5,5.,7.,10.]
        ax.plot([X(q) for q in xx],[Y(v) for v in data[1:]],color=c,lw=1.25,marker=marker,
                ms=4.2,mfc=c,zorder=4)
        line(ax,X(0),Y(r['sigma_hs_mpa']),X(5),Y(data[3]),c,1.05,'--',5)
        ax.plot(X(0),Y(r['sigma_hs_mpa']),marker=marker,ms=4.2,
                mfc='white',color=c,zorder=6)
    for x,lab in ((61,'首层'),(80,'热点'),(99,'等效峰值')):
        text(ax,x,54.8,lab,9.5,SLATE,'left' if x==61 else 'right',True)
        text(ax,x,50.4,'mm' if x==61 else 'MPa',8.8,SLATE,'left' if x==61 else 'right')
    for i,k in enumerate(('coarse','fine','refined')):
        r = jobs[k]
        for x,lab in ((61,f"{r['mesh']['toe_first_mm']:.2f}"),(80,f"{r['hotspot']['max_abs_hs_mpa']:.2f}"),
                      (99,f"{max(v['peak_vm_mpa'] for v in r['fields'].values()):.2f}")):
            text(ax,x,45.2-i*5.4,lab,9.8,INK,'left' if x==61 else 'right')
    line(ax,61,31,99,31)
    text(ax,61,26.,'细化至复核网格',9.5,SLATE)
    diff = p['comparisons']['fine_to_refined_pct']
    text(ax,61,20.8,f"热点变化 {diff['hs_mpa']:+.2f}%",9.9,RIB,bold=True)
    text(ax,61,15.6,f"峰值变化 {diff['peak_vm_mpa']:+.1f}%",9.9,ALERT,bold=True)
    for x,lab,c,m in ((1,'原案细网格',BASE,'o'),(34,'补强细网格',RIB,'D')):
        ax.plot(x+1,3,marker=m,ms=5.4,color=c,mfc=c)
        text(ax,x+4.1,3,lab,9.2,SLATE)
    text(ax,99,3,'虚线为外推线',9.2,SLATE,'right')


def reinforcement(ax,p):
    title(ax,'d','法兰补强对热点应力与疲劳裕度的影响')
    a,b = (p['jobs'][k]['hotspot'] for k in ('refined','reinforced_refined'))
    text(ax,1,62,'复核网格下的正应力绝对值 / MPa',10.2,bold=True)
    text(ax,97.5,62,'SCF',10.2,SLATE,'right',True)
    for i,(lab,c,value,scf) in enumerate((('全局名义',SLATE,a['sigma_nom_mpa'],'—'),
                                        ('原案热点',BASE,a['max_abs_hs_mpa'],f"{a['scf']:.2f}"),
                                        ('补强热点',RIB,b['max_abs_hs_mpa'],f"{b['scf']:.2f}"))):
        y = 55.7-i*6.25
        text(ax,1,y,lab,10.,c)
        end = 20+value*2.45
        ax.barh([y],[end-20],height=3.25,left=20,color=c,lw=0,zorder=3)
        text(ax,end+1.5,y,f'{value:.2f}',9.9,c,bold=True)
        text(ax,97.5,y,scf,10.3,c,'right',True)
    line(ax,.5,38.6,99,38.6)
    text(ax,1,34.2,'许用应力范围与热点范围之比',10.1,bold=True)
    text(ax,80.8,34.2,'原案',9.8,BASE,'right',True)
    text(ax,97.5,34.2,'补强',9.8,RIB,'right',True)
    x = lambda val:15.+val*5.25
    line(ax,x(1),9.6,x(1),27.7,ALERT,.85,'--')
    text(ax,x(1),29.9,'1.0',8.8,ALERT,'center')
    for j,k in enumerate(('K3','K4','Z14')):
        y = 25.5-6.3*j
        text(ax,1,y,k,10.2,INK,bold=True)
        u,v = (obj['fatigue_screen'][k]['safety_factor'] for obj in (a,b))
        line(ax,x(0),y,x(10),y,RULE,.75)
        line(ax,x(u),y,x(v),y,SLATE,1.35)
        for val,c,col,m in ((u,BASE,80.8,'o'),(v,RIB,97.5,'D')):
            ax.plot(x(val),y,marker=m,ms=6.2,color=c,zorder=5)
            text(ax,col,y,f'{val:.3f}',9.6,c,'right')
    z = [p['jobs'][k]['corner']['fatigue_screen']['Z14']['safety_factor'] for k in ('refined','reinforced_refined')]
    text(ax,1,7.3,f'折角单面外推的 Z14 比值为 {z[0]:.2f} → {z[1]:.2f}',9.5,SLATE)
    text(ax,1,2.7,'热点仅作敏感性分析。名义应力对照见正文。',9.3,SLATE)


def render(data,mesh,qa=None):
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import font_manager,pyplot as plt

    font = 'Microsoft YaHei'
    require(font in {i.name for i in font_manager.fontManager.ttflist},'missing CJK font')
    svg,png = io.BytesIO(),io.BytesIO()
    opts = {'font.family':'sans-serif','font.sans-serif':[font,'DejaVu Sans'],
            'svg.hashsalt':'wave5_step2c_20261223','svg.fonttype':'none','pdf.fonttype':42,
            'axes.unicode_minus':False,'path.simplify':False,'figure.dpi':110,'savefig.dpi':300}
    with mpl.rc_context(opts):
        fig,axs = plt.subplots(2,2,figsize=(12.6,9.3))
        fig.subplots_adjust(left=.028,right=.974,bottom=.022,top=.983,hspace=.058,wspace=.075)
        geometry_panel(axs[0,0],mesh)
        geometry_check(axs[0,1],data['cad'])
        convergence(axs[1,0],data['p16'])
        reinforcement(axs[1,1],data['p16'])
        fig.canvas.draw()
        boxes = [(artist.get_window_extent(),artist.get_text()) for ax in axs.flat for artist in ax.texts]
        for i,(b,label) in enumerate(boxes):
            require(fig.bbox.contains(*b.min) and fig.bbox.contains(*b.max),f'label clipped {label}')
            for other,name in boxes[:i]:
                require(not b.overlaps(other),f'text collision {label} / {name}')
        if qa:
            scripts = Path.home()/'.codex/skills/nature-figure/scripts'
            if (scripts/'audit_panel_alignment.py').is_file():
                sys.path.insert(0,str(scripts))
                try:
                    from audit_panel_alignment import require_matplotlib_panel_alignment
                    require_matplotlib_panel_alignment(fig,json_out=qa/'figure.alignment.json',
                        overlay_svg=qa/'figure.alignment.svg',tolerance_pt=1.5,gutter_tolerance_pt=1.5,
                        require_panel_labels=True,strict=True)
                finally:
                    sys.path.remove(str(scripts))
        fig.savefig(svg,format='svg',metadata={'Title':TITLE,'Description':DESCRIPTION,'Date':None})
        fig.savefig(png,format='png',dpi=300,metadata={'Title':TITLE,'Description':DESCRIPTION})
        if qa:
            fig.savefig(qa/'figure.pdf',format='pdf',
                        metadata={'Title':TITLE,'Subject':DESCRIPTION,'CreationDate':None})
        plt.close(fig)
    doc = ET.fromstring(svg.getvalue())
    require(len(doc.findall('.//{*}text'))==len(boxes) and not doc.findall('.//{*}image'),
            'SVG labels must remain text; vector faces only')
    return {FIG+'.svg':svg.getvalue(),FIG+'.png':png.getvalue()}


def fmt_xyz(v):
    return '('+', '.join(f'{x:.3f}' for x in v)+')'


def report(data):
    cad,p = data['cad'],data['p16']
    files,jobs = cad['files'],p['jobs']
    parent = p['global_input']
    fine,rib = jobs['refined'],jobs['reinforced_refined']
    a,b = fine['hotspot'],rib['hotspot']
    cmp = p['comparisons']
    state = a['amplitude_state']
    out = []
    add = out.append
    add('# Step 2C　JC4.2.0 下承式检查车实体与 P16 支承节点')
    add('**研究状态**　`engineering_release: false`。本次核验覆盖静态车桥几何和线弹性节点响应。')
    add(f"**结果摘要**　L4 锁定版纯车由 10 个多实体组件构成，含桥版共 11 个。"
        f"车桥布尔交集为 0.0 mm³，L4 主桁及端塔最小净距为 {files[BOTH]['crossing_closest']['distance_mm']:.2f} mm。"
        f"连同吊挂接口外的门架构件，最小净距为 {files[BOTH]['non_interface_closest']['distance_mm']:.2f} mm。"
        f"复核网格上，法兰由 8 mm 加厚至 16 mm 后，同一点的结构热点应力范围由 {a['delta_hs_mpa']:.3f} "
        f"降至 {b['delta_hs_mpa']:.3f} MPa，减少 {-cmp['reinforcement_refined_pct']['delta_hs_mpa']:.2f}%。")
    add(f'![整车实体投影、净距与局部补强对照]({FIG}.svg)')
    add('**图注**　a 的正视、轴测、右端塔顶层和门架端视均由含桥 STEP 的重读面片投影。'
        '浅灰箱梁作背景，银蓝色车体按面法向明暗着色，深色细线仅描出可见面的轮廓和折边。局部视图只保留相应构件。'
        'b 的外廓按 X、Y、Z 排列。'
        'c 左侧用细网格的有符号应力外推，右侧对比三种网格的热点绝对值和未平均的等效峰值。'
        'd 按复核网格比较补强效果。下半图以热点应力范围作敏感性对照。')
    add('## 6.2.1　同源骨架、AP214 多实体装配与三维净距')
    add('### 车体构型与 SolidWorks 2018 导入边界')
    add('X 沿车长，Y 向上，Z 沿桥。原点取两轨中间的梁底标高。下弦、走道面和上弦轴线分别位于 '
        'Y = −2450、−2000、−850 mm。两道腰杆分别高出走道 395、755 mm。上弦顶缘兼作围护顶梁。'
        '门架吊点位于 Z = ±600 mm，150 mm 方箱立柱向下贯通主桁。'
        '各端塔四柱轴距 890 × 1290 mm，方管外廓及 P16 板面均为 950 × 1350 mm。'
        '钢板厚 4 mm，顶护栏高 1200 mm。两块平台均为完整平板，花纹、爬梯、入口安全门和登塔路径留待详设。')
    for key,r in cad['sources'].items():
        add(f"- **{key}**　对应 `{r['batch']}`，{r['member_count']} 根空心杆、{r['plate_count']-2} 块走道板和两块 P16。"
            f"骨架 SHA-256 为 `{r['skeleton_sha256']}`。")
    add(f"用隔离环境内的 CadQuery {cad['cadquery']} 和 OCP {cad['ocp']} 建模。"
        '按 BEAM188 的局部方向在截面上布置外轮廓及 B−2t、H−2t 内孔。板角节点取上表面，向下沿板面法向拉伸。'
        '同组实体用 `cq.Compound.makeCompound` 组成一个命名子件，保留每个空心杆和每块板的独立实体。'
        '每份文件采用 AP214IS，保留解析面和曲线，省去冗余面参数曲线。'
        'XCAF 重读均得到单一根装配，顶层组件均可见，未出现下级装配。逐件复核名称、组别、颜色和实体数。'
        '已在文件结构层面消除数百个独立装配实例。未在 SolidWorks 2018 切换 3D Interconnect 或计时，'
        '本次结果不能证明任意工作站上的显示状态和导入速度。')
    lines = ['| AP214 文件 | 大小 (MiB) | 顶层实例 | 有效实体 / 总数 | 车桥实体对 | 交集 (mm³) |',
             '|---|---:|---:|---:|---:|---:|']
    for name in STEPS:
        r = files[name]
        lines.append(f"| [{name}](cad_step/{name}) | {r['bytes']/2**20:.2f} | {r['component_count']} | "
                     f"{r['valid_count']} / {r['solid_count']} | {r['pairs_tested']} | {r['intersection_mm3']:.1f} |")
    add('\n'.join(lines))
    lines = ['| 多实体组件 | L1 纯车 | L4 纯车 | L4 含桥 | sRGB |','|---|---:|---:|---:|---|']
    for j,r in enumerate(files[BOTH]['components']):
        counts = [v['components'][j]['solids'] if j<v['component_count'] else 0
                  for v in (files[L1],files[L4],files[BOTH])]
        lines.append(f"| `{r['name']}` | {counts[0]} | {counts[1]} | {counts[2]} | `{r['color']}` |")
    add('\n'.join(lines))
    add(f'车体十组统一采用银蓝色碳钢基色 `{STEEL}`，桥梁包络采用浅灰色 `{CONCRETE}`。'
        'STEP 保存未叠加光照的基色，图 a 单独渲染明暗和轮廓。'
        f'OCCT 合并相同的 sRGB 定义，纯车文件各有 {files[L4]["colour_rgb_count"]} 个 `COLOUR_RGB`，'
        f'含桥文件有 {files[BOTH]["colour_rgb_count"]} 个。每个实体的表面颜色均经 XCAF 重读核对。')
    if data['cad_only_refresh']:
        add(f"本次仅刷新 CAD 与图文，发布目录为 `{data['publication_batch']}`。"
            "沿用原批次 5 份 P16 RST，未新增 Step 2B 或 2C 求解。重读网格哈希、车桥净距及 P16 结果均与原批次一致。")
    add('L4 第 5 组为实际中跨 K 撑，L1 采用标准腹杆，第 5 组对应肩部底面 X 撑。'
        '第 10 组包含走道、P16 和 P17。第 11 组为箱梁占用包络，Z 向两端各多出 500 mm，'
        '该参照体宽度单列。每个 MANIFOLD_SOLID_BREP 均用 `cq.importers.importStep` 重读并检查有效性、'
        '闭合壳、体积与外包尺寸，FACETED_BREP 为零。含桥和纯车版的车体坐标及三角形索引摘要一致。')
    add('### 外廓与质量闭合')
    lines = ['| 构型 | 车体最小坐标 (mm) | 车体最大坐标 (mm) | 理论外包最大误差 (mm) | 左 / 右端塔净距 (mm) |',
             '|---|---|---|---:|---:|']
    for name in (L1,L4):
        r = files[name]
        bbox = r['vehicle_bbox_mm']
        tower = r['end_towers']
        lines.append(f"| {STEPS[name]} | {fmt_xyz(bbox[:3])} | {fmt_xyz(bbox[3:])} | "
                     f"{r['max_bbox_error_mm']:.3e} | {tower['left']['distance_mm']:.2f} / "
                     f"{tower['right']['distance_mm']:.2f} |")
    add('\n'.join(lines))
    add('外廓按杆件外表面和板的实际厚度计，节点位置与端部外表面间的差值另存于 `bbox_minus_node_mm`。'
        '车体中每一根杆和每一块板均位于 Z = −675 至 +675 mm。'
        '按重读后门架实体在 Z = ±350 mm 通行带内的最低点测得净高 1807 mm。')
    lines = ['| 构型 | 骨架毛重 | CAD 重读扣除 P17 | P17 增量 | CAD 毛重 | 并集估重 | 附加集中质量 | 全局 FEA 质量 |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name in (L1,L4):
        key,r = STEPS[name],files[name]
        src = cad['sources'][key]
        lines.append(f"| {key} | {src['structural_kg']:.3f} | {r['skeleton_gross_mass_kg']:.3f} | "
                     f"{r['p17_increment_kg']:+.3f} | {r['gross_mass_kg']:.3f} | {r['net_mass_kg']:.3f} | "
                     f"{src['added_kg']:.3f} | {src['total_kg']:.3f} |")
    add('\n'.join(lines))
    add(f"质量单位为 kg。按 Q355B 密度 7850 kg/m³ 逐实体累计毛质量。中心线直切使杆端局部交叠，"
        f"用 Manifold3D {cad['manifold3d']} 对已核容的封闭多面体求并集，估计扣重。"
        "车体内交叠、板端连接与下料切口仍需制造详图复核。"
        "全局模型计入骨架毛重和轮组等集中质量，P17 只用于 CAD 外观。若保留实体踏步，须按新增质量重算轮压、模态及围护有效高度。")
    for name in (L1,L4):
        steps = files[name]['p17']
        dims_text = '，'.join(f"{side}侧 {v['count']} 级，步距 {v['pitch_mm']:.2f} mm，级高 {v['rise_mm']:.2f} mm"
                            for side,v in (('左',steps['left']),('右',steps['right'])))
        add(f"- **{STEPS[name]}**　{dims_text}。")
    add('P17 按 760 mm 宽、4 mm 厚钢制折板表现水平踏面和竖向支承，未模拟花纹、焊缝或踏步承载能力。'
        '这些尺寸用于外观评审，未作 GB 4053.2 合规认定。')
    add('### 轨道吊挂接口与越障区')
    add('所有车桥实体对均执行 `BRepAlgoAPI_Common` 及 `BRepExtrema_DistShapeShape`。'
        '交集按三维实体体积直接累加，未将正体积截断为零。纯车文件采用同源箱梁独立参照体，含桥文件使用重读箱梁。'
        '下列数据均为未变形几何，未扣除运行变形、施工偏差及梁体运动。')
    lines = ['| 构型 | 吊耳接触 | 扣除吊耳 | 接口以外 | 主桁、悬臂与端塔 | 越障控制构件 |',
             '|---|---:|---:|---:|---:|---|']
    for name in (L1,BOTH):
        r = files[name]
        lines.append(f"| {STEPS[name]} | {r['min_3d_clearance_mm']:.3f} | {r['non_pin_closest']['distance_mm']:.3f} | "
                     f"{r['non_interface_closest']['distance_mm']:.3f} | {r['crossing_closest']['distance_mm']:.3f} | "
                     f"{r['crossing_closest']['name']} |")
    add('\n'.join(lines))
    g = files[BOTH]['crossing_closest']
    add(f"L4 越障最近点为车体 {fmt_xyz(g['points_mm'][0])} 和箱梁 {fmt_xyz(g['points_mm'][1])}，单位均为 mm。"
        "轨道吊挂接口仅包括轨道竖直截面内上端达到 Y = −110 mm 或更高的门架构件。"
        "四个吊耳端面达到 Y = 0，全车最小距离为 0 mm。箱梁式横梁中心 Y = −110 mm，半高 75 mm，顶面净距 35 mm。"
        "所有小于 150 mm 的构件均在该接口内，完整编号见证据文件的 `below_limit`。"
        "两种车体的肩部框架静态余量均为 3 mm，需另核安装误差与变形。")
    add('## 3.3.2　右端塔 P16 支承节点跨尺度验证')
    add('### 全局结果与载荷移交')
    add(f"全局母算例为 `{parent['batch']}/static11.rst`，SHA-256 为 `{parent['global_rst_sha256']}`。"
        f"按右塔平台 {parent['p16_id']} 的内侧负 Z 支座定位节点 {parent['node_id']}，"
        f"坐标 {fmt_xyz(parent['xyz_mm'])} mm。板面节点 {parent['plate_node_id']} "
        f"通过 34 mm 刚性偏置与顶框连接，周围有 4 个 SHELL181 单元，编号为 "
        f"{', '.join(map(str,parent['shell_eids']))}。")
    lines = ['| 杆端 | 骨架杆号 | BEAM188 单元号 | I → J 节点 | 截面 B × H × t (mm) |',
             '|---|---:|---:|---|---|']
    for key,role in (('post_J','塔柱 J'),('header_I','Z 向顶框 I'),('longitudinal_I','X 向顶框 I'),
                     ('diagonal_J','斜撑 J'),('guard_I','平台护栏 I')):
        v = parent['incident_beams'][key]
        lines.append(f"| {role} | {v['member_id']} | {v['eid']} | {v['nodes'][0]} → {v['nodes'][1]} | "
                     f"{' × '.join(f'{a:g}' for a in v['tube_mm'])} |")
    add('\n'.join(lines))
    lines = ['| 工况 | 全局结果集 | 角柱 J 端 ENF 力 (N) | 角柱 J 端 ENF 力矩 (N·mm) | 名义应力绝对值 (MPa) |',
             '|---|---:|---|---|---:|']
    for lc,v in parent['cases'].items():
        lines.append(f"| {lc} | {v['set_id']} | {fmt_xyz(v['post_J'][:3])} | {fmt_xyz(v['post_J'][3:])} | {v['sigma_nom_mpa']:.5f} |")
    add('\n'.join(lines))
    residual = np.abs([v['residual'] for v in parent['cases'].values()])
    add(f"按 11 工况结果集顺序读取 ENF、EMS 和节点六自由度。角柱 J 端 SMISC 36 至 40 的轴力与双向弯曲应力逐角有符号相加，"
        f"与 N/A 和 M/W 独立核对。以 {parent['node_id']} 为局部原点，三轴与全局平行。"
        f"四个板单元的 ENF 合量按几何偏心移至顶框，并计入分担质量 {parent['tributary_kg']:.6f} kg 的惯性力。"
        "支座外力逐工况与 APDL 的 F 指令核对。LC2、LC8 与 LC9 的半数活载由该平台四个支座分担，每个支座为 2500 N。"
        f"计入所有相接杆端、板和外载后，节点最大力残差为 {residual[:,:3].max():.3e} N，"
        f"最大力矩残差为 {residual[:,3:].max():.3e} N·mm。")
    add('### 局部几何、边界与收敛')
    add(f"采用 ANSYS 18.0 线弹性 SHELL181，E = {parent['E_mpa']:.0f} MPa，ν = {parent['nu']:.2f}。"
        '角柱及正交顶框均为 60 × 60 × 5 mm 方管。管壁中面共边，转角处共用壁面，两个顶框切口分别位于 X 和 Z 为 300 mm 处。'
        '在柱下切口 Y = −327.5 mm 处用一次 NSEL,S 选择并固结。支反力同时计入位置力矩和约束力矩。'
        '局部位移检查限值为 3 mm。')
    add('从全局 950 × 1350 × 4 mm 的 P16 取内角 330 × 330 mm 板区，X、Z 均为 −30 至 300 mm。'
        '板中面 Y = 32 mm，沿两根顶框双边线以 CERIG 传递 4.5 mm 中面偏置，保留自由悬边。'
        'Y = −27.5 mm 的 145 × 145 mm 一体法兰替代两向顶框底壁，基准厚度 8 mm。'
        '局部板带、法兰和理想连接用于构造对比，尚无焊缝实测尺寸。')
    add('两向顶框内力各移交对应环形切口，斜撑力移交 X 为 52.5 至 102.5 mm、Z 为 ±20 mm 的承压带。'
        '护栏、板和节点外力分别沿柱顶投影内的加载面分配。按分担长度或面积加权，以最小范数分配节点力，'
        '逐个加载面守恒三向合力及对原点的三个力矩，局部不另加重力或人员荷载。'
        '本试验以全局节点合量驱动，未逐点传递全局位移或整块板的分布面压。')
    add(f"同一网格的两套命令流仅标题和法兰厚度有差异。法兰加厚到 16 mm 后，局部质量增加 "
        f"{rib['mesh']['mass_kg']-fine['mesh']['mass_kg']:.3f} kg，未向整车反馈增重或刚度变化。")
    lines = ['| 网格 | 节点 / 壳单元 | 最大边长 / 焊趾首层 (mm) | 峰值 vM (MPa) | P16 板峰值 (MPa) | 最大位移 (mm) | 热点绝对值 (MPa) | SCF |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    for k in ('coarse','fine','refined','reinforced','reinforced_refined'):
        j = jobs[k]
        m,h = j['mesh'],j['hotspot']
        fields = list(j['fields'].values())
        lines.append(f"| {LABELS[k]} | {m['nodes']} / {m['shell181']} | {m['max_edge_mm']:.2f} / {m['toe_first_mm']:.2f} | "
                     f"{max(v['peak_vm_mpa'] for v in fields):.3f} | {max(v['p16_vm_mpa'] for v in fields):.3f} | "
                     f"{max(v['max_usum_mm'] for v in fields):.5f} | "
                     f"{h['max_abs_hs_mpa']:.4f} | {h['scf']:.4f} |")
    add('\n'.join(lines))
    add(f"表中位移和等效应力取各自包络。热点绝对值的控制状态为 {state}。原案粗至细和细至复核的热点绝对值变化 "
        f"{cmp['coarse_to_fine_pct']['hs_mpa']:+.2f}%、{cmp['fine_to_refined_pct']['hs_mpa']:+.2f}%，"
        f"补强后细至复核为 {cmp['plated_refinement_pct']['hs_mpa']:+.2f}%。对应的应力范围变化依次为 "
        f"{cmp['coarse_to_fine_pct']['delta_hs_mpa']:+.2f}%、{cmp['fine_to_refined_pct']['delta_hs_mpa']:+.2f}%、"
        f"{cmp['plated_refinement_pct']['delta_hs_mpa']:+.2f}%。本次两项指标均以粗至细小于 2%、细至复核小于 1% 为数值复核条件。")
    peak = max(fine['fields'].values(),key=lambda v:v['peak_vm_mpa'])
    add(f"原案复核网格的未平均等效峰值位于局部 {fmt_xyz(peak['peak_xyz_mm'])} mm，"
        f"细至复核仍变化 {cmp['fine_to_refined_pct']['peak_vm_mpa']:+.2f}%。"
        "理想尖角附近的单元峰值未收敛，不能作为焊趾疲劳应力范围。")
    add('### 焊趾结构热点与双国标疲劳对照')
    add('依据 [IIW 焊接接头疲劳建议，式 (2.7)](https://svv.cz/files/IIW182307FatigueRecomm20121017.pdf#page=29)，'
        '未显式建焊道时，将管壁与法兰结构交线作为外推原点。沿管壁向下取外表面垂直焊趾的有符号 σY，'
        '只在同面相邻壳角点间平均。在 t = 5 mm 时，0.4t 和 1.0t 分别是 2、5 mm。'
        '按 σhs = 1.67 σ0.4t − 0.67 σ1.0t，SCF = |σhs| / |σnom|。'
        f"用 POST1 的 SHELL,TOP 和 RSYS,0 在中心、近角部和折角复核二进制应力，每算例 {fine['receipt']['probe_count']} 个检查值。")
    add(f"四面按横向 2.5 mm 等距布置 92 条测线。84 条平直管壁测线中按同一点的最大应力幅选取 "
        f"`{a['path']}`，外推原点的壳中面全局坐标为 {fmt_xyz(a['global_path_mm'][0])} mm。"
        "另将四个折角两侧的 8 条单面测线单列，不对跨折角的应力作平均。"
        "LC5 为无自重的纯活载增量，保留原值并在线弹性条件下将位移及应力张量与 LC1 相加后重算等效应力。")
    lines = ['| 工况 | 名义应力 | 原案 σ0.4t | 原案 σ1.0t | 原案 σhs | SCF | 补强 σhs | 补强 SCF |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    for lc in ('LC1','LC2','LC5','LC8','LC9','LC1+LC5'):
        u,v = a['case_metrics'][lc],b['case_metrics'][lc]
        lines.append(f"| {lc} | {u['sigma_nom_mpa']:.4f} | {u['sigma_04t_mpa']:.4f} | {u['sigma_10t_mpa']:.4f} | "
                     f"{u['sigma_hs_mpa']:.4f} | {u['scf']:.4f} | {v['sigma_hs_mpa']:.4f} | {v['scf']:.4f} |")
    add('\n'.join(lines))
    add(f"应力单位为 MPa。LC1、LC2、LC1 + LC5、LC8、LC9 构成假设的常幅包络，"
        f"控制状态为 {a['max_state']} 与 {a['min_state']}。原案和补强工作应力幅分别为 {a['delta_hs_mpa']:.4f} 和 "
        f"{b['delta_hs_mpa']:.4f} MPa。若直接对五个未组合结果集取极差，则分别为 "
        f"{a['raw_case_envelope']['delta_hs_mpa']:.4f} 和 {b['raw_case_envelope']['delta_hs_mpa']:.4f} MPa。"
        "未取得运行时序与风载频次，不能将包络解释为实测应力谱。")
    add('**许用值依据**')
    add('1. [GB/T 3811—2008](../LlmWpfPrototype/KnowledgeBase/GB_T_3811_2008/3811-2008-gbt-e-300.pdf#page=61) 第 3.4、5.8 节及附录 O 表 O.2。'
        '按 2 × 10⁶ 次取 B7，假定 S4 得 E8。以 3.6、4.6 焊接细节作为 K3、K4 两种质量情景。'
        '表 33 的对称循环基本值分别为 45、27 MPa。表列钢种为 Q235 或 Q345，此处向 Q355B 作类比，'
        '抗拉强度参数按项目材料库取 470 MPa。按绝对值较大的应力确定拉压分支，r 为另一端有符号应力与其比值。'
        '表 31、32 的许用最大应力乘 (1−r) 得许用范围。当前控制线为同号压应力，'
        '采用 2S(1−r)/[1−(1−S/(0.45σb))r]，并检查最大压应力上限。')
    add('2. [GB 50017—2017](../LlmWpfPrototype/KnowledgeBase/GB_50017_2017/GB%2050017-2017%20钢结构设计标准（含条文说明）.pdf#page=216) 第 16 章、表 16.2.1-1 与附录 K 表 K.0.5 第 33 项。'
        '按壁厚 ≤8 mm、端板角焊缝拼接矩形管母材、二级外观质量类比为 Z14，厚度修正取 1。'
        '采用 2 × 10⁶ 次表列 36 MPa、5 × 10⁶ 次 26 MPa 及截止限 14 MPa。'
        '上述三项取自表 16.2.1-1。应力范围高于 26 MPa 时采用 C = 0.09 × 10¹²、β = 3 的分支。'
        '项目 PDF 的式 (16.2.2-3) 在转折应力处未显示平方项。14 至 26 MPa 段仅列从表中转折点延伸的 '
        '5 × 10⁶ × (26/Δσ)⁵ 研究指标，低于 14 MPa 以 10⁸ 次标示表列下界。'
        '两种类比均不构成焊接细节定级或寿命认证。')
    nom = p['nominal_fatigue']
    add('**名义应力口径**　GB 50017 第 16.1.3 条规定采用名义应力。'
        f"全局柱端四个角各自固定取幅，最大名义应力幅 {nom['largest_delta_mpa']:.4f} MPa。"
        f"按各角最小许用幅比，K3、K4、Z14 依次为 {nom['minimum_factor']['K3']:.3f}、"
        f"{nom['minimum_factor']['K4']:.3f}、{nom['minimum_factor']['Z14']:.3f}。"
        "两种局部构造共用全局解，名义应力结果相同。Z14 低于截止限，表内可记为至少 10⁸ 次。")
    add('**热点幅敏感性对照**　下表以 Δσhs 直接代入细节许用幅，可能重复考虑局部应力集中。'
        '比值为许用幅 / 实际幅，裕度为 (比值−1) × 100%。此表不构成国标合格判定。'
        'GB/T 3811 的工作级别法不直接给出连续寿命，K3、K4 仅列 N* = 2 × 10⁶ × 比值³ 的等效指标，'
        '指数 3 为比较假设。Z14 列为上述条件下的分段指标，10⁸ 次按下界列示。')
    lines = ['| 构造 | 情景 | r | 热点幅 (MPa) | 许用幅 (MPa) | 比值 | 裕度 | 比较指标 (万次) |',
             '|---|---|---:|---:|---:|---:|---:|---:|']
    for k in ('refined','reinforced_refined'):
        v = jobs[k]['hotspot']['fatigue_screen']
        for detail in ('K3','K4','Z14'):
            q = v[detail]
            lines.append(f"| {LABELS[k]} | {detail} | {v['stress_ratio']:.4f} | {v['delta_mpa']:.3f} | "
                         f"{q['allowable_range_mpa']:.3f} | {q['safety_factor']:.4f} | {q['margin_pct']:+.2f}% | "
                         f"{q['equivalent_cycles']/1.e4:.2f} |")
    add('\n'.join(lines))
    add('**折角与结论边界**　折角外表面方向不唯一，直角壳未包含真实圆角、残余应力及焊根。'
        '下表仍披露两侧分开外推后的最不利单面结果。')
    lines = ['| 构造 | 单面最大绝对值 (MPa) | 应力幅 (MPa) | K3 比值 | K4 比值 | Z14 比值 |',
             '|---|---:|---:|---:|---:|---:|']
    for k in ('coarse','fine','refined','reinforced','reinforced_refined'):
        q = jobs[k]['corner']
        v = q['fatigue_screen']
        lines.append(f"| {LABELS[k]} | {q['max_abs_hs_mpa']:.3f} | {q['delta_hs_mpa']:.3f} | "
                     f"{v['K3']['safety_factor']:.3f} | {v['K4']['safety_factor']:.3f} | {v['Z14']['safety_factor']:.3f} |")
    add('\n'.join(lines))
    add(f"按复核网格，平直壁控制线 SCF 由 {a['scf']:.3f} 降至 {b['scf']:.3f}，下降 "
        f"{-cmp['reinforcement_refined_pct']['scf']:.2f}%。"
        "折角指标也有改善。是否可用于制造仍取决于节点详图、端板实际连接形式、焊缝检验、"
        "平台独立载荷及全局反馈复算，不能据此签发疲劳寿命或工程放行证明。")
    add('## 可复核记录')
    add(f"算例根目录为 `{data['batch']}`。每组含 5 个静力结果集。下表残差为三分量及所有工况的绝对最大值。"
        "约束反力按二进制 RST 回读，力和力矩阈值分别为 0.01 N、1 N·mm。结果留在 E 盘，未向归档队列提交。")
    lines = ['| 子目录 | 退出码 | 错误 / 警告 | 力残差 (N) | 力矩残差 (N·mm) | POST1 应力差 (MPa) |',
             '|---|---:|---:|---:|---:|---:|']
    for k,j in jobs.items():
        r = j['receipt']
        lines.append(f"| {k} | {r['exit_code']} | {r['error_count']} / {r['warning_count']} | "
                     f"{r['max_force_residual_n']:.2e} | {r['max_moment_residual_nmm']:.2e} | {r['probe_max_diff_mpa']:.2e} |")
    add('\n'.join(lines))
    add('### 文件 SHA-256')
    for k,v in files.items():
        add(f"- `{k}`　`{v['sha256']}`")
    for k,v in jobs.items():
        add(f"- `{k}/p16.rst`　`{v['receipt']['rst_sha256']}`")
    add('完整输入绑定、工况、逐点应力与回执见 [实验数据](wave5_step2c_delivery_evidence.json)。'
        '三视图顶点及三角形索引见 [重读投影数据](cad_step/step2c_readback_views.json.gz)。'
        '在当前工作树执行 `run_step2c_demo.py --offline` 可在不调用求解器的情况下复核装配指纹、重算应力与疲劳指标，'
        '并按字节比对报告、可编辑 SVG 和 300 DPI PNG。')
    return ('\n\n'.join(out)+'\n').encode('utf8')
