"""In-process load corners for a sealed design, independent of probabilistic OOS trials."""
from __future__ import annotations

from itertools import product
import math

from .contracts import check_support_reactions


def load_corners(spec, data, walkway, *, enabled=True):
    if type(enabled) is not bool:
        raise ValueError("run_uq must be a JSON boolean")
    base = dict(schema="M4-LOAD-CORNERS-1", run_uq=enabled, engineering_release=False,
                probabilistic=False, method="wind_live_corners", signed_buckling_recomputed=False)
    if not enabled:
        return dict(base, status="NOT_RUN", sample_count=0, survival_count=0,
                    all_corners_passed=None, failed_checks=[],
                    reason="请求中关闭了角点计算。设置 run_uq=true 可在交付时重新计算。")

    from ..m1_physics import graph_dsl as dsl
    from ..m2_core import mechanics
    from ..m3_blind import screen
    from .compilation import _load_bindings

    _, perturb = _load_bindings(-walkway)
    graph = data[3]
    # The mesh, spring, stiffness and modal mass are invariant. Only the load
    # vectors change. analyze rebuilds F when cases are not the factor source.
    basis = dsl.h.bind(mechanics.factor, eigen=screen.eigen)(spec, graph)
    _, _, hz, modes = basis["walking"]
    band = screen.widened(graph, hz, modes, 2.)
    limits = dict(stress_mpa=250., strength_util=.90, deflection_ratio=1.,
                  wheel_kn=float(spec.bridge.wheel_kn), ritz_lambda_min=2.2, broadband_2pct=6.)
    samples = []
    for wind, live in product((.95, 1.05), repeat=2):
        changed_spec, changed = perturb(spec, data, wind, live, graph["settlement"])
        if changed["cases"] is graph["cases"]:
            raise ValueError("load perturbation did not rebuild the signed case matrix")
        stats, _, _ = mechanics.analyze(changed_spec, changed, basis=basis, band_response=lambda *_: band)
        values = dict(stress_mpa=float(stats["stress_mpa"]), strength_util=float(stats["peak_util"]),
                      deflection_ratio=float(max(stats["live_arm"], stats["live_bay"])),
                      wheel_kn=float(stats["wheel_kn"]), ritz_lambda=float(stats["lambda_cr"]),
                      **{k: float(stats[k]) for k in ("rail_kn", "seat_kn", "k_nom", "k_105", "k_park")})
        if not all(map(math.isfinite, values.values())):
            raise ValueError("non-finite load corner result")
        reactions = check_support_reactions(dict(values, states=stats["states"]), spec.bridge.span / 1000.)
        checks = {k: values[k] <= limits[k] for k in ("stress_mpa", "strength_util", "deflection_ratio", "wheel_kn")}
        checks.update(ritz_lambda=values["ritz_lambda"] >= limits["ritz_lambda_min"],
                      broadband=screen.strict_broadband_gate(band)["passed"], **reactions["checks"])
        samples.append(dict(wind_factor=wind, live_factor=live, states=stats["states"], **values,
                            passed=all(checks.values()), failed_checks=[k for k, ok in checks.items() if not ok]))
    survivors = sum(row["passed"] for row in samples)
    return dict(base, status="COMPLETED", sample_count=len(samples), survival_count=survivors,
                all_corners_passed=survivors == len(samples),
                failed_checks=sorted({key for row in samples for key in row["failed_checks"]}),
                survival_rate=survivors / len(samples), corners=samples,
                perturbation_sources=["wind_pressure", "live_load"], settlement_mm=float(graph["settlement"]),
                limits=dict(limits, **reactions["limits"]), states_evaluated=sum(s["states"] for s in samples),
                worst_stress_mpa=max(s["stress_mpa"] for s in samples),
                worst_deflection_ratio=max(s["deflection_ratio"] for s in samples),
                min_ritz_lambda=min(s["ritz_lambda"] for s in samples),
                min_seat_kn=min(s["seat_kn"] for s in samples), min_rail_kn=min(s["rail_kn"] for s in samples),
                worst_broadband_z_acc=float(band["Z"]["acc"]), worst_broadband_y_acc=float(band["Y"]["acc"]),
                oos_protocol="风压与活载各取 0.95、1.05 倍，保留正负风、沉降与配对空载工况。"
                             "屈曲采用 Ritz 初筛，固定结构的 2% 阻尼频响共用一次计算。"
                             "角点通过比例仅描述这四种组合，不能估计可靠度。")
