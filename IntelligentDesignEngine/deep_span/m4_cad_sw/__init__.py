"""M4 SolidWorks 2018 general-assembly compiler & readback audit package.

Pure offline IR compilation (``Level3Graph`` -> ``SwAssemblyManifest``) plus
late-bound SOLIDWORKS 2018 SP0 STA COM driver and deterministic in-memory
``MockSolidWorksBackend``.

Hard invariants:
- ``engineering_release`` is permanently ``False`` across all schemas/audits.
- All default and validated CAD/export/tmp paths live off ``C:`` drive
  (defaulting to ``E:\\SolidWorks_CAD_Workspace\\{models,exports,tmp}``).
- Native units are ``MMGS``. Mass comparisons use the SI API in kg.
- Importing this package NEVER instantiates COM or launches SOLIDWORKS.
"""

from __future__ import annotations

from .com_driver import (
    MockFaultConfig,
    MockSolidWorksBackend,
    SolidWorks2018ComBackend,
    SolidWorksBackend,
    build_and_audit_assembly,
)
from .schema import (
    DEFAULT_EXPORTS_DIR,
    DEFAULT_MODELS_DIR,
    DEFAULT_TMP_DIR,
    DEFAULT_WORKSPACE_ROOT,
    SW_VERSION_TARGET,
    UNITS_MMGS,
    VALID_MATE_TYPES,
    VALID_SECTION_PROFILES,
    SwAssemblyManifest,
    SwComponentInstance,
    SwMateSpec,
    SwPartSpec,
    SwReadbackAudit,
    canonical_bytes,
    canonical_json,
    canonical_sha256,
    is_raw_sw_dimension_name,
    require_non_c_drive_path,
)


def __getattr__(name: str):
    """Keep numpy, scipy and graph imports out of the isolated COM worker."""
    if name in {"export_manufacturing_pack", "verify_manufacturing_pack",
                "export_legacy_manufacturing_pack", "audit_3d_2d_bom_consistency"}:
        from . import mfg_pack
        return getattr(mfg_pack, name)
    if name in {"PreflightError", "build_sw_plan", "compile_level3_graph_to_sw_ir",
                "compile_sw_manifest", "serialize_manifest"}:
        from . import compiler
        return getattr(compiler, name)
    raise AttributeError(name)


__all__ = [
    "DEFAULT_EXPORTS_DIR",
    "DEFAULT_MODELS_DIR",
    "DEFAULT_TMP_DIR",
    "DEFAULT_WORKSPACE_ROOT",
    "SW_VERSION_TARGET",
    "UNITS_MMGS",
    "VALID_MATE_TYPES",
    "VALID_SECTION_PROFILES",
    "MockFaultConfig",
    "MockSolidWorksBackend",
    "PreflightError",
    "SolidWorks2018ComBackend",
    "SolidWorksBackend",
    "SwAssemblyManifest",
    "SwComponentInstance",
    "SwMateSpec",
    "SwPartSpec",
    "SwReadbackAudit",
    "build_and_audit_assembly",
    "build_sw_plan",
    "canonical_bytes",
    "canonical_json",
    "canonical_sha256",
    "compile_level3_graph_to_sw_ir",
    "compile_sw_manifest",
    "audit_3d_2d_bom_consistency",
    "export_manufacturing_pack",
    "export_legacy_manufacturing_pack",
    "verify_manufacturing_pack",
    "is_raw_sw_dimension_name",
    "require_non_c_drive_path",
    "serialize_manifest",
]
