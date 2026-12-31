"""In-process M1/M2/T3 analysis and an independent reaction ledger for every candidate."""
from __future__ import annotations

import math

import numpy as np

from scipy.sparse.linalg import eigsh

from ..l4_physics import consistent_buckling, generative_grammar
from ..l4_physics.dfm_logistics import audit_dfm
from ..m1_physics import graph_dsl as dsl
from ..m2_core import mechanics, objectives_v2
from ..m3_blind import screen, t3_physics
from ..m4_cad_sw import PreflightError
from .compilation import compile_scheme, geometry_sha, manifest_for
from .obstacles import zone_clearances
from .contracts import _to_plain, canonical_sha256, check_support_reactions


def _replayable_eigsh(matrix, *args, **options):
    # ARPACK otherwise samples a fresh vector from OS entropy. Use a local,
    # asymmetric start, keeping the full eigenvalue, tolerance and every DOF.
    if options.get("v0") is None:
        options["v0"] = np.random.Generator(np.random.PCG64(0x4D34)).standard_normal(matrix.shape[0])
    return eigsh(matrix, *args, **options)


def _with_solver(function, **options):
    # Follow the graph DSL's private dependency binding convention. The source
    # functions and module dictionaries must stay untouched, including in tests.
    bound = dsl.h.bind(function, **options)
    bound.__kwdefaults__ = dict(function.__kwdefaults__ or {})
    return bound


_stability_gate = _with_solver(generative_grammar._stability_gate, eigsh=_replayable_eigsh)
_solve_buckling = _with_solver(consistent_buckling.solve_generalized_buckling, eigsh=_replayable_eigsh)
consistent_lambda_cr = _with_solver(consistent_buckling.consistent_lambda_cr,
                                    solve_generalized_buckling=_solve_buckling)


def _overturning_group(entry):
    if entry["k_ot"] is not None:
        if entry["kind"] == "LC5":
            return "k_park"
        if entry["live_kn"]:
            return "k_105" if entry["proof"] else "k_nom"
    return None


def _support_residuals(g, history, basis, imposed):
    """Recover K u - F at each restrained DOF using the matching boundary factor."""
    support = basis["supp"]
    rows = basis["K"][support]
    cases = {name: i for i, name in enumerate(g["cases"])}
    residuals = np.empty_like(imposed)
    for boundary in ("walking", "braking"):
        ids = [i for i, (_, key) in enumerate(history) if g["info"][key]["boundary"] == boundary]
        if not ids:
            continue
        free, lu, _, _ = basis[boundary]
        forces = basis["F"][:, [cases[history[i][1]] for i in ids]]
        rhs = forces.copy()
        rhs[support] += g["spring"] * imposed[ids].T
        displacement = lu.solve(rhs[free])
        residuals[ids] = ((rows[:, free] @ displacement - forces[support]) / 1000).T
    return residuals


def _ledger(g, field, metrics, span_m, basis):
    """Recover all seat forces from signed spring deflections and compare with K*u - F."""
    history = mechanics.states(g)
    count = len(history)
    n = len(g["rails"])
    displacement = field[:, np.asarray(g["supports"]) - 1, 1]
    imposed = np.array([d for d, _ in history])[:, None] * np.repeat((-1.) ** np.arange(n), 2)
    seats = (imposed - displacement) * g["spring"] / 1000
    residuals = _support_residuals(g, history, basis, imposed)
    if not np.allclose(seats, residuals, atol=1e-5, rtol=0):
        raise ValueError("a signed seat reaction differs from K u - F")
    rails = seats.reshape(count, n, 2).sum(axis=2)
    if not (count == metrics["states"] and g["spring"] > 0 and np.isfinite(seats).all()
            and math.isclose(float(seats.min()), metrics["seat_kn"], abs_tol=1.e-5)
            and math.isclose(float(rails.min()), metrics["rail_kn"], abs_tol=1.e-5)):
        raise ValueError("rail/seat equilibrium mismatch")
    cases = []
    for i, (delta, key) in enumerate(history):
        entry = g["info"][key]
        k = float(entry["k_ot"]) if entry["k_ot"] is not None else None
        group = _overturning_group(entry)
        cases.append(dict(label=f"{delta}/{key}", settlement_mm=delta, boundary=entry["boundary"],
                          rail_kn=rails[i].tolist(), seat_kn=seats[i].tolist(), overturning_group=group,
                          max_residual_error_kn=float(np.max(np.abs(seats[i] - residuals[i]))),
                          overturning_factor=k))
    result = check_support_reactions(metrics, span_m)
    result.update(rail_count=n, cases=cases, spring_n_mm=g["spring"], equilibrium_checked=True,
                  max_residual_error_kn=max(r["max_residual_error_kn"] for r in cases))
    if not validate_ledger(result, span_m, n, g):
        result["passed"] = False
    return result


def validate_ledger(ledger, span_m, rail_count, graph=None):
    rows = ledger["cases"]
    if not (ledger["equilibrium_checked"] is True and len(rows) == ledger["states"] > 0
            and len({row["label"] for row in rows}) == len(rows)
            and {r["settlement_mm"] for r in rows} == {0, -0.4, 0.4}):
        return False
    if ledger.get("rail_count") != rail_count or ledger["spring_n_mm"] <= 0:
        return False
    if any(row["overturning_group"] not in (None, "k_nom", "k_105", "k_park") for row in rows):
        return False
    groups = [{"k_nom", "k_105", "k_park"} <= {
        r["overturning_group"] for r in rows if r["settlement_mm"] == s} for s in (-.4, 0., .4)]
    if not all(groups):
        return False
    if graph is not None:
        history = mechanics.states(graph)
        if len(history) != len(rows) or ledger["spring_n_mm"] != graph["spring"]:
            return False
        for (delta, key), entry in zip(history, rows):
            info = graph["info"][key]
            if (entry["label"] != f"{delta}/{key}" or entry["settlement_mm"] != delta
                    or entry["boundary"] != info["boundary"] or entry["overturning_factor"] != info["k_ot"]
                    or entry["overturning_group"] != _overturning_group(info)):
                return False
    errors = [r.get("max_residual_error_kn") for r in rows]
    if (not all(type(e) in (float, int) and 0 <= e <= 1.e-5 for e in errors)
            or ledger.get("max_residual_error_kn") != max(errors)):
        return False
    minima = {"states": len(rows)}
    for row in rows:
        seats, rails = row["seat_kn"], row["rail_kn"]
        if (len(seats) != 2 * rail_count or len(rails) != rail_count or
                not all(type(v) in (float, int) and math.isfinite(v) for v in (*seats, *rails))):
            return False
        for i, value in enumerate(rails):
            if not math.isclose(value, sum(seats[2*i:2*i+2]), abs_tol=1e-6):
                return False
    for channel in ("rail_kn", "seat_kn"):
        minima[channel] = min(min(row[channel]) for row in rows)
    for group in ("k_nom", "k_105", "k_park"):
        factors = [row["overturning_factor"] for row in rows if row["overturning_group"] == group]
        if not factors or not all(type(v) in (int, float) and math.isfinite(v) for v in factors):
            return False
        minima[group] = min(factors)
    checked = check_support_reactions(minima, span_m)
    return (checked["passed"] and ledger["limits"] == checked["limits"] and ledger["checks"] == checked["checks"]
            and set(ledger["values"]) == set(checked["values"])
            and all(math.isclose(minima[key], value, abs_tol=1e-5) for key, value in ledger["values"].items()))


def evaluate(facade, req, env, recipe, *, prepared=None, observation=None):
    """A single in-process evaluation, independent of the pre-screen prediction."""
    spec, data, verdict, origin = prepared or compile_scheme(facade, req, env, recipe)
    g = data[3]
    basis = mechanics.factor(spec, g)
    if basis["walking"][2][-1] <= 3.30:
        # Do not truncate in-band modes on an atypically flexible assembly.
        expanded = dsl.h.bind(mechanics.factor, eigen=screen.eigen)
        basis = expanded(spec, g)
    stability = dict(_stability_gate(g, basis), eigsh_start="PCG64(0x4D34) standard_normal")
    row, context = t3_physics.evaluate(spec, data, None, basis=basis, adjoint=False)
    m, l2 = row["metrics"], row["l2"]
    field = context["field"]
    ledger = _ledger(g, field, m, req.span_m, basis)
    failures = list(row["failures"])
    if not ledger["passed"]:
        failures.append("rail_seat_overturning")
    if m["peak_util"] > .9:
        failures.append("strength_util>0.90")
    if not m["strict_broadband"]["passed"]:
        failures.append("broadband_2pct")
    dfm, _ = audit_dfm(g, basis, field, spec)
    if not dfm.passed:
        failures.append("dfm_logistics")

    # Physics is mandatory even for SAFE_PASS. Signed geometric stiffness is
    # recomputed at every settlement / load state for a deliverable scheme.
    buckling = dict(method="not_run_prior_gate_failed", evaluated_states=0, engineering_release=False)
    summary = {}
    admit = (observation is not None and row["solver_converged"] and l2["clash_guard"]["zero_clash"]
             and all(l2["flags"].values()))
    if not failures or admit:
        # Failed designs can supply negative labels using the same signed
        # 24-state screen as the training bank. Winners always use every state.
        lam, critical, audit = consistent_lambda_cr(
            spec, data, basis=basis, analysis=(m, field, context["modal"]), modes=1,
            screen_top=24 if failures else None)
        buckling = dict(method=audit["method"], evaluated_states=len(audit["evaluated_state_indices"]),
                        eigsh_start=stability["eigsh_start"], screened=audit["screened"],
                        critical_case=critical.label, lambda_cr=lam, engineering_release=False)
        if lam < 2.2 or (not failures and (buckling["evaluated_states"] != m["states"] or audit["screened"])):
            failures.append("signed_buckling")
    if not failures:
        try:
            ir = manifest_for(facade, spec, data)
        except PreflightError as exc:
            # Preserve the calculated history on CAD refusal, never promote it to a handoff.
            failures.append("cad_preflight: " + str(exc))
        else:
            if ir.structural_graph_sha256 != row["structural_graph_sha256"] or ir.physics_sha256 != data[-1]:
                raise ValueError("IR and analysis identity mismatch")
            summary = dict(manifest_sha256=ir.manifest_sha256, cut_list_sha256=ir.cut_list_sha256,
                           assembly_file=ir.assembly_file, geometry_revision=data[1].get("geometry_revision"),
                           guard_revision=data[1]["guard_revision"],
                           unique_parts=len(ir.parts), instances=len(ir.instances), mass_kg=ir.expected_mass_kg,
                           toe_gusset_ids=data[1].get("toe_gussets", []),
                           requires_live_sw_readback=True, engineering_release=False)

    clearance = l2["clearance"]
    bounds = clearance.get("certified_lower_mm")
    minimum = min(bounds.values()) if bounds else clearance["minimum"]["mm"]
    cost = objectives_v2.f1_procurement_transport_rmb(spec, data[2], data[0])
    fabrication = objectives_v2.f2_fab_maint_hours(spec, data[2])
    metrics = dict(mass_kg=m["kg"], strength_util=m["peak_util"], max_stress_mpa=m["stress_mpa"],
                   rail_kn=m["rail_kn"], seat_kn=m["seat_kn"], wheel_load_kn=m["wheel_kn"],
                   k_nom=m["k_nom"], k_105=m["k_105"], k_park=m["k_park"], states=m["states"],
                   first_natural_freq_hz=m["hz"][0], deflection_ratio=max(m["live_arm"], m["live_bay"]),
                   ritz_lambda_cr=m["lambda_cr"], buckling_lambda=buckling.get("lambda_cr"),
                   min_clearance_mm=minimum, cost_cny=cost["rmb"], cost_fab_index=fabrication["hours"])
    for pct in (1, 2, 3):
        frf = m["frf"] if pct == 2 else screen.widened(g, m["hz"], context["modal"]["modes"], pct)
        for axis in "zy":
            metrics[f"broadband_{axis}_acc_{pct}pct"] = frf[axis.upper()]["acc"]
        metrics[f"broadband_acc_{pct}pct"] = max(frf[a]["acc"] for a in "ZY")
    hard = dict(l2["flags"], zero_clash=l2["clash_guard"]["zero_clash"],
                full_physics=row["verified"], reactions_and_overturning=ledger["passed"],
                dfm=dfm.passed, broadband=m["strict_broadband"]["passed"],
                signed_buckling=(buckling.get("lambda_cr", 0) >= 2.2 and not buckling.get("screened", True)
                                 and buckling["evaluated_states"] == m["states"]),
                stability=stability["passed"], resolved_band=m["hz"][-1] > 3.30,
                strength=m["peak_util"] <= .90,
                cad_preflight=bool(summary), solver_converged=row["solver_converged"])

    def rhs(section):
        return "RHS_" + "x".join(str(dim) for dim in section)

    zones = dict(web_topology=verdict["web_topology"], framing_mode=spec.framing_mode,
                 portal_stays=spec.portal_stays, interface_lock=True, tower_column=rhs(spec.leg),
                 lower_tie=rhs(spec.tie), stay_section=rhs(spec.stay_section),
                 web_bracing=rhs(spec.web), inner_chord=rhs(spec.mid), outer_chord=rhs(spec.outer),
                 root_truss=rhs(spec.root), mid_truss=rhs(spec.mid), outer_truss=rhs(spec.outer))
    from ..l4_benchmark.measurements import _energy
    peak = max((m["frf"][a] for a in "ZY"), key=lambda item: item["acc"])
    weights, _ = _energy(g, context, peak["mode"])
    metrics.update(governing_freq_hz=peak["drive"], governing_mode=peak["mode"])
    result = _to_plain(dict(
        **zone_clearances(data[0], data[1]["parts"]),
        walkway_to_soffit_mm=next(-p[1] for p in data[0]["paths"] if not p[4]),
        mse_subsystem_weights={k: value / 100 for k, value in weights.items()},
        design_id="L4-" + data[-1][:16], recipe=recipe, zones=zones, material_zones=dict(spec.zones),
        interface_lock=True, hard_gates=hard, hard_gates_passed=not failures and all(hard.values()),
        failures=failures, metrics=metrics, reaction_gate=ledger, dfm_audit=dfm.record(),
        buckling=buckling, stability=stability, broadband=m["strict_broadband"], clearance=clearance,
        cad_support_domain=verdict, cad_summary=summary,
        survey_origin_mm=origin, structural_graph_sha256=row["structural_graph_sha256"],
        geometry_sha256=geometry_sha(env, data), physics_sha256=data[-1], engineering_release=False))
    if admit and buckling["lambda_cr"] > 0:
        from .screening import modal_observation
        result["modal_observation"] = modal_observation(
            observation, result, consistent_buckling.extract_modal_state(
                spec, data, basis=basis, m=18, compute_consistent_kg=False,
                analysis=(m, field, context["modal"])))
    result["evidence_sha256"] = canonical_sha256(result)
    return result
