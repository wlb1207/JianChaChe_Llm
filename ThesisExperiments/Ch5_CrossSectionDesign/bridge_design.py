"""Mixed integer / length search with explicit two-sided constraints. Units: mm, kN.
A passing search is a preliminary geometry proposal. Only the native runner can
supply a live mechanics result and an independent reopened CAD measurement.
"""
from dataclasses import asdict
from pathlib import Path
from collections import Counter
import json, math, hashlib, itertools, functools
from bridge_outline import ensure,scalar,section_geometry,outline_data,custom_bridge,SIDES,SIDE_NAME,ZONES
from adaptive_layout import strict_bridge,component_schedule
from envelope_solver import BridgeCrossSectionInput, _dist_pt_to_seg, _point_in_poly
from envelope_solver_v2 import build_car_half_geometry_v2,DEFAULT_TOWER_EDGE_MAX_GAP_MM
from continuous_envelope import _crossing,check_inspection_reach,boarding_review,HINGE_DS_MM,HINGE_DY_MM,RADIUS_UPPER_MM
from fixed_span import fixed_delta
from design_contract import normalize_design,design_hash
from section_body_audit import bridge_cells

# Section sizes from the local catalog. No benchmark responses, surrogate scores or test labels.
import design_status as level
import design_space_contract as space
from llm_closed_loop_engine import load_leak_free_catalog
from section_library import library, section_screen
from portal_interface import offset_for

SPECS = {s["spec_id"]: tuple(s[k] for k in space.DIM_KEYS) for s in load_leak_free_catalog()}
SPECS.update(library())
OBJECTIVES={'compact':'少节段、少改动','reserve':'净距余量优先','access':'检修覆盖优先','landing':'登临余量优先'}
RULES={'gap':'净距不足','reach':'超出检修距离','tower':'端塔偏离桥缘','height':'桥面超出端塔高度范围',
       'rail':'轨道与梁底不匹配','landing':'登临点超出参考半径','height_diff':'平台高差超限',
       'obstacle':'障碍物净距不足','width':'整车宽度超限','platform':'平台与登临点相互位置不符'}
OPTIONS={'objective','spec','step_mm','max_arm_mm','arm_mm','min_reserve_mm','max_width_mm',
         'landing_mm','require_corner','max_platform_delta_mm','allow_arm','rail_margin_mm','n1','n2','walkway_range_mm','deflection_reserve_pct',
         'n1_range','n2_range','arm_delta_mm','chord_mm','web_mm','col70_mm','material_profile',
         'topology_tag','search_budget','rail_mounting_x_mm','spec_ids','custom_outer_flat_mm','walkway_range','link_portal7','require_section_screen'}
def digest(v):
    return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()

def norm_request(req):
    from profile_confirmation import confirmed_request
    req=confirmed_request(req)
    ensure(isinstance(req,dict) and isinstance(req.get('bridge'),dict),'请提供桥梁断面和设计要求')
    ensure(not set(req)-{'bridge','outline','options','confirmation'},'存在未识别的要求，请检查输入字段')
    raw=req['bridge'].copy()
    ensure('is_streamlined_box' in raw or (isinstance(req.get('outline'),dict) and
           {'left','contours'}.intersection(req['outline'])),'请明确箱梁、风嘴或自定义断面类型')
    shape=outline_data(req.get('outline'),raw)
    custom='left' in shape or 'contours' in shape
    if custom:
        raw=custom_bridge(raw,shape)
        ensure(not set(raw)-set(BridgeCrossSectionInput.__dataclass_fields__),'自定义断面输入包含未知字段')
        raw.setdefault('name','实测断面')
        b=BridgeCrossSectionInput(**raw)
    else:
        b,issues=strict_bridge(raw)
        ensure(not issues,'、'.join(t for _,t in issues))
    ensure(isinstance(b.name,str) and 0<len(b.name.strip())<=90,'请提供有效的方案名称')
    ensure(isinstance(b.inspection_targets,list) and b.inspection_targets and all(isinstance(x,str) and x in ('soffit','web','wing_soffit')for x in b.inspection_targets),'请选择梁底、腹板或翼缘底作为检修目标')
    b.inspection_targets=sorted(set(b.inspection_targets))
    for key,label in (('bottom_width_mm','梁底宽'),('deck_total_width_mm','桥面宽'),('girder_height_mm','梁高'),('walkway_to_soffit_mm','梁底至走道高度'),('rated_load_kn','额定载荷'),('min_clearance_mm','最小净距'),('max_reach_mm','最大检修距离')):
        if key!='bottom_width_mm' or 'contours' not in shape:
            scalar(getattr(b,key),label,positive=True)
    ensure(b.rail_mode in ('fixed','free'),'请选择固定轨距或自由布轨')
    if b.rail_mode=='fixed':scalar(b.rail_gauge_mm,'固定轨距',positive=True)
    else:ensure(b.rail_gauge_mm is None,'自由布轨不能同时指定固定轨距')
    if not custom:
        if b.is_streamlined_box:
            ensure(0<scalar(b.nose_tip_height_mm,'风嘴高度')<=b.girder_height_mm and b.bottom_width_mm<b.deck_total_width_mm,'请检查风嘴高度及外伸宽度')
        else:
            ensure(b.bottom_width_mm<=scalar(b.web_top_width_mm,'腹板顶宽')<=b.deck_total_width_mm,'请核对梁底、腹板顶和桥面宽度顺序')
            ensure(all(scalar(v,'翼缘厚度',positive=True)<b.girder_height_mm for v in (b.wing_root_thick_mm,b.wing_tip_thick_mm)),'翼缘厚度必须小于梁高')
            ensure(b.web_top_width_mm!=b.deck_total_width_mm or b.wing_root_thick_mm==b.wing_tip_thick_mm,'无悬挑段时根、端板厚须一致')
    raw_options=req.get('options',{})
    ensure(isinstance(raw_options,dict) and not set(raw_options)-OPTIONS,'存在未识别的选型条件')
    defaults = space.SEARCH
    opts=dict(objective='compact',spec='auto',step_mm=defaults['default_step_mm'],
              max_arm_mm=defaults['default_arm_radius_mm'],min_reserve_mm=0.,allow_arm=True,
              require_corner=False,rail_margin_mm=defaults['rail_margin_mm'])
    opts.update(raw_options)
    if 'walkway_range' in opts:
        ensure('walkway_range_mm' not in opts,'走道高度范围重复')
        opts['walkway_range_mm'] = opts.pop('walkway_range')
    if 'custom_outer_flat_mm' in opts:
        opts['topology_tag'] = space.flat_topology(opts['custom_outer_flat_mm'], opts.get('topology_tag'))
    if 'arm_delta_mm' in opts:
        ensure(opts.get('arm_mm',opts['arm_delta_mm'])==opts['arm_delta_mm'],'斜臂增量不一致')
        opts['arm_mm']=opts.pop('arm_delta_mm')
    for flag in ('link_portal7','require_section_screen'):
        ensure(flag not in opts or type(opts[flag]) is bool,'联动和截面筛查选项应为布尔值')
    if 'chord_mm' in opts:
        ensure(opts['spec'] in ('auto','CUSTOM'),'自定义截面与指定型号冲突')
        ensure(isinstance(opts['chord_mm'],(list,tuple)) and len(opts['chord_mm'])==3,'主弦截面需给出 B、H、t')
        dims=space.validate_section((*opts['chord_mm'],opts.get('web_mm',5.),opts.get('col70_mm',5.)))
        opts.update(spec='CUSTOM',chord_mm=list(dims[:3]),web_mm=dims[3],col70_mm=dims[4])
    else:
        ensure(opts['spec'] in ('auto',*SPECS) and not {'web_mm','col70_mm'} & opts.keys(),'请核对截面型号和尺寸')
    if 'spec_ids' in opts:
        ids=opts['spec_ids']
        ensure(isinstance(ids,(list,tuple)) and ids and all(isinstance(k,str) and k in SPECS for k in ids)
               and len(set(ids))==len(ids) and (opts['spec']=='auto' or opts['spec'] in ids),
               '截面搜索目录应包含不重复的标准型号')
        opts['spec_ids']=list(ids)
    if 'material_profile' in opts:
        from section_materials import normalize_profile
        opts['material_profile']=normalize_profile(opts['material_profile'])
    ensure(opts['objective'] in OBJECTIVES,'不支持的选型目标')
    ensure(type(opts['allow_arm']) is bool and type(opts['require_corner']) is bool,'请明确微调与登临筛选选项')
    ensure(scalar(opts['step_mm'])>0,'搜索步长须为正数')
    for k in ('max_arm_mm','min_reserve_mm','rail_margin_mm','max_platform_delta_mm','max_width_mm'):
        if k in opts:ensure(scalar(opts[k])>=0,'余量或边界不能为负')
    if b.rail_mode=='free':
        ensure(opts['rail_margin_mm']>=defaults['rail_margin_mm'],'自由轨退距不可小于默认下限')
    if 'rail_mounting_x_mm' in opts:
        pins=opts['rail_mounting_x_mm']
        ensure(b.rail_mode=='free' and isinstance(pins,(list,tuple)) and len(pins)==2,
               '自由布轨安装位置须给出相对吊点中线的左右坐标')
        left,right=map(scalar,pins)
        ensure(left<0<right and abs(left+right)<1e-6,'请按吊点中线复核安装位置')
        opts['rail_mounting_x_mm']=[left,right]
    if 'arm_mm' in opts:
        arm=abs(scalar(opts['arm_mm']))
        if 'max_arm_mm' not in raw_options:opts['max_arm_mm']=max(arm,opts['max_arm_mm'])
        ensure(arm<=opts['max_arm_mm'] and (opts['allow_arm'] or not arm),'给定臂长增量超出本次搜索范围')
    space.window(opts)
    space.validate_search(1,1,opts.get('arm_mm',0.),opts.get('topology_tag',space.DEFAULT_TAG))
    ensure(space.positive_count(opts.get('search_budget',defaults['default_budget'])),'搜索预算须为正整数')
    if 'walkway_range_mm' in opts:
        r=opts['walkway_range_mm']
        ensure(isinstance(r,(list,tuple)) and len(r)==2,'安装高度范围应给出两个端点')
        lo,hi=map(scalar,r)
        ensure(1800<=lo<=b.walkway_to_soffit_mm<=hi<=2200,'安装高度范围应在 1800～2200 mm 内且包含给定值')
        opts['walkway_range_mm']=[lo,hi]
    if 'deflection_reserve_pct' in opts:
        ensure(0<=scalar(opts['deflection_reserve_pct'])<100,'挠度余量百分比应在 0 至 100 之间')
    if 'landing_mm' in opts:
        land=opts['landing_mm']
        ensure(isinstance(land,dict) and land and not set(land)-set(SIDES),'请说明登临点在哪一侧')
        for k,p in land.items():
            ensure(isinstance(p,(list,tuple)) and len(p)==2 and scalar(p[0])>0,'登临点为 [向外距离,相对梁底高程]')
            scalar(p[1])
    result=dict(bridge=asdict(b),options=opts)
    if shape:result['outline']=shape
    if 'confirmation' in req:result['confirmation']=req['confirmation']
    return result

def poly_gap(a,b):
    """Closed polygon to closed polygon distance. Return zero on contact or containment."""
    if _point_in_poly(*a[0],b):return (0.,a[0],a[0])
    if _point_in_poly(*b[0],a):return (0.,b[0],b[0])
    best=(float('inf'),None,None)
    for p,q in zip(a,a[1:]+a[:1]):
        for u,v in zip(b,b[1:]+b[:1]):
            hit=_crossing(p,q,u,v)
            if hit is not None:return (0.,hit,hit)
            d,pt=_dist_pt_to_seg(*p,*u,*v)
            if d<best[0]:best=d,p,pt
            d,pt=_dist_pt_to_seg(*u,*p,*q)
            if d<best[0]:best=d,pt,u
    return best

def polygons(car):
    vehicle=car['outer_steel_polyline']+list(reversed(car['inner_steel_polyline'][:-1]))
    p=car['portal_half_rect_mm']
    rail=[(p['s_min'],p['y_base']),(p['s_max'],p['y_base']),(p['s_max'],p['y_lug_top']),(p['s_min'],p['y_lug_top'])]
    return vehicle,rail

def score_geometry(req,geom,car):
    opts=req['options'];b=req['bridge']
    target=b['min_clearance_mm']+opts['min_reserve_mm']
    errors=[]; sides={}
    def fail(side,rule,amount):
        if amount>1.e-7:errors.append({'side':side,'code':rule,'excess_mm':amount,'label':SIDE_NAME.get(side,'')+RULES[rule]})
    tower=car['inner_steel_polyline'][-1][0]
    bottom_y=car['inner_steel_polyline'][-2][1]
    top_y=car['inner_steel_polyline'][-1][1]
    platform=car['standing_segments'][2][0][1]
    if 'max_width_mm' in opts:fail('','width',car['true_width_mm']-opts['max_width_mm'])
    vehicle,portal=polygons(car)
    full='contours' in geom
    same=(not full and geom['sides']['left']['poly']==geom['sides']['right']['poly']
          and geom['sides']['left']['targets']==geom['sides']['right']['targets'])
    shared=None
    for name,side in geom['sides'].items():
        edge,deck=side['end'],side['deck']
        extra={}
        margin_mm=opts['rail_margin_mm'] if b['rail_mode']=='free' else 0.
        if full:
            from profile_solids import collision,seat_check
            seat=seat_check(side,car,margin_mm,geom)
            extra['rail_support']=seat
            fail(name,'rail',-seat['signed_margin_mm'])
            if seat['vertical_span_mm']<=0 or seat['blocked_by']:
                errors.append(dict(side=name,code='HANGER_PATH_BLOCKED',
                                   excess_mm=max(0.,-seat['vertical_span_mm']),support=seat,
                                   label=SIDE_NAME[name]+'挂轨竖向路径受阻'))
        else:
            fail(name,'rail',car['rail_s_mm']-side['bottom']+margin_mm)
        if 'rail_mounting_x_mm' in opts:
            pin=opts['rail_mounting_x_mm'][int(name=='right')]
            fail(name,'rail',abs(car['rail_s_mm']-abs(pin)))
        if not same or shared is None:
            if full:
                clear,label,source=collision(side,(vehicle,portal),geom)
                extra.update(source)
            else:
                clear=min(poly_gap(v,side['poly'])for v in (vehicle,portal))
            zones=side['targets']
            access=check_inspection_reach(zones,list(zones),car['standing_segments']) if zones else (0.,None,None,{})
            shared=(clear,access)
        clear,access=shared
        if not full:
            label='gap'
            for i,shape in enumerate(geom['obstacles']):
                obs=[(side['sign']*x,y)for x,y in shape]
                closest=min(poly_gap(v,obs)for v in (vehicle,portal))
                if closest[0]<clear[0]:
                    clear=closest;label='obstacle'
                    extra.update(contour=i+1,contour_id=geom['obstacle_ids'][i])
        gap,pt_car,pt_bridge=clear
        fail(name,label,target-gap)
        if 'contour' in extra and target-gap>1.e-7:
            errors[-1].update(contour=extra['contour'],contour_id=extra['contour_id'],
                              signed_clearance_mm=gap,required_mm=target)
        reach,zone,witness,by_zone=access
        fail(name,'reach',reach-b['max_reach_mm'])
        fail(name,'tower',max(tower-edge-DEFAULT_TOWER_EDGE_MAX_GAP_MM,edge-tower))
        fail(name,'height',max(bottom_y-500.-deck,deck-top_y))
        supplied=opts.get('landing_mm',{}).get(name)
        tx,ty=(supplied[0],supplied[1]+geom['datum_mm']) if supplied else (edge,deck)
        signed=tower-tx+HINGE_DS_MM; rise=platform-ty+HINGE_DY_MM
        margin=RADIUS_UPPER_MM-math.hypot(signed,rise)
        if supplied or opts['require_corner']:
            fail(name,'landing',-margin)
            fail(name,'platform',-signed)
        if 'max_platform_delta_mm' in opts:fail(name,'height_diff',abs(platform-ty)-opts['max_platform_delta_mm'])
        dymax=math.sqrt(max(0.,RADIUS_UPPER_MM**2-signed**2))
        lower=None if abs(signed)>RADIUS_UPPER_MM else ty-HINGE_DY_MM-dymax
        upper=None if lower is None else ty-HINGE_DY_MM+dymax
        sides[name]=dict(**extra,clearance_mm=gap,critical=label,car_pt=pt_car,bridge_pt=pt_bridge,
             worst_reach_mm=reach,worst_zone=zone,worst_point=witness,zone_reach_mm=by_zone,
             tower_edge_mm=tower-edge,platform_deck_mm=platform-deck,
             radial_margin_mm=margin,landing_target_mm=[tx,ty],landing_source='input' if supplied else 'corner_proxy',
             reference_platform_range_mm=[lower,upper] if lower is not None else None)
    critical=min(sides,key=lambda k:sides[k]['clearance_mm'])
    far=max(sides,key=lambda k:sides[k]['worst_reach_mm'])
    return dict(clearance_mm=sides[critical]['clearance_mm'],critical_side=critical,
          worst_reach_mm=sides[far]['worst_reach_mm'],reach_side=far,
          radial_margin_mm=min(v['radial_margin_mm'] for v in sides.values()),
          platform_y_mm=platform,tower_s_mm=tower,sides=sides,errors=errors)

def rank(row,opts):
    vals=(row['n1']+2*row['n2'],abs(row['arm_mm']),row['spec'],-row['clearance_mm'],row['worst_reach_mm'])
    objective=opts['objective']
    metric={'compact':0.,'reserve':-row['clearance_mm'],'access':row['worst_reach_mm'],'landing':-row['radial_margin_mm']}[objective]
    corner=row['radial_margin_mm'] < -1.e-7
    rise=abs(row.get('installation_shift_mm',0.))
    if objective=='compact':return (corner,rise,*vals)
    return (round(metric,5),corner,rise,*vals)

def lengths(opts):
    if 'arm_mm' in opts:return [float(opts['arm_mm'])]
    if not opts['allow_arm']:return [0.]
    step=opts['step_mm']; limit=opts['max_arm_mm']
    return sorted({-limit,0.,limit}|{sign*i*step for i in range(1,int(limit/step)+1)for sign in (-1,1)},key=lambda x:(abs(x),-x))

def design_for(req,c):
    width,height,t,web,col=c.get('dims') or SPECS[c['spec']]
    opts=req['options']
    d=dict(schema=2,n1=c['n1'],n2=c['n2'],material='Q355B',chord_mm=[width,height,t],
        web_mm=web,col70_mm=col,arm_delta_mm=c['arm_mm'],bridge=dict(req['bridge'],walkway_to_soffit_mm=c.get('installation_mm',req['bridge']['walkway_to_soffit_mm'])))
    if 'material_profile' in opts:
        d.update(material_profile=opts['material_profile'],material=opts['material_profile']['truss'])
    if 'topology_tag' in opts:d['topology_tag']=opts['topology_tag']
    if c.get('portal7_offset_mm'):
        d['portal7_offset_mm']=c['portal7_offset_mm']
    if c.get('custom_outer_flat_mm'):
        d['custom_outer_flat_mm']=c['custom_outer_flat_mm']
    if req.get('outline'):d['outline']=req['outline']
    if 'confirmation' in req:d['confirmation']=req['confirmation']
    return normalize_design(d)

def car_for(c, *, chord_h_mm=None):
    h=(c.get('dims') or SPECS[c['spec']])[1] if chord_h_mm is None else chord_h_mm
    flat=c.get('custom_outer_flat_mm',0.)
    car=build_car_half_geometry_v2(c['n1'],c['n2'],h,c['inner_delta_mm'],c['arm_mm'],custom_outer_flat_mm=flat,portal7_offset_mm=c.get('portal7_offset_mm',0.))
    # P5 near surface, measured from the upper two extrema of the long
    # chord. Two independent pre-existing templates (Adapt13_F44_c at
    # 70 mm, Adapt13_B03_d at 80 mm), not the passing/failing test labels.
    # N1 odd: use the inward of the two archived attachment positions.
    x=3148.343213817-.08290811576*(h-70.) + (c['n1']-4)*525 + c['inner_delta_mm'] + flat
    if c['n1']!=4:x-=.174
    y=1362.04875164+2.*(h-70.)
    length=6000.+(c['n2']-5)*1220.+c['arm_mm']
    car['inner_steel_polyline'][2:4]=[(x,y),(x+length*45/53,y+length*28/53)]
    car['p5_upper_face_source']='F44_B03_projected_outer_face_v1'
    return car

def compact(c):
    return {k:v for k,v in c.items() if k not in ('sides','score')}

def present(req,c):
    d=design_for(req,c)
    plan=component_schedule(d)
    return dict(c,car=car_for(c),plan=plan,design=d,design_sha256=design_hash(d))

def sections(opts):
    return opts.get('spec_ids',('S0','S1')) if opts['spec']=='auto' else (opts['spec'],)


def candidates(req,geom,*,diagnose_gauge=False):
    b=req['bridge'];opts=req['options']
    # Automatic baseline comparisons retain S0/S1. All catalog sections and custom
    # rectangles can be selected explicitly without changing historical ranking.
    specs=sections(opts)
    axis1,axis2=space.window(opts)
    arms=lengths(opts)
    for n1,n2 in itertools.product(axis1,axis2):
        dx=fixed_delta(n1,n2,b)
        mismatch=(abs(n1*1050+2*dx-b['rail_gauge_mm']) if b['rail_mode']=='fixed' else 0.)
        if mismatch>space.APDL["nominal_tolerance_mm"] and not diagnose_gauge:continue
        for spec,arm in itertools.product(specs,arms):
            c=dict(n1=n1,n2=n2,inner_delta_mm=dx,arm_mm=arm,spec=spec,
                   installation_mm=b['walkway_to_soffit_mm'])
            if opts.get('custom_outer_flat_mm'):
                c['custom_outer_flat_mm']=opts['custom_outer_flat_mm']
            if spec=='CUSTOM':
                c['dims']=(*opts['chord_mm'],opts['web_mm'],opts['col70_mm'])
            dims=c.get('dims') or SPECS[spec]
            linked=opts.get('link_portal7',spec.startswith(('RHS-','SHS-','ENG-')) or spec=='CUSTOM')
            if linked and dims[1]>space.PORTAL_Y and not c.get('custom_outer_flat_mm'):
                c['portal7_offset_mm']=offset_for(dims[1])
            car=car_for(c)
            c.update(rail_mm=car['rail_gauge_mm'],width_mm=car['true_width_mm'],height_mm=car['true_height_mm'],
                     **score_geometry(req,geom,car))
            if opts.get('require_section_screen',spec=='CUSTOM' or spec.startswith(('RHS-','SHS-','ENG-'))):
                screen=section_screen(dims,opts.get('material_profile'),offset_mm=c.get('portal7_offset_mm',0.))
                for code in screen['search_blockers']:
                    quantity={'WALL_BELOW_CARD_MINIMUM':screen['wall_min_mm']-min(dims[2:]),
                              'INSUFFICIENT_FLAT_SEAT':screen['seat_width_mm']-screen['flat_mm'],
                              'CHORD_THINNER_THAN_WEB':dims[3]-dims[2],
                              'CHORD_SMALLER_THAN_WEB50':50.-min(dims[:2]),
                              'BOX_WALL_SLENDERNESS':max(dims[:2])/(2+screen['limit'])-dims[2] if screen['limit'] else 0.,
                              'TUBE_JOINT_SLENDERNESS':max(dims[:2])/screen['limit']-dims[2] if screen['limit'] else 0.,
                              'PIN_EDGE_REVIEW':-screen['pin_envelope_margin_mm'],
                              'HANGER_PROJECTION_REVIEW':-min(screen['hanger_lateral_gap_mm']),
                              'PORTAL7_OFFSET_REQUIRED':-screen['portal7_gaps_mm'][0]}.get(code)
                    c['errors'].append(dict(side='',code=code,excess_mm=quantity or 0.,
                                            label='截面或连接需复核 '+code,screen=screen))
            if mismatch>space.APDL["nominal_tolerance_mm"]:
                c['errors'].append(dict(side='',code='GAUGE_CONFIRMATION',excess_mm=mismatch,
                                        label='固定轨距与生成轨距不符'))
            yield c

def _solve(req,*,trace=False):
    result={'engine':'bridge-profile-2','whole_vehicle_verified':False,'cad_status':'NOT_RUN','mechanics':'NOT_RUN'}
    try:
        req=norm_request(req)
        b=req['bridge'];opts=req['options']
        geom=section_geometry(b,req.get('outline'))
        if req.get('outline'):bridge_cells({'cells':geom['cells'],'axis':'hanger_midpoint_P35_top_mm'})
        result.update(request=req,request_sha256=digest(req),geometry=geom)
        if not (1800<=b['walkway_to_soffit_mm']<=2200) or b['rated_load_kn']<15:
            reasons=[]
            if not 1800<=b['walkway_to_soffit_mm']<=2200:reasons.append('梁底至走道高度超出本模板 1800～2200 mm 的研究范围')
            if b['rated_load_kn']<15:reasons.append('载荷低于本模板 15 kN 的筛选下限，原输入已保留')
            return dict(result,status='OUT_OF_SCOPE',message='。'.join(reasons))
        requested=b['walkway_to_soffit_mm']
        elevations={requested}
        if 'walkway_range_mm' in opts:
            lo,hi=opts['walkway_range_mm']
            elevations.update([lo,hi])
            elevations.update(range(math.ceil(lo/10)*10,math.floor(hi/10)*10+1,10))
        a,bays=space.window(opts)
        budget=opts.get('search_budget',space.SEARCH['default_budget'])
        arms=(1 if 'arm_mm' in opts or not opts['allow_arm'] else
              1+2*math.ceil(opts['max_arm_mm']/opts['step_mm']))
        estimate=(a.stop-a.start)*(bays.stop-bays.start)*len(elevations)*arms*len(sections(opts))
        if estimate>budget:
            return dict(result,status=level.BUDGET_EXHAUSTED,estimated_candidates=estimate,
                        message='候选窗超过本次预算，请分窗搜索或显式调整预算。')
        all_rows=[]; geometries={}
        # Do not retain a full six-zone audit for every proposal in large searches.
        for height in sorted(elevations,key=lambda h:abs(requested-h)):
            current=dict(req,bridge=dict(b,walkway_to_soffit_mm=height))
            g=section_geometry(current['bridge'],req.get('outline'))
            geometries[height]=g
            for candidate in candidates(current,g):
                candidate['installation_shift_mm']=height-requested
                all_rows.append(compact(candidate))
        def detail(row):
            g=geometries[row['installation_mm']]
            result['geometry']=g
            details=score_geometry(req,g,car_for(row))
            details["errors"]=row["errors"]  # Keep connection and wall checks during nearest-candidate replay.
            return dict(row,**details)
        if not all_rows:
            # A diagnostic neighbour must never be selected in place of a locked gauge.
            near=min(candidates(req,geom,diagnose_gauge=True), key=lambda c:(
                abs(c['rail_mm']-b['rail_gauge_mm']), *level.miss_key(c), rank(c,opts)))
            return dict(result,status='NO_LAYOUT',nearest=near,tried=0,message='固定轨距无法在指定中跨节数与内跨补偿范围内精确匹配，未替换成近似轨距。')
        good=sorted((r for r in all_rows if not r['errors']),key=lambda r:rank(r,opts))
        rigid=[r for r in good if not r['arm_mm']]
        failed=[r for r in all_rows if r['errors']]
        result.update(tried=len(all_rows),feasible=len(good),integer_feasible=len(rigid),
                      rejection_counts=dict(Counter(e['label'] for r in failed for e in r['errors'])))
        if trace:result['trace']=[compact(r) for r in all_rows]
        if not good:
            near=min(failed,key=lambda r:(round(max(e['excess_mm'] for e in r['errors']),5),len(r['errors']),rank(r,opts)))
            desc=sorted(near['errors'],key=lambda x:-x['excess_mm'])
            near=detail(near)
            return dict(result,status='NO_LAYOUT',nearest=dict(near,car=car_for(near)),
                        message='当前搜索范围没有合格布局。最接近的方案仍有'+ '、'.join(e['label']+f" {e['excess_mm']:.1f} mm" for e in desc[:4])+'。')
        chosen=detail(good[0])
        item=present(req,chosen)
        peers=[r for r in all_rows if r['n1']==chosen['n1'] and r['spec']==chosen['spec'] and r['installation_mm']==chosen['installation_mm']]
        alt=[r for r in peers if r['arm_mm']==0.]
        options={}
        for row in good:
            options.setdefault((row['n1'],row['n2'],row['spec']),compact(row))
        result.update(selected=item,alternatives=list(options.values()),zero_adjustment=[compact(r) for r in alt],
            integer_best=compact(rigid[0]) if rigid else None,full_radius_feasible=sum(r['radial_margin_mm']>=0 for r in good),
            integer_radius_feasible=sum(r['radial_margin_mm']>=0 for r in rigid))
        message=f"按{OBJECTIVES[opts['objective']]}选择中跨 {chosen['n1']} 节、每侧斜臂 {chosen['n2']} 节"
        message+=f"，每侧沿斜臂调整 {chosen['arm_mm']:+g} mm。" if chosen['arm_mm'] else '，采用整节长度。'
        if chosen.get('custom_outer_flat_mm'):
            message+=f"采用定制外侧平段，每侧调整 {chosen['custom_outer_flat_mm']:+g} mm，须另行设计横联与接头。"
        if chosen.get('installation_shift_mm'):
            message+=f"梁底至走道在允许范围内由 {requested:g} 调至 {chosen['installation_mm']:g} mm。"
        if chosen['radial_margin_mm']<0:message+='桥缘参考点超出登临半径，须调整登临设计。'
        else:message+='登临半径为几何初筛，展开路径和支承仍需核实。'
        if b['is_streamlined_box']:message+='风嘴模型的腹板和翼缘底共用同一条斜面。'
        return dict(result,status='LAYOUT_REVIEW' if chosen['radial_margin_mm']<0 else 'GEOMETRY_CANDIDATE',message=message)
    except (ValueError,KeyError,TypeError,ArithmeticError) as e:
        return dict(result,status='INPUT_REQUIRED',message=str(e) or '请核对断面和需求。')

def solve(req,*,trace=False):
    if isinstance(req,dict) and ('confirmation' in req or 'source_kind' in req):
        from profile_confirmation import Incomplete, refusal
        try:
            req=norm_request(req)
        except Incomplete as exc:
            return refusal(exc)
        except (KeyError,ValueError,TypeError,ArithmeticError) as exc:
            return refusal(Incomplete(conflicts=[str(exc)]))
    result=_solve(req,trace=trace)
    record=result.get('request',{})
    opts=record.get('options',{})
    searched=level.scope(opts,conditions=opts,evaluated=result.get('tried',0),
                         budget=opts.get('search_budget',space.SEARCH['default_budget']),
                         bridge=record.get('bridge',{}).get('name'),
                         sections=list(sections(opts)) if opts else [])
    row=result.get('selected') or result.get('nearest')
    reasons=[]
    if result.get('selected'):
        mapping=space.mapping_review(row['design'])
        if 'rail_mounting_x_mm' in opts:
            mapping['reason_codes'].remove('FREE_RAIL_MOUNTING_REVIEW')
            mapping['rail_mounting_x_mm']=opts['rail_mounting_x_mm']
        route=space.fidelity(mapping)
        row.update(route)
        result.update(mapping=mapping,mapping_status=mapping['mapping_status'],**route)
    elif row and result['status']=='NO_LAYOUT':
        # Distinguish an exact-gauge or generator gap from an exhausted geometry window.
        if (not result['tried'] or not space.apdl_arm(opts.get('arm_mm', 0.))
                or opts.get('topology_tag',space.DEFAULT_TAG)!=space.DEFAULT_TAG
                or any(k in opts and not space.APDL[k][0]<=opts[k]<=space.APDL[k][1] for k in ('n1','n2'))):
            mapping=space.mapping_review(design_for(record,row))
            result.update(mapping=mapping,mapping_status=mapping['mapping_status'])
    phase=result['status']
    if result.get('mapping_status')==level.MAPPING_REVIEW_REQUIRED and not result.get('selected'):
        phase=level.MAPPING_REVIEW_REQUIRED
    return level.attach(result,level.geometry_verdict(phase,searched,row,result.get('mapping'),reasons))


def assess(req):
    """Level C entry. Existing desktop clients still consume solve() phase tokens."""
    result=solve(req)
    return dict(result['level_c'],geometry_status=result['status'],
                mapping_status=result.get('mapping_status'),mapping=result.get('mapping'))


def verified_selection(req,selection_id,request_id):
    proposed=solve(req)
    ensure(proposed.get('selected') and proposed.get('request_sha256')==request_id
           and proposed['selected']['design_sha256']==selection_id,'输入或方案已变动，请重新选型')
    return proposed
