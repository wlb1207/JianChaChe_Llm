"""M4 Level-3 innovative joint SHELL181 submodel compiler & Goodman fatigue screening engine.

Hard invariants:
- ``engineering_release`` is permanently ``False`` across all schemas and reports.
- Unit system is strictly locked to ``mm-N-MPa-tonne-s``.
- Default and validated ANSYS run/tmp paths live off ``C:`` drive
  (``E:\\ANSYS_APDL_Workspace\\runs`` and ``E:\\ANSYS_APDL_Workspace\\tmp``).
- Never launches ANSYS 18.0, SolidWorks, or OCCT/CadQuery at import or compile time.
"""

from __future__ import annotations

from .goodman_fatigue import (
    REFERENCE_SCREENING_MATERIALS,
    evaluate_goodman_safety,
    extrapolate_iiw_hotspot,
    parse_results_summary,
    parse_results_summary_and_assess,
    screen_singularity,
)
from .schema import (
    DEFAULT_ANSYS_RUNS_DIR,
    DEFAULT_ANSYS_TMP_DIR,
    DEFAULT_ANSYS_WORKSPACE,
    JOINT_KIND_DFM_BOLTED_SPLICE,
    JOINT_KIND_HAUNCHED_FISHBELLY,
    JOINT_KIND_SPATIAL_XZ_STAY,
    PROVENANCE_SCREENING_NOTICE,
    REFERENCE_SCREENING_WARNING_LABEL,
    SCHEMA_VERSION,
    UNITS_MM_N_MPA_TONNE_S,
    VALID_JOINT_KINDS,
    ApdlLintReport,
    BoundaryDisplacementTransfer,
    CustomSNMaterial,
    CutBoundaryNodeDOF,
    GoodmanFatigueAssessment,
    HotspotExtrapolationResult,
    MaterialElasticProps,
    ReactionEquilibriumCheck,
    SingularityScreeningResult,
    SubmodelAssessmentReport,
    SubmodelJointSpec,
    canonical_bytes,
    canonical_json,
    canonical_sha256,
    require_non_c_drive_path,
)
from .shell181_compiler import (
    compile_shell181_apdl,
    default_boundary_transfer,
    extract_innovative_joints,
    lint_apdl_script,
)

__all__ = [
    "DEFAULT_ANSYS_RUNS_DIR",
    "DEFAULT_ANSYS_TMP_DIR",
    "DEFAULT_ANSYS_WORKSPACE",
    "JOINT_KIND_DFM_BOLTED_SPLICE",
    "JOINT_KIND_HAUNCHED_FISHBELLY",
    "JOINT_KIND_SPATIAL_XZ_STAY",
    "PROVENANCE_SCREENING_NOTICE",
    "REFERENCE_SCREENING_MATERIALS",
    "REFERENCE_SCREENING_WARNING_LABEL",
    "SCHEMA_VERSION",
    "UNITS_MM_N_MPA_TONNE_S",
    "VALID_JOINT_KINDS",
    "ApdlLintReport",
    "BoundaryDisplacementTransfer",
    "CustomSNMaterial",
    "CutBoundaryNodeDOF",
    "GoodmanFatigueAssessment",
    "HotspotExtrapolationResult",
    "MaterialElasticProps",
    "ReactionEquilibriumCheck",
    "SingularityScreeningResult",
    "SubmodelAssessmentReport",
    "SubmodelJointSpec",
    "canonical_bytes",
    "canonical_json",
    "canonical_sha256",
    "compile_shell181_apdl",
    "default_boundary_transfer",
    "evaluate_goodman_safety",
    "extract_innovative_joints",
    "extrapolate_iiw_hotspot",
    "lint_apdl_script",
    "parse_results_summary",
    "parse_results_summary_and_assess",
    "require_non_c_drive_path",
    "screen_singularity",
]
