"""Strict, lossless interfaces between the stock mechanics and causal schemas."""
from __future__ import annotations

from dataclasses import dataclass, fields
from math import isfinite
from typing import Mapping

from ..l4_causal import (BridgeRegimeFingerprint, FailureDiagnosisVector,
                         enforce_non_release, sha256_canonical)
from ..l4_physics import dfm_logistics as dfm
from ..l4_physics.generative_grammar import GenerativeGraphGrammar, L4_CONTINUOUS_DEPTH_ACTIONS
from ..m1_physics import graph_dsl as dsl
from ..m2_core.active_mf_agent import T3_ACTIONS


def _get(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, Mapping) else getattr(obj, name, default)


def to_bridge_fingerprint(spec, envelope=None) -> BridgeRegimeFingerprint:
    """The denominator is the girder height. Wind is relative to the 300 Pa study scale."""
    b = spec.bridge
    for obj in (spec, envelope):
        enforce_non_release(_get(obj, "engineering_release", False))
    regime = _get(envelope, "material_regime") or _get(spec, "material_regime")
    if not regime:
        registry = spec.registry()
        families = {registry[grade].family for _, grade in spec.zones}
        regime = ("custom_hybrid" if getattr(spec, "materials", ()) else
                  "hybrid" if len(families) > 1 else next(iter(families)))
    kind = _get(envelope, "section_kind") or _get(spec, "section_kind")
    if not kind:
        from ..m3_blind.protocol import FAMILIES
        kind = FAMILIES.get(spec.name, {}).get("kind", "polyline" if b.obstacles else "box")
    return BridgeRegimeFingerprint(
        bridge_id=spec.name, span_to_depth_ratio=b.span / b.height,
        rail_count=len(spec.rails.positions), asymmetry_ratio=b.offset / b.bottom,
        barrier_height_ratio=max(b.barriers) / b.height, slope_pct=b.slope,
        material_regime=regime, section_kind=kind,
        wind_exposure_ratio=b.work_pa / 300.0,
    )


# A splice has no independent elastic element in the stock six-channel model.
# Never assign it fictitious energy. Explicit joint observations remain admissible.
SIX_ZONES = ("root_chord", "mid_outer_chord", "web_diagonals", "portal_legs",
             "portal_stays", "deck_walkway")
SUBSYSTEMS = SIX_ZONES + ("splice_joints",)
_ZONE_MAP = {
    **{k: k for k in SUBSYSTEMS},
    "root_truss": "root_chord", "mid_truss": "mid_outer_chord",
    "outer_truss": "mid_outer_chord", "mid_chord": "mid_outer_chord",
    "outer_chord": "mid_outer_chord", "web": "web_diagonals", "sway": "web_diagonals",
    "portal": "portal_legs", "portal_leg": "portal_legs", "compact_header": "portal_legs",
    "tower": "portal_legs", "end_tower": "portal_legs", "rail_equalizer": "portal_legs",
    "portal_stay": "portal_stays", "splice_joint": "splice_joints",
    "root": "root_chord", "mid": "mid_outer_chord", "outer": "mid_outer_chord",
    "deck": "deck_walkway", "splice": "splice_joints", "end_plates": "splice_joints", "web_bracing": "web_diagonals",
    "other": "deck_walkway",  # residual walkways and landing fittings in the M1 inventory
}


def normalize_mse(mse_6zone):
    """Group the complete controlling-mode ledger, never its truncated top-three list."""
    if isinstance(mse_6zone, Mapping):
        values = mse_6zone.get("strain_energy_pct", mse_6zone)
    else:
        values = dict(zip(SIX_ZONES, mse_6zone, strict=True))
    result = dict.fromkeys(SUBSYSTEMS, 0.0)
    for key, pct in values.items():
        v = float(pct)
        if key not in _ZONE_MAP or not 0 <= v <= 100.0000001:
            raise ValueError(f"Invalid modal energy channel {key!r} or percentage")
        result[_ZONE_MAP[key]] += v / 100
    total = sum(result.values())
    if total <= 0 or total > 1.0001:
        raise ValueError("MSE must have positive energy and cannot exceed 100%")
    return {k: v / total for k, v in result.items()}


@dataclass(frozen=True)
class TaggedDiagnosis(FailureDiagnosisVector):
    """Add the stock triage flag without modifying the frozen upstream type."""
    failure_regime: str = "parametric"

    def __post_init__(self):
        super().__post_init__()
        if self.failure_regime not in ("parametric", "topological_switch_required"):
            raise ValueError("Unknown failure regime")

    def to_dict(self):
        return {**super().to_dict(), "failure_regime": self.failure_regime}


def to_failure_diagnosis(eval_row, mse_6zone, consistent_lambda_cr) -> FailureDiagnosisVector:
    enforce_non_release(eval_row.get("engineering_release", False))
    metrics = eval_row.get("metrics", eval_row)
    peaks = metrics.get("frf", metrics.get("wide", {}))
    ratios = eval_row.get("ratios", {})
    fixed = eval_row.get("l2", {})
    guard = fixed.get("clash_guard", eval_row.get("clash_guard", {}))

    def acc(axis):
        key = axis.lower()
        raw = eval_row.get("broadband_frf_" + key, eval_row.get("acc_" + key,
                           metrics.get("strict_broadband", {}).get(axis)))
        return float(peaks[axis]["acc"] if raw is None else raw)

    z, y = acc("Z"), acc("Y")
    primary = peaks.get("Z" if z >= y else "Y", {})
    freq = primary.get("drive", primary.get("hz", eval_row.get("governing_freq_hz")))
    if freq is None:
        freq = eval_row.get("f1_walk_hz", eval_row.get("freq_hz"))
    if freq is None or not isfinite(float(consistent_lambda_cr)):
        raise ValueError("Missing governing frequency or non-finite consistent buckling factor")
    stress = max(float(ratios.get("stress", eval_row.get("stress_ratio", 0))),
                 float(metrics.get("stress_mpa", eval_row.get("stress_mpa", 0))) / 250,
                 float(ratios.get("strength", 0)))
    deflection = max(float(eval_row.get("deflection_ratio", eval_row.get("live_deflection_ratio", 0))),
                     *(float(eval_row.get(f"live_{k}_ratio", metrics.get("live_" + k, ratios.get(k, 0))))
                       for k in ("arm", "bay")))
    buckling = 2.2 / max(float(consistent_lambda_cr), 1e-6)
    clash = eval_row.get("clash_pair", "none")
    if not guard.get("zero_clash", eval_row.get("zero_clash", True)):
        first = (guard.get("clashes") or [{}])[0]
        clash = f"{first.get('first_kind', 'internal')}/{first.get('second_kind', 'clash')}"
    elif not fixed.get("flags", {}).get("loaded_clearance", eval_row.get("loaded_clearance", True)):
        clash = "loaded_clearance"
    severity = {"broadband_z": z / 6.0, "broadband_y": y / 6.0, "buckling": buckling,
                "stress": stress, "deflection": deflection}
    severity.update({k: float(ratios[k]) for k in
                     ("rail", "seat", "wheel", "overturn", "overload", "park") if k in ratios})
    mode = max(severity, key=severity.get) if max(severity.values()) > 1 else "feasible"
    if clash != "none":
        mode = "clash"
    elif mode == "feasible" and eval_row.get("failures"):
        mode = eval_row["failures"][0]
    switch = (max(z, y) > 6.0 and eval_row.get("framing_mode") == "uniform"
              and eval_row.get("portal_stays") == "none")
    return TaggedDiagnosis(
        dominant_failure_mode=mode, governing_freq_hz=freq, clash_pair=clash,
        broadband_z_ratio=z / 6.0, broadband_y_ratio=y / 6.0, buckling_ratio=buckling,
        stress_ratio=stress, deflection_ratio=deflection, uq_fragility=eval_row.get("uq_fragility", 0),
        mse_subsystem_weights=normalize_mse(mse_6zone),
        failure_regime=eval_row.get("failure_regime", "topological_switch_required"
                                    if switch else "parametric"),
    )


@dataclass(frozen=True)
class _NetworkGraph(dsl.Level3Graph, dsl.Composition):
    """Preserve typed bridge, interface, Level-3 fields, and real free-member ports."""


def _token(key):
    for prefix in ("root_depth_delta", "tower_clash_clearance", "web_topology", "portal_stays",
                   "stay_section", "sway_zones", "bottom_zones"):
        if key.startswith(prefix + "_"):
            return prefix + ":" + key[len(prefix) + 1:]
    return key.replace("_", ":", 1)


class SubgraphActionGrammar:
    """Round-trip the exact menu, including zone names and multi-part sizes.

    Subgraph operators lower to real graph edits. A supplied free-member network is
    validated by the stock DSL. Transport rebalancing consumes measured moments,
    so it is executed separately after analysis and cannot masquerade as a new FEA.
    """
    primitives = ("subgraph:haunch_delta", "subgraph:fish_belly", "subgraph:zonal_web_swap",
                  "subgraph:spatial_stay_toggle", "subgraph:zonal_material_upgrade",
                  "subgraph:dfm_splice_rebalance")
    _menu = {key: _token(key) for key in (*T3_ACTIONS, *L4_CONTINUOUS_DEPTH_ACTIONS)}
    _reverse = {v: k for k, v in _menu.items()}

    @classmethod
    def canonical(cls, key):
        if key in cls.primitives or key in cls._reverse:
            return key
        if key not in cls._menu:
            raise ValueError(f"Unknown or unlocked operator {key!r}")
        return cls._menu[key]

    @classmethod
    def decode(cls, token):
        token = cls.canonical(token)
        return cls._reverse.get(token, token)

    @classmethod
    def encode_recipe(cls, spec, recipe):
        """Promote exact primitive matches only, retaining every underlying edit."""
        remaining = list(recipe)
        ops = []
        for primitive in cls.primitives[:-1]:
            expanded = cls.lower(spec, (primitive,))
            if all(key in remaining for key in expanded):
                ops.append(primitive)
                for key in expanded:
                    remaining.remove(key)
        ops.extend(map(cls.canonical, remaining))
        if sorted(cls.lower(spec, ops)) != sorted(recipe):
            raise ValueError("Operator round trip changed the graph edits")
        return tuple(ops)

    @classmethod
    def to_dict(cls):
        return dict(menu=cls._menu.copy(), subgraph=list(cls.primitives), loci=T3_ACTIONS,
                    depths=L4_CONTINUOUS_DEPTH_ACTIONS, engineering_release=False)

    @classmethod
    def content_sha256(cls):
        return sha256_canonical(cls.to_dict())

    @classmethod
    def lower(cls, spec, tokens):
        keys = []
        for op in map(cls.decode, tokens):
            if op == cls.primitives[0]:
                keys += ["framing_haunched_root", "root_depth_delta_350"
                         if spec.root_depth_delta_mm != 350 else "root_depth_delta_180"]
            elif op == cls.primitives[1]:
                keys += ["framing_fish_belly", "root_depth_delta_300"]
            elif op == cls.primitives[2]:
                keys.append("web_topology_k_x_w" if spec.web_topology != ("k_brace", "x_brace", "warren")
                            else "web_topology_w_x_k")
            elif op == cls.primitives[3]:
                keys.append("portal_stays_none" if spec.portal_stays == "spatial_xz"
                            else "portal_stays_spatial_xz")
            elif op == cls.primitives[4]:
                keys.append("grade_Q460C")
            elif op == cls.primitives[5]:
                raise ValueError("A splice rebalance requires measured moments, use rebalance_splices")
            else:
                keys.append(op)
        return tuple(keys)

    @classmethod
    def compile(cls, spec, tokens, network=None):
        tokens = (tokens,) if isinstance(tokens, str) else tokens
        candidate = GenerativeGraphGrammar(spec).generate(cls.lower(spec, tokens))
        if network is not None:
            if not isinstance(network, dsl.Subgraph) or not network.edges:
                raise ValueError("Expected a nonempty Subgraph")
            values = {f.name: getattr(candidate, f.name) for f in fields(dsl.Level3Graph)}
            candidate = _NetworkGraph(**values, network=network)
            dsl.grammar(candidate)
        return candidate

    @classmethod
    def rebalance_splices(cls, token, graph, x_mm, moment_nmm):
        if cls.canonical(token) != cls.primitives[-1]:
            raise ValueError("Expected a transport rebalance operator")
        return dfm.choose_splice_stations(graph, x_mm, moment_nmm)
