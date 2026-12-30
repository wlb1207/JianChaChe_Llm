"""As-welded steel structural hot spots. All stresses are in MPa.

Reference curves follow Hobbacher, IIW Recommendations, 2nd ed. (2016),
doi:10.1007/978-3-319-23757-2. The variable-amplitude extension is continuous
at 10^7 cycles. No low-range cutoff, compressive-mean credit or parent UTS
scaling is applied. There is no automatic classification or life certification.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass

from .schema import canonical_json

N_REF = 2_000_000
N_KNEE = 10_000_000
T_REF_MM = 25.0
BASIS = (
    "IIW (Hobbacher 2016) structural hot-spot normal stress, as-welded steel. "
    "High residual tension assumed. Full range, m=3/5, no cutoff. "
    "FAT 90 load-carrying fillet or FAT 100 subject to detail classification. "
    "GB 50017-2017 ch.16 and GB/T 3811-2008 require separate detail and duty checks. "
    "No conversion of nominal GB categories into IIW hot-spot classes."
)


def _finite(x, name):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise ValueError(f"{name} must be a finite number")
    return float(x)


@dataclass(frozen=True)
class WeldCycle:
    """One counted range at one fixed toe, surface and stress direction.

    'peak' is the loaded state. It can be more compressive than the tare.
    """

    name: str
    cycles: int
    peak_mpa: float
    tare_mpa: float

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("empty spectrum case name")
        if type(self.cycles) is not int or self.cycles <= 0:
            raise ValueError("cycles must be a positive integer")
        _finite(self.peak_mpa, "peak_mpa")
        _finite(self.tare_mpa, "tare_mpa")
        _finite(self.stress_range_mpa, "stress range")

    @property
    def stress_range_mpa(self):
        return abs(self.peak_mpa - self.tare_mpa)


@dataclass(frozen=True)
class WeldFATCurve:
    """Detail-dependent exponent is explicit. No thin-plate enhancement."""

    thickness_mm: float
    fat_class_mpa: float = 90.0
    thickness_exponent: float = 0.30

    def __post_init__(self):
        if _finite(self.fat_class_mpa, "FAT") not in (90.0, 100.0):
            raise ValueError("select steel hot-spot FAT 90 or FAT 100")
        if _finite(self.thickness_mm, "thickness") <= 0:
            raise ValueError("thickness must be positive")
        if not 0 < _finite(self.thickness_exponent, "thickness exponent") <= 1:
            raise ValueError("invalid thickness exponent")

    @property
    def thickness_factor(self):
        return (T_REF_MM / max(T_REF_MM, self.thickness_mm)) ** self.thickness_exponent

    @property
    def corrected_fat_mpa(self):
        return self.fat_class_mpa * self.thickness_factor

    @property
    def knee_range_mpa(self):
        return self.corrected_fat_mpa * (N_REF / N_KNEE) ** (1 / 3)

    def cycles_to_failure(self, stress_range_mpa):
        """Null represents infinite nominal cycles for a zero range, including in JSON."""
        stress = _finite(stress_range_mpa, "stress_range_mpa")
        if stress < 0:
            raise ValueError("negative range")
        if stress == 0:
            return None
        try:
            if stress >= self.knee_range_mpa:
                life = N_REF * (self.corrected_fat_mpa / stress)**3
            else:
                life = N_KNEE * (self.knee_range_mpa / stress)**5
        except OverflowError as exc:
            raise ValueError("range outside numerical domain") from exc
        if _finite(life, "cycles to failure") <= 0:
            raise ValueError("range outside numerical domain")
        return life

    def equivalent_range(self, damage, cycles):
        """Invert the same two-slope curve for the requested number of cycles."""
        if _finite(damage, "damage") < 0 or type(cycles) is not int or cycles < 1:
            raise ValueError("invalid damage or reference cycles")
        if damage == 0:
            return 0.0
        if damage * N_KNEE >= cycles:
            return self.corrected_fat_mpa * (damage * N_REF / cycles)**(1 / 3)
        return self.knee_range_mpa * (damage * N_KNEE / cycles)**(1 / 5)


@dataclass(frozen=True)
class MinerTerm:
    cycle: WeldCycle
    stress_range_mpa: float
    slope: int
    cycles_to_failure: float | None
    damage: float


@dataclass(frozen=True)
class WeldFatigueAssessment:
    curve: WeldFATCurve
    corrected_fat_mpa: float
    thickness_factor: float
    knee_range_mpa: float
    spectrum: tuple[MinerTerm, ...]
    spectrum_assumption: str
    total_cycles: int
    damage: float
    equivalent_range_mpa: float
    equivalent_range_at_2m_mpa: float
    basis: str = BASIS
    reference_cycles: int = N_REF
    knee_cycles: int = N_KNEE
    reference_thickness_mm: float = T_REF_MM
    mean_stress_credit: bool = False
    reference_screening_only: bool = True
    engineering_release: bool = False

    def __post_init__(self):
        if self.engineering_release is not False or self.reference_screening_only is not True:
            raise ValueError("welded fatigue is reference screening only")
        if self.mean_stress_credit is not False or not self.spectrum_assumption.strip():
            raise ValueError("full range and declared spectrum required")
        for key in ("damage", "equivalent_range_mpa", "equivalent_range_at_2m_mpa"):
            if _finite(getattr(self, key), key) < 0:
                raise ValueError(key)

    def to_dict(self):
        return asdict(self)

    def to_json(self):
        return canonical_json(self)


def evaluate_weld_fatigue(
    spectrum: Iterable[WeldCycle | Mapping],
    *,
    thickness_mm: float,
    fat_class_mpa: float = 90.0,
    thickness_exponent: float = .30,
    spectrum_assumption: str = "Caller-supplied counted cycles at a single hot spot.",
    reference_screening_only: bool = True,
    material_family: str = "steel",
) -> WeldFatigueAssessment:
    """Palmgren-Miner D=sum(n_i/N_i), with no reduction for compression."""
    if reference_screening_only is not True or material_family != "steel":
        raise ValueError("steel welded joints, reference screening only")
    if not isinstance(spectrum_assumption, str) or not spectrum_assumption.strip():
        raise ValueError("declare the spectrum assumption")
    curve = WeldFATCurve(thickness_mm, fat_class_mpa, thickness_exponent)
    terms, names = [], set()
    for item in spectrum:
        cycle = WeldCycle(**item) if isinstance(item, Mapping) else item
        if not isinstance(cycle, WeldCycle) or cycle.name in names:
            raise ValueError("expected uniquely named WeldCycle entries")
        names.add(cycle.name)
        ds = cycle.stress_range_mpa
        life = curve.cycles_to_failure(ds)
        terms.append(MinerTerm(cycle, ds, 3 if ds >= curve.knee_range_mpa else 5,
                               life, 0.0 if life is None else cycle.cycles / life))
    if not terms:
        raise ValueError("empty cycle spectrum")
    total = sum(t.cycle.cycles for t in terms)
    damage = math.fsum(t.damage for t in terms)
    return WeldFatigueAssessment(
        curve, curve.corrected_fat_mpa, curve.thickness_factor, curve.knee_range_mpa,
        tuple(terms), spectrum_assumption, total, damage,
        curve.equivalent_range(damage, total), curve.equivalent_range(damage, N_REF),
    )


def assess_path_spectrum(
    pairs_by_case: Mapping[str, Mapping[str, tuple[float, float]]],
    cycle_counts: Mapping[str, int],
    thickness_by_path: Mapping[str, float],
    **options,
) -> tuple[str, dict[str, WeldFatigueAssessment]]:
    """Accumulate at each point first. Never mix unrelated extrema or sum moving maxima."""
    if not pairs_by_case or set(pairs_by_case) != set(cycle_counts):
        raise ValueError("one matched peak/tare field required per counted case")
    if not thickness_by_path or any(set(row) != set(thickness_by_path) for row in pairs_by_case.values()):
        raise ValueError("every case needs the same physical paths")
    damage_by_path = {}
    for path, t in thickness_by_path.items():
        spectrum = [WeldCycle(name, cycles, *pairs_by_case[name][path])
                    for name, cycles in cycle_counts.items()]
        damage_by_path[path] = evaluate_weld_fatigue(spectrum, thickness_mm=t, **options)
    return max(damage_by_path, key=lambda path: damage_by_path[path].damage), damage_by_path
