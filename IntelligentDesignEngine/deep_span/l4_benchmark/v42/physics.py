"""Geometry-only sampling, exact physical identity and the existing V4 mechanics."""
from __future__ import annotations

from dataclasses import asdict, replace
from time import perf_counter
from types import SimpleNamespace

from ... import l4_causal as causal
from ...l4_physics.custom_envelope import build_envelope
from ...l4_surrogate.experiments.doe import describe
from ...m4_facade.compilation import _prepare
from ...m4_facade.screening import modal_observation
from .. import blind24_generator as gen, measurements as fe
from ..causal_adapter import SubgraphActionGrammar as Grammar, normalize_mse
from ..evaluation_book import request_id, validate_measurement
from ..llm_budget_guard import digest

STRATA = ("standard_box", "streamlined_wind_nose", "deep_fishbelly", "obstacle_duct")
# One of each geometry in each half. Blocks choose rail counts independently
# of all loads, simulation outcomes, historical champions and arm trajectories.
BLOCKS = ((1, 0, 2, 1), (4, 5, 3, 3))
GEOMETRY_ERRORS = (ValueError, StopIteration, IndexError, AssertionError)


def _morph(case, stratum):
    """Use the actual surveyed shape. Do not relabel a T beam as a wind nose."""
    env, bridge = case.envelope, case.spec.bridge
    if stratum in (STRATA[0], STRATA[3]):
        return case
    h = bridge.height
    if stratum == STRATA[2]:
        h += 500
    pts, _, obstacles = gen._profile(bridge.span, bridge.bottom, h, bridge.offset, bridge.web_top,
                                      "box", env.rail_seats_mm, bridge.barriers, None)
    lo, hi, wr, right, top_r, top_l, left, wl = pts
    if stratum == STRATA[1]:
        # Two inclined chamfers on each end, with a short vertical tip.
        xr, xl = right[0], left[0]
        pts = [lo, hi, wr, (xr - 420, h - 260), (xr, h - 145), (xr, h - 105),
               (xr - 420, h), (xl + 420, h), (xl, h - 105), (xl, h - 145),
               (xl + 420, h - 260), wl]
        zones = ["soffit", "web", "wing_soffit", "wing_soffit", "skip", "skip", "skip",
                 "skip", "skip", "wing_soffit", "wing_soffit", "web"]
        # Keep the screen footprints on the new, shorter flat upper edge.
        obstacles = [[(x + (420 if x < bridge.offset else -420), y) for x, y in ring]
                     for ring in obstacles]
    else:
        # Deepened, polygonal parabolic haunches with flat, unchanged rail seats.
        def curve(a, b):
            return [(a[0] + (b[0] - a[0]) * t, b[1] * (0.48 * t + 0.52 * t*t))
                    for t in (0.25, 0.5, 0.75)]
        pts = [lo, hi, *curve(hi, wr), wr, right, top_r, top_l, left, wl, *reversed(curve(lo, wl))]
        zones = ["soffit", *(["web"] * 4), "wing_soffit", "skip", "skip", "skip",
                 "wing_soffit", *(["web"] * 4)]
    raw = build_envelope(env.name, env.span_m, env.rails, polyline=pts, obstacles=obstacles)
    updated = replace(raw, rail_seats_mm=env.rail_seats_mm, topologies=env.topologies,
                      vehicle_placement_region={**raw.vehicle_placement_region,
                                                 "rail_seats_mm": env.rail_seats_mm})
    payload = updated.record()
    del payload["envelope_sha256"]
    updated = replace(updated, envelope_sha256=causal.sha256_canonical(payload))
    bridge = replace(bridge, height=h, obstacles=updated.obstacles)
    return replace(case, spec=replace(case.spec, bridge=bridge), envelope=updated, zones=tuple(zones))


def compile_design(case, recipe):
    design = Grammar.compile(case.spec, recipe)
    env = case.envelope
    if (design.bridge != case.spec.bridge or design.rails.positions != env.rail_seats_mm
            or design.name != env.name or not design.interface_lock):
        raise ValueError("Locked survey or interface changed")
    data = _prepare(design, gen._parse(env, case.zones))
    contours = [env.polyline, *env.obstacles]
    # V4.1 splits tall screens into several solids sharing one survey_index.
    indices = {p["survey_index"] for p in data[1]["parts"] if "survey_index" in p}
    if (indices != set(range(len(contours))) or
            causal.sha256_canonical(data[0]["contours"]) != causal.sha256_canonical(contours)):
        raise ValueError("Incomplete survey reference")
    return design, data


def cohort(seed):
    key = f"v42|{seed}"
    cases = []
    for blocks in BLOCKS:
        for i, block in enumerate(blocks):
            pos = (i - gen._draw(key, f"rotate{block}", 0, 3)) % 4
            index = 4 * block + pos
            for attempt in range(1, 65):
                try:
                    case = _morph(gen._case(index, attempt, seed=key), STRATA[i])
                    _, data = compile_design(case, ())
                except GEOMETRY_ERRORS:
                    if attempt == 64:
                        raise
                    continue
                cases.append(replace(case, mesh=dict(stratum=STRATA[i], nodes=len(data[3]["nodes"]),
                                                      beams=len(data[3]["beams"]), physics_sha256=data[4],
                                                      engineering_release=False)))
                break
    spans = {case.spec.bridge.span for case in cases}
    if (len(spans) != 8 or spans.intersection(gen.reference_spans().values())
            or len({c.spec.name for c in cases}) != 8
            or len({c.envelope.envelope_sha256 for c in cases}) != 8):
        raise ValueError("Missing or non-independent test bridges")
    return tuple(cases)


def _measure(spec, data, descriptors):
    """Keep the signed all-state gate and capture the same solve's modal observations."""
    start = perf_counter()
    modal = {}

    def energy(graph, context, mode):
        _, raw = fe._energy(graph, context, mode)
        # The six-member projection predates the explicit end-plate springs.
        # Preserve their measured energy as a separate seventh channel.
        if abs(sum(raw["strain_energy_pct"].values()) - 100) > 1e-7:
            raise ValueError("Incomplete controlling-mode strain energy")
        weights = normalize_mse(raw["strain_energy_pct"])
        return {k: 100 * v for k, v in weights.items()}, raw

    def signed(*args, **kwargs):
        result = fe._consistent(*args, **kwargs)
        analysis = kwargs["analysis"]
        modes = analysis[2]
        modal["state"] = fe.cb.extract_modal_state(spec, data, basis=kwargs["basis"], m=18,
                                                   compute_consistent_kg=False, analysis=analysis)
        modal["peak3"] = fe.screen.widened(data[3], modes["freq"], modes["modes"], 3)
        return result

    def factor(design, graph):
        basis = fe.mechanics.factor(design, graph)
        if basis["walking"][2][-1] <= 3.30:
            return fe._bound(fe.mechanics.factor, eigen=fe.screen.eigen)(design, graph)
        return basis

    measure = fe._bound(fe.measure, _energy=energy, _consistent=signed, mechanics=SimpleNamespace(factor=factor))
    row = measure(spec, data)
    row["measurement_seconds"] = perf_counter() - start
    validate_measurement(row)
    row["descriptors"] = descriptors
    if row["zero_clash"] and row["lambda_cr"] > 0:
        metrics = dict(max_stress_mpa=row["stress_mpa"], buckling_lambda=row["lambda_cr"],
                       deflection_ratio=max(row["live_arm_ratio"], row["live_bay_ratio"]),
                       **{k: row[k] for k in ("rail_kn", "seat_kn", "k_nom", "k_105", "k_park")})
        for axis in "zy":
            for p, peak in enumerate((row["peak_1pct"], row["peak_2pct"], modal["peak3"]), 1):
                metrics[f"broadband_{axis}_acc_{p}pct"] = peak[axis.upper()]["acc"]
        metadata = dict(observation_id=data[4], bridge_id=spec.name, descriptors=descriptors,
                        topology_family=spec.framing_mode + "/" + spec.portal_stays)
        row["observation"] = modal_observation(
            metadata, dict(metrics=metrics, physics_sha256=data[4],
                           hard_gates=dict(solver_converged=True, zero_clash=row["zero_clash"])), modal["state"])
    return causal.canonical_normalize(row)


class PhysicsBook:
    """Same exact design may be reused across arms, never twice within a trial.

    A controller only sees responses to its own explicit requests. Cached results
    are keyed on the survey, starting graph, ordered recipe and measured FE identity.
    """
    def __init__(self, guard):
        self.guard = guard
        self.index = {}
        self.requests = {}
        for row in guard.measurements.values():
            if "request" in row:  # disjoint facade calibration rows have no test request
                self._index(row)

    def _index(self, row):
        validate_measurement(row)
        projected = normalize_mse(row["mse_raw_pct"])
        if (abs(sum(row["mse_raw_pct"].values()) - 100) > 1e-7
                or any(abs(100*v - row["mse_6zone_pct"][k]) > 1e-7 for k, v in projected.items())):
            raise ValueError("Incomplete modal energy projection")
        if row["physics_sha256"] in self.index or row["request"] in self.requests:
            raise ValueError("Non-unique test measurement")
        self.index[row["physics_sha256"]] = row
        self.requests[row["request"]] = row

    def evaluate(self, case, recipe, seen, fold=None):
        request = digest([asdict(case.spec), request_id(case, recipe)])
        row = self.requests.get(request)
        if row is None:
            try:
                design, data = compile_design(case, recipe)
            except GEOMETRY_ERRORS:
                if not recipe:
                    raise
                return None
            identity = data[4]
            row = self.index.get(identity)
            descriptors = row["descriptors"] if row else describe(design, data)
        else:
            identity, descriptors = row["physics_sha256"], row["descriptors"]
        if identity in seen:
            return None
        if not recipe and identity != case.mesh["physics_sha256"]:
            raise ValueError("Initial mesh differs from the qualified design")
        # Even exact-cache replay gives the screener only pre-solve metadata.
        screening = fold.screen(descriptors) if fold else None
        if row is None:
            row = _measure(design, data, descriptors)
            row.update(request=request, recipe=list(recipe))
            self.guard.save_measurement(identity, row)
            self._index(row)
        if row["bridge_id"] != case.spec.name or row["span_mm"] != case.spec.bridge.span:
            raise causal.PrefixLeakageError("Foreign response")
        self.requests[request] = row
        if fold:
            fold.observe(screening, row)
        return row, screening
