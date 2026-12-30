"""Bounded diagnostic search. A proposal, including a prune or refusal, costs one slot."""
from __future__ import annotations

from collections import deque
from dataclasses import replace
import math
from pathlib import PureWindowsPath

from .contracts import (_to_plain, canonical_sha256, check_support_reactions, neutral_copy,
                        require_research_only)
from .rewrites import grammar_actions, recipe_key, rewrites, seeds
from .obstacles import check_obstacles


def dual_paths(candidate=None):
    path = (candidate or {}).get("cad_summary", {}).get("assembly_file")
    pure = PureWindowsPath(path) if path else None
    if pure and (pure.drive.upper() != "E:" or not pure.is_absolute() or ".." in pure.parts):
        raise ValueError("CAD targets must stay on E:")
    return dict(pure_sldasm=str(pure) if pure else None,
                bridge_scene_sldasm=str(pure.with_stem(pure.stem + "_BridgeScene")) if pure else None,
                inspection_html=str(pure.with_name("R2_inspection.html")) if pure else None,
                bom_excluded_ref=True, planned_only=True, engineering_release=False)


def admissible(row, req):
    """Independent promotion check. A surrogate score or a summarized passed flag is insufficient."""
    from .analysis import validate_ledger
    try:
        hard, m, ledger = row["hard_gates"], row["metrics"], row["reaction_gate"]
        required = {"zero_clash", "full_physics", "reactions_and_overturning", "dfm",
                    "broadband", "signed_buckling", "strength", "cad_preflight", "solver_converged",
                    "interface_lock", "loaded_clearance", "portal", "deck_plate"}
        if not (row["hard_gates_passed"] is True and required <= set(hard)
                and all(v is True for v in hard.values()) and not row["failures"]
                and row["engineering_release"] is False and row["interface_lock"] is True
                and row["dfm_audit"]["passed"] is True and row["cad_summary"]["manifest_sha256"]
                and row["cad_support_domain"]["supported_by_sw_compiler"] is True
                and row["surrogate_screen"]["action"] in ("SAFE_PASS", "ABSTAIN_OOD")
                and row["surrogate_screen"].get("evaluator_invoked", True) is True
                and row["surrogate_screen"]["full_physics_required"] is True):
            return False
        buckling = row["buckling"]
        if (buckling.get("screened") or buckling["evaluated_states"] != ledger["states"]
                or m["states"] != ledger["states"] or buckling["lambda_cr"] != m["buckling_lambda"]
                or not ledger["passed"] or not check_support_reactions(m, req.span_m)["passed"]
                or not validate_ledger(ledger, req.span_m, req.rail_count)):
            return False
        if not all(math.isclose(m[k], v, abs_tol=1.e-5) for k, v in ledger["values"].items()):
            return False
        limits = dict(strength_util=.90, max_stress_mpa=250., wheel_load_kn=req.wheel_limit_kn,
                      deflection_ratio=1., broadband_z_acc_2pct=6., broadband_y_acc_2pct=6.)
        return (all(type(m[k]) in (float, int) and 0 <= m[k] <= bound for k, bound in limits.items())
                and m["buckling_lambda"] >= 2.2 and m["min_clearance_mm"] >= 0
                and row["stability"]["passed"] is True and row["broadband"]["passed"] is True)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return False


def _measured(row, req):
    require_research_only(row)
    if row.get("hard_gates_passed") and not admissible(row, req):
        row = dict(row, hard_gates_passed=False,
                   failures=[*row.get("failures", []), "promotion_gate"],
                   hard_gates=dict(row.get("hard_gates", {}), promotion_gate=False))
    row = _to_plain(row)
    row.pop("evidence_sha256", None)
    row["evidence_sha256"] = canonical_sha256(row)
    return row


def _baseline(pool):
    return next((c for c in pool if c["hard_gates_passed"]),
                pool[0] if pool else {"design_id": "NO-FEASIBLE-SCHEME"})


def _prediction_or_error(row):
    if "predicted_metrics" in row:
        p = row["predicted_metrics"]
        return dict(failures=["surrogate_prune"], predicted_metrics=p,
                    metrics=dict(broadband_z_acc_2pct=p["broadband_z_acc"],
                                 broadband_y_acc_2pct=p["broadband_y_acc"], max_stress_mpa=p["stress_mpa"],
                                 buckling_lambda=p["lambda_cr"], deflection_ratio=p["live_deflection_ratio"]))
    reason = row["reason"].lower()
    mode = ("clash" if any(k in reason for k in ("clash", "clearance", "overlap", "collision"))
            else "dfm_weld_angle" if any(k in reason for k in ("weld", "dfm", "splice", "transport"))
            else "negative_reaction" if "reaction" in reason
            else "stress_buckling" if "stability" in reason else "compilation")
    return dict(failures=[mode])


class IterativeDesignSearchEngine:
    """One engine can be injected with a deterministic, offline evaluator for tests.

    The callable receives (facade, request, envelope, recipe) and returns an
    evidence record. Injected runs cannot be used for CAD or delivery.
    """

    def __init__(self, facade=None, *, search_budget=12, evaluator=None, skill_graph=None,
                 llm_proposer=None):
        if type(search_budget) is not int or search_budget not in (6, 12, 24):
            raise ValueError("search_budget must be 6, 12 or 24")
        if facade is None:
            from .facade import UnifiedChiefFacade
            facade = UnifiedChiefFacade()
        self.facade = facade
        self.search_budget = search_budget
        self.evaluator = evaluator
        self.skill_graph = skill_graph
        self.llm_proposer = llm_proposer if llm_proposer is not None else getattr(facade, "llm_proposer", None)
        if self.llm_proposer is not None and not callable(self.llm_proposer):
            raise ValueError("llm_proposer must be an injected transport")

    def search(self, request=None, **fields):
        from .universal import design, request_model
        raw = self.facade._request(request, fields)
        req = request_model(raw)
        if not (isinstance(raw, dict) and "search_budget" in raw) and req.search_budget == 12:
            req = replace(req, search_budget=self.search_budget)
        return design(self.facade, req, engine=self, llm_parser=getattr(self.facade, "llm_parser", None))

    def steer_design(self, steering_text, **kwargs):
        from .universal import steer
        kwargs.setdefault("search_budget", self.search_budget)
        kwargs.setdefault("llm_parser", getattr(self.facade, "llm_parser", None))
        return steer(steering_text, facade=self.facade, engine=self, **kwargs)

    def run(self, req, body, choose, *, steering_baseline=None):
        from .diagnosis import background_graph, diagnose, fingerprint, vector
        from .screening import OnlineEvaluator

        env, pool = body["envelope"], body["candidates"]
        choice = choose(steering_baseline or _baseline(pool), pool)
        if choice["steering_contract"]["decision_status"] != "READY":
            return choice
        actions = list(body.get("screening_history", ()))
        evaluate = self.evaluator if self.evaluator is not None else OnlineEvaluator(
            pool, actions, persistent_store_path=req.persistent_store_path, blind_isolation=req.blind_isolation)
        if self.evaluator is not None:
            body["analysis_mode"] = "injected_offline"
        graph = self.skill_graph if self.skill_graph is not None else background_graph(
            getattr(evaluate, "references", ()))
        fp = fingerprint(req, env)
        arrival = max((c.arrival_index for c in graph.cards), default=-1) + 1
        steps, queue = [], deque()
        body.update(search_rounds=steps, search_budget=req.search_budget, search_used=0, screening_history=actions,
                    auto_redesigned_on_steer=False)
        seen = {recipe_key(c["recipe"]) for c in pool}
        seen.update(recipe_key(c["recipe"]) for c in body["compilation_failures"])
        physical = {c["physics_sha256"] for c in pool}
        events = list(body.get("evolution_events", ()))
        cursor = len(getattr(evaluate, "events", ()))
        initial = len(pool)

        reserved = set()

        def schedule(parent, diagnosis, generation, step):
            query = vector(parent, diagnosis)
            recs = graph.retrieve(query_regime=fp, query_diagnosis=query, top_k=3,
                                  current_arrival_index=arrival, exclude_bridge_id=fp.bridge_id,
                                  strict_prefix=True)
            step["skill_query"] = dict(recommendations=[r.skill_id for r in recs],
                                       circuit_breaker=True, available_cards=len(graph.cards),
                                       suppressed_boundaries=len(graph.breaker.list_boundaries()))
            if self.llm_proposer is not None and len(steps) + len(queue) < req.search_budget:
                from .proposals import propose
                recipe, attempts = propose(self.llm_proposer, req, parent, choice, diagnosis, seen)
                step["proposal_attempts"] = attempts
                if recipe is not None:
                    seen.add(recipe_key(recipe))
                    step["next_operator"] = "llm_topology_rewrite"
                    queue.append((generation, recipe, step["next_operator"], parent, diagnosis, None))
                    return
            for recipe, label, rec in rewrites(req, parent, choice, diagnosis, recs):
                key = recipe_key(recipe)
                if rec is not None and rec.skill_id in reserved:
                    continue
                if key not in seen:
                    seen.add(key)
                    if rec is not None:
                        reserved.add(rec.skill_id)
                    step["next_operator"] = label
                    queue.append((generation, recipe, label, parent, diagnosis, rec))
                    return

        if steering_baseline is None:
            for recipe in seeds(req, env):
                key = recipe_key(recipe)
                if key not in seen:
                    seen.add(key)
                    queue.append((0, recipe, "seed", None, None, None))
        else:
            cause = diagnose(steering_baseline, steering=True)
            trigger = dict(diagnosis=cause, design_id=steering_baseline["design_id"])
            body["steering_trigger"] = trigger
            schedule(steering_baseline, cause, 1, trigger)

        while queue and len(steps) < req.search_budget:
            generation, recipe, label, parent, cause, rec = queue.popleft()
            step = dict(round=generation, attempt=len(steps)+1, recipe=recipe,
                        parent_design_id=parent.get("design_id") if parent else None,
                        operator_applied=label, grammar_actions=grammar_actions(recipe),
                        diagnosis_before=cause, metrics_before=parent.get("metrics", {}) if parent else {},
                        engineering_release=False)
            steps.append(step)
            try:
                row = evaluate(self.facade, req, env, recipe)
                require_research_only(row)
                if row["physics_sha256"] in physical:
                    raise ValueError("duplicate physical design")
                physical.add(row["physics_sha256"])
            except (ArithmeticError, RuntimeError, ValueError) as exc:
                row = dict(recipe=recipe, error_type=type(exc).__name__, reason=neutral_copy(str(exc))[:400],
                           engineering_release=False)
                body["compilation_failures"].append(row)
                step["error"] = row["reason"]
            screen = row.get("surrogate_screen", {})
            if screen:
                actions.append(screen["action"])
            step.update(surrogate_action=screen.get("action", "NOT_SCREENED"),
                        observation_admitted=screen.get("observation_admitted", False),
                        metrics_after=row.get("metrics", {}), design_id=row.get("design_id"))
            if len(getattr(evaluate, "events", ())) > cursor:
                newly = evaluate.events[cursor:]
                events.extend(newly)
                cursor += len(newly)
                step["evolution_event_id"] = newly[-1]["event_id"]
                step.update({k: newly[-1][k] for k in
                             ("sigma_before", "sigma_after", "mae_before", "mae_after", "badge")})
            if "error_type" in row or screen.get("action") == "SAFE_PRUNE":
                row = dict(_prediction_or_error(row), recipe=recipe)
                if "predicted_metrics" in row:
                    step["predicted_metrics"] = row["predicted_metrics"]
            else:
                row = _measured(check_obstacles(row, choice["steering_contract"]), req)
                pool.append(row)
                choice = choose(steering_baseline or _baseline(pool), pool)
            rejected = choice["steering_diff_card"]["rejected_candidate_reasons"]
            blocked = row.get("design_id") in rejected and row.get("hard_gates_passed") is True
            feasible = bool(row.get("hard_gates_passed") and not blocked and
                            choice["steering_contract"]["decision_status"] == "READY")
            diagnosis = diagnose(row, steering=blocked)
            if cause and cause["regime"] == diagnosis["regime"] and not feasible:
                diagnosis = diagnose(row, steering=blocked, repeated=True)
            step.update(diagnosis=diagnosis, failure_regime=diagnosis["failure_regime"],
                        hard_gates_passed=bool(row.get("hard_gates_passed")), feasible=feasible,
                        rejection_reasons=rejected.get(row.get("design_id"), row.get("failures", [])))
            if rec is not None:
                reserved.discard(rec.skill_id)
                step["skill_id"] = rec.skill_id
            if rec is not None and row.get("design_id"):
                step["transfer_outcome"] = graph.record_transfer_outcome(
                    skill_id=rec.skill_id, target_bridge_id=fp.bridge_id, arrival_index=arrival,
                    target_regime=fp, before_diagnosis=vector(parent, cause),
                    after_diagnosis=vector(row, diagnosis))
            if not feasible:
                schedule(row, diagnosis, generation+1, step)
            if choice["steering_contract"]["decision_status"] != "READY":
                break
            # Finish the cross-topology seeds. Later stop at the first *new*
            # compliant design, even when a previous pool member still ranks higher.
            if ((not queue or queue[0][0] > 0) and choice["decision_status"] == "READY"
                    and any(c["design_id"] not in rejected and c["hard_gates_passed"] for c in pool[initial:])):
                break
        body.update(search_used=len(steps), evolution_events=events,
                    evolution_badge=events[-1]["badge"] if events else "CALIBRATING",
                    auto_redesigned_on_steer=steering_baseline is not None and len(pool) > initial)
        return choice
