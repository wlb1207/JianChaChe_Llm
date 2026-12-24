"""Conditionally negotiated 34 m study. No change to the owner's signed schedule."""
from dataclasses import replace, asdict
from types import FunctionType
from concurrent.futures import ThreadPoolExecutor
import subprocess
import numpy as np

from .. import build_graph,evaluate,Profile
from .. import ansys_compiler as ac, step_exporter as step
from ..ansys_compiler import read,put,require,seal,DOCS
from ..p2 import run_p2_verify as p2
from ..p2.residual_gp import ResidualGPStore,features,evaluate_mpp_robustness,native_constraints
from ..p3 import pareto_negotiation as l3
from ..p3.blind_wide_bench import make
from ..p3.persistent_memory import Memory,VALIDATION
from ..p3.semantic_contract import Session, DATA, intake, obj
from .causal_ablation import ROOT,CACHE,Search,pe,chief,memo,validate_run

FLAGSHIP_34M = make(34000,19000,4200,13200,3000,offset=700.,obstacle=2200.,
                      wind=310.,payload=22.,wheel=11.,maximum=2,hybrid=False,rhs_only=True,
                      rise=2050.)
GP_PATH = DATA/"p4_flagship_anchors.json"
STEP = DOCS/"cad_step/deep_span_p4_FLAGSHIP_34M_final.step"
LOCK = {"root.lower_chord":Profile("RHS",200,200,12),
        "portal_frame":Profile("RHS",160,240,12),"tower":Profile("RHS",140,160,8)}


class Locked(Search):
    def constrain(self,s):
        s = super().constrain(s)
        return replace(s,sections={**s.sections,**LOCK},portal_style="vertical",
                       rail_positions_mm=(-self.owner.gauge_mm/2,self.owner.gauge_mm/2),
                       stays=(),materials={"tower":"6061-T6"},deck_type="steel_grating")


def negotiate(live):
    q = FLAGSHIP_34M
    session = Session("wall_P4_flagship",live,ROOT)
    contract = intake(session,q.text(),q.owner,q.bridge)
    result = l3.negotiate(q,Session("wall_P4_options",live,ROOT),folder=CACHE)
    require(not result["original"]["winner"] and result["feasible"] and not result["approved"],
            "owner boundary not resolved")
    actions = result["options"][result["selected"]]["envelope"]["actions"]
    return contract,result,l3.hypothetical(q,actions)


def design(live):
    contract,discussion,case = negotiate(live)
    plan = chief.session_run(case,17,Session("cold_P4_flagship",live,ROOT),folder=CACHE)
    incumbent = discussion["options"][discussion["selected"]]["winner"]
    front = pe.envelope([incumbent]+plan["front"])
    picks = pe.project_preferences(front)
    require(not any(p["inverted"] for p in picks.values()),"preference inversion")
    locked = memo("flag_locked",[case.record(),{k:asdict(v) for k,v in LOCK.items()},17,240],
                  lambda:Locked(case,17).search(240),live)
    validate_run(locked,case)
    require(locked["front"],"no locked solutions")
    gp = Memory(VALIDATION).gp
    # Screen every locked candidate, not just the preferred point. P3's gate
    # flags f1/f2. For a high-side reserve, impose 0.1 Hz nominal separation.
    safe = [x for x in locked["front"] if x["py"][0]>=3.1 and
            not chief.risk(gp,case,x)["flag"]]
    preferred = chief.knee(safe or locked["front"])
    before,after = pe.hv(front,pe.reference(case.bridge)),locked["hv"]
    return obj(contract=contract,discussion=discussion,plan=plan,preferences=picks,
               front=front,locked=locked["front"],locked_run=seal(locked),
               hv_before=before,hv_after=after,delta_hv=after-before,
               gate=chief.risk(gp,case,preferred),clear_count=len(safe),chosen=preferred,
               requires_approval=True,approved=False)


def export(g,live):
    from ..step_exporter import UV, WORKER, environment, check_step, step_name
    import subprocess
    name = "FLAGSHIP_34M_final"
    folder = ROOT/"cad"/name
    if live and not folder.exists():
        ac.prior.storage().nt.real_directory(folder.parent,create=True)
        folder.mkdir()
        temp = folder/"tmp"
        temp.mkdir()
        put(folder/"graph.json",g.to_json().encode())
        env = environment(temp)
        require(not any("KEY" in k or "TOKEN" in k for k in env),"CAD environment")
        proc = subprocess.run([str(UV),"run","--offline","--no-project","--python",
               str(UV.parents[1]/"python.exe"),"--script",str(WORKER),str(folder)],
               cwd=folder,env=env,stdin=subprocess.DEVNULL,capture_output=True,
               creationflags=subprocess.CREATE_NO_WINDOW)
        put(folder/"worker.log",proc.stdout+proc.stderr)
        require(proc.returncode==0,"OCCT worker")
    receipt = read(folder/"occt.json")
    require(receipt["case"]==name and ac.sha(folder/"graph.json")==g.sha256,"CAD receipt")
    source = folder/step_name(name)
    target = DOCS/"cad_step"/("deep_span_p4_"+name+".step")
    check_step(source,g,receipt)
    if live:
        put(target,source.read_bytes())
    check_step(target,g,receipt)
    return receipt



NOMINAL = "FLAGSHIP_34M_NOMINAL"
MPP = "FLAGSHIP_34M_MPP"


def global_runs(d,live):
    g = build_graph(FLAGSHIP_34M.bridge,pe.spec_from(d["chosen"]["spec"]))
    r = evaluate(g,sensitivities=False)
    require(np.allclose(d["chosen"]["py"],r.responses,rtol=1.e-8),"graph drift")
    c,cr,corner = evaluate_mpp_robustness(g)
    f = p2.native
    native = FunctionType(f.__code__,dict(f.__globals__,ROOT=ROOT),f.__name__)
    gp = Memory(VALIDATION).gp
    require(len(gp.anchors)==19,"P3 GP")
    rows = {}
    ac.status()
    with ThreadPoolExecutor(1) as pool:
        cad = pool.submit(export,g,live)
        for name,(graph,result) in {NOMINAL:(g,r),MPP:(c,cr)}.items():
            for attempt in range(3):
                try:
                    report,ticket,pair,folder = native(name,graph,result,live)
                    break
                except ValueError as e:
                    if not live or "v180 exit 7" not in str(e) or attempt==2:
                        raise
            diagnostics = native_constraints(folder,graph,result,report)
            if name==NOMINAL:
                parent = (folder,g,r,report)
            rows[name] = obj(batch=folder.name,anchor=pair,audit=seal(report),archive=ticket,
                diagnostics=diagnostics,prediction=gp.predict(features(graph,result.responses)),
                **{k:report[k] for k in ("max_force_n","max_moment_nmm","max_sene_relative_l1",
                    "error_count","warning_count","buckling_pass","participation","files_sha256")})
            gp.add(name,graph,pair)
            if live:
                print(name,report["frequencies_hz"],report["lambda_cr"],diagnostics["pass"],flush=True)
        receipt = cad.result()
    if live:
        gp.save(GP_PATH)
    require(len(gp.anchors)==21 and seal(gp.record())==seal(ResidualGPStore.load(GP_PATH).record()),"GP replay")
    return obj(batches=rows,step=receipt,corner=corner,loo=gp.loo()),parent

