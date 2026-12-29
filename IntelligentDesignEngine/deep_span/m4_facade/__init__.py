"""M4 Unified Chief Facade desktop/CLI orchestration & contract package.

Provides a pure-Python, desktop-ready JSON contract and offline facade layer
bridging frozen ``m1_physics``, ``m1_governance``, ``m2_vision``,
``m3_nlp_nego`` (``t1_alignment``), and ``m4_cad_sw`` modules for downstream
``LlmWpfPrototype`` (C# WPF) integration, with lazy L4 physics imports for universal design and no live
ANSYS/OCCT/SolidWorks/LLM processes.

Hard invariants:
- ``engineering_release`` is permanently ``False`` across all DTOs and receipts.
- Importing this package NEVER imports ``m2_core``, ``m3_blind``,
  ``win32com.client``, or ``pythoncom``.
- CAD paths strictly enforce non-``C:`` storage (``E:\\SolidWorks_CAD_Workspace``).
"""

from __future__ import annotations

from .contracts import (
    ENGINEERING_RELEASE,
    FACADE_SCHEMA,
    OBJECTIVE_AXES,
    SUPPORTED_FRAMING_MODES,
    SUPPORTED_PORTAL_STAYS,
    SUPPORTED_WEB_TOPOLOGIES,
    VALID_EVOLUTION_BADGES,
    VALID_NEGOTIATION_STATUSES,
    CadSupportDomainVerdict,
    EvolutionEventItem,
    EvolutionPanelState,
    FacadeDesignRequest,
    FacadeDesignResponse,
    UniversalDesignRequest,
    UNIVERSAL_AXES,
    check_support_reactions,
    canonical_bytes,
    canonical_json,
    canonical_sha256,
    compute_response_sha256,
    verify_response_seal,
)
from .facade import UnifiedChiefFacade
from .search import IterativeDesignSearchEngine
from .unified_facade import (
    DEFAULT_SW_WORKSPACE_ROOT,
    DEFAULT_T1_EVIDENCE_PATH,
    DEFAULT_VISION_EVIDENCE_PATH,
    load_evolution_events_from_json,
    normalize_web_topology_token,
)

# The event protocol seals unified_facade.py byte for byte. Re-export the extended
# entry point from the historical module as well, without changing that source
# or the inherited build_evolution_panel implementation.
from . import unified_facade
unified_facade.UnifiedChiefFacade = UnifiedChiefFacade

__all__ = [
    "DEFAULT_SW_WORKSPACE_ROOT",
    "DEFAULT_T1_EVIDENCE_PATH",
    "DEFAULT_VISION_EVIDENCE_PATH",
    "ENGINEERING_RELEASE",
    "FACADE_SCHEMA",
    "OBJECTIVE_AXES",
    "SUPPORTED_FRAMING_MODES",
    "SUPPORTED_PORTAL_STAYS",
    "SUPPORTED_WEB_TOPOLOGIES",
    "VALID_EVOLUTION_BADGES",
    "VALID_NEGOTIATION_STATUSES",
    "CadSupportDomainVerdict",
    "EvolutionEventItem",
    "EvolutionPanelState",
    "FacadeDesignRequest",
    "FacadeDesignResponse",
    "UniversalDesignRequest",
    "UNIVERSAL_AXES",
    "check_support_reactions",
    "UnifiedChiefFacade",
    "IterativeDesignSearchEngine",
    "canonical_bytes",
    "canonical_json",
    "canonical_sha256",
    "compute_response_sha256",
    "load_evolution_events_from_json",
    "normalize_web_topology_token",
    "verify_response_seal",
]
