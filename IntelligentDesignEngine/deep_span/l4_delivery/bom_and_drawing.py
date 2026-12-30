"""BOM / cost / reference-carbon generator and pure-Python 2D GA (SVG + ASCII DXF) renderer.

Pure Python standard library only. Permanently enforces ``engineering_release = False``,
vendor neutrality, and explicit non-EPD screening carbon disclosure.
"""

from __future__ import annotations

from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from .schema import (
    BomCostCarbonSummary,
    BomLineItem,
    DELIVERY_SCHEMA,
    DeliveryInputBundle,
    Drawing2DArtifact,
    EMBODIED_CARBON_NOTICE,
    MAX_HIGHWAY_SEGMENT_MM,
    NON_RELEASE_BANNER_EN,
    NON_RELEASE_BANNER_ZH,
    canonical_sha256,
    enforce_non_release,
    require,
    seal_payload,
    sha256_file,
    to_plain,
)


# Public engineering screening factors (NOT certified EPD, NOT vendor quotes).
# Format: material -> {family, density_kg_m3, price_cny_kg, fab_factor, carbon_kgco2e_kg}
MATERIAL_REFERENCE_TABLE: dict[str, dict[str, Any]] = {
    "Q235B": {
        "family": "steel",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 4.80,
        "fab_factor": 0.55,
        "carbon_kgco2e_kg": 2.05,
    },
    "Q355B": {
        "family": "steel",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 5.60,
        "fab_factor": 0.65,
        "carbon_kgco2e_kg": 2.15,
    },
    "Q420B": {
        "family": "steel",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 6.40,
        "fab_factor": 0.72,
        "carbon_kgco2e_kg": 2.25,
    },
    "Q460C": {
        "family": "steel",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 7.20,
        "fab_factor": 0.80,
        "carbon_kgco2e_kg": 2.35,
    },
    "Q550D": {
        "family": "steel",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 8.60,
        "fab_factor": 0.90,
        "carbon_kgco2e_kg": 2.48,
    },
    "Q690D": {
        "family": "steel",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 10.80,
        "fab_factor": 1.05,
        "carbon_kgco2e_kg": 2.65,
    },
    "304_SS": {
        "family": "stainless",
        "density_kg_m3": 7930.0,
        "price_cny_kg": 22.00,
        "fab_factor": 0.95,
        "carbon_kgco2e_kg": 5.20,
    },
    "S30408": {
        "family": "stainless",
        "density_kg_m3": 7930.0,
        "price_cny_kg": 22.00,
        "fab_factor": 0.95,
        "carbon_kgco2e_kg": 5.20,
    },
    "5052-H32": {
        "family": "aluminum",
        "density_kg_m3": 2680.0,
        "price_cny_kg": 25.00,
        "fab_factor": 0.85,
        "carbon_kgco2e_kg": 10.20,
    },
    "6061-T6": {
        "family": "aluminum",
        "density_kg_m3": 2700.0,
        "price_cny_kg": 26.50,
        "fab_factor": 0.90,
        "carbon_kgco2e_kg": 10.50,
    },
    "6082-T6": {
        "family": "aluminum",
        "density_kg_m3": 2700.0,
        "price_cny_kg": 28.00,
        "fab_factor": 0.95,
        "carbon_kgco2e_kg": 10.80,
    },
    "7075-T6": {
        "family": "aluminum",
        "density_kg_m3": 2810.0,
        "price_cny_kg": 38.00,
        "fab_factor": 1.15,
        "carbon_kgco2e_kg": 12.20,
    },
    "G10": {
        "family": "isolator",
        "density_kg_m3": 1850.0,
        "price_cny_kg": 45.00,
        "fab_factor": 0.45,
        "carbon_kgco2e_kg": 4.80,
    },
    "10.9S": {
        "family": "fastener",
        "density_kg_m3": 7850.0,
        "price_cny_kg": 18.50,
        "fab_factor": 0.25,
        "carbon_kgco2e_kg": 2.85,
    },
    "A4-80_INSULATED": {
        "family": "fastener_insulated",
        "density_kg_m3": 7900.0,
        "price_cny_kg": 42.00,
        "fab_factor": 0.30,
        "carbon_kgco2e_kg": 5.60,
    },
}

_DEFAULT_MATERIAL_INFO: dict[str, Any] = {
    "family": "steel",
    "density_kg_m3": 7850.0,
    "price_cny_kg": 6.50,
    "fab_factor": 0.75,
    "carbon_kgco2e_kg": 2.30,
}

CARBON_BASIS_LABEL: str = "reference_screening_factor_not_certified_EPD"


def safe_file_stem(design_id: str) -> str:
    """Sanitize a ``design_id`` into a deterministic filesystem-safe filename prefix."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", design_id.strip())
    cleaned = cleaned.strip("._")
    return cleaned or "l4_design"


def material_reference(material: str) -> dict[str, Any]:
    """Look up public screening density, unit price, fabrication multiplier, and carbon factor."""
    if material in MATERIAL_REFERENCE_TABLE:
        return MATERIAL_REFERENCE_TABLE[material]
    upper = material.upper()
    for key, val in MATERIAL_REFERENCE_TABLE.items():
        if key.upper() == upper:
            return val
    if any(tok in upper for tok in ("6082", "6061", "5052", "7075", "AL")):
        return MATERIAL_REFERENCE_TABLE["6082-T6"]
    if "G10" in upper or "FR4" in upper:
        return MATERIAL_REFERENCE_TABLE["G10"]
    return _DEFAULT_MATERIAL_INFO


def _estimate_bolt_set_mass_kg(bolt_spec: str) -> float:
    """Estimate mass (kg) of one bolt + nut + twin washers from metric spec like ``M20x80``."""
    match = re.search(r"M(\d+)(?:[xX*](\d+))?", bolt_spec)
    if not match:
        return 0.36
    d_mm = float(match.group(1))
    l_mm = float(match.group(2)) if match.group(2) else 4.0 * d_mm
    shank_vol_mm3 = math.pi * (0.5 * d_mm) ** 2 * l_mm
    head_nut_washers_vol_mm3 = 2.15 * (d_mm ** 3)
    return round((shank_vol_mm3 + head_nut_washers_vol_mm3) * 7850.0 * 1e-9, 4)


def _round2(val: float) -> float:
    return round(float(val), 2)


def _round4(val: float) -> float:
    return round(float(val), 4)


# ---------------------------------------------------------------------------
# 1. BOM, Cost & Reference Embodied Carbon Generation
# ---------------------------------------------------------------------------


def generate_bom_and_cost(
    bundle: DeliveryInputBundle,
    out_dir: str | Path,
) -> BomCostCarbonSummary:
    """Aggregate structural members, <=12.5 m splice hardware, and G10 joints into CSV + JSON."""
    enforce_non_release(bundle.engineering_release, "generate_bom_and_cost")
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    stem = safe_file_stem(bundle.design_id)

    # 1) Aggregate structural members deterministically by (zone, kind, material, section, rounded_len).
    member_groups: dict[tuple[str, str, str, str, float, str], dict[str, Any]] = {}
    for mem in bundle.members:
        ref = material_reference(mem.material)
        length_mm = mem.length_mm()
        len_bucket = round(length_mm, 1)
        sec_label = mem.section_label()
        if mem.mass_kg_override is not None:
            unit_mass_kg = float(mem.mass_kg_override)
        else:
            unit_mass_kg = mem.section_area_mm2() * length_mm * float(ref["density_kg_m3"]) * 1e-9
        key = (mem.zone, mem.kind, mem.material, sec_label, len_bucket, mem.section_type)
        entry = member_groups.get(key)
        if entry is None:
            member_groups[key] = {
                "zone": mem.zone,
                "kind": mem.kind,
                "material": mem.material,
                "section_label": sec_label,
                "section_type": mem.section_type,
                "unit_length_mm": len_bucket,
                "quantity": int(mem.quantity),
                "total_mass_kg": unit_mass_kg * int(mem.quantity),
                "member_ids": [mem.member_id],
            }
        else:
            entry["quantity"] += int(mem.quantity)
            entry["total_mass_kg"] += unit_mass_kg * int(mem.quantity)
            entry["member_ids"].append(mem.member_id)

    line_items: list[BomLineItem] = []
    item_no = 1

    for key in sorted(member_groups.keys()):
        grp = member_groups[key]
        ref = material_reference(grp["material"])
        qty = int(grp["quantity"])
        total_mass = float(grp["total_mass_kg"])
        unit_mass = total_mass / qty
        unit_price = float(ref["price_cny_kg"])
        mat_cost = total_mass * unit_price
        fab_factor = float(ref["fab_factor"])
        box_ndt_surcharge = (0.25 * mat_cost + 0.18 * grp["unit_length_mm"] * qty) if grp["section_type"] == "BOX" else 0.0
        fab_cost = mat_cost * fab_factor + box_ndt_surcharge
        carbon_factor = float(ref["carbon_kgco2e_kg"])
        embodied_carbon = total_mass * carbon_factor

        sec_slug = re.sub(r"[^A-Za-z0-9]+", "_", grp["section_label"]).strip("_").upper()
        part_code = f"MEM-{grp['zone'].upper()}-{grp['material'].upper()}-{sec_slug}-{int(round(grp['unit_length_mm']))}"
        line_items.append(
            BomLineItem(
                item_no=item_no,
                part_code=part_code,
                category="structural_member",
                description=f"{grp['zone']} {grp['kind']} ({grp['section_label']})",
                zone=grp["zone"],
                material=grp["material"],
                specification=grp["section_label"],
                unit_length_mm=_round2(grp["unit_length_mm"]),
                quantity=qty,
                unit_mass_kg=_round4(unit_mass),
                total_mass_kg=_round4(total_mass),
                unit_price_cny_per_kg=_round2(unit_price),
                material_cost_cny=_round2(mat_cost),
                fabrication_cost_cny=_round2(fab_cost),
                line_total_cost_cny=_round2(mat_cost + fab_cost),
                carbon_factor_kgco2e_per_kg=_round4(carbon_factor),
                embodied_carbon_kgco2e=_round2(embodied_carbon),
                carbon_basis_label=CARBON_BASIS_LABEL,
                notes=f"members={','.join(sorted(grp['member_ids'])[:6])}",
                engineering_release=False,
            )
        )
        item_no += 1

    # 2) Aggregate <= 12.5 m highway-transport splice flanges and high-strength bolts.
    for sp in sorted(bundle.splice_stations, key=lambda s: (s.x_mm, s.station_id)):
        f_mat = sp.flange_material
        f_ref = material_reference(f_mat)
        fh, fw, ft = sp.flange_dims_mm
        # Mating flange pair: 2 plates per splice flange connection.
        flange_qty = 2 * int(sp.flange_count)
        flange_unit_mass = fh * fw * ft * float(f_ref["density_kg_m3"]) * 1e-9
        flange_total_mass = flange_unit_mass * flange_qty
        flange_price = float(f_ref["price_cny_kg"])
        flange_mat_cost = flange_total_mass * flange_price
        # End-plate CNC drilling + flatness milling + UT inspection multiplier.
        flange_fab_cost = flange_mat_cost * 0.95 + flange_qty * 45.0
        flange_carbon = flange_total_mass * float(f_ref["carbon_kgco2e_kg"])
        seg_ok = max(sp.segment_left_mm, sp.segment_right_mm) <= MAX_HIGHWAY_SEGMENT_MM + 1e-6

        line_items.append(
            BomLineItem(
                item_no=item_no,
                part_code=f"SPLICE-FLG-{sp.station_id.upper()}",
                category="transport_splice_flange",
                description=f"Highway transport splice end-plate flange @ {sp.station_id} (X={sp.x_mm:.0f} mm)",
                zone="transport_splice",
                material=f_mat,
                specification=f"Plate {fh:g}x{fw:g}x{ft:g}",
                unit_length_mm=_round2(fh),
                quantity=flange_qty,
                unit_mass_kg=_round4(flange_unit_mass),
                total_mass_kg=_round4(flange_total_mass),
                unit_price_cny_per_kg=_round2(flange_price),
                material_cost_cny=_round2(flange_mat_cost),
                fabrication_cost_cny=_round2(flange_fab_cost),
                line_total_cost_cny=_round2(flange_mat_cost + flange_fab_cost),
                carbon_factor_kgco2e_per_kg=_round4(float(f_ref["carbon_kgco2e_kg"])),
                embodied_carbon_kgco2e=_round2(flange_carbon),
                carbon_basis_label=CARBON_BASIS_LABEL,
                notes=(
                    f"seg_L={sp.segment_left_mm:.0f}mm,seg_R={sp.segment_right_mm:.0f}mm,"
                    f"<=12.5m:{'PASS' if seg_ok else 'EXCEED'}"
                ),
                engineering_release=False,
            )
        )
        item_no += 1

        b_ref = material_reference(sp.bolt_grade)
        bolt_qty = int(sp.flange_count) * int(sp.bolts_per_flange)
        bolt_unit_mass = _estimate_bolt_set_mass_kg(sp.bolt_spec)
        bolt_total_mass = bolt_unit_mass * bolt_qty
        bolt_price = float(b_ref["price_cny_kg"])
        bolt_mat_cost = bolt_total_mass * bolt_price
        bolt_fab_cost = bolt_mat_cost * float(b_ref["fab_factor"]) + bolt_qty * 4.5
        bolt_carbon = bolt_total_mass * float(b_ref["carbon_kgco2e_kg"])

        line_items.append(
            BomLineItem(
                item_no=item_no,
                part_code=f"SPLICE-BLT-{sp.station_id.upper()}",
                category="transport_splice_bolt",
                description=f"High-strength splice bolt assembly @ {sp.station_id} ({sp.bolt_grade} {sp.bolt_spec})",
                zone="transport_splice",
                material=sp.bolt_grade,
                specification=f"{sp.bolt_grade} {sp.bolt_spec} (bolt+nut+2W)",
                unit_length_mm=80.0,
                quantity=bolt_qty,
                unit_mass_kg=_round4(bolt_unit_mass),
                total_mass_kg=_round4(bolt_total_mass),
                unit_price_cny_per_kg=_round2(bolt_price),
                material_cost_cny=_round2(bolt_mat_cost),
                fabrication_cost_cny=_round2(bolt_fab_cost),
                line_total_cost_cny=_round2(bolt_mat_cost + bolt_fab_cost),
                carbon_factor_kgco2e_per_kg=_round4(float(b_ref["carbon_kgco2e_kg"])),
                embodied_carbon_kgco2e=_round2(bolt_carbon),
                carbon_basis_label=CARBON_BASIS_LABEL,
                notes=f"M_ratio={sp.moment_ratio_vs_peak:.3f}",
                engineering_release=False,
            )
        )
        item_no += 1

    # 3) Aggregate dissimilar-material G10 insulating joints (G10 pad + Al adapter + insulated sleeves/bolts).
    for jt in sorted(bundle.insulated_joints, key=lambda j: (j.joint_id, j.node_id)):
        g10_ref = material_reference("G10")
        gt, gh, gw = jt.g10_pad_mm
        g10_mass = gt * gh * gw * float(g10_ref["density_kg_m3"]) * 1e-9
        g10_mat_cost = g10_mass * float(g10_ref["price_cny_kg"])
        g10_fab_cost = g10_mat_cost * float(g10_ref["fab_factor"]) + 35.0
        g10_carbon = g10_mass * float(g10_ref["carbon_kgco2e_kg"])

        line_items.append(
            BomLineItem(
                item_no=item_no,
                part_code=f"ISO-G10-{jt.joint_id.upper()}",
                category="insulated_joint_g10",
                description=f"G10 galvanic isolation pad @ {jt.joint_id} ({jt.material_a}/{jt.material_b})",
                zone="galvanic_isolation",
                material="G10",
                specification=f"G10 Pad {gt:g}x{gh:g}x{gw:g}",
                unit_length_mm=_round2(gh),
                quantity=1,
                unit_mass_kg=_round4(g10_mass),
                total_mass_kg=_round4(g10_mass),
                unit_price_cny_per_kg=_round2(float(g10_ref["price_cny_kg"])),
                material_cost_cny=_round2(g10_mat_cost),
                fabrication_cost_cny=_round2(g10_fab_cost),
                line_total_cost_cny=_round2(g10_mat_cost + g10_fab_cost),
                carbon_factor_kgco2e_per_kg=_round4(float(g10_ref["carbon_kgco2e_kg"])),
                embodied_carbon_kgco2e=_round2(g10_carbon),
                carbon_basis_label=CARBON_BASIS_LABEL,
                notes=jt.shop_callout,
                engineering_release=False,
            )
        )
        item_no += 1

        adp_mat = jt.material_b if material_reference(jt.material_b)["family"] == "aluminum" else jt.material_a
        adp_ref = material_reference(adp_mat)
        at, ah, aw = jt.adapter_plate_mm
        adp_mass = at * ah * aw * float(adp_ref["density_kg_m3"]) * 1e-9
        adp_mat_cost = adp_mass * float(adp_ref["price_cny_kg"])
        adp_fab_cost = adp_mat_cost * float(adp_ref["fab_factor"]) + 55.0
        adp_carbon = adp_mass * float(adp_ref["carbon_kgco2e_kg"])

        line_items.append(
            BomLineItem(
                item_no=item_no,
                part_code=f"ISO-ADP-{jt.joint_id.upper()}",
                category="insulated_joint_adapter",
                description=f"Transition adapter plate @ {jt.joint_id} ({adp_mat})",
                zone="galvanic_isolation",
                material=adp_mat,
                specification=f"Plate {at:g}x{ah:g}x{aw:g}",
                unit_length_mm=_round2(ah),
                quantity=1,
                unit_mass_kg=_round4(adp_mass),
                total_mass_kg=_round4(adp_mass),
                unit_price_cny_per_kg=_round2(float(adp_ref["price_cny_kg"])),
                material_cost_cny=_round2(adp_mat_cost),
                fabrication_cost_cny=_round2(adp_fab_cost),
                line_total_cost_cny=_round2(adp_mat_cost + adp_fab_cost),
                carbon_factor_kgco2e_per_kg=_round4(float(adp_ref["carbon_kgco2e_kg"])),
                embodied_carbon_kgco2e=_round2(adp_carbon),
                carbon_basis_label=CARBON_BASIS_LABEL,
                notes=f"clearance={jt.end_plate_clearance_mm:g}mm",
                engineering_release=False,
            )
        )
        item_no += 1

        ib_ref = material_reference("A4-80_INSULATED")
        ib_qty = int(jt.bolt_sets)
        ib_unit_mass = 0.14
        ib_total_mass = ib_unit_mass * ib_qty
        ib_mat_cost = ib_total_mass * float(ib_ref["price_cny_kg"])
        ib_fab_cost = ib_mat_cost * float(ib_ref["fab_factor"]) + ib_qty * 18.0
        ib_carbon = ib_total_mass * float(ib_ref["carbon_kgco2e_kg"])

        line_items.append(
            BomLineItem(
                item_no=item_no,
                part_code=f"ISO-BLT-{jt.joint_id.upper()}",
                category="insulated_joint_bolt",
                description=f"M12 insulated sleeve + bushing + stainless bolt set @ {jt.joint_id}",
                zone="galvanic_isolation",
                material="A4-80_INSULATED",
                specification="M12 insulated sleeve + PTFE washer + A4-80 bolt",
                unit_length_mm=65.0,
                quantity=ib_qty,
                unit_mass_kg=_round4(ib_unit_mass),
                total_mass_kg=_round4(ib_total_mass),
                unit_price_cny_per_kg=_round2(float(ib_ref["price_cny_kg"])),
                material_cost_cny=_round2(ib_mat_cost),
                fabrication_cost_cny=_round2(ib_fab_cost),
                line_total_cost_cny=_round2(ib_mat_cost + ib_fab_cost),
                carbon_factor_kgco2e_per_kg=_round4(float(ib_ref["carbon_kgco2e_kg"])),
                embodied_carbon_kgco2e=_round2(ib_carbon),
                carbon_basis_label=CARBON_BASIS_LABEL,
                notes=f"pitch={jt.bolt_pitch_mm:g}mm,verified={jt.insulated_verified}",
                engineering_release=False,
            )
        )
        item_no += 1

    # 4) Aggregate totals by category and material.
    mass_by_material: dict[str, float] = defaultdict(float)
    mass_by_category: dict[str, float] = defaultdict(float)
    cost_by_category: dict[str, float] = defaultdict(float)
    carbon_by_material: dict[str, float] = defaultdict(float)

    total_member_mass = 0.0
    total_splice_mass = 0.0
    total_insul_mass = 0.0
    material_cost_cny = 0.0
    fabrication_cost_cny = 0.0
    total_carbon = 0.0

    for item in line_items:
        mass_by_material[item.material] += item.total_mass_kg
        mass_by_category[item.category] += item.total_mass_kg
        cost_by_category[item.category] += item.line_total_cost_cny
        carbon_by_material[item.material] += item.embodied_carbon_kgco2e
        material_cost_cny += item.material_cost_cny
        fabrication_cost_cny += item.fabrication_cost_cny
        total_carbon += item.embodied_carbon_kgco2e
        if item.category == "structural_member":
            total_member_mass += item.total_mass_kg
        elif item.category.startswith("transport_splice"):
            total_splice_mass += item.total_mass_kg
        elif item.category.startswith("insulated_joint"):
            total_insul_mass += item.total_mass_kg

    total_mass_kg = total_member_mass + total_splice_mass + total_insul_mass

    # Highway segmented transport screening model (standard <=12.5 m 13 m flatbed haul).
    seg_count = max(1, len(bundle.segment_lengths_mm))
    max_seg_mm = max(bundle.segment_lengths_mm)
    oversize_penalty = 8500.0 if max_seg_mm > MAX_HIGHWAY_SEGMENT_MM + 1e-6 else 0.0
    transport_cost_cny = _round2(seg_count * 2600.0 + (total_mass_kg / 1000.0) * 320.0 + oversize_penalty)
    cost_by_category["highway_transport_logistics"] = transport_cost_cny
    total_estimated_cost_cny = _round2(material_cost_cny + fabrication_cost_cny + transport_cost_cny)

    # 5) Write itemized BOM CSV (clean DictReader-compatible UTF-8 table with explicit engineering_release=false).
    csv_path = out_path / f"{stem}_bom.csv"
    csv_columns = (
        "item_no",
        "part_code",
        "category",
        "description",
        "zone",
        "material",
        "specification",
        "unit_length_mm",
        "quantity",
        "unit_mass_kg",
        "total_mass_kg",
        "unit_price_cny_per_kg",
        "material_cost_cny",
        "fabrication_cost_cny",
        "line_total_cost_cny",
        "carbon_factor_kgco2e_per_kg",
        "embodied_carbon_kgco2e",
        "carbon_basis_label",
        "notes",
        "design_id",
        "structural_graph_sha256",
        "engineering_release",
    )
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=csv_columns)
        writer.writeheader()
        for item in line_items:
            row = item.to_dict()
            row["design_id"] = bundle.design_id
            row["structural_graph_sha256"] = bundle.structural_graph_sha256
            row["engineering_release"] = "false"
            writer.writerow({k: row[k] for k in csv_columns})
    csv_sha = sha256_file(csv_path)

    # 6) Build canonical JSON payload and seal deterministically without self-hash cycle.
    json_path = out_path / f"{stem}_bom.json"
    summary_payload: dict[str, Any] = {
        "schema": DELIVERY_SCHEMA,
        "design_id": bundle.design_id,
        "structural_graph_sha256": bundle.structural_graph_sha256,
        "geometry_sha256": bundle.geometry_sha256,
        "physics_sha256": bundle.physics_sha256,
        "evidence_sha256": bundle.evidence_sha256,
        "provenance_sha256": bundle.provenance_sha256,
        "line_items": [item.to_dict() for item in line_items],
        "total_line_count": len(line_items),
        "total_member_mass_kg": _round4(total_member_mass),
        "total_splice_hardware_mass_kg": _round4(total_splice_mass),
        "total_insulation_joint_mass_kg": _round4(total_insul_mass),
        "total_mass_kg": _round4(total_mass_kg),
        "mass_by_material_kg": {k: _round4(v) for k, v in sorted(mass_by_material.items())},
        "mass_by_category_kg": {k: _round4(v) for k, v in sorted(mass_by_category.items())},
        "material_cost_cny": _round2(material_cost_cny),
        "fabrication_cost_cny": _round2(fabrication_cost_cny),
        "transport_cost_cny": transport_cost_cny,
        "total_estimated_cost_cny": total_estimated_cost_cny,
        "cost_by_category_cny": {k: _round2(v) for k, v in sorted(cost_by_category.items())},
        "total_embodied_carbon_kgco2e": _round2(total_carbon),
        "carbon_by_material_kgco2e": {k: _round2(v) for k, v in sorted(carbon_by_material.items())},
        "carbon_methodology_notice": EMBODIED_CARBON_NOTICE,
        "transport_segment_count": seg_count,
        "max_segment_length_mm": _round2(max_seg_mm),
        "csv_path": csv_path.name,
        "json_path": json_path.name,
        "csv_sha256": csv_sha,
        "vendor_neutral": True,
        "engineering_release": False,
        "non_release_banner": NON_RELEASE_BANNER_ZH,
    }
    summary_sha = seal_payload(summary_payload, exclude_keys=("summary_sha256", "json_sha256"))
    summary_payload["summary_sha256"] = summary_sha
    json_path.write_text(
        json.dumps(summary_payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    json_sha = sha256_file(json_path)

    return BomCostCarbonSummary(
        design_id=bundle.design_id,
        structural_graph_sha256=bundle.structural_graph_sha256,
        geometry_sha256=bundle.geometry_sha256,
        physics_sha256=bundle.physics_sha256,
        evidence_sha256=bundle.evidence_sha256,
        provenance_sha256=bundle.provenance_sha256,
        line_items=tuple(line_items),
        total_line_count=len(line_items),
        total_member_mass_kg=_round4(total_member_mass),
        total_splice_hardware_mass_kg=_round4(total_splice_mass),
        total_insulation_joint_mass_kg=_round4(total_insul_mass),
        total_mass_kg=_round4(total_mass_kg),
        mass_by_material_kg={k: _round4(v) for k, v in sorted(mass_by_material.items())},
        mass_by_category_kg={k: _round4(v) for k, v in sorted(mass_by_category.items())},
        material_cost_cny=_round2(material_cost_cny),
        fabrication_cost_cny=_round2(fabrication_cost_cny),
        transport_cost_cny=transport_cost_cny,
        total_estimated_cost_cny=total_estimated_cost_cny,
        cost_by_category_cny={k: _round2(v) for k, v in sorted(cost_by_category.items())},
        total_embodied_carbon_kgco2e=_round2(total_carbon),
        carbon_by_material_kgco2e={k: _round2(v) for k, v in sorted(carbon_by_material.items())},
        carbon_methodology_notice=EMBODIED_CARBON_NOTICE,
        transport_segment_count=seg_count,
        max_segment_length_mm=_round2(max_seg_mm),
        csv_path=str(csv_path),
        json_path=str(json_path),
        csv_sha256=csv_sha,
        json_sha256=json_sha,
        summary_sha256=summary_sha,
        vendor_neutral=True,
        engineering_release=False,
    )


# ---------------------------------------------------------------------------
# 2. Pure-Python 2D General Arrangement (Orthographic SVG + ASCII DXF)
# ---------------------------------------------------------------------------


def _member_svg_style(material: str, zone: str) -> tuple[str, float]:
    """Return (hex_stroke_color, stroke_width) for clean blueprint legibility."""
    fam = material_reference(material)["family"]
    if fam == "aluminum":
        return ("#0d9488", 2.0)  # Teal for aluminum alloy zones
    if "Q460" in material.upper() or "Q690" in material.upper() or "Q550" in material.upper():
        return ("#1d4ed8", 2.4)  # Deep cobalt for high-strength steel
    if "deck" in zone.lower():
        return ("#64748b", 1.4)  # Slate for deck/walkway
    return ("#0f172a", 2.1)      # Charcoal steel default


def _member_dxf_layer(material: str) -> str:
    fam = material_reference(material)["family"]
    return "MEMBERS_ALUMINUM" if fam == "aluminum" else "MEMBERS_STEEL"


class _AsciiDxfWriter:
    """Minimal zero-dependency standard ASCII DXF (AC1009 / R12) builder."""

    def __init__(self) -> None:
        self._entities: list[str] = []
        self._min_x = math.inf
        self._min_y = math.inf
        self._max_x = -math.inf
        self._max_y = -math.inf
        self.entity_count = 0

    def _track(self, x: float, y: float) -> None:
        self._min_x = min(self._min_x, x)
        self._min_y = min(self._min_y, y)
        self._max_x = max(self._max_x, x)
        self._max_y = max(self._max_y, y)

    def add_line(self, layer: str, x1: float, y1: float, x2: float, y2: float) -> None:
        self._track(x1, y1)
        self._track(x2, y2)
        self._entities.append(
            f"0\nLINE\n8\n{layer}\n"
            f"10\n{x1:.3f}\n20\n{y1:.3f}\n30\n0.000\n"
            f"11\n{x2:.3f}\n21\n{y2:.3f}\n31\n0.000\n"
        )
        self.entity_count += 1

    def add_polyline_closed(self, layer: str, pts: tuple[tuple[float, float], ...]) -> None:
        if len(pts) < 2:
            return
        for a, b in zip(pts, pts[1:] + pts[:1]):
            self.add_line(layer, a[0], a[1], b[0], b[1])

    def add_circle(self, layer: str, cx: float, cy: float, radius: float) -> None:
        self._track(cx - radius, cy - radius)
        self._track(cx + radius, cy + radius)
        self._entities.append(
            f"0\nCIRCLE\n8\n{layer}\n"
            f"10\n{cx:.3f}\n20\n{cy:.3f}\n30\n0.000\n"
            f"40\n{radius:.3f}\n"
        )
        self.entity_count += 1

    def add_text(self, layer: str, x: float, y: float, height: float, text: str, *, anchor="start") -> None:
        clean = " ".join(text.splitlines()).strip().replace("—", "-").replace("–", "-")
        # AC1009 readers otherwise interpret UTF-8 bytes as the active ANSI code page.
        units = clean.encode("utf-16-le")
        encoded = "".join(chr(cp) if 32 <= cp < 127 else f"\\U+{cp:04X}"
                          for cp in (int.from_bytes(units[i:i+2], "little") for i in range(0, len(units), 2)))
        halign = {"start": 0, "middle": 1, "end": 2}[anchor]
        width = max(1, len(clean)) * height * 1.1
        left = x - width * halign / 2
        self._track(left, y)
        self._track(left + width, y + height)
        align = f"72\n{halign}\n11\n{x:.3f}\n21\n{y:.3f}\n31\n0.000\n" if halign else ""
        self._entities.append(
            f"0\nTEXT\n8\n{layer}\n"
            f"10\n{x:.3f}\n20\n{y:.3f}\n30\n0.000\n"
            f"40\n{height:.3f}\n1\n{encoded}\n{align}"
        )
        self.entity_count += 1

    def add_dimension_horizontal(
        self,
        layer: str,
        x1: float,
        x2: float,
        y_ref: float,
        y_dim: float,
        label: str,
        text_h: float,
    ) -> None:
        self.add_line(layer, x1, y_ref, x1, y_dim)
        self.add_line(layer, x2, y_ref, x2, y_dim)
        self.add_line(layer, x1, y_dim, x2, y_dim)
        tick = text_h * 0.45
        self.add_line(layer, x1 - tick, y_dim - tick, x1 + tick, y_dim + tick)
        self.add_line(layer, x2 - tick, y_dim - tick, x2 + tick, y_dim + tick)
        size = min(text_h, .93 * abs(x2 - x1) / max(1, len(label)))
        self.add_text(layer, 0.5 * (x1 + x2), y_dim + text_h * 0.35, size, label, anchor="middle")

    def add_dimension_vertical(
        self,
        layer: str,
        y1: float,
        y2: float,
        x_ref: float,
        x_dim: float,
        label: str,
        text_h: float,
    ) -> None:
        self.add_line(layer, x_ref, y1, x_dim, y1)
        self.add_line(layer, x_ref, y2, x_dim, y2)
        self.add_line(layer, x_dim, y1, x_dim, y2)
        tick = text_h * 0.45
        self.add_line(layer, x_dim - tick, y1 - tick, x_dim + tick, y1 + tick)
        self.add_line(layer, x_dim - tick, y2 - tick, x_dim + tick, y2 + tick)
        ym = 0.5 * (y1 + y2) - 0.35 * text_h
        self.add_text(layer, x_dim + text_h * 0.4, ym, text_h, label)

    def add_section_detail(self, bundle: DeliveryInputBundle) -> None:
        """1:1 A–A below the existing views. Only translation is allowed in model space."""
        ring = bundle.bridge_envelope_xy_mm
        lo, hi = min(x for x, _ in ring), max(x for x, _ in ring)
        bottom, top = min(y for _, y in ring), max(y for _, y in ring)
        mid = (hi + lo) / 2
        span = bundle.span_mm
        h = max(115., min(250., max(span, hi-lo) / 145.))
        upper = max(y for curve in (ring, *bundle.obstacles_xy_mm) for _, y in curve)
        lower = min(y for curve in (ring, *bundle.obstacles_xy_mm) for _, y in curve)
        shift = self._min_y - upper - 14*h
        left, right = mid - span/2, mid + span/2
        seats = sorted(bundle.rail_positions_mm)

        def length(v):
            return f"{v:.3f}".rstrip("0").rstrip(".")

        self.add_text("SECTION_AA", min(lo, left), upper + shift + 9*h, h*1.35,
                      "SECTION A-A   /   SOFFIT AND TRACKS   /   1:1   /   mm")
        self.add_polyline_closed("SECTION_AA", tuple((x, y+shift) for x, y in ring))
        for cell in bundle.odd_summary.get("interior_voids_mm", ()):
            self.add_polyline_closed("SECTION_VOIDS", tuple((x, y+shift) for x, y in cell))
        for shape in bundle.obstacles_xy_mm:
            self.add_polyline_closed("SECTION_OBSTACLES", tuple((x, y+shift) for x, y in shape))
        for i, x in enumerate(seats, 1):
            y = bottom + shift
            self.add_circle("SECTION_RAILS", x, y, h*.53)
            self.add_line("SECTION_RAILS", x-h, y, x+h, y)
            self.add_text("SECTION_RAILS", x+h*.65, lower+shift-1.6*h, h*.8, f"R{i}")
        self.add_dimension_horizontal("DIM_SPAN", left, right, top+shift, upper+shift+5*h,
                                      f"SPAN = {length(span)} mm", h)
        if not math.isclose(hi-lo, span, abs_tol=.01):
            self.add_dimension_horizontal("DIM_WIDTH", lo, hi, top+shift, upper+shift+2*h,
                                          f"WIDTH = {length(hi-lo)} mm", h)
        self.add_dimension_vertical("DIM_HEIGHT", bottom+shift, top+shift, hi, max(hi, right)+3*h,
                                    f"HEIGHT = {length(top-bottom)} mm", h)
        self.add_dimension_horizontal("DIM_GAUGE", seats[0], seats[-1], bottom+shift, lower+shift-6*h,
                                      f"GAUGE = {length(seats[-1]-seats[0])} mm", h)
        if len(seats) > 2:
            for a, b in zip(seats, seats[1:]):
                label = length(b-a)
                self.add_dimension_horizontal("DIM_TRACK_PITCH", a, b, bottom+shift, lower+shift-3.5*h,
                                              label, min(.8*h, (b-a)/(len(label)+1)))
        x0 = min(lo, left)
        x2 = max(hi, right, x0 + 83*h)
        x1 = x0 + .56*(x2-x0)
        y = lower + shift - 15*h
        self.add_polyline_closed("TITLE_BLOCK", ((x0, y), (x2, y), (x2, y+6*h), (x0, y+6*h)))
        self.add_line("TITLE_BLOCK", x1, y, x1, y+6*h)
        for offset in (2, 4):
            self.add_line("TITLE_BLOCK", x0, y+offset*h, x2, y+offset*h)
        fields = (("BRIDGE INSPECTION VEHICLE   /   A-A", "L4   /   SECTION DETAIL   /   mm"),
                  (safe_file_stem(bundle.design_id), "GEOM  " + bundle.geometry_sha256[:16]),
                  ("RESEARCH ONLY   /   NO FABRICATION", "engineering_release: false"))
        for i, row in enumerate(fields):
            for x, end, label in zip((x0, x1), (x1, x2), row):
                size = min(.94*h, (end-x-2*h)/max(1, len(label)))
                self.add_text("NON_RELEASE_NOTICE" if i == 2 else "TITLE_BLOCK",
                              x+h, y+(4.56-2*i)*h, size, label)

    def render(self) -> str:
        extmin_x = 0.0 if not math.isfinite(self._min_x) else self._min_x
        extmin_y = 0.0 if not math.isfinite(self._min_y) else self._min_y
        extmax_x = 1000.0 if not math.isfinite(self._max_x) else self._max_x
        extmax_y = 1000.0 if not math.isfinite(self._max_y) else self._max_y

        layers = (
            ("0", 7),
            ("BRIDGE_ENVELOPE", 8),
            ("OBSTACLES", 1),
            ("MEMBERS_STEEL", 5),
            ("MEMBERS_ALUMINUM", 4),
            ("SPLICE_STATIONS", 6),
            ("INSULATED_JOINTS", 3),
            ("DIMENSIONS", 2),
            ("DIM_SPAN", 2), ("DIM_HEIGHT", 2), ("DIM_GAUGE", 2),
            ("DIM_WIDTH", 2), ("DIM_TRACK_PITCH", 3),
            ("SECTION_AA", 7), ("SECTION_RAILS", 4), ("SECTION_OBSTACLES", 1), ("SECTION_VOIDS", 8),
            ("TITLE_BLOCK", 7),
            ("NON_RELEASE_NOTICE", 1),
        )
        parts: list[str] = [
            "0\nSECTION\n2\nHEADER\n",
            "9\n$ACADVER\n1\nAC1009\n",
            "9\n$INSUNITS\n70\n4\n",
            f"9\n$EXTMIN\n10\n{extmin_x:.3f}\n20\n{extmin_y:.3f}\n30\n0.000\n",
            f"9\n$EXTMAX\n10\n{extmax_x:.3f}\n20\n{extmax_y:.3f}\n30\n0.000\n",
            "0\nENDSEC\n",
            "0\nSECTION\n2\nTABLES\n",
            "0\nTABLE\n2\nLTYPE\n70\n1\n",
            "0\nLTYPE\n2\nCONTINUOUS\n70\n0\n3\nSolid line\n72\n65\n73\n0\n40\n0.0\n",
            "0\nENDTAB\n",
            f"0\nTABLE\n2\nLAYER\n70\n{len(layers)}\n",
        ]
        for lname, aci in layers:
            parts.append(
                f"0\nLAYER\n2\n{lname}\n70\n0\n62\n{aci}\n6\nCONTINUOUS\n"
            )
        parts.extend(
            [
                "0\nENDTAB\n",
                "0\nENDSEC\n",
                "0\nSECTION\n2\nENTITIES\n",
                "".join(self._entities),
                "0\nENDSEC\n",
                "0\nEOF\n",
            ]
        )
        return "".join(parts)


def _compute_bounds_3d(bundle: DeliveryInputBundle) -> tuple[float, float, float, float, float, float]:
    xs: list[float] = [pt[0] for pt in bundle.bridge_envelope_xy_mm]
    ys: list[float] = [pt[1] for pt in bundle.bridge_envelope_xy_mm]
    zs: list[float] = []
    for obs in bundle.obstacles_xy_mm:
        for pt in obs:
            xs.append(pt[0])
            ys.append(pt[1])
    for r in bundle.rail_positions_mm:
        xs.append(r)
    for m in bundle.members:
        xs.extend((m.start_mm[0], m.end_mm[0]))
        ys.extend((m.start_mm[1], m.end_mm[1]))
        zs.extend((m.start_mm[2], m.end_mm[2]))
    for sp in bundle.splice_stations:
        xs.append(sp.x_mm)
    for jt in bundle.insulated_joints:
        xs.append(jt.x_mm)
        ys.append(jt.y_mm)
        zs.append(jt.z_mm)
    z_min = min(zs) if zs else -1000.0
    z_max = max(zs) if zs else 1000.0
    if abs(z_max - z_min) < 100.0:
        z_min -= 500.0
        z_max += 500.0
    return (min(xs), max(xs), min(ys), max(ys), z_min, z_max)


def _segment_boundaries(x_min_mem: float, x_max_mem: float, bundle: DeliveryInputBundle) -> list[float]:
    stations = sorted(sp.x_mm for sp in bundle.splice_stations)
    if stations:
        return [x_min_mem, *stations, x_max_mem]
    # Fallback using segment_lengths_mm starting at x_min_mem.
    out = [x_min_mem]
    acc = x_min_mem
    for seg in bundle.segment_lengths_mm:
        acc += seg
        out.append(acc)
    return out


def generate_2d_general_arrangement(
    bundle: DeliveryInputBundle,
    out_dir: str | Path,
) -> Drawing2DArtifact:
    """Project 3D members, splices, G10 joints, bridge envelope, and key dimensions into SVG + ASCII DXF."""
    enforce_non_release(bundle.engineering_release, "generate_2d_general_arrangement")
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    stem = safe_file_stem(bundle.design_id)

    x_min, x_max, y_min, y_max, z_min, z_max = _compute_bounds_3d(bundle)
    mem_xs = [v for m in bundle.members for v in (m.start_mm[0], m.end_mm[0])]
    mem_ys = [v for m in bundle.members for v in (m.start_mm[1], m.end_mm[1])]
    mem_x_min, mem_x_max = min(mem_xs), max(mem_xs)
    mem_y_min, mem_y_max = min(mem_ys), max(mem_ys)
    seg_bounds = _segment_boundaries(mem_x_min, mem_x_max, bundle)

    span_w = max(x_max - x_min, 1000.0)
    elev_h = max(y_max - y_min, 1000.0)
    plan_d = max(z_max - z_min, 1000.0)

    short_graph_hash = bundle.structural_graph_sha256[:12]
    short_phys_hash = bundle.physics_sha256[:12]
    title_block_fields = {
        "title": "Bridge Inspection Vehicle — 2D General Arrangement (Research Verification)",
        "design_id": bundle.design_id,
        "bridge_name": bundle.bridge_name,
        "structural_graph_sha256_short": short_graph_hash,
        "physics_sha256_short": short_phys_hash,
        "topology": f"{bundle.framing_mode} / {bundle.web_topology} / {bundle.portal_stays}",
        "units": "mm",
        "projection": "Orthographic Front(X-Y) + Plan(X-Z) + End(Z-Y)",
        "vendor_neutral": "true (generic reference)",
        "engineering_release": "false",
    }

    key_dimensions_mm: dict[str, Any] = {
        "total_span_mm": _round2(bundle.span_mm),
        "rail_gauge_mm": _round2(bundle.rail_gauge_mm),
        "clear_headroom_mm": _round2(bundle.clear_headroom_mm),
        "segment_lengths_mm": [_round2(s) for s in bundle.segment_lengths_mm],
        "bridge_bottom_width_mm": _round2(bundle.bridge_bottom_width_mm),
        "bridge_height_mm": _round2(bundle.bridge_height_mm),
        "z_depth_mm": _round2(z_max - z_min),
        "total_height_mm": _round2(mem_y_max - mem_y_min),
    }

    # ------------------------------------------------------------------
    # A) Build Editable Vector SVG (1600 x 1120 blueprint sheet)
    # ------------------------------------------------------------------
    sheet_w, sheet_h = 1600.0, 1120.0
    # Viewport rectangles on sheet:
    # Front (X-Y): top-left  (x=60..1120, y=90..610)
    # Plan  (X-Z): bot-left  (x=60..1120, y=660..1040)
    # End   (Z-Y): top-right (x=1160..1540, y=90..610)
    # Title Block: bot-right (x=1160..1540, y=660..1040)
    front_box = (80.0, 125.0, 1020.0, 460.0)   # x0, y0, w, h
    plan_box = (80.0, 685.0, 1020.0, 310.0)
    end_box = (1175.0, 125.0, 355.0, 460.0)

    # Use a unified scale across X, Y, Z so all three orthographic views are true-to-scale!
    scale_front_x = (front_box[2] - 120.0) / span_w
    scale_front_y = (front_box[3] - 130.0) / elev_h
    scale_plan_z = (plan_box[3] - 90.0) / plan_d
    scale_end_z = (end_box[2] - 90.0) / plan_d
    scale = min(scale_front_x, scale_front_y, scale_plan_z, scale_end_z)

    # Center offsets in each viewport (SVG Y points downward; world Y points upward).
    front_cx = front_box[0] + 0.5 * front_box[2] - 0.5 * (x_min + x_max) * scale
    front_cy = front_box[1] + 0.5 * front_box[3] + 0.5 * (y_min + y_max) * scale
    plan_cx = front_cx  # Aligned vertically with Front view along X!
    plan_cy = plan_box[1] + 0.5 * plan_box[3] - 0.5 * (z_min + z_max) * scale
    end_cx = end_box[0] + 0.5 * end_box[2] - 0.5 * (z_min + z_max) * scale
    end_cy = front_cy   # Aligned horizontally with Front view along Y!

    def fx(x: float) -> float:
        return front_cx + x * scale

    def fy(y: float) -> float:
        return front_cy - y * scale

    def px(x: float) -> float:
        return plan_cx + x * scale

    def pz(z: float) -> float:
        return plan_cy + z * scale

    def ez(z: float) -> float:
        return end_cx + z * scale

    def ey(y: float) -> float:
        return end_cy - y * scale

    svg_lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(sheet_w)}" height="{int(sheet_h)}" '
            f'viewBox="0 0 {int(sheet_w)} {int(sheet_h)}" font-family="DejaVu Sans, Arial, sans-serif">'
        ),
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#b45309"/></marker>',
        "</defs>",
        f'<rect x="0" y="0" width="{int(sheet_w)}" height="{int(sheet_h)}" fill="#f8fafc"/>',
        '<rect x="20" y="20" width="1560" height="1080" fill="#ffffff" stroke="#0f172a" stroke-width="2"/>',
        # Non-release top & bottom banners
        '<g id="layer-non-release-banner">',
        '<rect x="20" y="20" width="1560" height="36" fill="#fef2f2" stroke="#b91c1c" stroke-width="1.2"/>',
        f'<text x="800" y="43" text-anchor="middle" font-size="14" font-weight="bold" fill="#991b1b">'
        f'{xml_escape(NON_RELEASE_BANNER_EN)}</text>',
        '<rect x="20" y="1064" width="1560" height="36" fill="#fef2f2" stroke="#b91c1c" stroke-width="1.2"/>',
        f'<text x="800" y="1087" text-anchor="middle" font-size="13" font-weight="bold" fill="#991b1b">'
        f'{xml_escape(NON_RELEASE_BANNER_ZH)} | design_id={xml_escape(bundle.design_id)} | '
        f'graph={xml_escape(short_graph_hash)} | engineering_release: false</text>',
        "</g>",
        # Viewport frames
        '<g id="layer-viewports">',
        '<rect x="45" y="72" width="1085" height="555" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2"/>',
        '<text x="60" y="96" font-size="14" font-weight="bold" fill="#0f172a">FRONT VIEW — ELEVATION (X-Y, mm)</text>',
        '<rect x="45" y="642" width="1085" height="405" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2"/>',
        '<text x="60" y="666" font-size="14" font-weight="bold" fill="#0f172a">PLAN VIEW — TOP (X-Z, mm)</text>',
        '<rect x="1145" y="72" width="415" height="555" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2"/>',
        '<text x="1160" y="96" font-size="14" font-weight="bold" fill="#0f172a">END VIEW — SIDE (Z-Y, mm)</text>',
        "</g>",
    ]

    # Bridge envelope & obstacles in Front View
    svg_lines.append('<g id="layer-bridge-envelope">')
    env_pts_str = " ".join(f"{fx(x):.2f},{fy(y):.2f}" for x, y in bundle.bridge_envelope_xy_mm)
    svg_lines.append(
        f'<polygon points="{env_pts_str}" fill="#e2e8f0" fill-opacity="0.55" '
        f'stroke="#475569" stroke-width="1.6" stroke-dasharray="8,4"/>'
    )
    for cell in bundle.odd_summary.get("interior_voids_mm", ()):
        coords = " ".join(f"{fx(x):.2f},{fy(y):.2f}" for x, y in cell)
        svg_lines.append(f'<polygon points="{coords}" fill="#ffffff" stroke="#475569" stroke-width="1.3"/>')
    for r_x in bundle.rail_positions_mm:
        svg_lines.append(
            f'<circle cx="{fx(r_x):.2f}" cy="{fy(0.0):.2f}" r="4.5" fill="#dc2626" stroke="#7f1d1d" stroke-width="1"/>'
        )
        # Rail line in plan view
        svg_lines.append(
            f'<line x1="{px(r_x):.2f}" y1="{pz(z_min) - 12:.2f}" x2="{px(r_x):.2f}" y2="{pz(z_max) + 12:.2f}" '
            f'stroke="#dc2626" stroke-width="1.2" stroke-dasharray="6,3"/>'
        )
    # Bridge soffit/top reference lines in End View
    svg_lines.append(
        f'<line x1="{ez(z_min) - 18:.2f}" y1="{ey(0.0):.2f}" x2="{ez(z_max) + 18:.2f}" y2="{ey(0.0):.2f}" '
        f'stroke="#475569" stroke-width="1.4" stroke-dasharray="8,4"/>'
    )
    svg_lines.append(
        f'<line x1="{ez(z_min) - 18:.2f}" y1="{ey(bundle.bridge_height_mm):.2f}" '
        f'x2="{ez(z_max) + 18:.2f}" y2="{ey(bundle.bridge_height_mm):.2f}" '
        f'stroke="#94a3b8" stroke-width="1.1" stroke-dasharray="6,4"/>'
    )
    svg_lines.append("</g>")

    svg_lines.append('<g id="layer-obstacles">')
    for obs in bundle.obstacles_xy_mm:
        obs_str = " ".join(f"{fx(x):.2f},{fy(y):.2f}" for x, y in obs)
        svg_lines.append(
            f'<polygon points="{obs_str}" fill="#fecaca" fill-opacity="0.65" stroke="#b91c1c" stroke-width="1.5"/>'
        )
    svg_lines.append("</g>")

    # 3D members projected onto Front (X-Y), Plan (X-Z), End (Z-Y)
    svg_lines.append('<g id="layer-members">')
    for m in bundle.members:
        color, sw = _member_svg_style(m.material, m.zone)
        sx, sy, sz = m.start_mm
        ex_, ey_, ez_ = m.end_mm
        # Front X-Y
        svg_lines.append(
            f'<line x1="{fx(sx):.2f}" y1="{fy(sy):.2f}" x2="{fx(ex_):.2f}" y2="{fy(ey_):.2f}" '
            f'stroke="{color}" stroke-width="{sw:.1f}" stroke-linecap="round"/>'
        )
        # Plan X-Z
        svg_lines.append(
            f'<line x1="{px(sx):.2f}" y1="{pz(sz):.2f}" x2="{px(ex_):.2f}" y2="{pz(ez_):.2f}" '
            f'stroke="{color}" stroke-width="{sw:.1f}" stroke-linecap="round"/>'
        )
        # End Z-Y
        svg_lines.append(
            f'<line x1="{ez(sz):.2f}" y1="{ey(sy):.2f}" x2="{ez(ez_):.2f}" y2="{ey(ey_):.2f}" '
            f'stroke="{color}" stroke-width="{sw:.1f}" stroke-linecap="round"/>'
        )
    svg_lines.append("</g>")

    # Splice stations in Front & Plan views
    svg_lines.append('<g id="layer-splices">')
    for sp in sorted(bundle.splice_stations, key=lambda s: s.x_mm):
        sx_f = fx(sp.x_mm)
        svg_lines.append(
            f'<line x1="{sx_f:.2f}" y1="{fy(y_max) - 18:.2f}" x2="{sx_f:.2f}" y2="{fy(mem_y_min) + 22:.2f}" '
            f'stroke="#9333ea" stroke-width="1.4" stroke-dasharray="10,4,2,4"/>'
        )
        svg_lines.append(
            f'<circle cx="{sx_f:.2f}" cy="{fy(y_max) - 24:.2f}" r="11" fill="#faf5ff" stroke="#9333ea" stroke-width="1.3"/>'
        )
        svg_lines.append(
            f'<text x="{sx_f:.2f}" y="{fy(y_max) - 20:.2f}" text-anchor="middle" font-size="9" font-weight="bold" '
            f'fill="#6b21a8">{xml_escape(sp.station_id)}</text>'
        )
        # Plan splice cut line
        svg_lines.append(
            f'<line x1="{px(sp.x_mm):.2f}" y1="{pz(z_min) - 14:.2f}" x2="{px(sp.x_mm):.2f}" y2="{pz(z_max) + 14:.2f}" '
            f'stroke="#9333ea" stroke-width="1.3" stroke-dasharray="8,4,2,4"/>'
        )
    svg_lines.append("</g>")

    # Dissimilar-material G10 insulated joints
    svg_lines.append('<g id="layer-insulated-joints">')
    for jt in bundle.insulated_joints:
        # Front
        svg_lines.append(
            f'<circle cx="{fx(jt.x_mm):.2f}" cy="{fy(jt.y_mm):.2f}" r="5.5" fill="#bbf7d0" stroke="#15803d" stroke-width="1.6"/>'
        )
        svg_lines.append(
            f'<text x="{fx(jt.x_mm) + 8:.2f}" y="{fy(jt.y_mm) - 6:.2f}" font-size="9" font-weight="bold" fill="#166534">'
            f'{xml_escape(jt.joint_id)} (G10)</text>'
        )
        # Plan
        svg_lines.append(
            f'<circle cx="{px(jt.x_mm):.2f}" cy="{pz(jt.z_mm):.2f}" r="4.5" fill="#bbf7d0" stroke="#15803d" stroke-width="1.4"/>'
        )
        # End
        svg_lines.append(
            f'<circle cx="{ez(jt.z_mm):.2f}" cy="{ey(jt.y_mm):.2f}" r="4.5" fill="#bbf7d0" stroke="#15803d" stroke-width="1.4"/>'
        )
    svg_lines.append("</g>")

    # Key engineering dimensions
    svg_lines.append('<g id="layer-dimensions" stroke="#b45309" stroke-width="1.1" fill="#92400e" font-size="11">')

    def _svg_dim_h(x1_s: float, x2_s: float, y_ref_s: float, y_dim_s: float, text: str) -> None:
        svg_lines.append(f'<line x1="{x1_s:.2f}" y1="{y_ref_s:.2f}" x2="{x1_s:.2f}" y2="{y_dim_s:.2f}" stroke-dasharray="3,2"/>')
        svg_lines.append(f'<line x1="{x2_s:.2f}" y1="{y_ref_s:.2f}" x2="{x2_s:.2f}" y2="{y_dim_s:.2f}" stroke-dasharray="3,2"/>')
        svg_lines.append(
            f'<line x1="{x1_s:.2f}" y1="{y_dim_s:.2f}" x2="{x2_s:.2f}" y2="{y_dim_s:.2f}" '
            f'marker-start="url(#arrow)" marker-end="url(#arrow)"/>'
        )
        svg_lines.append(
            f'<text x="{0.5 * (x1_s + x2_s):.2f}" y="{y_dim_s - 4:.2f}" text-anchor="middle" stroke="none" '
            f'font-weight="bold">{xml_escape(text)}</text>'
        )

    def _svg_dim_v(y1_s: float, y2_s: float, x_ref_s: float, x_dim_s: float, text: str) -> None:
        svg_lines.append(f'<line x1="{x_ref_s:.2f}" y1="{y1_s:.2f}" x2="{x_dim_s:.2f}" y2="{y1_s:.2f}" stroke-dasharray="3,2"/>')
        svg_lines.append(f'<line x1="{x_ref_s:.2f}" y1="{y2_s:.2f}" x2="{x_dim_s:.2f}" y2="{y2_s:.2f}" stroke-dasharray="3,2"/>')
        svg_lines.append(
            f'<line x1="{x_dim_s:.2f}" y1="{y1_s:.2f}" x2="{x_dim_s:.2f}" y2="{y2_s:.2f}" '
            f'marker-start="url(#arrow)" marker-end="url(#arrow)"/>'
        )
        svg_lines.append(
            f'<text x="{x_dim_s + 6:.2f}" y="{0.5 * (y1_s + y2_s) + 4:.2f}" text-anchor="start" stroke="none" '
            f'font-weight="bold">{xml_escape(text)}</text>'
        )

    # Total Span dimension (bottom of Front View)
    y_dim_span = min(610.0, fy(mem_y_min) + 56.0)
    _svg_dim_h(fx(mem_x_min), fx(mem_x_max), fy(mem_y_min), y_dim_span, f"TOTAL SPAN = {bundle.span_mm:.0f} mm")

    # Transport segment length chain (above total span dimension)
    y_dim_seg = y_dim_span - 24.0
    for idx, (sa, sb) in enumerate(zip(seg_bounds, seg_bounds[1:]), start=1):
        seg_len = bundle.segment_lengths_mm[idx - 1] if idx - 1 < len(bundle.segment_lengths_mm) else abs(sb - sa)
        _svg_dim_h(fx(sa), fx(sb), fy(mem_y_min), y_dim_seg, f"SEG{idx}={seg_len:.0f}mm")

    # Rail gauge dimension (top of Front View)
    r_lo, r_hi = min(bundle.rail_positions_mm), max(bundle.rail_positions_mm)
    y_dim_rail = max(112.0, fy(y_max) - 38.0)
    _svg_dim_h(fx(r_lo), fx(r_hi), fy(0.0), y_dim_rail, f"RAIL GAUGE = {bundle.rail_gauge_mm:.0f} mm")

    # Clear headroom dimension (End View right side)
    hr_bot = mem_y_min
    hr_top = mem_y_min + bundle.clear_headroom_mm
    x_dim_hr = min(1455.0, ez(z_max) + 26.0)
    _svg_dim_v(ey(hr_top), ey(hr_bot), ez(z_max), x_dim_hr, f"HEADROOM={bundle.clear_headroom_mm:.0f}mm")

    # Plan view Z depth dimension
    x_dim_z = min(1095.0, px(mem_x_max) + 22.0)
    _svg_dim_v(pz(z_min), pz(z_max), px(mem_x_max), x_dim_z, f"Z={z_max - z_min:.0f}mm")
    svg_lines.append("</g>")

    # Legend + Engineering Title Block (bottom right)
    svg_lines.append('<g id="layer-title-block">')
    svg_lines.append('<rect x="1145" y="642" width="415" height="405" fill="#f8fafc" stroke="#0f172a" stroke-width="1.6"/>')
    svg_lines.append('<line x1="1145" y1="686" x2="1560" y2="686" stroke="#0f172a" stroke-width="1.2"/>')
    svg_lines.append(
        '<text x="1352" y="670" text-anchor="middle" font-size="14" font-weight="bold" fill="#0f172a">'
        'ENGINEERING TITLE BLOCK (L4 DELIVERY)</text>'
    )
    tb_rows = (
        ("Drawing", "2D General Arrangement (Front / Plan / End)"),
        ("Design ID", bundle.design_id),
        ("Bridge", f"{bundle.bridge_name} ({bundle.section_kind})"),
        ("Graph SHA256[:12]", short_graph_hash),
        ("Physics SHA256[:12]", short_phys_hash),
        ("Topology", f"{bundle.framing_mode} / {bundle.web_topology} / {bundle.portal_stays}"),
        ("Span / Gauge", f"{bundle.span_mm:.0f} mm / {bundle.rail_gauge_mm:.0f} mm"),
        ("Headroom", f"{bundle.clear_headroom_mm:.0f} mm (<=12.5m segs: {len(bundle.segment_lengths_mm)})"),
        ("Units / Scale", f"mm | 1:{(1.0 / max(scale, 1e-6)):.1f} (true orthographic)"),
        ("Vendor Neutral", "true (generic public reference)"),
        ("Release Status", "engineering_release: false"),
    )
    y_cursor = 712
    for label, value in tb_rows:
        fill_val = "#991b1b" if "engineering_release" in value else "#0f172a"
        weight = "bold" if "engineering_release" in value or label == "Design ID" else "normal"
        svg_lines.append(
            f'<text x="1160" y="{y_cursor}" font-size="11" font-weight="bold" fill="#334155">{xml_escape(label)}:</text>'
        )
        svg_lines.append(
            f'<text x="1285" y="{y_cursor}" font-size="11" font-weight="{weight}" fill="{fill_val}">'
            f'{xml_escape(value)}</text>'
        )
        svg_lines.append(f'<line x1="1152" y1="{y_cursor + 7}" x2="1552" y2="{y_cursor + 7}" stroke="#e2e8f0" stroke-width="0.8"/>')
        y_cursor += 26

    # Compact color legend at bottom of title block
    svg_lines.append(
        '<text x="1160" y="1014" font-size="10" fill="#0f172a">'
        'Legend: Steel=#0f172a | HS-Steel=#1d4ed8 | Al-6082=#0d9488 | Splice=#9333ea | G10=#15803d</text>'
    )
    svg_lines.append(
        '<text x="1160" y="1032" font-size="10" font-weight="bold" fill="#991b1b">'
        'NOTICE: Research verification only — engineering_release: false</text>'
    )
    svg_lines.append("</g>")
    svg_lines.append("</svg>\n")

    svg_text = "\n".join(svg_lines)
    # Self-verify XML well-formedness before writing.
    svg_root = ET.fromstring(svg_text)
    svg_element_count = sum(1 for _ in svg_root.iter())
    svg_path = out_path / f"{stem}_ga_2d.svg"
    svg_path.write_text(svg_text, encoding="utf-8")
    svg_sha = sha256_file(svg_path)

    # ------------------------------------------------------------------
    # B) Build Pure-Python Standard ASCII DXF (1:1 mm Orthographic Views)
    # ------------------------------------------------------------------
    dxf = _AsciiDxfWriter()
    gap = max(2500.0, 0.15 * span_w)
    text_h = max(180.0, min(420.0, span_w * 0.012))

    # Orthographic placements in mm (1:1):
    # Front (X-Y): native (x, y)
    # Plan  (X-Z): shifted downward below Front -> (x, y_plan_origin + (z - z_min))
    # End   (Z-Y): shifted rightward beside Front -> (x_end_origin + (z - z_min), y)
    y_plan_origin = y_min - gap - plan_d
    x_end_origin = x_max + gap

    # View titles
    gauge_y = y_max + 1100 + text_h
    title_y = gauge_y + 2.1 * text_h
    dxf.add_text("TITLE_BLOCK", x_min, title_y, text_h * 1.2, "FRONT VIEW (X-Y, mm)")
    dxf.add_text("TITLE_BLOCK", x_min, y_plan_origin + plan_d + 1.2 * text_h, text_h * 1.2, "PLAN VIEW (X-Z, mm)")
    dxf.add_text("TITLE_BLOCK", x_end_origin, title_y, text_h * 1.2, "END VIEW (Z-Y, mm)")

    # Prominent non-release banner
    dxf.add_text(
        "NON_RELEASE_NOTICE",
        x_min,
        title_y + 2.2 * text_h,
        text_h * 1.1,
        NON_RELEASE_BANNER_EN,
    )

    # Bridge envelope & obstacles in Front View
    dxf.add_polyline_closed("BRIDGE_ENVELOPE", bundle.bridge_envelope_xy_mm)
    for cell in bundle.odd_summary.get("interior_voids_mm", ()):
        dxf.add_polyline_closed("SECTION_VOIDS", cell)
    for obs in bundle.obstacles_xy_mm:
        dxf.add_polyline_closed("OBSTACLES", obs)
    for r_x in bundle.rail_positions_mm:
        dxf.add_circle("BRIDGE_ENVELOPE", r_x, 0.0, 120.0)
        dxf.add_line("BRIDGE_ENVELOPE", r_x, y_plan_origin - 300.0, r_x, y_plan_origin + plan_d + 300.0)

    # Bridge soffit & height lines in End View
    dxf.add_line("BRIDGE_ENVELOPE", x_end_origin - 300.0, 0.0, x_end_origin + plan_d + 300.0, 0.0)
    dxf.add_line(
        "BRIDGE_ENVELOPE",
        x_end_origin - 300.0,
        bundle.bridge_height_mm,
        x_end_origin + plan_d + 300.0,
        bundle.bridge_height_mm,
    )

    # Project all 3D members into Front (X-Y), Plan (X-Z), End (Z-Y)
    for m in bundle.members:
        layer = _member_dxf_layer(m.material)
        sx, sy, sz = m.start_mm
        ex_, ey_, ez_ = m.end_mm
        dxf.add_line(layer, sx, sy, ex_, ey_)
        dxf.add_line(layer, sx, y_plan_origin + (sz - z_min), ex_, y_plan_origin + (ez_ - z_min))
        dxf.add_line(layer, x_end_origin + (sz - z_min), sy, x_end_origin + (ez_ - z_min), ey_)

    # Splice stations
    for sp in sorted(bundle.splice_stations, key=lambda s: s.x_mm):
        dxf.add_line("SPLICE_STATIONS", sp.x_mm, mem_y_min - 500.0, sp.x_mm, y_max + 500.0)
        dxf.add_circle("SPLICE_STATIONS", sp.x_mm, y_max + 700.0, 220.0)
        dxf.add_text("SPLICE_STATIONS", sp.x_mm + 260.0, y_max + 620.0, text_h * 0.85, f"SPLICE {sp.station_id}")
        dxf.add_line("SPLICE_STATIONS", sp.x_mm, y_plan_origin - 250.0, sp.x_mm, y_plan_origin + plan_d + 250.0)

    # Insulated G10 joints
    for jt in bundle.insulated_joints:
        dxf.add_circle("INSULATED_JOINTS", jt.x_mm, jt.y_mm, 140.0)
        dxf.add_text("INSULATED_JOINTS", jt.x_mm + 180.0, jt.y_mm + 120.0, text_h * 0.75, f"{jt.joint_id} G10")
        dxf.add_circle("INSULATED_JOINTS", jt.x_mm, y_plan_origin + (jt.z_mm - z_min), 120.0)
        dxf.add_circle("INSULATED_JOINTS", x_end_origin + (jt.z_mm - z_min), jt.y_mm, 120.0)

    # Dimensions in DXF
    dxf.add_dimension_horizontal(
        "DIMENSIONS",
        mem_x_min,
        mem_x_max,
        mem_y_min,
        mem_y_min - 1400.0,
        f"TOTAL SPAN = {bundle.span_mm:.0f} mm",
        text_h,
    )
    for idx, (sa, sb) in enumerate(zip(seg_bounds, seg_bounds[1:]), start=1):
        seg_len = bundle.segment_lengths_mm[idx - 1] if idx - 1 < len(bundle.segment_lengths_mm) else abs(sb - sa)
        dxf.add_dimension_horizontal(
            "DIMENSIONS",
            sa,
            sb,
            mem_y_min,
            mem_y_min - 750.0,
            f"SEG{idx}={seg_len:.0f}mm",
            text_h * 0.85,
        )
    dxf.add_dimension_horizontal(
        "DIMENSIONS",
        r_lo,
        r_hi,
        0.0,
        gauge_y,
        f"RAIL GAUGE = {bundle.rail_gauge_mm:.0f} mm",
        text_h,
    )
    dxf.add_dimension_vertical(
        "DIMENSIONS",
        mem_y_min,
        mem_y_min + bundle.clear_headroom_mm,
        x_end_origin + plan_d,
        x_end_origin + plan_d + 900.0,
        f"CLEAR HEADROOM = {bundle.clear_headroom_mm:.0f} mm",
        text_h * 0.9,
    )

    # Title block rectangle & text in DXF (bottom right below End View)
    tb_x0 = x_end_origin
    tb_y0 = y_plan_origin
    tb_w = max(plan_d + 3500.0, 10000.0, 48 * text_h)
    tb_h = max(plan_d, 4200.0)
    dxf.add_polyline_closed(
        "TITLE_BLOCK",
        ((tb_x0, tb_y0), (tb_x0 + tb_w, tb_y0), (tb_x0 + tb_w, tb_y0 + tb_h), (tb_x0, tb_y0 + tb_h)),
    )
    dxf_tb_lines = (
        "TITLE: BRIDGE INSPECTION VEHICLE 2D GA (RESEARCH VERIFICATION)",
        f"DESIGN_ID: {bundle.design_id}",
        f"STRUCTURAL_GRAPH_SHA256[:12]: {short_graph_hash}",
        f"PHYSICS_SHA256[:12]: {short_phys_hash}",
        f"TOPOLOGY: {bundle.framing_mode} / {bundle.web_topology} / {bundle.portal_stays}",
        f"SPAN={bundle.span_mm:.0f}mm | GAUGE={bundle.rail_gauge_mm:.0f}mm | HEADROOM={bundle.clear_headroom_mm:.0f}mm",
        "VENDOR_NEUTRAL: true | UNITS: mm",
        "ENGINEERING_RELEASE: false",
    )
    step_y = tb_h / (len(dxf_tb_lines) + 1.5)
    for i, line_txt in enumerate(dxf_tb_lines):
        lyr = "NON_RELEASE_NOTICE" if "ENGINEERING_RELEASE" in line_txt else "TITLE_BLOCK"
        size = min(.8 * text_h, .64 * step_y, (tb_w - 500.) / (1.08 * len(line_txt)))
        dxf.add_text(lyr, tb_x0 + 250.0, tb_y0 + tb_h - (i + 1.35) * step_y, size, line_txt)

    dxf.add_section_detail(bundle)
    dxf_text = dxf.render()
    dxf_path = out_path / f"{stem}_ga_2d.dxf"
    dxf_path.write_text(dxf_text, encoding="ascii", newline="\n")
    dxf_sha = sha256_file(dxf_path)

    return Drawing2DArtifact(
        design_id=bundle.design_id,
        structural_graph_sha256=bundle.structural_graph_sha256,
        geometry_sha256=bundle.geometry_sha256,
        physics_sha256=bundle.physics_sha256,
        evidence_sha256=bundle.evidence_sha256,
        provenance_sha256=bundle.provenance_sha256,
        views=("front_XY", "plan_XZ", "end_ZY"),
        member_count=len(bundle.members),
        splice_station_count=len(bundle.splice_stations),
        insulated_joint_count=len(bundle.insulated_joints),
        key_dimensions_mm=key_dimensions_mm,
        svg_path=str(svg_path),
        dxf_path=str(dxf_path),
        svg_sha256=svg_sha,
        dxf_sha256=dxf_sha,
        dxf_entity_count=dxf.entity_count,
        svg_element_count=svg_element_count,
        title_block_fields=title_block_fields,
        units="mm",
        vendor_neutral=True,
        engineering_release=False,
    )
