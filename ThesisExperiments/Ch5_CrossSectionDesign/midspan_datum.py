"""Independent placement diagnostics in the P35 frame.

The small 20 cross-tube in truss 1 is NOT stair transition 20 in truss 2.
The local longitudinal and normal axes are the two measured 45:28 end directions.
Support widths are read in the section plane; volume is always from native interference.
"""
import math
from pathlib import Path

def midspan_seats(parts,interference):
    def find(prefix):
        subset=[(n,v)for n,v in parts.items() if n.startswith("桁架1") and n.split("/")[-1].startswith(prefix) and v]
        if not subset:raise ValueError("Missing midspan component "+prefix)
        return subset
    def ends(v,axis):
        if not v or not all(len(p)==3 and all(math.isfinite(x)for x in p)for p in v):raise ValueError("Invalid point")
        return min(p[axis] for p in v),max(p[axis] for p in v)
    def mid(pair):return (pair[0]+pair[1])/2
    def centre(v):
        return [mid(ends(v,i))for i in range(3)]
    (deck,points),=find("35-花")
    y0=ends(points,1)[1]
    plate_min=ends(points,1)[0]
    z0=mid(ends(points,2))
    def local(sign,v):
        x,y,z=centre(v)
        s=sign*(z-z0)
        return [(45*(y-y0)-28*s)/53,(28*(y-y0)+45*s)/53,x]
    def pair(sign,prefix):
        a=[(n,v) for n,v in find(prefix) if sign*(centre(v)[2]-z0)>0]
        if prefix=="33-方管":a=[(n,v) for n,v in a if min(ends(v,1))<y0]
        if prefix=="29-法兰板":a=[(n,v) for n,v in a if min(ends(v,1))<y0]
        if not a:raise ValueError("Missing end data")
        return max(a,key=lambda item:centre(item[1])[0])
    if not isinstance(interference,dict) or interference.get('count')!=len(interference.get('all_pairs_vol',[])):
        raise ValueError('Missing or incomplete interference result')
    pairs=interference['all_pairs_vol']
    rows=[];issues=set()
    for sign in (-1,1):
        _,beam=pair(sign,"33-方管")
        _,flange=pair(sign,"29-法兰板")
        t20=[(name,pts) for name,pts in find("20-方管") if sign*(centre(pts)[2]-z0)>0]
        arm=[(name,pts) for name,pts in t20 if name.rsplit("-",1)[-1] in ("4","10")]
        if len(arm)!=1:
            beam_s=abs(centre(beam)[2]-z0)
            arm=[(name,pts) for name,pts in t20 if abs(centre(pts)[2]-z0)>beam_s]
        if len(arm)!=1:raise ValueError("Expected one inclined end member on each side")
        name,pts=arm[0]
        normal,axis,_=local(sign,pts)
        # The inclined chord has clipped ends, so its assembly-axis
        # rectangle centre is not the local centre. Require both projected
        # faces in the saved extrema before using its section midline.
        observed=[(45*(p[1]-y0)-28*sign*(p[2]-z0))/53 for p in beam]
        if max(observed)-min(observed)<69.99:
            raise ValueError("Incomplete P33 transverse support projection")
        normal_offset=normal-(max(observed)+min(observed))/2
        flange_offset=normal-local(sign,flange)[0]
        # Actual measured extremal points bound the axial interval. For the
        # original square tubes the four corners include the end projections.
        def axial(p):return (28*(p[1]-y0)+45*sign*(p[2]-z0))/53
        run=min(map(axial,flange))-max(map(axial,pts))
        underside=plate_min-ends(pts,1)[1]
        spikes=ends(pts,1)[1]-y0
        contacts=[p for p in pairs if name in p['pair'] and any(k.startswith('桁架1') and
                  ("/16-方管" in k or "/35-花" in k)for k in p['pair'])]
        # A saved collision report is definitive for these member pairs;
        # the plane offset alone remains a positioning diagnostic.
        if contacts:issues.add("MIDSPAN_T20_INTERFERENCE")
        if underside<-.01:issues.add("MIDSPAN_T20_DECK")
        # A gross displacement larger than the tube side is outside the
        # reference seat even when a single distance mate remains satisfied.
        if abs(normal_offset)>50 or abs(flange_offset)>50:issues.add("MIDSPAN_T20_DATUM")
        if abs(run-131.)>.1:issues.add("MIDSPAN_T20_AXIAL")
        rows.append(dict(side=sign,name=name,normal_offset_mm=normal_offset,flange_offset_mm=flange_offset,
                  axial_projected_gap_mm=run,deck_underside_clearance_y_mm=underside,top_above_deck_mm=spikes,
                  clash_rows=len(contacts),clash_pairs=len({tuple(sorted(p["pair"]))for p in contacts}),
                  largest_overlap_mm3=max((v["vol_mm3"]for v in contacts),default=0.)))
    return dict(end_members=rows,issues=sorted(issues),reference='Truss 1 P20 vs P33, P29 and P35, local axes 45:28. Research diagnostic only.')

def from_receipt(audit):
    from design_contract import isolated_model
    root=Path(audit["design_file"]).resolve().parent
    assembly=root/"总装配"/"总装配体.SLDASM"
    evidence=(root/'placement_evidence'/'adaptive_body_extremes.tsv').resolve()
    if not isolated_model(root) or not evidence.is_relative_to(root):
        raise ValueError("Missing isolated evidence")
    rows=evidence.read_text(encoding='utf16').splitlines()
    if not rows or rows[0]!='DOCUMENT\t'+str(assembly) or rows[-1]!='COMPLETE\t1':
        raise ValueError('Incorrect measurement source')
    pts={}
    for line in rows[1:-1]:
        z=line.split('\t')
        if z[0]=='EXTREME' and z[1].startswith('桁架1'):
            pts.setdefault(z[1],[]).append(tuple(map(float,z[3:6])))
    return midspan_seats(pts,audit['interference_top'])
