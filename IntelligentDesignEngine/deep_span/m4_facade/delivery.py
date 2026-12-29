"""Compose and seal a research kit from the selected, recomputed L4 graph."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from ..l4_delivery.adapters import build_delivery_bundle_from_upstream
from ..l4_delivery.bom_and_drawing import generate_bom_and_cost
from ..l4_delivery.replay_verifier import seal_replay_archive, verify_replay_archive
from .contracts import PROVENANCE_KEYS, require_research_only
from .envelopes import output_folder, write_new
from .universal import checked_manifest, reconstruct
from .projection import draw_views, members_from_ir


def _bundle(facade, design):
    spec, data = reconstruct(facade, design)
    ir = checked_manifest(facade, design, spec, data)
    c = design["selected"]
    m, b = c["metrics"], spec.bridge
    rail = spec.rails.positions
    phy = dict(m, physics_sha256=data[-1], passed_cases=m["states"], total_cases=m["states"],
               buckling_method=c["buckling"]["method"], min_buckling_lambda_cr=m["buckling_lambda"],
               max_live_deflection_ratio=m["deflection_ratio"], allowable_stress_mpa=250.0,
               max_wheel_load_kn=m["wheel_load_kn"], wheel_load_limit_kn=b.wheel_kn,
               broadband_limit=6.0, broadband_band_hz=[1.35, 3.30], buckling_lambda_min=2.2,
               zero_clash_verified=c["hard_gates"]["zero_clash"], engineering_release=False)
    # DFM partitions the truss analysis graph. In the R1 shop model a
    # centre-line ends at a joint while the cut tube ends at the flange face.
    graph = data[3]
    xs = [float(graph["nodes"][int(beam[end])-1][0]) for beam in graph["beams"]
          if "truss" in beam.get("zone", "") for end in ("i", "j")]
    if not xs:
        raise ValueError("Missing physical truss datums")
    bundle = build_delivery_bundle_from_upstream(
        facade_response=design, cad_manifest=ir.to_dict(), members=members_from_ir(ir),
        dfm_audit=c["dfm_audit"], physics_summary=phy,
        uq_summary=dict(status="NOT_RUN", sample_count=0, survival_count=0, engineering_release=False),
        bridge_name=design["envelope"]["name"], design_id=c["design_id"],
        section_kind=design["envelope"]["section_kind"], span_mm=b.span, rail_positions_mm=rail,
        rail_gauge_mm=rail[-1] - rail[0], clear_headroom_mm=spec.access.body[1],
        bridge_bottom_width_mm=b.bottom, bridge_height_mm=b.height,
        bridge_envelope_xy_mm=data[0]["contours"][0], obstacles_xy_mm=b.obstacles,
        node_coords_mm={i: node.tolist() for i, node in enumerate(data[3]["nodes"], 1)},
        operating_load_kn=spec.operating_load_kn, rated_capacity_kn=spec.rated_capacity_kn,
        wind_work_pa=b.work_pa, wind_park_pa=b.park_pa, slope_pct=b.slope, interface_lock=True,
        odd_summary=dict(source="L4-ENVELOPE-1", survey_origin_mm=c["survey_origin_mm"],
                         rail_count=len(rail), dfm_truss_x_mm=[min(xs), max(xs)], engineering_release=False),
        **{k: design[k] for k in PROVENANCE_KEYS})
    if len(bundle.members) != len(ir.instances):
        raise ValueError("incomplete CAD to BOM transfer")
    return bundle, ir


def verify(manifest_path, *, expected_provenance=None):
    require_research_only(expected_provenance)
    path = Path(manifest_path)
    receipt = verify_replay_archive(path, expected_provenance=expected_provenance)
    # Re-seal the relocatable verdict in the native L4-REPLAY-1 schema. Its
    # result hash includes the manifest path, so a cosmetic post-edit is unsafe.
    return replace(receipt, manifest_path=path.name, result_sha256="").to_dict()


def export(facade, design, output_dir):
    target = output_folder(output_dir)
    if target.exists() and any(target.iterdir()):
        raise FileExistsError("use a fresh output directory for every archive")
    bundle, ir = _bundle(facade, design)
    from .calculation import calculation_book
    target.mkdir(parents=True, exist_ok=True)
    bom = generate_bom_and_cost(bundle, target)
    svg, dxf = draw_views(bundle, ir, target)
    book_md, book_docx = calculation_book(bundle, bom, design, target)
    files = dict(bundle_json=target / "bundle.json", design_json=target / "design.json",
                 envelope_json=target / "envelope.json", bom_csv=Path(bom.csv_path), bom_json=Path(bom.json_path),
                 drawing_svg=svg, drawing_dxf=dxf,
                 calc_book_md=book_md, calc_book_docx=book_docx)
    write_new(files["bundle_json"], bundle.to_dict())
    write_new(files["design_json"], design)
    write_new(files["envelope_json"], design["envelope"])
    manifest, path = seal_replay_archive(bundle, files, target,
                                         created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    checked = verify(path, expected_provenance=design["provenance"])
    if not checked["verified"]:
        raise ValueError("delivery self-verification failed: " + str(checked["errors"]))
    files.update(manifest_json=path, receipt_json=target / "receipt.json")
    result = dict(schema="M4-DELIVERY-1", design_id=bundle.design_id, provenance=design["provenance"],
                  manifest_sha256=manifest.manifest_sha256, replay=checked, bom_lines=bom.total_line_count,
                  paths={k: p.name for k, p in files.items()}, engineering_release=False)
    write_new(files["receipt_json"], result)
    # Only the live transport needs absolute paths. The sealed folder remains relocatable.
    return dict(result, paths={k: str(p) for k, p in files.items()})
