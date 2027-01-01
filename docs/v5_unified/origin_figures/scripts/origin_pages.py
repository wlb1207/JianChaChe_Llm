"""Origin 2024 driver. Run in its own offline uv process. No engineering application imports."""
from __future__ import annotations
from pathlib import Path
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import numpy as np
import pandas as pd
from evidence import OUT, WORK, OPJU, tables, jwrite, sha
from panels import PAGES, BLUE, BLACK, WHITE, GREEN, RED, ICE, values

NATIVE=WORK/'native'
NATIVE.mkdir(exist_ok=True)
os.chdir(NATIVE)
def processes():
    command="Get-Process -Name 'Origin*' -ErrorAction SilentlyContinue | ForEach-Object { Write-Output ($_.Id.ToString()+' '+$_.Threads.Count) }; exit 0"
    r=subprocess.run(['powershell.exe','-NoProfile','-Command',command],capture_output=True,check=True)
    return [tuple(map(int,z.split())) for z in r.stdout.decode('ascii').splitlines() if z.strip()]

BEFORE=processes()
if any(count for pid,count in BEFORE):
    raise RuntimeError('A previous Origin instance is still open. No sessions were attached or closed.')
import originpro as op

def number_color(c):
    return int.from_bytes(bytes.fromhex(c[1:]),'little')

def put(w,idx,arr,name,axis='N',unit='',comment=''):
    data=[None if v is None else int(v) if isinstance(v,(bool,np.integer)) else float(v) if isinstance(v,np.floating) else v for v in arr]
    w.from_list(idx,data,lname=name,axis=axis,units=unit,comments=comment)

def worksheet(book,i,name):
    w=book[0] if not i else book.add_sheet(name)
    w.name=name
    assert w.name==name,(name,w.name)
    return w

def raw_sheets():
    book=op.find_book('w','Book1')
    if book is None:book=op.new_book('w')
    book.name='Evidence'
    book.lname='分项指标与逐条记录'
    for i,(key,src) in enumerate(tables.items()):
        w=worksheet(book,i,key)
        w.cols=len(src.headers)
        # Preserve mixed-type columns, raw precision and genuinely missing values.
        frame=pd.DataFrame(src.rows,columns=src.headers,dtype=object)
        for j,nm in enumerate(src.headers):
            put(w,j,frame.iloc[:,j].tolist(),nm,axis='N',comment=src.source+' | '+src.title+(' | engineering_release: false' if j==0 else ''))
        w.lt_exec('wks.colwidth=15;')
    book[0].activate()
    return book

def coordinates(w,b):
    w.cols=sum(3 if s.colors else 2 for s in b.plots)
    spec=[]
    j=0
    for s in b.plots:
        desc={'hatch':'柱内装饰纹理','knockout':'背景留白','mean':'有效目标均值','reference':'参考线','leader':'说明引线'}.get(s.role,'横坐标')
        if b.id=='G51b':desc='桥序 | 首桥标记仅作横向错位，真实桥序见 Learning'
        put(w,j,s.x,s.name+' 位置','X',comment=desc+' | '+b.source)
        put(w,j+1,s.y,s.name,'Y',s.unit,'右轴' if s.right else '左轴')
        spec.append(j)
        j+=2
        if s.colors:
            put(w,j,[number_color(c) for c in s.colors],'填色 RGB','N',comment='Origin 颜色编码，非观测量')
            j+=1
    w.lt_exec('wks.colwidth=16;')
    return spec

def execute(layer,sequence):
    for cmd in sequence.split(';'):
        if cmd.strip() and not layer.obj.LT_execute(cmd.strip()+';'):
            raise RuntimeError('Invalid LabTalk instruction '+cmd)

def orient(layer,axes,sc):
    for a in axes:
        # Origin 2024 uses value 1 for inward major ticks. Set both ends independently.
        cmd=(f'layer.{a}.ticks=1;layer.{a}.thickness={sc*(1.3 if sc<2.0 else 1.12):.3f};'
             f'layer.{a}.ticklength={sc*3.15:.3f};layer.{a}.minorTicks=0;')
        execute(layer,cmd)
        execute(layer,f'layer.{a}.color=1;layer.{a}.label.color=1;')

def tickfont(layer,axis,size):
    execute(layer,f'layer.{axis}.label.font=font(Times New Roman);layer.{axis}.label.pt={size:.2f};')

def rich(s):
    # Localized Origin on this machine registers the SimSun family under its Chinese name.
    segments=re.findall(r'[▽\u3000-\u9fff\uff00-\uffef]+|[^▽\u3000-\u9fff\uff00-\uffef]+',s)
    return ''.join('\\f:'+('宋体' if ord(u[0])>=0x3000 or u[0]=='▽' else 'Times New Roman')+'('+u+')' for u in segments)

def label(l,b,x,y,s,size,sc,c=BLACK,rotation=0):
    if not s:return
    xval=b.xlim[0]+(b.xlim[1]-b.xlim[0])*(x-b.left)/b.pw
    fraction=(b.bottom-y)/b.ph
    yval=(b.ylim[0]*(b.ylim[1]/b.ylim[0])**fraction if b.ylog else b.ylim[0]+(b.ylim[1]-b.ylim[0])*fraction)
    t=l.add_label(rich(s))
    t.set_int('font',op.lt_int('font(Times New Roman)'))
    t.set_float('fsize',round(size*sc,1))
    if rotation:t.set_float('rotate',rotation)
    t.color=c
    t.set_float('x',xval);t.set_float('y',yval)

def width_est(s,fs):
    return sum(1 if ord(t)>0x2fff else .52 for t in s)*fs

def labels(l,b,sc):
    l.activate()
    if b.xlabels:
        assert len(b.xlabels)==len(values(b.xlim))
        for x,s in zip(values(b.xlim),b.xlabels):
            label(l,b,b.fx(x),b.bottom+9.5,s,b.xtick*.96,sc)
    if b.ylabel:label(l,b,7.6,b.cy,b.ylabel,8.25,sc,rotation=90)
    if b.rlabel:label(l,b,b.w-7.6,b.cy,b.rlabel,8.25,sc,rotation=90)
    if b.xlabel:label(l,b,b.cx,b.bottom+25.5,b.xlabel,8.4,sc)
    if b.id in ('G52zoom','G52cost','G54zoom'):
        label(l,b,b.cx,5,b.heading,7,sc)
    elif b.id!='G53':
        label(l,b,b.cx,10.8,('('+b.tag+')  ' if b.tag else '')+b.heading,9.2,sc)
    if b.legend:
        fs=7.15 if len(b.legend)<4 else 6.75
        lengths=[width_est(s,fs)+14 for shape,col,s in b.legend]
        x=b.cx-sum(lengths)/2
        for (shape,c,s),width in zip(b.legend,lengths):
            sym={'box':'■','hatch':'///','error':'↕','line':'—','dash':'–','open2':'○','open1':'□','open4':'▽'}.get(shape)
            if sym is None:sym={'1':'■','2':'●','3':'▲','4':'▼'}[shape[-1]]
            label(l,b,x+width/2,15 if b.id=='G53' else 26.3,sym+' '+s,fs,sc,c if c!=ICE else BLUE)
            x+=width
    for x,y,s,fs,c,align,ang,bold in b.notes:
        label(l,b,x,y,s,fs*.96,sc,c,ang)

def chart(b,w,spec):
    gp=op.new_graph(lname=b.heading,template='doubley' if b.rlim else 'Origin')
    gp.name=b.id
    gp.lname=b.id+'  '+b.heading
    l=gp[0];l.activate()
    width_pt=op.lt_float('page.width')*.12
    height_pt=op.lt_float('page.height')*.12
    sc=min(width_pt/b.w,height_pt/b.h)*.97
    position=(50+(b.left-b.w*.5)*sc*100/width_pt,50+(b.top-b.h*.5)*sc*100/height_pt,b.pw*sc*100/width_pt,b.ph*sc*100/height_pt)
    layers=[gp[0],gp[1]] if b.rlim else [gp[0]]
    for j,lay in enumerate(layers):
        lay.activate()
        for p,idx in zip(b.plots,spec):
            if p.right!=bool(j):continue
            dp=lay.add_plot(w,idx+1,idx,type={'column':'c','series':'y','scatter':'s','line':'l'}[p.kind])
            if dp is None:raise ValueError((b.id,p.name))
            dp.color=op.color_col(1,'r') if p.colors else p.color
            if p.kind in ('series','scatter'):
                dp.symbol_kind=p.marker
                dp.symbol_size=max(2,int(round(sc*p.ms)))
                if p.role=='open':dp.symbol_interior=1
            if p.kind in ('series','line'):
                dp.set_cmd('-w '+str(int(round(sc*p.width*500))))
                if p.dash:dp.set_cmd('-d '+str(p.dash))
        if j==0:
            execute(lay,';'.join('layer.'+k+'='+format(v,'.6f') for k,v in zip(('left','top','width','height'),position)))
        if b.ylog:
            execute(lay,'layer.y.type=2;')
        lay.axis('x').set_limits(*b.xlim)
        lay.axis('y').set_limits(*(b.rlim if j else b.ylim))
        if j==0:
            execute(lay,f'layer.x.showAxes=3;layer.y.showAxes={1 if b.rlim else 3};'
                    f'layer.x.showLabels={0 if b.xlabels else 1};layer.y.showLabels=1;')
            orient(lay,['x','x2','y']+([] if b.rlim else ['y2']),sc)
            tickfont(lay,'x',b.xtick*sc)
            tickfont(lay,'y',b.tick*sc)
        else:
            execute(lay,'layer.x.showAxes=0;layer.x.showLabels=0;layer.y.showAxes=2;layer.y.showLabels=2;')
            orient(lay,['y2'],sc)
            tickfont(lay,'y2',b.tick*sc)
        for obj in ['legend','xb','yl','xt','yr']:
            if lay.label(obj):lay.lt_exec(f'label -r {obj};')
    l.activate()
    labels(l,b,sc)
    # Remove any auto legend created on graph activation, leaving the editable labels in place.
    for lay in layers:
        if lay.label('legend'):lay.lt_exec('label -r legend;')
    l.activate()
    px=round(width_pt*600/(72*sc))
    fn=NATIVE/(b.id+'.pdf')
    assert gp.save_fig(str(fn)) and fn.is_file()
    execute(l,f'expgraph -sw type:=png filename:="{b.id}" path:="{NATIVE}" overwrite:=replace tr1.Unit:=2 tr1.Width:={px} tr2.PNG.DotsPerInch:=600;')
    assert fn.with_suffix('.png').is_file()
    return gp


def inspect_graph(gp,b):
    result={'page':gp.name,'title':gp.lname,'sheet':b.id,'data_table':b.source,'layers':[]}
    assert gp.name==b.id
    for j in range(2 if b.rlim else 1):
        lay=gp[j]
        lay.activate()
        expected=[p for p in b.plots if p.right==bool(j)]
        count=lay.obj.DataPlots.GetCount()
        assert count==len(expected),(b.id,count,len(expected))
        for a,z in zip(lay.axis('x').limits,b.xlim):assert abs(a-z)<.00001,(b.id,'x',a,z)
        for a,z in zip(lay.axis('y').limits,b.rlim if j else b.ylim):assert abs(a-z)<.00001,(b.id,'y',a,z)
        sides=['y2'] if j else ['x','x2','y']+([] if b.rlim else ['y2'])
        ticks={k:int(op.lt_float('layer.'+k+'.ticks')) for k in sides}
        assert all(v==1 for v in ticks.values()),(b.id,ticks)
        result['layers'].append(dict(ticks=ticks,xlim=lay.axis('x').limits,ylim=lay.axis('y').limits,
                                     series=[s.name for s in expected],plot_roles=[s.role for s in expected],
                                     position_pct=[op.lt_float('layer.'+nm) for nm in ['left','top','width','height']]))
    return result

def main():
    version=op.lt_float('@V')
    assert 10.1<=version<10.2,version
    print('Origin version',version)
    run_processes=processes()
    live=[pid for pid,n in run_processes if n and pid not in dict(BEFORE)]
    assert len(live)==1,live
    op.new()
    raw=raw_sheets()
    print('Source sheets',len(raw))
    pb=op.new_book('w',lname='制图坐标与置信限')
    pb.name='PlotData'
    active=[k for k in PAGES if not sys.argv[1:] or k in sys.argv[1:]]
    specs={}
    for i,k in enumerate(active):
        w=worksheet(pb,i,k)
        specs[k]=coordinates(w,PAGES[k])
    for i,k in enumerate(active):
        b=PAGES[k]
        print('Drawing',k)
        g=chart(b,pb[i],specs[k])
        inspect_graph(g,b)
    op.find_graph(active[0])[0].activate()
    f=NATIVE/OPJU
    if f.exists():
        f.unlink()
    assert op.save(str(f)) and f.stat().st_size>10000
    print('Saved',f.name,f.stat().st_size)
    op.new()
    assert op.open(str(f),readonly=True,asksave=False)
    info={'engineering_release':False,'origin_version':version,'sha256':sha(f),'books':{},'graphs':[], 'reopened_readonly':True}
    info['live_pid']=live[0]
    info['preexisting_pid_threads']=BEFORE
    for bk in op.pages('w'):
        info['books'][bk.name]=[wk.name for wk in bk]
    assert info['books']=={'Evidence':list(tables),'PlotData':active},info['books']
    graphs={g.name:g for g in op.graph_list('p')}
    assert set(graphs)==set(active),list(graphs)
    eb=op.find_book('w','Evidence')
    checked_evidence=0
    bad=[]
    for i,tab in enumerate(tables.values()):
        for j,col in enumerate(zip(*tab.rows)):
            saved=eb[i].to_list(j)
            for r,expected in enumerate(col):
                if expected is None or expected=='':continue
                actual=saved[r] if r<len(saved) else None
                if isinstance(expected,(int,float)):
                    try:ok=math.isclose(float(actual),float(expected),rel_tol=1e-10,abs_tol=1.e-11)
                    except (ValueError,TypeError):ok=False
                else:ok=actual==expected
                if ok:checked_evidence+=1
                else:bad.append((tab.name,j,r, type(actual).__name__,type(expected).__name__))
    print('Evidence cells checked',checked_evidence,'mismatches',len(bad),bad[:12])
    info['nonempty_evidence_cells_read_back']=checked_evidence
    info['evidence_mismatches']=len(bad)
    pb=op.find_book('w','PlotData')
    checked=0
    checked_rgb=0
    display_count=0
    for i,k in enumerate(active):
        for p,ix in zip(PAGES[k].plots,specs[k]):
            for j,expected in enumerate((p.x,p.y)):
                saved=pb[i].to_list(ix+j)
                for r,y in enumerate(expected):
                    if y is not None:
                        assert math.isclose(float(saved[r]),y,rel_tol=1e-10,abs_tol=1e-11),(k,r,y,saved[r])
                        checked+=1
                        if p.role in ('hatch','leader','knockout'):display_count+=1
            if p.colors:
                colors=pb[i].to_list(ix+2)
                assert [int(v) for v in colors[:len(p.colors)]]==[number_color(c) for c in p.colors]
                checked_rgb+=len(p.colors)
        info['graphs'].append(inspect_graph(graphs[k],PAGES[k]))
    info['native_color_codes_checked']=checked_rgb
    info['decoration_coordinates_read_back']=display_count
    info['other_coordinates_read_back']=checked-display_count
    info['native_plot_coordinates_read_back']=checked
    if not sys.argv[1:]:
        assert not bad,bad[:6]
        shutil.copyfile(f,OUT/OPJU)
        assert sha(OUT/OPJU)==info['sha256']
        jwrite(OUT/'audit'/'origin_project.json',info)
    print('Read back',len(graphs),'pages and',checked,'XY entries')
try:
    op.set_show(False)
    main()
finally:
    op.exit()
    print('op.exit() complete. Check process list after Python exits.')
