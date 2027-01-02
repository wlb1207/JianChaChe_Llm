"""Editable annotations, native axes, four lossless crops and orthographic witness reprojection."""
import math
import evidence as ev
from panels import BLUE,ICE,GREEN,RED,PURPLE,BLACK,WHITE,W,PAGES,OFFSETS
def locate(image,p):
    x,y,_,_=image['rect_pt']
    x0,y0,_,_=image['crop_px']
    sc=72/image['effective_ppi']
    return [x+sc*(p[0]-x0),y+sc*(p[1]-y0)]
def cable_dimension(p,img):
    a,b=[locate(img,w[4:6]) for w in ev.witnesses]
    width=math.dist(a,b)
    assert width>20
    ux,uy=(b[0]-a[0])/width,(b[1]-a[1])/width
    def at(x,y=0):
        return a[0]+ux*x-uy*y,a[1]+uy*x+ux*y
    def head(start,sign,edge):
        return [at(start-sign*edge),at(start+sign*(3.6+edge),1.26+edge),at(start+sign*(3.6+edge),-1.26-edge)]
    p.group('static_witness_dimension')
    p.line([a,b],WHITE,2.8)
    for s,d in [(1,1),(width-1,-1)]:p.poly(head(s,d,.55),None,WHITE)
    p.line([a,b],BLUE,1.12)
    for s,d in [(1,1),(width-1,-1)]:p.poly(head(s,d,0),None,BLUE)
    for q in [a,b]:
        p.circle(*q,1.53,None,WHITE,.1)
        p.circle(*q,1.02,None,GREEN,.1)
    p.end()
    p.dimensions.append(dict(file=img['name'],member=ev.wit['id'],member_pt=a,reference_pt=b,distance_pt=width,
        direction_degrees=math.degrees(math.atan2(b[1]-a[1],b[0]-a[0])),measured_mm=ev.static,
        orthographic=True,occlusion_possible=True,metric_source='OCCT 3D'))
def highlight(p,ix,img,oy):
    view=ev.views[ix]
    anchor=(ev.views[1]['camera']['center_mm'] if ix==0 else ev.wit['member_point_mm'])
    uv=ev.camera_projection(view,anchor)
    x,y=locate(img,uv)
    if ix==0:
        label='下弦折点'
        path=[(x+6,y+1.5),(x+19,y+6.2),(x+30,y+6.2)]
        tx,ty=x+34,y+6.2
        rad=6.2
        align='left'
    else:
        label='右塔柱'
        rad=8.
        path=[(x-6.4,y-4.8),(x-15.2,y-10.6),(x-27.,y-10.6)]
        tx,ty=x-31.,y-10.6
        align='right'
    p.group('locator_'+str(ix))
    p.circle(x,y,rad,WHITE,None,2.25)
    p.circle(x,y,rad,BLUE,None,1.05)
    p.line(path,WHITE,2.12)
    p.line(path,BLUE,.78)
    p.text(tx,ty,label,7.6,BLUE,align)
    p.end()
    p.highlights.append(dict(name=label,model_mm=anchor,view=view['file'].name,uv=uv,center_pt=[x,y],radius_pt=rad))
def web_locator(p,img,oy):
    # Two full X bays span the three forward vertical posts of the short middle zone.
    # Project their actual centres, not the centre of the photograph.
    posts=ev.web_posts
    uid=[r['instance_id'] for r in posts]
    pts=[locate(img,ev.camera_projection(ev.views[2],r['world_origin_mm'])) for r in posts]
    left,x,right=[q[0] for q in pts]
    assert abs(x-(left+right)/2)<.001 and left<x<right
    y=oy+68.4
    texts=[(x-31.,'Warren',BLUE,8.2),(x,'双 X',GREEN,8.65),(x+31.,'Warren',BLUE,8.2)]
    lines=[([(x-15.7,y),(x-11.7,y)],BLUE,.68), ([(x+11.7,y),(x+15.7,y)],BLUE,.68),
           ([(x,y+7.1),(x,oy+84.)],GREEN,.70),
           ([(left,oy+89.),(left,oy+84.),(right,oy+84.),(right,oy+89.)],GREEN,.83)]
    p.group('web_regions_projected')
    for tx,name,col,fs in texts:p.text(tx,y,name,fs,col)
    for coords,col,w in lines:p.line(coords,col,w)
    p.end()
    p.web_locator=dict(post_ids=uid,projected_posts_pt=pts,anchor_pt=[x,y],labels=[s for _,s,c,t in texts],
                       segments=[dict(points_pt=xy,ink=ink,width_pt=th) for xy,ink,th in lines],
                       source='Z',web_topology=ev.mixrow[4])
def artwork(p,panel):
    for ix,origin_id,oy,row,heading,caption in [
        (0,'P55A',0.,ev.fishrow,'鱼腹式变高桁架','下弦折点与拼接板'),
        (2,'P55B',307.2,ev.mixrow,'混合腹杆与三维电缆槽避障','右塔柱与电缆槽')]:
        b=PAGES[origin_id]
        p.role=origin_id
        p.group('assembly_'+row[0])
        p.text(7.1,oy+11,'('+b.tag+')',10.3,BLACK,'left',bold=True)
        p.text(W/2,oy+11,row[0]+'    '+heading,10.65,BLACK)
        p.photo(ev.views[ix],(37.8,oy+21,480.6,oy+129.36),(40,620,3800,1540))
        highlight(p,ix,p.pictures[-1],oy)
        if ix==0:
            p.text(W/2,oy+40.6,f'跨度 {row[3]:.2f} m    外段由端部向内增高 {ev.dmin:.0f} → {ev.dmax:.0f} mm',9.25,BLUE)
            p.text(W/2,oy+56.7,f'OCCT 干涉体积 {row[10]:.1f} mm³',8.75)
        else:
            p.text(W/2,oy+40.6,f'跨度 {row[3]:.2f} m    等高桁架    {row[4]}',9.25,BLUE)
            p.text(W/2,oy+56.7,f'OCCT 干涉体积 {row[10]:.1f} mm³    原生筛查 {row[8]}/{row[9]} 通过',8.75)
            web_locator(p,p.pictures[-1],oy)
        ox,py=OFFSETS[origin_id]
        l,t,r,low=10.2,py+b.top,256.2,py+b.bottom
        p.text((l+r)/2,t-10.5,caption,9.15)
        p.text(ox+b.cx,t-10.5,b.heading,9.15)
        crop=(260,134,3540,1622) if ix==0 else (138,320,3418,1808)
        p.photo(ev.views[ix+1],(l,t,r,low),crop)
        img=p.pictures[-1]
        assert max(abs(x-y) for x,y in zip(img['rect_pt'],[l,t,r,low]))<.0001
        p.box(l,t,r-l,low-t,BLACK,None,.91)
        if ix==2:cable_dimension(p,img)
        panel(p,b,ox,py,heading=False)
        if ix==0:
            p.text((l+r)/2,low+17.4,f'ANSYS    λ₁ = {row[5]:.3f}    原生筛查 {row[8]}/{row[9]} 通过',8.95,BLUE)
            p.text(W/2,oy+299.3,f'原生复核采用 {row[1]} 的 {row[2]} 兼容图。{ev.blocked["source_version"]} 的 {ev.grade_hold} 主提案因材料门禁暂缓。',8.25,RED)
        else:
            p.text((l+r)/2,low+17.4,f'静态净距 {ev.static:.2f} mm，箭头连接三维见证点的投影。',7.95,BLUE)
            p.text(ox+b.cx,low+24.1,f'受载下界 {ev.loaded:.2f} mm > {ev.limit:g} mm',8.3,BLUE)
            p.text(W/2,oy+301.0,f'行走基频 {row[6]:.4f} Hz < {row[7]:.2f} Hz，仅作几何复核。净距限于固定车位，未覆盖行走扫掠。',8.35,RED)
        p.end()
    p.line([(10.2,309.2),(W-10.2,309.2)],ICE,.82)

