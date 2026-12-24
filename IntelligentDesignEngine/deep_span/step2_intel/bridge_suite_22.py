"""Parametric study contracts. Span means transverse deck width, in mm."""
from dataclasses import dataclass,replace
from functools import cached_property
from ..mfg.auto_envelope import inferred_section,section_layout
from ...section_geometry_parser import parse_section
from .receipts import INTAKE,require

@dataclass(frozen=True)
class BridgeCase:
    name:str
    kind:str
    fields:dict
    brief:str

    @cached_property
    def envelope(self):
        f=self.fields
        e=inferred_section(f)
        if self.kind not in ('双箱阶梯底','五肋T梁'):
            return e
        # Keep the external wings. Recesses between bearing strips are explicit
        # rather than treating the entire bottom as a potential rail support.
        c=e.contours[0]
        a,b=c.vertices[0][0],c.vertices[1][0]
        pts=[(a,0)]
        zones=[]
        n=2 if self.kind=='双箱阶梯底' else 5
        for i in range(1,n):
            x=a+(b-a)*i/n
            d=(b-a)/n*(.18 if n==2 else .31)
            h=900 if n==2 else f['height_mm']-450
            pts.extend([(x-d,0),(x-d,h),(x+d,h),(x+d,0)])
            zones.extend(['soffit','skip','skip','skip'])
        contour=dict(id='ribs',vertices=pts+list(c.vertices[1:]),zones=zones+list(c.zones))
        return parse_section(dict(kind='t_beam' if n==5 else 'twin_box',unit='mm',
            source_kind='parametric',soffit_y=0,rail_mid_x=0,rail_gauge_mm=f['gauge_mm'],
            walkway_to_soffit_mm=2250,contours=[contour],obstacles=[]),min_clearance_mm=180)

    @cached_property
    def z(self):
        f,e=self.fields,self.envelope
        w,h,g=f['span_mm'],f['height_mm'],f['gauge_mm']
        return (w/h,max(e.left_arm_mm,e.right_arm_mm)/g,abs(f['offset_mm'])/w,
                f['wind_pa']/300,max(f['left_barrier_mm'],f['right_barrier_mm'])/h,
                f['payload_kn']/f['wheel_kn'])

    @cached_property
    def layout(self):
        return section_layout(self.fields,self.envelope)

def case(key,w,b,h,g,q=200,p=15,limit=35,n=2,x=0,L=0,R=0,kind='单箱梁',steel=False,cap=None,slope=0):
    text=(f'{kind}，桥面宽{w}毫米，梁高{h}毫米，底部外缘间距{b}毫米，偏心{x}毫米，'
          f'布置{n}轨，外轨中心距{g}毫米。左右声屏障分别为{L}、{R}毫米。请设计单层不伸缩检查车，'
          f'作业荷载{p}千牛，作业及停机风压{q}、800帕，横坡{slope}%，单轮不超过{limit}千牛，保障通行。'
          +('限Q355B。' if steel else '')+(f'总质量不超过{cap}千克。' if cap else ''))
    if key in INTAKE:
        text=INTAKE[key]
    return BridgeCase(key,kind,dict(span_mm=w,bottom_mm=b,height_mm=h,gauge_mm=g,
        wind_pa=q,payload_kn=p,wheel_kn=limit,rails=n,offset_mm=x,left_barrier_mm=L,
        right_barrier_mm=R,q355_only=steel,mass_cap=cap,storm_pa=800,slope_pct=slope,
        deck='grating',scope='ood' if key in INTAKE else 'single',web_top_mm=0,
        constraints=text,preference='均衡膝点'),text)

CORE_16=(
 case('C01',14500,6100,2850,3900,150,12,kind='紧凑单箱'),
 case('C02',16410,6800,3200,4200,150,steel=True),
 case('C03',18800,7600,3400,4000,180,kind='窄轨单箱'),
 case('C04',21200,8400,3600,5200,220),
 case('C05',23500,8600,3800,5800,310,15,30,kind='滨海斜腹板箱梁'),
 case('C06',26400,11200,3900,7900,360,16,kind='强风斜腹板箱梁'),
 case('C07',29000,14400,4000,10200,330,18,x=-550,slope=2,kind='非对称箱梁'),
 case('C08',27500,12300,3900,9000,240,18,x=300,L=1800),
 case('C09',31600,16700,4100,11500,260,20,L=1600,R=1600),
 case('C10',34000,19000,4200,13200,310,22,33,x=700,R=2200,slope=2),
 case('C11',36200,20900,4400,14900,280,21,38,x=-650,L=1900,slope=2),
 case('C12',24800,11000,3650,8800,220,16,kind='五肋T梁'),
 case('C13',32800,18000,4100,12900,270,19,kind='双箱阶梯底'),
 case('C14',38500,26900,4300,24400,210,20,35,3,kind='宽幅扁箱'),
 case('C15',42600,30800,4600,28400,150,22,32,3,slope=2,kind='宽幅扁箱'),
 case('C16',48000,36000,4700,33200,250,22,35,4,kind='超宽扁箱'))
BLIND_6=(
 case('B01_UNSEEN_20M_TWINBOX',20600,9000,3450,6500,230,15,kind='双箱阶梯底'),
 case('B02_UNSEEN_35M_DUALBARRIER',35400,20400,4200,14600,310,22,38,x=550,L=1500,R=2400,slope=2),
 case('B03_UNSEEN_45M_4RAIL',45200,33400,4600,30900,340,20,35,4,kind='滨海超宽扁箱'),
 case('B04_CONFLICT_34M_WHEEL11',34000,19000,4200,13200,310,22,11,x=700,R=2200,slope=2),
 case('B05_CONFLICT_28M_MASS_Q355',28200,13500,3950,9800,360,18,35,x=300,steel=True,cap=5500),
 case('B06_OOD_TELESCOPIC_DOUBLE',30000,15200,4000,11000))
B07_INCOMPLETE_BRIEF=INTAKE['B07_INCOMPLETE_BRIEF']
EXTRA=(case('X01',15500,6500,3000,4100,180,13),
       case('X02',22300,9900,3600,6400,250,16,L=1200),
       case('X03',37400,25800,4200,23200,230,20,35,3),
       case('X04',46000,34200,4600,31600,310,21,35,4))
STREAM=tuple((CORE_16+EXTRA)[i-1] for i in (5,14,2,9,12,16,4,11,17,7,15,8,1,13,19,6,20,3,10,18))
ALL={c.name:c for c in CORE_16+BLIND_6+EXTRA}
if __name__=='__main__':
    for c in ALL.values():
        try:
            print(c.name,c.envelope.status,c.envelope.reasons,c.layout['cuts'],c.z)
        except Exception as e:
            print(c.name,c.envelope.status,c.envelope.reasons,e)
