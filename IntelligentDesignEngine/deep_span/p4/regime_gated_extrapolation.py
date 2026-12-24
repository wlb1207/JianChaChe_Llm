"""Frozen transfer study. Three disk policies with identical lower-level budgets."""
import numpy as np
from ..p3.blind_wide_bench import make, TRAIN, BLIND
from ..p3.persistent_memory import Memory, vector
from ..p3.semantic_contract import DATA, obj
from ..ansys_compiler import seal, put, read, require
from .causal_ablation import ROOT, IDS, ALL, ARMS, SEEDS, BUDGET, Search, memo, parallel, validate_run, pe, chief

SOURCES = {"DS_16_MOTHER":TRAIN["DS_16_MOTHER"],
           "T_20":make(20000,8100,3400,5200,2450,wind=150),
           "DS_24_WIND_CHS":TRAIN["DS_24_WIND_CHS"]}
TARGETS = {
    "H_26_COASTAL_OBS":make(26000,9800,3650,7500,2650,offset=300,obstacle=1400,wind=310,wheel=30),
    "H_WIDE_28":BLIND["H_WIDE_28"],
    "H_34_ASYM_SKEW":make(34000,14900,4100,9800,2950,offset=950,wind=150,rise=1850),
    "H_WIDE_38":BLIND["H_WIDE_38"],
    "H_42_HEAVY_BOX":make(42000,21500,4500,16000,3100,payload=25,wheel=35),
    "H_WIDE_46":BLIND["H_WIDE_46"]}
MODES = ("Cold-Disk","Ungated-Evolved-Disk","Regime-Gated")
FOLDER = DATA/"p4_train_memory"
SCALES = (.07,90.,.055,.80)
GATE = 1.5


def regime(case):
    v = vector(case)
    # Available load per nominal pair of driven wheels on each existing rail
    # divided by payload. Divide by two for a single-wheel capacity index.
    return [v["cantilever_ratio"],v["wind_pa"],v["obstacle_ratio"],
            v["rail_count"]*v["wheel_limit_kn"]/case.owner.payload_kn]


def similarity_gate(source,target,d_gate=GATE):
    distance = float(np.linalg.norm((np.asarray(source)-target)/SCALES))
    require(np.isfinite(distance) and d_gate>=0,"regime input")
    return obj(distance=distance,admit=distance<=d_gate,threshold=d_gate)


def freeze(live):
    record = obj(sources={n:q.record() for n,q in SOURCES.items()},
                 targets={n:q.record() for n,q in TARGETS.items()},
                 arms=ARMS,ablation={n:ALL[n].record() for n in IDS},seeds=SEEDS,
                 gate=GATE,scales=SCALES,transfer_seed=17,budget=BUDGET)
    path = ROOT/"protocol.json"
    if live:
        put(path,record)
    require(seal(record)==seal(read(path)),"frozen schedule")
    return seal(record)



def train_one(name,live):
    case = SOURCES[name]
    first = memo("train_ref_"+name,case.record(),lambda:Search(case,17).search(60),live)
    second = memo("train_next_"+name,[case.record(),first["ids"]],
                  lambda:Search(case,41).search(180,first["ids"]),live)
    front = pe.envelope(first["front"]+second["front"])
    # Credit only a new nondominated design that adds exclusive dominated volume.
    def lift(x):
        return float(pe.hv(first["front"]+[x],pe.reference(case.bridge))-first["hv"])
    best = max(front,key=lift)
    s = pe.spec_from(best["spec"])
    require(Search(case,17).trial(s).row["cv"]==0 and lift(best)>0,"unverified training gain")
    dm = (100*(best["axes"][0]/chief.knee(first["front"])["axes"][0]-1)
          if first["front"] else 0.)
    return obj(row=best,gain=lift(best),dm=dm,proof=seal([first,second]))


def train(live):
    runs = parallel(train_one,list(SOURCES),live)
    mem = Memory(FOLDER,create=live)
    keys = set()
    for name,case in SOURCES.items():
        result = runs[name]
        row = result["row"]
        spec = pe.spec_from(row["spec"])
        rec = chief.recipe(spec,"wind" if spec.deck_type=="steel_grating" else "stiffen")
        proof = obj(trial=row,verified=True,trial_sha256=seal(row),delta_hv=result["gain"],
                    delta_mass_pct=result["dm"])
        key = mem.admit(name,vector(case),rec,proof)
        require(key and mem.skills[key]["evidence"]==seal(row),"skill admission")
        mem.skills[key].update(regime=regime(case),training_sha256=result["proof"])
        keys.add(key)
    require(set(mem.skills)==keys and not mem.cases,"training leakage")
    if live:
        mem.save()
    require(seal(mem.skills)==seal(Memory(FOLDER).skills),"memory mismatch")
    return runs


def transfer_job(key,live):
    name,mode = key
    q = TARGETS[name]
    # No conversation or GP feedback. The only intervention is disk seeding.
    skills = [] if mode==MODES[0] else Memory(FOLDER).retrieve(vector(q))
    gates = {x["source"]:similarity_gate(x["regime"],regime(q)) for x in skills}
    if mode==MODES[2]:
        skills = [x for x in skills if gates[x["source"]]["admit"]]
    result = memo("transfer_"+name+"_"+str(MODES.index(mode)),[q.record(),skills,17,BUDGET],
                  lambda:Search(q,17,skills=skills).search(BUDGET),live)
    return dict(validate_run(result,q),warm=result["warm_seeds"],sources=[s["source"] for s in skills],
                gates=gates,prior_turns=0)


def experiment(live):
    training = train(live)
    results = parallel(transfer_job,[(name,m) for name in TARGETS for m in MODES],live)
    table = {}
    for n in TARGETS:
        rows = {m:results[n,m] for m in MODES}
        cold,raw,filtered = (rows[m] for m in MODES)
        if not filtered["sources"]:
            require(cold["digest"]==filtered["digest"],"non-neutral fallback")
        for row in rows.values():
            row["adverse"] = bool(row["hv"]<cold["hv"]-1.e-12)
        table[n] = rows
    return obj(rows=table,training=training,threshold=GATE,scales=SCALES)

