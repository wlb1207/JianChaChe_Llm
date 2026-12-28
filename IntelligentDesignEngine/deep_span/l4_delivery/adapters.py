"""Decoupled pure-stdlib upstream provenance & schema adapters for ``l4_delivery``.

Translates plain JSON/dict payloads exported by upstream subsystems
(``m4_facade``, ``m4_cad_sw``, ``l4_physics.dfm_logistics``, ``m4_submodel``,
and physics/UQ summaries) into a cryptographically anchored
``DeliveryInputBundle`` WITHOUT importing any upstream runtime module.

Permanently enforces ``engineering_release = False`` and vendor neutrality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
import re
from typing import Any

from .schema import (
    DeliveryInputBundle,
    InsulatedJointSpec,
    MemberSpec,
    SpliceStationSpec,
    canonical_sha256,
    enforce_non_release,
    is_finite_number,
    require,
    to_plain,
    validate_sha256,
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64_RE.match(value))


def _as_dict(obj: Any, label: str) -> dict[str, Any] | None:
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        raw = dict(obj)
    elif hasattr(obj, "to_dict") and callable(obj.to_dict):
        raw = dict(obj.to_dict())
    elif hasattr(obj, "record") and callable(obj.record):
        raw = dict(obj.record())
    else:
        raise TypeError(f"{label} must be a mapping or expose to_dict()/record(), got {type(obj).__name__}")
    _enforce_non_release_recursive(raw, label)
    return raw


def _enforce_non_release_recursive(obj: Any, context: str) -> None:
    """Reject any upstream payload or nested sub-record setting ``engineering_release=True``."""
    if isinstance(obj, Mapping):
        if "engineering_release" in obj:
            enforce_non_release(obj["engineering_release"], context)
        for k, v in obj.items():
            if isinstance(v, (Mapping, list, tuple)):
                _enforce_non_release_recursive(v, f"{context}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            if isinstance(item, (Mapping, list, tuple)):
                _enforce_non_release_recursive(item, f"{context}[{idx}]")


def _first_sha256(*candidates: Any) -> str | None:
    for cand in candidates:
        if _is_sha256(cand):
            return str(cand)
    return None


def _first_non_empty_str(*candidates: Any) -> str | None:
    for cand in candidates:
        if isinstance(cand, str) and cand.strip():
            return cand.strip()
    return None


def _first_positive_float(*candidates: Any) -> float | None:
    for cand in candidates:
        if is_finite_number(cand) and float(cand) > 0.0:
            return float(cand)
    return None


def _first_non_negative_float(*candidates: Any) -> float | None:
    for cand in candidates:
        if is_finite_number(cand) and float(cand) >= 0.0:
            return float(cand)
    return None


def _extract_members_from_cad_manifest(cad_manifest: Mapping[str, Any]) -> tuple[MemberSpec, ...]:
    """Convert ``SwAssemblyManifest`` ``parts``/``instances`` dicts into ``MemberSpec`` objects."""
    raw_parts = cad_manifest.get("parts") or ()
    raw_instances = cad_manifest.get("instances") or ()
    parts_by_key: dict[str, Mapping[str, Any]] = {}
    for p in raw_parts:
        if isinstance(p, Mapping) and p.get("part_key"):
            parts_by_key[str(p["part_key"])] = p

    def _dims_for_profile(section_type: str, part: Mapping[str, Any]) -> tuple[float, ...]:
        h = float(part["section_height_mm"])
        w = float(part["section_width_mm"])
        t = float(part["wall_thickness_mm"])
        if section_type in {"RHS", "HREC", "BOX", "I", "I_BEAM"}:
            return (h, w, t)
        if section_type == "ROUND":
            return (h, t)
        if section_type in {"FLAT", "RECT"}:
            return (h, w)
        # PLATE / CONTOUR_PLATE: preserve (height, width, thickness)
        return (h, w, t)

    def _endpoints_from_origin_axis(
        origin: Sequence[float],
        axis: Sequence[float],
        length_mm: float,
        section_type: str,
        bounds: Any = None,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        ox, oy, oz = float(origin[0]), float(origin[1]), float(origin[2])
        ax, ay, az = float(axis[0]), float(axis[1]), float(axis[2])
        norm = math.sqrt(ax * ax + ay * ay + az * az)
        require(norm > 1e-9, "CAD member axis_direction must be non-zero")
        ux, uy, uz = ax / norm, ay / norm, az / norm

        # Block/PLATE parts in SwAssemblyManifest store center-origin world_origin_mm.
        centered = False
        if section_type == "PLATE" and isinstance(bounds, Sequence) and len(bounds) == 2:
            lo, hi = bounds[0], bounds[1]
            if len(lo) == 3 and len(hi) == 3:
                cx = 0.5 * (float(lo[0]) + float(hi[0]))
                cy = 0.5 * (float(lo[1]) + float(hi[1]))
                cz = 0.5 * (float(lo[2]) + float(hi[2]))
                if math.dist((ox, oy, oz), (cx, cy, cz)) <= max(1.0, 0.05 * length_mm):
                    centered = True

        if centered:
            half = 0.5 * length_mm
            start = (ox - half * ux, oy - half * uy, oz - half * uz)
            end = (ox + half * ux, oy + half * uy, oz + half * uz)
        else:
            start = (ox, oy, oz)
            end = (ox + length_mm * ux, oy + length_mm * uy, oz + length_mm * uz)
        return start, end

    out: list[MemberSpec] = []
    if raw_instances:
        for idx, inst in enumerate(raw_instances, start=1):
            if not isinstance(inst, Mapping):
                continue
            pkey = str(inst.get("part_key", ""))
            part = parts_by_key.get(pkey)
            require(part is not None, f"CAD manifest instance {inst.get('instance_id')!r} references unknown part_key {pkey!r}")
            assert part is not None
            stype = str(part["section_profile"]).upper()
            length_mm = float(part["length_mm"])
            start_mm, end_mm = _endpoints_from_origin_axis(
                inst["world_origin_mm"],
                inst["world_axis_direction"],
                length_mm,
                stype,
                bounds=inst.get("world_bounds_mm"),
            )
            zone = _first_non_empty_str(inst.get("zone"), part.get("zone"), inst.get("group"), part.get("group")) or "general"
            kind = _first_non_empty_str(inst.get("kind"), part.get("kind")) or "structural_member"
            material = _first_non_empty_str(inst.get("material_grade"), part.get("material_grade")) or "Q355B"
            member_id = _first_non_empty_str(inst.get("instance_id"), inst.get("component_name")) or f"CAD_{idx:04d}"
            unit_mass = _first_positive_float(part.get("unit_mass_kg"))
            out.append(
                MemberSpec(
                    member_id=member_id,
                    zone=zone,
                    kind=kind,
                    material=material,
                    section_type=stype,
                    section_dims_mm=_dims_for_profile(stype, part),
                    start_mm=start_mm,
                    end_mm=end_mm,
                    quantity=1,
                    mass_kg_override=unit_mass,
                    engineering_release=False,
                )
            )
    else:
        for idx, part in enumerate(raw_parts, start=1):
            if not isinstance(part, Mapping):
                continue
            stype = str(part["section_profile"]).upper()
            length_mm = float(part["length_mm"])
            start_mm, end_mm = _endpoints_from_origin_axis(
                part["origin_mm"],
                part["axis_direction"],
                length_mm,
                stype,
            )
            zone = _first_non_empty_str(part.get("zone"), part.get("group")) or "general"
            kind = _first_non_empty_str(part.get("kind")) or "structural_member"
            material = _first_non_empty_str(part.get("material_grade")) or "Q355B"
            member_id = _first_non_empty_str(part.get("part_key")) or f"CAD_{idx:04d}"
            qty = int(part.get("instance_count", 1))
            unit_mass = _first_positive_float(part.get("unit_mass_kg"))
            out.append(
                MemberSpec(
                    member_id=member_id,
                    zone=zone,
                    kind=kind,
                    material=material,
                    section_type=stype,
                    section_dims_mm=_dims_for_profile(stype, part),
                    start_mm=start_mm,
                    end_mm=end_mm,
                    quantity=max(1, qty),
                    mass_kg_override=unit_mass,
                    engineering_release=False,
                )
            )
    return tuple(out)


def _find_ranked_candidate(
    facade: Mapping[str, Any] | None,
    design_id: str | None,
) -> Mapping[str, Any] | None:
    if not isinstance(facade, Mapping):
        return None
    ranked = facade.get("ranked_candidates")
    if not isinstance(ranked, Sequence) or isinstance(ranked, (str, bytes)) or not ranked:
        return None
    if design_id:
        for row in ranked:
            if isinstance(row, Mapping) and str(row.get("vehicle", "")) == design_id:
                return row
    first = ranked[0]
    return first if isinstance(first, Mapping) else None


def build_delivery_bundle_from_upstream(
    facade_response: Mapping[str, Any] | None = None,
    cad_manifest: Mapping[str, Any] | None = None,
    dfm_audit: Mapping[str, Any] | None = None,
    submodel_report: Mapping[str, Any] | None = None,
    physics_summary: Mapping[str, Any] | None = None,
    uq_summary: Mapping[str, Any] | None = None,
    *,
    design_id: str | None = None,
    bridge_name: str | None = None,
    section_kind: str | None = None,
    span_mm: float | None = None,
    rail_gauge_mm: float | None = None,
    rail_positions_mm: Sequence[float] | None = None,
    clear_headroom_mm: float | None = None,
    bridge_bottom_width_mm: float | None = None,
    bridge_height_mm: float | None = None,
    bridge_envelope_xy_mm: Sequence[Sequence[float]] | None = None,
    obstacles_xy_mm: Sequence[Sequence[Sequence[float]]] = (),
    members: Sequence[MemberSpec | Mapping[str, Any]] | None = None,
    node_coords_mm: Mapping[Any, Sequence[float]] | None = None,
    structural_graph_sha256: str | None = None,
    geometry_sha256: str | None = None,
    physics_sha256: str | None = None,
    evidence_sha256: str | None = None,
    odd_summary: Mapping[str, Any] | None = None,
    operating_load_kn: float | None = None,
    rated_capacity_kn: float | None = None,
    wind_work_pa: float | None = None,
    wind_park_pa: float | None = None,
    slope_pct: float | None = None,
    interface_lock: bool | None = None,
) -> DeliveryInputBundle:
    """Adapt upstream facade/CAD/DFM/submodel/physics/UQ dicts into a ``DeliveryInputBundle``.

    Provenance mapping:
    - ``geometry_sha256`` <- explicit override, else ``cad_manifest.manifest_sha256`` /
      ``cad_manifest.cut_list_sha256`` / ``lineage_receipt.manifest_sha256`` /
      ``lineage_receipt.cut_list_sha256``.
    - ``physics_sha256`` <- explicit override, else per-vehicle ``physics_summary.physics_sha256``
      (or ``archive.audit_sha256``) / ``cad_manifest.physics_sha256`` /
      ``sw_manifest_summary.physics_sha256`` / ranked candidate ``physics_sha256`` /
      deterministic per-vehicle digest over ``physics_summary``.
    - ``evidence_sha256`` <- explicit override, else ``lineage_receipt.t1_evidence_sha256`` /
      ``facade_response.response_sha256`` / ``t1_fleet_summary.evidence_sha256`` /
      ``submodel_report.report_sha256``.
    - Permanently preserves ``engineering_release=False`` across every upstream payload.
    """
    facade = _as_dict(facade_response, "facade_response")
    cad = _as_dict(cad_manifest, "cad_manifest")
    dfm_raw = _as_dict(dfm_audit, "dfm_audit")
    sub_raw = _as_dict(submodel_report, "submodel_report")
    phy_raw = _as_dict(physics_summary, "physics_summary")
    uq_raw = _as_dict(uq_summary, "uq_summary")

    lineage: Mapping[str, Any] = (
        facade.get("lineage_receipt")
        if facade and isinstance(facade.get("lineage_receipt"), Mapping)
        else {}
    )
    sw_summary: Mapping[str, Any] = (
        facade.get("sw_manifest_summary")
        if facade and isinstance(facade.get("sw_manifest_summary"), Mapping)
        else {}
    )
    env_summary: Mapping[str, Any] = (
        facade.get("envelope_summary")
        if facade and isinstance(facade.get("envelope_summary"), Mapping)
        else {}
    )
    cad_verdict: Mapping[str, Any] = (
        facade.get("cad_support_verdict")
        if facade and isinstance(facade.get("cad_support_verdict"), Mapping)
        else {}
    )
    t1_gate_spec: Mapping[str, Any] = (
        facade.get("t1_gate_spec")
        if facade and isinstance(facade.get("t1_gate_spec"), Mapping)
        else {}
    )

    # Unwrap submodel_readiness.injected_payload if a facade submodel_readiness wrapper was passed.
    local_submodel: dict[str, Any] | None = None
    if sub_raw is not None:
        if (
            "hotspot" not in sub_raw
            and "hotspot_stress_mpa" not in sub_raw
            and isinstance(sub_raw.get("injected_payload"), Mapping)
        ):
            local_submodel = dict(sub_raw["injected_payload"])
        else:
            local_submodel = dict(sub_raw)
    elif facade and isinstance(facade.get("submodel_readiness"), Mapping):
        inj = facade["submodel_readiness"].get("injected_payload")
        if isinstance(inj, Mapping):
            _enforce_non_release_recursive(inj, "facade_response.submodel_readiness.injected_payload")
            local_submodel = dict(inj)

    # 1) Resolve design_id
    resolved_design_id = _first_non_empty_str(
        design_id,
        cad.get("design_id") if cad else None,
        facade.get("design_id") if facade else None,
        lineage.get("design_id"),
        lineage.get("compiled_spec_name"),
        local_submodel.get("design_id") if local_submodel else None,
        phy_raw.get("design_id") if phy_raw else None,
    )
    require(resolved_design_id is not None, "Unable to resolve design_id from upstream payloads")
    assert resolved_design_id is not None

    ranked_cand = _find_ranked_candidate(facade, resolved_design_id)

    # 2) Resolve structural_graph_sha256 and check cross-module consistency
    sg_candidates = [
        ("cad_manifest", cad.get("structural_graph_sha256") if cad else None),
        ("facade_lineage", lineage.get("structural_graph_sha256")),
        ("facade_response", facade.get("structural_graph_sha256") if facade else None),
        ("sw_manifest_summary", sw_summary.get("structural_graph_sha256")),
        ("submodel_report", local_submodel.get("structural_graph_sha256") if local_submodel else None),
        ("physics_summary", phy_raw.get("structural_graph_sha256") if phy_raw else None),
    ]
    valid_sg = [(src, str(val)) for src, val in sg_candidates if _is_sha256(val)]
    if valid_sg:
        unique_sg = {val for _, val in valid_sg}
        require(
            len(unique_sg) == 1,
            f"Conflicting structural_graph_sha256 across upstream payloads: {valid_sg}",
        )
    resolved_sg = _first_sha256(
        structural_graph_sha256,
        *(val for _, val in valid_sg),
    )
    require(resolved_sg is not None, "Unable to resolve valid structural_graph_sha256 from upstream payloads")
    assert resolved_sg is not None
    if structural_graph_sha256 is not None and valid_sg:
        require(
            resolved_sg == valid_sg[0][1],
            "Explicit structural_graph_sha256 override conflicts with upstream payloads",
        )

    # 3) Resolve geometry_sha256 from cut_list_sha256 / manifest_sha256
    resolved_geo = _first_sha256(
        geometry_sha256,
        cad.get("geometry_sha256") if cad else None,
        cad.get("manifest_sha256") if cad else None,
        cad.get("cut_list_sha256") if cad else None,
        lineage.get("manifest_sha256"),
        lineage.get("cut_list_sha256"),
        sw_summary.get("manifest_sha256"),
        sw_summary.get("cut_list_sha256"),
    )
    require(
        resolved_geo is not None,
        "Unable to resolve geometry_sha256 (supply cad_manifest or lineage cut_list_sha256/manifest_sha256)",
    )
    assert resolved_geo is not None

    # 4) Resolve physics_216_summary & per-vehicle physics_sha256
    resolved_physics_summary: dict[str, Any] = dict(phy_raw) if phy_raw is not None else {}
    if isinstance(t1_gate_spec, Mapping) and is_finite_number(t1_gate_spec.get("buckling_lambda_min")):
        resolved_physics_summary.setdefault(
            "buckling_lambda_min",
            float(t1_gate_spec["buckling_lambda_min"]),
        )
    if isinstance(ranked_cand, Mapping) and isinstance(ranked_cand.get("metrics"), Mapping):
        cm = ranked_cand["metrics"]
        if is_finite_number(cm.get("lambda_cr")):
            resolved_physics_summary.setdefault("min_buckling_lambda_cr", float(cm["lambda_cr"]))
        if is_finite_number(cm.get("broadband_peak_2pct")):
            resolved_physics_summary.setdefault("broadband_z_acc_2pct", float(cm["broadband_peak_2pct"]))
            resolved_physics_summary.setdefault("broadband_y_acc_2pct", float(cm["broadband_peak_2pct"]))
        if is_finite_number(cm.get("f1_walk_hz")):
            resolved_physics_summary.setdefault("first_natural_freq_hz", float(cm["f1_walk_hz"]))

    phy_archive = (
        phy_raw.get("archive")
        if phy_raw and isinstance(phy_raw.get("archive"), Mapping)
        else {}
    )
    t1_fleet = (
        env_summary.get("t1_fleet_summary")
        if isinstance(env_summary.get("t1_fleet_summary"), Mapping)
        else {}
    )

    resolved_phy = _first_sha256(
        physics_sha256,
        phy_raw.get("physics_sha256") if phy_raw else None,
        phy_raw.get("verified_physics_sha256") if phy_raw else None,
        phy_raw.get("audit_sha256") if phy_raw else None,
        phy_archive.get("audit_sha256"),
        cad.get("physics_sha256") if cad else None,
        sw_summary.get("physics_sha256"),
        ranked_cand.get("physics_sha256") if isinstance(ranked_cand, Mapping) else None,
        ranked_cand.get("verified_physics_sha256") if isinstance(ranked_cand, Mapping) else None,
        lineage.get("physics_sha256"),
    )
    if resolved_phy is None:
        if resolved_physics_summary:
            resolved_phy = canonical_sha256(
                {
                    "design_id": resolved_design_id,
                    "structural_graph_sha256": resolved_sg,
                    "physics_summary": to_plain(resolved_physics_summary),
                    "engineering_release": False,
                }
            )
        else:
            resolved_phy = _first_sha256(
                lineage.get("t1_evidence_sha256"),
                t1_fleet.get("evidence_sha256"),
            )
    require(resolved_phy is not None, "Unable to resolve per-vehicle physics_sha256 from upstream payloads")
    assert resolved_phy is not None

    # 5) Resolve evidence_sha256 from t1_evidence_sha256 / response_sha256
    resolved_evi = _first_sha256(
        evidence_sha256,
        lineage.get("t1_evidence_sha256"),
        facade.get("response_sha256") if facade else None,
        t1_fleet.get("evidence_sha256"),
        lineage.get("evidence_sha256"),
        lineage.get("cad_readback_audit_sha256"),
        lineage.get("vision_evidence_sha256"),
        local_submodel.get("report_sha256") if local_submodel else None,
        phy_raw.get("evidence_sha256") if phy_raw else None,
        uq_raw.get("evidence_sha256") if uq_raw else None,
    )
    require(
        resolved_evi is not None,
        "Unable to resolve evidence_sha256 (supply lineage t1_evidence_sha256 or facade response_sha256)",
    )
    assert resolved_evi is not None

    # 6) Resolve structural members
    if members is not None:
        resolved_members = tuple(
            m if isinstance(m, MemberSpec) else MemberSpec.from_dict(m) for m in members
        )
    elif cad is not None:
        resolved_members = _extract_members_from_cad_manifest(cad)
    else:
        resolved_members = ()
    require(
        len(resolved_members) >= 1,
        "No structural members resolved; supply cad_manifest with parts/instances or explicit members",
    )

    # 7) Resolve topology tags & material zones
    cad_topo: Mapping[str, Any] = (
        cad.get("topology_tags")
        if cad and isinstance(cad.get("topology_tags"), Mapping)
        else {}
    )
    sw_topo: Mapping[str, Any] = (
        sw_summary.get("topology_tags")
        if isinstance(sw_summary.get("topology_tags"), Mapping)
        else {}
    )
    cand_topo: Mapping[str, Any] = (
        ranked_cand.get("topology_tags")
        if isinstance(ranked_cand, Mapping) and isinstance(ranked_cand.get("topology_tags"), Mapping)
        else {}
    )

    resolved_framing = (
        _first_non_empty_str(
            cad_topo.get("framing_mode"),
            sw_topo.get("framing_mode"),
            cad_verdict.get("framing_mode"),
            cand_topo.get("framing_mode"),
        )
        or "uniform"
    )

    resolved_web_topo: str | Mapping[str, str] = "pratt"
    for cand_wt in (
        cad_topo.get("web_topology"),
        sw_topo.get("web_topology"),
        cad_verdict.get("web_topology"),
        cand_topo.get("web_topology"),
    ):
        if isinstance(cand_wt, Mapping) and len(cand_wt) > 0:
            resolved_web_topo = {str(k): str(v) for k, v in cand_wt.items()}
            break
        if isinstance(cand_wt, str) and cand_wt.strip():
            resolved_web_topo = cand_wt.strip()
            break

    resolved_stays = (
        _first_non_empty_str(
            cad_topo.get("portal_stays"),
            sw_topo.get("portal_stays"),
            cad_verdict.get("portal_stays"),
            cand_topo.get("portal_stays"),
        )
        or "none"
    )

    resolved_mat_zones: dict[str, str] = {}
    for cand_mz in (
        cad_topo.get("material_zones"),
        sw_topo.get("material_zones"),
        cad_verdict.get("material_zones"),
        cand_topo.get("material_zones"),
    ):
        if isinstance(cand_mz, Mapping) and len(cand_mz) > 0:
            resolved_mat_zones = {str(k): str(v) for k, v in cand_mz.items()}
            break
    if not resolved_mat_zones:
        for m in resolved_members:
            resolved_mat_zones.setdefault(m.zone, m.material)

    # 8) Resolve bridge & envelope dimensions
    mem_xs = [coord for m in resolved_members for coord in (m.start_mm[0], m.end_mm[0])]
    mem_span_x = max(mem_xs) - min(mem_xs) if mem_xs else 0.0
    cad_bounds_span = None
    if cad and isinstance(cad.get("expected_bounds_mm"), Sequence) and len(cad["expected_bounds_mm"]) == 2:
        lo_b, hi_b = cad["expected_bounds_mm"]
        if len(lo_b) == 3 and len(hi_b) == 3:
            diff_x = float(hi_b[0]) - float(lo_b[0])
            if diff_x > 0.0:
                cad_bounds_span = diff_x

    resolved_span = _first_positive_float(
        span_mm,
        env_summary.get("span_mm"),
        cad_bounds_span,
        mem_span_x,
    )
    require(resolved_span is not None, "Unable to resolve positive span_mm")
    assert resolved_span is not None

    if rail_positions_mm is not None:
        resolved_rails = tuple(float(r) for r in rail_positions_mm)
    elif isinstance(env_summary.get("rail_positions_mm"), Sequence) and not isinstance(
        env_summary.get("rail_positions_mm"), (str, bytes)
    ):
        resolved_rails = tuple(float(r) for r in env_summary["rail_positions_mm"])
    else:
        g_hint = _first_positive_float(
            rail_gauge_mm,
            env_summary.get("gauge_mm"),
            env_summary.get("rail_gauge_mm"),
            min(4800.0, 0.4 * resolved_span),
        )
        assert g_hint is not None
        rail_count = max(2, int(env_summary.get("rails") or 2))
        offset_x = float(env_summary.get("offset_mm") or 0.0)
        resolved_rails = tuple(
            offset_x - 0.5 * g_hint + (k * g_hint / (rail_count - 1))
            for k in range(rail_count)
        )

    resolved_gauge = _first_positive_float(
        rail_gauge_mm,
        env_summary.get("gauge_mm"),
        env_summary.get("rail_gauge_mm"),
        max(resolved_rails) - min(resolved_rails),
    )
    require(resolved_gauge is not None, "Unable to resolve positive rail_gauge_mm")
    assert resolved_gauge is not None

    resolved_bottom_w = _first_positive_float(
        bridge_bottom_width_mm,
        env_summary.get("bottom_mm"),
        env_summary.get("bridge_bottom_width_mm"),
        max(resolved_gauge + 1600.0, 0.35 * resolved_span),
    )
    assert resolved_bottom_w is not None

    resolved_height = _first_positive_float(
        bridge_height_mm,
        env_summary.get("height_mm"),
        env_summary.get("bridge_height_mm"),
        2500.0,
    )
    assert resolved_height is not None

    resolved_headroom = _first_positive_float(
        clear_headroom_mm,
        env_summary.get("clear_headroom_mm"),
        1950.0,
    )
    assert resolved_headroom is not None

    if bridge_envelope_xy_mm is not None:
        resolved_envelope = tuple((float(p[0]), float(p[1])) for p in bridge_envelope_xy_mm)
    elif isinstance(env_summary.get("bridge_envelope_xy_mm"), Sequence) and len(env_summary["bridge_envelope_xy_mm"]) >= 3:
        resolved_envelope = tuple((float(p[0]), float(p[1])) for p in env_summary["bridge_envelope_xy_mm"])
    else:
        half_bot = 0.5 * resolved_bottom_w
        half_top = half_bot + 0.15 * resolved_bottom_w
        resolved_envelope = (
            (-half_bot, 0.0),
            (half_bot, 0.0),
            (half_top, resolved_height),
            (-half_top, resolved_height),
        )

    resolved_bridge_name = (
        _first_non_empty_str(bridge_name, env_summary.get("bridge_name"))
        or f"Bridge_{int(round(resolved_span / 1000.0))}m_Benchmark"
    )
    resolved_section_kind = _first_non_empty_str(section_kind, env_summary.get("section_kind")) or "box"

    # 9) Resolve DFM audit, splice stations, segment lengths, and insulated joints
    resolved_dfm: dict[str, Any] = dict(dfm_raw) if dfm_raw is not None else {}
    raw_splices = resolved_dfm.get("splice_stations") or ()
    resolved_splices = tuple(
        s if isinstance(s, SpliceStationSpec) else SpliceStationSpec.from_dict(s, index=idx)
        for idx, s in enumerate(raw_splices, start=1)
    )

    raw_segments = resolved_dfm.get("segment_lengths_mm")
    if isinstance(raw_segments, Sequence) and not isinstance(raw_segments, (str, bytes)) and len(raw_segments) >= 1:
        resolved_segments = tuple(float(v) for v in raw_segments)
    elif resolved_splices:
        ordered_splices = sorted(resolved_splices, key=lambda s: s.x_mm)
        resolved_segments = (
            ordered_splices[0].segment_left_mm,
            *(sp.segment_right_mm for sp in ordered_splices),
        )
    else:
        resolved_segments = (resolved_span,)

    raw_joints = (
        resolved_dfm.get("insulated_joints")
        if resolved_dfm.get("insulated_joints") is not None
        else (resolved_dfm.get("insulated_joint_checks") or ())
    )
    resolved_joints = tuple(
        j
        if isinstance(j, InsulatedJointSpec)
        else InsulatedJointSpec.from_dict(j, index=idx, node_coords_mm=node_coords_mm)
        for idx, j in enumerate(raw_joints, start=1)
    )

    # 10) Resolve operating / environmental parameters & ODD summary
    resolved_op_load = _first_positive_float(operating_load_kn, env_summary.get("operating_load_kn"), 6.0) or 6.0
    resolved_rated_cap = _first_positive_float(
        rated_capacity_kn, env_summary.get("rated_kn"), env_summary.get("rated_capacity_kn"), 10.0
    ) or 10.0
    resolved_wind_work = _first_non_negative_float(
        wind_work_pa, env_summary.get("wind_pa"), env_summary.get("wind_work_pa"), 250.0
    )
    resolved_wind_park = _first_non_negative_float(wind_park_pa, env_summary.get("wind_park_pa"), 800.0)
    resolved_slope = _first_non_negative_float(slope_pct, env_summary.get("slope_pct"), 2.0)

    if interface_lock is not None:
        resolved_if_lock = bool(interface_lock)
    elif "interface_lock" in cad_topo:
        resolved_if_lock = bool(cad_topo["interface_lock"])
    elif "interface_lock" in cad_verdict:
        resolved_if_lock = bool(cad_verdict["interface_lock"])
    else:
        resolved_if_lock = True

    merged_odd: dict[str, Any] = dict(odd_summary) if odd_summary is not None else {}
    surrogate_gov = env_summary.get("surrogate_governance")
    if isinstance(surrogate_gov, Mapping) and isinstance(surrogate_gov.get("span_range_m"), Sequence):
        merged_odd.setdefault("span_range_m", [float(x) for x in surrogate_gov["span_range_m"]])

    return DeliveryInputBundle(
        design_id=resolved_design_id,
        structural_graph_sha256=validate_sha256(resolved_sg, "structural_graph_sha256"),
        geometry_sha256=validate_sha256(resolved_geo, "geometry_sha256"),
        physics_sha256=validate_sha256(resolved_phy, "physics_sha256"),
        evidence_sha256=validate_sha256(resolved_evi, "evidence_sha256"),
        bridge_name=resolved_bridge_name,
        section_kind=resolved_section_kind,
        span_mm=resolved_span,
        rail_gauge_mm=resolved_gauge,
        rail_positions_mm=resolved_rails,
        clear_headroom_mm=resolved_headroom,
        bridge_bottom_width_mm=resolved_bottom_w,
        bridge_height_mm=resolved_height,
        bridge_envelope_xy_mm=resolved_envelope,
        framing_mode=resolved_framing,
        web_topology=resolved_web_topo,
        portal_stays=resolved_stays,
        material_zones=resolved_mat_zones,
        members=resolved_members,
        splice_stations=resolved_splices,
        segment_lengths_mm=resolved_segments,
        physics_216_summary=resolved_physics_summary,
        uq_100_summary=dict(uq_raw) if uq_raw is not None else {},
        dfm_audit=resolved_dfm,
        insulated_joints=resolved_joints,
        obstacles_xy_mm=tuple(
            tuple((float(p[0]), float(p[1])) for p in poly) for poly in obstacles_xy_mm
        ),
        local_submodel_summary=local_submodel,
        odd_summary=merged_odd,
        operating_load_kn=resolved_op_load,
        rated_capacity_kn=resolved_rated_cap,
        wind_work_pa=250.0 if resolved_wind_work is None else resolved_wind_work,
        wind_park_pa=800.0 if resolved_wind_park is None else resolved_wind_park,
        slope_pct=2.0 if resolved_slope is None else resolved_slope,
        interface_lock=resolved_if_lock,
        vendor_neutral=True,
        engineering_release=False,
    )
