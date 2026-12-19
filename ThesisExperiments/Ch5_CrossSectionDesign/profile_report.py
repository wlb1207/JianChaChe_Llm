"""Offline section deliverables for the WPF client and replayed lab examples."""
from html import escape as esc
from pathlib import Path
import json,csv,hashlib,math,shutil,base64,os
from bridge_outline import ensure,ZONES,SIDE_NAME
from bridge_design import solve,OBJECTIVES
from design_contract import design_hash

def num(v,digits=2):
    return '—' if v is None else format(v,f',.{digits}f').rstrip('0').rstrip('.') if digits>0 else f'{v:,.0f}'

def table(head,rows,cls=''):
    def row(v,tag):
        return '<tr>'+''.join(f'<{tag}>{esc(str(c))}</{tag}>'for c in v)+'</tr>'
    return f'<div class="table"><table class="{cls}"><thead>{row(head,"th")}</thead><tbody>'+''.join(row(r,"td")for r in rows)+'</tbody></table></div>'

def traces(geometry,selected):
    """Closed loops and polylines in the physical system (x right, y above P35)."""
    l,r=(geometry['sides'][k]for k in ('left','right'))
    if 'contours' in geometry:
        for item in geometry['contours']:
            yield 'BRIDGE',item['vertices_mm'],True
    else:
        boundary=[(-x,y)for x,y in reversed(l['poly'])]+r['poly'][1:-1]
        yield 'BRIDGE',boundary,True
    for pts in geometry['obstacles']:yield 'OBSTACLE',pts,True
    car=selected['car']
    def lerp(a,b,t):return tuple(x+(y-x)*t for x,y in zip(a,b))
    for side,g in geometry['sides'].items():
        sign=g['sign']
        def mirror(pts):return [(sign*x,y)for x,y in pts]
        for i,(p,q)in enumerate(zip(g['poly'],g['poly'][1:-2])):
            if p!=q:yield 'SURF_'+g['zones'][i].upper(),mirror([p,q]),False
        inner,outer=car['inner_steel_polyline'],car['outer_steel_polyline']
        yield 'BODY',mirror(outer+list(reversed(inner[:-1]))),True
        for j in range(selected['n2']):
            t=j/selected['n2'];u=(j+1)/selected['n2']
            yield 'WEB',mirror([lerp(inner[2],inner[3],t),lerp(outer[2],outer[3],t),lerp(inner[2],inner[3],u)]),False
        for x1,x2 in car['standing_segments'][:3]:
            yield 'WALK',mirror([x1,x2]),False
        rail=car['rail_s_mm']; y=car['lug_top_y_mm']
        yield 'HANGER',mirror([(rail-225,-650),(rail+225,-650),(rail+225,y),(rail-225,y)]),True
        yield 'HANGER_AXIS',mirror([(rail,-800),(rail,g.get('rail_support',{}).get('y_mm',geometry['datum_mm']))]),False
        section=selected['sides'][side]
        yield 'GAP',mirror([section['car_pt'],section['bridge_pt']]),False
        yield 'BOARD',mirror([(selected['tower_s_mm'],selected['platform_y_mm']),section['landing_target_mm']]),False
        if section.get('worst_point') is not None:
            from envelope_solver import _dist_pt_to_seg
            worst=section['worst_point']
            _,foot=min(_dist_pt_to_seg(*worst,*a,*b)for a,b in car['standing_segments'])
            yield 'REACH',mirror([worst,foot]),False
    x=-selected['rail_mm']*.5
    for length in selected.get('plan',{}).get('rail_bays_mm',[]):
        yield 'WEB',[(x,inner[0][1]),(x,-518),(x+length,inner[0][1])],False
        x+=length
    for sign in (-1,1):yield 'WEB',[(sign*x,inner[0][1]),(sign*x,-518),(sign*inner[1][0],inner[1][1])],False

def section_svg(geom,selected):
    series=list(traces(geom,selected))
    pts=[p for k,chain,_ in series for p in chain]
    half=max(abs(x) for x,y in pts);ymin=min(y for x,y in pts);ymax=max(y for x,y in pts)
    scale=min(1050/(2*half),440/(ymax-ymin))
    def xy(a,b):return 590+a*scale,285+(ymax*.5+ymin*.5-b)*scale
    def path(coords,stroke,width=1.6,fill="none",close=False,dash=False):
        d='M'+'L'.join('%.2f %.2f'%xy(*pt) for pt in coords)+('Z' if close else '')
        style=' stroke-dasharray="5 4"' if dash else ''
        return f'<path d="{d}" stroke="{stroke}" fill="{fill}" stroke-width="{width}"{style}/>'
    items=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1180 580" role="img" aria-label="桥梁与检查车等比例断面示意" font-family="Microsoft YaHei UI,sans-serif">',
           '<rect width="1180" height="580" fill="#f8fbfc" rx="10"/>']
    for x in range(-int(half)//1000*1000,int(half)+1,1000):
        items.append(path([(x,ymin),(x,ymax)],'#e6edf2',.75))
    for y in range(0,int(ymax),1000):
        items.append(path([(-half,y),(half,y)],'#e6edf2',.75))
    for layer,ps,closed in series:
        color,thick,fill={'BRIDGE':('#556e81',2,'#d4e2eb'),'BODY':('#057e76',2,'#dcf4ed'),
         'HANGER':('#284b6e',1.6,'#c1d7e3'),'HANGER_AXIS':('#385e76',1,'none'),
         'GAP':('#cd5117',3,'none'),'BOARD':('#d38924',1.5,'none'),'REACH':('#7357b4',1.6,'none'),
         'OBSTACLE':('#b14415',1.9,'#ffd7ac'),'WALK':('#124554',2.3,'none'),
         'WEB':('#219c90',1.3,'none')}.get(layer,('#56779a',2.,'none'))
        items.append(path(ps,color,thick,fill,closed,layer in ('BOARD','REACH','HANGER_AXIS')))
        if layer=='GAP':
            for pt in ps:
                x,y=xy(*pt);items.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="4" fill="#d95c20" stroke="white"/>')
    items.append(path([(0,ymin),(0,ymax)],'#8093a5',1,dash=True))
    l,r=(geom['sides'][s]['end']for s in ('left','right'))
    for a,b,height,txt in [(-l,r,30,'桥宽'),(-selected['rail_mm']/2,selected['rail_mm']/2,548,'轨距')]:
        x1,x2=xy(a,0)[0],xy(b,0)[0];x=(x1+x2)/2
        items.append(f'<path d="M{x1} {height}H{x2}M{x1} {height-7}v14M{x2} {height-7}v14" stroke="#46637a" fill="none"/>')
        items.append(f'<rect x="{x-95}" y="{height-16}" width="190" height="32" fill="#f8fbfc"/><text x="{x}" y="{height+6}" text-anchor="middle" font-size="17" fill="#193c55">{txt} {num(b-a)} mm</text>')
    for name,info in selected['sides'].items():
        sign=geom['sides'][name]['sign'];x,y=xy(sign*info['bridge_pt'][0],info['bridge_pt'][1])
        tx=x-sign*98; ty=min(502,max(77,y-46))
        items.append(f'<path d="M{x} {y}L{tx} {ty}" fill="none" stroke="#be571b"/><rect x="{tx-83}" y="{ty-18}" width="166" height="27" rx="4" fill="#fff6ea"/>')
        items.append(f'<text x="{tx}" y="{ty+1}" font-size="16" text-anchor="middle" fill="#a74812">{SIDE_NAME[name]} {num(info["clearance_mm"])} mm</text>')
    return ''.join(items)+'</svg>'

def dxf_text(geom,c=None):
    pairs=[]
    from profile_exchange import encode_layer
    def push(k,v):
        pairs.extend((str(k),encode_layer(str(v)) if k in (2,8) else str(v)))
    push(0,'SECTION');push(2,'HEADER');push(9,'$ACADVER');push(1,'AC1015');push(9,'$INSUNITS');push(70,4);push(0,'ENDSEC')
    ensure(c is not None or 'contours' in geom, '旧版断面需布轨结果')
    contours=list(traces(geom,c)) if c is not None else []
    extra={'0'}
    if 'contours' in geom:
        from profile_exchange import dxf_layers
        contours=list(dxf_layers(geom))+[row for row in contours if row[0] not in ('BRIDGE','OBSTACLE')]
        extra.add('DATUM_'+geom['kind'].upper())
    layers=sorted(set(k for k,_,_ in contours)|extra)
    ensure(len(layers)==len({s.casefold() for s in layers}), "DXF 图层名不能仅以大小写区分")
    push(0,'SECTION');push(2,'TABLES');push(0,'TABLE');push(2,'LAYER');push(70,len(layers))
    for k in layers:
        push(0,'LAYER');push(100,'AcDbSymbolTableRecord');push(100,'AcDbLayerTableRecord');push(2,k);push(70,0)
        push(62,{'GAP':1,'BOARD':30,'BODY':4,'BRIDGE':7,'REACH':6,'WALK':3,'HANGER':5}.get(k,8));push(6,'CONTINUOUS')
    push(0,'ENDTAB');push(0,'ENDSEC');push(0,'SECTION');push(2,'ENTITIES')
    if 'contours' in geom:
        push(0,'POINT');push(100,'AcDbEntity');push(8,'DATUM_'+geom['kind'].upper())
        push(100,'AcDbPoint');push(10,0);push(20,'%.8f'%geom['datum_mm']);push(30,0)
    for layer,points,closed in contours:
        unique=[p for i,p in enumerate(points) if i==0 or math.dist(p,points[i-1])>1.e-7]
        if len(unique)<2:continue
        push(0,'LWPOLYLINE');push(100,'AcDbEntity');push(8,layer);push(100,'AcDbPolyline');push(90,len(unique));push(70,int(closed))
        for x,y in unique:push(10,'%.8f'%x);push(20,'%.8f'%y)
    push(0,'ENDSEC');push(0,'EOF')
    return '\n'.join(pairs)+'\n'

STYLE="""
*{box-sizing:border-box}body{margin:0;background:#edf2f6;color:#163149;font:15px/1.65 "Microsoft YaHei UI",sans-serif}main{max-width:1170px;margin:22px auto;background:white;padding:32px 42px;border-radius:14px}header{border-bottom:2px solid #18364c;margin-bottom:20px}h1{font-size:29px;line-height:1.4;margin:5px 0 12px}h2{font-size:19px;margin:26px 0 10px}h3{font-size:16px}p{margin:8px 0}small,figcaption,.muted{color:#506a7d;font-size:13px}a{color:#006862;text-underline-offset:3px}svg{width:100%;display:block}figure{margin:16px 0}figcaption{padding-top:5px}.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}.tiles div{border:1px solid #d7e5eb;background:#f8fbfc;padding:10px 14px;border-radius:8px}.tiles strong{display:block;font-size:23px;color:#0a776f;font-variant-numeric:tabular-nums}section{break-inside:avoid}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid #d9e4eb;text-align:left;padding:8px 10px;vertical-align:top}th{color:#285268;background:#eaf3f6;font-weight:600;white-space:nowrap}tr:nth-child(even){background:#f7fafc}.table{overflow:auto}.note{background:#fff6e7;border-left:4px solid #d38829;padding:12px 14px;color:#764215;margin:12px 0}code{font:12px/1.7 Consolas,monospace;overflow-wrap:anywhere}footer{margin-top:24px;border-top:1px solid #cddae4;padding-top:10px}nav{display:flex;gap:14px;flex-wrap:wrap;margin:10px 0}summary{cursor:pointer;color:#08635c}button{color:white;border:0;border-radius:6px;background:#0c756e;padding:8px 18px;cursor:pointer;float:right}img{max-width:100%;height:auto} @media(max-width:760px){main{margin:0;padding:16px}.tiles{grid-template-columns:1fr 1fr}h1{font-size:23px}th,td{white-space:nowrap}body{font-size:14px}}
@media print{@page{size:A4;margin:14mm}body{background:white;font-size:11pt}main{margin:0;padding:0}button,nav{display:none}.tiles{grid-template-columns:repeat(4,1fr)}.tiles strong{font-size:14pt}table{font-size:9pt}th,td{padding:5px 6px}figure,tr,h2{break-inside:avoid}h2{break-after:avoid}.table{overflow:visible}svg{max-height:105mm}a{text-decoration:none;color:inherit}}
"""
def html(title,body):
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+esc(title)+'</title><style>'+STYLE+'</style><main>'+body+'</main></html>'

def link(path,title):
    return f'<a href="{esc(str(path),quote=True)}">{esc(title)}</a>'

def tiles(fields):
    return '<div class="tiles">'+''.join(f'<div><small>{esc(name)}</small><strong>{esc(text)}</strong></div>' for name,text in fields)+'</div>'

def plan_rows(c):
    p=c['plan'];d=c['design'];k=d['bridge']
    specs=[('梁底至走道',num(k['walkway_to_soffit_mm'])+' mm','安装标高假设，需核对轨道及吊点'),('计算轨距',num(c['rail_mm'])+' mm','杆件跨度按两条轨道中心确定'),
           ('中跨',str(c['n1'])+' 节','各节尺寸  '+' / '.join(num(n) for n in p['rail_bays_mm'])+' mm'),
           ('斜臂',f"{c['n2']} 节，沿轴向每侧 {c['arm_mm']:+g} mm",'每侧相对五节原型共调整 '+num(p['arm_extension_each_mm'])+' mm'),
           ('弦杆','×'.join(num(v)for v in d['chord_mm'])+' mm','腹杆壁厚 '+num(d['web_mm'])+' mm，立柱壁厚 '+num(d['col70_mm'])+' mm'),
           ('梯段',str(p['stair_intervals'])+' 个间距','节距 '+num(p['stair_pitch_mm'],4)+' mm，踏步投影 '+num(p['stair_run_mm'])+' × '+num(p['stair_rise_mm'])+' mm'),
           ('端塔',num(p['tower_inner_s_mm'])+' mm','内侧距中线，平台标高 '+num(p['platform_y_reference_mm'])+' mm'),
           ('二维包络',num(c['width_mm'])+' × '+num(c['height_mm'])+' mm','宽 × 高。实际外形以保存后重开数据为准'),
           ('计算条件',d['material']+'，'+num(k['rated_load_kn'])+' kN','悬臂计算长度 '+num(p['apdl_cantilever_mm'])+' mm')]
    return specs

def data_table(path,head,rows):
    with path.open('x',encoding='utf-8-sig',newline='')as h:
        writer=csv.writer(h);writer.writerow(head);writer.writerows(rows)

def write_pack(initial,outcome,folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=False)
    req=initial['request']; b=req['bridge'];opts=req['options'];g=initial['geometry']
    orig=initial['selected'];c=(outcome or {}).get('final_selection',orig)
    ensure(design_hash(c['design'])==c['design_sha256'],'结构参数与摘要不符')
    if outcome:
        ensure(initial['request_sha256']==outcome['request_sha256'] and orig['design_sha256']==outcome['selection_sha256'],'计算与断面不匹配')
    def store(name,obj):
        (folder/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    store('需求.json',req);store('选型.json',initial)
    (folder/'冻结设计.json').write_bytes(__import__('design_contract').design_bytes(c['design']))
    if c.get('installation_mm') and g['datum_mm']!=c['installation_mm']:
        from bridge_outline import section_geometry
        g=section_geometry(c['design']['bridge'],req.get('outline'))
    svg=section_svg(g,c)
    (folder/'桥车断面.svg').write_text(svg,encoding='utf8')
    (folder/'桥车断面.dxf').write_text(dxf_text(g,c),encoding='ascii')
    dim_rows=plan_rows(c)
    data_table(folder/'主要尺寸.csv',['项目','设计值','说明'],dim_rows)
    pts=[]
    for k,side in g['sides'].items():
        for i,(x,y) in enumerate(side['poly'][:-2]):
            pts.append([SIDE_NAME[k],i,round(x,6),round(y-g['datum_mm'],6),ZONES[side['zones'][i-1]] if i else '起点',side['deck']-g['datum_mm']])
    if 'contours' in g:
        from profile_exchange import HEADER,csv_rows
        data_table(folder/'断面测点.csv',HEADER,csv_rows(g))
    else:
        data_table(folder/'断面测点.csv',['侧别','点号','向外距离_mm','相对梁底高度_mm','到达该点的段名','桥缘相对梁底高度_mm'],pts)
    mode={'box':'普通箱梁','nose':'流线型箱梁','polyline':'左右独立折线',
          'double_box':'双箱梁','streamlined':'实测流线型箱梁','t_girder':'T 梁'}[g['kind']]
    title=b['name']+' · 桥梁检查车断面设计'
    chunks=['<header><button onclick="window.print()">打印 / PDF</button><small>单层固定式检查车　/　研究设计记录</small><h1>'+esc(title)+'</h1>',
       f'<p>{mode}　 ·　桥宽 {num(b["deck_total_width_mm"])} mm　 ·　{"固定轨距" if b["rail_mode"]=="fixed" else "自由布轨"}　 ·　额定总载荷 {num(b["rated_load_kn"])} kN</p></header>']
    chunks.append(tiles([('中跨 / 每侧斜臂',f'{c["n1"]} / {c["n2"]} 节'),('每侧臂长微调',f'{c["arm_mm"]:+g} mm'),('二维最小净距',num(c['clearance_mm'])+' mm'),('最远检修距离',num(c['worst_reach_mm'])+' mm')]))
    chunks.append('<p>设计目标为'+OBJECTIVES[opts['objective']]+'。首轮比较 '+str(initial['tried'])+' 种几何组合，其中 '+str(initial['feasible'])+' 种满足给定约束，整节方案 '+str(initial['integer_feasible'])+' 种。</p>')
    chunks.append('<p class="note">'+esc((outcome or {}).get('message','本记录只完成二维候选选型，未执行 ANSYS 或三维建模。'))+' 研究结果尚不能作为制造或载人作业依据。</p>')
    chunks.append('<figure>'+svg+'<figcaption>灰蓝为桥梁，绿色为车体包络，橙色点为净距测点，紫色虚线为最远检修点到作业面，黄色虚线为登临参考连线。总图坐标原点为轨距中线与中央走道顶面交点。腹杆为示意。</figcaption></figure>')
    chunks.append('<nav>'+''.join(link(a,a)for a in ('需求.json','主要尺寸.csv','断面测点.csv','桥车断面.svg','桥车断面.dxf','选型.json','冻结设计.json'))+'</nav>')
    chunks.append('<section><h2>01　两侧断面与控制条件</h2><p>检修目标为'+'、'.join(ZONES[v] for v in b['inspection_targets'])+
        f'。最小净距 {num(b["min_clearance_mm"])} mm，另设余量 {num(opts["min_reserve_mm"])} mm，检修距离上限 {num(b["max_reach_mm"])} mm。</p>')
    side_rows=[]
    for k,v in c['sides'].items():
        zone=(v['worst_zone']or'').rsplit('_',1)[0]
        side_rows.append([SIDE_NAME[k],num(v['clearance_mm']),num(v['worst_reach_mm']),ZONES.get(zone,'无'),num(v['tower_edge_mm']),num(v['platform_deck_mm']),num(v['radial_margin_mm'])])
    chunks+=[table(['侧别','净距','最远距离','控制部位','端塔距桥缘','平台高差','登临半径余量'],side_rows),
             '<p class="muted">表中长度单位为 mm。登临使用'+('给定落点，未指定侧用桥缘点' if opts.get('landing_mm') else '桥缘点作假设')+'。余量小于零表示参考半径不足。余量为正仍需验算踏板展开角、障碍、支承和锁定。检修距离是二维最近作业面距离。</p></section>']
    chunks.append('<section><h2>02　结构参数</h2>'+table(['项目','设计值','说明'],dim_rows)+'</section>')
    if initial['zero_adjustment']:
        r=[]
        for x in initial['zero_adjustment']:
            reason='、'.join(dict.fromkeys(e['label']for e in x['errors'])) or ('半径不足' if x['radial_margin_mm']<0 else '二维可选')
            r.append([x['n2'],x['spec'],num(x['clearance_mm']),num(x['worst_reach_mm']),num(x['radial_margin_mm']),reason])
        chunks.append('<section><h2>03　初选同截面整节对照</h2>'+table(['斜臂节数','规格','净距 / mm','最远距离 / mm','半径余量 / mm','判别'],r)+'</section>')

# Physical checks refer to the final candidate, while the comparison above is for round one.
    if outcome:
        store('复核记录.json',outcome)
        fe=[]
        for i,t in enumerate(outcome['trials'],1):
            if 'fe_path' not in t:
                fe.append([i,t['spec'],'—','—','—','—','—',t.get('reason','无求解记录')]);continue
            from variant_native import RUNS,valid_tag
            case=RUNS/valid_tag(t['tag'])
            ensure(Path(t['fe_path']).resolve()==(case/'apdl_audit.json').resolve(),'分析路径不符')
            audit=json.loads((case/'apdl_audit.json').read_bytes())
            ensure(audit['design_sha256']==t['sha256'] and audit.get('ok') and audit.get('ansys_errors')==0,'求解结果与设计不一致')
            for k,meta in audit['runs'].items():
                for ext in ['mac','out']:
                    f=case/k/('bi_'+k+'.'+ext)
                    ensure(hashlib.sha256(f.read_bytes()).hexdigest()==meta['macro_sha256' if ext=='mac' else 'out_sha256'],'求解文件已有变化')
            v=t['key_responses']
            stiffness=audit['audit'].get('static_stiffness',{})
            verdict={'MECHANICS_PASSED':'计算通过','PREFERENCE_REJECTED':'挠度余量不足','NATIVE_GEOMETRY_REJECTED':'装配尺寸待改'}.get(t['status'],'超限')
            fe.append([i,t['spec'],num(v['lc2_uytip_mm'],3),num(stiffness.get('cant_mm'),3),
                       num(stiffness.get('cant_limit_mm'),3),
                       num(v['lc2_smain_mpa']),num(v['f_mode1_hz'],3),num(v['mass_tot_kg']),verdict])
            store('第'+str(i)+'轮计算.json',audit)
            shutil.copyfile(case/'calibrated/metrics.csv',folder/('第'+str(i)+'轮响应.csv'))
            shutil.copyfile(case/'calibrated/bi_calibrated.mac',folder/('第'+str(i)+'轮.mac'))
        chunks+=['<section><h2>04　ANSYS 实算</h2>',table(['轮次','截面','LC2 组合 mm','LC5 悬臂 mm','LC5 限值 mm','LC2 主结构应力 MPa','一阶频率 Hz','计算质量 kg','判据'],fe),
        '<p class="muted">表中采用修正腹杆截面。悬臂静刚度和余量取 LC5 纯额定活载，LC2 为偏载含风响应。旧记录缺少固定测点时以横线标记。各轮原始程序、响应与判别见同目录。质量为悬挂结构计算口径，未含外门架及部分附件。名义与修正截面分别实算，选型判据采用后者。</p></section>']
        if opts.get('deflection_reserve_pct'):
            chunks.append('<p>本次附加挠度余量要求为 '+num(opts['deflection_reserve_pct'])+'%。表中限值为原计算限值。</p>')
        if 'walkway_range_mm' in opts:
            chunks.append('<p>给定安装高度区间为 '+' 至 '.join(num(x) for x in opts['walkway_range_mm'])+' mm，当前选择 '+num(c['design']['bridge']['walkway_to_soffit_mm'])+' mm。须另核对桥上轨道与吊挂标高。</p>')
        if outcome.get('readback'):
            from variant_native import bound_model, EXPORT, MODELS
            from design_contract import joint_acceptance
            t=outcome['trials'][-1]
            tag=t['tag'];directory=RUNS/tag
            receipt=json.loads((directory/'native_joined.json').read_bytes())
            model=bound_model(tag,receipt)
            assembly=model/'总装配/总装配体.SLDASM'
            ensure(assembly.resolve()==Path(outcome['assembly']).resolve() and assembly.is_file(),'装配体不在核实位置')
            joint=joint_acceptance(c['design'],receipt,audit)
            ensure(json.loads(json.dumps(joint))==outcome['joint'],'当前几何证据与原始记录不同，请重新复核')
            m=receipt['brep_metrology'];projection=outcome['projection']
            store('联合复核.json',joint)
            store('重开实测.json',m)
            data_table(folder/'斜臂尺寸实测.csv',['零件','驱动尺寸','重开读数_mm'],[[x['part'],x['dimension'],x['measured_mm']]for x in m['arm_dimensions']])
            pairs=receipt['interference_top']['all_pairs_vol']
            data_table(folder/'待审干涉.csv',['零件一','零件二','交叠体积_mm3'],[[*p['pair'],p['vol_mm3']] for p in pairs])
            msg='已匹配' if joint['cad_cae_correspondence_verified'] else '待复核'
            issues=joint['cad']['issues']+joint['native_datum_review']['issues']
            chunks+=['<section><h2>05　原生模型重开结果</h2>',table(['项目','实测或复核值'],[
                ['保存并重开后的外形',num(m['overall_width_mm'])+' × '+num(m['overall_height_mm'])+' mm'],
                ['轨距',num(m['portal_gauge_mm'],3)+' mm'],
                ['端塔平台标高',' / '.join(num(v['platform_y_mm'],3) for v in m['towers'])+' mm'],
                ['原生实例与实体',f"{m['all_instances']} 个实例，{m['body_count']} 个有效实体"],
                ['静态投影最小净距','下界 '+num(projection['lower_mm'],4)+' mm，上界 '+num(projection['upper_mm'],4)+' mm'],
                ['需求额外净距 / 外形宽度','满足' if outcome['reserve_met'] and outcome['width_met'] else '有未满足项'],
                ['CAD 与计算模型的受检参数',msg+('。'+', '.join(issues) if issues else '')],
                ['内部干涉记录',str(joint['cad']['interference_count'])+' 条，需逐对复核']]),
                '<p>'+link('待审干涉.csv','逐对干涉清单')+'　'+link('斜臂尺寸实测.csv','九个驱动尺寸')+'　'+link('联合复核.json','联合复核数据')+'</p>',
                '<p>SolidWorks 总装配体保留在原生生成目录，请保留整套引用。<br><code>'+esc(str(assembly))+'</code></p></section>']
            (folder/'装配体路径.txt').write_text(str(assembly)+'\n',encoding='utf-8-sig')
            bmp=(EXPORT if model.parent==MODELS else model.parent)/(tag+'_iso.bmp')
            if bmp.exists():
                shutil.copyfile(bmp,folder/'原生装配.bmp')
                chunks.append('<figure><img src="原生装配.bmp" alt="SolidWorks 生成装配"><figcaption>原生装配视图。该模型内部干涉待复核。</figcaption></figure>')
    chunks+=['<footer><small>结果标识</small><br><code>需求 '+initial['request_sha256']+'<br>设计 '+c['design_sha256']+'</code>',
             '<p class="muted">本设计包用于研究比较。断面净距针对沿桥纵向不变的静态投影，未覆盖行走、驻车、翻板摆动、变截面通过性及现场误差。计算只覆盖现有悬挂结构模型及其给定工况。CAD 配合、局部接触、材料、连接、疲劳与载人安全需单独审查。</p></footer>']
    (folder/'设计记录.html').write_text(html(title,''.join(chunks)),encoding='utf8')
    checksums={f.name:hashlib.sha256(f.read_bytes()).hexdigest()for f in folder.iterdir() if f.is_file()}
    store('文件摘要.json',checksums)
    return {'folder':str(folder),'report':str(folder/'设计记录.html'),'count':len(checksums)}

def dossier(initial,run_id=None):
    from variant_native import RUNS,valid_tag,load,fresh_tag
    outcome=None
    if run_id is not None:outcome=load(RUNS/valid_tag(run_id)/'result.json')
    return write_pack(initial,outcome,Path.home()/'Documents/桥梁检查车设计'/fresh_tag())
