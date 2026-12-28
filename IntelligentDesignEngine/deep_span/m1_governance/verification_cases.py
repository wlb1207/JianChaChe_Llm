"""Actual historical evidence import and deterministic counterfactuals."""

import json
from dataclasses import replace
from pathlib import Path

from .data_audit import ROOT, sha
from .identities import (
    Boundary,
    ComputationVersion,
    Fidelity,
    PhysicalDesignVersion,
    RequirementField,
    RequirementVersion,
    ResultReceipt,
    require,
)
from .integrity_guard import audit_design_and_receipt, topology
from .recompute_dag import STAGES, plan_recompute, trace_cache
from .verdict_engine import JT, LEGACY, SolvedBundle, VerdictState, dual_norm

STEP1 = "docs/deep_span_unified_step1_evidence.json"
STEP1_SEAL = "11038430ac70bb38d5ff8fbf7d98c4373cb43307dd8645af5caa93d22b420c71"


def legacy_hash(obj):
    # Old serializer preserves signed zero.
    return sha(
        json.dumps(
            obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    )


def historical_receipt():
    from ..unified.genome import VehicleDesign

    doc = json.loads((ROOT / STEP1).read_bytes())
    require(
        doc.pop("sha256") == legacy_hash(doc) == STEP1_SEAL and doc["engineering_release"] is False,
        "Step1 seal",
    )
    batch = doc["global_batches"][0]
    r = batch["native"]
    folder = Path(batch["location"])
    require(
        folder
        == Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_unified_step1_20261224\ansys\MFG_16_4M_MOTHER"),
        "unexpected historical location",
    )
    files = r["files_sha256"]
    data = {}
    for name in ("graph.json", "frame.inp", "launch.json"):
        p = folder / name
        require(
            not any(q.is_symlink() or q.is_junction() for q in (p, *p.parents)), "redirected metadata"
        )
        data[name] = p.read_bytes()
        require(sha(data[name]) == files[name], "local metadata " + name)
    g = json.loads(data["graph.json"])
    launch = json.loads(data["launch.json"])
    require(
        launch["exit_code"] == r["error_count"] == r["warning_count"] == 0
        and launch["input_sha256"] == files["frame.inp"]
        and r["graph_sha256"] == files["graph.json"]
        and r["graph_sha256"].encode() in data["frame.inp"]
        and g["info"] == batch["load_book"]
        and len(g["beams"]) == r["beam188"] == 650
        and len(r["cases"]) == 15,
        "historical binding",
    )
    v = VehicleDesign(**g["design"])
    require(v.digest() == batch["design_sha256"], "vehicle")
    phys = PhysicalDesignVersion.from_vehicle_design(v, graph=g)
    require(not topology(phys, None), "reference graph integrity")
    req = RequirementVersion(
        {
            "operating_load_kn": RequirementField(
                v.fields["payload_kn"], "kN", "Step1 design.payload_kn"
            ),
            "rated_capacity_kn": RequirementField(
                15, "kN", "A2 mandatory minimum, not a certified rating"
            ),
            "wheel_kn": RequirementField(v.fields["wheel_kn"], "kN", "Step1 design.wheel_kn"),
        }
    )
    comp = ComputationVersion(
        Fidelity.L1_FAST_BEAM,
        Boundary.WALKING_SINGLE_UZ,
        g["info"],
        "ANSYS 18.0 BEAM188/MASS21 (native beam, L1 idealization)",
        "Step1 total UY, 15 cases",
        LEGACY,
        ("stress", "arm", "bay", "wheel_n"),
    )
    for k, s in (("max_force_n", slice(0, 3)), ("max_moment_nmm", slice(3, 6))):
        require(max(abs(v) for c in r["cases"] for v in c["residual"][s]) == r[k], "residual " + k)
    receipt = ResultReceipt.issue(
        req,
        phys,
        comp,
        receipt_id=r["batch"] + "/" + legacy_hash(r),
        artifact_sha256=files,
        solver_exit_code=launch["exit_code"],
        force_residual_n=r["max_force_n"],
        moment_residual_nmm=r["max_moment_nmm"],
        margins={
            "stress": 235 - r["stress_mpa"],
            "arm": 1 - r["tip_ratio"],
            "bay": 1 - r["mid_ratio"],
            "wheel_n": 1000 * r["wheel_limit_kn"] - r["wheel_n"],
        },
        unverified_items=("rated test", "archived binary readback", "human release"),
        human_sign_off={
            "status": "UNSIGNED",
            "origin": "retrospective import of sealed Step1 native audit",
        },
    )
    require(receipt.valid_seal, "receipt")
    return req, phys, comp, receipt


def edit_member(phys, old, **edits):
    return replace(phys, members=tuple(replace(m, **edits) if m == old else m for m in phys.members))


def sabotage(req, phys, comp, receipt):
    diagonal = next(m for m in phys.members if m.group == "gravity diagonal")
    chord = next(m for m in phys.members if m.group == "root chord")
    broken = replace(phys, members=tuple(m for m in phys.members if m != diagonal))
    rotated = edit_member(phys, chord, local_axis_angle_deg=90)
    braking = replace(comp, boundary=Boundary.BRAKING_MULTI_UZ)
    tests = {}
    for key, p, c, ref, code, victim in [
        ("missing_diagonal", broken, comp, phys, "MISSING_MEMBER", diagonal),
        ("rotated_chord", rotated, comp, phys, "ORIENTATION_TAMPERING", chord),
        ("stale_native", phys, braking, phys, "STALE_RECEIPT_MISMATCH", None),
    ]:
        result = audit_design_and_receipt(req, p, c, receipt, ref)
        require(result["action"] == "BLOCKED" and code in result["codes"], key)
        item = next(x for x in result["findings"] if x["code"] == code)
        if victim:
            require(
                result["verdict"] == VerdictState.FAIL
                and "PHYSICS_HASH_MISMATCH" in result["codes"]
                and item["member_id"] == victim.member_id
                and item["panel"] == victim.panel,
                "localization",
            )
        else:
            require(
                result["verdict"] == VerdictState.UNVERIFIED
                and item["receipt_id"] == receipt.receipt_id
                and item["receipt_sha256"] == receipt.receipt_sha256
                and item["mismatches"]["computation_sha256"]
                == {"expected": c.computation_sha256, "stale": comp.computation_sha256},
                "stale binding",
            )
        tests[key] = result
    return tests


def plan_examples(req, phys, comp):
    def wheel(**kw):
        return replace(req, entries=dict(req.entries, wheel_kn=replace(req.entries["wheel_kn"], **kw)))

    m = next(m for m in phys.members if m.group == "root chord")
    h, b, t = m.section_H_B_t
    plans = {}
    for key, q, p, c, first in [
        ("paraphrase", wheel(provenance="Equivalent wheel restriction"), phys, comp, 10),
        ("limit", wheel(value=33), phys, comp, 8),
        ("stock", req, edit_member(phys, m, section_H_B_t=(h, b, t + 1)), comp, 3),
        ("material", req, edit_member(phys, m, material_grade="Q460C"), comp, 3),
        (
            "obstacle",
            req,
            replace(phys, bridge_profile=dict(phys.bridge_profile, obstacles=((0, 500),))),
            comp,
            1,
        ),
        ("boundary", req, phys, replace(comp, boundary=Boundary.BRAKING_MULTI_UZ), 6),
        ("norm", req, phys, replace(comp, norm_contract_id=JT), 8),
    ]:
        plan = plan_recompute(req, q, phys, p, comp, c)
        require(plan["invalidated"] == list(STAGES[first:]), "cache " + key)
        plans[key] = plan
    return plans


def multi_turn(req, phys, comp):
    reworded = replace(
        req,
        entries=dict(
            req.entries, wheel_kn=replace(req.entries["wheel_kn"], provenance="Paraphrased wheel limit")
        ),
    )
    limited = replace(
        reworded, entries=dict(reworded.entries, wheel_kn=replace(reworded.entries["wheel_kn"], value=33))
    )
    m = next(m for m in phys.members if m.group == "root chord")
    steel = edit_member(phys, m, material_grade="Q460C")
    braking = replace(comp, boundary=Boundary.BRAKING_MULTI_UZ)
    trace = trace_cache(
        [
            ("cold", req, phys, comp),
            ("paraphrase", reworded, phys, comp),
            ("limit", limited, phys, comp),
            ("stock", limited, steel, comp),
            ("braking", limited, steel, braking),
            ("net live", limited, steel, replace(braking, norm_contract_id=JT)),
            ("restore", req, phys, comp),
        ]
    )
    require([t["misses"] for t in trace] == [9, 0, 2, 7, 4, 2, 0], "multi-turn reuse")
    return trace


def norm_example(req, phys):
    # Deliberate signed-displacement fixture. No synthetic numbers enter the native receipt.
    req = replace(req, entries=dict(req.entries, operating_load_kn=RequirementField(12, "kN", "fixture")))
    comp = ComputationVersion(
        "L1_FAST_BEAM",
        "WALKING_SINGLE_UZ",
        {"LC1": {}, "LC2": {"rated_test_kn": 15}},
        "fixture",
        "signed nodal Y",
        JT,
    )
    rails = sorted({s.station_mm for s in phys.supports})
    x = [p[0] for p in phys.nodes]
    arm = rails[0] - min(x)
    bay = rails[1] - rails[0]
    dead = [0.0] * len(x)
    total = dead.copy()
    i = x.index(min(x))
    j = min(range(len(x)), key=lambda n: abs(x[n] - sum(rails) / 2))
    dead[i], total[i] = -arm * 0.0002, -arm * 0.003
    dead[j], total[j] = -bay * 0.0002, -bay * 0.0016
    bundle = SolvedBundle(
        phys.physics_sha256, comp.computation_sha256, {"LC1": dead, "LC2": total}, ("LC2",), "LC2"
    )
    out = dual_norm(req, phys, comp, bundle)
    require(out["flips"] == ["arm", "bay", "overall"], "dual flip")
    unrated = dual_norm(req, phys, comp, replace(bundle, rated_case=None))
    require(unrated["contracts"][LEGACY]["overall"] == "UNVERIFIED", "rated veto")
    return {
        "source": "synthetic signed nodal fixture on historical geometry",
        "with_rated": out,
        "without_rated": unrated,
        "fixture": {
            "arm_node": i + 1,
            "bay_node": j + 1,
            "dead_mm": [dead[i], dead[j]],
            "total_mm": [total[i], total[j]],
        },
    }
