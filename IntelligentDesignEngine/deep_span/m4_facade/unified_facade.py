"""Offline unified facade orchestrating T1-R2 negotiation, CAD handoff, and Active Learning panels.

Concurrency & safety guardrails:
- NEVER imports ``m2_core`` or ``m3_blind`` runtime modules (interacts strictly via
  decoupled JSON payloads / lists for ``evolution_events``).
- NEVER imports ``win32com.client`` or launches ANSYS 18.0, OCCT/CadQuery,
  SolidWorks 2018, or live LLM APIs.
- Lazily imports frozen ``m1_physics``, ``m1_governance``, and ``m4_cad_sw`` modules
  inside execution methods so importing ``m4_facade`` stays lightweight and isolated.
- Enforces ``engineering_release=False`` and non-``C:`` CAD storage everywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any

from ..m3_nlp_nego import t1_alignment as t1
from .contracts import (
    ENGINEERING_RELEASE,
    FACADE_SCHEMA,
    SUPPORTED_FRAMING_MODES,
    SUPPORTED_PORTAL_STAYS,
    SUPPORTED_WEB_TOPOLOGIES,
    VALID_EVOLUTION_BADGES,
    CadSupportDomainVerdict,
    EvolutionEventItem,
    EvolutionPanelState,
    FacadeDesignRequest,
    FacadeDesignResponse,
    canonical_sha256,
    compute_response_sha256,
)


_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_T1_EVIDENCE_PATH = _REPO_ROOT / "docs" / "deep_span_m1_physics_evidence.json"
DEFAULT_VISION_EVIDENCE_PATH = _REPO_ROOT / "docs" / "deep_span_m2_vision_evidence.json"
DEFAULT_SW_WORKSPACE_ROOT = r"E:\SolidWorks_CAD_Workspace"

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_ZONE_NAMES = ("root", "mid", "outer")

_WEB_TOPOLOGY_ALIAS: dict[str, str] = {
    "standard": "pratt",
    "pratt": "pratt",
    "warren": "warren",
    "x_brace": "x_brace",
    "x-brace": "x_brace",
    "xbrace": "x_brace",
    "k_brace": "k_brace",
    "k-brace": "k_brace",
    "kbrace": "k_brace",
}

_FRAMING_ALIAS: dict[str, str] = {
    "uniform": "uniform",
    "legacy": "uniform",
    "haunched_root": "haunched_root",
    "haunched-root": "haunched_root",
    "fish_belly": "fish_belly",
    "fish-belly": "fish_belly",
    "fishbelly": "fish_belly",
}

_STAYS_ALIAS: dict[str, str] = {
    "none": "none",
    "transverse_x": "transverse_x",
    "longitudinal_z": "longitudinal_z",
    "spatial_xz": "spatial_xz",
}

_SUBMODEL_PROVENANCE_NOTICE = (
    "Reference screening parameters only — NOT certified material S-N test data; "
    "weld-toe hotspot & Goodman safety factor, NOT certified fatigue life"
)

_STATUS_MAP: dict[str, str] = {
    t1.STATUS_READY: "READY",
    t1.STATUS_NEEDS_USER_DECISION: "NEEDS_USER_DECISION",
    t1.STATUS_PENDING_AUTH: "PENDING_HUMAN_AUTHORIZATION",
}


def normalize_web_topology_token(token: str) -> str | None:
    """Map UI/WPF/Level-3 web topology names to canonical ``m4_cad_sw`` token, or None if unsupported."""
    cleaned = str(token).strip().lower()
    return _WEB_TOPOLOGY_ALIAS.get(cleaned)


def _normalize_framing_token(token: str) -> str | None:
    cleaned = str(token).strip().lower()
    return _FRAMING_ALIAS.get(cleaned)


def _normalize_stays_token(token: str) -> str | None:
    cleaned = str(token).strip().lower()
    return _STAYS_ALIAS.get(cleaned)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def load_evolution_events_from_json(path: str | Path) -> list[dict[str, Any]]:
    """Read-only JSON adapter loading ``evolution_events`` without importing ``m2_core``/``m3_blind``."""
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(f"Evolution events JSON file not found: {src}")
    raw = json.loads(src.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, Mapping)]
    if isinstance(raw, Mapping) and isinstance(raw.get("evolution_events"), list):
        return [dict(item) for item in raw["evolution_events"] if isinstance(item, Mapping)]
    raise ValueError(f"Expected JSON list or object with 'evolution_events' list in {src}")


def _extract_spec_topology_tags_from_job(job: Mapping[str, Any]) -> dict[str, Any]:
    spec = job.get("spec", {})
    web_raw = spec.get("web_topology") or ()
    if isinstance(web_raw, Mapping):
        web_map = {z: str(web_raw.get(z, "pratt")) for z in _ZONE_NAMES}
    elif isinstance(web_raw, str):
        web_map = {z: web_raw for z in _ZONE_NAMES}
    elif isinstance(web_raw, (list, tuple)) and len(web_raw) == 3:
        web_map = dict(zip(_ZONE_NAMES, (str(x) for x in web_raw)))
    else:
        web_map = {z: "pratt" for z in _ZONE_NAMES}

    zones_raw = spec.get("zones") or ()
    material_zones = dict(zones_raw) if not isinstance(zones_raw, Mapping) else dict(zones_raw)
    return {
        "framing_mode": str(spec.get("framing_mode") or "uniform"),
        "web_topology": web_map,
        "portal_stays": str(spec.get("portal_stays") or "none"),
        "material_zones": material_zones,
        "interface_lock": bool(spec.get("interface_lock", True)),
        "clash_clear_tower": bool(spec.get("clash_clear_tower", False)),
    }


def _candidate_matches_families(
    vehicle_name: str,
    topology_tags: Mapping[str, Any],
    targets: Sequence[str],
) -> bool:
    if not targets:
        return True
    tokens: set[str] = {vehicle_name.lower()}
    framing = str(topology_tags.get("framing_mode", "")).lower()
    stays = str(topology_tags.get("portal_stays", "")).lower()
    tokens.add(framing)
    tokens.add(stays)
    if framing:
        tokens.add(framing.replace("_", ""))
    web_map = topology_tags.get("web_topology") or {}
    if isinstance(web_map, Mapping):
        for v in web_map.values():
            norm = normalize_web_topology_token(str(v))
            tokens.add(str(v).lower())
            if norm:
                tokens.add(norm)
                if norm == "pratt":
                    tokens.add("standard")
    for raw_target in targets:
        t = str(raw_target).strip().lower()
        if not t:
            continue
        norm_web = normalize_web_topology_token(t)
        norm_framing = _normalize_framing_token(t)
        norm_stays = _normalize_stays_token(t)
        candidates = {t, t.replace("-", "_")}
        if norm_web:
            candidates.add(norm_web)
        if norm_framing:
            candidates.add(norm_framing)
        if norm_stays:
            candidates.add(norm_stays)
        if any(c in tokens or c in vehicle_name.lower() for c in candidates):
            return True
    return False


class UnifiedChiefFacade:
    """Pure offline desktop/CLI orchestration facade for DeepSpan M4.

    Unifies:
    - T1-R2 multi-objective preference parsing & hard-gate negotiation (``m3_nlp_nego.t1_alignment``)
    - Real ``m4_cad_sw`` compiler capability verdict & ``Level3Graph -> SwAssemblyManifest`` handoff
    - Decoupled, honest Active Learning ``EvolutionPanelState`` ingestion (JSON-only adapter)
    - Read-only ``m1_governance`` policy & ``m2_vision`` summary integration
    - Clean decoupled ``m4_submodel`` readiness hook
    """

    def __init__(
        self,
        *,
        t1_evidence_path: str | Path | None = None,
        vision_evidence_path: str | Path | None = None,
        sw_workspace_root: str | Path = DEFAULT_SW_WORKSPACE_ROOT,
        t1_gate: t1.T1PhysicsGateSpec = t1.DEFAULT_T1_GATE,
        include_vision_summary: bool = True,
        include_governance_policy: bool = True,
    ) -> None:
        self.t1_evidence_path = Path(t1_evidence_path) if t1_evidence_path is not None else DEFAULT_T1_EVIDENCE_PATH
        self.vision_evidence_path = (
            Path(vision_evidence_path) if vision_evidence_path is not None else DEFAULT_VISION_EVIDENCE_PATH
        )
        # Validate non-C storage early via m4_cad_sw.schema (pure stdlib module).
        from ..m4_cad_sw.schema import require_non_c_drive_path

        self.sw_workspace_root = str(require_non_c_drive_path(sw_workspace_root, label="sw_workspace_root"))
        self.t1_gate = t1_gate
        self.include_vision_summary = bool(include_vision_summary)
        self.include_governance_policy = bool(include_governance_policy)
        self._cached_t1_evidence: dict[str, Any] | None = None
        self._cached_governance_policy: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # Internal lazy helpers (strictly isolated from m2_core / m3_blind)
    # ------------------------------------------------------------------

    def _load_default_t1_evidence(self) -> dict[str, Any]:
        if self._cached_t1_evidence is None:
            self._cached_t1_evidence = t1.load_t1_evidence(self.t1_evidence_path)
        return self._cached_t1_evidence

    def _resolve_level3_fleet_by_name(self) -> dict[str, Any]:
        from ..m1_physics.graph_dsl import level3_fleet

        return {spec.name: spec for spec in level3_fleet()}

    def _get_governance_policy_summary(self) -> dict[str, Any] | None:
        if not self.include_governance_policy:
            return None
        if self._cached_governance_policy is None:
            from ..m1_governance.surrogate_gate import SurrogateGatekeeper

            gk = SurrogateGatekeeper()
            self._cached_governance_policy = {
                "anchor_count": len(gk.labels),
                "grouped_fold_count": len(gk.grouped["folds"]),
                "span_range_m": list(gk.span_range),
                "distance_limit": float(gk.distance_limit),
                "std_limit": float(gk.std_limit),
                "critical_util": float(gk.critical_util),
                "policy_note": "Allowlist screening policy only; out-of-domain or critical candidates abstain.",
                "engineering_release": False,
            }
        return dict(self._cached_governance_policy)

    # ------------------------------------------------------------------
    # 1. Preference Parsing & T1-R2 Hard-Gate Negotiation
    # ------------------------------------------------------------------

    def parse_and_negotiate(
        self,
        request: FacadeDesignRequest | Mapping[str, Any],
        *,
        candidate_evidence: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Parse user multi-objective preferences and negotiate T1-R2 passing candidates.

        Never silently auto-approves conflicting requirements or hard-gate overrides;
        returns ``NEEDS_USER_DECISION`` or ``PENDING_HUMAN_AUTHORIZATION`` instead.
        """
        req = request if isinstance(request, FacadeDesignRequest) else FacadeDesignRequest.from_dict(request)
        turns = req.effective_turns()

        pref = t1.parse_objective_preferences(turns, explicit_weights=req.objective_weights)

        # Build structured requirement contract via m3_nlp_nego.t1_alignment (zero live LLM).
        raw_contract: dict[str, Any] = {
            "span_mm": req.span_mm,
            "payload_kn": req.rated_kn,
            "gauge_locked": True if req.gauge_mm is not None else None,
            "gauge_mm": req.gauge_mm,
            "gauge_range_mm": None,
            "gauge_quote": None,
            "barrier": (
                "CONFIRMED_ABSENT"
                if req.barriers_mm == (0.0, 0.0)
                else ("PRESENT" if req.barriers_mm is not None and max(req.barriers_mm) > 0.0 else "UNSPECIFIED")
            ),
            "material": None,
            "wheel_kn": None,
            "route": "DESIGN",
            "missing": [],
        }
        requirement_contract = t1.compile_t1_requirement_contract(
            raw_contract,
            turns,
            explicit_weights=req.objective_weights,
        )

        # Audit candidate evidence (raw T1-R2 evidence or pre-audited fleet).
        job_topology_map: dict[str, dict[str, Any]] = {}
        if candidate_evidence is None:
            raw_evidence = self._load_default_t1_evidence()
            fleet_audit = t1.audit_t1_fleet(raw_evidence, gate=self.t1_gate)
            for name, job in raw_evidence["jobs"].items():
                job_topology_map[name] = _extract_spec_topology_tags_from_job(job)
        elif "jobs" in candidate_evidence:
            raw_ev = dict(candidate_evidence)
            fleet_audit = t1.audit_t1_fleet(raw_ev, gate=self.t1_gate)
            for name, job in raw_ev["jobs"].items():
                job_topology_map[name] = _extract_spec_topology_tags_from_job(job)
        elif "evaluations" in candidate_evidence:
            if candidate_evidence.get("engineering_release") is not False:
                raise ValueError("Pre-audited candidate_evidence must have engineering_release=False")
            fleet_audit = dict(candidate_evidence)
        else:
            raise ValueError("candidate_evidence must contain 'jobs' (T1-R2 schema) or 'evaluations'")

        # Optional topology family filtering (applied strictly after hard gates).
        effective_fleet = fleet_audit
        family_filter_unmatched = False
        if req.target_topology_families:
            filtered_evals = [
                row
                for row in fleet_audit["evaluations"]
                if not row["all_hard_gates_pass"]
                or _candidate_matches_families(
                    row["vehicle"],
                    job_topology_map.get(row["vehicle"], {}),
                    req.target_topology_families,
                )
            ]
            if any(row["all_hard_gates_pass"] for row in filtered_evals):
                effective_fleet = dict(fleet_audit, evaluations=filtered_evals)
            else:
                family_filter_unmatched = True

        nego = t1.negotiate_t1_candidates(
            effective_fleet,
            pref,
            contract_caps=req.contract_caps,
        )

        # If caller asked for a topology family with zero matching T1-R2 passing vehicles,
        # escalate honestly to NEEDS_USER_DECISION instead of silently returning another family.
        if family_filter_unmatched and nego["status"] == t1.STATUS_READY:
            nego = {
                "status": t1.STATUS_NEEDS_USER_DECISION,
                "auto_approved": False,
                "hard_gates_preserved": True,
                "recommended": None,
                "conflict_reason": "target_topology_family_has_no_matching_t1_candidate",
                "conflict_flags": list(pref.conflict_flags) + ["target_topology_family_unmatched"],
                "clarification_questions": list(pref.clarification_questions)
                + [
                    f"目标拓扑族 {list(req.target_topology_families)} 在当前 T1-R2 通过方案中无直接匹配，"
                    "请确认是否调整目标拓扑族或从现有通过 T1-R2 硬门槛的 Level-3 方案中择优。"
                ],
                "preference": pref.to_dict(),
                "feasible_count": nego["feasible_count"],
                "rejected_hard_gate_count": nego["rejected_hard_gate_count"],
                "rejected_hard_gate": nego["rejected_hard_gate"],
                "options": [
                    {
                        "candidate": item["vehicle"],
                        "weighted_score": item["weighted_score"],
                        "hard_gates_passed": True,
                        "metrics": item["metrics"],
                        "approver": t1.AUTHORITY_ROLE,
                        "tradeoff": "满足 T1-R2 全部硬约束，但与请求的目标拓扑族筛选条件不完全一致。",
                    }
                    for item in nego.get("ranking", [])
                ],
                "engineering_release": False,
            }

        mapped_status = _STATUS_MAP[nego["status"]]
        raw_items = nego.get("ranking") if mapped_status == "READY" else nego.get("options", [])
        ranked_candidates: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_items, start=1):
            vehicle_name = str(item.get("vehicle") or item.get("candidate"))
            ranked_candidates.append(
                {
                    "rank": idx,
                    "vehicle": vehicle_name,
                    "weighted_score": float(item["weighted_score"]),
                    "axis_scores": dict(item.get("axis_scores", {})),
                    "metrics": dict(item.get("metrics", {})),
                    "hard_gates_passed": bool(item.get("hard_gates_passed", True)),
                    "topology_tags": dict(job_topology_map.get(vehicle_name, {})),
                    "cap_violations": dict(item.get("cap_violations", {})),
                    "tradeoff": item.get("tradeoff"),
                    "approver": item.get("approver"),
                    "engineering_release": False,
                }
            )

        return {
            "negotiation_status": mapped_status,
            "raw_status": nego["status"],
            "auto_approved": False,
            "hard_gates_preserved": bool(nego.get("hard_gates_preserved", True)),
            "recommended": nego.get("recommended") if mapped_status == "READY" else None,
            "objective_preferences": pref.to_dict(),
            "t1_gate_spec": self.t1_gate.to_dict(),
            "requirement_contract": requirement_contract,
            "ranked_candidates": ranked_candidates,
            "rejected_hard_gate": list(nego.get("rejected_hard_gate", [])),
            "feasible_count": int(nego.get("feasible_count", 0)),
            "rejected_hard_gate_count": int(nego.get("rejected_hard_gate_count", 0)),
            "conflict_reason": nego.get("conflict_reason"),
            "conflict_flags": list(nego.get("conflict_flags", pref.conflict_flags)),
            "clarification_questions": list(nego.get("clarification_questions", pref.clarification_questions)),
            "fleet_summary": {
                "schema": fleet_audit.get("schema", "T1-R2"),
                "evidence_sha256": fleet_audit.get("evidence_sha256"),
                "total_vehicles": fleet_audit.get("total_vehicles", len(fleet_audit.get("evaluations", []))),
                "level3_pass": fleet_audit.get("level3_pass"),
                "level3_total": fleet_audit.get("level3_total"),
                "baseline_pass": fleet_audit.get("baseline_pass"),
                "baseline_total": fleet_audit.get("baseline_total"),
                "broadband_violating_baseline_count": fleet_audit.get("broadband_violating_baseline_count"),
                "f06_proof": fleet_audit.get("f06_proof"),
                "engineering_release": False,
            },
            "engineering_release": False,
        }

    # ------------------------------------------------------------------
    # 2. CAD Support Domain Verdict & Level3Graph -> SolidWorks Handoff
    # ------------------------------------------------------------------

    def assess_cad_support_domain(
        self,
        spec_or_descriptor: Any,
        *,
        mock_readback_passed: bool | None = None,
        live_sw_readback_passed: bool = False,
    ) -> CadSupportDomainVerdict:
        """Evaluate real ``m4_cad_sw`` compiler support, replacing legacy WPF ``IsConcept`` block."""
        from ..ansys_compiler import seal
        from ..elevation_v1.materials_and_joints import REG as MATERIAL_REG
        from ..m1_physics.graph_dsl import Level3Graph, StructuralGraph, grammar, stock_record
        from ..m1_physics.reconstruct import validate_level3

        unsupported: list[str] = []
        structural_graph_sha256: str | None = None
        framing_mode = "uniform"
        web_topology: dict[str, str] = {z: "pratt" for z in _ZONE_NAMES}
        portal_stays = "none"
        material_zones: dict[str, str] = {}
        interface_lock = True
        custom_angle_mode = False

        if isinstance(spec_or_descriptor, StructuralGraph):
            spec = spec_or_descriptor
            structural_graph_sha256 = seal(stock_record(spec))
            material_zones = dict(spec.zones)
            registry = spec.registry()
            interface_lock = bool(getattr(spec, "interface_lock", True))

            if isinstance(spec, Level3Graph):
                raw_framing = str(spec.framing_mode)
                norm_framing = _normalize_framing_token(raw_framing)
                if norm_framing is None:
                    unsupported.append(f"framing_mode:{raw_framing}")
                    framing_mode = raw_framing
                else:
                    framing_mode = norm_framing

                raw_stays = str(spec.portal_stays)
                norm_stays = _normalize_stays_token(raw_stays)
                if norm_stays is None:
                    unsupported.append(f"portal_stays:{raw_stays}")
                    portal_stays = raw_stays
                else:
                    portal_stays = norm_stays

                wt = spec.web_topology
                if isinstance(wt, Mapping):
                    raw_wt = {z: str(wt.get(z, "pratt")) for z in _ZONE_NAMES}
                elif isinstance(wt, str):
                    raw_wt = {z: wt for z in _ZONE_NAMES}
                elif isinstance(wt, (list, tuple)) and len(wt) == 3:
                    raw_wt = dict(zip(_ZONE_NAMES, (str(x) for x in wt)))
                else:
                    raw_wt = {z: "pratt" for z in _ZONE_NAMES}

                web_topology = {}
                for z, val in raw_wt.items():
                    norm_w = normalize_web_topology_token(val)
                    if norm_w is None:
                        unsupported.append(f"web_topology[{z}]:{val}")
                        web_topology[z] = val
                    else:
                        web_topology[z] = norm_w

                if not interface_lock:
                    unsupported.append("interface_lock:false")

            for zone, grade in material_zones.items():
                if grade not in registry or registry[grade].family not in ("steel", "aluminum"):
                    unsupported.append(f"material_zone[{zone}]:{grade}")

            if not unsupported:
                try:
                    grammar(spec)
                    validate_level3(spec)
                except ValueError as exc:
                    unsupported.append(f"graph_validation:{exc}")

        else:
            if isinstance(spec_or_descriptor, FacadeDesignRequest):
                desc: dict[str, Any] = {
                    "framing_mode": spec_or_descriptor.framing_mode or "uniform",
                    "brace_topology": spec_or_descriptor.brace_topology or "standard",
                    "portal_stays": spec_or_descriptor.portal_stays or "none",
                    "material_zones": dict(spec_or_descriptor.material_zones or {}),
                    "interface_lock": spec_or_descriptor.interface_lock,
                    "custom_angle_mode": spec_or_descriptor.custom_angle_mode,
                }
            elif isinstance(spec_or_descriptor, Mapping):
                desc = dict(spec_or_descriptor)
            else:
                raise TypeError(f"Unsupported spec_or_descriptor type: {type(spec_or_descriptor).__name__}")

            custom_angle_mode = bool(desc.get("custom_angle_mode", False))
            if custom_angle_mode:
                unsupported.append("custom_angle_mode:continuous_arm_angle_not_in_level3_compiler")

            interface_lock = bool(desc.get("interface_lock", True))
            if not interface_lock:
                unsupported.append("interface_lock:false")

            raw_framing = str(desc.get("framing_mode") or "uniform")
            norm_framing = _normalize_framing_token(raw_framing)
            if norm_framing is None:
                unsupported.append(f"framing_mode:{raw_framing}")
                framing_mode = raw_framing
            else:
                framing_mode = norm_framing

            raw_stays = str(desc.get("portal_stays") or "none")
            norm_stays = _normalize_stays_token(raw_stays)
            if norm_stays is None:
                unsupported.append(f"portal_stays:{raw_stays}")
                portal_stays = raw_stays
            else:
                portal_stays = norm_stays

            wt_input = desc.get("web_topology")
            if wt_input is None:
                brace = str(desc.get("brace_topology") or "standard")
                raw_wt = {z: brace for z in _ZONE_NAMES}
            elif isinstance(wt_input, Mapping):
                raw_wt = {z: str(wt_input.get(z, "standard")) for z in _ZONE_NAMES}
            elif isinstance(wt_input, str):
                raw_wt = {z: wt_input for z in _ZONE_NAMES}
            elif isinstance(wt_input, (list, tuple)) and len(wt_input) == 3:
                raw_wt = dict(zip(_ZONE_NAMES, (str(x) for x in wt_input)))
            else:
                raw_wt = {z: str(wt_input) for z in _ZONE_NAMES}

            web_topology = {}
            for z, val in raw_wt.items():
                norm_w = normalize_web_topology_token(val)
                if norm_w is None:
                    unsupported.append(f"web_topology[{z}]:{val}")
                    web_topology[z] = val
                else:
                    web_topology[z] = norm_w

            material_zones = {str(k): str(v) for k, v in (desc.get("material_zones") or {}).items()}
            for zone, grade in material_zones.items():
                if grade not in MATERIAL_REG and grade != "HS460-study":
                    unsupported.append(f"material_zone[{zone}]:{grade}")

        # Determine whether the obsolete WPF rule `IsConcept => CustomAngleMode || BraceTopology != "standard"`
        # would have falsely blocked this topology.
        non_standard_web = any(v != "pratt" for v in web_topology.values())
        non_uniform_framing = framing_mode != "uniform"
        has_stays = portal_stays != "none"
        legacy_blocked = bool(custom_angle_mode or non_standard_web or non_uniform_framing or has_stays)

        supported = len(unsupported) == 0
        requires_live = not bool(live_sw_readback_passed)

        if supported:
            extras: list[str] = [
                f"framing={framing_mode}",
                f"web={sorted(set(web_topology.values()))}",
                f"stays={portal_stays}",
            ]
            if material_zones:
                extras.append(f"materials={sorted(set(material_zones.values()))}")
            supersede_note = (
                " Supersedes obsolete WPF IsConcept blocker for Level-3 topologies."
                if legacy_blocked
                else ""
            )
            readback_note = (
                " Offline mock readback passed; live SOLIDWORKS 2018 close-reopen readback still required before CAD acceptance."
                if mock_readback_passed and requires_live
                else (
                    " Live SOLIDWORKS 2018 close-reopen readback still required."
                    if requires_live
                    else " Live SOLIDWORKS 2018 readback verified."
                )
            )
            reason = f"Supported by m4_cad_sw compiler ({', '.join(extras)}).{supersede_note}{readback_note}"
        else:
            reason = f"Outside m4_cad_sw supported compiler domain: {', '.join(unsupported)}"

        return CadSupportDomainVerdict(
            supported_by_sw_compiler=supported,
            requires_live_sw_readback=requires_live,
            structural_graph_sha256=structural_graph_sha256,
            reason=reason,
            framing_mode=framing_mode,
            web_topology=web_topology,
            portal_stays=portal_stays,
            material_zones=material_zones,
            interface_lock=interface_lock,
            mock_readback_passed=mock_readback_passed,
            replaces_legacy_is_concept=True,
            legacy_is_concept_would_have_blocked=legacy_blocked,
            unsupported_features=tuple(unsupported),
            engineering_release=ENGINEERING_RELEASE,
        )

    def compile_cad_handoff(
        self,
        spec: Any,
        *,
        run_mock_readback: bool = True,
        physics_sha256: str | None = None,
        workspace_root: str | Path | None = None,
        write_manifest_files: bool = False,
    ) -> dict[str, Any]:
        """Compile ``Level3Graph`` -> ``SwAssemblyManifest`` and optionally run offline mock readback.

        Strictly uses non-``C:`` paths and ``MockSolidWorksBackend`` (never launches SolidWorks).
        """
        from ..m4_cad_sw import (
            MockSolidWorksBackend,
            PreflightError,
            build_and_audit_assembly,
            compile_level3_graph_to_sw_ir,
            require_non_c_drive_path,
        )

        ws_root = require_non_c_drive_path(
            workspace_root if workspace_root is not None else self.sw_workspace_root,
            label="workspace_root",
        )
        verdict = self.assess_cad_support_domain(spec)
        if not verdict.supported_by_sw_compiler:
            return {
                "cad_support_verdict": verdict,
                "manifest": None,
                "sw_manifest_summary": None,
                "readback_audit": None,
                "engineering_release": False,
            }

        try:
            manifest = compile_level3_graph_to_sw_ir(
                spec,
                physics_sha256=physics_sha256,
                workspace_root=ws_root,
            )
        except (PreflightError, ValueError) as exc:
            failed_verdict = CadSupportDomainVerdict(
                supported_by_sw_compiler=False,
                requires_live_sw_readback=True,
                structural_graph_sha256=verdict.structural_graph_sha256,
                reason=f"m4_cad_sw preflight rejected graph: {exc}",
                framing_mode=verdict.framing_mode,
                web_topology=verdict.web_topology,
                portal_stays=verdict.portal_stays,
                material_zones=verdict.material_zones,
                interface_lock=verdict.interface_lock,
                mock_readback_passed=False,
                replaces_legacy_is_concept=True,
                legacy_is_concept_would_have_blocked=verdict.legacy_is_concept_would_have_blocked,
                unsupported_features=(f"preflight:{exc}",),
                engineering_release=False,
            )
            return {
                "cad_support_verdict": failed_verdict,
                "manifest": None,
                "sw_manifest_summary": None,
                "readback_audit": None,
                "engineering_release": False,
            }

        audit = None
        readback_summary: dict[str, Any] | None = None
        if run_mock_readback:
            backend = MockSolidWorksBackend(workspace_root=ws_root)
            audit = build_and_audit_assembly(
                manifest,
                backend,
                write_manifest_files=write_manifest_files,
            )
            readback_summary = {
                "mode": "offline_mock",
                "passed": audit.passed,
                "reopened_from_disk": audit.reopened_from_disk,
                "units_verified": audit.units_verified,
                "rebuild_passed": audit.rebuild_passed,
                "expected_component_count": audit.expected_component_count,
                "actual_component_count": audit.actual_component_count,
                "bounds_max_drift_mm": audit.bounds_max_drift_mm,
                "expected_mass_kg": audit.expected_mass_kg,
                "actual_mass_kg": audit.actual_mass_kg,
                "mass_rel_error": audit.mass_rel_error,
                "interference_volume_mm3": audit.interference_volume_mm3,
                "checks": dict(audit.checks),
                "failure_reasons": list(audit.failure_reasons),
                "audit_sha256": audit.audit_sha256,
                "requires_live_sw_readback": True,
                "engineering_release": False,
            }

        final_verdict = self.assess_cad_support_domain(
            spec,
            mock_readback_passed=(audit.passed if audit is not None else None),
            live_sw_readback_passed=False,
        )

        sw_manifest_summary: dict[str, Any] = {
            "design_id": manifest.design_id,
            "structural_graph_sha256": manifest.structural_graph_sha256,
            "physics_sha256": manifest.physics_sha256,
            "cut_list_sha256": manifest.cut_list_sha256,
            "manifest_sha256": manifest.manifest_sha256,
            "units": manifest.units,
            "sw_version_target": manifest.sw_version_target,
            "workspace_root": manifest.workspace_root,
            "assembly_file": manifest.assembly_file,
            "step_export_file": manifest.step_export_file,
            "datum_anchor_id": manifest.datum_anchor_id,
            "topology_tags": dict(manifest.topology_tags),
            "unique_part_templates": len(manifest.parts),
            "total_component_instances": len(manifest.instances),
            "total_mates": len(manifest.mates),
            "expected_mass_kg": manifest.expected_mass_kg,
            "expected_bounds_mm": [list(manifest.expected_bounds_mm[0]), list(manifest.expected_bounds_mm[1])],
            "preflight_summary": dict(manifest.preflight_summary),
            "readback_audit": readback_summary,
            "engineering_release": False,
        }

        return {
            "cad_support_verdict": final_verdict,
            "manifest": manifest,
            "sw_manifest_summary": sw_manifest_summary,
            "readback_audit": audit,
            "engineering_release": False,
        }

    # ------------------------------------------------------------------
    # 3. Decoupled Active Learning Evolution Panel (Zero m2_core/m3_blind imports)
    # ------------------------------------------------------------------

    def build_evolution_panel(
        self,
        evolution_events: Sequence[Mapping[str, Any]] | None,
        *,
        strict: bool = False,
    ) -> EvolutionPanelState:
        """Ingest decoupled ``evolution_events`` JSON records into an honest WPF view-model.

        Strictly validates schema and rejects unverified, unconverged, clashing,
        or dishonestly-labeled events. Never fakes ``EVOLVED_IN_DOMAIN`` when
        empty or still calibrating.
        """
        raw_list = list(evolution_events or ())
        accepted: list[EvolutionEventItem] = []
        rejected: list[dict[str, Any]] = []

        for idx, raw in enumerate(raw_list):
            if not isinstance(raw, Mapping):
                rejected.append(
                    {
                        "index": idx,
                        "event_id": None,
                        "rejection_reasons": ["event_not_a_mapping"],
                    }
                )
                continue

            reasons: list[str] = []
            event_id = str(raw.get("event_id") or "").strip()
            bridge_id = str(raw.get("bridge_id") or "").strip()
            topology_family = str(raw.get("topology_family") or "").strip()
            causal_id = str(raw.get("new_causal_memory_id") or "").strip()
            status = str(raw.get("status") or "").strip()

            if not event_id:
                reasons.append("missing_event_id")
            if not bridge_id:
                reasons.append("missing_bridge_id")
            if not topology_family:
                reasons.append("missing_topology_family")
            if not causal_id:
                reasons.append("missing_causal_memory_id")
            if status not in VALID_EVOLUTION_BADGES:
                reasons.append(f"invalid_status_badge:{status or 'EMPTY'}")

            if "engineering_release" in raw and raw.get("engineering_release") is not False:
                reasons.append("engineering_release_must_be_false")

            if raw.get("zero_clash_verified") is not True:
                reasons.append("zero_clash_not_verified")

            if "solver_converged" in raw and raw.get("solver_converged") is not True:
                reasons.append("solver_not_converged")

            verified_sha: str | None = None
            if "verified_physics_sha256" in raw:
                cand_sha = raw.get("verified_physics_sha256")
                if not isinstance(cand_sha, str) or not _HEX64_RE.match(cand_sha):
                    reasons.append("unverified_physics_sha256")
                else:
                    verified_sha = cand_sha

            trig_raw = raw.get("trigger_reason")
            if isinstance(trig_raw, str) and trig_raw.strip():
                trigger_reason = (trig_raw.strip(),)
            elif isinstance(trig_raw, (list, tuple)) and len(trig_raw) > 0 and all(str(x).strip() for x in trig_raw):
                trigger_reason = tuple(str(x).strip() for x in trig_raw)
            else:
                trigger_reason = ()
                reasons.append("missing_trigger_reason")

            num_vals: dict[str, float] = {}
            for key in ("sigma_before", "sigma_after", "mae_before", "mae_after"):
                val = raw.get(key)
                if not _is_finite(val) or float(val) < 0.0:
                    reasons.append(f"invalid_{key}")
                else:
                    num_vals[key] = float(val)
            for key in ("p_safe_before", "p_safe_after"):
                val = raw.get(key)
                if not _is_finite(val) or not (0.0 <= float(val) <= 1.0):
                    reasons.append(f"invalid_{key}")
                else:
                    num_vals[key] = float(val)

            # Honesty audit: cannot claim EVOLVED_IN_DOMAIN if post_update still flags OOD/ABSTAIN_OOD.
            post_update = raw.get("post_update")
            if isinstance(post_update, Mapping) and status == "EVOLVED_IN_DOMAIN":
                if post_update.get("ood") is True or str(post_update.get("status") or "") == "ABSTAIN_OOD":
                    reasons.append("dishonest_evolved_claim_while_post_update_ood")

            if reasons:
                rejected.append(
                    {
                        "index": idx,
                        "event_id": event_id or None,
                        "bridge_id": bridge_id or None,
                        "topology_family": topology_family or None,
                        "rejection_reasons": reasons,
                    }
                )
                continue

            error_scope = str(raw.get("error_scope") or "assimilated point, not out-of-fold").strip()
            accepted.append(
                EvolutionEventItem(
                    event_id=event_id,
                    bridge_id=bridge_id,
                    topology_family=topology_family,
                    trigger_reason=trigger_reason,
                    sigma_before=round(num_vals["sigma_before"], 6),
                    sigma_after=round(num_vals["sigma_after"], 6),
                    mae_before=round(num_vals["mae_before"], 6),
                    mae_after=round(num_vals["mae_after"], 6),
                    p_safe_before=round(num_vals["p_safe_before"], 6),
                    p_safe_after=round(num_vals["p_safe_after"], 6),
                    status=status,
                    new_causal_memory_id=causal_id,
                    zero_clash_verified=True,
                    verified_physics_sha256=verified_sha,
                    error_scope=error_scope,
                    engineering_release=False,
                )
            )

        if strict and rejected:
            raise ValueError(f"Rejected {len(rejected)} unverified/invalid evolution event(s): {rejected}")

        status_counts = {badge: 0 for badge in VALID_EVOLUTION_BADGES}
        for item in accepted:
            status_counts[item.status] += 1

        if not accepted:
            overall_status = "ABSTAIN_OOD"
            mean_sigma_before = None
            mean_sigma_after = None
            mean_sigma_red_pct = None
            mean_mae_before = None
            mean_mae_after = None
            mean_mae_red_pct = None
            latest_p_safe_before = None
            latest_p_safe_after = None
            honesty_note = (
                "No verified zero-clash evolution events available; surrogate remains ABSTAIN_OOD."
                if not rejected
                else f"All {len(rejected)} supplied evolution event(s) failed verification/clash guards; surrogate remains ABSTAIN_OOD."
            )
        else:
            # Conservative honest badge aggregation: never claim EVOLVED_IN_DOMAIN while calibrating or OOD.
            latest_status = accepted[-1].status
            if latest_status == "ABSTAIN_OOD":
                overall_status = "ABSTAIN_OOD"
            elif latest_status == "CALIBRATING":
                overall_status = "CALIBRATING"
            else:
                overall_status = "EVOLVED_IN_DOMAIN"

            n = len(accepted)
            sb = sum(e.sigma_before for e in accepted) / n
            sa = sum(e.sigma_after for e in accepted) / n
            mb = sum(e.mae_before for e in accepted) / n
            ma = sum(e.mae_after for e in accepted) / n
            mean_sigma_before = round(sb, 6)
            mean_sigma_after = round(sa, 6)
            mean_sigma_red_pct = round(((sb - sa) / sb) * 100.0, 3) if sb > 1e-12 else 0.0
            mean_mae_before = round(mb, 6)
            mean_mae_after = round(ma, 6)
            mean_mae_red_pct = round(((mb - ma) / mb) * 100.0, 3) if mb > 1e-12 else 0.0
            latest_p_safe_before = accepted[-1].p_safe_before
            latest_p_safe_after = accepted[-1].p_safe_after

            scopes = sorted({e.error_scope for e in accepted})
            if overall_status == "CALIBRATING":
                honesty_note = (
                    f"Active learning is CALIBRATING ({status_counts['CALIBRATING']}/{n} calibrating); "
                    f"uncertainty reduced on assimilated points ({'; '.join(scopes)}), not yet certified in-domain."
                )
            elif overall_status == "EVOLVED_IN_DOMAIN":
                honesty_note = (
                    f"Verified EVOLVED_IN_DOMAIN on {status_counts['EVOLVED_IN_DOMAIN']}/{n} zero-clash events "
                    f"(error scope: {'; '.join(scopes)}; screening surrogate only, engineering_release=false)."
                )
            else:
                honesty_note = "Verified events remain ABSTAIN_OOD; high-fidelity verification required."

        families_seen = tuple(dict.fromkeys(e.topology_family for e in accepted))
        causal_ids = tuple(dict.fromkeys(e.new_causal_memory_id for e in accepted))

        return EvolutionPanelState(
            overall_status=overall_status,
            total_ingested=len(raw_list),
            accepted_count=len(accepted),
            rejected_count=len(rejected),
            status_counts=status_counts,
            mean_sigma_before=mean_sigma_before,
            mean_sigma_after=mean_sigma_after,
            mean_sigma_reduction_pct=mean_sigma_red_pct,
            mean_mae_before=mean_mae_before,
            mean_mae_after=mean_mae_after,
            mean_mae_reduction_pct=mean_mae_red_pct,
            latest_p_safe_before=latest_p_safe_before,
            latest_p_safe_after=latest_p_safe_after,
            topology_families_seen=families_seen,
            causal_memory_ids=causal_ids,
            events=tuple(accepted),
            rejected_events=tuple(rejected),
            honesty_note=honesty_note,
            engineering_release=False,
        )

    # ------------------------------------------------------------------
    # 4. Read-Only Vision Summary & Decoupled m4_submodel Hook
    # ------------------------------------------------------------------

    def build_vision_summary(
        self,
        vision_evidence: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Build a compact read-only summary from ``docs/deep_span_m2_vision_evidence.json``."""
        if vision_evidence is None:
            if not self.include_vision_summary or not self.vision_evidence_path.is_file():
                return None
            raw_bytes = self.vision_evidence_path.read_bytes()
            evidence_sha256 = hashlib.sha256(raw_bytes).hexdigest()
            data = json.loads(raw_bytes.decode("utf-8"))
        else:
            data = dict(vision_evidence)
            evidence_sha256 = canonical_sha256(data)

        if data.get("engineering_release") is not False:
            raise ValueError("m2_vision evidence must have engineering_release=False")

        drawing_audits = data.get("drawing_audits") or []
        pass_count = sum(1 for row in drawing_audits if str(row.get("verdict", "")).upper() == "PASS")
        conflict_count = sum(1 for row in drawing_audits if bool(row.get("conflict_detected")))
        native_vlm = data.get("native_vlm") or {}
        vis = data.get("visual_summary") or {}
        repair = data.get("repair_closed_loop") or {}

        return {
            "available": True,
            "stage": data.get("stage"),
            "model": native_vlm.get("model"),
            "vision_mode": native_vlm.get("vision_mode"),
            "drawing_audit_count": len(drawing_audits),
            "drawing_pass_count": pass_count,
            "drawing_conflict_count": conflict_count,
            "visual_summary": {
                "annotated_recall_pct": vis.get("annotated_recall_pct"),
                "annotated_false_reject_rate_pct": vis.get("annotated_false_reject_rate_pct"),
                "blind_visual_only_recall_pct": vis.get("blind_visual_only_recall_pct"),
                "blind_false_reject_rate_pct": vis.get("blind_false_reject_rate_pct"),
                "blind_spatial_localization_pct": vis.get("blind_spatial_localization_pct"),
            },
            "repair_closed_loop_triggered_by": repair.get("triggered_by"),
            "evidence_sha256": evidence_sha256,
            "engineering_release": False,
        }

    def build_submodel_readiness(
        self,
        spec: Any | None,
        *,
        design_id: str,
        structural_graph_sha256: str | None,
        topology_tags: Mapping[str, Any] | None = None,
        submodel_hook: Callable[[Any], Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Produce a clean optional ``m4_submodel`` readiness hook without importing ``m4_submodel``."""
        if spec is None and topology_tags is None:
            return {
                "hook_status": "PENDING_CANDIDATE_SELECTION",
                "design_id": design_id,
                "structural_graph_sha256": structural_graph_sha256,
                "target_innovative_joints": [],
                "units": "mm-N-MPa-tonne-s",
                "requires_live_ansys_submodel": True,
                "reference_screening_only": True,
                "provenance_notice": _SUBMODEL_PROVENANCE_NOTICE,
                "injected_payload": None,
                "engineering_release": False,
            }

        framing = str(
            getattr(spec, "framing_mode", None)
            or (topology_tags or {}).get("framing_mode")
            or "uniform"
        ).lower()
        stays = str(
            getattr(spec, "portal_stays", None)
            or (topology_tags or {}).get("portal_stays")
            or "none"
        ).lower()

        target_joints: list[str] = []
        if framing in ("fish_belly", "haunched_root"):
            target_joints.append("haunched_fishbelly_root_portal")
        if stays == "spatial_xz":
            target_joints.append("spatial_xz_portal_stay_node")

        injected_payload: dict[str, Any] | None = None
        if submodel_hook is not None and spec is not None:
            raw_payload = dict(submodel_hook(spec))
            if raw_payload.get("engineering_release") is True:
                raise ValueError("Injected submodel_hook payload cannot set engineering_release=True")
            raw_payload["engineering_release"] = False
            injected_payload = raw_payload
            hook_status = "INJECTED_ASSESSMENT"
        elif target_joints:
            hook_status = "READY_FOR_SUBMODEL_COMPILER"
        else:
            hook_status = "NOT_APPLICABLE_STANDARD_JOINTS"

        return {
            "hook_status": hook_status,
            "design_id": design_id,
            "structural_graph_sha256": structural_graph_sha256,
            "target_innovative_joints": target_joints,
            "units": "mm-N-MPa-tonne-s",
            "requires_live_ansys_submodel": True,
            "reference_screening_only": True,
            "provenance_notice": _SUBMODEL_PROVENANCE_NOTICE,
            "injected_payload": injected_payload,
            "engineering_release": False,
        }

    # ------------------------------------------------------------------
    # 5. End-to-End Offline Orchestration Pipeline
    # ------------------------------------------------------------------

    def run_offline_pipeline(
        self,
        request: FacadeDesignRequest | Mapping[str, Any],
        *,
        candidate_evidence: Mapping[str, Any] | None = None,
        evolution_events: Sequence[Mapping[str, Any]] | None = None,
        selected_spec: Any | None = None,
        run_mock_readback: bool = True,
        vision_evidence: Mapping[str, Any] | None = None,
        submodel_hook: Callable[[Any], Mapping[str, Any]] | None = None,
    ) -> FacadeDesignResponse:
        """Execute full offline desktop/CLI chain and emit a sealed ``FacadeDesignResponse``."""
        req = request if isinstance(request, FacadeDesignRequest) else FacadeDesignRequest.from_dict(request)
        if req.allow_live_solvers:
            raise PermissionError(
                "Live solvers/CAD/LLM execution is disabled in UnifiedChiefFacade.run_offline_pipeline; "
                "set allow_live_solvers=False."
            )

        request_sha256 = canonical_sha256(req.to_dict())
        nego = self.parse_and_negotiate(req, candidate_evidence=candidate_evidence)
        negotiation_status = nego["negotiation_status"]

        # Resolve target Level3Graph only when caller explicitly supplied one or negotiation is READY.
        active_spec = selected_spec
        if active_spec is None and negotiation_status == "READY" and nego["recommended"]:
            fleet_map = self._resolve_level3_fleet_by_name()
            active_spec = fleet_map.get(nego["recommended"])

        # Check whether caller explicitly asked for an unsupported request-level CAD mode (e.g. CustomAngleMode).
        request_has_cad_override = bool(
            req.custom_angle_mode
            or req.brace_topology is not None
            or req.framing_mode is not None
            or req.portal_stays is not None
            or req.material_zones is not None
            or not req.interface_lock
        )
        request_cad_verdict = (
            self.assess_cad_support_domain(req) if request_has_cad_override else None
        )

        sw_manifest_summary: dict[str, Any] | None = None
        cad_readback_audit_sha256: str | None = None
        t1_evidence_sha256 = nego["fleet_summary"].get("evidence_sha256")
        physics_sha = t1_evidence_sha256 if isinstance(t1_evidence_sha256, str) and _HEX64_RE.match(t1_evidence_sha256) else None

        if request_cad_verdict is not None and not request_cad_verdict.supported_by_sw_compiler:
            cad_verdict = request_cad_verdict
        elif active_spec is not None:
            handoff = self.compile_cad_handoff(
                active_spec,
                run_mock_readback=run_mock_readback,
                physics_sha256=physics_sha,
            )
            cad_verdict = handoff["cad_support_verdict"]
            sw_manifest_summary = handoff["sw_manifest_summary"]
            if handoff["readback_audit"] is not None:
                cad_readback_audit_sha256 = handoff["readback_audit"].audit_sha256
        elif request_cad_verdict is not None:
            cad_verdict = request_cad_verdict
        else:
            top_tags = (
                nego["ranked_candidates"][0].get("topology_tags")
                if nego["ranked_candidates"]
                else {}
            )
            cad_verdict = self.assess_cad_support_domain(top_tags or {})

        structural_graph_sha256 = cad_verdict.structural_graph_sha256
        if req.design_id:
            design_id = req.design_id
        elif active_spec is not None:
            design_id = str(active_spec.name)
        else:
            design_id = f"PENDING_{request_sha256[:12]}"

        evolution_panel = self.build_evolution_panel(evolution_events)
        vision_summary = self.build_vision_summary(vision_evidence)
        submodel_readiness = self.build_submodel_readiness(
            active_spec,
            design_id=design_id,
            structural_graph_sha256=structural_graph_sha256,
            topology_tags=(sw_manifest_summary or {}).get("topology_tags"),
            submodel_hook=submodel_hook,
        )

        # Assemble bridge envelope summary from request + active_spec + governance policy.
        spec_bridge_fields: dict[str, Any] = {}
        if active_spec is not None:
            b = active_spec.bridge
            r = active_spec.rails.positions
            spec_bridge_fields = {
                "span_mm": float(b.span),
                "bottom_mm": float(b.bottom),
                "height_mm": float(b.height),
                "gauge_mm": float(r[-1] - r[0]),
                "rails": len(r),
                "offset_mm": float(b.offset),
                "barriers_mm": [float(b.barriers[0]), float(b.barriers[1])],
                "slope_pct": float(b.slope),
                "rated_kn": float(active_spec.rated_capacity_kn),
                "wind_pa": float(b.work_pa),
            }

        req_fields = req.structured_fields_dict()
        merged_envelope: dict[str, Any] = {}
        has_req_fields = any(v is not None for v in req_fields.values())
        for key in req_fields:
            merged_envelope[key] = req_fields[key] if req_fields[key] is not None else spec_bridge_fields.get(key)

        if has_req_fields and spec_bridge_fields:
            envelope_source = "hybrid_request_and_spec"
        elif has_req_fields:
            envelope_source = "request_structured"
        elif spec_bridge_fields:
            envelope_source = "selected_level3_spec"
        else:
            envelope_source = "prompt_only"

        gov_policy = self._get_governance_policy_summary()
        span_in_gov_range: bool | None = None
        if gov_policy is not None and merged_envelope.get("span_mm") is not None:
            span_m = float(merged_envelope["span_mm"]) / 1000.0
            lo_m, hi_m = gov_policy["span_range_m"]
            span_in_gov_range = bool(lo_m <= span_m <= hi_m)

        envelope_summary: dict[str, Any] = {
            **merged_envelope,
            "source": envelope_source,
            "span_in_governance_allowlist": span_in_gov_range,
            "t1_fleet_summary": nego["fleet_summary"],
            "surrogate_governance": gov_policy,
            "engineering_release": False,
        }

        lineage_receipt: dict[str, Any] = {
            "schema": FACADE_SCHEMA,
            "design_id": design_id,
            "compiled_spec_name": str(active_spec.name) if active_spec is not None else None,
            "request_sha256": request_sha256,
            "structural_graph_sha256": structural_graph_sha256,
            "cut_list_sha256": (sw_manifest_summary or {}).get("cut_list_sha256"),
            "manifest_sha256": (sw_manifest_summary or {}).get("manifest_sha256"),
            "cad_readback_audit_sha256": cad_readback_audit_sha256,
            "t1_evidence_sha256": t1_evidence_sha256,
            "vision_evidence_sha256": (vision_summary or {}).get("evidence_sha256"),
            "evolution_event_ids": [e.event_id for e in evolution_panel.events],
            "causal_memory_ids": list(evolution_panel.causal_memory_ids),
            "auto_approved": False,
            "hard_gates_preserved": nego["hard_gates_preserved"],
            "live_solvers_invoked": False,
            "live_llm_invoked": False,
            "live_sw_invoked": False,
            "negotiation_detail": {
                "raw_status": nego["raw_status"],
                "recommended": nego["recommended"],
                "conflict_reason": nego["conflict_reason"],
                "conflict_flags": nego["conflict_flags"],
                "clarification_questions": nego["clarification_questions"],
                "feasible_count": nego["feasible_count"],
                "rejected_hard_gate_count": nego["rejected_hard_gate_count"],
                "requirement_contract_route": nego["requirement_contract"]["route"],
            },
            "engineering_release": False,
        }

        body = {
            "schema": FACADE_SCHEMA,
            "design_id": design_id,
            "envelope_summary": envelope_summary,
            "objective_preferences": nego["objective_preferences"],
            "t1_gate_spec": nego["t1_gate_spec"],
            "negotiation_status": negotiation_status,
            "ranked_candidates": tuple(nego["ranked_candidates"]),
            "cad_support_verdict": cad_verdict,
            "sw_manifest_summary": sw_manifest_summary,
            "evolution_panel": evolution_panel,
            "lineage_receipt": lineage_receipt,
            "vision_summary": vision_summary,
            "submodel_readiness": submodel_readiness,
            "structural_graph_sha256": structural_graph_sha256,
            "engineering_release": ENGINEERING_RELEASE,
        }
        response_sha256 = compute_response_sha256(body)

        return FacadeDesignResponse(
            response_sha256=response_sha256,
            **body,
        )
