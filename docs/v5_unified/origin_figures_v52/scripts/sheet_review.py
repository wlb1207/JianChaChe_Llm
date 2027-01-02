"""Review workbook XML values and style metrics. Does not automate a spreadsheet application."""
from pathlib import Path
import json,sys,math,os,re
from guard import OUT,WORK,AUDIT,load,jwrite,sha
source=next(OUT.glob('*.xlsx'))
intermediate=WORK/'sheet_cells.json'
def extract():
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter as letter
    book=load_workbook(source,data_only=True)
    entries=[]
    for w in book:
        cells=[]
        merge={(r.min_row,r.min_col):r.max_col for r in w.merged_cells.ranges}
        widths=[w.column_dimensions[letter(j)].width for j in range(1,w.max_column+1)]
        heights=[w.row_dimensions[i].height for i in range(1,w.max_row+1)]
        assert all(heights) and all(widths)
        for row in w.iter_rows():
            for c in row:
                if c.value is None:continue
                txt=str(c.value)
                if type(c.value) in (float,int):
                    code=c.number_format
                    if 'E+' in code:txt=f'{c.value:.6E}'
                    elif code and '.' in code:txt=format(c.value,(',' if ',' in code else '')+'.'+str(len(code.split('.')[1]))+'f')
                    elif code=='#,##0':txt=f'{c.value:,}'
                bg=c.fill.fgColor.rgb
                assert c.font.name in ('SimSun','Times New Roman') and c.font.sz>=10
                cells.append([c.row,c.column,merge.get((c.row,c.column),c.column),txt,c.font.name,
                    c.font.sz,bool(c.font.bold),c.font.color.rgb[-6:],bg[-6:],c.alignment.horizontal,c.alignment.indent,
                    c.alignment.wrap_text,bool(c.hyperlink)])
        entries.append(dict(name=w.title,widths=widths,heights=heights,cells=cells))
    jwrite(intermediate,dict(entries=entries))
def check():
    from PIL import Image,ImageDraw,ImageFont
    import functools
    fontpath=Path(os.environ['WINDIR'])/'Fonts'
    @functools.lru_cache(None)
    def face(n,s,b):
        return ImageFont.truetype(str(fontpath/('simsun.ttc' if n=='SimSun' else 'timesbd.ttf' if b else 'times.ttf')),round(s*96/72))
    def lines(txt,font,room):
        if font.getlength(txt)<=room:return [txt]
        out=['']
        for c in txt:
            if font.getlength(out[-1]+c)>room:out.append('')
            out[-1]+=c
        return out
    checks=[]
    errors=[]
    target=WORK/'sheet_views'
    target.mkdir(exist_ok=True)
    for z,w in enumerate(load(intermediate)['entries']):
        xs=[0]
        ys=[0]
        for q in w['widths']:xs.append(xs[-1]+math.floor(q*7+5))
        for q in w['heights']:ys.append(ys[-1]+math.floor(q*96/72))
        height=ys[min(8,len(ys)-1)]
        im=Image.new('RGB',(xs[-1],height),'white')
        g=ImageDraw.Draw(im)
        n_links=0
        for i,j,k,txt,fn,pt,bold,fg,bg,align,indent,wrap,link in w['cells']:
            x0,y0,x1,y1=xs[j-1],ys[i-1],xs[k],ys[i]
            ft=face(fn,pt,bold)
            pad=int(indent*11)+4
            room=x1-x0-pad-4
            textlines=lines(txt,ft,room) if wrap else [txt]
            step=round(pt*96/72)+3
            top=(y0+y1-len(textlines)*step)/2
            if top<y0 or any(ft.getlength(t)>room+1 for t in textlines):
                errors.append([w['name'],i,j,len(txt),len(textlines),y1-y0])
            n_links+=int(link)
            if y0>=height:continue
            g.rectangle((x0,y0,x1,y1),fill='#'+bg)
            for ix,line in enumerate(textlines):
                tx=x0+pad if align=='left' else (x1+x0)/2 if align=='center' else x1-pad
                g.text((tx,top+(ix+.5)*step),line,font=ft,anchor={'left':'lm','center':'mm','right':'rm'}[align],
                     fill='#'+fg,stroke_width=0)
        im.save(target/(f'{z:02d}.png'))
        checks.append(dict(sheet=w['name'],content_cells=len(w['cells']),links=n_links,minimum_font_pt=min(x[5] for x in w['cells']),
            pixel_width=xs[-1],rows=len(ys)-1,columns=len(xs)-1))
        im.close()
    print('Font-metric checks',len(checks),'sheets',len(errors),'flags',errors[:15])
    assert not errors
    jwrite(AUDIT/'workbook_layout.json',dict(method='Saved XLSX cells, column widths and row heights. Windows typeface metrics at 96 dpi. No live Excel rendering.',
        sha256=sha(source),sheets=checks,cell_count=sum(q['content_cells'] for q in checks),internal_links=sum(q['links'] for q in checks),
        overflow_flags=errors,verdict='PASS'))
if __name__=='__main__':
    if '--extract' in sys.argv:extract()
    else:check()

