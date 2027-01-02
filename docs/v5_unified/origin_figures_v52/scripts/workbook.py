"""Editable, filterable research tables with cached spreadsheet formulas and internal navigation."""
from __future__ import annotations
from copy import copy
from functools import lru_cache
import os,sys
import math
import unicodedata
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter as col
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.dimensions import ColumnDimension
from openpyxl.worksheet.page import PageMargins
from evidence import OUT,WORK,XLSX,tables,source_registry,FIG,TITLE,BY_FIG,sha,jwrite
from panels import PAGES

NAV='索引'
FILES='来源'
BLUE='0F4D92'
GREEN='2A8C82'
SLATE='0F4D92'
BLACK='000000'
ICE='A9C8E2'
LIGHT='FFFFFF'
WHITE='FFFFFF'
formula_cache={}
import ast,operator
def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in 'WFA' else 1 for c in str(s))

@lru_cache(None)
def font(color=BLACK,sz=11,bold=False,western=False,link=False):
    return Font(name='Times New Roman' if western else 'SimSun',size=sz,color=color,bold=bold,
                underline='single' if link else None)

def style(cell,fill=WHITE,ink=BLACK,sz=11,bold=False,pos='left',wrap=True,numeric=False,link=None):
    cell.fill=PatternFill('solid',fgColor=fill)
    cell.font=font(ink,sz,bold,numeric,link is not None)
    cell.alignment=Alignment(horizontal=pos,vertical='center',wrap_text=wrap,indent=1 if pos=='left' else 0)
    if link:
        cell.hyperlink=Hyperlink(ref=cell.coordinate,location=f"'{link}'!A1",display=str(cell.value))

def merged(w,row,i,j,value,bg,fg,sz=11,bold=False,pos='left',link=None):
    if j>i:w.merge_cells(start_row=row,start_column=i,end_row=row,end_column=j)
    c=w.cell(row,i,value)
    style(c,bg,fg,sz,bold,pos,link=link)
    return c

def base(w,n,title,subtitle,widths,color=BLUE):
    w.sheet_view.showGridLines=False
    w.sheet_view.zoomScale=90
    w.sheet_properties.pageSetUpPr.fitToPage=True
    w.sheet_properties.tabColor=color
    w.page_setup.orientation='landscape'
    w.page_setup.paperSize=w.PAPERSIZE_A3
    w.page_setup.fitToWidth=1
    w.page_setup.fitToHeight=0
    w.page_margins=PageMargins(left=.25,right=.25,top=.4,bottom=.4,header=.18,footer=.18)
    w.print_title_rows='1:4'
    for i,sz in enumerate(widths,1):w.column_dimensions[col(i)].width=sz
    merged(w,1,1,n,title,color,WHITE,15,True)
    w.row_dimensions[1].height=30
    merged(w,2,1,n,subtitle,ICE,BLACK,11)
    w.row_dimensions[2].height=max(30,20*math.ceil(width(subtitle)/(.75*sum(widths)))+8)
    w.row_dimensions[3].height=23
    w.row_dimensions[4].height=36
    w.freeze_panes='B5'
    w.oddFooter.left.text='研究验证稿'
    w.oddFooter.right.text='&P / &N'

def putheader(w,heads):
    for j,s in enumerate(heads,1):
        style(w.cell(4,j,s),BLUE,WHITE,11,True,'center')

def formula(tab,j,i):
    t=tables[tab]
    if t.rows[i-5][j-1] is None:return None
    m={
     'Arms':{5:'100*C@/D@'},'Inner':{5:'100*C@/D@'},'InnerLog':{10:'I@-H@'},
     'Attribution':{6:('C@+E@' if i==5 else 'C@+D@+E@'),8:'F@+G@',9:'100*F@/H@',10:'100*G@/H@'},
     'Balanced':{4:'C@-B@'},'FiveAxes':{q:'100*'+col(q-5)+'@/$'+col(q-5)+'$5' for q in range(7,12)},
     'IntentScores':{7:{6:'B@-F@',7:'C@-F@',8:'D@-F@'}.get(i)},
     'GapMin':{9:'G@-H@'},'Obstacles':{8:'F@-G@',10:'H@-I@'},
     'Turns':{9:'100*(D@/$D$5-1)'},'Buckling':{7:'E@+F@',11:'100*(C@/B@-1)'},
     'PairedRoots':{7:'E@/D@',8:'F@/D@',9:'MIN(G@,H@)'},
     'Factory':{5:('C@/D@' if i in (5,6,9) else None)},
     'Sensitivity':{5:'F@/G@',10:'100*(E@/$E$5-1)',11:'100*(I@/$I$5-1)'},
     'Cable':{6:'D@-E@',8:'F@-G@'}}
    q=m.get(tab,{}).get(j)
    return '='+q.replace('@',str(i)) if q else None

def calculate(w,expr):
    # Independent arithmetic evaluator for the restricted set of authored formulas.
    tree=ast.parse(re.sub('[$]','',expr[1:]),mode='eval')
    ops={ast.Sub:operator.sub,ast.Add:operator.add,ast.Mult:operator.mul,ast.Div:operator.truediv}
    def visit(n):
        if isinstance(n,ast.Expression):return visit(n.body)
        if isinstance(n,ast.Constant) and type(n.value) in (int,float):return n.value
        if isinstance(n,ast.Name) and re.fullmatch('[A-Z]+[0-9]+',n.id):return w[n.id].value
        if isinstance(n,ast.BinOp):return ops[type(n.op)](visit(n.left),visit(n.right))
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='MIN':return min(visit(x) for x in n.args)
        raise AssertionError('Unsupported spreadsheet expression')
    return visit(tree)

def fmt(name,j,value,h):
    if isinstance(value,int):return '#,##0'
    if value and abs(value)<.001:return '0.000000E+00'
    if '(%)' in h:return '0.0000'
    if '遗憾' in h or name in ('Regret','Holm'):return '0.000000000'
    return '#,##0.000000'

def data(w,t):
    n=len(t.headers)
    widths=[]
    for j,(h,items) in enumerate(zip(t.headers,zip(*t.rows)),1):
        sw=min(78,max(16,width(h)+5,max((width(s)+6 for s in items if isinstance(s,str)),default=0)))
        # Avoid splitting uppercase decision codes and hexadecimal digests over two lines.
        ids=[s for s in items if isinstance(s,str) and s.isascii() and len(s)>=10 and ' ' not in s]
        if ids:sw=max(sw,min(102,math.ceil(max(len(s)*(1.52 if s.isupper() else 1.23)+6 for s in ids))))
        if any(isinstance(z,float) for z in items):sw=max(sw,19)
        if j==1:sw=max(sw,19)
        widths.append(sw)
    if sum(widths)<108:widths[-1]+=108-sum(widths)
    color=GREEN if t.code in ('52','54') else BLUE
    base(w,n,t.title,t.note or '保留原始记录与有效分母。空白为未记录或不适用。',widths,color)
    merged(w,3,1,1,'返回索引',LIGHT,BLUE,11,False,'center',NAV)
    merged(w,3,2,n,'数据来源  '+t.source+'    ·    查看文件路径与校验值',LIGHT,BLUE,11,False,'left',FILES)
    putheader(w,t.headers)
    for i,row in enumerate(t.rows,5):
        h=21
        for j,(key,val) in enumerate(zip(t.headers,row),1):
            eq=formula(t.name,j,i)
            if eq:
                assert val is not None
                formula_cache.setdefault(w.title,{})[col(j)+str(i)]=val
            c=w.cell(i,j,eq or val)
            isnum=isinstance(val,(int,float)) and not isinstance(val,bool)
            short=isinstance(val,bool) or val is None
            latin=isnum or (isinstance(val,str) and val.isascii()) or isinstance(val,bool)
            style(c,WHITE if i%2 else LIGHT,BLUE if eq else BLACK,11,False,
                  'right' if isnum else 'center' if short else 'left',not isnum,latin)
            if isnum:c.number_format=fmt(t.name,j,val,key)
            if isinstance(val,str):
                h=max(h,math.ceil(width(val)/max(8,(widths[j-1]-3)*.86))*16+6)
                if width(val)>widths[j-1]*.78:h=max(h,40)
        w.row_dimensions[i].height=h
    w.auto_filter.ref=f'A4:{col(n)}{4+len(t.rows)}'
    w.print_area=f'A1:{col(n)}{4+len(t.rows)}'
    w.freeze_panes='C5' if n>=8 else 'B5'

def index(w):
    widths=[22,12,44,33,26,14]
    base(w,6,'V5.2    |    第 4–6 章配图源数据','单击工作表名可跳转。蓝色数字是公式，空白表示无记录或不适用。百分比列中 100 代表 100%，相对指数按固定规则取 100。',widths)
    merged(w,3,1,1,'来源与校验值',LIGHT,BLUE,11,False,'center',FILES)
    merged(w,3,2,6,'engineering_release: false     研究验证稿    |    源表、实评记录与原生图形页对应关系',LIGHT,SLATE)
    putheader(w,['工作表','记录数','内容','源文件编号','原生图形页','对应图号'])
    assoc={code:' '.join(k for k,t in tables.items() if t.code==code) for code in FIG}
    i=5
    for code,values in assoc.items():
        for name in values.split():
            t=tables[name]
            graphs=', '.join(b.id for b in PAGES.values() if name in [b.source,*b.extra_source.split()])
            for j,item in enumerate([name,len(t.rows),t.title,t.source,graphs,'图 '+code[0]+'-'+code[1]],1):
                style(w.cell(i,j,item),WHITE if i%2 else LIGHT,BLUE if j==1 else BLACK,bold=j==1,pos='left' if j in [1,3,5] else 'center',numeric=j in [1,2,4,5],link=name if j==1 else None)
            w.row_dimensions[i].height=34
            i+=1
    assert i==len(tables)+5
    w.auto_filter.ref=f'A4:F{i-1}'
    w.print_area=f'A1:F{i-1}'

def sources(w):
    base(w,4,'封存输入登记','路径相对于仓库根目录。右列按原始文件逐字节计算，四幅原生视图分列。',[18,24,90,81],GREEN)
    merged(w,3,1,1,'返回索引',LIGHT,BLUE,11,False,'center',NAV)
    putheader(w,['编号','对应图号','路径','SHA-256'])
    for i,(key,src) in enumerate(source_registry().items(),5):
        fids='、'.join(k[0]+'-'+k[1] for k,v in BY_FIG.items() if key in v.split())
        for j,item in enumerate([key,fids,src['path'],src['sha256']],1):
            style(w.cell(i,j,item),WHITE if i%2 else LIGHT,BLACK,pos='left',numeric=True)
        w.row_dimensions[i].height=42
    w.auto_filter.ref=f'A4:D{i}'
    w.print_area=f'A1:D{i}'


def build():
    wb=Workbook()
    wb.remove(wb.active)
    wb.properties.creator='论文配图'
    wb.properties.title='V5.2 第 4–6 章封存数据与作图指标'
    wb.properties.description='engineering_release: false'
    wb.calculation=CalcProperties(calcMode='auto',fullCalcOnLoad=True,forceFullCalc=True)
    index(wb.create_sheet(NAV))
    sources(wb.create_sheet(FILES))
    for t in tables.values():data(wb.create_sheet(t.name),t)
    wb.active=0
    temp=WORK/'data_unpacked.xlsx'
    wb.save(temp)
    # Source values are derived independently in evidence.py and included as formula caches.
    with ZipFile(temp) as src, ZipFile(OUT/XLSX,'w') as dst:
        for item in src.infolist():
            payload=src.read(item.filename)
            m=re.fullmatch(r'xl/worksheets/sheet(\d+)\.xml',item.filename)
            if m:
                sn=wb.sheetnames[int(m[1])-1]
                for addr,val in formula_cache.get(sn,{}).items():
                    lhs=b'(<c r="'+addr.encode()+rb'"[^>]*><f>[^<]+</f><v>)</v>'
                    payload,n=re.subn(lhs,lambda g:g[1]+str(val).encode()+b'</v>',payload,count=1)
                    assert n==1,(sn,addr)
            dst.writestr(item,payload)
    return wb.sheetnames

def check(names,write=True):
    with ZipFile(OUT/XLSX) as z:assert z.testzip() is None and not any('externalLinks/' in p for p in z.namelist())
    wb=load_workbook(OUT/XLSX,data_only=True)
    f=load_workbook(OUT/XLSX,data_only=False)
    assert names==f.sheetnames==wb.sheetnames
    checked=0
    for sheet,t in tables.items():
        ws=wb[sheet]
        assert ws.max_row==4+len(t.rows)
        for i,row in enumerate(t.rows,5):
            for j,val in enumerate(row,1):
                c=ws.cell(i,j)
                actual=c.value
                if isinstance(val,(float,int)) and not isinstance(val,bool):
                    assert isinstance(actual,(float,int)) and math.isclose(val,actual,abs_tol=1.e-12,rel_tol=1e-12),(sheet,i,j,actual,val)
                else:assert actual==(None if val=='' else val),(sheet,i,j,actual,val)
                assert c.data_type!='e'
                expected=formula(sheet,j,i)
                if expected:
                    assert f[sheet].cell(i,j).value==expected
                    calc=calculate(ws,expected)
                    assert math.isclose(calc,val,abs_tol=1e-9,rel_tol=1e-9),(sheet,i,j,calc,val)
                else:assert f[sheet].cell(i,j).data_type!='f'
                checked+=1
    for w in wb:
        assert not w.sheet_view.showGridLines
        assert w.auto_filter.ref
        assert all(c.data_type!='e' for row in w for c in row)
    assert all(wb[NAV].cell(i,1).hyperlink.location for i in range(5,5+len(tables)))
    assert wb.active.title==NAV and f.calculation.fullCalcOnLoad
    for w in wb:
        for row in w:
            for c in row:
                if c.hyperlink:assert c.hyperlink.location.split("!")[0].strip("'") in names
    wc=wb['FiveAxes']
    wc['B6'].value=wc['B5'].value*1.5
    assert math.isclose(calculate(wc,f['FiveAxes']['G6'].value),150.)
    wc['B6'].value=wc['B5'].value
    assert math.isclose(calculate(wc,f['FiveAxes']['G6'].value),100.)
    result=dict(engineering_release=False,sha256=sha(OUT/XLSX),sheets=names,
                formulas=sum(c.data_type=='f' for w in f for row in w for c in row),source_cells=checked,
                independent_recalculation=True,changed_input_test=True,external_links=0,formula_errors=0,
                sheets_to_graphs={k:[b.id for b in PAGES.values() if k in [b.source,*b.extra_source.split()]] for k in tables},
                table_rows={n:len(t.rows) for n,t in tables.items()},checked_all_data_cells=True,
                formula_cache='独立复算值，打开时重新计算')
    print('Excel readback',len(wb.sheetnames),'sheets',checked,'cells',result['formulas'],'formulas')
    receipt=OUT/'audit'/'workbook.json'
    if write:jwrite(receipt,result)
    else:
        import json
        assert result==json.loads(receipt.read_text('utf-8'))
if __name__=='__main__':
    if '--verify' in sys.argv:check([NAV,FILES,*tables],False)
    else:check(build())
