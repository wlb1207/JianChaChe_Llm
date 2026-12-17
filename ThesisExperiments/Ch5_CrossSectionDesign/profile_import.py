"""Import surveyed vertices or a single simple bridge outline. Never guess units, arcs, or hidden DXF references."""
from pathlib import Path
import csv,io,math,itertools
from bridge_outline import outline_data, ensure, ZONES, LABELS

def read_points(text):
    rows=list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    ensure(rows and rows[0]==['侧别','点号','向外距离_mm','相对梁底高度_mm','到达该点的段名','桥缘相对梁底高度_mm'],
           '请采用设计包中的断面测点 CSV 表头。')
    sides={'left':[],'right':[]}
    levels={}
    for row in rows[1:]:
        if not row:continue
        ensure(len(row)==6 and row[0] in ('左侧','右侧'),'测点需明确左右侧')
        name='left' if row[0]=='左侧' else 'right'
        n=int(row[1])
        ensure(n==len(sides[name]),'各侧点号需从 0 开始按顺序填写')
        y=float(row[5])
        ensure(name not in levels or y==levels[name],'同一侧桥缘高度不一致')
        levels[name]=y
        sides[name].append([float(row[2]),float(row[3])]+([row[4]] if n else []))
    ensure(len(levels)==2,'请提供左右两侧测点')
    sides['deck_edges_mm']=[levels['left'],levels['right']]
    return {'outline':sides,'message':'已读入左右测点及桥缘标高。请填写中心梁高，核对轨道中心和检修目标。'}

def read_dxf(text):
    data=text.lstrip('\ufeff').splitlines()
    ensure(len(data)%2==0 and 6<=len(data)<=1600000,'仅支持普通文本 DXF')
    pairs=[(int(a),b.strip()) for a,b in zip(data[0::2],data[1::2])]
    units=next((int(pairs[i+1][1]) for i,v in enumerate(pairs[:-1])if v==(9,'$INSUNITS') and pairs[i+1][0]==70),None)
    ensure(units in (4,5,6),'DXF 须明确标注毫米、厘米或米单位，未自动猜测')
    scale={4:1.,5:10.,6:1000.}[units]
    start=pairs.index((2,'ENTITIES'))+1;end=pairs.index((0,'ENDSEC'),start)
    entities=[]
    for key,v in pairs[start:end]:
        if key==0:entities.append([v,[]])
        elif entities:entities[-1][1].append((key,v))
    def parse(item):
        name,fields=item
        props=dict(fields)
        layer=props.get(8,'0').upper()
        if props.get(67,'0')!='0':return None
        if name!='LWPOLYLINE':
            ensure(layer not in ('BRIDGE','OBSTACLE') and not layer.startswith('SURF_'),'请将 BRIDGE、OBSTACLE 与轮廓段转换成直线轻量多段线，障碍物用矩形外包')
            return None
        xs=[float(v)*scale for k,v in fields if k==10];ys=[float(v)*scale for k,v in fields if k==20]
        ensure(len(xs)==len(ys)==int(props.get(90,'-1')),'多段线不完整')
        linear=all(abs(float(v))<1.e-9 for k,v in fields if k in (42,210,220)) and abs(float(props.get(230,1))-1.)<1.e-8
        closed=int(props.get(70,0))&1
        return layer,list(zip(xs,ys)),linear,closed
    items=list(filter(None,(parse(e) for e in entities)))
    choices=[i for i in items if i[0]=='BRIDGE'] or [i for i in items if i[3] and i[0]!='OBSTACLE']
    ensure(len(choices)==1,'请把唯一的桥梁闭合外轮廓放在 BRIDGE 图层')
    _,pts,straight,closed=choices[0]
    ensure(straight and closed and 3<=len(pts)<=135 and all(abs(v)<1e7 and math.isfinite(v)for p in pts for v in p),
           '断面需为闭合、无圆弧、平面内的直线多段线')
    if pts[0]==pts[-1]:pts=pts[:-1]
    # Insert the two axis crossings explicitly. X=0 is the supplied rail midplane.
    ring=[]
    for a,b in zip(pts,pts[1:]+pts[:1]):
        if not ring or ring[-1]!=a:ring.append(a)
        if a[0]*b[0]<0:ring.append((0.,a[1]+(b[1]-a[1])*(-a[0])/(b[0]-a[0])))
    ix=[i for i,p in enumerate(ring) if abs(p[0])<1.e-6]
    ensure(len(ix)==2,'请将轨道中心线置于图纸 X=0 处，桥梁轮廓应与该线相交两次')
    bottom,top=sorted(ix,key=lambda i:ring[i][1]);y0=ring[bottom][1]
    h=ring[top][1]-y0
    ensure(h>0,'中心梁高必须为正')
    sides={};edge={};unlabelled=0
    for step in (-1,1):
        n=0;half=[]
        while (bottom+step*n)%len(ring)!=top:
            half.append(ring[(bottom+step*n)%len(ring)])
            n+=1
        half.append(ring[top]); sign=1 if half[1][0]>0 else -1
        side='right' if sign>0 else 'left'
        ensure(side not in sides and all(sign*p[0]>0 for p in half[1:-1]),'两侧轮廓划分不唯一')
        width=max(sign*p[0] for p in half)
        turns=[i for i,t in enumerate(half) if abs(sign*t[0]-width)<1.e-6]
        j,k=turns[0],turns[-1]
        ensure(k-j<=1 and half[k][1]>=half[j][1],'桥缘需为单个竖边或尖点')
        edge[side]=half[k][1]-y0
        ensure(all(abs(p[1]-y0-(h+(edge[side]-h)*sign*p[0]/width))<.01 for p in half[k:]),'每侧桥面应为中心至外缘的单一直线或平坡')
        labels=[]
        for a,b in zip(half,half[1:j+1]):
            ensure(sign*b[0]>=sign*a[0],'下缘不能向内回折')
            keys=[layer[5:].lower() for layer,ps,linear,_ in items if layer.startswith('SURF_') and
               linear and len(ps)==2 and min(max(math.dist(p,a),math.dist(q,b))for p,q in (ps,ps[::-1]))<1.e-4]
            if not labels:zone='soffit'
            elif len(keys)==1 and keys[0] in ZONES:zone=keys[0]
            else:zone='skip';unlabelled+=1
            labels.append([round(sign*b[0],7),round(b[1]-y0,7),zone])
        sides[side]=[[0.,0.]]+labels
    sides['deck_edges_mm']=[edge['left'],edge['right']]
    for layer,ps,linear,closed in items:
        if layer!='OBSTACLE':continue
        xs=sorted(set(x for x,_ in ps));ys=sorted(set(y for _,y in ps))
        ensure(linear and closed and len(xs)==len(ys)==2 and set(ps)==set(itertools.product(xs,ys)) and
               all(a[0]==b[0] or a[1]==b[1] for a,b in zip(ps,ps[1:]+ps[:1])),'OBSTACLE 层仅接收轴对齐矩形')
        sides.setdefault('obstacles',[]).append([xs[0],ys[0]-y0,xs[1],ys[1]-y0])
    outline=outline_data(sides,{'girder_height_mm':h})
    return {'outline':outline,'girder_height_mm':h,'pending':unlabelled,
            'message':f'已导入 DXF 等比例断面。X=0 为轨道中心。{unlabelled} 段无检修标签，暂标仅避让，请核实左右段名和布轨需求。'}

def import_profile(text,kind):
    ensure(isinstance(text,str) and len(text)<=16000000,'文件超出单断面导入范围')
    ensure(kind in ('.dxf','.csv'),'请选择测点表或断面 DXF')
    return read_points(text) if kind=='.csv' else read_dxf(text)
