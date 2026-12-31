"""Compose and seal a research kit from the selected, recomputed L4 graph."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timezone
from importlib import import_module
import inspect
from pathlib import Path
from tempfile import TemporaryDirectory

from ..l4_delivery.adapters import build_delivery_bundle_from_upstream
from ..l4_delivery.bom_and_drawing import generate_bom_and_cost
from ..l4_delivery.factory_checks import run_factory_checks
from ..l4_delivery.manufacturing import MANIFEST, check_pack_source, collect_pack, missing_pack
from ..l4_delivery.norm_bridge import contract_for_bundle
from ..l4_delivery.replay_verifier import (_verify_archive, seal_replay_archive, verify_replay_manifest,
                                            write_review_files)
from .contracts import PROVENANCE_KEYS, canonical_sha256, require_research_only
from .envelopes import output_folder, write_new
from .universal import checked_manifest, reconstruct
from .projection import draw_views, members_from_ir


def _bundle(facade, design, *, run_uq=True, norm_contract=None, norm_request=None, factory_inputs=None):
    from .corners import load_corners
    spec, data = reconstruct(facade, design)
    ir = checked_manifest(facade, design, spec, data)
    c = design["selected"]
    x0, y0 = c["survey_origin_mm"]
    voids = [[(x-x0, y-y0) for x, y in ring] for ring in design["envelope"].get("interior_voids_mm", ())]
    m, b = c["metrics"], spec.bridge
    rail = spec.rails.positions
    walkway = next(-p[1] for p in data[0]["paths"] if not p[4])
    uq = load_corners(spec, data, walkway, enabled=run_uq)
    phy = dict(m, physics_sha256=data[-1], passed_cases=m["states"], total_cases=m["states"],
               buckling_method=c["buckling"]["method"], min_buckling_lambda_cr=m["buckling_lambda"],
               max_live_deflection_ratio=m["deflection_ratio"], allowable_stress_mpa=250.0,
               max_wheel_load_kn=m["wheel_load_kn"], wheel_load_limit_kn=b.wheel_kn,
               broadband_limit=6.0, broadband_band_hz=[1.35, 3.30], buckling_lambda_min=2.2,
               reaction_limits=c["reaction_gate"]["limits"], walkway_to_soffit_mm=walkway,
               zero_clash_verified=c["hard_gates"]["zero_clash"], engineering_release=False)
    # DFM partitions the CAD transport cuts (`transport_cuts_mm`) when compiled
    # with Track A splice boundaries; fall back to truss node X limits otherwise.
    graph = data[3]
    cuts = graph.get("transport_cuts_mm")
    if cuts and len(cuts) >= 2:
        dfm_truss_x = [float(cuts[0]), float(cuts[-1])]
    else:
        xs = [float(graph["nodes"][int(beam[end])-1][0]) for beam in graph["beams"]
              if "truss" in beam.get("zone", "") for end in ("i", "j")]
        if not xs:
            raise ValueError("Missing physical truss datums")
        dfm_truss_x = [min(xs), max(xs)]
    bundle = build_delivery_bundle_from_upstream(
        facade_response=design, cad_manifest=ir.to_dict(), members=members_from_ir(ir),
        dfm_audit=c["dfm_audit"], physics_summary=phy,
        uq_summary=uq,
        bridge_name=design["envelope"]["name"], design_id=c["design_id"],
        section_kind=design["envelope"]["section_kind"], span_mm=b.span, rail_positions_mm=rail,
        rail_gauge_mm=rail[-1] - rail[0], clear_headroom_mm=walkway,
        bridge_bottom_width_mm=b.bottom, bridge_height_mm=b.height,
        bridge_envelope_xy_mm=data[0]["contours"][0], obstacles_xy_mm=b.obstacles,
        node_coords_mm={i: node.tolist() for i, node in enumerate(data[3]["nodes"], 1)},
        operating_load_kn=spec.operating_load_kn, rated_capacity_kn=spec.rated_capacity_kn,
        wind_work_pa=b.work_pa, wind_park_pa=b.park_pa, slope_pct=b.slope, interface_lock=True,
        odd_summary=dict(source="L4-ENVELOPE-1", survey_origin_mm=c["survey_origin_mm"], interior_voids_mm=voids,
                         rail_count=len(rail), dfm_truss_x_mm=dfm_truss_x, engineering_release=False),
        **{k: design[k] for k in PROVENANCE_KEYS})
    if len(bundle.members) != len(ir.instances):
        raise ValueError("incomplete CAD to BOM transfer")
    from .factory_evidence import extract_proof_inputs, measured_dimensions
    contract = contract_for_bundle(bundle, norm_contract, **(norm_request or {}))
    inputs = extract_proof_inputs(spec, data, contract, factory_inputs, reaction_gate=c["reaction_gate"])
    inputs["reaction_gate"] = c["reaction_gate"]
    gates = ir.preflight_summary.get("source_details", {}).get("norm_gates")
    bundle = replace(bundle, odd_summary=dict(bundle.odd_summary, factory_inputs=inputs,
                                              cad_design_id=ir.design_id, cad_manifest_sha256=ir.manifest_sha256,
                                              measured_dimensions=measured_dimensions(data[2], gates)))
    return bundle, ir, contract, run_factory_checks(bundle, contract)


def _manufacturing(target, source, bundle, ir, design, contract):
    """Use only the offline pack writer or an explicit already-generated directory."""
    if source is not None:
        if isinstance(source, Mapping):
            source = source.get("manifest_path") or source.get("manufacturing_dir") or source.get("output_dir")
        if not source:
            raise ValueError("manufacturing directory or manifest path required")
        root = Path(source).absolute()
        if root.name == MANIFEST:
            root = root.parent
        elif not (root / MANIFEST).is_file():
            root = root / "manufacturing"
        if (root / "consistency_audit.json").is_file():
            from ..m4_cad_sw.mfg_pack import export_legacy_manufacturing_pack
            export_legacy_manufacturing_pack(ir, root, target)
            return collect_pack(target / "manufacturing", target)
        return collect_pack(source, target)
    module_name = "IntelligentDesignEngine.deep_span.m4_cad_sw.mfg_pack"
    try:
        module = import_module(module_name)
    except ImportError as exc:
        if exc.name != module_name:
            raise
        return missing_pack(), {}
    writer = next((getattr(module, name) for name in ("export_manufacturing_pack", "generate_manufacturing_pack",
                   "build_manufacturing_pack", "write_manufacturing_pack", "generate_mfg_pack")
                   if callable(getattr(module, name, None))), None)
    if writer is None:
        return missing_pack("制造模块未提供离线导出入口，请指定制造包目录。"), {}
    project = getattr(module, "export_legacy_manufacturing_pack", None)
    if callable(project) and writer is getattr(module, "export_manufacturing_pack", None):
        # L4-REPLAY-1 accepts only the two tables and annotated plates. Audit
        # the full pack against the IR first and retain its seal in the subset.
        with TemporaryDirectory(dir=target, prefix=".shop-") as stage:
            writer(manifest=ir, output_dir=stage)
            project(ir, stage, target)
        return collect_pack(target / "manufacturing", target)
    options = dict(manifest=ir, sw_manifest=ir, cad_manifest=ir, ir=ir, bundle=bundle,
                   design=design, norm_contract=contract, contract=contract, output_dir=target, out_dir=target)
    signature = inspect.signature(writer)
    kwargs = {k: options[k] for k in signature.parameters if k in options}
    if not kwargs and any(p.kind == p.VAR_KEYWORD for p in signature.parameters.values()):
        kwargs = dict(manifest=ir, output_dir=target, norm_contract=contract)
    signature.bind(**kwargs)
    result = writer(**kwargs)
    if (target / "manufacturing" / MANIFEST).is_file():
        return collect_pack(target / "manufacturing", target)
    path = result.get("manifest_path") if isinstance(result, Mapping) else getattr(result, "manifest_path", result)
    if not isinstance(path, (str, Path)):
        raise ValueError("manufacturing module did not return a pack directory or manifest")
    return collect_pack(path, target)


def verify(manifest_path, *, expected_provenance=None, expected_manifest_sha256=None):
    require_research_only(expected_provenance)
    path = Path(manifest_path)
    receipt = verify_replay_manifest(path, expected_provenance=expected_provenance,
                                     expected_manifest_sha256=expected_manifest_sha256)
    # Re-seal the relocatable verdict in the native L4-REPLAY-1 schema. Its
    # result hash includes the manifest path, so a cosmetic post-edit is unsafe.
    return replace(receipt, manifest_path=path.name, result_sha256="").to_dict()


def export(facade, design, output_dir, *, run_uq=True, norm_contract=None, norm_request=None,
           factory_inputs=None, manufacturing_dir=None, manufacturing_pack=None,
           manufacturing_pack_dir=None, **norm_options):
    target = output_folder(output_dir)
    if target.exists() and any(target.iterdir()):
        raise FileExistsError("use a fresh output directory for every archive")
    sources = [s for s in (manufacturing_dir, manufacturing_pack_dir, manufacturing_pack) if s is not None]
    if len(sources) > 1 or (norm_request is not None and norm_options):
        raise ValueError("ambiguous manufacturing or normative inputs")
    bundle, ir, contract, checks = _bundle(facade, design, run_uq=run_uq, norm_contract=norm_contract,
                                           norm_request=norm_request or norm_options, factory_inputs=factory_inputs)
    from .calculation import calculation_book
    target.mkdir(parents=True, exist_ok=True)
    pack, pack_files = _manufacturing(target, sources[0] if sources else None, bundle, ir, design, contract)
    check_pack_source(pack, bundle)
    bom = generate_bom_and_cost(bundle, target)
    svg, dxf = draw_views(bundle, ir, target)
    book_md, book_docx = calculation_book(bundle, bom, design, target, norm_contract=contract,
                                          factory_checks=checks, manufacturing_pack=pack)
    files = dict(bundle_json=target / "bundle.json", design_json=target / "design.json",
                 envelope_json=target / "envelope.json", bom_csv=Path(bom.csv_path), bom_json=Path(bom.json_path),
                 drawing_svg=svg, drawing_dxf=dxf,
                 calc_book_md=book_md, calc_book_docx=book_docx)
    files.update(write_review_files(target, contract, checks))
    files.update(pack_files)
    write_new(files["bundle_json"], bundle.to_dict())
    write_new(files["design_json"], design)
    write_new(files["envelope_json"], design["envelope"])
    manifest, path = seal_replay_archive(bundle, files, target,
                                         norm_contract=contract, factory_checks=checks, manufacturing_pack=pack,
                                         created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    initial = _verify_archive(path, design["provenance"], manifest.manifest_sha256, check_receipt=False)
    checked = replace(initial, manifest_path=path.name, result_sha256="").to_dict()
    if not checked["verified"]:
        raise ValueError("delivery self-verification failed: " + str(checked["errors"]))
    files.update(manifest_json=path, receipt_json=target / "receipt.json")
    from .contracts import _to_plain
    result = dict(schema="M4-DELIVERY-1", design_id=bundle.design_id, provenance=design["provenance"],
                  uq_summary=_to_plain(bundle.uq_100_summary),
                  manifest_sha256=manifest.manifest_sha256, replay=checked, bom_lines=bom.total_line_count,
                  norm_contract=contract, factory_checks=checks, manufacturing_pack=pack,
                  paths={k: p.relative_to(target).as_posix() for k, p in files.items()}, engineering_release=False)
    result["receipt_sha256"] = canonical_sha256(result)
    write_new(files["receipt_json"], result)
    final = verify(path, expected_provenance=design["provenance"], expected_manifest_sha256=manifest.manifest_sha256)
    if final != checked:
        raise ValueError("delivery receipt verification failed: " + str(final["errors"]))
    # A transport with absolute paths has different bytes from the portable receipt.
    live = dict(result, paths={k: str(p) for k, p in files.items()})
    live["archived_receipt_sha256"] = live.pop("receipt_sha256")
    live["receipt_sha256"] = canonical_sha256(live)
    return live
