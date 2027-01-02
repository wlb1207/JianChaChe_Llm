"""Public API for V5-UNIFIED-CONTRACT-1. Optional tracks load on demand."""

from importlib import import_module
from importlib.util import find_spec

from .grammar import (
    ALL_27_WEB_TOPOLOGIES, PRIMITIVE_CATALOG, SURVEY_CATALOG, CompiledEditResult, GraphEditOp,
    GraphEditProgram, compile_edit_program, parse_edit_program, program_canonical_id,
    space_cardinality, verify_sw_compiler_ready,
)
from .obstacle_reconfig import (
    ObstacleBox3D, evaluate_3d_obstacles, synthesize_obstacle_avoidance_ops,
)

_EXPORTS = {
    **dict.fromkeys(("INTENT_CONTRACT", "INTENT_AXES", "INTENT_PRESETS", "IntentProfile", "resolve_intent",
                     "from_facade_weights", "to_facade_weights", "evaluate_five_axis", "intent_utility",
                     "pareto_dominates", "objective_vector"), "objectives_intent"),
    "BridgeCase": "cohort15",
    "PhysicsCache": "cohort15",
    "qualification": "cohort15",
    "CardDeck": "online_causal",
    "OnlineCausalEvolutionEngine": "online_causal",
    "PhysicsInformedGP": "dual_loop",
    "UncertaintyDualLoopController": "dual_loop",
    "NegotiationScenario": "negotiation",
    "NegotiationTradeoffCard": "negotiation",
    "evaluate_multi_objective": "negotiation",
    "negotiate_scenario": "negotiation",
}

__all__ = (
    "ALL_27_WEB_TOPOLOGIES", "PRIMITIVE_CATALOG", "CompiledEditResult", "GraphEditOp",
    "GraphEditProgram", "compile_edit_program", "parse_edit_program", "program_canonical_id",
    "space_cardinality", "verify_sw_compiler_ready", "ObstacleBox3D",
    "evaluate_3d_obstacles", "synthesize_obstacle_avoidance_ops", "SURVEY_CATALOG", *_EXPORTS,
)


def __getattr__(name: str):
    """Resolve other tracks only if their submodule is installed and requested."""
    if name in _EXPORTS:
        return getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    if name.isidentifier() and not name.startswith("_"):
        module = f"{__name__}.{name}"
        if find_spec(module) is not None:
            return import_module(module)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
