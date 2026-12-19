"""Measured profiles in signed coordinates or the original two-sided format."""
from pathlib import Path
import csv,io,math,itertools
from bridge_outline import outline_data, ensure, ZONES, LABELS

def read_points(text):
    rows=list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    from profile_exchange import HEADER,from_csv
    if rows and rows[0]==HEADER:
        return from_csv(rows[1:])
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
        x,dy,y=map(float,(row[2],row[3],row[5]))
        ensure(all(math.isfinite(v) for v in (x,dy,y)) and y>0 and
               (n>0 or (x==0 and dy==0)), "请核对有限坐标、轨道中线起点及桥缘标高")
        ensure(name not in levels or y==levels[name],'同一侧桥缘高度不一致')
        levels[name]=y
        if n:
            label=LABELS.get(row[4],row[4])
            last=sides[name][-1]
            ensure(label in ZONES and x>=last[0] and (x,dy)!=tuple(last[:2]),
                   '请核对检修段名和向外测点顺序')
            ensure(n!=1 or (x>0 and dy==0. and label=="soffit"), '半断面第一段必须为水平梁底')
            if n>=2 and x==last[0]==sides[name][-2][0]:
                ensure((dy-last[1])*(last[1]-sides[name][-2][1])>0,'竖直段不能回折')
        sides[name].append([x,dy]+([row[4]] if n else []))
    ensure(len(levels)==2 and all(len(sides[k])>=2 for k in levels),'请提供左右两侧测点')
    ensure(all(p[-1][0]>p[-2][0] and p[-1][1]<=levels[name] for name,p in sides.items()),
           '请核实外缘末点和桥面高程')
    sides['deck_edges_mm']=[levels['left'],levels['right']]
    return {'outline':sides,'message':'已读入左右测点及桥缘标高。请填写中心梁高，核对轨道中心和检修目标。'}

def read_dxf(text):
    from profile_exchange import decode_layer
    data=text.lstrip('\ufeff').splitlines()
    ensure(len(data)%2==0 and 6<=len(data)<=1600000,'仅支持普通文本 DXF')
    pairs=[(int(a),b.strip()) for a,b in zip(data[0::2],data[1::2])]
    records = [(i,pairs[i+1]) for i,v in enumerate(pairs[:-1]) if v==(9,'$INSUNITS')]
    ensure(len(records)==1 and records[0][1][0]==70,'DXF 须指定唯一长度单位')
    units=int(records[0][1][1])
    ensure(units in (4,5,6),'DXF 须明确标注毫米、厘米或米单位，未自动猜测')
    scale={4:1.,5:10.,6:1000.}[units]
    ensure(pairs.count((2,'ENTITIES'))==1 and pairs[-1]==(0,'EOF'),'缺失或重复的 DXF 实体段')
    start=pairs.index((2,'ENTITIES'))+1;end=pairs.index((0,'ENDSEC'),start)
    entities=[]
    for key,v in pairs[start:end]:
        if key==0:entities.append([v,[]])
        elif entities:entities[-1][1].append((key,v))
    datum=[]
    def parse(item):
        name,fields=item
        props=dict(fields)
        ensure(sum(k==8 for k,v in fields)<=1,'实体图层重复')
        raw_layer=decode_layer(props.get(8,'0'))
        layer=raw_layer.upper()
        tagged=layer in ('BRIDGE','OBSTACLE','HANGER_AXIS') or layer.startswith(
            ('BRIDGE_','OBSTACLE_','SURF_','RAIL_','DATUM_'))
        if not tagged:
            return None
        ensure(props.get(67,'0')=='0','只接受模型空间内的断面标注')
        ensure(all(sum(k==code for k,v in fields)<=1 for code in (67,70,90,210,220,230,38)),
               '轮廓标记重复')
        ensure(all(float(v)==0. for k,v in fields if k in (30,38,39,40,41,42,43,210,220))
               and float(props.get(230,1))==1., '不支持圆弧、厚线、非零标高或旋转对象坐标系')
        coords=[(k,float(v)*scale) for k,v in fields if k in (10,20)]
        ensure(coords and len(coords)%2==0 and all(k==(10 if j%2==0 else 20)
               and math.isfinite(v) for j,(k,v) in enumerate(coords)), 'DXF 顶点坐标不完整')
        points=[(x[1],y[1]) for x,y in zip(coords[::2],coords[1::2])]
        if layer.startswith('DATUM_'):
            ensure(name=='POINT' and len(points)==1,'基准须为一个 POINT')
            datum.append((layer[6:].lower(),list(points[0])))
            return None
        ensure(name=='LWPOLYLINE' and len(points)==int(props.get(90,'-1')) and 2<=len(points)<=256,
               '桥体、障碍物及边标注仅支持坐标完整的直线轻量多段线')
        flags=int(props.get(70,0))
        ensure(flags in (0,1,128,129),"轻量多段线标志错误")
        closed=flags&1
        return raw_layer if layer.startswith(('BRIDGE_','OBSTACLE_')) else layer,points,True,closed
    items=list(filter(None,(parse(e) for e in entities)))
    if datum or any(e[0].upper().startswith(('BRIDGE_','OBSTACLE_','RAIL_')) for e in items):
        from profile_exchange import from_dxf
        return from_dxf(items,datum,{4:'mm',5:'cm',6:'m'}[units])
    # Legacy export uses the two explicit hanger centre lines, equidistant from X=0.
    ensure(not any(closed for layer,_,_,closed in items if layer=='HANGER_AXIS'),'吊点轴线必须开口')
    axes=[points for layer,points,_,closed in items if layer=='HANGER_AXIS' and not closed]
    ensure(len(axes)==2 and all(len(pts)==2 and pts[0][0]==pts[1][0] and pts[0]!=pts[1] for pts in axes)
           and axes[0][0][0]!=0 and abs(axes[0][0][0]+axes[1][0][0])<1.e-6,
           '须给出以 X=0 为中线的两条 HANGER_AXIS 或显式基准点')
    choices=[i for i in items if i[0]=='BRIDGE']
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
        ensure(linear and closed,'障碍物必须闭合')
        if ps[0]==ps[-1]:ps=ps[:-1]
        if (len(ps)==4 and len(xs)==len(ys)==2 and set(ps)==set(itertools.product(xs,ys))
                and all(a[0]==b[0] or a[1]==b[1] for a,b in zip(ps,ps[1:]+ps[:1]))):
            entry=[xs[0],ys[0]-y0,xs[1],ys[1]-y0]
        else:
            entry=dict(id="obstacle_"+str(len(sides.get("obstacles",[]))),
                       vertices_mm=[[x,y-y0] for x,y in ps])
        sides.setdefault('obstacles',[]).append(entry)
    outline=outline_data(sides,{'girder_height_mm':h})
    return {'outline':outline,'girder_height_mm':h,'pending':unlabelled,
            'message':f'已导入 DXF 等比例断面。X=0 为轨道中心。{unlabelled} 段无检修标签，暂标仅避让，请核实左右段名和布轨需求。'}

def import_profile(text,kind):
    ensure(isinstance(text,str) and len(text)<=16000000,'文件超出单断面导入范围')
    ensure(kind in ('.dxf','.csv'),'请选择测点表或断面 DXF')
    return read_points(text) if kind=='.csv' else read_dxf(text)
