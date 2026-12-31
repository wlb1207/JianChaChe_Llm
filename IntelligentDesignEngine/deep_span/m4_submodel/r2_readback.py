"""Read-only checks against the R2-R2 assembly ledger, without a CAD session."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math

import numpy as np


def checked_bytes(path, digest):
    """Allow line-ending conversion only if it recovers the recorded SHA-256."""
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() == digest:
        return data
    lf = data.replace(b"\r\n", b"\n")
    for version in (lf, lf.replace(b"\n", b"\r\n")):
        if hashlib.sha256(version).hexdigest() == digest:
            return version
    raise ValueError(f"changed evidence {path.name}, SHA-256 mismatch")


def _seats(joint, mates):
    """Both the vehicle and the bridge scene must seat each shank on the same plates."""
    errors = []
    for name in ("pure", "scene"):
        stations = [s for s in mates["splices"][name]
                    if math.isclose(s["x_mm"], joint.joint_origin_global_mm[0], abs_tol=1e-6, rel_tol=0)]
        if len(stations) != 1 or stations[0]["engineering_release"] is not False:
            raise ValueError("unexpected R2 splice station")
        seat = stations[0]
        for plate in (p for p in joint.plates if p.kind == "bolted splice flange"):
            sides = [s for s in seat["sides"] if plate.part in s["flanges"]]
            ribs = {p.part for p in joint.ribs if p.parent == plate.part}
            if (len(sides) != 1 or not ribs.issubset(sides[0]["ribs"])
                    or {k for k, pid in sides[0]["seats"].items() if pid == plate.part}
                    != set(joint.bolt_parts)):
                raise ValueError("R2 seat, M20 stack or rib identity mismatch")
        error = seat["max_seat_error_mm"], seat["max_bore_offset_mm"]
        if not all(0 <= v < .01 for v in error):
            raise ValueError("R2 splice seat or bore outside tolerance")
        errors.append(error)
    return dict(max_seat_error_mm=max(e[0] for e in errors),
                max_bore_offset_mm=max(e[1] for e in errors))


def _end_planes(joint, tubes, mates):
    """Compare the measured face plane, not an arbitrary vertex on that plane."""
    survey = mates["gap"]["r1_end_planes"]
    if survey["engineering_release"] is not False:
        raise ValueError("unexpected R2 cutting-plane audit")
    errors = []
    for tube in tubes:
        faces = survey["ends"][tube.part]
        for face, (p, normal) in zip(faces, tube.end_planes, strict=True):
            delta = np.add(joint.joint_origin_global_mm, p) - face["point_mm"]
            offset = abs(float(np.dot(delta, normal)))
            if (not np.allclose(face["normal"], normal, atol=1e-6, rtol=0)
                    or not 0 <= offset < .01 or not 0 <= face["max_vertex_error_mm"] < .01):
                raise ValueError(f"R2 physical end plane mismatch {tube.part}")
            errors.append(offset)
    return dict(measured_planes=len(errors), max_plane_offset_mm=max(errors))


def verify_cad_rows(joint, occurrences, stock, volumes, mates):
    tubes = [*joint.chords, *joint.stays]
    if joint.leg:
        tubes.append(joint.leg)
    ids = {p.part for p in (*tubes, *joint.plates)} | set(joint.bolt_parts)
    relative, extent = [], []
    for pid in sorted(ids):
        row, part = occurrences[pid], stock[pid]
        volume, step, native = (float(row[k]) for k in ("r1_net_mm3", "step_mm3", "sw_mm3"))
        err, bound = float(row["sw_step_volume_rel"]), float(row["sw_step_bounds_mm"])
        if (row["kind"] != part["kind"] or row["material"] != part["material"]
                or row["callout"] != part["section"] or row["role"] != "vehicle"
                or row["vehicle"] != joint.design_id or row["engineering_release"] != "False"
                or not row["pure_occurrence"] or not row["scene_occurrence"]
                or not all(math.isfinite(v) and v > 0 for v in (volume, step, native))
                or not math.isclose(volume, volumes[pid], rel_tol=2e-7, abs_tol=1e-3)
                or not math.isclose(step, volumes[pid], rel_tol=2e-7)
                or not 0 <= abs(native / step - 1) <= err + 1e-10
                or not 0 <= err <= 1e-4 or not 0 <= bound <= .05):
            raise ValueError(f"R2 occurrence or section mismatch {pid}")
        relative.append(err)
        extent.append(bound)
    return dict(
        part_ids=sorted(ids), max_volume_relative_error=max(relative), max_extent_error_mm=max(extent),
        **_end_planes(joint, tubes, mates), **(_seats(joint, mates) if joint.bolt_count else {}),
        engineering_release=False,
    )


def read_r2_ledger(base, key, vehicle, shop, items, joints):
    v4_path = base / "v4_flagships_evidence.json"
    manifest_path = v4_path if v4_path.is_file() else (base / "r2_flagships_evidence.json")
    raw_manifest = manifest_path.read_bytes()
    manifest = json.loads(raw_manifest)
    if manifest_path == v4_path:
        if (manifest["stage"] != "V4-PROD" or manifest["run_id"] != "v4prod"
                or manifest["vehicles"][key]["vehicle"] != vehicle):
            raise ValueError("wrong V4 CAD ledger")
    elif base.name == "v4_flagships" or manifest["stage"] not in ("R2-R2", "R2-R3"):
        raise ValueError("unexpected flagship archive")
    if manifest["engineering_release"] is not False:
        raise ValueError("unexpected flagship archive")
    files = manifest["file_hashes"]
    csv_name = f"{vehicle}_occurrences.csv"
    gaps_name = f"{vehicle}_mates_gaps.json"
    names = (csv_name, gaps_name, f"{key}_m2.json", f"{key}_integrated.json", f"{key}_occt.json")
    raw = {name: checked_bytes(base / name, files[name]) for name in names}
    mates = json.loads(raw[gaps_name])
    rows = list(csv.DictReader(io.StringIO(raw[csv_name].decode("utf-8-sig"))))
    occurrences = {p["r1_id"]: p for p in rows}
    if len(occurrences) != len(rows) or mates["engineering_release"] is not False:
        raise ValueError("duplicate R2 occurrence or unexpected release")
    stock = {p["id"]: p for p in shop["parts"]}
    volumes = {p["id"]: p["volume_mm3"] for p in items}
    return {
        joint.joint_kind: dict(
            stage=manifest["stage"], files_sha256={name: files[name] for name in names},
            manifest_sha256=hashlib.sha256(raw_manifest).hexdigest(),
            **verify_cad_rows(joint, occurrences, stock, volumes, mates),
        )
        for joint in joints
    }
