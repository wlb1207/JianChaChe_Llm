from preview_checks import require,sha,sig
from collections import Counter,defaultdict
from pathlib import Path
import re,math
def parse(text):
    points={};lines={};ids=[];attrs={};adj=defaultdict(list)
    for line in text.splitlines():
        raw=line.strip().upper().replace(' ','');q=raw.split(',')
        if raw.startswith('K,') and q[1].isdigit() and int(q[1])<10000:
            require(int(q[1])not in points,'重复的关键点')
            points[int(q[1])]=tuple(map(float,q[2:5]))
        elif raw.startswith('L,') and q[1].isdigit() and q[2].isdigit():
            lines[len(lines)+1]=tuple(map(int,q[1:3]))
        elif raw.startswith('LSEL,NONE'):ids=[]
        elif raw.startswith('LSEL,A,LINE,,') and q[4].isdigit():
            ids.extend(range(int(q[4]),1+int(q[5]if len(q)>5 and q[5]else q[4])))
        elif raw.startswith('LATT,')and q[-1].isdigit():
            for lid in ids:
                require(lid not in attrs and lid in lines,'截面线号不唯一或无对应几何')
                attrs[lid]=(int(q[-1]),q[5])
    require(lines and attrs and points,'缺少可检查的梁节点或截面')
    other=[]
    for lid,(s,k)in attrs.items():
        if s not in (12,112,212) or k:continue
        i,j=lines[lid];a,b=points[i],points[j];dx=b[0]-a[0];dy=b[1]-a[1]
        if abs(a[2]-b[2])>.001 or min(abs(a[2]),abs(a[2]-1350))>.001 or abs(dx)<.001:continue
        if ((a[0]+b[0])/2-3277.5)*dy/dx<=0:
            other.append((i,j));continue
        require(j not in adj[i],'下弦重复边')
        adj[i].append(j);adj[j].append(i)
    # A short segment between two chord stations can have one coordinate
    # reversed, so the initial slope filter can split a continuous member.
    # Only restore an edge actually declared in this same section and plane.
    # Cross ties, braces, and the central horizontal chord remain excluded.
    eligible={k for k,v in adj.items() if len(v)==1 and points[k][1]>0.1}
    for i,j in other:
        if i in eligible and j in eligible and (points[i][0]-3277.5)*(points[j][0]-3277.5)>0:
            adj[i].append(j);adj[j].append(i)
    return points,adj

def audit_text(text):
    n,adj=parse(text)
    require(all(len(v)in(1,2)for v in adj.values()),'下弦节点出现分叉')
    seen=set();tracks=[];backtracks=[]
    for j in sorted(adj,key=lambda i:n[i][1]):
        if len(adj[j])!=1 or j in seen:continue
        seq=[j];seen.add(j)
        while (others:=[k for k in adj[seq[-1]] if k not in seen]):
            require(len(others)==1,'下弦成员分叉')
            seq.append(others[0]);seen.add(others[0])
        side=-1 if n[j][0]<3277.5 else 1
        family='内侧过渡' if abs(n[j][1])<.1 else '斜臂'
        require(all((n[k][0]-3277.5)*side>0 for k in seq) and len(seq)>1,'下弦路径跨中或为空')
        changes=[]
        for i,k in zip(seq,seq[1:]):
            dx=round(side*(n[k][0]-n[i][0]),6)
            changes.append(dx)
            if dx<=0 or n[k][1]<=n[i][1]:
                backtracks.append(dict(family=family,side=side,z=n[i][2],points=[i,k],
                    a=list(n[i]),b=list(n[k]),advance_x_mm=dx,advance_y_mm=round(n[k][1]-n[i][1],6)))
        tracks.append(dict(family=family,side=side,z=n[j][2],root=j,end=seq[-1],vertices=len(seq),min_dx_mm=min(changes)))
    require(set(adj)==seen and Counter((x['family'],x['side'],x['z'])for x in tracks)==Counter(
        (k,s,z)for k in ('斜臂','内侧过渡')for s in (-1,1)for z in (0.,1350.)),'未唯一找到四根斜臂及四根过渡下弦')
    return dict(ok=not backtracks,paths=len(tracks),min_dx_mm=min(v['min_dx_mm']for v in tracks),
        reverse=backtracks,reason='同一根下弦上的连接点顺序折返，需重新建模。' if backtracks else '')

def audit_file(p):
    try:q=audit_text(Path(p).read_text('utf-8-sig'))
    except (ValueError,KeyError,IndexError,OverflowError) as e:
        q=dict(ok=False,paths=0,min_dx_mm=None,reverse=[],reason='无法证实下弦站位顺序。'+str(e)[:160])
    return dict(q,sha256=sha(p))
