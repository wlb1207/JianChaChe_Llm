"""Editable, filterable research tables with cached spreadsheet formulas and internal navigation."""
from __future__ import annotations
from copy import copy
from functools import lru_cache
import os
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
BLACK='142034'
ICE='EAF2F9'
LIGHT='F4F8FB'
WHITE='FFFFFF'
formula_cache={}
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
    merged(w,2,1,n,subtitle,ICE,SLATE,11)
    w.row_dimensions[2].height=34 if width(subtitle)>sum(widths)*.81 else 24
    w.row_dimensions[3].height=23
    w.row_dimensions[4].height=30
    w.freeze_panes='B5'
    w.oddFooter.left.text='研究验证稿'
    w.oddFooter.right.text='&P / &N'

def putheader(w,heads):
    for j,s in enumerate(heads,1):
        style(w.cell(4,j,s),BLUE,WHITE,11,True,'center')

def formula(tab,j,i):
    if (tab,j) in [('RAG',4),('Retest',4),('Arms',4)]:return f'=100*B{i}/C{i}'
    if tab in ('Steer','Suite','Drawing') and j==5:return f'=100*C{i}/D{i}'
    if tab=='Regret':
        if j==3:return f"=AVERAGEIFS('N8'!$E$5:$E$28,'N8'!$B$5:$B$28,A{i},'N8'!$F$5:$F$28,TRUE)"
        if j==4:return f'=C{i}/$C$5'
    if tab=='Learning' and j in (9,10,11):
        letter=col(j-3)
        return f'=SUM({letter}$5:{letter}{i})'
    if tab=='Front' and j==6:return f'=E{i}/10000'
    if tab=='Time' and j==6:return f"=AVERAGEIF('Drawing32'!$A$5:$A$100,A{i},'Drawing32'!$K$5:$K$100)"
    if tab=='Time' and j==4:return f'=B{i}-C{i}'
    if tab=='Clearance' and j==9:return f'=F{i}-H{i}'
    return None

def fmt(name,j,value,h):
    if name=='VV' and j==7 and 0<abs(value)<1e-5:return '0.0000E+00'
    if name in ('Regret','N8') and h in ('均值','后悔值'):return '0.000000000'
    if '(%)' in h:return '0.0000'
    if name in ('Time','Drawing32') and '(s)' in h:return '0.000000000'
    if isinstance(value,int):return '#,##0'
    return '#,##0.000000'

def data(w,t):
    n=len(t.headers)
    widths=[]
    for j,(h,items) in enumerate(zip(t.headers,zip(*t.rows)),1):
        sw=min(65,max(15,width(h)+4,max((width(s)+4 for s in items if isinstance(s,str)),default=0)))
        if any(isinstance(z,float) for z in items):sw=max(sw,19)
        if j==1:sw=max(sw,18)
        widths.append(sw)
    if sum(widths)<108:widths[-1]+=108-sum(widths)
    color=GREEN if t.name in ['RAG99','RAG12','Bounds','Suite30','Paired','Front','Steer16','N8','Drawing32'] else BLUE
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
    widths=[23,16,48,15,27,30]
    base(w,6,'第 4–6 章    |    配图数据索引','单击工作表名可跳转。蓝色数字是公式，空白表示无记录或不适用。比率列以百分数值表示，100 代表 100%。',widths)
    merged(w,3,1,1,'来源与校验值',LIGHT,BLUE,11,False,'center',FILES)
    merged(w,3,2,6,'engineering_release: false     研究验证稿    |    源表、实评记录与原生图形页对应关系',LIGHT,SLATE)
    putheader(w,['工作表','记录数','内容','源文件编号','原生图形页','对应图号'])
    assoc={'41':'RAG RAG99 RAG12 Bounds Suite Suite30','50':'Gate Grammar','51':'Arms Paired Retest Learning','52':'Regret N8 Front',
           '53':'Steer Steer16','54':'Stations VV','55':'B12 B12Ops N05 N05Pref Clearance Witness','61':'Drawing Time Drawing32'}
    i=5
    for code,values in assoc.items():
        for name in values.split():
            t=tables[name]
            graphs=', '.join(b.id for b in PAGES.values() if b.source==name)
            for j,item in enumerate([name,len(t.rows),t.title,t.source,graphs,'图 '+code[0]+'-'+code[1]],1):
                style(w.cell(i,j,item),WHITE if i%2 else LIGHT,BLUE if j==1 else BLACK,bold=j==1,pos='left' if j in [1,3,5] else 'center',numeric=j in [1,2,4,5],link=name if j==1 else None)
            w.row_dimensions[i].height=24
            i+=1
    assert i==len(tables)+5
    w.auto_filter.ref=f'A4:F{i-1}'
    w.print_area=f'A1:F{i-1}'

def sources(w):
    base(w,4,'输入文件登记','本地数据路径相对于仓库根目录。原生视图保留独立证据路径。语法目录以预注册的模块摘要锁定。',[18,25,83,77],GREEN)
    merged(w,3,1,1,'返回索引',LIGHT,BLUE,11,False,'center',NAV)
    putheader(w,['编号','对应图号','路径','SHA-256'])
    for i,(key,src) in enumerate(source_registry().items(),5):
        fids='、'.join(k[0]+'-'+k[1] for k,v in BY_FIG.items() if key in v.split())
        for j,item in enumerate([key,fids or ('5-5' if key.startswith('IMG') else '5-0'),src['path'],src['sha256']],1):
            style(w.cell(i,j,item),WHITE if i%2 else LIGHT,BLACK,pos='left',numeric=True)
        w.row_dimensions[i].height=42
    w.auto_filter.ref=f'A4:D{i}'
    w.print_area=f'A1:D{i}'


def build():
    wb=Workbook()
    wb.remove(wb.active)
    wb.properties.creator='论文配图'
    wb.properties.title='第 4–6 章封存数据与作图指标'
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

def check(names):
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
                if expected:assert f[sheet].cell(i,j).value==expected
                checked+=1
    for w in wb:
        assert not w.sheet_view.showGridLines
        assert w.auto_filter.ref
        assert all(c.data_type!='e' for row in w for c in row)
    assert all(wb[NAV].cell(i,1).hyperlink.location for i in range(5,5+len(tables)))
    result=dict(engineering_release=False,sha256=sha(OUT/XLSX),sheets=names,
                formulas=sum(len(a) for a in formula_cache.values()),source_cells=checked,
                table_rows={n:len(t.rows) for n,t in tables.items()},checked_all_data_cells=True,
                formula_cache='独立复算值，打开时重新计算')
    print('Excel readback',len(wb.sheetnames),'sheets',checked,'cells',result['formulas'],'formulas')
    jwrite(OUT/'audit'/'workbook.json',result)
if __name__=='__main__':check(build())
