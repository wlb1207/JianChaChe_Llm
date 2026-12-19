"""Local cross-section geometry. Input elevations are relative to a declared soffit datum.
Side abscissae increase outwards from the midpoint of the two rails.
Closed rings and obstacles use signed X, positive on the right.
"""
from dataclasses import asdict
import math
from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon

SIDES=('left','right')
ZONES={'soffit':'梁底','web':'腹板','wing_soffit':'翼缘底','skip':'仅避让'}
SIDE_NAME={'left':'左侧','right':'右侧'}
LABELS={v:k for k,v in ZONES.items()}

def ensure(ok,msg):
    if not ok:raise ValueError(msg)

def scalar(x, label='坐标', *, positive=False):
    ensure(type(x) in (float,int) and abs(x)<=1e6 and math.isfinite(x) and (not positive or x>0),
           label+'必须为'+('正' if positive else '')+'有限数值，请检查单位')
    return float(x)

def outline_data(outline,bridge):
    """Validate and canonicalize. Each labelled point names the segment ending there."""
    if outline is None or outline=={}:return {}
    ensure(isinstance(outline,dict),'轮廓数据应为对象')
    from profile_solids import canonical, obstacles, side_targets
    if 'contours' in outline or 'kind' in outline:
        return canonical(outline,bridge)
    ensure(not set(outline)-{'left','right','deck_edges_mm','obstacles','targets_by_side'},'包含未知轮廓字段')
    result={}
    h=scalar(bridge.get('girder_height_mm'),'梁高',positive=True)
    if 'left' in outline or 'right' in outline or 'deck_edges_mm' in outline:
        ensure(all(side in outline for side in SIDES),'自定义断面须同时提供左右轮廓')
        edges=outline.get('deck_edges_mm',[h,h])
        ensure(isinstance(edges,(list,tuple)) and len(edges)==2,'须给出左右桥缘顶标高')
        edges=[scalar(t,'桥缘顶标高',positive=True) for t in edges]
        result['deck_edges_mm']=edges
        for j,side in enumerate(SIDES):
            chain=outline[side]
            label=SIDE_NAME[side]
            ensure(isinstance(chain,(list,tuple)) and 2<=len(chain)<=64,label+'须提供 2 到 64 个轮廓点')
            ensure(all(isinstance(p,(list,tuple)) and len(p)==(2 if i==0 else 3) for i,p in enumerate(chain)),
                   label+'起点为 [0,0]，其余点按 [向外距离,相对梁底高度,段名] 提供')
            clean=[]
            for i,row in enumerate(chain):
                x,y=map(scalar,row[:2])
                if not i:
                    ensure((x,y)==(0.,0.),label+'起点应为轨道中心线中点上方的梁底原点 [0,0]')
                    clean.append([0.,0.])
                    continue
                name=LABELS.get(str(row[2]),str(row[2]))
                ensure(name in ZONES,label+'轮廓段应标为梁底、腹板、翼缘底或仅避让')
                ensure(x>=clean[-1][0] and math.dist((x,y),clean[-1][:2])>1.e-4,label+'横坐标须向外递增，可含竖直段，不能有重复点或回折')
                if i==1:ensure(x>0 and y==0 and name=='soffit',label+'第一段须为水平梁底，起点为 [0,0]')
                if i>=2 and x==clean[-1][0]==clean[-2][0]:
                    ensure((y-clean[-1][1])*(clean[-1][1]-clean[-2][1])>0,label+'竖直段不能回折')
                clean.append([x,y,name])
            end=clean[-1][0]
            ensure(clean[-2][0]<end,label+'最外端的竖直封边由程序生成，请删掉重复桥缘点')
            for i,row in enumerate(clean):
                top=h+(edges[j]-h)*row[0]/end
                ensure(row[1]<top or i==len(clean)-1 and row[1]==top,label+'底轮廓须低于桥面，最外端可为尖点')
            result[side]=clean
        for field,derived in (('bottom_width_mm',sum(result[k][1][0] for k in SIDES)),
                              ('deck_total_width_mm',sum(result[k][-1][0] for k in SIDES))):
            ensure(bridge.get(field) is None or abs(scalar(bridge[field])-derived)<1.e-6,
                   '断面宽度与左右坐标不一致，请核对'+field)
    obs=obstacles(outline.get('obstacles',[]),{'bridge'})
    if obs:result['obstacles']=obs
    if 'targets_by_side' in outline:
        result['targets_by_side']=side_targets(outline['targets_by_side'],bridge)
    return result

def custom_bridge(raw,outline):
    """Use the supplied polyline as the only source of widths and segment geometry."""
    if 'contours' in outline:
        from profile_solids import dimensions
        ensure(all(raw.get(k) is None for k in ('bottom_width_mm','web_top_width_mm',
               'nose_tip_height_mm','wing_root_thick_mm','wing_tip_thick_mm')),
               '独立闭合轮廓不能套用单箱尺寸')
        ensure(not raw.get('is_streamlined_box') or outline['kind']=='streamlined','风嘴标记与轮廓类型冲突')
        # The old flag requests a symmetric parametric nose. Full profiles are explicit.
        return dict(raw,**dimensions(outline),is_streamlined_box=False,wing_root_thick_mm=None,
                    wing_tip_thick_mm=None)
    ensure(not raw.get('is_streamlined_box') and all(raw.get(k) is None for k in
        ('web_top_width_mm','nose_tip_height_mm','wing_root_thick_mm','wing_tip_thick_mm')),
        '自定义轮廓直接使用实测点，请清除箱梁或风嘴的附加尺寸')
    for key,index in [('bottom_width_mm',1),('deck_total_width_mm',-1)]:
        if raw.get(key) is not None:
            ensure(abs(scalar(raw[key])-sum(outline[k][index][0] for k in SIDES))<1e-6,
                   '填写的宽度与断面坐标不符，请以实测点为准核对宽度')
    return dict(raw,bottom_width_mm=sum(outline[k][1][0]for k in SIDES),
                deck_total_width_mm=sum(outline[k][-1][0] for k in SIDES),is_streamlined_box=False,
                web_top_width_mm=None,nose_tip_height_mm=None,wing_root_thick_mm=None,wing_tip_thick_mm=None)

def section_geometry(bridge,outline=None):
    b=bridge if isinstance(bridge,dict) else asdict(bridge)
    o=outline_data(outline,b)
    h=scalar(b['walkway_to_soffit_mm'],'梁底至走道高度',positive=True)
    from profile_solids import geometry,place_obstacles
    if 'contours' in o:
        return geometry(b,o,h)
    center=h+b['girder_height_mm']
    result={'sides':{},'obstacles':[],'cells':[],'datum_mm':h,'kind':'polyline' if 'left' in o else 'nose' if b['is_streamlined_box'] else 'box'}
    for j,side in enumerate(SIDES):
        sign=2*j-1
        if 'left' in o:
            chain=o[side]
            pts=[(row[0],row[1]+h) for row in chain]
            zones=[row[2] for row in chain[1:]]
            deck=h+o['deck_edges_mm'][j]
        else:
            half,_=build_bridge_half_polygon(BridgeCrossSectionInput(**b))
            pts=half[:-2]
            zones=['soffit','web']+([] if b['is_streamlined_box'] else ['wing_soffit'])
            deck=center
        end=pts[-1][0]
        def top(s):return center+(deck-center)*s/end
        target={}
        for i,(p,q) in enumerate(zip(pts,pts[1:])):
            if p!=q:
                zone=zones[i]
                requested=o.get('targets_by_side',{}).get(side,b.get('inspection_targets') or [])
                if zone in requested or (zone=='web' and b['is_streamlined_box'] and 'wing_soffit' in requested):
                    target[zone+'_'+str(i+1)]=[p,q]
                if p[0]!=q[0]:
                    lo,hi=sorted(((sign*p[0],p[1]),(sign*q[0],q[1])))
                    cell=[lo,hi]
                    for x,y in (hi,lo):
                        if top(abs(x))>y+1.e-8:cell.append((x,top(abs(x))))
                    ensure(len(cell)>=3,'断面轮廓存在零厚度区段')
                    result['cells'].append(cell)
        if 'targets_by_side' in o:
            seen={k.rsplit('_',1)[0] for k in target}
            if b['is_streamlined_box'] and 'web' in seen:seen.add('wing_soffit')
            ensure(not set(o['targets_by_side'][side])-seen, SIDE_NAME[side]+'缺少指定检修段')
        poly=pts+[(end,deck),(0.,center)]
        result['sides'][side]=dict(sign=sign,poly=poly,targets=target,zones=zones,end=end,deck=deck,bottom=pts[1][0])
    seen={k.rsplit('_',1)[0] for side in result['sides'].values() for k in side['targets']}
    if b['is_streamlined_box'] and 'web' in seen:seen.add('wing_soffit')
    absent=set(b['inspection_targets'])-seen
    ensure(not absent,'这些检修目标在给定轮廓中不存在，请核对'+ '、'.join(ZONES.get(k,k) for k in sorted(absent)))
    place_obstacles(result,o.get('obstacles',[]),h)
    return result

def projection_source(bridge,outline=None):
    if not outline:return build_bridge_half_polygon(BridgeCrossSectionInput(**bridge))[0]
    return {'cells':section_geometry(bridge,outline)['cells'],'axis':'hanger_midpoint_P35_top_mm'}
