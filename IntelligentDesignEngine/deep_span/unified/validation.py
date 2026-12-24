"""Fail-closed checks over the re-imported and binary-readback models."""
import numpy as np
from . import ansys_verifier as native
from .genome import VehicleDesign
from ..p2.residual_gp import kernel
from ..ansys_compiler import require,seal,read

METRICS=("stress_mpa","tip_mm","mid_mm","f1_hz","f2_hz","wheel_n")


def values(r):
    return np.array([r["stress_mpa"],r["tip_mm"],r["mid_mm"],*r["frequencies_hz"][:2],r["wheel_n"]])


def validate(g,r):
    require(g["design_sha256"]==VehicleDesign(**g["design"]).digest() and
            seal(g)==r["graph_sha256"] and g["step"]==r["step"] and g["bom"]==r["bom"],"model identity")
    require(not r["error_count"] and not r["warning_count"] and not r["engineering_release"],"log")
    require(len(r["cases"])==15 and r["max_force_n"]<.1,"static coverage")
    require(r["stress_mpa"]<=235 and r["material_peak_mpa"][1]<=160,"nominal stress")
    require(max(r["tip_ratio"],r["mid_ratio"])<=1 and min(r["lambda_cr"])>=6,"stiffness/buckling")
    hz=np.array(r["frequencies_hz"])
    emf=np.array(r["empf_pct"])
    require(hz.shape==(12,) and emf.shape==(12,3) and min(hz)>0 and np.all(np.diff(hz)>=0)
            and np.all(emf>=0) and max(emf.sum(0))<=100.001,"modal data")
    for i,f in enumerate(hz):
        require(f<1.5 or f>3 or (i>0 and max(emf[i])<10),"dominant pedestrian mode")
    for c,k in zip(r["cases"],g["cases"]):
        require(c["case"]==k and c["min_contact_kn"]>0 and c["wheel_n"]<=1000*g["wheel_limit_kn"]
                and min(c["rail_kn"])>=max(6,.08*np.mean(c["rail_kn"]))
                and c["k_ot"]>=g["info"][k]["k_required"],"support "+k)


def mode_shapes(g,r,folder):
    """Diagnostic mass-weighted squared amplitudes. Not the ANSYS EMPF."""
    if not r["in_band"]:
        return []
    rst=native.reader.read_binary(str(folder/"modal.rst"))
    n=len(g["nodes"])
    x=g["nodes"][:,0]
    masses=np.zeros(n)
    for row in g["ledger"]:
        for i,w in row["distribution"]:
            masses[i-1]+=row["kg"]*w
    result=[]
    for j in r["in_band"]:
        u=native.ac._dof(rst,j-1,n)[:,:3]
        amplitude=np.linalg.norm(u,axis=1)
        weights=amplitude**2*masses
        left=x<g["rails"][0]
        right=x>g["rails"][-1]
        shares=[100*weights[mask].sum()/weights.sum() for mask in (left,~(left|right),right)]
        result.append(dict(mode=j,peak_xyz=g["nodes"][amplitude.argmax()],arm_bay_arm_pct=shares,
             mass_above_half_amplitude_pct=100*masses[amplitude>.5*amplitude.max()].sum()/masses.sum()))
    return result


def anchor(g,r,low):
    py,fea=values(low),values(r)
    v=VehicleDesign(**g["design"])
    return dict(label=r["batch"],graph_sha256=seal(g),design_sha256=v.digest(),audit_sha256=seal(r),
        features=[g["span"]/25000,max(g["arms"])/10000,v.truss_depth_mm/1800,v.rails/2,
                  g["kg"]/10000,int(v.portal_style=="a_frame"),py[3],py[4]/3],
        python=py,ansys=fea,signed_relative_pct=100*(py/fea-1),engineering_release=False)


def calibration(anchors):
    require(len(anchors)==len({a["graph_sha256"] for a in anchors})==5,"five unique paired designs")
    x,lo,hi=[np.array([a[k] for a in anchors]) for k in ("features","python","ansys")]
    y=np.log(hi/lo)
    K=kernel(x,x)+.12**2*np.eye(len(x))
    # Fixed length scales, zero mean. Estimate residual amplitude only on the
    # training fold. Prediction includes the held-out observation nugget.
    pred=[]
    bands=[]
    for i in range(len(x)):
        train=np.arange(len(x))!=i
        inv=np.linalg.inv(K[train][:,train])
        k=K[i,train]
        alpha=inv@y[train]
        mu=k@alpha
        sd=np.sqrt((K[i,i]-k@inv@k)*np.mean(y[train]*alpha,axis=0))
        pred.append(lo[i]*np.exp(mu))
        bands.append(lo[i]*np.exp(mu+np.array([[-1.96],[1.96]])*sd))
    a,b=np.array(bands).transpose(1,0,2)
    gp=dict(anchors=anchors,metrics=METRICS,kernel="Matern 3/2",nugget=.12**2,
        alpha=np.linalg.solve(K,y),loo=dict(coverage95=np.mean((a<=hi)&(hi<=b),axis=0),
            lower=a,upper=b,pred=pred,raw_rmse=np.mean((hi-lo)**2,axis=0)**.5,
            corrected_rmse=np.mean((hi-pred)**2,axis=0)**.5),engineering_release=False)
    gp["sha256"]=seal(gp)
    return gp


def fatigue_record(r,include_extremes=True):
    selected=[i for i,c in enumerate(r["cases"]) if not c["case"].startswith(
              ("LC5",) if include_extremes else ("LC5","LC6"))]
    normal=np.array(r["hotspot_tensors"])[selected,:,:,0]
    require(normal.shape==((13 if include_extremes else 9),2,14),"working stress series")
    def at(s,p):
        return native.ref.fatigue(dict(zip([r["cases"][i]["case"] for i in selected],normal[:,s,p])))
    paths=[at(i,j) for i in range(2) for j in range(14)]
    return {k:min(p[k]["safety_factor"] for p in paths) for k in ("K3","K4","Z14")}


def compare(shells,items):
    base,reinforced=shells[0],shells[1]
    def change(pair):
        return abs(pair[0]["hotspot_mpa"]/pair[1]["hotspot_mpa"]-1)*100
    require(all(x["shell181"]>=35000 and x["error_count"]==x["warning_count"]==0
                and len(x["cases"])==15 for pair in shells for x in pair),"shell inventory")
    require(all(pair[1]["shell181"]>pair[0]["shell181"] and change(pair)<1 for pair in shells),"mesh convergence")
    kg=sum(p["total_mass_kg"] for p in items if p["kind"] in
           ("portal diaphragm","flange doubler","cheek doubler"))
    require(abs(kg-4*reinforced[1]["added_kg"])<.0001,"local plate mass")
    for b,r in zip(base,reinforced):
        require(r["hotspot_mpa"]<min(235,b["hotspot_mpa"]) and min(fatigue_record(r).values())>=1,"joint")
    return dict(convergence_pct=list(map(change,shells)),added_kg_vehicle=kg,added_kg_joint=kg/4,
        hotspot_reduction_pct=100*(1-reinforced[1]["hotspot_mpa"]/base[1]["hotspot_mpa"]),
        fatigue=[fatigue_record(x[1]) for x in shells],routine_lc1_4=fatigue_record(reinforced[1],False))
