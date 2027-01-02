"""Typeset Origin vector paths at final size. PDF and SVG share coordinates, embedded fonts and live text."""
from __future__ import annotations
import base64
import hashlib
import io
import json
import logging
from importlib.util import find_spec
import evidence as ev
from panels import OFFSETS,HEIGHT
import math
import os
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape,quoteattr
from itertools import groupby
import fitz
import numpy as np
from PIL import Image,PngImagePlugin
from fontTools.ttLib import TTFont
from fontTools import subset
from evidence import OUT,ROOT,WORK,FIG,TITLE,jwrite,sha
from runpy import run_path
find_vendor_markers=run_path(str(ROOT/'IntelligentDesignEngine/deep_span/l4_delivery/schema.py'))['find_vendor_markers']
from panels import (PALETTE,BLACK,WHITE,BLUE,GREEN,ICE,RED,PURPLE,hatch_segments,Chart,PAGES,GROUPS,
                    values,tick_lab,W,H,AXIS,SIDE)

NATIVE=WORK/'native'
CHECK=OUT/'audit'
PREVIEW=WORK/'preview'

logging.getLogger('fontTools.subset').setLevel(logging.ERROR)
logging.getLogger('fontTools.ttLib.tables._p_o_s_t').setLevel(logging.ERROR)
FONTDIR=Path(os.environ['WINDIR'])/'Fonts'
FACES={'ZH':'simsun.ttc','EN':'times.ttf','BD':'timesbd.ttf','IT':'timesi.ttf'}
FAMILY={'ZH':'SimSun','EN':'Times New Roman','BD':'Times New Roman','IT':'Times New Roman'}
STIXDIR=Path(find_spec('matplotlib').origin).parent/'mpl-data/fonts/ttf'
FACES['ST']=STIXDIR/'STIXGeneral.ttf'
FAMILY['ST']='STIXGeneral'
FONTS={k:TTFont(FONTDIR/name,fontNumber=0,lazy=True) for k,name in FACES.items()}
CMAP={k:f.getBestCmap() for k,f in FONTS.items()}
ADV={k:f['hmtx'].metrics for k,f in FONTS.items()}
UNITS={k:f['head'].unitsPerEm for k,f in FONTS.items()}

def rgb(c):
    return tuple(x/255 for x in bytes.fromhex(c.lstrip('#'))) if c else None

def palette(u):
    if u is None:return None
    c=min(PALETTE,key=lambda v:sum((x-y)**2 for x,y in zip(rgb(v),u)))
    assert max(abs(x-y) for x,y in zip(rgb(c),u))<.012,(c,u)
    return c

def choose(char,bold=False,ital=False):
    if char in 'λνΔα≈≥≤×±→↑↓−<>=':k='ST'
    elif ord(char)>=0x2e80:k='ZH'
    else:k='BD' if bold else 'IT' if ital else 'EN'
    assert ord(char) in CMAP[k],(char,k)
    return k

def runs(s,bold=False,ital=False):
    return [(k,''.join(group)) for k,group in groupby(s,lambda c:choose(c,bold,ital))]

def runw(s,k,fs):
    return sum(ADV[k][CMAP[k][ord(c)]][0] for c in s)*fs/UNITS[k]

def tw(s,fs,bold=False,ital=False):
    return sum(runw(a,k,fs) for k,a in runs(s,bold,ital))

@lru_cache(maxsize=128)
def embed(k,chars):
    ff=TTFont(FONTDIR/FACES[k],fontNumber=0,recalcTimestamp=False)
    opts=subset.Options()
    opts.retain_gids=True
    opts.layout_features=[]
    opts.notdef_outline=True
    opts.hinting=True
    opts.name_IDs=[1,2,4,6]
    opts.name_languages=[0x409]
    ss=subset.Subsetter(options=opts)
    ss.populate(text=chars)
    ss.subset(ff)
    buf=io.BytesIO()
    ff.save(buf)
    return buf.getvalue()

@lru_cache(maxsize=64)
def bundled_face(k,chars):
    # The same per-figure document font subsets as the PDF, in a compact SVG resource.
    ff=TTFont(io.BytesIO(embed(k,chars)),recalcTimestamp=False)
    assert ff['OS/2'].fsType in (0,8)
    ff.flavor='woff'
    stream=io.BytesIO()
    ff.save(stream)
    font_data=base64.b64encode(stream.getvalue()).decode('ascii')
    weight=700 if k=='BD' else 400
    style='italic' if k=='IT' else 'normal'
    return ('@font-face{font-family:"'+FAMILY[k]+'";font-weight:'+str(weight)+';font-style:'+style+
            ';src:url("data:font/woff;base64,'+font_data+'") format("woff");}')

def n(value):return ('%.5f'%value).rstrip('0').rstrip('.') or '0'
def pp(p):return ' '.join(n(x) for x in p)
def css(col,fill,lw,dashes):
    text=f'fill="{fill or "none"}" stroke="{col or "none"}" stroke-width="{n(lw)}" stroke-linejoin="round" stroke-linecap="butt"'
    if dashes:text+=f' stroke-dasharray="{pp(dashes)}"'
    return text

class Plate:
    def __init__(self,width,height,title):
        self.w,self.h=width,height
        self.title=title
        self.pdf=fitz.open()
        self.page=self.pdf.new_page(width=width,height=height)
        self.pdf.set_metadata(dict(title=title,author='论文配图',subject='engineering_release: false',keywords='engineering_release: false'))
        self.svg=[]
        self.texts=[]
        self.glyphs=defaultdict(set)
        self.rectangles={}
        self.source_geometry={}
        self.pictures=[]
        self.highlights=[]
        self.dimensions=[]
        self.role='main'
        self.labels=[]
        self.svg.append(f'<rect id="paper" x="0" y="0" width="{n(width)}" height="{n(height)}" fill="white"/>')
    def group(self,name):
        self.svg.append(f'<g id="{name}">')
    def end(self):
        self.svg.append('</g>')
    def path(self,steps,color=BLACK,fill=None,lw=.9,closed=False,dash=None):
        shape=self.page.new_shape()
        pieces=[]
        cur=None
        for kind,pts in steps:
            if kind=='l' or kind=='c':
                if cur is None or math.dist(cur,pts[0])>.002:pieces.append('M'+pp(pts[0]))
                if kind=='l':
                    pieces.append('L'+pp(pts[1]));shape.draw_line(*pts)
                else:
                    pieces.append('C'+' '.join(pp(a) for a in pts[1:]));shape.draw_bezier(*pts)
                cur=pts[-1]
            elif kind=='re':
                x,y,x1,y1=pts
                pieces.append(f'M{n(x)} {n(y)} H{n(x1)} V{n(y1)} H{n(x)} Z')
                shape.draw_rect(fitz.Rect(*pts))
                cur=None
            else:raise ValueError(kind)
        if closed:pieces.append('Z')
        dashstr='['+pp(dash)+'] 0' if dash else None
        shape.finish(width=lw,color=rgb(color),fill=rgb(fill),lineJoin=1,closePath=closed,dashes=dashstr)
        shape.commit()
        self.svg.append(f'<path d="{" ".join(pieces)}" {css(color,fill,lw,dash)}/>')
    def line(self,pts,c=BLACK,lw=.85,dash=None):
        self.path([('l',(a,b)) for a,b in zip(pts,pts[1:])],c,None,lw,False,dash)
    def poly(self,pts,c=None,fill=BLUE,lw=.8):
        self.path([('l',(a,b)) for a,b in zip(pts,pts[1:])],c,fill,lw,True)
    def box(self,x,y,w,h,c=BLACK,fill=None,lw=.85):
        self.path([('re',(x,y,x+w,y+h))],c,fill,lw,True)
    def circle(self,x,y,r,stroke=None,fill=BLACK,lw=.5):
        self.page.draw_circle((x,y),r,color=rgb(stroke),fill=rgb(fill),width=lw)
        self.svg.append(f'<circle cx="{n(x)}" cy="{n(y)}" r="{n(r)}" {css(stroke,fill,lw,None)}/>')
    def marker(self,x,y,sy,c,r=2.4):
        if sy==1:self.box(x-r,y-r,r*2,r*2,None,c)
        elif sy==2:self.circle(x,y,r,fill=c)
        elif sy in [3,4]:
            h=1 if sy==3 else -1
            self.poly([(x-r*1.12,y+h*r*.91),(x+r*1.12,y+h*r*.91),(x,y-h*r*1.12)],fill=c)
        elif sy==5:self.poly([(x-r,y),(x,y+r),(x+r,y),(x,y-r)],fill=c)
    def arrow(self,pts,c=BLUE,lw=1.2,head=4.5,dash=None):
        a,b=pts[-2:]
        length=math.dist(a,b)
        ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
        end=(b[0]-ux*head,b[1]-uy*head)
        self.line(pts[:-1]+[(end[0]+ux*.5,end[1]+uy*.5)],c,lw,dash)
        self.poly([b,(end[0]-uy*head*.5,end[1]+ux*head*.5),(end[0]+uy*head*.5,end[1]-ux*head*.5)],fill=c)
    def text(self,x,y,s,fs=8.,color=BLACK,align='center',angle=0,bold=False,ital=False):
        if not s:return
        s=str(s)
        assert angle in (0,90)
        w=tw(s,fs,bold,ital)
        offset={'center':-w/2,'left':0.,'right':-w}[align]
        box=([x+offset,y-fs*.53,x+offset+w,y+fs*.53] if not angle
             else [x-fs*.53,y-offset-w,x+fs*.53,y-offset])
        self.labels.append({'group':self.role,'text':s,'bbox':box,'size':fs,'direction':angle})
        # Latin capitals and CJK ideographs share a visual centre.
        for k,part in runs(s,bold,ital):
            self.glyphs[k].update(part)
            base=(.357 if k=='ZH' else .326)*fs
            a,b=(x+offset,y+base) if not angle else (x+base,y-offset)
            self.texts.append((a,b,part,fs,color,angle,k))
            rot=f' transform="matrix(0 -1 1 0 {n(a-b)} {n(a+b)})"' if angle else ''
            weight=' font-weight="bold"' if k=='BD' else ''
            italic=' font-style="italic"' if k=='IT' else ''
            sw=runw(part,k,fs)
            self.svg.append(f'<text x="{n(a)}" y="{n(b)}" fill="{color}" font-family="{FAMILY[k]}" font-size="{n(fs)}" xml:space="preserve" textLength="{n(sw)}" lengthAdjust="spacingAndGlyphs"{weight}{italic}{rot}>{escape(part)}</text>')
            offset+=sw
    def photo(self,view,rect,crop):
        name=Path(view['file'])
        with Image.open(name) as full:
            assert tuple(full.size)==tuple(view['px'])
            img=full.convert('RGB').crop(crop)
        buff=io.BytesIO()
        img.save(buff,format='PNG',compress_level=7)
        x0,y0,x1,y1=rect
        scale=min((x1-x0)/img.width,(y1-y0)/img.height)
        w,h=img.width*scale,img.height*scale
        x,y=(x0+x1-w)/2,(y0+y1-h)/2
        self.page.insert_image(fitz.Rect(x,y,x+w,y+h),stream=buff.getvalue(),keep_proportion=True)
        pixels=hashlib.sha256(img.tobytes()).hexdigest()
        href=base64.b64encode(buff.getvalue()).decode('ascii')
        self.svg.append(f'<image id="{name.stem}" x="{n(x)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" xlink:href="data:image/png;base64,{href}"/>')
        self.pictures.append(dict(name=name.name,source_sha256=sha(name),original_px=list(view['px']),crop_px=crop,
                                  rgb_sha256=pixels,rect_pt=[x,y,x+w,y+h],effective_ppi=72/scale))
    def write_svg(self,path):
        path.parent.mkdir(parents=True,exist_ok=True)
        header=('<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{n(self.w*25.4/72)}mm" height="{n(self.h*25.4/72)}mm" viewBox="0 0 {n(self.w)} {n(self.h)}">\n'
                f'<title>{escape(self.title)}</title>\n<metadata>engineering_release: false</metadata>\n')
        faces='\n'.join(bundled_face(k,''.join(sorted(ch))) for k,ch in self.glyphs.items())
        header+='<defs><style type="text/css">\n'+faces+'\n</style></defs>\n'
        path.with_suffix('.svg').write_text(header+'\n'.join(self.svg)+'\n</svg>\n',encoding='utf-8',newline='\n')
        if self.pictures:
            vec=OUT/'layers'/(path.stem+'_vector.svg')
            vec.parent.mkdir(exist_ok=True)
            vec.write_text(header+'\n'.join(a for a in self.svg if not a.startswith('<image '))+'\n</svg>\n',encoding='utf-8',newline='\n')
    def write(self,path,svg=False):
        path.parent.mkdir(parents=True,exist_ok=True)
        for k,g in self.glyphs.items():
            buf=embed(k,''.join(sorted(g)))
            self.page.insert_font(fontname='T'+k,fontbuffer=buf,set_simple=False)
        for x,y,text,fs,color,angle,k in self.texts:
            ret=self.page.insert_text((x,y),text,fontname='T'+k,fontsize=fs,rotate=angle,color=rgb(color),overlay=True)
            assert ret==1,(text,x,y)
        from layout_gate import preflight
        preflight(self,path.stem)
        pdf=path.with_suffix('.pdf')
        self.pdf.save(pdf,garbage=4,deflate=True,deflate_fonts=True,clean=True)
        self.pdf.close()
        if find_vendor_markers(pdf.read_bytes().decode('utf-8','ignore')):
            # Incidental ASCII inside a compressed stream is removed by storing
            # that stream uncompressed. Its decoded bytes must be identical.
            with fitz.open(pdf) as doc:
                same={}
                for ix in range(1,doc.xref_length()):
                    if doc.xref_is_stream(ix) and find_vendor_markers(doc.xref_stream_raw(ix).decode('utf-8','ignore')):
                        same[ix]=doc.xref_stream(ix)
                        doc.update_stream(ix,same[ix],compress=False)
                repacked=doc.tobytes(garbage=0)
            with fitz.open(stream=repacked,filetype='pdf') as test:
                assert same and all(test.xref_stream(i)==v for i,v in same.items())
            assert not find_vendor_markers(repacked.decode('utf-8','ignore'))
            pdf.write_bytes(repacked)
        if svg:self.write_svg(path if self.pictures else OUT/"vectors"/path.name)
        page=fitz.open(pdf)[0]
        png=path.with_suffix('.png')
        pix=page.get_pixmap(dpi=600,alpha=False)
        rendered=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        del pix
        metadata=PngImagePlugin.PngInfo()
        metadata.add_text('engineering_release','false')
        metadata.add_itxt('Title',self.title)
        metadata.add_text('Description','engineering_release: false')
        for level in (6,7,8,9,5,4,3):
            rendered.save(png,dpi=(600,600),pnginfo=metadata,compress_level=level)
            if not find_vendor_markers(png.read_bytes().decode('utf-8','ignore')):break
        else:raise ValueError('PNG compressed stream marker')
        with Image.open(png) as verify:
            assert hashlib.sha256(verify.tobytes()).digest()==hashlib.sha256(rendered.tobytes()).digest()
        # Small ephemeral inspection copy. The saved PNG is the full-resolution raster.
        PREVIEW.mkdir(parents=True,exist_ok=True)
        rendered.thumbnail((1188,1900),Image.Resampling.LANCZOS)
        rendered.save(PREVIEW/(path.stem+'.png'))
        rendered.close()
        rec=dict(engineering_release=False,filename=path.stem,dimensions_pt=[self.w,self.h],png=list(Image.open(png).size),
                 frames=self.rectangles,labels=self.labels,origin=self.source_geometry,images=self.pictures,dimensions=self.dimensions,highlights=self.highlights)
        if hasattr(self,'web_locator'):rec['web_locator']=self.web_locator
        jwrite(WORK/(path.stem+'.layout.json'),rec)
        print(path.stem,rec['png'],'px',len(self.labels),'labels')
        return rec


def bounds(d):
    r=d['rect']
    return r.width,r.height

def data_paths(path,b):
    p=fitz.open(path)[0]
    raw=p.get_drawings(extended=True)
    scopes=[]
    outside=[]
    clip=None
    rect=None
    for u in raw:
        if u['type']=='group':continue
        if u['type']=='clip':
            r=u['scissor']
            if r.x0>5:
                if rect is None:rect=r
                assert max(abs(a-b) for a,b in zip(r,rect))<.5
                clip=[]
                scopes.append(clip)
            else:clip=None
        elif clip is not None:clip.append(u)
        else:outside.append(u)
    assert rect is not None and len(scopes)==len(b.plots),(b.id,len(scopes),len(b.plots))
    xfr=[t for t in outside if t['type']=='s' and abs(t['rect'].width-rect.width)<.66 and t['rect'].height<.1]
    yfr=[t for t in outside if t['type']=='s' and abs(t['rect'].height-rect.height)<.66 and t['rect'].width<.1]
    assert len(xfr)==len(yfr)==2,b.id
    assert all(palette(t['color'])==BLACK for t in xfr+yfr)
    fr=fitz.Rect(min(q['rect'].x0 for q in yfr),min(q['rect'].y0 for q in xfr),
                 max(q['rect'].x0 for q in yfr),max(q['rect'].y0 for q in xfr))
    sx,sy=b.pw/fr.width,b.ph/fr.height
    ticks=defaultdict(list)
    for item in outside:
        z=item['rect'];w,h=bounds(item)
        if item['type']!='s' or len(item['items'])!=1 or item['items'][0][0]!='l':continue
        if w<.1 and 1.<h*sy<6.0 and fr.x0+.5<z.x0<fr.x1-.5:
            if abs(z.y0-fr.y0)<.5:ticks['top'].append(item)
            elif abs(z.y1-fr.y1)<.5:ticks['bottom'].append(item)
        if h<.1 and 1.<w*sx<6.0 and fr.y0+.5<z.y0<fr.y1-.5:
            if abs(z.x0-fr.x0)<.5:ticks['left'].append(item)
            elif abs(z.x1-fr.x1)<.5:ticks['right'].append(item)
    for nm in ('top','bottom','left','right'):
        lim=b.xlim if nm in ('top','bottom') else b.rlim if nm=='right' and b.rlim else b.ylim
        expected=[v for v in values(lim,b.ylog and nm in ('left','right')) if lim[0]<v<lim[1]]
        assert len(ticks[nm])==len(expected),(b.id,nm,len(ticks[nm]),expected)
        assert all(palette(t['color'])==BLACK for t in ticks[nm]),(b.id,nm)
    for t in xfr+yfr:
        assert .8<=t['width']*sx<=1.5,(b.id,t['width']*sx)
    return fr,scopes,xfr+yfr,ticks

def native(plate,b,ox,oy):
    path=NATIVE/(b.id+'.pdf')
    frame,plots,box,ticks=data_paths(path,b)
    sx=b.pw/frame.width
    sy=b.ph/frame.height
    def xy(q):
        return (ox+b.left+(q[0]-frame.x0)*sx,oy+b.top+(q[1]-frame.y0)*sy)
    joins=[]
    def copy_shape(d,axis=None,spec=None):
        kind=d['type']
        fill=palette(d.get('fill'))
        line=palette(d.get('color'))
        lw=d['width']*sx if d.get('width') else .4
        if axis:lw=.91 if axis=='frame' else .72
        if spec and spec.kind=='column':
            if fill:
                if d['rect'].height*sy<.65:
                    # Do not let the border swallow a sub-point column.
                    line=None;lw=0.
                else:
                    line=BLUE if fill==ICE else fill
                    lw=.28 if fill==ICE else .15
            elif line==BLACK:line=BLUE;lw=.20
        if spec and spec.role=='open':
            assert fill==WHITE and line==spec.color
            lw=.32
        if spec and spec.role=='hatch':lw=.51
        if spec and spec.role=='mean':lw=.38
        if spec and spec.role=='reference':lw=.78
        if spec and spec.role=='leader':lw=.58
        if spec and spec.role=='knockout':lw=1.62
        if spec and spec.role=='interval':lw=.67
        if spec and spec.kind in ('line','series') and spec.role=='observation' and d['type']=='s':lw=spec.width
        steps=[]
        for u in d['items']:
            if u[0]=='re':
                r=u[1]
                p1=xy(r.tl)
                p2=xy(r.br)
                if spec and spec.kind=='column' and fill and 0<r.height*sy<.65:
                    # Restore the exact data-to-axis height for sub-point columns.
                    # Origin's export rounds the base and endpoint independently.
                    cx=(p1[0]+p2[0])/2
                    i=min(range(len(spec.x)),key=lambda i:abs(ox+b.fx(spec.x[i])-cx))
                    assert not b.ylog and abs(ox+b.fx(spec.x[i])-cx)<.10
                    dy=b.fy(spec.y[i])-b.fy(0)
                    assert abs(abs(dy)-(p2[1]-p1[1]))<.05
                    if dy>=0:p2=(p2[0],p1[1]+dy)
                    else:p1=(p1[0],p2[1]+dy)
                steps.append(('re',(*p1,*p2)))
            elif u[0] in ('l','c'):
                steps.append((u[0],tuple(xy(p) for p in u[1:])))
            else:raise ValueError(u[0])
        if spec and b.id=='P55A' and spec.kind=='series' and kind=='s' and d['rect'].width*sx<.30:
            # For these closely spaced measured nodes Origin clipped the horizontal
            # join to a tiny tilted stroke. Retain both native marker centres and
            # restore only the horizontal join, leaving air either side of it.
            assert len(steps)==1 and steps[0][0]=='l'
            a,c=steps[0][1]
            centres=[(xy((q['rect'].tl+q['rect'].br)*.5),(q['rect'].width+q['width'])*sx/2)
                     for q in source if q['type']=='fs']
            assert len(centres)==len(spec.x)
            mid=(a[0]+c[0])*.5
            j,= [k for k in range(len(centres)-1) if centres[k][0][0]<mid<centres[k+1][0][0]]
            (p,r0),(q,r1)=centres[j:j+2]
            assert abs(spec.y[j]-spec.y[j+1])<1e-8 and abs(p[1]-q[1])<.10
            y=(p[1]+q[1])/2
            x0,x1=p[0]+r0+.32,q[0]-r1-.32
            assert .75<x1-x0<1.1 and abs(y-oy-b.fy(spec.y[j]))<.10
            steps=[('l',((x0,y),(x1,y)))]
            joins.append(dict(action='restore level join between native symbols',nodes=[j+1,j+2],
                              raw_length_pt=math.dist(a,c),printed_length_pt=x1-x0,position_pt=[x0,x1,y],
                              measured_height_mm=spec.y[j:j+2],marker_shift_pt=0))
        if axis=='tick':
            # Origin quantizes tick lengths for different templates. Keep its native
            # origin and direction, then set a common length in print coordinates.
            assert len(steps)==1 and steps[0][0]=='l'
            start,end=steps[0][1]
            length=math.dist(start,end)
            assert 2.0<length<4.0
            end=tuple(u+(v-u)*3.15/length for u,v in zip(start,end))
            steps=[('l',(start,end))]
        assert not d.get('dashes') or d.get('dashes')=='[] 0'
        close=bool(d.get('closePath')) or kind=='fs'
        if spec and spec.role=='open' and spec.marker==1:
            # Inset the ice-blue square stroke within a narrow dark keyline.
            centre=xy((d['rect'].tl+d['rect'].br)*.5)
            def adjust(pt):return tuple(a+(b-a)*.76 for a,b in zip(centre,pt))
            steps=[(m,(*adjust(ps[:2]),*adjust(ps[2:])) if m=='re' else tuple(adjust(p) for p in ps)) for m,ps in steps]
            plate.path(steps,BLUE,WHITE,.45,closed=close)
            fill=None;lw=.204
        plate.path(steps,line,fill,lw,closed=close)
    plate.group('native_'+b.id)
    for i,(spec,source) in enumerate(zip(sorted(b.plots,key=lambda q:q.right),plots,strict=True)):
        plate.group(f'{b.id}_{spec.role}_{i}')
        for d in source:copy_shape(d,spec=spec)
        plate.end()
    for d in box:copy_shape(d,'frame')
    for lst in ticks.values():
        for d in lst:copy_shape(d,'tick')
    plate.end()
    r=[ox+b.left,oy+b.top,ox+b.right,oy+b.bottom]
    tick_pos={k:[xy(t['rect'].tl)[0 if k in ['top','bottom'] else 1] for t in lst] for k,lst in ticks.items()}
    plate.rectangles[b.id]={'rect_pt':r,'ticks':tick_pos,'width_pt':.91,'tick_length_pt':3.15}
    plate.source_geometry[b.id]=dict(native_pdf_sha256=sha(path),native_png_sha256=sha(path.with_suffix('.png')),
         frame_native_pt=list(frame),native_frame_scaled_pt=[d['width']*sx for d in box],
         join_corrections=joins,geometry_per_series=[len(s) for s in plots],ticks_in={k:len(v) for k,v in ticks.items()},
         png_px=list(Image.open(path.with_suffix('.png')).size),png_dpi=Image.open(path.with_suffix('.png')).info.get('dpi'))

def legend(plate,b,ox,oy):
    fs=7.45 if b.w<300 else 8.6
    fs=b.legend_fs
    gap=9.1 if b.w<300 else 20.
    wh=[(12.2 if k.startswith('line') or k.startswith('dash') else 8.3)+3.0+tw(title,fs) for k,_,title in b.legend]
    total=sum(wh)+gap*(len(wh)-1)
    x=ox+b.cx-total*.5
    y=oy+b.legend_y
    for (kind,c,label),w in zip(b.legend,wh):
        sym=12.2 if kind.startswith('line') or kind.startswith('dash') else 8.3
        mid=x+sym*.5
        if kind=='box':plate.box(x,y-2.6,sym,5.2,BLUE if c==ICE else c,c,.32)
        elif kind=='hatch':
            plate.box(x,y-2.6,sym,5.2,c,c,.17)
            for a,z in hatch_segments(mid,y-2.6,y+2.6,sym,-1,2.55,.22):plate.line([a,z],ICE,.52)
        elif kind=='error':
            for dy in [-3.9,3.9]:plate.line([(mid-2.4,y+dy),(mid+2.4,y+dy)],c,.67)
            plate.line([(mid,y-3.9),(mid,y+3.9)],c,.67)
        elif kind.startswith('line') or kind.startswith('dash'):
            dashed=kind.startswith('dash')
            plate.line([(x,y),(x+sym,y)],c,.9,[3,1.8] if dashed else None)
            if kind[-1].isdigit():plate.marker(mid,y,int(kind[-1]),c,2.12)
        elif kind.startswith('open'):
            r=1.88
            if kind[-1]=='2':plate.circle(mid,y,r,c,WHITE,.76)
            elif kind[-1]=='1':
                plate.box(mid-r,y-r,2*r,2*r,BLUE,WHITE,1.0)
                plate.box(mid-r,y-r,2*r,2*r,c,None,.50)
            elif kind[-1]=='4':
                plate.poly([(mid-r*1.16,y-r*.9),(mid+r*1.16,y-r*.9),(mid,y+r*1.12)],c,WHITE,.73)
        elif kind.startswith('dot'):plate.marker(mid,y,int(kind[-1]),c,2.28)
        else:raise ValueError(kind)
        plate.text(x+sym+3,y,label,fs,align='left')
        x+=w+gap

def panel(plate,b,ox=0,oy=0,heading=True):
    plate.role=b.id
    plate.group('panel_'+b.id)
    native(plate,b,ox,oy)
    if heading:
        plate.text(ox+7.1,oy+10.7,'('+b.tag+')',10.3,BLACK,'left',bold=True)
        plate.text(ox+b.cx,oy+10.7,b.heading,b.title_fs,BLACK)
    for x,y,k,c,title,fs in b.custom_keys:
        mid=ox+x-tw(title,fs)*.5-3.
        plate.marker(mid,oy+y,int(k[-1]),c,2.3)
        plate.text(mid+6.,oy+y,title,fs,align='left')
    if b.legend:legend(plate,b,ox,oy)
    for xi,x in enumerate(values(b.xlim)):
        text=b.xlabels[xi] if b.xlabels else tick_lab(x)
        plate.text(ox+b.fx(x),oy+b.bottom+9.4,text,b.xtick)
    for right in [False,True] if b.rlim else [False]:
        step=b.rlim if right else b.ylim
        for y in values(step,b.ylog):
            x=ox+b.right+4.3 if right else ox+b.left-4.3
            plate.text(x,oy+b.fy(y,right),tick_lab(y,b.ydec),b.tick,align='left' if right else 'right')
    if b.ylabel:plate.text(ox+7.7,oy+b.cy,b.ylabel,AXIS,angle=90)
    if b.rlabel:plate.text(ox+b.w-7.7,oy+b.cy,b.rlabel,AXIS,angle=90)
    if b.xlabel:plate.text(ox+b.cx,oy+b.bottom+25.5,b.xlabel,AXIS)
    for x,y,s,fs,c,align,ang,bold in b.notes:
        plate.text(ox+x,oy+y,s,fs,c,align,ang,bold)
    plate.end()


def compose(code):
    project=ev.load(CHECK/'origin_project.json')
    assert project['sha256']==sha(OUT/ev.OPJU)
    assert project['xy_hash']==ev.digest({k:[(s.x,s.y) for s in b.plots] for k,b in PAGES.items()})
    p=Plate(W,HEIGHT[code],TITLE[code])
    if code=='55':
        from composite import artwork
        artwork(p,panel)
    else:
        for k in GROUPS[code]:panel(p,PAGES[k],*OFFSETS[k])
    p.write(OUT/FIG[code],svg=True)
if __name__=='__main__':
    for code in sys.argv[1:] or FIG:compose(code)

