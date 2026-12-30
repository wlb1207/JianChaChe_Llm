"""Explicit, serialized native handoffs. Ordinary facade operations never enter here."""
from __future__ import annotations

from html import escape
import json
from pathlib import Path, PureWindowsPath
import subprocess
from uuid import uuid4

from .contracts import _to_plain, canonical_sha256, require_research_only
from .envelopes import ROOT, output_folder, write_new
from .universal import check_design, checked_manifest, reconstruct

LIVE_LOCK = Path(r"E:\SolidWorks_CAD_Workspace\tmp\m4_facade_live.lock")


def _scene_reference(model, rows):
    """Surveyed conduits are independent scene solids. Never relax vehicle or track connectivity."""
    from math import dist
    from ..m4_cad_sw.campaign import reference_manifest
    from ..m4_cad_sw.compiler import _compile_inventory, _part_bounds
    from ..m4_cad_sw.hierarchy import REF
    from ..m4_cad_sw.schema import DEFAULT_WORKSPACE_ROOT
    from ..mfg.bridge_reference import check_reference_section

    tracks = [p for p in rows if p["group"].startswith("10_")]
    contours = [p for p in rows if p["group"].startswith("11_")]
    if len(contours) <= 1:
        return reference_manifest(model, rows)
    section = check_reference_section(tracks + contours)
    # The first closed contour is the deck. Verify the original 2 mm rail gate
    # separately before anchoring any detached, BOM-excluded survey references.
    reference_manifest(model, tracks + contours[:1])
    lo, hi = _part_bounds(contours[0])
    offsets = {}
    for p in contours[1:]:
        if p["material"] != "reference":
            raise ValueError("unexpected non-survey object in excluded scene")
        left, right = _part_bounds(p)
        gaps = [max(0., a - d, c - b) for a, b, c, d in zip(lo, hi, left, right)]
        offsets[p["id"]] = dist(gaps, (0., 0., 0.))
    refs = tracks + contours
    tags = dict(framing_mode="reference", web_topology={}, portal_stays="none",
                interface_lock=True, material_zones={p["id"]: p["material"] for p in refs})
    return _compile_inventory(
        REF, refs, {}, tags, model.structural_graph_sha256, model.physics_sha256,
        Path(DEFAULT_WORKSPACE_ROOT), max(2., max(offsets.values()) + 1e-6), "",
        dict(kind="reference", source=model.cut_list_sha256, section=section, scene_datum_offsets_mm=offsets,
             physical_connections=False, engineering_release=False), reference_parent=model)


def _dual_inputs(facade, design, spec, data, token):
    from ..m4_cad_sw.campaign import transport_inventory
    from ..m4_cad_sw.compiler import compile_level3_graph_to_sw_ir
    from .native_package import build_package
    from ..m1_physics.graph_dsl import h
    from .search import dual_paths

    sealed = checked_manifest(facade, design, spec, data)
    layout, shop = data[:2]
    rows = [p for p in shop["parts"] if not p["group"].startswith(("10_", "11_"))]
    details = dict(transport=transport_inventory(rows, layout), rails_mm=list(layout["rails"]),
                   modules_mm=[[float(a), float(b), bool(steps)] for a, _, b, _, steps in h.modules(layout)],
                   source_manifest_sha256=sealed.manifest_sha256, engineering_release=False)
    model = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=rows, physics_sha256=data[-1],
                                         workspace_root=facade.sw_workspace_root, run_id=token, source_details=details)
    if (model.cut_list_sha256 != sealed.cut_list_sha256 or model.physics_sha256 != sealed.physics_sha256
            or model.structural_graph_sha256 != sealed.structural_graph_sha256):
        raise ValueError("isolated CAD run changed the sealed inventory")
    ref = _scene_reference(model, shop["parts"])
    package = build_package(model, ref)
    paths = dual_paths(dict(cad_summary=dict(assembly_file=model.assembly_file)))
    return model, ref, package, paths


def _build_native(model, ref, package, paths):
    from ..m4_cad_sw.bundle import write
    from .native_package import SurveyBundle
    from ..m4_cad_sw.schema import SW_PYTHON
    from ..m4_cad_sw.session import check_idle

    check_idle()
    folder = Path(model.step_export_file).parent
    if folder.exists() or Path(model.assembly_file).parent.exists():
        raise FileExistsError("native CAD workspace already exists")
    for name, item in (("manifest", model), ("reference", ref), ("package", package)):
        write(folder / (name + ".json"), item, True)
    bundle = SurveyBundle(folder)
    request = dict(folder=str(folder), package_sha256=package["sha256"], confirm_live_cad=True,
                   engineering_release=False)
    process = subprocess.run([SW_PYTHON, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("sw_worker.py"))],
                             input=json.dumps(request).encode("utf8"), cwd=ROOT, capture_output=True,
                             creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    if process.returncode:
        raise RuntimeError("private CAD build or readback failed, see " + str(folder))
    audits = []
    for key, name in (("pure_sldasm", model.design_id), ("bridge_scene_sldasm", bundle.scene)):
        target = bundle.paths[name]
        receipt = bundle.load(name, target)
        proof = receipt["evidence"]
        if (str(target) != paths[key] or not proof["reopened_from_disk"] or not proof["force_rebuild3"]
                or not proof["rebuild"]["clean"] or proof["needs_rebuild_after"] != 0
                or any(proof["interference"]["volume_mm3"].values())):
            raise ValueError("native assembly readback mismatch")
        audits.append(dict(path=str(target), file_sha256=receipt["sha256"],
                           warning_mask=proof["open_warning_mask"], instances=len(proof["leaves"]),
                           receipt=str(bundle.receipt(name)), engineering_release=False))
    html = Path(paths["inspection_html"])
    write_new(html, '<!doctype html><meta charset="utf-8"><title>双装配回读记录</title>'
                    '<h1>双装配回读记录</h1><p>仅供研究复核 · engineering_release: false</p>'
                    + ''.join(f'<h2>{escape(Path(a["path"]).name)}</h2><p>实例数 {a["instances"]}  '
                              f'打开警告掩码 {a["warning_mask"]}</p><code>{a["file_sha256"]}</code>' for a in audits))
    return dict(physics_sha256=model.physics_sha256, dual_assembly_paths=dict(paths, planned_only=False),
                readback=audits, engineering_release=False)


def _shell_inputs(design, spec, data, token):
    from ..m2_core import mechanics
    from ..m4_submodel.joints import extract_innovative_joints
    from ..m4_submodel.schema import DEFAULT_ANSYS_RUNS_DIR
    from ..m4_submodel.shell_geometry import ShellGeometry
    from ..m4_submodel.shell181_compiler import compile_shell181_apdl, lint_apdl_script
    from ..m4_submodel.transfer import recover_transfer, select_cycle

    graph = data[3]
    joints = extract_innovative_joints(spec, dfm=design["selected"]["dfm_audit"], parts=data[1]["parts"])
    _, fields, modal = mechanics.analyze(spec, graph)
    history = mechanics.states(graph)
    # Use working cycles only. A proof overload is not a service fatigue cycle.
    service = [(d, key) for d, key in history if not graph["info"][key]["proof"]]
    indices, _ = select_cycle(graph, service, modal["nominal"])
    root = Path(DEFAULT_ANSYS_RUNS_DIR) / ("wave2_submodel_" + token)
    jobs, excluded = [], []
    for i, joint in enumerate(joints, 1):
        if joint.structural_graph_sha256 != design["structural_graph_sha256"]:
            raise ValueError("foreign SHELL181 joint")
        try:
            ShellGeometry(joint)
        except ValueError as exc:
            # Reject unsupported local transitions, never trim or fabricate a
            # cut. Transfer, APDL and provenance failures still abort the run.
            excluded.append(dict(joint_id=joint.joint_id, reason=str(exc)))
            continue
        transfers = [recover_transfer(joint, graph, fields[k], "%s/%s" % history[k])[0] for k in indices]
        name = f"m4_j{i:02d}"
        folder = root / name
        deck = compile_shell181_apdl(joint, transfers[0], min_boundary_transfer=transfers[1],
                                     jobname=name, workdir=folder)
        lint = lint_apdl_script(deck, jobname=name, require_cycle=True)
        if not lint.passed:
            raise ValueError("invalid SHELL181 cycle")
        jobs.append((name, folder, deck, joint, transfers))
    if not jobs:
        raise ValueError(f"no eligible SHELL181 joint on selected design: {excluded}")
    return jobs, excluded


def _solve_native(jobs, physics):
    from ..m4_submodel import solver
    from ..m4_submodel.goodman_fatigue import assess_cycle, parse_results_summary
    from ..m4_cad_sw.session import check_idle, exclusive_session

    reports = []
    with exclusive_session():
        check_idle()
        solver.preflight()
        jobs[0][1].parent.mkdir(exist_ok=False)
        for name, folder, deck, joint, transfers in jobs:
            check_idle()
            solver.launch(folder, name, deck)
            launch, _, _, raw = solver.read_job(folder, name, deck)
            summary = parse_results_summary(raw.decode("ascii"), joint)
            report, side, _ = assess_cycle(summary, joint, reference_screening_only=True)
            if (not report.reaction_equilibrium.equilibrium_ok or report.welded_fatigue.damage <= 0):
                raise ValueError("SHELL181 equilibrium or cycle rejected")
            binary, independent = solver.check_binary(folder / (name + ".rst"), joint, transfers, summary)
            ticket = solver.archive(folder, name, launch, summary, binary)
            reports.append(dict(joint_id=joint.joint_id, workdir=str(folder), governing_side=side,
                                assessment=report.to_dict(), archive=ticket, binary=binary,
                                independent=independent, engineering_release=False))
    return dict(physics_sha256=physics, reports=reports, engineering_release=False)


def run(facade, design, output_dir, *, cad, confirmed, runner):
    """Injection replaces only external execution. Seals, reconstruction and the lock stay mandatory."""
    flag = "confirm_live_cad" if cad else "confirm_live_solver"
    if confirmed is not True:
        raise PermissionError(f"{flag} must be explicitly true")
    from .model_cache import exclusive
    target = output_folder(output_dir)
    command = "build-sw-dual" if cad else "run-submodel"
    receipt = target / (command + ".json")
    check_design(design)
    with exclusive(output_folder(LIVE_LOCK)):
        if receipt.exists() or receipt.is_symlink():
            raise FileExistsError("choose a new native receipt folder")
        target.mkdir(parents=True, exist_ok=True)
        spec, data = reconstruct(facade, design)
        physics = design["physics_sha256"]
        token = "m4_" + uuid4().hex[:16]
        request = dict(command=command, output_dir=str(target), provenance=design["provenance"],
                       physics_sha256=physics, engineering_release=False)
        if cad:
            model, ref, package, paths = _dual_inputs(facade, design, spec, data, token)
            request.update(manifest_sha256=model.manifest_sha256, reference_sha256=ref.manifest_sha256,
                           package_sha256=package["sha256"], dual_assembly_paths=paths,
                           root_assemblies=package["tree"][-1]["children"], instances=len(model.instances))
        else:
            jobs, excluded = _shell_inputs(design, spec, data, token)
            request.update(element="SHELL181", excluded_joints=excluded, coverage_complete=not excluded, jobs=[
                dict(jobname=name, folder=str(folder), apdl=deck, joint_id=joint.joint_id,
                     load_cases=[t.load_case_id for t in transfers]) for name, folder, deck, joint, transfers in jobs])
        if runner is not None:
            result = runner(_to_plain(request))
        elif cad:
            result = _build_native(model, ref, package, paths)
        else:
            result = _solve_native(jobs, physics)
        require_research_only(result)
        if (not isinstance(result, dict) or result.get("physics_sha256") != physics
                or result.get("engineering_release") is not False):
            raise ValueError("missing or foreign runner receipt")
        response = dict(schema="M4-SW-DUAL-1" if cad else "M4-SUBMODEL-1", command=command,
                        execution_mode="native" if runner is None else "injected_offline",
                        provenance=design["provenance"], receipt_path=str(receipt), engineering_release=False)
        if cad:
            dual = result["dual_assembly_paths"]
            for key in ("pure_sldasm", "bridge_scene_sldasm", "inspection_html"):
                item = PureWindowsPath(dual[key])
                if item != PureWindowsPath(paths[key]) or item.drive.upper() != "E:" or ".." in item.parts:
                    raise ValueError("foreign assembly path")
            if dual.get("bom_excluded_ref") is not True:
                raise ValueError("bridge references must be excluded from the BOM")
            response.update(dual_assembly_paths=dict(paths, planned_only=runner is not None),
                            readback=result.get("readback", []), native_readback_verified=runner is None)
        else:
            reports = result.get("reports")
            if not isinstance(reports, list) or [r["joint_id"] for r in reports] != [j[3].joint_id for j in jobs]:
                raise ValueError("incomplete SHELL181 joint receipt")
            response.update(element="SHELL181", analysis_run=runner is None, reports=reports,
                            excluded_joints=excluded, coverage_complete=not excluded,
                            boundary_source="in_process_peak_and_matched_tare")
        response = _to_plain(response)
        response["receipt_sha256"] = canonical_sha256(response)
        write_new(receipt, response)
        return response
