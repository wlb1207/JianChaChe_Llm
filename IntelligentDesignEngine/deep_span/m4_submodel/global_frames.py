"""V4-PROD replay and matched six-DOF boundary recovery.

Only a live campaign opens the previously archived global BEAM188 RST. Geometry
and APDL compilation are fully offline and require neither a CAD kernel nor MAPDL.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from contextlib import nullcontext
from dataclasses import dataclass
from functools import lru_cache, partial
from inspect import signature
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ... import ROOT as REPO
from .. import ansys_compiler as ac
from ..m1_physics import native
from ..m1_physics.graph_dsl import stock_record
from ..m2_core import mechanics
from .joints import DEFAULT_PRELOAD_N, ROOT, SPLICE, STAY, extract_innovative_joints
from .r2_readback import checked_bytes, read_r2_ledger
from .schema import DEFAULT_ANSYS_RUNS_DIR
from .transfer import check_pair, recover_transfer, select_cycle

CASES = {ROOT: "w2_root", STAY: "w2_stay", SPLICE: "w2_splice"}
DOCS = REPO / "docs"
V4 = DOCS / "v4_flagships"
V4_MANIFEST = "v4_flagships_evidence.json"
FLAGSHIPS = {"fish": "M1_L3_FISHBELLY_35_4M", "custom": "C02_DEEP_TWIN_OBS_38M"}
MAX_FRAME_DU_MM = 1e-5
MAX_FRAME_DROT_RAD = 1e-7
# Cases are distinct local analyses, not post-hoc multipliers on shell stress.
LOAD_CASES = {
    "working_peak": (None, 1.0),
    "full_load": ("RATED", 1.0),
    "half_load": ("RATED", .5),
    "eccentric": ("PATCH", 1.0),
    "braking": ("BRAKE+1", 1.0),
    "braking_negative": ("BRAKE-1", 1.0),
}
FIELD_COLUMNS = ("x_mm", "y_mm", "z_mm") + tuple(
    f"{step}_{source}_{key}"
    for step in ("peak", "tare")
    for source in ("m2", "beam188")
    for key in ("ux_mm", "uy_mm", "uz_mm", "rotx_rad", "roty_rad", "rotz_rad")
)


def _field_table(nodes, arrays):
    matrix = np.column_stack([nodes, *arrays])
    if matrix.shape != (len(nodes), len(FIELD_COLUMNS)) or not np.isfinite(matrix).all():
        raise ValueError("incomplete global field")
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow((*FIELD_COLUMNS, "engineering_release"))
    for row in matrix.tolist():
        writer.writerow([*row, False])
    return output.getvalue()


def vehicle_key(key):
    if key in FLAGSHIPS:
        return key
    for k, name in FLAGSHIPS.items():
        if key == name:
            return k
    raise ValueError(f"unknown V4 vehicle {key}")


def active_docs(key, identity=None):
    """Live compilation must never fall back to a historical global solve."""
    short = vehicle_key(key)
    if identity is not None and ac.read(V4 / f"{short}_m2.json")["physics_sha256"] != identity:
        raise ValueError("V4 physics identity mismatch")
    return V4


def v4_manifest():
    manifest = ac.read(V4 / V4_MANIFEST)
    if (manifest["stage"] != "V4-PROD" or manifest["run_id"] != "v4prod"
            or manifest["engineering_release"] is not False or manifest["wlb_pending"] != 0
            or set(manifest["vehicles"]) != set(FLAGSHIPS)):
        raise ValueError("invalid V4-PROD flagship manifest")
    return manifest


def v4_json(manifest, name):
    return json.loads(checked_bytes(V4 / name, manifest["file_hashes"][name]))


def v4_inputs(key):
    """Rebuild the sealed shop in memory without changing the active fabrication defaults.

    V4.1 changed the guard ends. Bind the original V4.0 Shop locally when the
    revision switch exists. Require exact part and physics identities either way.
    The M2 recipe tag predates v4prod. The manifest and native solve own the run ID.
    """
    from ..m4_cad_sw import r2_physics as r2

    key = vehicle_key(key)
    manifest = v4_manifest()
    entry = manifest["vehicles"][key]
    ref = v4_json(manifest, f"{key}_m2.json")
    archive = v4_json(manifest, f"{key}_integrated.json")
    audit = v4_json(manifest, f"{key}_occt.json")
    spec, env = r2.profile(key)
    with r2.stock_custom_profile(env) if env else nullcontext():
        h = r2.dsl.h
        prepare = mechanics.prepare
        if "legacy_v4_0_guard" in signature(h.Shop).parameters:
            stock = SimpleNamespace(**vars(h))
            stock.generate = h.bind(h.generate, Shop=partial(h.Shop, legacy_v4_0_guard=True))
            fabricate = h.bind(r2.dsl.fabricate, h=stock)
            prepare = h.bind(mechanics.prepare, dsl=SimpleNamespace(fabricate=fabricate))
        data = prepare(spec)
    layout, shop, _, _, identity = data
    if (not spec.name == FLAGSHIPS[key] == entry["vehicle"] == ref["vehicle"] == archive["vehicle"]
            or any(obj["engineering_release"] is not False for obj in (ref, archive, entry, audit, shop))
            or not archive["run_id"] == audit["run_id"] == manifest["run_id"]
            or not archive["all_passed"] or ref["failures"] or not ref["dfm"]["passed"]
            or archive["log"]["error_count"] or archive["log"]["warning_count"]
            or archive["wlb_after"]["pending"] or shop.get("geometry_revision") != "R1"
            or not archive["input_sha256"] == entry["integrated_ansys"]["input_sha256"]
            == archive["files_sha256"]["frame.inp"]
            or not identity == ref["physics_sha256"] == archive["physics_sha256"]
            == entry["physics_sha256"] == audit["physics_sha256"]
            or not ac.seal(shop) == ref["parts_sha256"] == archive["parts_sha256"]
            == entry["parts_sha256"] == audit["occt"]["parts_sha256"]
            or ac.seal(layout["contours"]) != ac.seal(ref["contours"])):
        raise ValueError(f"{key}: V4-PROD physics or fabrication identity mismatch")
    if env and ac.seal(layout["contours"]) != ac.seal(v4_json(manifest, "raw_m2.json")["contours"]):
        raise ValueError("V4 custom bridge geometry mismatch")
    return spec, data, ref, archive, audit


def _reconstruct(key, bolt_preload_n, *, factory_governing=False):
    key = vehicle_key(key)
    spec, data, ref, archive, audit = v4_inputs(key)
    _, shop, items, _, _ = data
    station = None
    if factory_governing:
        factory = v4_json(v4_manifest(), f"{key}_factory_checks.json")
        group = factory["bolt_group_gb50017"]
        if bolt_preload_n != 1000 * group["pretension_kn"]:
            raise ValueError("factory splice requires the V4 bolt pretension in N")
        station = group["station_id"]
    joints = extract_innovative_joints(spec, parts=shop["parts"], dfm=ref["dfm"],
                                       include_splice=True, bolt_preload_n=bolt_preload_n,
                                       splice_station_id=station)
    if tuple(j.joint_kind for j in joints) != tuple(CASES):
        raise ValueError("missing representative V4 joints")
    checks = read_r2_ledger(V4, key, spec.name, shop, items, joints)
    return spec, data, joints, ref, archive, checks, audit


def extract_flagship_joints(vehicle: str, *, bolt_preload_n=DEFAULT_PRELOAD_N):
    """Resolve a short key or the full V4 design_id, and verify the selected CAD rows."""
    return _reconstruct(vehicle, bolt_preload_n)[2]


def _native_file(archive, history, graph):
    from ansys.mapdl import reader

    folder = Path(archive["folder"])
    if (folder.parent != Path(DEFAULT_ANSYS_RUNS_DIR) / "v4_flagships" or archive["run_id"] != "v4prod"
            or folder.name != archive["vehicle"] + "_" + archive["input_sha256"][:12]
            or folder.resolve() != folder):
        raise ValueError("foreign V4 solver directory")
    names = ("graph.json", "frame.inp", "frame.out", "frame.err", "launch.json", "static0.rst")
    for name in names:
        if ac.sha(folder / name) != archive["files_sha256"][name]:
            raise ValueError(f"V4 archive mismatch {name}")
    launch = ac.read(folder / "launch.json")
    if launch["exit_code"] != 0 or launch["input_sha256"] != archive["input_sha256"]:
        raise ValueError("unverified V4 solve")
    result = reader.read_binary(str(folder / "static0.rst"))
    if (not np.allclose(result.mesh.nodes[:len(graph["nodes"])], graph["nodes"], rtol=0, atol=1e-6)
            or not np.array_equal(result.time_values, np.arange(1, len(history) + 1))):
        raise ValueError("global binary geometry or state history mismatch")
    return result


@dataclass
class FlagshipFrame:
    key: str
    joints: tuple
    graph: dict
    fields: np.ndarray
    history: list
    peak_pair: tuple
    envelope: np.ndarray
    record: dict
    archive: dict
    cad_checks: dict
    native_result: object = None

    def indices(self, case):
        if case not in LOAD_CASES:
            raise ValueError("unknown working cycle")
        tag, factor = LOAD_CASES[case]
        if tag is None:
            i, j = self.peak_pair
        else:
            base = self.graph["info"][tag]["baseline"]
            i, j = (self.history.index((0, k)) for k in (tag, base))
        check_pair(self.graph, self.history[i], self.history[j])
        return i, j, factor

    def recover(self, joint, case="working_peak"):
        """Keep baseline loads and interpolate live increment only in the linear global frame."""
        if joint not in self.joints:
            raise ValueError("joint does not belong to the verified V4 shop")
        i, j, scale = self.indices(case)
        graph = self.graph
        nn = len(graph["nodes"])
        transfers, states, columns = [], [], []
        raw = self.native_result
        order = ["%s/%s" % pair for pair in self.history]
        for index in (i, j):
            delta, tag = self.history[index]
            info = graph["info"][tag]
            label = order[index]
            field = self.fields[index]
            if scale != 1 and index == i:
                field = self.fields[j] + scale * (field - self.fields[j])
                label += "_HALF"
            transfer, traces = recover_transfer(joint, graph, field, label)
            transfers.append(transfer)
            conditions = {k: info[k] for k in ("live_kn", "baseline", "proof", "wind_n", "slope_rad",
                                                "boundary", "brake_g", "drive_g")}
            conditions["live_kn"] *= scale
            state = dict(load_case_id=label, source_case_id=order[index], source_set=index + 1,
                         settlement_mm=float(delta), conditions=conditions,
                         field_sha256=ac.seal(field), transfer=transfer.to_dict(), end_fields=traces)
            if raw is not None:
                other = ac._dof(raw, index, nn)
                if scale != 1 and index == i:
                    tare = ac._dof(raw, j, nn)
                    other = tare + scale * (other - tare)
                native_cut, _ = recover_transfer(joint, graph, other, label)
                columns.extend((field, other))
                state.update(
                    native_field_sha256=ac.seal(other),
                    archived_beam188_stations=[s.to_dict() for s in native_cut.stations],
                    max_abs_field_difference_mm=float(np.max(np.abs(field[:, :3] - other[:, :3]))),
                    max_abs_field_difference_rad=float(np.max(np.abs(field[:, 3:] - other[:, 3:]))),
                )
                if (state["max_abs_field_difference_mm"] > MAX_FRAME_DU_MM
                        or state["max_abs_field_difference_rad"] > MAX_FRAME_DROT_RAD):
                    raise ValueError("BEAM188 and M2 global fields disagree")
            states.append(state)
        source = dict(
            key=self.key, design_id=joint.design_id, case=case, live_increment_factor=scale,
            structural_graph_sha256=joint.structural_graph_sha256,
            physics_sha256=self.record["physics_sha256"], parts_sha256=self.record["parts_sha256"],
            fabrication_sha256=joint.fabrication_sha256,
            input_sha256=self.archive["input_sha256"], native_graph_sha256=self.archive["graph_sha256"],
            native_rst_sha256=self.archive["files_sha256"]["static0.rst"],
            native_rst_verified=raw is not None, native_order=order,
            origin=f"docs/v4_flagships/{self.key}_m2.json", run_id=self.archive["run_id"],
            global_folder=self.archive["folder"], guard_revision="V4.0",
            manifest_sha256=self.cad_checks[joint.joint_kind]["manifest_sha256"],
            origin_sha256=self.cad_checks[joint.joint_kind]["files_sha256"][f"{self.key}_m2.json"],
            cad_readback=self.cad_checks[joint.joint_kind],
            graph_nodes=nn, graph_beams=len(graph["beams"]), nodes_sha256=ac.seal(graph["nodes"]),
            envelope_mpa=dict(zip(order, self.envelope.tolist(), strict=True)),
            absolute_governing_case=order[int(self.envelope.argmax())],
            working_governing_case=order[self.peak_pair[0]],
            states=states, dfm=self.record["dfm"], engineering_release=False,
        )
        return tuple(transfers), source, _field_table(graph["nodes"], columns) if columns else None


def prepare_flagship(vehicle, *, verify_native=False, bolt_preload_n=DEFAULT_PRELOAD_N,
                      factory_governing=False):
    """Rebuild V4 stock, global solver input and displacement fields once per vehicle."""
    from ..m4_cad_sw import r2_physics as r2

    key = vehicle_key(vehicle)
    spec, data, joints, record, archive, checks, audit = _reconstruct(
        key, bolt_preload_n, factory_governing=factory_governing)
    graph = data[3]
    solver_graph, deck = r2.solver_inputs(spec, data, audit, integrated=True)
    solver_graph = dict(solver_graph, run_id=archive["run_id"])
    if (hashlib.sha256(deck).hexdigest() != archive["input_sha256"]
            or ac.seal(solver_graph) != archive["graph_sha256"]
            or ac.seal(stock_record(spec)) != joints[0].structural_graph_sha256
            or audit["engineering_release"] is not False):
        raise ValueError("V4 global APDL or graph mismatch")
    history = native.states(graph)
    raw = _native_file(archive, history, graph) if verify_native else None
    _, fields, modal = mechanics.analyze(spec, graph)
    indices, envelope = select_cycle(graph, history, modal["nominal"])
    order = mechanics.states(graph)
    if list(history) != list(order):
        fields = np.asarray([fields[order.index(pair)] for pair in history])
    return FlagshipFrame(key, joints, graph, fields, history, indices, envelope, record, archive, checks, raw)


@lru_cache(maxsize=2)
def _offline_frame(name, preload):
    return prepare_flagship(name, bolt_preload_n=preload)


def flagship_transfer(joint):
    frame = _offline_frame(joint.design_id, joint.bolt_preload_n or DEFAULT_PRELOAD_N)
    return frame.recover(joint)[0][0]
