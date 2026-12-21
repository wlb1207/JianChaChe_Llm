"""Deterministic, dependency-free statistical primitives for Wave 4A.

The functions in this module return floating point representations of exact
finite sums.  No random state, simulation engine, network client, or external
statistics package is used.
"""
from __future__ import annotations

from fractions import Fraction
from math import comb, exp, log, sqrt
from typing import Any

Z95 = 1.959963984540054


def _count(value: Any, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def wilson_ci(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Return the two-sided 95% Wilson score interval for a binomial rate."""
    k, n = _count(k, "k"), _count(n, "n")
    if k > n:
        raise ValueError("k cannot exceed n")
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    z2 = z * z
    den = 1.0 + z2 / n
    centre = (p + z2 / (2.0 * n)) / den
    half = z * sqrt((p * (1.0 - p) / n) + z2 / (4.0 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def _hypergeom_probability(a: int, row1: int, col1: int, total: int) -> Fraction:
    return Fraction(comb(row1, a) * comb(total - row1, col1 - a), comb(total, col1))


def fisher_exact_two_sided(a: int, b: int, c: int, d: int) -> float:
    """Return the exact two-sided Fisher p-value for a 2x2 table.

    The two-sided definition is the probability mass of every table with the
    same margins whose probability is no greater than the observed table.
    """
    a, b, c, d = (_count(x, name) for x, name in zip((a, b, c, d), "abcd"))
    total = a + b + c + d
    if total == 0:
        return 1.0
    row1, col1 = a + b, a + c
    lo, hi = max(0, row1 + col1 - total), min(row1, col1)
    observed = _hypergeom_probability(a, row1, col1, total)
    value = sum((_hypergeom_probability(x, row1, col1, total)
                 for x in range(lo, hi + 1)
                 if _hypergeom_probability(x, row1, col1, total) <= observed), Fraction(0, 1))
    return min(1.0, float(value))


def mcnemar_exact_two_sided(b: int, c: int) -> float:
    """Return the exact two-sided McNemar p-value using the binomial tail."""
    b, c = _count(b, "b"), _count(c, "c")
    total = b + c
    if total == 0:
        return 1.0
    lower = sum(Fraction(comb(total, i), 2 ** total) for i in range(min(b, c) + 1))
    return min(1.0, float(2 * lower))


def rate_record(successes: int, total: int) -> dict[str, Any]:
    successes, total = _count(successes, "successes"), _count(total, "total")
    if successes > total:
        raise ValueError("successes cannot exceed total")
    lo, hi = wilson_ci(successes, total)
    return {"k": successes, "N": total, "rate": successes / total if total else 0.0,
            "wilson95": {"low": lo, "high": hi}}


def paired_record(agree: int, total: int, b: int, c: int) -> dict[str, Any]:
    record = rate_record(agree, total)
    record.update({"discordant_baseline_only": b, "discordant_controller_only": c,
                   "mcnemar_p_two_sided": mcnemar_exact_two_sided(b, c)})
    return record


def finite(value: float) -> bool:
    return value == value and value not in (float("inf"), float("-inf"))


__all__ = ["Z95", "wilson_ci", "fisher_exact_two_sided", "mcnemar_exact_two_sided",
           "rate_record", "paired_record"]
