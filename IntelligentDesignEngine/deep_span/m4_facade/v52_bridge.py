"""Measured V5 graph search and preference negotiation for the M4 stdio boundary.

The language model proposes edits only. Every accepted graph is measured by the
same local signed-Kg evaluator, audited against the actual site and compiled to
CAD IR in memory. V5.2 owns the objective vector, controller and negotiation protocol.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from ..v5_unified import dual_loop, grammar, negotiation, objectives_intent, obstacle_reconfig
from ..v5_unified import run_v5_evolution as evolution
from .v52_intent import Intent, performance
from .v52_scene import _one, language_session, make_scene, receipt, validate_request

DESIGN_SCHEMA = "M4-V52-DESIGN-1"
NEGOTIATE_SCHEMA = "M4-V52-NEGOTIATE-1"


def _hard_gates(row, contract, audit):
    flags = row["flags"]
    safety_failures = [f for f in row["failures"] if f not in (
        "dfm", "loaded_clearance", "clash_guard", "obstacle_clash", "norm_contract", "cad_preflight")]
    if not row["reactions"]["passed"]:
        safety_failures.append("support_reactions")
    cad = row["cad_summary"]
    screen = cad["design_screen"] if cad else None
    norm = (row["norms_passed"] and contract["status"] == "PASS" and row["norm_contract_sha256"] == contract["contract_sha256"]
            and len(contract["standard_packs"]) == 18 and bool(screen and screen["passed"]))
    loaded = list(row["obstacle_bounds"].values())
    clearance = (flags["loaded_clearance"] and flags["clash_guard"] and audit["all_clear"]
                 and len(loaded) == len(audit["per_obstacle"])
                 and all(b["passed"] and b["states"] == row["states"] + 1 for b in loaded))
    checks = dict(
        safety=dict(passed=not safety_failures, failures=safety_failures, ratios=row["ratios"],
                    flags=flags, states=row["states"], kg_method=row["kg_method"], kg_state=row["kg_state"],
                    reactions_passed=row["reactions"]["passed"], k_nom=row["k_nom"], k_105=row["k_105"],
                    k_park=row["k_park"], rail_kn=row["rail_kn"], seat_kn=row["seat_kn"]),
        dfm=dict(passed=row["dfm_passed"], weld_angle_deg=row["weld_angle_deg"], wall_ratio=row["wall_ratio"],
                 segments_mm=row["segments_mm"]),
        norms=dict(passed=norm, pack_count=len(contract["standard_packs"]), status=contract["status"],
                   contract_sha256=contract["contract_sha256"], design_screen=screen),
        obstacles_3d=dict(passed=clearance, static=audit, loaded=loaded, structure_min_mm=row["structure_min_mm"],
                          truck_min_mm=row["truck_min_mm"], clearance_states=row["clearance_states"],
                          zero_clash=row["zero_clash"]))
    total = sum(bool(item["passed"]) for item in checks.values())
    if total == len(checks) and not (row["verified"] and row["hard_floor_passed"]):
        raise ValueError("inconsistent hard-gate verdict")
    return dict(checks, all_passed=total == len(checks), passed_count=total, required_count=len(checks),
                pass_rate=total / len(checks), engineering_release=False)


def _configuration(graph):
    return dict(framing_mode=graph.framing_mode, web_topology=graph.web_topology,
                portal_stays=graph.portal_stays, material_zones=dict(graph.zones),
                sections={field: getattr(graph, field) for field in dual_loop.SECTIONS},
                tower_width_mm=graph.tower_width_mm, engineering_release=False)


@dataclass
class _Point:
    graph: object
    row: dict
    report: dict

    @property
    def passed(self):
        return self.report["hard_gates"]["all_passed"]

    @property
    def utility(self):
        return self.report["utility"]


def _measure(scene, contract, intent, graph, slot):
    measured = negotiation.measure_graph(graph, contract, scene.boxes)
    if (measured["engineering_release"] is not False or
            measured["kg_method"] != "full_dof_signed_kg" or
            measured["norm_contract_sha256"] != contract["contract_sha256"] or
            measured["lambda_cr"] != min(measured["kg_by_state"].values())):
        raise ValueError("foreign or incomplete physics evidence")
    row = dict(measured, **dual_loop.metrics(scene.case(), graph, measured, norm_contract=contract))
    gates = _hard_gates(row, contract, row["obstacle_audit"])
    row["hard_gates_passed"] = row["hard_floor_passed"] = gates["all_passed"]
    if not gates["obstacles_3d"]["passed"] and "obstacle_clash" not in row["failures"]:
        row["failures"].append("obstacle_clash")
    if not row["reactions"]["passed"]:
        row["failures"].append("support_reactions")
    metrics = performance(row)
    axes = {key: row[key] for key in ("mass_kg", "cost_rmb", "fab_hours",
                                     "safety_reserve", "clearance_reserve_mm")}
    if intent.baseline is None:
        intent.baseline = axes.copy()
    loss = objectives_intent.intent_utility(axes, intent.baseline, intent.resolved)
    row.update(five_axis=axes, intent_utility=loss)

    cad = row["cad_summary"]
    preflight = None
    if cad:
        # measure_graph's CAD summary is the actual compile_level3_graph_to_sw_ir()
        # manifest with the physical identity and the requested corrosion contract.
        preflight = dict(cad, compiler="compile_level3_graph_to_sw_ir", cad_preflight_ok=True,
                         physics_sha256=row["physics_sha256"], structural_graph_sha256=row["structural_graph_sha256"])
    return _Point(graph, row, dict(round=slot, hard_gates=gates, performance=metrics, five_axis=axes,
                                    configuration=_configuration(graph), utility=-loss, intent_utility=loss,
                                    structural_graph_sha256=row["structural_graph_sha256"],
                                    physics_sha256=row["physics_sha256"],
                                    analysis_input_sha256=row["analysis_input_sha256"],
                                    cad_preflight=preflight, failures=row["failures"], engineering_release=False))


def _outer(scene, guard, intent, current, history):
    graph, row = current.graph, current.row
    if not current.report["hard_gates"]["obstacles_3d"]["static"]["all_clear"]:
        # An obstacle repair has priority. Never charge a language turn for a geometric edit.
        ops = obstacle_reconfig.synthesize_obstacle_avoidance_ops(graph, scene.boxes)
        return grammar.GraphEditProgram(tuple(ops), "优先消除实测干涉，保留其余构件和登车接口") if ops else None
    prompt = dual_loop.prompt_for(scene.case(), graph, row, history, intent=intent.resolved)
    prompt["engineering_intent"] = intent.record()
    prompt["measured_performance"] = current.report["performance"]

    def normalize(raw):
        parsed = grammar.parse_edit_program(raw)
        return asdict(parsed) if parsed else None

    result = guard.call("V52", graph.name, len(history) + 1, system=dual_loop.SYSTEM,
                        prompt=prompt, mock=evolution.mock_proposal, normalize=normalize)
    return grammar.parse_edit_program(result) if result else None


def _search(scene, contract, intent, guard, rounds):
    controller = dual_loop.UncertaintyDualLoopController(
        intent=intent.resolved, obstacles=scene.boxes, corrosion_env=scene.norms["corrosion_env"])
    baseline = current = best = _measure(scene, contract, intent, scene.graph, 0)
    controller.observe(current.graph, current.row)
    seen = {current.row["structural_graph_sha256"]}
    physical = {current.row["physics_sha256"]}
    trace, history = [], []
    evaluations = 1
    for slot in range(1, rounds + 1):
        proposed, switch = controller.propose(current.graph, current.row,
            lambda: _outer(scene, guard, intent, current, history), reserve=True)
        event = dict(switch, round=slot, parent_round=current.report["round"],
                     incumbent_round=best.report["round"], utility_before=best.utility,
                     edit_program=asdict(proposed) if proposed else None,
                     accepted=False, strict_improvement=False, measured=False, engineering_release=False)
        trace.append(event)
        feedback = dict(slot=slot + 1, status="pending")
        history.append(feedback)
        if proposed is None or not proposed.ops:
            event["status"] = feedback["status"] = ("NO_SAFE_NEIGHBOR" if switch["loop_mode"] ==
                dual_loop.INNER_LOOP_PIGP_LOCAL else "NO_VALID_EDIT")
            if switch["loop_mode"] == dual_loop.OUTER_LOOP_LLM_CAUSAL:
                break
            continue
        event["program_sha256"] = grammar.program_canonical_id(proposed)
        feedback["changes"] = {op.field: op.value for op in proposed.ops}
        compiled = grammar.compile_edit_program(current.graph, proposed, norm_contract=contract, obstacles=scene.boxes)
        if not compiled.valid or not compiled.cad_preflight_ok:
            event["status"] = feedback["status"] = "PRUNED"
            event["reason"] = compiled.pruned_reason
            continue
        if (compiled.engineering_release is not False or not compiled.obstacle_audit["all_clear"]
                or compiled.norm_audit["contract_sha256"] != contract["contract_sha256"]):
            raise ValueError("unbound graph preflight")
        cad = compiled.norm_audit["cad"]
        event.update(applied_ops=compiled.applied_ops, preflight_sha256=cad["manifest_sha256"])
        if cad["structural_graph_sha256"] in seen:
            event["status"] = feedback["status"] = "DUPLICATE_GRAPH"
            continue
        candidate = _measure(scene, contract, intent, compiled.graph, slot)
        evaluations += 1
        if cad["structural_graph_sha256"] != candidate.row["structural_graph_sha256"]:
            raise ValueError("graph changed after preflight")
        seen.add(cad["structural_graph_sha256"])
        event.update(measured=True, utility=candidate.utility, hard_gates_passed=candidate.passed,
                     failures=candidate.row["failures"], performance=candidate.report["performance"],
                     configuration=candidate.report["configuration"],
                     physics_sha256=candidate.row["physics_sha256"],
                     structural_graph_sha256=candidate.row["structural_graph_sha256"])
        if candidate.row["physics_sha256"] in physical:
            controller.note_alias(candidate.graph, candidate.row["physics_sha256"])
            event["status"] = feedback["status"] = "PHYSICAL_ALIAS"
            continue
        physical.add(candidate.row["physics_sha256"])
        controller.observe(candidate.graph, candidate.row, compiled.applied_ops, parent=(current.graph, current.row))
        strict = candidate.passed and best.passed and candidate.utility > best.utility + controller.min_improvement_eps
        recovered = candidate.passed and not best.passed
        event["strict_improvement"] = strict
        event["accepted"] = strict or recovered
        event["status"] = feedback["status"] = ("IMPROVED" if strict else "RECOVERED" if recovered else
                                                "NOT_IMPROVED" if candidate.passed else "HARD_GATE_FAILED")
        if event["accepted"]:
            best = candidate
        # A rejected local trial is evidence for the GP, never the new incumbent.
        if event["accepted"] or not best.passed:
            current = candidate
    return baseline, best, trace, evaluations


def run_v5_design(*, offline_mock=False, live_llm=False, intent=None, intent_preset=None, preset=None,
                  weights=None, objective_weights=None, rounds=3, **inputs):
    """Run measured baseline + at most EVAL_BUDGET - 1 grammar edits."""
    validate_request(inputs)
    if type(rounds) is not int or not 1 <= rounds < dual_loop.EVAL_BUDGET:
        raise ValueError(f"rounds must be in [1, {dual_loop.EVAL_BUDGET - 1}]")
    objective = Intent(intent=intent, intent_preset=intent_preset, preset=preset,
                       weights=weights, objective_weights=objective_weights)
    scene = make_scene(**inputs)
    contract = scene.contract()
    with language_session(offline_mock, live_llm, rounds) as guard:
        common = dict(scene=scene.record(), norm_contract=contract, intent=objective.record())
        if contract["status"] != "PASS":
            return receipt(DESIGN_SCHEMA, guard, **common, status=contract["status"],
                           hard_gates=None, performance=None, trace=[], physics_evaluations=0,
                           strict_improvement=False, cad_preflight=None)
        baseline, selected, trace, evaluations = _search(scene, contract, objective, guard, rounds)
        return receipt(DESIGN_SCHEMA, guard, **common, **{k: v for k, v in selected.report.items()
                       if k != "engineering_release"}, status="PASS" if selected.passed else "NO_FEASIBLE_DESIGN",
                       baseline=baseline.report, trace=trace, physics_evaluations=evaluations,
                       strict_improvement=selected.passed and baseline.passed and selected is not baseline)


def _registered(scenario):
    if scenario is None:
        return None
    key = str(scenario).upper().removeprefix("V5-")
    for example in negotiation.scenarios():
        if example.case_id == "V5-" + key:
            return example
    raise ValueError("unknown negotiation scenario")


def run_v5_negotiate(*, instruction=None, steering_text=None, prompt=None, message=None, messages=None,
                     scenario=None, case_id=None, offline_mock=False, live_llm=False, **inputs):
    registered = _registered(_one("scenario", scenario, case_id))
    original = _one("instruction", instruction, steering_text, prompt, message, messages,
                    default=registered.messages if registered else None)
    if isinstance(original, str):
        original = (original,)
    if (not isinstance(original, (list, tuple)) or not original or
            any(not isinstance(m, str) or not m.strip() for m in original)):
        raise ValueError("provide a natural language instruction or an ordered list of messages")
    turns = tuple(m.strip() for m in original)
    validate_request((inputs, turns))
    preferences = negotiation.extract_preferences(turns)
    corrosion = preferences["hard_constraints"].get("corrosion_env")
    if corrosion and "corrosion_env" not in inputs and "corrosion_grade" not in inputs:
        inputs["corrosion_env"] = corrosion
    scene = make_scene(registered=registered, **inputs)
    case = negotiation.NegotiationScenario(registered.case_id if registered else "V52",
        registered.title if registered else "工程偏好协商", turns, scene.graph, scene.boxes)
    contract, _ = negotiation._limits(case, preferences, site_request=scene.norms)
    with language_session(offline_mock, live_llm, len(turns) + 1) as guard:
        results = negotiation.negotiate_scenario(guard, case, site_request=scene.norms)
        trial = next(t for t in results if t["arm"] == negotiation.NEGOTIATOR)
        norm = trial["normative_review"]
        if (norm["contract_sha256"] != contract["contract_sha256"] or norm["pack_count"] != 18 or
                trial["engineering_release"] is not False):
            raise ValueError("inconsistent negotiation contract")
        if norm["conflicts"] and (guard.summary()["calls_used"] or trial["physics_evaluations"] or
                                  guard.measurements or trial["selected"]):
            raise ValueError("a normative veto must cost zero model and physics calls")
        front = [dict(candidate_id=r["candidate_id"], objectives=r["objectives"],
                      physics_sha256=r["physics_sha256"]) for r in trial["candidates"]
                 if r["candidate_id"] in trial["pareto_frontier"]]
        summary = dict(feasible_count=sum(r["feasible"] for r in trial["candidates"]),
                       frontier_count=len(front), points=front, hypervolume=trial["hypervolume"],
                       scalarized_regret=trial["scalarized_regret"], engineering_release=False)
        return receipt(NEGOTIATE_SCHEMA, guard, scene=scene.record(), norm_contract=contract,
                       pareto_summary=summary, negotiation_status=trial["status"],
                       **{k: v for k, v in trial.items() if k != "engineering_release"})
