"""Authoritative universal design, steering, and evidence-bound handoff."""
from __future__ import annotations

from typing import Mapping

from .contracts import (PROVENANCE_KEYS, UNIVERSAL_SCHEMA, UniversalDesignRequest,
                        _to_plain, canonical_sha256, compute_response_sha256, require_research_only,
                        neutral_copy, verify_response_seal)
from .decisions import decide, evolution
from .envelopes import build_contract, output_folder, write_new


def request_model(request):
    return request if isinstance(request, UniversalDesignRequest) else UniversalDesignRequest.from_dict(request)


def _seal(body):
    result = _to_plain(body)
    require_research_only(result)
    result["response_sha256"] = compute_response_sha256(result)
    return result


def _evidence(body, candidate):
    return canonical_sha256({
        "candidate_evidence_sha256": candidate["evidence_sha256"],
        "envelope_sha256": body["envelope"]["envelope_sha256"],
        "events_sha256": body["evolution_panel"]["events_sha256"],
        "steering_history": body["steering_history"],
        "engineering_release": False,
    })


def _select(body, choice):
    history = body["steering_history"] + [choice]
    selected = next((c for c in body["candidates"] if c["design_id"] == choice["selected_design_id"]), None)
    result = dict(body, steering_history=history, **{k: v for k, v in choice.items() if k != "schema"})
    for key in (*PROVENANCE_KEYS, "selected", "provenance", "reaction_gate", "surrogate_screen"):
        result.pop(key, None)
    if selected:
        if not selected["hard_gates_passed"] or choice["decision_status"] != "READY":
            raise ValueError("invalid winner")
        provenance = {k: selected[k] for k in PROVENANCE_KEYS}
        provenance["evidence_sha256"] = _evidence(result, selected)
        result.update(**provenance, provenance=dict(provenance, engineering_release=False),
                      selected=selected, cad_support_domain=selected["cad_support_domain"],
                      reaction_gate=selected["reaction_gate"], surrogate_screen=selected["surrogate_screen"])
    return _seal(result)


def design(facade, request):
    from .analysis import evaluate
    from .compilation import descriptor, recipes

    req = request_model(request)
    env = build_contract(req)
    verdict = facade.assess_cad_support_domain(descriptor(req))
    telemetry = evolution(facade, surrogate_events_path=req.surrogate_events_path,
                          evolution_events=req.evolution_events)
    inputs = req.to_dict()
    inputs["steering_text"] = neutral_copy(req.steering_text)
    for key in ("dxf_path", "polyline", "obstacles", "envelope", "rail_seats_mm",
                "surrogate_events_path", "evolution_events"):
        inputs.pop(key)
    candidates = []
    rejected = []
    body = dict(schema=UNIVERSAL_SCHEMA, request=inputs, envelope=env, engineering_release=False,
                cad_support_domain=verdict.to_dict(), evolution_panel=telemetry,
                candidates=candidates, compilation_failures=rejected, steering_history=[],
                analysis_mode="in_process_signed_loads_no_external_solver")
    if not verdict.supported_by_sw_compiler:
        return _seal(dict(body, selected_design_id=None, decision_status="UNSUPPORTED", reason=verdict.reason))
    for recipe in recipes(req):
        if "section_set" in recipe and (not candidates or any(
                c["hard_gates_passed"] and "section_set" not in c["recipe"] for c in candidates)):
            break
        try:
            candidates.append(evaluate(facade, req, env, recipe))
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            # Surface infeasible support, workspace, mesh, clearance and manufacturing
            # conditions. Never silently substitute a stock section or a cached family.
            rejected.append(dict(recipe=recipe, error_type=type(exc).__name__, reason=str(exc)))
    passed = [c for c in candidates if c["hard_gates_passed"]]
    baseline = (passed or candidates or [{"design_id": "NO-FEASIBLE-SCHEME"}])[0]
    choice = decide(req.steering_text or "综合评价", baseline, candidates, req.weights)
    if not passed:
        body["reason"] = "No candidate passed all mandatory gates"
    return _select(body, choice)


def check_design(design, *, ready=True):
    require_research_only(design)
    if (design.get("schema") != UNIVERSAL_SCHEMA or design.get("engineering_release") is not False
            or not verify_response_seal(design)):
        raise ValueError("invalid universal response seal")
    for c in design["candidates"]:
        if canonical_sha256({k: v for k, v in c.items() if k != "evidence_sha256"}) != c["evidence_sha256"]:
            raise ValueError("invalid candidate evidence")
    if ready:
        from .analysis import validate_ledger
        c = design.get("selected")
        if (not c or design["decision_status"] != "READY" or c not in design["candidates"]
                or c["design_id"] != design["selected_design_id"] or not c["hard_gates_passed"]
                or not all(c["hard_gates"].values()) or not c["dfm_audit"]["passed"]
                or not c["cad_support_domain"]["supported_by_sw_compiler"]
                or not c["reaction_gate"]["passed"] or design["reaction_gate"] != c["reaction_gate"]
                or not validate_ledger(c["reaction_gate"], design["request"]["span_m"],
                                       design["request"]["rail_count"])):
            raise ValueError("no verified candidate available for handoff")
        for key in PROVENANCE_KEYS:
            expected = _evidence(design, c) if key == "evidence_sha256" else c[key]
            if design[key] != expected or design["provenance"][key] != expected:
                raise ValueError("invalid provenance: " + key)


def steer(steering_text, *, design=None, baseline_design=None, candidates=None, weights=None):
    if not isinstance(steering_text, str) or not steering_text.strip():
        raise ValueError("steering_text is required")
    if design is None:
        return decide(steering_text, baseline_design or {}, candidates or [], explicit_weights=weights)
    if baseline_design is not None or candidates is not None:
        raise ValueError("a sealed design supplies its own baseline and candidates")
    check_design(design, ready=False)
    if not design["candidates"]:
        raise ValueError("no compiled candidates to steer")
    previous = next((step for step in reversed(design["steering_history"])
                     if step["decision_status"] == "READY"), None)
    baseline = (next(c for c in design["candidates"] if c["design_id"] == previous["selected_design_id"])
                if previous else design["candidates"][0])
    choice = decide(steering_text, baseline, design["candidates"], design["weights"], weights, previous=previous)
    return dict(choice, design=_select(design, choice))


def reconstruct(facade, design):
    from .compilation import compile_scheme, geometry_sha, recipes
    check_design(design)
    req = UniversalDesignRequest.from_dict(dict(design["request"], envelope=design["envelope"]))
    env = build_contract(req)
    selected = design["selected"]
    recipe = selected["recipe"]
    if recipe not in recipes(req):
        raise ValueError("unknown candidate recipe")
    spec, data, verdict, _ = compile_scheme(facade, req, env, recipe)
    from .analysis import validate_ledger
    if (not validate_ledger(selected["reaction_gate"], req.span_m, req.rail_count, data[3])
            or selected["buckling"]["evaluated_states"] != selected["reaction_gate"]["states"]):
        raise ValueError("incomplete load, reaction or buckling history")
    if (data[-1] != design["physics_sha256"] or geometry_sha(env, data) != design["geometry_sha256"]
            or verdict != design["cad_support_domain"]
            or verdict["structural_graph_sha256"] != design["structural_graph_sha256"]):
        raise ValueError("recompiled graph, geometry or physics differs from sealed design")
    return spec, data


def checked_manifest(facade, design, spec, data):
    from .compilation import manifest_for
    manifest = manifest_for(facade, spec, data)
    if manifest.manifest_sha256 != design["selected"]["cad_summary"]["manifest_sha256"]:
        raise ValueError("CAD manifest identity mismatch")
    return manifest


def cad_manifest(facade, design, *, output_dir=None):
    from ..m4_cad_sw.compiler import build_sw_plan
    manifest = checked_manifest(facade, design, *reconstruct(facade, design))
    result = dict(schema="M4-CAD-IR-1", provenance=design["provenance"], engineering_release=False,
                  summary=design["selected"]["cad_summary"], cad_support_domain=design["cad_support_domain"])
    if output_dir is not None:
        target = output_folder(output_dir)
        # Evidence copies only. Native part, assembly and STEP targets in the IR
        # remain constrained by the compiler to its dedicated E: workspace.
        manifest_path = target / "manifest.json"
        plan = target / (manifest.design_id + ".sw_build_plan.json")
        if manifest_path.exists() or plan.exists():
            raise FileExistsError("choose a new evidence directory")
        write_new(manifest_path, manifest.to_json() + "\n")
        write_new(plan, build_sw_plan(manifest))
        result["paths"] = dict(manifest_json=str(manifest_path), build_plan_json=str(plan))
    else:
        result["manifest"] = manifest.to_dict()
    return result


def submodel_extract(facade, design, *, output_dir=None):
    from ..m4_submodel.joints import extract_innovative_joints
    spec, data = reconstruct(facade, design)
    joints = extract_innovative_joints(spec, dfm=design["selected"]["dfm_audit"], parts=data[1]["parts"])
    result = dict(schema="M4-JOINTS-1", provenance=design["provenance"], element="SHELL181",
                  analysis_run=False, joints=[j.to_dict() for j in joints], engineering_release=False)
    if output_dir is not None:
        filename = output_folder(output_dir) / "shell181_joints.json"
        write_new(filename, result)
        result["paths"] = dict(joints_json=str(filename))
    return result
