"""Controlled local replay from an owned CAD copy. No calibration is shared across variants."""
import hashlib,json,math
from dataclasses import dataclass,asdict
from pathlib import Path
from build_parametric_apdl import StairMapping, X_SYM, ApdlDesignParams, stair_mapping
from design_contract import design_hash, native_datum_review, joint_acceptance
from layout_metrology import summarize
from adaptive_layout import component_schedule

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def require(condition,issue):
    if not condition: raise ValueError(issue)

@dataclass(frozen=True)
class ReopenedStair(StairMapping):
    p13_xy: tuple=()
    p20_xy: tuple=()
    p18_xy: tuple=()
    source_sha: str=''
    evidence_sha: str=''
    frozen: str=''
    symmetry_error: float=0.
    moved_count: int=0
    def rungs(self):return self.p13_xy
    def transition_beams(self):return self.p20_xy
    def p18(self):return self.p18_xy
    def audit(self):
        return {**super().audit(),"reference":"SAME_VARIANT_BREP_SENSITIVITY",
                "source_sha256":self.source_sha,"extremes_sha256":self.evidence_sha,"design_sha256":self.frozen,
                "max_mirror_residual_mm":self.symmetry_error,"keypoint_count_mapped":self.moved_count,
                "contact_policy":"unchanged from source model; no release or inference of weld behaviour"}

def read_measurement(tsv,assembly,plan):
    source=tsv.read_text(encoding='utf-16').splitlines()
    require(source and source[0].split('\t')==['DOCUMENT',str(assembly)] and source[-1]=='COMPLETE\t1','Incomplete native document trace')
    parts={}; bodies={}; total=None;seen=set()
    for ln in source[1:-1]:
        v=ln.split('\t')
        if v[0]=='TOTAL':
            require(total is None and len(v)==2,'Missing or repeated component count')
            total=int(v[1])
        elif v[0] in ('COMPONENT','SUPPRESSED'):
            require(len(v)==3 and Path(v[2]).resolve().is_relative_to(assembly.parents[1]) and v[1] not in seen,'Unexpected native reference')
            seen.add(v[1])
            if v[0]=='COMPONENT':parts[v[1]]=[]
        elif v[0]=='BODY':
            require(len(v)==3 and v[1] in parts and (v[1],v[2]) not in bodies,'Unexpected or duplicate body')
            bodies[v[1],v[2]]=0
        elif v[0]=='EXTREME':
            require(len(v)==6 and (v[1],v[2]) in bodies,'Unexpected extreme point')
            pt=tuple(float(t)for t in v[3:6])
            require(len(pt)==3 and all(math.isfinite(t) for t in pt),'Missing extreme points')
            bodies[v[1],v[2]]+=1
            parts[v[1]].append(pt)
        else:raise ValueError('Unexpected extraction record')
    require(bodies and total==len(seen) and set(bodies.values())=={6},'Incomplete component table')
    measurement=summarize(parts,plan)
    return measurement,parts

def p18_from_copy(measurement,parts,audit,base,beam,rung):
    origin=measurement['assembly_origin']
    p18=[]
    for name,pts in parts.items():
        if not name.startswith('桁架2') or '/18-花' not in name:continue
        xs=[X_SYM-abs(p[2]-origin['midplane_z']) for p in pts]
        ys=[483+p[1]-origin['midplate_y'] for p in pts]  # P35 upper surface, 481+4/2
        p18.append((min(xs),min(ys),max(xs),max(ys)))
    require(len(p18)==2 and math.dist(*p18)<.02,'P18 symmetry check')
    box=tuple(sum(v)*.5 for v in zip(*p18))
    if base.n2==5 and not audit['truss2'].get('stair'):
        require(abs(box[2]-box[0]-129.949)<.05 and abs(box[3]-box[1]-329.253)<.05,'Unexpected stock P18 extent')
        x0,y0=-846.009-525*(base.n1-4),487.830
        return tuple((x+box[0]-x0,y+box[1]-y0) for x,y in base.p18())
    stair=audit['truss2']['stair']
    require(stair['reopen']['tread_count']==11+base.extra and
            len(stair['reopen']['support_distances_mm'])==7 and
            all(0<=v<=.01 for v in stair['reopen']['support_distances_mm'].values()),'P18 support evidence incomplete')
    dims=stair['landing']
    c,s=math.cos(dims['angle']),math.sin(dims['angle'])
    ca,sa=45/53,28/53
    x,y=beam
    dx,dy=rung[0]-x,rung[1]-y
    u=dx*ca-dy*sa;v=dx*sa+dy*ca
    fold=(u*c+v*s+25-35*s)/c
    h=-u*s+v*c+25-10.10354483663326+fold*s-35*c
    lip=158.589464454447
    require(abs(h-dims["d3"])<.01 and abs(lip-fold-dims["d4"])<.01,'P18 seat does not reproduce measured sketch')
    def world(a,b):return (x+a*ca+b*sa,y-a*sa+b*ca)
    ends=(world(lip,37),world(fold+2*(1-s)/c,37),world(fold-h*s+2*c,35+h*c+2*s))
    # The measured sheet is 4 mm thick. End centreline must stay within physical extrema.
    for px,py in ends:
        require(box[0]-.01<=px<=box[2]+.01 and box[1]-.01<=py<=box[3]+.01,"P18 outside reopened part")
    return ends

def read_reference(audit_path,params):
    audit_path=Path(audit_path).resolve()
    audit=json.loads(audit_path.read_bytes())
    design_path=Path(audit["design_file"]).resolve()
    cad_root=Path(r"E:\SolidWorks_CAD_Workspace\models").resolve()
    folder=design_path.parent
    require(folder.parent==cad_root and folder.name.startswith(("Adapt13_","wpf_car_","BI_")) and
            audit_path==cad_root.parent/'exports'/'oem_span_v1'/(folder.name+'_audit.json') and
            design_path.name=='design.json','Expected completed isolated native output')
    d=json.loads(design_path.read_bytes())
    f=design_hash(d)
    from llm_closed_loop_engine import RUNS_ROOT
    fe_path=Path(audit['calibrated_apdl_audit']).resolve()
    require(fe_path==RUNS_ROOT.resolve()/folder.name/'apdl_audit.json','Not the matching FE run')
    solver=json.loads(fe_path.read_bytes())
    require(f==audit['design_sha256']==solver['design_sha256'] and
            asdict(params.resolved())==asdict(ApdlDesignParams(**solver['params']).resolved()),'Different FE or design parameters')
    check=joint_acceptance(d,audit,solver)
    require(check['physics_parameters_match'] and check['stair_mapping_current'] and check["stair_cad_readback_match"] and
            not set(check["cad"]["issues"])-{"CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED"} and
            not set(native_datum_review(d,audit)['issues'])-{'P13_CENTRES','P20_CENTRES'},'Basic CAD / FE evidence incomplete')
    plan=component_schedule(d)
    require(plan['floor_thickness_mm']['mid']==4 and params.inner_delta_mm==0,'Only ordinary symmetric layouts with P35 thickness 4 mm')
    trace=folder/'placement_evidence'/'adaptive_body_extremes.tsv'
    assembly=folder/'总装配'/'总装配体.SLDASM'
    require(assembly.is_file(),'Missing native model')
    m,parts=read_measurement(trace,assembly,plan)
    require(len(parts)==audit['brep_metrology']['active_instances'] and
            audit['brep_metrology']['design_sha256']==f and audit['brep_metrology']['read_only'],
            'Reopened model identity, read mode or number of parts changed')
    require(json.dumps(m['stair_to_apdl'],sort_keys=True)==json.dumps(audit['brep_metrology']['stair_to_apdl'],sort_keys=True),'Recomputed table differs from the CAD audit')
    base=stair_mapping(params)
    left,right=m['stair_to_apdl']
    err=[]
    def combine(k,planned):
        l=left[k]['actual']; r=right[k]['actual']
        require(len(l)==len(r)==len(planned) and len(l)>0,'Inconsistent number of supports')
        require(all(l[i][0]>l[i+1][0] for i in range(len(l)-1)),'Stair order')
        err.extend(math.dist(a,b) for a,b in zip(l,r))
        return tuple(((a[0]+b[0])/2,(a[1]+b[1])/2)for a,b in zip(l,r))
    p13=combine('p13',base.rungs());p20=combine('p20',base.transition_beams())
    require(max(err)<.02,'Both sides require independent data')
    p18=p18_from_copy(m,parts,audit,base,p20[0],p13[0])
    return ReopenedStair(base.n1,base.n2,base.chord_bh,0.,p13,p20,p18,digest(audit_path),digest(trace),f,max(err),8*len(p13)+8,arm_delta_mm=base.arm_delta_mm)

def remap_native(source,p,base,kps,lines):
    """Move corresponding transverse-member nodes and their stringer joints without remeshing topology."""
    new=read_reference(source,p)
    require((base.n1,base.n2,base.chord_bh,base.inner_delta_mm,base.arm_delta_mm)==
            (new.n1,new.n2,new.chord_bh,new.inner_delta_mm,new.arm_delta_mm) and
            len(base.rungs())==len(new.rungs()) and len(base.transition_beams())==len(new.transition_beams()) and
            len(new.p18())==3,'Changed layout or incomplete datum')
    result=list(kps)
    moved=set()
    for src,dst,span,offsets in ((base.rungs(),new.rungs(),(50.,1300.),(0.,10.46)),
                               (base.transition_beams(),new.transition_beams(),(0.,1350.),(0.,))):
        for a,b in zip(src,dst):
            for side in (-1,1):
                mx=lambda x: x if side<0 else 2*X_SYM-x
                for z in span:
                    for dy in offsets:
                        pt=(mx(a[0]),a[1]+dy,z)
                        ids=[i for i,x in enumerate(kps) if math.dist(pt,x)<.012]
                        require(len(ids)==1 and ids[0] not in moved,'Ambiguous or missing beam endpoint')
                        moved.add(ids[0]);result[ids[0]]=(mx(b[0]),b[1]+dy,z)
    require(len(moved)==new.moved_count and len(result)==len(set(result)),'Node count or identity mismatch')
    for a,b,_,_ in lines:
        if a-1 in moved or b-1 in moved:
            require(math.dist(result[a-1],result[b-1])>.6,'Member collapse after re-registration')
    require(not any(kps[i][1]==0 for i in moved),'Pin level touched')
    return new,result,new.rungs()

