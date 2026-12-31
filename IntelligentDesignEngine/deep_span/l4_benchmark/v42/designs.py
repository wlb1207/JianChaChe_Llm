"""In-process V4 compilation and measured support / interrupted design pools."""
from __future__ import annotations

from dataclasses import asdict, replace
from time import perf_counter

from ...l4_causal import canonical_normalize
from ...l4_surrogate import ModalSpacePIGP, ModalStateObservation, TwoStageSafetyScreener
from ...l4_surrogate.experiments.doe import describe
from ...m4_facade import universal
from ...m4_facade.analysis import evaluate, validate_ledger
from ...m4_facade.compilation import compile_scheme, geometry_sha
from ...m4_facade.contracts import UniversalDesignRequest, canonical_sha256
from ...m4_facade.envelopes import build_contract
from ...m4_facade.facade import UnifiedChiefFacade
from ...m4_facade.rewrites import seeds
from ..llm_budget_guard import digest
from .statistics import SEED


def site(span_m, rails):
    return UniversalDesignRequest(span_m, rails, blind_isolation=True, search_budget=6,
                                  soffit_clearance_mm=2180)


def recipes(request, envelope):
    base = next(seeds(request, envelope))
    # The interruption occurs after the first three evaluations. Subsequent
    # candidates include stock substitutions and a thinner web option.
    return [
        dict(base, actions=["root_160"]),
        dict(base, web_topology="k_brace"),
        base,
        dict(base, actions=["root_140_5"], web_wall_mm=5),
        dict(base, web_topology="warren", portal_stays="none"),
        dict(base, actions=["root_180"]),
    ]


def check_design(row, request):
    gates, m = row["hard_gates"], row["metrics"]
    if (row["engineering_release"] is not False or not row["hard_gates_passed"]
            or row["failures"] or not all(v is True for v in gates.values())):
        return False
    buckling = row["buckling"]
    return bool(gates["solver_converged"] and gates["zero_clash"] and gates["cad_preflight"]
                and row["cad_summary"]["manifest_sha256"] and row["interface_lock"]
                and row["cad_support_domain"]["supported_by_sw_compiler"]
                and not buckling["screened"] and buckling["evaluated_states"] == m["states"]
                and m["states"] == row["reaction_gate"]["states"]
                and m["buckling_lambda"] == buckling["lambda_cr"] >= 2.2
                and m["broadband_acc_2pct"] <= 6 and m["strength_util"] <= .9
                and m["max_stress_mpa"] <= 250 and m["deflection_ratio"] <= 1
                and m["wheel_load_kn"] <= request.wheel_limit_kn
                and validate_ledger(row["reaction_gate"], request.span_m, request.rail_count))


def _change_screen(prior, descriptors):
    """A frozen, three-measurement prior shared by both steering arms.

    Use only the observations from before the interruption. No live evaluator,
    cross-bridge training pool, outcome of a proposed edit or other arm's update.
    """
    if len(prior) != 3 or len({r["bridge_id"] for r in prior}) != 1:
        raise ValueError("Expected three measurements on one interrupted design")
    observations = [ModalStateObservation(**r["modal_observation"]) for r in prior]
    if any(o.physics_sha256 != r["physics_sha256"] or not o.is_admissible_for_training()
           for o, r in zip(observations, prior, strict=True)):
        raise ValueError("Unverified interruption history")
    screen = TwoStageSafetyScreener(
        ModalSpacePIGP(n_modes=18, mc_seed=SEED, n_mc_samples=64, max_lbfgs_iter=10),
        trial_id=prior[0]["bridge_id"])
    if screen.seed_bank(observations) != len(prior):
        raise ValueError("Duplicate interruption observation")
    pred = screen.surrogate.predict(descriptors)
    action, reasons = screen.classify_prediction(pred)
    return dict(model="ModalSpacePIGP", action=action, reasons=list(reasons), bank_size=len(prior),
                bank_sha256=digest([r["modal_observation"] for r in prior]),
                prior_physics_sha256=[r["physics_sha256"] for r in prior], blind_isolation=True,
                prediction_sha256=pred.payload_sha256, normalized_sigma=float(pred.normalized_sigma),
                p_safe=float(pred.p_safe), support_distance=pred.support_distance,
                full_physics_required=True, observation_admitted=False, persistence_enabled=False,
                engineering_release=False)


class DesignPool:
    def __init__(self, guard, request):
        self.guard = guard
        self.request = request
        self.facade = UnifiedChiefFacade()
        self.envelope = build_contract(request)
        self.recipes = recipes(request, self.envelope)

    def get(self, slot, *, prior=None):
        req, env, recipe = self.request, self.envelope, self.recipes[slot]
        key = digest([req.to_dict(), env["envelope_sha256"], recipe])
        if key in self.guard.measurements:
            row = self.guard.measurements[key]
        else:
            start = perf_counter()
            prepared = compile_scheme(self.facade, req, env, recipe)
            spec, data = prepared[:2]
            meta = dict(observation_id=data[4], bridge_id=spec.name, descriptors=describe(spec, data),
                        topology_family=spec.framing_mode + "/" + spec.portal_stays)
            screen = _change_screen(prior, meta["descriptors"]) if prior is not None else None
            row = evaluate(self.facade, req, env, recipe, prepared=prepared, observation=meta)
            if (row.pop("evidence_sha256") != canonical_sha256(row) or data[4] != row["physics_sha256"]
                    or geometry_sha(env, data) != row["geometry_sha256"]):
                raise ValueError("Unbound local solver measurement")
            row["cad_summary"].pop("assembly_file", None)
            if screen is not None:
                row["surrogate_screen"] = dict(screen, evaluator_invoked=True)
            row.update(bridge_id=spec.name, measurement_seconds=perf_counter() - start,
                       vehicle_spec=asdict(spec), slot=slot, envelope_sha256=env["envelope_sha256"])
            row = canonical_normalize(row)
            self.guard.save_measurement(key, row)
        if prior is not None and (row.get("surrogate_screen", {}).get("bank_sha256")
                                  != digest([r["modal_observation"] for r in prior])):
            raise ValueError("Cached proposal has a different interruption history")
        if (row["slot"] != slot or row["recipe"] != recipe or row["envelope_sha256"] != env["envelope_sha256"]
                or check_design(row, req) != row["hard_gates_passed"]):
            raise ValueError("Inconsistent cached V4 design")
        return row

    def handoff(self, row, instruction, replay):
        """Validate the actual downstream facade response without invoking its native entry."""
        req, env = self.request, self.envelope
        if not check_design(row, req):
            raise ValueError("Unverified design cannot enter a spot-check queue")
        request = replace(req, steering_text=instruction, evolution_events=())
        design = universal.design(self.facade, request, engine=replay)
        spec, data = universal.reconstruct(self.facade, design)
        manifest = universal.checked_manifest(self.facade, design, spec, data)
        if (row["physics_sha256"] != data[4] or row["geometry_sha256"] != geometry_sha(env, data)
                or row["structural_graph_sha256"] != design["structural_graph_sha256"]
                or row["cad_summary"]["manifest_sha256"] != manifest.manifest_sha256
                or canonical_normalize(asdict(spec)) != row["vehicle_spec"]
                or not validate_ledger(row["reaction_gate"], req.span_m, req.rail_count, data[3])):
            raise ValueError("Unreproducible verification candidate")
        return dict(request=req.to_dict(), envelope=env, bridge_spec=asdict(spec.bridge),
                    survey_origin_mm=row["survey_origin_mm"], facade_design=design,
                    native_cad_verified=False, native_fea_verified=False,
                    **{k: row[k] for k in ("design_id", "recipe", "vehicle_spec", "metrics", "hard_gates",
                                           "geometry_sha256", "physics_sha256", "structural_graph_sha256",
                                           "cad_summary", "buckling", "engineering_release")})
