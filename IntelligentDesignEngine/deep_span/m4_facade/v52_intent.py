"""Map the M4 sliders to the authoritative V5.2 profile and present measured gains."""
from __future__ import annotations

import math

from ..v5_unified import objectives_intent
from .contracts import OBJECTIVE_AXES, UNIVERSAL_AXES, _to_plain
from .v52_scene import _one


def _weights(raw):
    if not isinstance(raw, dict) or set(raw) not in (set(OBJECTIVE_AXES), set(UNIVERSAL_AXES)):
        raise ValueError("supply the five facade objective axes")
    axes = OBJECTIVE_AXES if set(raw) == set(OBJECTIVE_AXES) else UNIVERSAL_AXES
    values = [raw[key] for key in axes]
    if not all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in values):
        raise ValueError("weights must be finite non-negative numbers")
    total = math.fsum(values)
    if not total:
        raise ValueError("weights must have a positive sum")
    return dict(zip(OBJECTIVE_AXES, (x / total for x in values)))


def performance(row):
    """Keep SI units and retain the controlling load cases in the evidence layer."""
    obj = row["objectives"]
    ratios = row["ratios"]
    cad = row["cad_summary"]
    # No survey boxes means the structural and truck envelopes still control clearance.
    residuals = [r["residual_mm"] for r in row["obstacle_bounds"].values()]
    margins = [row["structure_min_mm"] - 150, row["truck_min_mm"], *residuals]
    return dict(mass_kg=row["mass_kg"], cost_rmb=obj["cost_rmb"], fab_hours=obj["fab_hours"],
                shop_hours=row["fabrication_estimate"]["labor"]["shop_h"],
                maintenance_hours=row["fabrication_estimate"]["labor"]["service_h"],
                part_family_count=cad["unique_parts"] if cad else None,
                buckling_lambda=row["lambda_cr"], vibration_peak=max(row["acc_z"], row["acc_y"]),
                vibration_reserve=1 - max(ratios["FRF_Z"], ratios["FRF_Y"]),
                wind_reserve=1 - max(ratios["overturn"], ratios["overload"], ratios["park"]),
                safety_reserve=row["safety_reserve"],
                clearance_margin_mm=min(margins), obstacle_margin_mm=min(residuals, default=None),
                engineering_release=False)


class Intent:
    """A fixed baseline per request. M4 displays gain, the engine minimizes loss."""

    def __init__(self, *, intent=None, intent_preset=None, preset=None, weights=None, objective_weights=None):
        label = _one("intent", intent, intent_preset, preset)
        custom = _one("weights", weights, objective_weights)
        if custom is not None and label not in (None, "custom"):
            raise ValueError("choose either a preset or five custom weights")
        if custom is None and label is not None and label not in objectives_intent.INTENT_PRESETS:
            raise ValueError("unknown V5 intent preset")
        self.weights = _weights(custom) if custom is not None else None
        self.resolved = objectives_intent.resolve_intent(label, weights=self.weights)
        self.label = self.resolved.name
        self.baseline = None

    def record(self):
        return dict(contract=objectives_intent.INTENT_CONTRACT, preset=self.label, facade_weights=self.weights,
                    source="v5_unified.objectives_intent", resolved=_to_plain(self.resolved),
                    engineering_release=False)

