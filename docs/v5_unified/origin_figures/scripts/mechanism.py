"""Editable diagram and image plate, using the sealed data and original lossless 4K views."""
from __future__ import annotations
from pathlib import Path
import math
import sys
from evidence import (OUT, FIG, TITLE, WORK, R, H, switch, size, screen, ids, cad, obstacles, views,
                      bpath, npath, D, chosen, layers, trace, A, veh, online,witnesses)
from panels import BLUE,BLACK,RED,PURPLE,GREEN,ICE,WHITE,W,PAGES
from vector_layout import Plate,panel,tw
def docmark(d,x,y):
    for u in [6,3,0]:
        d.box(x+u,y+6-u,22,27,BLUE,WHITE,.95)
    d.line([(x+4,y+12),(x+17,y+12)],BLUE,1.35)
    for dy in [17,21,25]:
        d.line([(x+4,y+dy),(x+(14 if dy==25 else 18),y+dy)],BLUE,.75)
    d.circle(x+21,y+29,6,WHITE,GREEN,.9)
    d.line([(x+18,y+28.9),(x+20.4,y+31.1),(x+24.3,y+26.8)],WHITE,1.15)

def truss(d,x,y,w,h,c=BLUE):
    pts=[(x+i*w/6,y-(i%2)*h) for i in range(7)]
    d.line(pts,c,1.)
    d.line([pts[0],pts[-1]],c,1.15)
    d.line([pts[1],pts[-2]],c,1.15)
    for u,v in pts:d.circle(u,v,1.65,c,WHITE,.88)

def support(d,x,y):
    d.line([(x-23,y-16),(x+23,y-16)],BLUE,1.85)
    for sign in [-1,1]:
        a=x+sign*14
        d.circle(a,y-16,1.7,BLUE,WHITE,1)
        d.poly([(a,y-13.9),(a-5.2,y-6),(a+5.2,y-6)],BLUE,WHITE,.87)
        if sign>0:
            for dx in [-3.4,0,3.4]:d.circle(a+dx,y-4.2,1.05,BLUE,WHITE,.68)
        dy=0 if sign>0 else -3.0
        d.line([(a-8,y-2.1+dy),(a+8,y-2.1+dy)],BLUE,.95)
        for dx in [-6,-2,2,6]:d.line([(a+dx,y-2.1+dy),(a+dx-2,y+.55+dy)],BLUE,.56)
    d.arrow([(x,y-27),(x,y-17.7)],GREEN,1.,3.5)

def tube(d,x,y,w,h,dx,dy,c=BLUE):
    d.poly([(x,y),(x+dx,y+dy),(x+w+dx,y+dy),(x+w,y)],c,WHITE,.86)
    d.poly([(x+w,y),(x+w+dx,y+dy),(x+w+dx,y+dy+h),(x+w,y+h)],c,ICE,.86)
    d.box(x,y,w,h,c,WHITE,.95)
    d.box(x+2.5,y+2.5,w-5,h-5,c,WHITE,.75)
    d.line([(x+2.5,y+h-2.5),(x+6.4,y+h-5.5),(x+w-2.5,y+h-5.5)],c,.65)
    d.line([(x+6.4,y+h-5.5),(x+6.4,y+2.5)],c,.65)

def bypass(d,x,y):
    # Isometric barrier and re-routed members, schematic only.
    d.line([(x-24,y-9),(x+23,y-9)],RED,.7,[2.5,1.8])
    d.poly([(x-7,y-11),(x+7,y-11),(x+7,y+1),(x-7,y+1)],RED,WHITE,.94)
    d.poly([(x-7,y-11),(x-1,y-15),(x+13,y-15),(x+7,y-11)],RED,WHITE,.85)
    d.poly([(x+7,y-11),(x+13,y-15),(x+13,y-3),(x+7,y+1)],RED,ICE,.8)
    d.line([(x-23,y-9),(x-15,y-9),(x-15,y-22),(x+17,y-22),(x+17,y-9)],BLUE,1.38)
    d.arrow([(x+17,y-9),(x+25,y-9)],BLUE,1.38,3.5)
    for dx,dy in [(-15,-9),(-15,-22),(17,-22),(17,-9)]:d.circle(x+dx,y+dy,1.42,BLUE,WHITE,.74)

def causal(d,x,y):
    co=[(x,y),(x+23,y-16),(x+23,y+16),(x+48,y),(x+23,y)]
    for a,b in [(0,1),(0,2),(1,3),(2,3),(4,3)]:
        t=co[a];v=co[b]
        length=math.dist(t,v)
        dx,dy=(v[0]-t[0])/length,(v[1]-t[1])/length
        d.arrow([(t[0]+dx*4,t[1]+dy*4),(v[0]-dx*4.8,v[1]-dy*4.8)],BLUE,.9,3.7)
    d.line([(x+23,y+12),(x+23,y+4)],RED,.83,[1.8,1.1])
    for i,(u,v) in enumerate(co):
        d.circle(u,v,3.7,RED if i==0 else BLUE,RED if i==0 else BLUE if i==3 else WHITE,.92)

def local(d,x,y):
    d.circle(x,y,19.2,PURPLE,WHITE,.68)
    d.circle(x,y,10.5,ICE,None,.7)
    for a,r in [(0,14),(.8,13),(2,17),(3.4,14),(4.6,15),(5.48,11)]:
        u=x+math.cos(a)*r;v=y+math.sin(a)*r
        d.line([(x,y),(u,v)],BLUE,.68)
        d.circle(u,v,2.25,PURPLE,WHITE,.95)
    d.circle(x,y,3.3,WHITE,PURPLE,.7)
    d.arrow([(x+24,y+13),(x+6,y+4)],PURPLE,1.05,4)

def mesh(d,x,y):
    for t in range(3):
        xx=x+(2-t)*2.7;yy=y-(2-t)*2.7
        d.poly([(xx,yy),(xx+34,yy),(xx+40,yy-17),(xx+6,yy-17)],BLUE,WHITE,.78)
    for i in range(1,6):
        q=x+34*i/6
        d.line([(q,y),(q+6,y-17)],BLUE,.34)
    for i in range(1,4):
        v=y-17*i/4
        d.line([(x+1.5*i,v),(x+34+1.5*i,v)],BLUE,.34)
    for a in [11.5,27]:
        d.circle(x+a,y-8.4,2.7,GREEN,WHITE,1.15)

def architecture():
    d=Plate(W,410.4,TITLE['50'])
    left=13.8
    right=482.2
    mid=248.
    ca,cb=124.25,371.75
    ww=220.9
    # Entry and the explicit grammar layers.
    d.role='requirements'
    d.group('requirements')
    d.box(left,10,130,82,BLUE,WHITE,1.02)
    d.text(left+65,24,'需求与规范仲裁',10.5,BLUE)
    docmark(d,24,43)
    d.text(61,42,f'{R["pack_count"]} 套规范',8.9,BLACK,'left')
    d.text(61,58,f'{R["rule_count"]} 条规则检索',8.9,BLACK,'left')
    d.text(61,74,'拦截非法放宽',8.9,BLACK,'left')
    d.end()
    d.arrow([(left+130,51),(166,51)],BLUE,1.32,5.3)
    d.role='grammar'
    d.group('grammar')
    d.box(166,10,right-166,82,BLUE,WHITE,1.02)
    d.text(179,23,'四层图语法与三维局部重构',10.2,BLUE,'left')
    d.text(right-11,23,'理论组合 '+format(size/10**14,'.2f')+' × 10¹⁴',9.25,BLACK,'right')
    d.line([(177,33),(right-11,33)],ICE,.68)
    step=(right-166)/4
    for j,key in enumerate(['拓扑构型','支承路径','截面与材料','障碍避让']):
        u=166+step*(j+.5)
        if j:d.line([(u-step/2,41),(u-step/2,82)],ICE,.61)
        if j==0:truss(d,u-25,63,50,15)
        if j==1:support(d,u,65)
        if j==2:tube(d,u-16.5,49,21,15,13,-8)
        if j==3:bypass(d,u,65)
        d.text(u,79,key,8.65)
    d.end()
    d.arrow([(324.1,92),(324.1,111)],BLUE,1.2,4.8)
    d.role='gate'
    d.group('switch')
    d.box(left,111,right-left,62,BLUE,WHITE,.91)
    d.text(mid,124,'域外距离与不确定性自动门控',10.5,BLACK)
    d.text(103,143,f'马氏距离 > {switch["tau_ood"]:.1f}',10.2,RED)
    d.text(174,143,'或',8.8,BLUE)
    d.text(237,143,f'σ > {switch["tau_sigma"]:.2f}',10.8,RED)
    d.text(300,143,'或',8.8,BLUE)
    d.text(357,143,'P',10.8,RED,ital=True)
    d.text(366.5,146,'safe',7.8,RED)
    d.text(393,143,f'< {1-switch["alpha"]:.2f}',10.6,RED)
    d.text(mid,160,'同时核查硬约束与同桥拓扑锚点',8.75,BLUE)
    d.end()
    d.arrow([(ca,173),(ca,197)],BLUE,1.31,5.1)
    d.arrow([(cb,173),(cb,197)],PURPLE,1.31,5.1)
    d.text(ca-7.5,184,'任一越界或前置条件不满足',8.05,BLUE,'right')
    d.text(cb-7.5,184,'域内高置信且前置条件满足',8.05,PURPLE,'right')
    for i,(x,c,fill,name) in enumerate([(left,BLUE,WHITE,'外环    大模型在线因果自进化'),(261.3,PURPLE,WHITE,'内环    PI-GP 邻域减重精调')]):
        d.role='outer' if not i else 'inner'
        d.group('loop'+str(i))
        d.box(x,197,ww,84,c,WHITE,1.0)
        d.box(x+.55,197.55,ww-1.1,23,None,fill)
        d.line([(x,220.55),(x+ww,220.55)],c,.65)
        d.text(x+ww/2,209,name,9.95,c)
        if i==0:
            causal(d,x+15,250)
            d.text(x+77,235,'识别失效与冲突条件',8.85,BLACK,'left')
            d.text(x+77,250,'依据因果边和反模式重构',8.85,BLACK,'left')
            d.text(x+77,265,'实评后更新跨桥知识',8.85,BLACK,'left')
        else:
            local(d,x+35,250)
            d.text(x+69,235,'筛选满足安全概率的邻域候选',8.65,BLACK,'left')
            d.text(x+69,250,f'V5.0  单轮筛选 ≤ {screen[0]:.2f} ms',8.65,BLACK,'left')
            d.text(x+69,265,f'V5.1  实测最长 {screen[1]:.4f} ms',8.65,BLACK,'left')
        d.end()
    d.line([(ca,281),(ca,295),(cb,295),(cb,281)],GREEN,1.05)
    d.circle(ca,295,1.65,fill=GREEN)
    d.arrow([(ca,295),(ca,312)],GREEN,1.18,4.7)
    d.text(ca+8,304,'统一候选实评',8.,GREEN,'left')
    d.role='verification'
    d.group('verification')
    d.box(left,312,ww,86,GREEN,WHITE,1.05)
    d.text(ca,325,'多保真自适应升级',10.0,GREEN)
    truss(d,32,357,47,15,BLUE)
    mesh(d,166,360)
    d.arrow([(88,353),(160,353)],RED,1.0,4.1)
    d.text(124,344,'局部超限',8.1,RED)
    d.text(55.5,373,'BEAM188',8.95,BLACK,bold=True)
    d.text(187,373,'SHELL181',8.95,BLACK,bold=True)
    d.text(55.5,386,'全车梁系筛查',8.15,BLUE)
    d.text(187,386,'法兰接触复核',8.15,BLUE)
    d.arrow([(234.7,355),(261.3,355)],GREEN,1.22,4.8)
    d.box(261.3,312,ww,86,GREEN,WHITE,1.05)
    d.text(cb,325,'入选方案原生复核',10.0,GREEN)
    for j,(name,title) in enumerate(zip(H['targets_native'],['响应与稳定性','原生装配与质量','静态干涉与净空'])):
        y=345+j*18
        d.text(276,y,name,9.3,BLACK,'left',bold=True)
        d.line([(355,y),(370,y)],ICE,.95)
        d.text(382,y,title,8.85,BLACK,'left')
    d.end()
    d.arrow([(right,355),(505,355),(505,51),(right,51)],GREEN,1.03,4.6,[4.6,2.9])
    d.text(495,208,'验证偏差反馈至构型复核',8.5,GREEN,angle=90)
    d.write(OUT/FIG['50'],svg=True)


def clearance_photo(d,index,rect,crop):
    record=witnesses[index]
    view=views[record['view_index']]
    d.photo(view,rect,crop)
    im=d.pictures[-1]
    assert im['name']==record['file']
    x0,y0,x1,y1=im['rect_pt']
    s=72/im['effective_ppi']
    def on_paper(pixel):
        return x0+s*(pixel[0]-crop[0]),y0+s*(pixel[1]-crop[1])
    a,b=on_paper(record['reference_px']),on_paper(record['member_px'])
    for x,y in (a,b):
        assert x0+3<x<x1-3 and y0+3<y<y1-3
    length=math.dist(a,b)
    assert length>8.8
    unit=((b[0]-a[0])/length,(b[1]-a[1])/length)
    def pt(t,h=0.):
        return (a[0]+t*unit[0]-h*unit[1],a[1]+t*unit[1]+h*unit[0])
    # Dimension arrows follow the two projected archive witnesses, including
    # the visible obliquity of the camera. The white keyline is paper contrast.
    d.group('dimension_'+record['member_id'])
    head=min(2.82,length*.238)
    def arrowhead(t,sign,pad=0):
        base=t+sign*(head+pad)
        h=.40*head+pad
        return [pt(t-sign*pad),pt(base,h),pt(base,-h)]
    d.line([a,b],WHITE,2.1)
    for t,sgn in [(1.,1),(length-1.,-1)]:
        d.poly(arrowhead(t,sgn,.39),None,WHITE)
    d.line([a,b],BLUE,.76)
    for t,sgn in [(1.,1),(length-1.,-1)]:d.poly(arrowhead(t,sgn),None,BLUE)
    for x,y in (a,b):
        d.circle(x,y,1.26,None,WHITE,.1)
        d.circle(x,y,.86,None,GREEN,.1)
    d.end()
    d.dimensions.append({**record,'reference_pt':a,'member_pt':b,'distance_pt':length,
                         'direction_degrees':math.degrees(math.atan2(b[1]-a[1],b[0]-a[0])),
                         'image_rect_pt':[x0,y0,x1,y1],'crop_px':crop})

def composite():
    d=Plate(W,482.4,TITLE['55'])
    m=233.4
    for i,cid in enumerate(ids):
        oy=i*m
        d.role=cid
        d.group('scene'+str(i+1))
        d.text(8,oy+13.5,'('+('a' if i==0 else 'b')+')',10.65,BLACK,'left',bold=True)
        d.text(28,oy+13.5,cid,11.35,BLUE,'left',bold=True)
        d.text(81.5,oy+13.5,'右塔管槽' if i==0 else '跨中管槽与左翼挑檐',10.45,BLACK,'left')
        v=veh[cid]
        mass=cad[cid]['sw']['mass']['native_vehicle_kg']
        d.text(W-10,oy+13.5,f'跨度 {v["span_m"]:.2f} m      {v["rails"]} 轨      整车质量 {mass:,.1f} kg',9.4,BLACK,'right')
        d.line([(8,oy+24),(W-10,oy+24)],BLUE,.96)
        d.line([(239,oy+33),(239,oy+228)],ICE,.6)
        key='G55a' if i==0 else 'G55b'
        panel(d,PAGES[key],2,oy+21,heading=False)
        d.role=cid
        d.text(121,oy+33.7,'逐槽失效与候选质量' if i==0 else '实评候选与多目标选解',9.65,BLACK)
        if i==0:
            d.text(123,oy+225.2,f'第 {trace["selected_slot"]} 槽外环解获保留，后续 {len(bpath)-trace["selected_slot"]} 次内环未再减重',7.85,BLUE)
            d.photo(views[0],(249,29,508,141),(112,65,3734,2012))
            clearance_photo(d,0,(249,145,402,228),(1132,635,3274,1797))
            d.text(455,162,'右塔管槽与塔柱',9.4,BLACK)
            d.text(455,181.5,'OCCT 静态净空',8.6,BLUE)
            d.text(455,202,f'{obstacles[0][5]:.1f} mm',12.1,GREEN,bold=True)
        else:
            d.text(123,oy+225.2,f'较候选 2 减重 {npath[1][4]-npath[2][4]:.1f} kg，扰动风险略升',7.85,BLUE)
            d.photo(views[2],(249,oy+27,508,oy+137),(100,65,3750,2002))
            clearance_photo(d,1,(249,oy+141,375,oy+210),(820,252,3370,1648))
            clearance_photo(d,2,(382,oy+141,508,oy+210),(882,467,3350,1818))
            for x,key,r in [(312,'跨中管槽与根弦',obstacles[1]),(445,'挑檐底角与踢脚板顶角',obstacles[2])]:
                d.text(x,oy+217.2,key,8.15,BLACK)
                d.text(x,oy+228.1,f'{r[5]:.1f} mm',9.9,GREEN,bold=True)
        d.end()
    d.role='scope'
    note=f'静态净空门槛 {witnesses[0]["limit_mm"]:g} mm（非动态扫掠与工程放行）'
    gap=tw(note,8.4)/2+9
    d.line([(8,474.65),(W/2-gap,474.65)],ICE,.68)
    d.line([(W/2+gap,474.65),(W-10,474.65)],ICE,.68)
    d.text(W/2,474.65,note,8.4,BLUE)
    d.write(OUT/FIG['55'],svg=True)

if __name__=='__main__':
    if not sys.argv[1:] or '50' in sys.argv:architecture()
    if not sys.argv[1:] or '55' in sys.argv:composite()
