"""Measure real Origin-derived plot rectangles in print space before and after file export."""
from pathlib import Path
import sys,math
import fitz
from guard import WORK,jwrite
from evidence import FIG
from panels import PAGES,GROUPS,OFFSETS,SIDE
SKILL=Path.home()/'.codex/skills/nature-figure/scripts'
sys.path.insert(0,str(SKILL))
import audit_panel_alignment as aa
def bounds_of_frame(page,r):
    x,y,x1,y1=r['rect_pt']
    strokes=[d for d in page.get_drawings() if d['type']=='s' and d['color']==(0.,0.,0.) and abs(d['width']-r['width_pt'])<.002]
    results=[]
    for edge in [(x,y,x1,y),(x,y1,x1,y1),(x,y,x,y1),(x1,y,x1,y1)]:
        candidates=[s for s in strokes if max(abs(a-b) for a,b in zip(s['rect'],edge))<.02]
        assert len(candidates)==1,(edge,len(candidates))
        results.append(list(candidates[0]['rect']))
    u,l,p,q=results
    return [p[0],u[1],q[0],l[1]]
def measure(page,name,frames,labels):
    code=next(k for k,v in FIG.items() if v==name)
    assert list(frames)==GROUPS[code]
    w,h=page.rect.width,page.rect.height
    panels=[]
    boxes={}
    rows=sorted(set(OFFSETS[k][1] for k in frames))
    for key,rec in frames.items():
        b=PAGES[key]
        x,y,u,v=boxes[key]=bounds_of_frame(page,rec)
        row=rows.index(OFFSETS[key][1])
        col=0 if code=='55' else round(OFFSETS[key][0]/SIDE)
        span=2 if b.w>SIDE else 1
        panel=dict(id=key,bbox_pt=[x,h-v,u,h-y],grid_id='origin',row_start=row,row_stop=row+1,col_start=col,col_stop=col+span)
        txt=next(l for l in labels if l['text']=='('+b.tag+')' and (l['group']==key or code=='55'))
        r=txt['bbox']
        panel['panel_label_anchor_pt']=[r[0],h-(r[1]+r[3])/2]
        panels.append(panel)
    manifest=dict(schema_version=1,backend='Origin 2024 + Python vector composition',figure={'width_pt':w,'height_pt':h},panels=panels)
    test=aa.audit_layout_manifest(manifest,tolerance_pt=1.5,gutter_tolerance_pt=1.5,require_panel_labels=True)
    assert aa.exit_code(test,strict=True)==0,(code,test.get('errors'),test.get('findings'))
    def delta(vs):return max(vs)-min(vs)
    deviations=[]
    for field,dim in [('row_start',1),('col_start',0)]:
        groups={}
        for p in panels:groups.setdefault((p[field],p[field.replace('start','stop')]),[]).append(p)
        for group in groups.values():
            if len(group)<2:continue
            for coord in [dim,dim+2]:deviations.append(delta([p['bbox_pt'][coord] for p in group]))
            deviations.append(delta([p['panel_label_anchor_pt'][dim] for p in group]))
    for key,dim in [('col_start',0),('col_stop',2),('row_start',3),('row_stop',1)]:
        for idx in {p[key] for p in panels}:
            deviations.append(delta([p['bbox_pt'][dim] for p in panels if p[key]==idx]))
    assert max(deviations)<=1.5
    return dict(verdict=test['verdict'],summary=test['summary'],measured_rectangles_pt=boxes,
                panel_label_anchors_pt={p['id']:p['panel_label_anchor_pt'] for p in panels},
                maximum_shared_edge_or_anchor_error_pt=round(max(deviations),6),tolerance_pt=1.5,findings=test['findings'])
def preflight(plate,name):
    report=measure(plate.page,name,plate.rectangles,plate.labels)
    jwrite(WORK/(name+'.alignment.json'),report)

