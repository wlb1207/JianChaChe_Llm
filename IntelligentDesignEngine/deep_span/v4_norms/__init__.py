"""V4 offline normative registry, retrieval, arbitration and design screening."""

from .audit import audit_design_against_contract
from .contract import (
    ENGINEERING_RELEASE, SCHEMA, NormativeDesignContract, adjudicate_normative_contract,
    normalize_corrosion_env, verify_contract, verify_contract_sha256,
)
from .rag import OfflineRAG, search_rules
from .registry import NormativeRegistry, load_baseline, load_registry

__all__ = (
    "SCHEMA", "ENGINEERING_RELEASE", "NormativeRegistry", "NormativeDesignContract",
    "load_baseline", "load_registry", "OfflineRAG", "search_rules",
    "adjudicate_normative_contract", "verify_contract_sha256", "verify_contract",
    "audit_design_against_contract", "normalize_corrosion_env",
)
