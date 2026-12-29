"""Prospective study, separate from the immutable six-attempt historical study."""
from .policy import REGIMES, classify_failure, failure_regimes, recovery_moves

BUDGETS = (6, 12, 24, 48)
ARMS = ("Strong_Rule", "NSGA_II", "Causal_Rule", "LLM_Chief_Engineer")
ENGINEERING_RELEASE = False

__all__ = ["ARMS", "BUDGETS", "ENGINEERING_RELEASE", "REGIMES", "classify_failure",
           "failure_regimes", "recovery_moves", "preregister_sweep", "verify_sweep",
           "run_budget_sweep", "analyze_sweep"]


def __getattr__(name):
    # Sharing the diagnostic vocabulary must not import a benchmark or solver.
    if name in ("preregister_sweep", "verify_sweep", "run_budget_sweep", "analyze_sweep"):
        from . import study
        return getattr(study, name)
    raise AttributeError(name)
