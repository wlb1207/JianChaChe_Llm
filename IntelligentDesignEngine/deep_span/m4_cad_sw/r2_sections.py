"""C02 crossing-member stock decision with fixed bridge and equalizer geometry."""
from __future__ import annotations

from dataclasses import replace
import gc
import math
from pathlib import Path
import sys

from . import r2_physics as rp
from .bundle import digest,read
from .hierarchy import require
from .session import check_idle,exclusive_session,lock_temp
from .r2_worker import SCIENCE,RUN_ID,DOCS

PREVIOUS=DOCS/"C02_50x40_comparison.json"
TABLE=DOCS/"C02_web_sections.json"
SIZES=((50,40,4),(50,50,4),(60,60,4),(60,60,5))
LIMIT_FACTOR=math.sqrt(1.+math.pi**2/12.)


def preserve():
    """Keep original signed values and receipts even after the candidate is superseded."""
    from .proof import verify_native
    if PREVIOUS.exists():
        return history()
    m=read(DOCS/"custom_m2.json")
    step=read(DOCS/"custom_occt.json")
    require(m["spec"]["x_web_section"]==list(SIZES[0]) and
            m["physics_sha256"]==step["physics_sha256"],"wrong C02 control")
    check=rp.stability_checks.slenderness_screen(m["metrics"]["stability"]["members"])
    require(not check["passed"],"no rejected C02 section")
    solutions={}
    for stage in ("native","paired","integrated"):
        job=read(DOCS/("custom_"+stage+".json"))
        if job.get("run_id")!=RUN_ID or job["physics_sha256"]!=m["physics_sha256"]:
            continue
        verify_native(job,m)
        solutions[stage]=job
    require("native" in solutions,"missing original C02 comparison")
    rp.save(PREVIOUS,dict(run_id=RUN_ID,accepted=False,engineering_release=False,
                         reason="GB 50017 7.4.6(2) compression length screen, K=1 study",
                         initial_m2=m,occt=step,studies=solutions,slenderness=check))
    return history()


def history(verify_files=False):
    from .proof import verify_native
    original=read(PREVIOUS)
    m=original["initial_m2"]
    step=original["occt"]
    require(original["run_id"]==m["run_id"]==RUN_ID and original["accepted"] is False
            and not original["slenderness"]["passed"] and original["slenderness"]==
            rp.stability_checks.slenderness_screen(m["metrics"]["stability"]["members"])
            and m["spec"]["x_web_section"]==list(SIZES[0]) and
            step["physics_sha256"]==m["physics_sha256"] and
            digest(Path(step["step"]))==step["occt"]["step_sha256"] and
            "native" in original["studies"],"C02 predecessor inventory")
    for job in original["studies"].values():
        verify_native(job,m,verify_files=verify_files)
    return original


def stock_trial(section):
    base,env=rp.profile("custom")
    spec=replace(base,x_web_section=section)
    with rp.stock_custom_profile(env):
        layout,shop,items,g,signature=rp.mechanics.prepare(spec)
    basis=rp.mechanics.factor(spec,g)
    stats,u,_=rp.mechanics.analyze(spec,g,basis=basis,band_response=rp.screen.widened)
    signed=rp.logistics.signed_resultants(g,basis,u)
    labels=[f"{d}/{tag}" for d,tag in rp.mechanics.states(g)]
    check=rp.stability_checks.member_checks(spec,layout,items,g,signed,labels)
    support=rp.stability_checks.support_audit(g,basis,u,rp.mechanics.states(g),2.)
    dfm,_=rp.wave.audit_dfm(g,basis,u,spec,resultants=signed)
    register=spec.registry()
    stock=rp.stability_checks.stock_audit(items,register)
    # A sizing sensitivity, not a claim that unequal ramp X members satisfy
    # the equal-length assumptions in 7.4.2. Keep full lengths for the K=1
    # member ledger. Also test the upper length factor from (7.4.2-2) at
    # N0/N=1 for all crossed gravity diagonals, including non-centred bays.
    extended=[]
    for row in check["members"]:
        if row["kind"]!="gravity diagonal":
            continue
        beam=g["beams"][row["element"]-1]
        lim=rp.stability_checks.box_limits(beam["section"],register[row["grade"]],
                                          row["length_mm"]*LIMIT_FACTOR,row["design_limit_mpa"])
        extended.append(dict(row,**lim,column_ratio=row["compression_n"]/lim["capacity_n"]))
    challenge=rp.stability_checks.slenderness_screen(extended)
    c=check["slenderness"]
    max_stress=max(r["column_ratio"] for r in extended)
    rail=min(t["worst_rail"]["min_rail_kn"] for t in support["scenarios"])
    peak=max(v["acc"] for v in stats["frf"].values())
    ratios=rp.utilization(spec,stats,24000.)
    base_ok=(check["passed"] and support["passed"] and rail>=6. and dfm.passed and
             stock["passed"] and peak<=6. and max(ratios.values())<=1.)
    return dict(size=list(section),kg=float(stats["kg"]),physics_sha256=signature,
                parts_sha256=rp.dsl.seal(shop),peak=peak,stress_mpa=stats["stress_mpa"],
                min_rail_kn=rail,angle_deg=dfm.min_weld_angle_deg,
                maximum_slenderness=c["maximum"]["slenderness"],outside=len(c["failed_parts"]),
                maximum_util=check["governing_column"]["column_ratio"],
                challenge_count=len(extended),challenge_max=challenge["maximum"]["slenderness"],
                challenge_util=max_stress,challenge_outside=len(challenge["failed_parts"]),
                base_passed=bool(base_ok),robust=bool(base_ok and challenge["passed"] and max_stress<=1.),
                engineering_release=False)


def sweep():
    control=preserve()
    trials=[]
    for size in SIZES:
        row=stock_trial(size)
        trials.append(row)
        print("C02",row,flush=True)
        gc.collect()
    require(trials[0]["physics_sha256"]==control["initial_m2"]["physics_sha256"],"control drift")
    selected=min((r for r in trials if r["robust"]),key=lambda r:r["kg"])
    rp.save(TABLE,dict(vehicle=rp.CUSTOM,run_id=RUN_ID,selected=selected["size"],trials=trials,
                       factor=LIMIT_FACTOR,previous_sha256=digest(PREVIOUS),engineering_release=False))
    print("Selected C02",selected["size"],flush=True)


def verify(m,replay=False):
    past=history(replay)
    doc=read(TABLE)
    rows=doc["trials"]
    old=past["initial_m2"]
    chosen=min((r for r in rows if r["robust"]),key=lambda r:r["kg"])
    require(doc["run_id"]==RUN_ID and doc["previous_sha256"]==digest(PREVIOUS) and
            doc["factor"]==LIMIT_FACTOR and [tuple(r["size"]) for r in rows]==list(SIZES) and
            rows[0]["physics_sha256"]==old["physics_sha256"]!=m["physics_sha256"] and
            dict(old["spec"],x_web_section=chosen["size"])==m["spec"] and
            chosen["size"]==doc["selected"] and chosen["physics_sha256"]==m["physics_sha256"] and
            chosen["parts_sha256"]==m["parts_sha256"] and not chosen["outside"] and
            not chosen["challenge_outside"] and math.isclose(chosen["peak"],m["metrics"]["peak"],rel_tol=1.e-6),
            "stock selection drift")
    if replay:
        for size,row in zip(SIZES,rows,strict=True):
            for k,value in stock_trial(size).items():
                valid=math.isclose(value,row[k],rel_tol=1.e-6) if isinstance(value,float) else value==row[k]
                require(valid,"stock trial changed "+k)
            gc.collect()
    return dict(doc,prior_native=list(past["studies"]),rejected=past["slenderness"])


if __name__=="__main__":
    lock_temp()
    with exclusive_session():
        check_idle()
        require(Path(sys.executable)==SCIENCE,"wrong stock trial interpreter")
        sweep()
