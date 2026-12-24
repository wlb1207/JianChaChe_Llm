"""Log residual kriging and held-out studentized interval diagnostics."""
from dataclasses import replace
from pathlib import Path
import numpy as np
from .. import build_graph, evaluate, GraphJoint
from ..ansys_compiler import put, read, seal, require
from .pareto_engine import score

STORE = Path(__file__).resolve().parents[1]/"data"/"multifidelity_ansys_anchors.json"
TARGETS = ("f1_hz","f2_hz","tip_mm","mid_mm","wheel_n")
# Fixed physical scales avoid fitting length scales on validation targets.
SCALES = dict(span_m=25,cantilever_ratio=.25,depth_to_span=.08,rail_count=2,
              box_fraction=.4,chs_fraction=.7,grating_flag=2,stay_flag=2,
              py_f1_hz=3,py_tip_mm=35,py_mid_mm=10,wheel_n=30000)
PRIOR = np.array([.22,.22,.25,.3,.08])


def features(g,py):
    xs,rails = g.layout.stations,g.layout.rail_positions_mm
    span = g.bridge.deck_total_width_mm
    def fraction(f):
        return sum(m.profile.family==f for m in g.members)/len(g.members)
    return dict(span_m=span/1000,cantilever_ratio=max(rails[0]-xs[0],xs[-1]-rails[-1])/span,
                depth_to_span=max(h for _,h in g.layout.depth_parameters)/span,
                rail_count=len(rails),box_fraction=fraction("BOX"),chs_fraction=fraction("CHS"),
                grating_flag=int(g.spec.deck_type=="steel_grating"),stay_flag=int(bool(g.spec.stays)),
                py_f1_hz=py[0],py_tip_mm=py[6],py_mid_mm=py[7],wheel_n=py[8],engineering_release=False)


def feature_row(f):
    return np.array([f[k]/v for k,v in SCALES.items()])


def values(item):
    return [*item["frequencies_hz"][:2],*(item[k] for k in TARGETS[2:])]


def kernel(x,y):
    r = np.sqrt(3*((x[:,None,:]-y)**2).sum(2))
    return (1+r)*np.exp(-r)


class ResidualGPStore:
    """Independent Matérn 3/2 residuals, common correlation, 0.12-sigma nugget."""
    def __init__(self,anchors=()):
        self.anchors = list(anchors)

    def add(self,label,g,paired):
        require(g.sha256==paired["graph_sha256"] and
                all(a["graph_sha256"]!=g.sha256 for a in self.anchors),"duplicate or mismatched anchor")
        py = paired["python"]
        self.anchors.append(dict(label=label,features=features(g,[*py["frequencies_hz"],*values(py)[2:]]),
            graph_sha256=g.sha256,python=values(py),ansys=values(paired["ansys"]),
            anchor_sha256=seal(paired),engineering_release=False))

    def record(self):
        return dict(targets=TARGETS,anchors=self.anchors,sha256=seal(self.anchors),engineering_release=False)

    def save(self,path=STORE):
        path.parent.mkdir(exist_ok=True)
        put(path,self.record())

    @classmethod
    def load(cls,path=STORE):
        data = read(path)
        require(seal(data["anchors"])==data["sha256"] and tuple(data["targets"])==TARGETS,"anchor seal")
        return cls(data["anchors"])

    def _fit(self):
        x = np.array([feature_row(a["features"]) for a in self.anchors])
        lo,hi = [np.array([a[k] for a in self.anchors]) for k in ("python","ansys")]
        y = np.log(hi/lo)
        inv = np.linalg.inv(kernel(x,x)+.12**2*np.eye(len(x)))
        return x,inv,inv@y,lo,hi

    @staticmethod
    def _scale(inv,alpha):
        # Standardize exact deleted residuals by deleted predictive std.
        z = abs(alpha)/np.sqrt(np.diag(inv)[:,None])/PRIOR
        n = len(z)
        rank = min(n,int(np.ceil(.95*(n+1))))
        return np.partition(z,rank-1,axis=0)[rank-1]

    def predict(self,f):
        x,inv,alpha,_,_ = self._fit()
        k = kernel(feature_row(f)[None,:],x)[0]
        mean = k@alpha
        std = PRIOR*np.sqrt(max(0.,1+.12**2-k@inv@k))
        return dict(delta_mean=mean,delta_std=std,half_log95=std*self._scale(inv,alpha),
                    engineering_release=False)

    def acquisition(self,f,clearance_mm,wheel_limit_n=33000):
        pred = self.predict(f)
        hz = f["py_f1_hz"]*np.exp(pred["delta_mean"][0])
        near = min(abs(hz-1.5),abs(hz-3))
        return float(np.mean(pred["delta_std"]/PRIOR)+.6*np.exp(-near/.25)
                     +.2*np.exp(-abs(clearance_mm-150)/15)
                     +.3*np.exp(-abs(f["wheel_n"]/wheel_limit_n-1)/.12))

    def loo(self):
        """Nested calibration. Held-out value never enters its own multiplier.
        At n<19 the finite maximum is empirical, with no 95% guarantee.
        """
        _,inv,alpha,low,high = self._fit()
        mean = np.log(high/low)-alpha/np.diag(inv)[:,None]
        std = PRIOR/np.sqrt(np.diag(inv)[:,None])
        scales = []
        for j in range(len(low)):
            subset = ResidualGPStore(self.anchors[:j]+self.anchors[j+1:])
            scales.append(self._scale(*subset._fit()[1:3]))
        pred = low*np.exp(mean)
        left,right = (pred*np.exp(s*std*scales) for s in (-1,1))
        cover = (left<=high)&(right>=high)
        # Near-band false safe classifications among ordered f1/f2, without
        # assuming the second mode is necessarily a participating mode.
        py,native = low[:,:2],high[:,:2]
        risk = ((py<1.5)|(py>3))&(native>=1.5)&(native<=3)
        caught = risk&(left[:,:2]<=3)&(right[:,:2]>=1.5)
        return dict(n=len(low),rmse=np.sqrt(np.mean((pred-high)**2,0)),picp95=cover.mean(0),
                    raw_rmse=np.sqrt(np.mean((low-high)**2,0)),pred=pred,lower=left,upper=right,
                    empirical_scale=self._scale(inv,alpha),false_safe=int(risk.sum()),
                    intercepted=int(caught.sum()),rate=float(caught.sum()/risk.sum()) if risk.any() else None,
                    engineering_release=False)


def evaluate_mpp_robustness(g,native=None):
    """Simultaneous adverse corner. Extra tread mass acts at panel centroids.
    Retain the deck stiffness and the nominal grating drag in both models.
    """
    nominal = evaluate(g,sensitivities=False).takeoff
    s = g.spec
    sections = s.sections.copy()
    for m in g.members:
        p = m.profile
        walls = {k:getattr(p,k)-.3 for k in p.dimensions if k in ("t","tw","tf")}
        if walls:
            sections[m.design_key] = replace(p,**walls)
    tread = tuple(GraphJoint(int(i+1),"tread_extra",float(.05*mass/4),0.)
                  for ids,mass in zip(nominal.corners,nominal.plate_kg) for i in ids)
    corner = replace(s,sections=sections,rated_payload_kn=1.05*s.rated_payload_kn,
                     point_load_min_kn=1.05*s.point_load_min_kn,
                     settlement_mm=s.settlement_mm+int(len(s.rail_positions_mm)>=3))
    graph = build_graph(g.bridge,corner)
    graph = replace(graph,joints=graph.joints+tread)
    r = evaluate(graph,sensitivities=False)
    row = score(graph,r)
    out = dict(python_pass=row["cv"]==0,row=row,extra_kg=sum(x.mass_kg for x in tread),
               engineering_release=False)
    if native is not None:
        out["native"] = native(graph,r)
        out["both_pass"] = out["python_pass"] and out["native"]["pass"]
    return graph,r,out



def native_constraints(folder,g,r,report):
    """Use native beam end stresses and forces with the P1 resistance laws."""
    from .. import ansys_compiler as ac, buckling_phi, local_stability
    from ..solver_and_sensitivity import _rail_audit
    from .pareto_engine import band_margin
    v = r.takeoff
    forces = np.zeros((len(g.members),3))
    for group,(slack,indices) in enumerate(ac.groups(r)):
        rst,ids = ac._rst(folder,f"static{group}",g,v,slack)
        for k in range(len(indices)):
            ems = ac.fem._read_elements(rst,k,"EMS",len(ids))
            stress = np.array([e[30:40] for e in ems]).reshape(len(ids),2,5)
            normal = (abs(stress[:,:,0])+abs(stress[:,:,1:3]).max(2)
                      +abs(stress[:,:,3:]).max(2)).max(1)
            axial = np.array([(e[0],e[13]) for e in ems])
            forces[ids] = np.maximum(forces[ids],np.c_[normal,-axial.min(1),abs(axial).max(1)])
    capacity = {j.node_id:j.capacity_factor for j in g.joints if j.kind=="doubler"}
    check = []
    for i,(m,p,mat) in enumerate(zip(g.members,v.sec,v.mats)):
        fy = mat["yieldStrengthMpa"]
        allowable = min(mat["allowableComboAMpa"],mat["weldedHazStrengthMpa"]/1.48)
        mu = .9 if m.group.endswith("_chord") else .8 if m.group in (
            "diag_web","vertical_web","x_brace","k_brace") else 1.
        slender = mu*(m.buckling_length_mm or v.length[i])/min(p.ry,p.rz)
        phi = buckling_phi(m.profile,slender,mat["elasticModulusMpa"],fy,m.material)
        stress,compression,axial = forces[i]
        factor = min(capacity.get(n,1.) for n in (m.ni,m.nj))
        check.append([stress/allowable,compression/(p.area*allowable*phi),
                      local_stability(m.profile,fy,slender)["utilization"],
                      axial/(.6*p.area*allowable*factor)])
    reactions = np.zeros_like(r.reactions)
    supports = np.array([c["support_n"] for c in report["cases"]])
    reactions[[6*(s.node_id-1)+1 for s in g.supports]] = supports.T
    contact = supports[[c.name!="LC5" for c in r.cases]].min()
    d = _rail_audit(g,v,reactions,r.cases)
    limit = np.r_[np.max(check,axis=0),report["wheel_n"]/(1000*g.spec.wheel_limit_kn)]
    margin = band_margin(report["frequencies_hz"],report["participation"])
    ok = (max(limit)<=1 and margin>0 and d["kq"]>=1.5 and d["adhesion_reserve_n"]>=0
          and contact>0 and report["buckling_pass"] and r.diagnostics["clearance_mm"]>=150)
    return {**d,"min_contact_n":contact,"ratios":limit,"margin_hz":margin,"pass":bool(ok)}

