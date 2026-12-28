"""Independent fixed-scale log residual kriging and a conservative screening policy."""

import json
import math
from dataclasses import dataclass

import numpy as np

from .data_audit import sealed
from .identities import Record, number, require

FILE = "IntelligentDesignEngine/deep_span/data/step2_memory/gp_9.json"
BANK_SHA = "7c6ab5290ac731b8baccc5f0c6a2eccfd88569d5f21af592ebe8b335188da6b3"
METRICS = ("stress_mpa", "tip_mm", "mid_mm", "f1_hz", "f2_hz", "wheel_n")
NOISE = 0.12**2
GROUP = {
    "MFG_34_0M_FLAGSHIP_NOMINAL": "34m",
    "MFG_34_0M_FLAGSHIP_MPP": "34m",
    "REPAIR_BEFORE": "35.4m",
    "REPAIR_AFTER": "35.4m",
}
ABSTAIN = "ABSTAIN_REQUIRE_HIGH_FIDELITY"
FALLBACK = "RAW_FAST_SOLVER_FALLBACK"
ESCALATE = "UNDER_COVERED_ESCALATE"


def kernel(x, z):
    r = np.sqrt(3 * np.sum((x[:, None, :] - z[None, :, :]) ** 2, axis=2))
    return (1 + r) * np.exp(-r)


def predict(x, y, z, raw):
    """Fit all channels on training rows only. Includes observation noise in test variance."""
    L = np.linalg.cholesky(kernel(x, x) + NOISE * np.eye(len(x)))
    a = np.linalg.solve(L, y)
    cross = np.linalg.solve(L, kernel(x, z))
    mu = cross.T @ a
    var = 1 + NOISE - np.sum(cross**2, axis=0)
    require(np.all(var > 0), "nonpositive predictive variance")
    sd = np.sqrt(var[:, None] * np.mean(a * a, axis=0))
    intervals = raw * np.exp(mu + np.array([-1.96, 0, 1.96])[:, None, None] * sd)
    return intervals, np.sqrt(var / (1 + NOISE))


def loo(x, raw, truth, labels, grouped):
    groups = [GROUP.get(k, k) if grouped else k for k in labels]
    bands = np.empty((3, *truth.shape))
    folds = []
    for key in dict.fromkeys(groups):
        test = np.array(groups) == key
        train = ~test
        bands[:, test], _ = predict(x[train], np.log(truth[train] / raw[train]), x[test], raw[test])
        folds.append(
            {
                "bridge": key,
                "held_out": [k for k, t in zip(labels, test) if t],
                "training_count": int(train.sum()),
            }
        )
    low, pred, high = bands
    rmse = lambda a: np.sqrt(np.mean((a - truth) ** 2, axis=0))
    raw_error, gp_error = rmse(raw), rmse(pred)
    channels = {}
    for j, name in enumerate(METRICS):
        hit = int(((low[:, j] <= truth[:, j]) & (truth[:, j] <= high[:, j])).sum())
        channels[name] = {
            "raw_rmse": float(raw_error[j]),
            "gp_rmse": float(gp_error[j]),
            "inflation": float(gp_error[j] / raw_error[j]),
            "covered": hit,
            "coverage": hit / len(x),
            "mean_width": float(np.mean(high[:, j] - low[:, j])),
            "max_abs_error": float(np.max(abs(pred[:, j] - truth[:, j]))),
            "raw_max_abs_error": float(np.max(abs(raw[:, j] - truth[:, j]))),
        }
    return {
        "folds": folds,
        "channels": channels,
        "labels": labels,
        "predicted": pred.tolist(),
        "lower": low.tolist(),
        "upper": high.tolist(),
    }


@dataclass(frozen=True, slots=True)
class Domain(Record):
    material_families: tuple[str, ...]
    rail_count: int
    topology_class: str
    asymmetric_flag: bool
    span_m: float


class SurrogateGatekeeper:
    # A policy allowlist narrower than calibration. A single four-rail anchor
    # does not validate equalizers. These are screening thresholds, not fitted quantiles.
    distance_limit = 1.0
    std_limit = 0.40
    critical_util = 0.88
    span_range = (16.41, 35.4)

    def __init__(self):
        bank = json.loads(sealed(FILE, BANK_SHA))
        anchors = bank["anchors"]
        self.labels = [r["label"] for r in anchors]
        self.x, self.raw, self.truth = [
            np.array([r[k] for r in anchors], float) for k in ("features", "python", "ansys")
        ]
        require(
            len({r["graph_sha256"] for r in anchors}) == len(set(self.labels)) == 9
            and self.x.shape == (9, 8)
            and self.truth.shape == self.raw.shape == (9, 6)
            and np.all(self.raw > 0)
            and np.all(self.truth > 0)
            and set(GROUP) <= set(self.labels),
            "bank",
        )
        self.y = np.log(self.truth / self.raw)
        alpha = np.linalg.solve(kernel(self.x, self.x) + NOISE * np.eye(9), self.y)
        require(np.allclose(alpha, bank["alpha"], atol=1e-12, rtol=1e-11), "posterior drift")
        self.point = loo(self.x, self.raw, self.truth, self.labels, False)
        self.grouped = loo(self.x, self.raw, self.truth, self.labels, True)
        require(len(self.grouped["folds"]) == 7, "group count")
        for metric, ref in zip(METRICS, [r for r in bank["curve"] if r["n"] == 9], strict=True):
            c = self.point["channels"][metric]
            require(
                metric == ref["metric"]
                and all(
                    math.isclose(c[a], ref[b], rel_tol=1e-10, abs_tol=1e-12)
                    for a, b in (
                        ("gp_rmse", "rmse"),
                        ("coverage", "coverage"),
                        ("raw_rmse", "raw"),
                        ("mean_width", "width"),
                    )
                ),
                "point LOO mismatch " + metric,
            )
        for c in self.grouped["channels"].values():
            c["policy"] = FALLBACK if c["gp_rmse"] >= c["raw_rmse"] else "GP_CORRECTED"
            c["below_nominal"] = c["coverage"] < 0.95
            c["review"] = ESCALATE if c["covered"] < 8 else "LIMITED_SAMPLE_REVIEW"
        from .identities import freeze

        self.grouped = freeze(self.grouped)
        self.point = freeze(self.point)
        for a in (self.x, self.raw, self.truth, self.y):
            a.setflags(write=False)

    def assess(self, features, domain, max_util, raw=None):
        x = np.asarray(features, float)
        require(x.shape == (8,) and np.isfinite(x).all() and np.all(abs(x) < 1e8), "features")
        require(number(max_util) >= 0 and number(domain.span_m) > 0, "candidate")
        reasons = []
        if set(domain.material_families) != {"steel"}:
            reasons.append("MATERIAL")
        if type(domain.rail_count) != int or domain.rail_count != 2:
            reasons.append("RAIL_COUNT")
        if domain.topology_class != "symmetric_truss":
            reasons.append("TOPOLOGY")
        if domain.asymmetric_flag is not False:
            reasons.append("ASYMMETRY")
        if not self.span_range[0] <= domain.span_m <= self.span_range[1]:
            reasons.append("SPAN")
        if x[3] * 2 != domain.rail_count or not math.isclose(x[0] * 25, domain.span_m, abs_tol=1e-6):
            reasons.append("SIGNATURE_CONFLICT")
        if min(x[[0, 1, 2, 3, 4, 6, 7]]) <= 0 or x[5] not in (0, 1):
            reasons.append("FEATURE_SCHEMA")
        # Nearest empirical support in standardized space. Kernel uses original fixed feature scales.
        support = self.x[self.x[:, 3] == 1]
        scales = self.x.std(axis=0)
        dist = float(np.linalg.norm((support - x) / scales, axis=1).min())
        if dist > self.distance_limit:
            reasons.append("SUPPORT_DISTANCE")
        baseline = np.ones(6) if raw is None else np.asarray(raw, float)
        require(baseline.shape == (6,) and np.isfinite(baseline).all() and np.all(baseline > 0), "raw")
        if raw is not None and not np.allclose(baseline[3:5], [x[6], 3 * x[7]], rtol=1e-6, atol=1e-9):
            reasons.append("RAW_FEATURE_CONFLICT")
        bands, std = predict(self.x, self.y, x[None, :], baseline)
        if std[0] > self.std_limit:
            reasons.append("GP_STD")
        if max_util >= self.critical_util:
            reasons.append("CRITICAL_MARGIN")
        result = {
            "action": ABSTAIN if reasons else "IN_DOMAIN_SCREEN_ONLY",
            "reasons": reasons,
            "distance": dist,
            "normalized_predictive_std": float(std[0]),
            "engineering_release": False,
        }
        if reasons or raw is None:
            return result
        channels = {}
        for j, name in enumerate(METRICS):
            rule = self.grouped["channels"][name]
            lo, mid, hi = map(float, bands[:, 0, j])
            if rule["policy"] == FALLBACK:
                mid = float(baseline[j])
                err = rule["raw_max_abs_error"]
                lo, hi = mid - err, mid + err
            elif rule["review"] == ESCALATE:
                err = rule["max_abs_error"]
                lo, hi = min(lo, mid - err, baseline[j]), max(hi, mid + err, baseline[j])
            channels[name] = {
                "value": mid,
                "policy": rule["policy"],
                "review": rule["review"],
                "review_bounds": [float(lo), float(hi)],
            }
        return dict(result, channels=channels)

    def benchmark(self):
        rows = []

        def add(name, kind, i=0, util=0.60, edits=None, **changes):
            x = self.x[i].copy()
            for j, value in (edits or {}).items():
                x[j] = value
            d = Domain(
                **dict(
                    {
                        "material_families": ("steel",),
                        "rail_count": 2,
                        "topology_class": "symmetric_truss",
                        "asymmetric_flag": False,
                        "span_m": float(x[0] * 25),
                    },
                    **changes,
                )
            )
            r = self.assess(x, d, util)
            rows.append(
                dict(name=name, kind=kind, domain=d.to_dict(), features=x.tolist(), max_util=util, **r)
            )

        add("mother", "in")
        add("near margin", "in", 2, 0.879999)
        add("interior mass perturbation", "in", 1, edits={4: 0.86})
        add("threshold", "critical", util=0.88)
        add("overload", "critical", util=1.01)
        add("steel-Al", "ood", material_families=("steel", "aluminum"))
        add("four-rail equalizer", "ood", 8, rail_count=4, topology_class="equalizer")
        add("asymmetric", "ood", asymmetric_flag=True)
        add("novel topology", "ood", topology_class="stayed")
        add("long span", "ood", edits={0: 2.1})
        add("short span", "ood", edits={0: 0.60})
        add("mass extrapolation", "ood", edits={4: 3.5})
        add("feature conflict", "ood", span_m=22.0)
        add("three rails", "ood", 4, rail_count=3)

        def rate(kinds, blocked):
            cases = [r for r in rows if r["kind"] in kinds]
            return sum((r["action"] == ABSTAIN) == blocked for r in cases) / len(cases)

        return {
            "rows": rows,
            "in_domain_accept": rate(["in"], False),
            "ood_abstain_recall": rate(["ood"], True),
            "false_pass_rate": rate(["ood", "critical"], False),
            "denominator": "OOD and critical challenges, not measured physical failures",
            "thresholds": {
                "distance": self.distance_limit,
                "std": self.std_limit,
                "util": self.critical_util,
                "span_m": self.span_range,
            },
        }
