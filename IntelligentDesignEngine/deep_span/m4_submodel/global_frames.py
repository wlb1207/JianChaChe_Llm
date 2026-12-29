"""Reproduce the selected archived frames and retain the exact peak/tare cut data."""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

import numpy as np

from ... import ROOT as REPO
from .. import ansys_compiler as ac
from ..m1_physics import graph_dsl as dsl
from ..m1_physics import native
from .joints import ROOT, SPLICE, STAY, extract_innovative_joints
from .schema import DEFAULT_ANSYS_RUNS_DIR
from .transfer import recover_transfer, select_cycle

WIDE = "M1_L3_STAY_WIDE_45_2M"
CASES = {ROOT: ("F06", "w2_root"), STAY: (WIDE, "w2_stay"), SPLICE: ("F05", "w2_splice")}
DOCS = REPO / "docs"
FIELD_COLUMNS = ("x_mm", "y_mm", "z_mm") + tuple(
    f"{step}_{source}_{key}"
    for step in ("peak", "tare")
    for source in ("m2", "beam188")
    for key in ("ux_mm", "uy_mm", "uz_mm", "rotx_rad", "roty_rad", "rotz_rad")
)


def _field_table(nodes, arrays):
    """Round-trip all six components at *both* ends, including endpoint cuts."""
    matrix = np.column_stack([nodes, *arrays])
    if matrix.shape != (len(nodes), len(FIELD_COLUMNS)) or not np.isfinite(matrix).all():
        raise ValueError("incomplete global field")
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow((*FIELD_COLUMNS, "engineering_release"))
    for row in matrix.tolist():
        writer.writerow([*row, False])
    return output.getvalue()


def _load_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _select(rows, key, value):
    matches = [r for r in rows if r[key] == value]
    if len(matches) != 1:
        raise ValueError(f"expected one archived {key}={value}")
    return matches[0]


def _source(kind):
    from ..m2_core import active_mf_agent as agent
    from ..m3_blind import protocol

    name, _ = CASES[kind]
    if kind == ROOT:
        origin = DOCS / "m3_blind" / "promotions.json"
        chosen = _select(ac.read(origin)["champions"], "bridge_id", name)
        spec = agent.apply_t3(protocol.brief(name)[0], chosen["recipe"])
        attempts = _load_rows(origin.with_name("native_solver_attempts.csv"))
        row = _select([x for x in attempts if x["disposition"] == "ACCEPTED"], "trial_id", chosen["trial_id"])
        folder = Path(row["target"])
        audit = ac.read(folder / "audit.json")
        hashes = audit["files_sha256"]
        if (
            hashes["frame.inp"] != row["input_sha256"]
            or hashes["frame.out"] != row["frame_out_sha256"]
            or ac.seal(dsl.stock_record(spec)) != chosen["structural_graph_sha256"]
        ):
            raise ValueError("M3 promotion provenance mismatch")
        return spec, origin, folder, hashes, chosen["physics_sha256"], None
    if kind == STAY:
        origin = DOCS / "deep_span_m1_physics_evidence.json"
        job = ac.read(origin)["jobs"][name]
        spec = next(s for s in dsl.level3_fleet() if s.name == name)
        return spec, origin, Path(job["native_folder"]), job["result"]["files_sha256"], None, None
    origin = DOCS / "l4_wave1" / "l4_a_physics_evidence.json"
    data = ac.read(origin)
    candidate = _select(data["candidate_records"], "bridge_id", name)
    archive = _select(data["native_archives"], "source_candidate", name)
    if archive["status"] != "NATIVE_SOLVED" or archive["toy_deck"] or archive["engineering_release"]:
        raise ValueError("not a full non-release native frame")
    spec = agent.apply_t3(protocol.brief(name)[0], candidate["recipe"])
    return (
        spec,
        origin,
        Path(archive["ansys_folder"]),
        archive["native_files_sha256"],
        archive["physics_sha256"],
        candidate["dfm"],
    )


def solve_frame(kind):
    """Recreate original case order before solving the M2 global frame.

    Extra M2 proof vectors required for its overturning checks do not expand
    the archived load envelope. Settlement stays as recorded in that frame.
    """
    from ansys.mapdl import reader

    from ..m2_core import mechanics
    from ..m3_blind import screen

    spec, origin, folder, hashes, physics, archived_dfm = _source(kind)
    if Path(DEFAULT_ANSYS_RUNS_DIR) not in folder.parents:
        raise ValueError("foreign frame archive")
    files = {}
    for name in ("graph.json", "frame.inp", "frame.out", "frame.err", "static0.rst"):
        files[name] = ac.sha(folder / name)
        if files[name] != hashes[name]:
            raise ValueError(f"{folder.name}: changed native {name}")
    launch = ac.read(folder / "launch.json")
    if launch["exit_code"] != 0 or launch["input_sha256"] != files["frame.inp"]:
        raise ValueError("unverified global solve")
    spec_graph = ac.read(folder / "graph.json")
    if kind == ROOT:
        layout, shop, items, g, identity = screen.prepare(spec)
    else:
        layout, shop = dsl.fabricate(spec)
        items = mechanics.md.takeoff(shop["parts"])
        g = native.model(spec, layout, items)
        identity = mechanics.identity(spec, g, items).physics_sha256
    g.update(spec=dsl.stock_record(spec), cut=spec_graph["cut"], step=spec_graph["step"])
    if (
        (physics and identity != physics)
        or ac.seal(g) != files["graph.json"]
        or native.deck(g, spec) != (folder / "frame.inp").read_bytes()
    ):
        raise ValueError("native deck or physical graph mismatch")
    history = native.states(g)
    if not any(m["proof"] for m in g["info"].values()):
        mechanics.add_proof_cases(spec, g, layout, items)
    basis = mechanics.factor(spec, g)
    _, fields, modal = mechanics.analyze(spec, g, basis=basis)
    indices, envelope = select_cycle(g, history, modal["nominal"])
    dfm = None
    if archived_dfm:
        from ..l4_physics.dfm_logistics import audit_dfm

        dfm = audit_dfm(g, basis, fields, spec)[0].record()
        if (
            not dfm["passed"]
            or not np.allclose(dfm["segment_lengths_mm"], archived_dfm["segment_lengths_mm"])
            or any(
                not math.isclose(a[k], b[k], rel_tol=1e-7, abs_tol=1e-6)
                for a, b in zip(dfm["splice_stations"], archived_dfm["splice_stations"], strict=True)
                for k in ("x_mm", "segment_left_mm", "segment_right_mm", "moment_nmm")
            )
        ):
            raise ValueError("transport station replay failed")
    origin_x = max(spec.rails.positions) if kind == ROOT else min(spec.rails.positions)
    joint = next(
        q
        for q in extract_innovative_joints(spec, dfm=dfm, parts=shop["parts"], rail_x_mm=origin_x)
        if q.joint_kind == kind
    )
    raw = reader.read_binary(str(folder / "static0.rst"))
    nn = len(g["nodes"])
    if not np.allclose(raw.mesh.nodes[:nn], g["nodes"], rtol=0, atol=1e-6) or not np.array_equal(
        raw.time_values, np.arange(1, len(history) + 1)
    ):
        raise ValueError("global binary geometry or state history mismatch")
    records = []
    transfers = []
    selected_fields = []
    for idx in indices:
        pair = native.states(g)[idx]
        label = "%s/%s" % pair
        selected = history.index(pair)
        transfer, traces = recover_transfer(joint, g, fields[idx], label)
        transfers.append(transfer)
        # Cross-check the actual archived BEAM188 set. M2 values, not the
        # archive values, drive the local boundary in both steps.
        other = ac._dof(raw, selected, nn)
        selected_fields.extend((fields[idx], other))
        native_cut, _ = recover_transfer(joint, g, other, label)
        info = g["info"][pair[1]]
        records.append(
            dict(
                load_case_id=label,
                settlement_mm=float(pair[0]),
                native_set=selected + 1,
                conditions={
                    k: info[k]
                    for k in (
                        "live_kn",
                        "baseline",
                        "proof",
                        "wind_n",
                        "slope_rad",
                        "boundary",
                        "brake_g",
                        "drive_g",
                    )
                },
                field_sha256=ac.seal(fields[idx]),
                native_field_sha256=ac.seal(other),
                transfer=transfer.to_dict(),
                end_fields=traces,
                archived_beam188_stations=[s.to_dict() for s in native_cut.stations],
                max_abs_field_difference_mm=float(np.max(np.abs(fields[idx, :, :3] - other[:, :3]))),
                max_abs_field_difference_rad=float(np.max(np.abs(fields[idx, :, 3:] - other[:, 3:]))),
            )
        )
    source = dict(
        design_id=spec.name,
        structural_graph_sha256=joint.structural_graph_sha256,
        physics_sha256=identity,
        native_dir=str(folder),
        native_files_sha256=files,
        origin=origin.relative_to(REPO).as_posix(),
        origin_sha256=ac.sha(origin),
        graph_nodes=nn,
        graph_beams=len(g["beams"]),
        native_states=len(history),
        nodes_sha256=ac.seal(g["nodes"]),
        native_order=["%s/%s" % pair for pair in history],
        m2_states=len(fields),
        envelope_mpa={"%s/%s" % pair: float(envelope[i]) for i, pair in enumerate(history)},
        governing_mpa=float(envelope.max()),
        states=records,
        dfm=dfm,
        engineering_release=False,
    )
    return joint, transfers, source, _field_table(g["nodes"], selected_fields)
