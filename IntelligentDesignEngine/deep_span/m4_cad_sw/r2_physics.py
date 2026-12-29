"""Serial Stage R2 qualification. Run from the repository with the ANSYS project Python."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from dataclasses import asdict
import gc
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np

from .. import ansys_compiler as ac
from ..elevation_v1.materials_and_joints import deck_plate_gate
from ..l4_physics import run_l4_physics_verify as wave
from ..l4_physics.custom_envelope import stock_custom_profile
from ..m1_physics import graph_dsl as dsl, native, ssot_audit
from ..m1_physics.walkway_swept import path as walk_path
from ..m2_core import mechanics
from ..m2_core.objectives_v2 import utilization
from ..m3_blind import screen
from .campaign import vehicle_inputs
from .session import check_idle, exclusive_session, lock_temp

RUN = Path(r"E:\ANSYS_APDL_Workspace\runs\r2_flagships")
MODELS = Path(r"E:\SolidWorks_CAD_Workspace\models\r2_flagships")
EXPORTS = Path(r"E:\SolidWorks_CAD_Workspace\exports\r2_flagships")
DOCS = Path(__file__).resolve().parents[3] / "docs/l4_wave2/r2_flagships"
FISH = "M1_L3_FISHBELLY_35_4M"
CUSTOM = "C02_DEEP_TWIN_OBS_38M"
C02_RECIPE = (
    "ballast_0", "portal_stays_spatial_xz", "stay_section_79x59x5",
    "framing_haunched_root", "root_depth_delta_180", "web_topology_x_brace",
    "root_160", "mid_140", "outer_120", "leg_140", "tie_100", "web_8",
    "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all", "seat_25",
    "header_280", "tower_clash_clearance_on", "deck_Q355B",
)
require = ac.require


def profile(key):
    if key == "fish":
        return vehicle_inputs()[2][:2]
    env, raw, cap = wave._custom_specs()[1]
    require(key in ("raw", "custom") and raw.name == CUSTOM and cap == 24000., "C02 identity")
    s = raw if key == "raw" else wave.agent.apply_t3(raw, C02_RECIPE)
    if key=="custom":
        s,_=dsl.rewrite_anti_sway_z(s)
    require(s.interface_lock and not s.interface_override_reason and s.name == raw.name
            and s.bridge == raw.bridge and s.access == raw.access and s.arms == raw.arms
            and s.towers == raw.towers and s.rails.positions == raw.rails.positions
            and len(s.rails.positions) == 4 and s.bridge.span == 38000
            and len(s.bridge.obstacles) == 2 and set(s.web_topology) == {"x_brace"},
            "custom interface changed")
    return s, env


def prepare(key):
    spec, env = profile(key)
    with stock_custom_profile(env) if env else nullcontext():
        data = mechanics.prepare(spec)
    if env:
        contours = data[0]["contours"]
        # The parser recentres at the rail midpoint. Retain source coordinates
        # on the immutable bridge spec and only one translated set in CAD.
        delta = np.array([-np.mean(env.rail_seats_mm), 0.])
        np.testing.assert_allclose(contours[0], np.asarray(env.polyline)+delta, atol=1e-7, rtol=0)
        require(len(contours)==len(env.obstacles)+1, "duplicate reference obstacle")
        for obstacle,actual in zip(env.obstacles,contours[1:]):
            np.testing.assert_allclose(actual,np.asarray(obstacle)+delta,atol=1e-7,rtol=0)
        if key == "custom":
            require(ac.seal(contours) == ac.seal(ac.read(DOCS/"raw_m2.json")["contours"]),
                    "raw/tuned bridge geometry differs")
    return spec, data


def save(path, value):
    require(path.resolve() == path and path.is_relative_to(DOCS), "report location")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, default=wave._json_default, ensure_ascii=False,
                               indent=2, allow_nan=False) + "\n", encoding="utf8")


def m2(key, spec, data):
    layout, shop, items, g, signature = data
    audit = ssot_audit.audit_vehicle(spec, data)
    print(key, "SSOT", signature, audit["total_parts"], flush=True)
    basis = mechanics.factor(spec, g)
    analysis = mechanics.analyze(spec, g, basis=basis, band_response=screen.widened)
    stats, field, modal = analysis
    capacity, state, proof = wave.consistent_lambda_cr(
        spec, data, modes=1, screen_top=None, basis=basis, analysis=analysis)
    history = mechanics.states(g)
    roots = {s.label: float(s.lambda_cr) for s in proof["states"]}
    require(not proof["screened"] and len(roots) == len(history) == stats["states"]
            and set(roots) == {f"{s}/{k}" for s, k in history}, "incomplete signed K_G")
    live = []
    for i, (settle, k) in enumerate(history):
        base = g["info"][k]["baseline"]
        if base:
            dy = field[i, :, 1] - field[history.index((settle, base)), :, 1]
            live.append(dict(mechanics.NORM.limits(dy, g), state=f"{settle}/{k}"))
    stats.update(ritz_lambda_cr=stats["lambda_cr"], lambda_cr=capacity,
                 kg_method=proof["method"], kg_state=state.label, kg_states=roots,
                 kg_screened=False, broadband=screen.strict_broadband_gate(stats["frf"]),
                 peak=max(v["acc"] for v in stats["frf"].values()))
    for zone in ("arm", "bay"):
        controlling = max(live, key=lambda v: v[zone+"_ratio"])
        require(abs(controlling[zone+"_ratio"]-stats["live_"+zone]) < 1e-8, "deflection")
        stats[zone+"_mm"] = controlling[zone+"_mm"]
        stats[zone+"_case"] = controlling["state"]
    ratios = utilization(spec, stats, 24000. if key != "fish" else None)
    baseline = ac.read(RUN.parent/"r1_ssot_occt"/"before"/(spec.name+".json"))["hz"][0]
    if key == "custom":
        baseline = max(baseline, ac.read(DOCS/"raw_m2.json")["metrics"]["hz"][0])
    ratios.update(walking_floor=max(.38, .9*baseline)/stats["hz"][0],
                  stress=stats["stress_mpa"]/250., buckling=2.2/capacity)
    dfm, detail = wave.audit_dfm(g, basis, field, spec)
    deck = deck_plate_gate(dict(spec.zones)["deck_walkway"], shop["thickness"],
                           registry=spec.registry())
    clear, _ = screen.clearance(shop["parts"], g, np.concatenate((np.zeros_like(field[:1]), field)),
                                ["unloaded"]+[f"{s}/{k}" for s, k in history])
    failures = [k for k, v in ratios.items() if v > 1]
    failures += [k for k, passed in (("deck", deck["passed"]), ("clearance", clear["clearance_pass"]))
                 if not passed]
    record = dict(vehicle=spec.name, spec=asdict(spec), recipe=C02_RECIPE if key == "custom" else [],
                  contours=layout["contours"], rails=layout["rails"], cuts=layout["cuts"],
                  physics_sha256=signature, parts_sha256=dsl.seal(shop), ssot=audit,
                  metrics=stats, ratios=ratios, failures=failures, deck=deck, loaded_clearance=clear,
                  dfm=asdict(dfm), angles_below_30=[v for v in detail["angle_details"]
                                                   if v["weld_access_angle_deg"] < 30],
                  engineering_release=False)
    save(DOCS/(key+"_m2.json"), record)
    print(key, "M2", stats["kg"], stats["peak"], capacity, failures, "DFM",
          dfm.min_weld_angle_deg, dfm.max_wall_thickness_ratio, flush=True)
    if key != "raw":
        require(not failures, "structural gates")
    else:
        require(stats["rail_kn"] < 0 and stats["peak"] > 6, "raw seed provenance")
    return record


def run_occt_worker(base,worker):
    """Use the pinned PEP 723 worker with all uv writes inside the CAD workspace."""
    from .schema import DEFAULT_TMP_DIR
    def environment(path):
        return dict(dsl.h.show.environment(path),UV_CACHE_DIR=str(Path(DEFAULT_TMP_DIR)/"uv-cache"))
    dsl.h.bind(dsl.h.show.cad, WORKER=worker,environment=environment)(base,True)


def occt(key, spec, data, live=False):
    layout, shop, items, _, signature = data
    base = EXPORTS / "occt" / (spec.name+"_"+dsl.seal(shop)[:12])
    require(base.resolve() == base, "redirected STEP output")
    if live:
        check_idle()
        base.mkdir(exist_ok=True, parents=True)
        ac.put(base/"parts.json", shop)
        ac.put(base/"walk.json", dict(route=walk_path(layout, spec), body=spec.access.body,
               tolerance=spec.access.fabrication_mm, sides=layout["sides"], paths=layout["paths"],
               cuts=layout["cuts"], engineering_release=False))
        worker = Path(dsl.h.__file__).with_name("_occt.py")
        print("OCCT", base, flush=True)
        run_occt_worker(base,worker)
        check_idle()
    proof, cut, contact, access = (ac.read(base/(n+".json")) for n in ("occt", "cut", "contacts", "access"))
    step = base / (spec.name+".step")
    require(proof["parts_sha256"] == dsl.seal(shop) == ac.sha(base/"parts.json")
            and proof["step_sha256"] == ac.sha(step) == contact["step"] == access["step"] == cut["step_sha256"]
            and proof["cut_sha256"] == ac.sha(base/"cut.json")
            and access["walk_sha256"] == ac.sha(base/"walk.json"), "STEP provenance")
    require(proof["internal_mm3"] == proof["bridge_mm3"] == proof["reference_reference_mm3"] == 0
            and not contact["isolated"]
            and contact["sizes"] == [len(items)] and min(proof["clearance_mm"], proof["including_bogie_mm"]) > 0
            and not access["hits"] and all(access["endpoint_checks"]), "OCCT clearance/connectivity")
    by_id = {r["id"]: r for r in cut["items"]}
    require(len(by_id) == len(items) == len(cut["items"]), "OCCT quantity")
    for p in items:
        q = by_id[p["id"]]
        require(math.isclose(p["volume_mm3"], q["volume_mm3"], rel_tol=2e-7)
                and np.allclose(p["centroid_mm"], q["centroid_mm"], atol=1e-4, rtol=0),
                "STEP cut mismatch "+p["id"])
    receipt = dict(step=str(step), physics_sha256=signature, occt=proof, sizes=contact["sizes"],
                   isolated=contact["isolated"], route_hits=access["hits"],
                   endpoints=access["endpoint_checks"], engineering_release=False)
    if live:
        save(DOCS/(key+"_occt.json"), receipt)
    return receipt


LIMITS = dict(kg=.0001, f1=2., f2=2., f3=2., peak=5., stress_mpa=5.,
              live_arm=5., live_bay=5., arm_mm=5., bay_mm=5.,
              rail_kn=5., seat_kn=5., lambda_cr=10.)


def paired_metrics(m, report):
    """Error relative to the native binary result. Keep all states and both directions."""
    summary = report["summary"]
    py = dict(m)
    sw = dict(kg=report["mass_kg"], peak=summary["broadband_peak_acc"],
              **{k: summary[k] for k in ("stress_mpa", "rail_kn", "seat_kn", "lambda_cr")})
    for i in range(3):
        py[f"f{i+1}"] = m["hz"][i]
        sw[f"f{i+1}"] = report["native"]["walking"]["hz"][i]
    for key in ("arm", "bay"):
        sw["live_"+key] = summary["live_"+key]["ratio"]
        sw[key+"_mm"] = summary["live_"+key]["mm"]
    pairs = {}
    for key, limit in LIMITS.items():
        a, b = float(py[key]), float(sw[key])
        require(math.isfinite(a) and math.isfinite(b) and min(a, b) > 0, "nonpositive "+key)
        err = 100.*abs(a/b-1.)
        pairs[key] = dict(m2=a, native=b, error_pct=err, limit_pct=limit, passed=err < limit)
    return pairs


def check_resultants(g, folder, report):
    """Check both ends directly from binary BEAM188 generalized forces on every signed case."""
    from ..m1_physics import results
    beams = g["beams"]
    a, iy, _, iz, _, _, _, _, _, _, h, w, _, _ = np.array(
        [native.rhs_constants(b["section"]) for b in beams]).T
    scale = np.array([1./a, h/(2*iy), w/(2*iz)]).T
    limits = np.array([e["limit"] for e in beams])
    rst = results.reader.read_binary(str(folder/"static0.rst"))
    checks = []
    for index, case in enumerate(report["cases"]):
        raw = ac.fem._read_elements(rst,index,"EMS",len(beams))
        # SMISC,1/2/3 and 14/15/16. Max of four signed corner combinations.
        forces = np.stack([row[:16] for row in raw])
        stresses = np.stack([np.sum(abs(forces[:,j:j+3])*scale,axis=1) for j in (0,13)])
        require(np.isfinite(stresses).all() and np.max(stresses)>0, "invalid binary section forces")
        end, k = np.unravel_index(stresses.argmax(),stresses.shape)
        checks.append(dict(case=case["case"],element=k+1,member=beams[k]["part"],end="IJ"[end],
                           stress_mpa=stresses[end,k],peak_util=np.max(stresses/limits),
                           linearized_smisc_31_40=case["stress_mpa"]))
    return dict(cases=checks, peak=max(checks,key=lambda v:v["stress_mpa"]),
                peak_util=max(c["peak_util"] for c in checks),
                extraction="SMISC 1-3, 14-16. abs(N)/A + abs(My)/Wy + abs(Mz)/Wz at I and J",
                max_linearized_difference_mpa=max(abs(c["stress_mpa"]-c["linearized_smisc_31_40"])
                                                  for c in checks), engineering_release=False)


def solver_inputs(spec, data, step, *, matched=False, integrated=False):
    """Build the exact R2 input bytes without entering the native launcher."""
    require(not (matched and integrated), "ambiguous section model")
    g = dict(native.solver_graph(data[3]))
    g.update(spec=dsl.stock_record(spec), cut=step["occt"]["cut_sha256"],
             step=step["occt"]["step_sha256"], physics_sha256=data[4],
             signed_order=[f"{d}/{tag}" for d, tag in native.states(g)])
    if integrated:
        g["modal_basis"] = "M2_integrated_RHS"
        g["integrals"] = [dict(section=s, properties=native.rhs_constants(s))
                          for s in sorted({tuple(e["section"]) for e in g["beams"]})]
    elif matched:
        g["modal_basis"] = "M2_linear_HREC"
    return g, native.deck(g, spec)


def native_run(key, spec, data, live=False, matched=False, integrated=False):
    """Use the stock v180 launcher, RST reader and v3 multi-stem archive adapter."""
    from ..m1_physics import results
    require(key in ("fish", "custom") and Path(sys.executable) == ac.fem.PYTHON, "R2 interpreter")
    record = ac.read(DOCS/(key+"_m2.json"))
    require(record["engineering_release"] is False and not record["failures"]
            and record["parts_sha256"] == dsl.seal(data[1]) and record["physics_sha256"] == data[4],
            "unqualified vehicle")
    step = occt(key, spec, data)
    g, raw = solver_inputs(spec, data, step, matched=matched, integrated=integrated)
    digest = ac.hashlib.sha256(raw).hexdigest()
    folder = RUN / (spec.name+"_"+digest[:12])
    require(folder.resolve() == folder, "redirected solver directory")
    fast = native.modes(data[3], spec)
    prior = SimpleNamespace(**dict(vars(ac.prior), isolated_env=lambda p:
                            dict(ac.prior.isolated_env(p), ANSYS_LOCK="ON")))
    api = SimpleNamespace(**dict(vars(ac), prior=prior))
    runner = dsl.h.bind(native.av.solve, ac=api, BASE=RUN, batch_folder=lambda name: folder)
    check_idle()
    before = ac.status()
    print("v180", folder, len(native.states(g)), "states", len(g["material_cards"]), "cards", flush=True)
    runner(spec.name, raw, g, live)
    check_idle()
    log = ac.fem.check_log(folder)
    print("RST", log, flush=True)
    require(log["executable_sha256"] == ac.sha(ac.fem.EXE), "solver executable")
    if (folder/"audit.json").exists():
        report = ac.read(folder/"audit.json")
        require(report["graph_sha256"] == ac.seal(g) and all(
                ac.sha(folder/k) == v for k, v in report["files_sha256"].items()), "RST replay")
    else:
        report, _, _ = results.extract(spec, g, folder, fast)
    require(report["engineering_release"] is False and [s["case"] for s in report["cases"]]
            == g["signed_order"], "signed case ordering")
    generalized = None
    measured = report
    if integrated:
        generalized = check_resultants(g,folder,report)
        measured = dict(report,summary=dict(report["summary"],
                       stress_mpa=generalized["peak"]["stress_mpa"],peak_util=generalized["peak_util"]))
    pairs = paired_metrics(record["metrics"], measured)
    # Independently apply exactly the M2 modal truncation and grid to binary DOFs.
    rst = results.reader.read_binary(str(folder/"modal.rst"))
    fields = np.stack([ac._dof(rst, k, len(g["nodes"])) for k in range(36)], 2)
    truncation = {str(n):screen.widened(g, rst.time_values[:n], fields[:,:,:n]) for n in (18,36)}
    del rst, fields
    kg = record["metrics"]["kg_states"]
    signed = [dict(state=s["case"], m2=kg[s["case"]], native=s["lambda_cr"],
                   error_pct=100*abs(kg[s["case"]]/s["lambda_cr"]-1)) for s in report["cases"]]
    print("paired", {k:round(v["error_pct"], 6) for k, v in pairs.items()}, flush=True)
    ticket = ac.archive(folder, report, live)
    after = ac.status()
    require(not ticket["pending"] and not after["pending"] and after["wlb"]
            and all(f["readback"] for f in ticket["files"]), "archive readback")
    evidence = dict(vehicle=spec.name, folder=str(folder), input_sha256=digest,
                    physics_sha256=data[4], parts_sha256=record["parts_sha256"],
                    graph_sha256=ac.seal(g), material_cards=len(g["material_cards"]),
                    files_sha256=report["files_sha256"], log=log, paired=pairs,
                    signed_buckling=signed, summary=measured["summary"],
                    frf=report["frf_broadband"], native_on_m2_grid=truncation,
                    modal_basis=g.get("modal_basis","RATED_prestress"), archive=ticket, wlb_before=before, wlb_after=after,
                    all_passed=all(v["passed"] for v in pairs.values()), engineering_release=False)
    if integrated:
        evidence["integrals"] = g["integrals"]
        evidence["section_force_check"] = generalized
    if live:
        suffix = "_integrated.json" if integrated else "_paired.json" if matched else "_native.json"
        save(DOCS/(key+suffix), evidence)
    print(key, "archive", len(ticket["files"]), "pending", after["pending"],
          "passed", evidence["all_passed"], flush=True)
    return evidence


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("m2", "occt", "native", "replay", "matched", "replay-matched", "integrated", "replay-integrated"))
    parser.add_argument("vehicles", nargs="+", choices=("raw", "fish", "custom"))
    args = parser.parse_args(argv)
    lock_temp()
    with exclusive_session():
        check_idle()
        results = []
        for key in args.vehicles:
            spec, data = prepare(key)
            if args.stage == "m2":
                m2(key, spec, data)
            else:
                require(key != "raw", "raw seed is a comparison only")
                if args.stage == "occt":
                    proof = ac.read(DOCS/(key+"_m2.json"))
                    require(not proof["failures"] and proof["physics_sha256"] == data[4], "M2 gate")
                    occt(key, spec, data, True)
                else:
                    results.append(native_run(key, spec, data, args.stage in ("native","matched","integrated"),
                                              args.stage.endswith("matched"),args.stage.endswith("integrated"))["all_passed"])
            del data
            gc.collect()
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
