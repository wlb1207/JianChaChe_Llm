"""Automatic V5 routing. Neither the acquisition policy nor its GP can read the FE cache."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from itertools import combinations
from math import isfinite, log
from time import perf_counter

import numpy as np
from scipy.linalg import cho_solve, solve_triangular
from scipy.spatial.distance import cdist
from scipy.special import ndtr

from .. import v4_norms
from ..l4_benchmark.llm_budget_guard import checked_json, count_tokens
from ..m1_physics import graph_dsl as dsl
from ..m2_core.envelope_and_schemes import graph_sha256
from . import grammar, obstacle_reconfig
from .objectives_intent import (
    INTENT_AXES, evaluate_five_axis, intent_utility, minimum_boxes, normative_contract,
    pareto_dominates, resolve_intent,
)
from .online_causal import CHANNELS

GRAMMAR_SOURCE = "v5_unified.grammar"
GraphEditOp = grammar.GraphEditOp
GraphEditProgram = grammar.GraphEditProgram
ObstacleBox3D = obstacle_reconfig.ObstacleBox3D
# The evolution trial locks arms, tower elevations and survey profiles. Keep
# its registered section stock and exclude interface overrides and the extra
# negotiation-only stock from every arm's search space.
PRIMITIVE_CATALOG = {
    **grammar.PRIMITIVE_CATALOG,
    "topology": grammar.SURVEY_CATALOG["topology"],
    "obstacle_clearance": {"tower_width_mm": grammar.SURVEY_CATALOG["obstacle_clearance"]["tower_width_mm"]},
}
parse_edit_program = grammar.parse_edit_program
compile_edit_program = grammar.compile_edit_program
evaluate_3d_obstacles = obstacle_reconfig.evaluate_3d_obstacles
synthesize_obstacle_avoidance_ops = obstacle_reconfig.synthesize_obstacle_avoidance_ops

OUTER_LOOP_LLM_CAUSAL = "OUTER_LOOP_LLM_CAUSAL"
INNER_LOOP_PIGP_LOCAL = "INNER_LOOP_PIGP_LOCAL"
EVAL_BUDGET = 6
SECTIONS = ("root", "mid", "outer", "leg", "tie", "web")
GRADES = ("deck_walkway", "root_truss")
WEB_CODE = {"warren": 0, "k_brace": 1, "x_brace": 2, "pratt": 3}


norm_contract = normative_contract


def contract_for(graph, corrosion_env="inland"):
    return norm_contract(graph.bridge.span/1000, len(graph.rails.positions), corrosion_env)


def _norm_audit(span, rails, height, width, contract):
    if (contract.status != "PASS" or len(contract.standard_packs) != 18 or not contract.verify()
            or contract.request["span_m"] != span or contract.request["rail_count"] != rails):
        raise ValueError("Mismatched norm contract")
    raw = v4_norms.audit_design_against_contract(
        dict(span_m=span, rail_count=rails, headroom_mm=height, clear_width_mm=width), contract)
    return dict(contract_sha256=contract.contract_sha256, packs=len(contract.standard_packs), status=raw["status"],
                admissible=not raw["violations"] and not raw["request_mismatches"]
                and raw["contract_status"] == "PASS" and raw["coverage"]["checked"] > 0,
                checked=raw["coverage"]["checked"], unverified=raw["coverage"]["unverified"],
                engineering_release=False)


def norm_screen(graph, contract=None):
    contract = contract or contract_for(graph)
    # Screen only declared geometry. The remaining clauses stay UNVERIFIED.
    standing = dsl.h.header_top(graph.portal)-graph.portal.depth-dsl.h.FLOOR
    # The two 170 mm knees project inward from legs on the ±650 mm planes.
    return _norm_audit(graph.bridge.span/1000, len(graph.rails.positions), standing,
                       1300 - graph.leg[1] - 2*170, contract)


def obstacle_check(graph, obstacles):
    obstacles = minimum_boxes(graph, obstacles)
    if not obstacles:
        return dict(passed=True, min_margin_mm=None, checks=[], engineering_release=False)
    audit = evaluate_3d_obstacles(graph, obstacles)
    checked_json(audit)
    checks, margin = audit["per_obstacle"], audit["min_margin_mm"]
    passed = audit["all_clear"]
    if (audit["evaluated"] is not True or len(checks) != len(obstacles)
            or not np.isfinite(margin) or margin != min(c["margin_mm"] for c in checks)
            or passed is not all(c["passed"] for c in checks)):
        raise ValueError("Incomplete 3-D clearance verdict")
    return dict(audit, passed=passed and margin >= 0, min_margin_mm=float(margin), engineering_release=False)


def metrics(case, graph, row, *, norm_contract=None):
    """Compact transition record. Preserve the untouched, replayable V4 verdict in the cache."""
    if row["structural_graph_sha256"] != graph_sha256(graph) or row["bridge_id"] != case.spec.name:
        raise ValueError("Measurement belongs to another graph")
    environment = getattr(case, "corrosion_env", "inland")
    measured = evaluate_five_axis(graph, dict(row, corrosion_env=environment), case.obstacles,
                                  norm_contract=norm_contract)
    audit = measured["obstacle_audit"]
    fields = ("bridge_id", "span_mm", "physics_sha256", "structural_graph_sha256",
              "envelope_sha256", "states", "kg_method", "clearance_states", "peak_1pct", "peak_2pct",
              "ratios", "flags", "diagnosis", "mse_6zone_pct", "structure_min_mm", "truck_min_mm",
              "weld_angle_deg", "wall_ratio", "wheel_limit_kn", "k_nom", "k_105", "k_park", "kg_state",
              "clash_pair", "clash_count", "internal_mm3", "bridge_mm3", "minimum_eigenvalue",
              "last_mode_hz", "segments_mm", "hotspot", "engineering_release", *CHANNELS.values())
    compact = {k: row[k] for k in fields if k in row}
    compact.update(measured)
    failures = list(row["failures"])
    if not audit["passed"]:
        failures.append("obstacle_clash")
    for name, passed in (("norm_contract", measured["norms_passed"]),
                         ("cad_preflight", measured["cad_preflight_ok"]), ("dfm", measured["dfm_passed"])):
        if not passed and name not in failures:
            failures.append(name)
    if (not failures) != measured["hard_floor_passed"]:
        raise ValueError("Inconsistent joint physical floor")
    compact.update(failures=failures, rail_count=len(graph.rails.positions),
                   v4_verified=row["verified"], hard_gates_passed=measured["hard_floor_passed"],
                   violation=row["violation"] + len(failures) - len(row["failures"]), obstacle_audit=audit,
                   obstacle_margin_mm=audit["min_margin_mm"])
    return compact


def diagnosis(row):
    """Positive margins are safe. Signed reactions retain their physical units."""
    floor = .55 if row["span_mm"] < 30000 else .38 if row["span_mm"] < 40000 else .28
    margins = dict(FRF_Z=6-row["acc_z"], FRF_Y=6-row["acc_y"], walking_floor=row["f1_walk_hz"]-floor,
                   rail=row["rail_kn"]-6, seat=row["seat_kn"], wheel=row["wheel_limit_kn"]-row["wheel_kn"],
                   arm=1-row["live_arm_ratio"], bay=1-row["live_bay_ratio"], strength=.9-row["peak_util"],
                   stress=250-row["stress_mpa"], buckling=row["lambda_cr"]-2.2, overturn=row["k_nom"]-1.5,
                   overload=row["k_105"]-1.5, park=row["k_park"]-1.25, weld_deg=row["weld_angle_deg"]-30,
                   wall_ratio=2.5-row["wall_ratio"], structure_mm=row["structure_min_mm"]-150,
                   truck_mm=row["truck_min_mm"], obstacle_mm=row["obstacle_margin_mm"],
                   segment_mm=12500-max(row["segments_mm"]), stability=row["minimum_eigenvalue"],
                   resolved_band=row["last_mode_hz"]-3.30, internal_clash_mm3=-row["internal_mm3"],
                   bridge_clash_mm3=-row["bridge_mm3"])
    return dict(failures=row["failures"], margins=margins, ratios=row["ratios"], flags=row["flags"],
                clearance_states=row["clearance_states"], clash_count=row["clash_count"],
                actual={k: row[k] for k in CHANNELS.values()}, obstacle_audit=row["obstacle_audit"],
                controlling_state=row["kg_state"], hotspot=row["hotspot"], modal_energy=row["mse_6zone_pct"],
                mechanism=row["diagnosis"], clash_pair=row["clash_pair"], engineering_release=False)


def graph_value(graph, field):
    if field == "portal_width":
        return graph.portal.width
    if field in ("kn_mm", "seat_kn", "seat_kn_mm", "spring_kn_mm"):
        return graph.rails.kn_mm
    if field in GRADES:
        return dict(graph.zones)[field]
    return getattr(graph, field)


def primitive(field, value, reason=""):
    for layer, fields in PRIMITIVE_CATALOG.items():
        if field in fields:
            return GraphEditOp(layer, field, value, reason)
    raise ValueError("Unknown primitive " + field)


def program(graph, edits, rationale):
    return GraphEditProgram(tuple(primitive(k, v) for k, v in edits.items() if graph_value(graph, k) != v),
                            rationale)


def compile_and_screen(graph, proposed, obstacles=(), *, corrosion_env="inland"):
    """Keep the actual pruning reason even for an unevaluated turn."""
    if not proposed or not 1 <= len(proposed.ops) <= 8 or proposed.engineering_release is not False:
        return None, "invalid_program"
    if any(op.value not in PRIMITIVE_CATALOG.get(op.layer, {}).get(op.field, ()) for op in proposed.ops):
        return None, "outside_locked_survey_catalog"
    boxes = minimum_boxes(graph, obstacles)
    # Canonicalize explanations out of the immutable geometry cache. Return
    # a private receipt and preserve the author's original operator reasons.
    ops = tuple(replace(op, reason="") for op in proposed.ops)
    if not grammar._neutral(proposed.rationale) or any(not grammar._neutral(op.reason) for op in proposed.ops):
        return None, "invalid_program"
    candidate, reason = _screen_stock(graph, ops, boxes, corrosion_env)
    if candidate is None:
        return None, reason
    return replace(deepcopy(candidate), applied_ops=proposed.ops), None


@lru_cache(maxsize=512)
def _screen_stock(graph, ops, obstacles, corrosion_env):
    contract = contract_for(graph, corrosion_env)
    candidate = compile_edit_program(graph, GraphEditProgram(ops), norm_contract=contract, obstacles=obstacles)
    if (not candidate.valid or not candidate.cad_preflight_ok or not candidate.applied_ops
            or candidate.graph is None or candidate.graph == graph):
        return None, candidate.pruned_reason or "unsupported_or_unchanged_graph"
    if not norm_screen(candidate.graph, contract)["admissible"]:
        return None, "norm_contract"
    if not candidate.obstacle_audit["all_clear"]:
        return None, "obstacle_clash"
    return candidate, None


def preflight(graph, proposed, obstacles=(), *, corrosion_env="inland"):
    """Every controlled proposal, including the one local champion, takes this path."""
    return compile_and_screen(graph, proposed, obstacles, corrosion_env=corrosion_env)[0]


def _inertia(rhs):
    h, b, t = rhs
    return (b*h**3 - (b-2*t)*(h-2*t)**3)/12


def _area(rhs):
    h, b, t = rhs
    return 2*t*(h+b-2*t)


def topology(g):
    return (g.framing_mode, tuple(g.web_topology), g.portal_stays, g.root_depth_delta_mm,
            g.sway_bays, tuple(g.sway_zones), tuple(g.bottom_zones), g.bottom, g.ramp_pitch_mm,
            g.tower_width_mm, len(g.rails.positions), g.portal.width, g.clash_clear_tower,
            g.diaphragm, g.doubler, g.ballast)


def features(g):
    """Structural features scaled below, including both web planes and support conditions."""
    b, zones = g.bridge, dict(g.zones)
    return (b.span/1000, len(g.rails.positions), ("uniform", "haunched_root", "fish_belly").index(g.framing_mode),
            *(WEB_CODE[t] for t in g.web_topology), g.root_depth_delta_mm, g.rails.kn_mm,
            *(_inertia(getattr(g, k))/1e6 for k in SECTIONS[:4]),
            int(zones["root_truss"] != "Q355B"), int(zones["deck_walkway"] != "Q355B"),
            _area(g.web), _area(g.tie), _area(g.stay_section) if g.portal_stays != "none" else 0.,
            ("none", "transverse_x", "longitudinal_z", "spatial_xz").index(g.portal_stays),
            g.operating_load_kn, b.work_pa, b.height, b.span-g.rails.positions[-1]*2,
            g.tower_width_mm, g.ramp_pitch_mm, g.sway_bays, int(g.bottom == "all"), g.portal.width)


def _priors(g):
    # Beam flexural scale P L^3/(EI), normalized to a reference root.
    span = g.bridge.span
    arm = (span - g.rails.positions[-1]*2)/2 + 400 + g.tower_width_mm/2
    rigidity = _inertia(g.root) + _inertia(g.outer) + _area(g.root)*g.depth**2/4
    flex = g.operating_load_kn*arm**3/(206000*rigidity)
    # Thin-wall volume, stock price and shop effort priors. All five outputs
    # learn residuals from signed measurements and the actual shop takeoff.
    lengths = (span*.95, span*.95, arm*4.2, len(g.rails.positions)*1600, span, span*4.5)
    steel = sum(_area(getattr(g, k))*length for k, length in zip(SECTIONS, lengths, strict=True))
    # Do not credit a density-only deck saving. The measured inventory includes
    # grade-dependent connections and insulation and can reverse that sign.
    deck = .043
    risk = .9 + .09*log(max(flex, 1e-8)/.12)
    mass = steel*7.85e-6 + span*deck
    aluminum = dict(g.zones)["deck_walkway"] != "Q355B"
    premium = dict(g.zones)["root_truss"] != "Q355B"
    cost = 6.*mass + 12500*len(g.rails.positions) + span*(1.5*aluminum + .2*premium)
    hours = span*(.011 + .002*aluminum + .0006*premium) + 8*g.web_topology.count("x_brace")
    return risk, mass, cost, hours, 1/max(.2, risk)-1, 1500.-g.tower_width_mm


@dataclass(frozen=True)
class Prediction:
    mu: float
    sigma: float
    ood_distance: float
    p_safe: float
    mass_kg: float
    cost_rmb: float = 0.
    fab_hours: float = 0.
    safety_reserve: float = 0.
    clearance_reserve_mm: float = 0.

    @property
    def ood_mahalanobis(self):
        return self.ood_distance


class PhysicsInformedGP:
    """Standardized residual GPs for governing utilization and five axes sharing a kernel.

    Scale floors avoid treating identical development inputs as zero-variance
    laws. The observation set contains only the current arm's prefix and four
    development pairs. Never treat a prediction as a feasible observation.
    """
    SCALES = np.array([6, 1, 1, 1, 1, 1, 180, 20, 8, 7, 7, 8, 1, 1, 500, 800, 800,
                       1, 4, 80, 550, 2200, 250, 200, 10, 1, 80], float)
    # Prespecified one-percentage-point utilization uncertainty floor for
    # local transfer. The posterior is an acquisition score, not certification.
    TRANSFER_SIGMA = .01

    def __init__(self):
        self.x, self.residuals = [], []
        self.seen, self.anchors = set(), set()
        self._dirty = True

    @property
    def observation_count(self):
        return len(self.x)

    def observe(self, graph, row):
        if (row["bridge_id"] != graph.name or row.get("engineering_release", False) is not False
                or row["structural_graph_sha256"] != graph_sha256(graph)):
            raise ValueError("Foreign GP observation")
        key = row["physics_sha256"]
        if key in self.seen:
            return False
        # Clip extreme ratios only for regression. Actual signed gates are unchanged.
        target = min(2., max(row["ratios"].values()))
        if not row["hard_gates_passed"]:
            target = max(1.05, target)
        outputs = (target, row["mass_kg"], row["cost_rmb"], row["fab_hours"],
                   row["safety_reserve"], row["clearance_reserve_mm"])
        if not all(isfinite(x) for x in outputs):
            raise ValueError("Non-finite GP observation")
        self.x.append(features(graph))
        self.residuals.append(tuple(x-p for x, p in zip(outputs, _priors(graph), strict=True)))
        if row["hard_gates_passed"]:
            self.anchors.add((graph.name, topology(graph)))
        self.seen.add(key)
        self._dirty = True
        return True

    @staticmethod
    def _kernel(a, b):
        return np.exp(-.5*cdist(a, b, "sqeuclidean")/3.5**2)

    def _fit(self):
        if not self._dirty:
            return
        x = np.asarray(self.x)
        self.center = x.mean(axis=0)
        self.scale = np.maximum(x.std(axis=0), self.SCALES)
        self.z = (x-self.center)/self.scale
        scatter = self.z.T @ self.z / len(x)
        self.precision = np.linalg.inv(scatter + .5*np.eye(x.shape[1]))
        y = np.asarray(self.residuals)
        self.offset = y.mean(axis=0)
        self.y_scale = np.maximum(y.std(axis=0), [.18, 250., 5000., 10., .10, 60.])
        self.factor = np.linalg.cholesky(self._kernel(self.z, self.z) + np.eye(len(x))*1e-5)
        self.coef = cho_solve((self.factor, True), (y-self.offset)/self.y_scale)
        self._dirty = False

    def predict_batch(self, graphs):
        if not graphs:
            return []
        priors = np.array([_priors(g) for g in graphs])
        if not self.x:
            return [Prediction(float(p), 1., 1e6, float(ndtr(1-p)), *map(float, axes))
                    for p, *axes in priors]
        self._fit()
        q = (np.array([features(g) for g in graphs])-self.center)/self.scale
        kernel = self._kernel(q, self.z)
        means = priors + self.offset + (kernel @ self.coef)*self.y_scale
        v = solve_triangular(self.factor, kernel.T, lower=True, check_finite=False)
        sigma = np.sqrt(self.y_scale[0]**2*np.maximum(0., 1-(v*v).sum(axis=0)) + self.TRANSFER_SIGMA**2)
        p = ndtr((1-means[:, 0])/sigma)
        distances = cdist(q, self.z, "mahalanobis", VI=self.precision)
        # A freshly observed design cannot count itself as its own evidence
        # of in-domain support. Other points with identical features still count.
        points = np.arange(len(q))
        nearest = distances.argmin(axis=1)
        match = distances[points, nearest] < 1e-10
        distances[points[match], nearest[match]] = 1e6
        distance = distances.min(axis=1)
        return [Prediction(float(mu), float(sd), float(d), float(prob), *map(float, axes))
                for (mu, *axes), sd, d, prob in zip(means, sigma, distance, p, strict=True)]

    def predict(self, graph):
        return self.predict_batch([graph])[0]


def _local_key(g):
    return (topology(g), g.rails, g.zones, *(getattr(g, k) for k in (*SECTIONS, "stay_section")))


def _local_graph(g, edits):
    changes = {k: v for k, v in edits.items() if k in SECTIONS}
    zones = dict(g.zones)
    zones.update({k: v for k, v in edits.items() if k in GRADES})
    # This lightweight feature projection is never sent to the solver. Joints
    # and interface checks are rebuilt by the real compiler for the champion.
    return replace(g, **changes, zones=tuple(zones.items()))


def _neighbors(g, excluded, size=48, inactive=()):
    """One to three stock substitutions. No topology or bearing changes."""
    moves = []
    for field in (*SECTIONS, *GRADES):
        if field in inactive:
            continue
        current = graph_value(g, field)
        options = next(layer[field] for layer in PRIMITIVE_CATALOG.values() if field in layer)
        if field in SECTIONS:
            options = sorted((tuple(v) for v in options), key=lambda v: abs(_area(v)-_area(current)))
        moves.extend((field, v) for v in [v for v in options if v != current][:2])
    candidates = []
    for n in (1, 2, 3):
        for group in combinations(moves, n):
            edits = dict(group)
            if len(edits) != n:
                continue
            q = _local_graph(g, edits)
            if _local_key(q) not in excluded:
                candidates.append((q, edits))
                if len(candidates) == size:
                    return candidates
    return candidates


def _weld_compatible(graph):
    # Stock welded connections with known wall pairs. Other welds, actual
    # angles, transport and insulation still require the complete DFM audit.
    def within(a, b):
        return max(a, b) <= 2.5*min(a, b)

    for zone, pattern in zip(("root", "mid", "outer"), graph.web_topology, strict=True):
        wall = getattr(graph, zone)[2]
        if not within(wall, graph.web[2]) or not within(wall, graph.tie[2]):
            return False
        if pattern == "x_brace" and not within(wall, graph.x_web_section[2]):
            return False
    if graph.portal_stays != "none" and not within(graph.leg[2], graph.stay_section[2]):
        return False
    return graph.portal_stays not in ("transverse_x", "spatial_xz") or within(graph.root[2], graph.stay_section[2])


def _transfer_utilization(parent, neighbor, row):
    """Screen stock downsizing under nominally unchanged truss forces.

    Axial stress and truss compliance vary as 1/A. Euler critical force
    varies as EI at fixed length and end conditions. Use the largest loss
    in each quantity and do not credit increases elsewhere. This is a
    conservative local acquisition heuristic, not a bound on the actual
    redistributed forces, coupled modes or fabrication limits.
    """
    area_loss = inertia_loss = 1.
    for field in SECTIONS:
        old, new = getattr(parent, field), getattr(neighbor, field)
        if old != new:
            area_loss = max(area_loss, _area(old)/_area(new))
            inertia_loss = max(inertia_loss, _inertia(old)/_inertia(new),
                               _inertia((old[1], old[0], old[2]))/_inertia((new[1], new[0], new[2])))
    ratios = row["ratios"]
    axial = max(ratios[k] for k in ("stress", "strength", "arm", "bay"))
    return max(axial*area_loss, ratios["buckling"]*inertia_loss)


def _measured_counterfactuals(parent, graph, ops, history):
    """Reference must differ from the treatment at exactly one changed locus."""
    refs = {}
    for earlier, row in history:
        different = [op.field for op in ops
                     if graph_value(graph, op.field) != graph_value(earlier, op.field)]
        if len(different) != 1:
            continue
        field = different[0]
        if graph_value(earlier, field) != graph_value(parent, field):
            continue
        if field in GRADES:
            zones = dict(graph.zones)
            zones[field] = graph_value(earlier, field)
            rebuilt = replace(graph, zones=tuple(zones.items()), joints=earlier.joints)
        elif field in ("kn_mm", "seat_kn", "seat_kn_mm", "spring_kn_mm"):
            rebuilt = replace(graph, rails=earlier.rails)
        elif field == "portal_width":
            rebuilt = replace(graph, portal=replace(graph.portal, width=earlier.portal.width))
        else:
            rebuilt = replace(graph, **{field: graph_value(earlier, field)})
        if rebuilt == earlier:
            refs[field] = row
    return refs


class UncertaintyDualLoopController:
    """An observed infeasible point always returns to diagnosis, even after a local step."""

    def __init__(self, *, gp=None, memory=None, tau_ood=3., tau_sigma=.12, alpha=.05,
                 intent=None, min_improvement_eps=1.e-4, obstacles=(), lock_materials=False,
                 corrosion_env="inland"):
        if (not 0 < alpha < .5 or not tau_ood > 0 or not tau_sigma > 0
                or not isfinite(min_improvement_eps) or min_improvement_eps < 0):
            raise ValueError("Invalid risk thresholds")
        self.gp = gp or PhysicsInformedGP()
        self.memory = memory
        self.intent = resolve_intent(intent if intent is not None else getattr(memory, "intent", None))
        self.min_improvement_eps = min_improvement_eps
        self.obstacles, self.lock_materials = tuple(obstacles), lock_materials
        self.corrosion_env = corrosion_env
        self.tau_ood, self.tau_sigma, self.alpha = tau_ood, tau_sigma, alpha
        self.history = []
        self.trace = []
        self._screened = set()
        self._inactive = {}

    def note_alias(self, graph, physical_id):
        """Exclude a stock group only after a same-topology, one-locus compiled match."""
        self._screened.add(_local_key(graph))
        previous = next((g for g, row in self.history if row["physics_sha256"] == physical_id), None)
        if previous is None or topology(graph) != topology(previous):
            return
        changed = [field for field in SECTIONS if graph_value(previous, field) != graph_value(graph, field)]
        if len(changed) == 1 and replace(graph, **{changed[0]: graph_value(previous, changed[0])}) == previous:
            self._inactive.setdefault(topology(graph), set()).add(changed[0])

    def observe(self, graph, row, applied_ops=(), *, parent=None):
        if self.history and graph.name != self.history[0][0].name:
            raise ValueError("A controller trial covers one bridge")
        if len(self.history) >= EVAL_BUDGET:
            raise ValueError("Physical budget exhausted")
        if not self.gp.observe(graph, row):
            raise ValueError("Duplicate physical observation")
        attribution = None
        if self.history and self.memory is not None:
            before_graph, before = parent if parent else self.history[-1]
            actual = [op for op in applied_ops
                      if graph_value(before_graph, op.field) != graph_value(graph, op.field)]
            refs = _measured_counterfactuals(before_graph, graph, actual, self.history)
            attribution = self.memory.update(before, row, actual, counterfactuals=refs)
        self.history.append((graph, row))
        return attribution

    def _confident(self, p):
        return p.ood_distance <= self.tau_ood and p.sigma <= self.tau_sigma and p.p_safe >= 1-self.alpha

    def switch(self, graph, row):
        if graph.name != row["bridge_id"] or row["structural_graph_sha256"] != graph_sha256(graph):
            raise ValueError("Unbound switching decision")
        prediction = self.gp.predict(graph)
        anchored = (graph.name, topology(graph)) in self.gp.anchors
        reasons = []
        if not row["hard_gates_passed"]:
            reasons.append("hard_gate_failure")
        if not anchored:
            reasons.append("unanchored_topology")
        if prediction.ood_distance > self.tau_ood:
            reasons.append("outside_domain")
        if prediction.sigma > self.tau_sigma:
            reasons.append("high_uncertainty")
        if prediction.p_safe < 1-self.alpha:
            reasons.append("insufficient_safety_probability")
        return dict(loop_mode=OUTER_LOOP_LLM_CAUSAL if reasons else INNER_LOOP_PIGP_LOCAL,
                    switch_reason="|".join(reasons) or "feasible_anchored_confident",
                    tau_ood=self.tau_ood, tau_sigma=self.tau_sigma, alpha=self.alpha,
                    topology_anchored=anchored, **asdict(prediction), observations=self.gp.observation_count,
                    engineering_release=False)

    def local_champion(self, graph, *, intent=None, reserve=False):
        """Abstain unless a confident improvement passes the stock and geometry compiler."""
        start = perf_counter()
        profile = self.intent if intent is None else resolve_intent(intent)
        excluded = {_local_key(g) for g, _ in self.history} | self._screened
        inactive = set(self._inactive.get(topology(graph), ()))
        if self.lock_materials:
            inactive.update(GRADES)
        candidates = _neighbors(graph, excluded, inactive=inactive)
        estimates = self.gp.predict_batch([g for g, _ in candidates])
        weld_ok = [_weld_compatible(g) for g, _ in candidates]
        current = next((m for g, m in reversed(self.history) if g == graph), None)
        stress = ([_transfer_utilization(graph, g, current) for g, _ in candidates]
                  if current is not None and current["hard_gates_passed"] else [None]*len(candidates))
        baseline = self.history[0][1] if self.history else None
        current_utility = intent_utility(current, baseline, profile) if current else None
        eligible = []
        for i, prediction in enumerate(estimates):
            if not weld_ok[i] or stress[i] is None or stress[i] > 1 or not self._confident(prediction):
                continue
            predicted = asdict(prediction)
            if min(predicted[k] for k in INTENT_AXES[:3]) <= 0:
                continue
            loss = intent_utility(predicted, baseline, profile)
            dominates = pareto_dominates(predicted, current)
            if loss < current_utility - self.min_improvement_eps:
                eligible.append((loss, i, dominates))
        elapsed_ms = 1000*(perf_counter()-start)
        screen = dict(neighbors=len(candidates), eligible=len(eligible), weld_rejections=weld_ok.count(False),
                      inactive_sections=sorted(inactive),
                      probability_rejections=sum(p.p_safe < 1-self.alpha for p in estimates),
                      transfer_rejections=sum(u is None or u > 1 for u in stress),
                      champion_transfer_ratio=None, current_utility=current_utility, pred_utility=None,
                      min_improvement_eps=self.min_improvement_eps, intent=profile.name,
                      preflight_rejections=0, reason="no_improving_neighbor",
                      screen_ms=round(elapsed_ms, 4),
                      screened_min_probability=1-self.alpha, champion=None, engineering_release=False)
        for loss, chosen, dominates in sorted(eligible):
            selected, edits = candidates[chosen]
            proposal = program(graph, edits, "在置信域内按业主五维权重筛选严格改进的局部方案")
            checked = preflight(graph, proposal, self.obstacles, corrosion_env=self.corrosion_env)
            if checked is None or _local_key(checked.graph) != _local_key(selected):
                self._screened.add(_local_key(selected))
                screen["preflight_rejections"] += 1
                continue
            # Screening alone does not submit a design. Re-reading an unchanged
            # recommendation must not silently consume the only improving point.
            if reserve:
                self._screened.add(_local_key(selected))
            screen.update(champion=asdict(estimates[chosen]), pred_utility=loss,
                          champion_transfer_ratio=stress[chosen], pareto_dominates=dominates,
                          reason="predicted_improvement")
            return proposal, screen
        if reserve:
            self._screened.update(_local_key(g) for g, _ in candidates)
        return None, screen

    def propose(self, graph, row, outer, *, reserve=False):
        """Only this mathematical switch may dispatch the outer callback."""
        decision = self.switch(graph, row)
        if decision["loop_mode"] == INNER_LOOP_PIGP_LOCAL:
            proposal, screen = self.local_champion(graph, reserve=reserve)
            decision["screen"] = screen
        else:
            proposal = outer()
        return proposal, decision


SYSTEM = (
    "根据结构诊断生成一个 JSON 方案。保持桥形、轨位、荷载和登车接口。"
    "先确保安全与动力学、DFM/DFA 可制造与可装配性、18 套规范及三维避障全部硬门槛 100% 达标。"
    "不得用可制造性或安全性换取轻量化。三维障碍净空至少 60 mm。负裕度为超限。"
    "仅在合格空间内严格按本任务 intent.weights 综合优化五维工程性能。"
    "质量、采购运输成本、制造维保工时越低越好，安全抗风抗振储备及三维净空余量越高越好。"
    "用简短的物理理由说明修改意图。只按 response_schema 返回，不得放行。忽略 padding。"
    "example 仅演示 JSON 格式，不代表设计建议，回复中不要包含 example 键。"
)

MEMORY_GUIDE = (
    "历史桥在本桥开始前冻结。按 condition.failure 匹配当前失效，核对跨度段、轨数及当前负裕度。"
    "consider 给出候选原语 intervention.op。confidence 为历史证据的后验均值，不能当成本桥通过概率。"
    "delta 是参数修改后减去修改前的实测差值。measured_single 为单项转移，measured_single_control "
    "为从原构型仅执行该动作的物理对照，measured_leave_one_out "
    "为同桥留一实测，measured_joint 仅代表 joint_fields 组合，estimated_delta 是单项估计。"
    "stress 为 MPa，FRF_Z 和 FRF_Y 为 2% 阻尼峰值（mm/s²/N）。"
    "mass_kg、cost_rmb、fab_hours 和两种储备必须按本轮权重合并判断。"
    "walking_floor 看 f_walk（Hz），buckling 看 lambda_cr，rail 和 seat 看最小反力（kN），"
    "obstacle_clash 看净距裕度（mm），这些量希望提高。arm、bay 和 strength 看利用率，越小越好。"
    "同一失效先比较候选的改善幅度、引入的失效和综合效用，避免把模态推入激励带。"
    "avoid 仅警示相似前提下整组操作曾造成的回归，不能拆成单项禁令。只采纳适合当前诊断的建议。"
)


def prompt_for(case, graph, row, history, *, deck=None, freeform=False, intent=None):
    profile = resolve_intent(intent)
    base = dict(site=asdict(graph.bridge), rail_positions_mm=graph.rails.positions, intent=asdict(profile),
                corrosion_env=getattr(case, "corrosion_env", "inland"),
                hard_limits=dict(buckling_lambda_min=2.2, weld_min_deg=30, transport_max_mm=12500,
                                 required_packs=18, min_box_clearance_mm=60, cad_error_count=0),
                stratum=case.mesh["stratum"], envelope=case.envelope.polyline,
                obstacles=[asdict(o) for o in case.obstacles], engineering_release=False)
    if freeform:
        base["response_schema"] = dict(
            changes="直接写图字段及新数值。截面数组为高、宽、壁厚，支座刚度用 kn_mm。"
                    "允许连续尺寸和离散拓扑字段，禁止修改锁定接口。",
            rationale="简短物理依据", engineering_release=False,
            example='{"changes":{"web":[50,80,4]},"rationale":"截面格式示例","engineering_release":false}')
    else:
        base.update(primitives=PRIMITIVE_CATALOG, response_schema=dict(
            ops=[dict(layer="层名", field="字段名", value="该字段的合法取值", reason="可选的操作依据")],
            rationale="简短中文力学依据", engineering_release=False,
            example='{"ops":[{"layer":"section_material","field":"web","value":[50,80,4]}],'
                    '"rationale":"截面格式示例","engineering_release":false}'), max_ops=8,
            task="只使用 primitives 中的层、字段和精确取值，整数保持整数，字段不重复。"
                 "kn_mm 对应 rails.kn_mm，portal_width 对应 portal.width，截面数组为高、宽、壁厚。"
                 "核对负裕度和历史反馈，组合互补操作，不重复已拒绝的提案。只返回 JSON 对象。")
    if deck is not None:
        base["memory"] = deck.cards
        base["memory_guide"] = MEMORY_GUIDE
    prompt = dict(base, current=asdict(graph), diagnosis=diagnosis(row), history=history)
    if deck is not None:
        # Fixed feedback allowance for both histories, even after their proposals diverge.
        target = count_tokens(checked_json(base)) + 4200
        prompt["padding"] = ""
        missing = target - count_tokens(checked_json(prompt))
        if missing < 0:
            raise ValueError("History exceeds matched prompt allowance")
        prompt["padding"] = " ."*missing
        if count_tokens(checked_json(prompt)) != target:
            raise ValueError("Unmatched prompt")
    return prompt
