"""Authoritative universal design, steering, and evidence-bound handoff."""
from __future__ import annotations

from .search import IterativeDesignSearchEngine, admissible, dual_paths

from .contracts import (PROVENANCE_KEYS, UNIVERSAL_SCHEMA, UniversalDesignRequest,
                        _to_plain, canonical_sha256, compute_response_sha256, require_research_only,
                        neutral_copy, verify_response_seal)
from .decisions import decide, evolution
from .envelopes import build_contract, output_folder, write_new
from .obstacles import check_obstacles, clearance_failure


def request_model(request):
    return request if isinstance(request, UniversalDesignRequest) else UniversalDesignRequest.from_dict(request)


def _seal(body):
    result = _to_plain(body)
    require_research_only(result)
    result["response_sha256"] = compute_response_sha256(result)
    return result


def _evidence(body, candidate):
    receipt = {
        "candidate_evidence_sha256": candidate["evidence_sha256"],
        "envelope_sha256": body["envelope"]["envelope_sha256"],
        "events_sha256": body["evolution_panel"]["events_sha256"],
        "steering_history": body["steering_history"],
        "engineering_release": False,
    }
    if "search_rounds" in body:
        receipt["search_sha256"] = canonical_sha256({
            k: body.get(k) for k in ("search_budget", "search_rounds", "evolution_events",
                                     "auto_redesigned_on_steer", "dual_assembly_paths")})
    return canonical_sha256(receipt)


def _select(body, choice):
    history = body["steering_history"] + [choice]
    selected = next((c for c in body["candidates"] if c["design_id"] == choice["selected_design_id"]), None)
    result = dict(body, steering_history=history, **{k: v for k, v in choice.items() if k != "schema"})
    for key in (*PROVENANCE_KEYS, "selected", "provenance", "reaction_gate", "surrogate_screen"):
        result.pop(key, None)
    result["dual_assembly_paths"] = dual_paths(selected)
    if selected:
        result.pop("reason", None)
        req = request_model(dict(body["request"], envelope=body["envelope"]))
        if not admissible(selected, req) or choice["decision_status"] != "READY":
            raise ValueError("invalid winner")
        provenance = {k: selected[k] for k in PROVENANCE_KEYS}
        provenance["evidence_sha256"] = _evidence(result, selected)
        result.update(**provenance, provenance=dict(provenance, engineering_release=False),
                      selected=selected, cad_support_domain=selected["cad_support_domain"],
                      reaction_gate=selected["reaction_gate"], surrogate_screen=selected["surrogate_screen"])
    else:
        contract = choice["steering_contract"]
        if contract["decision_status"] != "READY":
            result["reason"] = (" ".join(c["summary"] for c in contract["conflicts"])
                                or choice["warning_zh"])
        else:
            result["reason"] = (clearance_failure(body["candidates"], contract)
                                or "本轮没有候选同时满足全部硬性门限和交互约束。")
    return _seal(result)


def design(facade, request, *, engine=None, llm_parser=None):
    req = request_model(request)
    env = build_contract(req)
    # Reject unconfirmed drawings and inconsistent sealed inputs before
    # importing the structural compiler or any of its physics dependencies.
    from .compilation import descriptor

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
                search_rounds=[], search_budget=req.search_budget, search_used=0,
                auto_redesigned_on_steer=False, dual_assembly_paths=dual_paths(),
                evolution_events=[], evolution_badge="CALIBRATING",
                analysis_mode="in_process_signed_loads_no_external_solver")
    if not verdict.supported_by_sw_compiler:
        return _seal(dict(body, selected_design_id=None, decision_status="UNSUPPORTED", reason=verdict.reason))
    engine = engine or IterativeDesignSearchEngine(facade, search_budget=req.search_budget)
    parser = _memo_parser(llm_parser)
    choice = engine.run(req, body, lambda base, pool: decide(
        req.steering_text or "综合评价", base, pool, req.weights, llm_parser=parser))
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
        req = request_model(dict(design["request"], envelope=design["envelope"]))
        if (design["analysis_mode"] != "in_process_signed_loads_no_external_solver"
                or not c or not admissible(c, req) or design["decision_status"] != "READY" or c not in design["candidates"]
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


def _memo_parser(parser):
    if parser is None:
        return None
    from functools import lru_cache
    @lru_cache(maxsize=128)
    def parse(clause):
        try:
            return parser(clause)
        except Exception:
            return None
    return parse


def steer(steering_text, *, design=None, baseline_design=None, candidates=None, weights=None,
          facade=None, engine=None, search_budget=None, material_zones=None, blacklisted_sections=(),
          llm_parser=None, persistent_store_path=None, blind_isolation=None):
    if not isinstance(steering_text, str) or not steering_text.strip():
        raise ValueError("steering_text is required")
    parser = _memo_parser(llm_parser)
    if design is None:
        if persistent_store_path is not None or blind_isolation is not None:
            raise ValueError("experience options require a sealed design")
        return decide(steering_text, baseline_design or {}, candidates or [], explicit_weights=weights,
                      material_zones=material_zones, blacklisted_sections=blacklisted_sections, llm_parser=parser)
    if baseline_design is not None or candidates is not None:
        raise ValueError("a sealed design supplies its own baseline and candidates")
    check_design(design, ready=False)
    if not design["candidates"]:
        raise ValueError("no compiled candidates to steer")
    previous = next((step for step in reversed(design["steering_history"])
                     if step["decision_status"] == "READY"), None)
    baseline = (next(c for c in design["candidates"] if c["design_id"] == previous["selected_design_id"])
                if previous else design["candidates"][0])

    def choose(base, pool):
        return decide(steering_text, base, pool, design["weights"], weights, previous=previous,
                      material_zones=material_zones, blacklisted_sections=blacklisted_sections, llm_parser=parser)

    choice = choose(baseline, design["candidates"])
    budget = design.get("search_budget", 12) if search_budget is None else search_budget
    engine = engine or IterativeDesignSearchEngine(facade, search_budget=budget)
    body = dict(design, candidates=list(design["candidates"]), auto_redesigned_on_steer=False,
                compilation_failures=list(design["compilation_failures"]))
    if persistent_store_path is not None or blind_isolation is not None:
        options = {k: v for k, v in dict(persistent_store_path=persistent_store_path,
                                         blind_isolation=blind_isolation).items() if v is not None}
        body["request"] = dict(design["request"], **options)
        request_model(dict(body["request"], envelope=design["envelope"]))
    body.pop("steering_trigger", None)
    contract = choice["steering_contract"]
    if (contract["temporary_obstacles"] or any("obstacle_checks" in c for c in body["candidates"])):
        body["candidates"] = [check_obstacles(c, contract) for c in body["candidates"]]
        baseline = next(c for c in body["candidates"] if c["design_id"] == baseline["design_id"])
        choice = choose(baseline, body["candidates"])
    rejected = choice["steering_diff_card"]["rejected_candidate_reasons"]
    if (contract["decision_status"] == "READY"
            and (choice["decision_status"] != "READY" or baseline["design_id"] in rejected)):
        req = request_model(dict(body["request"], envelope=design["envelope"], search_budget=budget))
        build_contract(req)
        body["request"] = dict(body["request"], search_budget=budget)
        choice = engine.run(req, body, choose, steering_baseline=baseline)
    result = _select(body, choice)
    return dict(choice, design=result, auto_redesigned_on_steer=body["auto_redesigned_on_steer"],
                search_rounds=body.get("search_rounds", []), search_budget=body.get("search_budget", budget),
                evolution_events=body.get("evolution_events", []), dual_assembly_paths=result["dual_assembly_paths"])


def reconstruct(facade, design):
    from .compilation import compile_scheme, geometry_sha, recipes
    check_design(design)
    req = UniversalDesignRequest.from_dict(dict(design["request"], envelope=design["envelope"]))
    env = build_contract(req)
    selected = design["selected"]
    recipe = selected["recipe"]
    if "actions" in recipe:
        from .rewrites import grammar_actions
        grammar_actions(recipe)
    elif recipe not in recipes(req):
        raise ValueError("unknown candidate recipe")
    summary = selected["cad_summary"]
    if "guard_revision" in summary and summary["guard_revision"] != "V4.1":
        raise ValueError("unknown survey guard revision")
    spec, data, verdict, _ = compile_scheme(facade, req, env, recipe)
    # Unversioned R1 surveys may predate the guard fit. Only retry a geometry
    # mismatch, never a failed load check. Both revisions must match every seal.
    if ("guard_revision" not in summary and summary.get("geometry_revision") == "R1"
            and geometry_sha(env, data) != design["geometry_sha256"]):
        spec, data, verdict, _ = compile_scheme(facade, req, env, recipe, legacy_v4_0_guard=True)
    if design["steering_contract"]["temporary_obstacles"]:
        from .obstacles import zone_clearances
        surveyed = zone_clearances(data[0], data[1]["parts"])
        if (any(selected.get(k) != v for k, v in surveyed.items())
                or check_obstacles(selected, design["steering_contract"]) != selected):
            raise ValueError("temporary obstacle evidence differs from recompiled geometry")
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
    expected = design["selected"]["cad_summary"]["manifest_sha256"]
    legacy = data[1].get("guard_revision") == "V4.0"
    manifest = manifest_for(facade, spec, data, replay_v4_0_sha256=expected if legacy else None)
    if manifest.manifest_sha256 != expected:
        raise ValueError("CAD manifest identity mismatch")
    return manifest


def cad_manifest(facade, design, *, output_dir=None):
    from ..m4_cad_sw.compiler import build_sw_plan
    manifest = checked_manifest(facade, design, *reconstruct(facade, design))
    result = dict(schema="M4-CAD-IR-1", provenance=design["provenance"], engineering_release=False,
                  dual_assembly_paths=dual_paths(design["selected"]),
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
