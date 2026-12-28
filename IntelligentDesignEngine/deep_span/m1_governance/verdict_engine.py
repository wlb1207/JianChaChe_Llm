"""Four-valued mandatory checks. Ratios use signed nodal fields before taking maxima."""

import itertools
from dataclasses import dataclass
from enum import StrEnum

from .identities import Record, digest, number, require

JT = "JT_T_1430_2022_NET_LIVE"
LEGACY = "LEGACY_TOTAL_SAG"


class VerdictState(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNVERIFIED = "UNVERIFIED"
    N_A = "N_A"


@dataclass(frozen=True, slots=True)
class Check(Record):
    name: str
    state: VerdictState
    mandatory: bool = True
    reason: str = ""

    def __post_init__(self):
        Record.__post_init__(self)
        require(type(self.mandatory) == bool and isinstance(self.state, VerdictState), "check state")
        if self.state == VerdictState.N_A:
            require(self.reason.strip(), "N/A needs justification")


def aggregate(checks):
    states = {c.state for c in checks if c.mandatory}
    return next(
        (s for s in (VerdictState.FAIL, VerdictState.UNVERIFIED, VerdictState.PASS) if s in states),
        VerdictState.N_A,
    )


def rated_capacity(req, rated_test_kn=None):
    target = req.rated_capacity_kn
    op = req.operating_load_kn
    if target is not None and (target < 15 or (op is not None and op > target)):
        return Check("rated_capacity", VerdictState.FAIL, reason="declared capacity below required load")
    if target is None or rated_test_kn is None or number(rated_test_kn) < target:
        return Check("rated_capacity", VerdictState.UNVERIFIED, reason="no matching rated load case")
    return Check("rated_capacity", VerdictState.PASS)


@dataclass(frozen=True, slots=True)
class SolvedBundle(Record):
    physics_sha256: str
    computation_sha256: str
    # Mapping case -> signed Y displacements in node order. LC1 is the dead datum.
    displacements_mm: dict
    eligible_live_cases: tuple[str, ...]
    rated_case: str | None = None


def dual_norm(req, phys, comp, bundle):
    require(
        bundle.physics_sha256 == phys.physics_sha256
        and bundle.computation_sha256 == comp.computation_sha256,
        "foreign response bundle",
    )
    y = bundle.displacements_mm
    require(
        y
        and set(y) <= set(comp.load_case_schema)
        and all(len(a) == len(phys.nodes) and all(number(v) == v for v in a) for a in y.values()),
        "nodal field",
    )
    x = [p[0] for p in phys.nodes]
    rails = sorted({s.station_mm for s in phys.supports})
    require(len(rails) >= 2, "rail span")
    regions = {
        "arm": [
            (rails[0] - min(x), [i for i, v in enumerate(x) if v < rails[0]]),
            (max(x) - rails[-1], [i for i, v in enumerate(x) if v > rails[-1]]),
        ],
        "bay": [
            (b - a, [i for i, v in enumerate(x) if a <= v <= b]) for a, b in itertools.pairwise(rails)
        ],
    }
    grades = {
        m.material_grade
        for m in phys.members
        if "chord" in m.group or "web" in m.group or "diagonal" in m.group
    }
    require(
        grades and grades <= {"6061-T6", "Q355B", "Q460C", "steel", "aluminum"}, "unknown truss material"
    )
    live = (250, 500) if grades <= {"6061-T6", "aluminum"} else (400, 800)
    require(
        all(k not in ("LC1", "LC5", "LC5+", "LC5-") for k in bundle.eligible_live_cases),
        "dead or parking wind is not a payload test",
    )
    cases = bundle.eligible_live_cases
    require(
        set(cases) <= set(comp.load_case_schema) and len(set(cases)) == len(cases), "live case schema"
    )
    required_live = {
        k
        for k, s in comp.load_case_schema.items()
        if k.startswith(("LC2", "LC3", "LC4", "LC6", "LC5_live")) or s.get("live") or "rated_test_kn" in s
    }
    rated = bundle.rated_case
    schema = comp.load_case_schema.get(rated, {})
    test = schema.get("rated_test_kn") if rated in cases and rated in y else None
    capacity = rated_capacity(req, test)
    results = {}
    for contract, divisors in ((JT, live), (LEGACY, (250, 400))):
        checks = [capacity]
        rows = {}
        for (name, zones), divisor in zip(regions.items(), divisors, strict=True):
            candidates = []
            # Legacy includes dead and parking combinations. LC5_live is an
            # isolated incremental field, never a total sag combination.
            selected = (
                cases if contract == JT else tuple(k for k in comp.load_case_schema if k != "LC5_live")
            )
            missing = not selected or (contract == JT and not required_live.issubset(cases))
            for k in selected:
                subtract_dead = contract == JT and k != "LC5_live"
                if k not in y or (subtract_dead and "LC1" not in y):
                    missing = True
                    continue
                for length, ids in zones:
                    if not ids or length <= 0:
                        missing = True
                        continue
                    disp, i = max((abs(y[k][i] - (y["LC1"][i] if subtract_dead else 0)), i) for i in ids)
                    candidates.append((disp * divisor / length, k, i + 1, disp, length))
            ratio, k, node, disp, length = max(candidates, default=(None, None, None, None, None))
            state = (
                VerdictState.FAIL
                if ratio is not None and ratio > 1
                else VerdictState.UNVERIFIED
                if missing
                else VerdictState.PASS
            )
            checks.append(Check(name, state))
            rows[name] = {
                "ratio": ratio,
                "divisor": divisor,
                "state": state,
                "case": k,
                "node": node,
                "displacement_mm": disp,
                "length_mm": length,
            }
        results[contract] = dict(**rows, rated_capacity=capacity.state, overall=aggregate(checks))
    deltas = {}
    for name in regions:
        a, b = (results[key][name]["ratio"] for key in (JT, LEGACY))
        deltas[name] = None if a is None or b is None else a - b
    flips = [k for k in regions if results[JT][k]["state"] != results[LEGACY][k]["state"]]
    if results[JT]["overall"] != results[LEGACY]["overall"]:
        flips.append("overall")
    return {
        "contracts": results,
        "jt_minus_legacy": deltas,
        "flips": flips,
        "bundle_sha256": digest(bundle),
        "physics_sha256": bundle.physics_sha256,
        "computation_sha256": bundle.computation_sha256,
        "requirement_sha256": req.requirement_sha256,
        "engineering_release": False,
    }
