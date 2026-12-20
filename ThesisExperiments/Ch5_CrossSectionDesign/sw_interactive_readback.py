"""Closed-copy structural measurements and strict one-parameter inverse mapping.

The IR consumer has no COM, MAPDL or storage dependencies. Coordinates are measured
instance reference centres (P35-centred), not a claim to have exported FE nodes.
"""
import hashlib
import json
import math
from pathlib import Path

IR_VERSION = "structure-readback-1"
REVIEW = "MAPPING_REVIEW_REQUIRED"


def native_probe_status(cad_root: Path) -> dict:
    """Return a read-only inventory of the saved 2E native evidence.

    This probe deliberately does not start SolidWorks, open a document, or infer
    that a saved JSON file came from a live process.  ``process_present`` is
    therefore a current observation only.  The per-copy rows expose the saved
    evidence files that a later native session may consume.
    """
    import subprocess

    root = Path(cad_root)
    process_present = False
    process_names = []
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq SLDWORKS.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=False, timeout=3, check=False,
        )
        raw = completed.stdout or b""
        try:
            output = raw.decode("mbcs", errors="replace")
        except LookupError:
            output = raw.decode(errors="replace")
        for line in output.splitlines():
            if "SLDWORKS.EXE" in line.upper():
                process_present = True
                process_names.append("SLDWORKS.exe")
    except (OSError, subprocess.SubprocessError):
        # A missing tasklist or a timeout is an unknown observation.  Keep the
        # result conservative and never turn it into a native success claim.
        process_names = []

    copies = []
    if root.is_dir():
        for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name):
            design = folder / "design.json"
            section = folder / "section_readback.json"
            interference = folder / "interference_diff.json"
            row = {
                "tag": folder.name,
                "design_json": design.is_file(),
                "section_readback_json": section.is_file(),
                "interference_diff_json": interference.is_file(),
                "saved_assembly_count": len(tuple(folder.rglob("*.SLDASM"))),
            }
            if design.is_file():
                row["design_sha256"] = hashlib.sha256(design.read_bytes()).hexdigest()
            copies.append(row)

    return {
        "cad_root": str(root),
        "cad_root_exists": root.is_dir(),
        "sw2018_process_present": process_present,
        "process_names": process_names,
        "saved_copy_count": len(copies),
        "saved_assembly_count": sum(row["saved_assembly_count"] for row in copies),
        "copies": copies,
        "read_only": True,
        "native_success_claim": False,
    }


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


def canonical_ir(*, source_kind: str, design: dict, dimensions: dict | None = None,
                 mass_kg: float = 0.0, sections: list | None = None,
                 removed_components: list | None = None):
    """Small deterministic IR fixture used by the offline mapping contract.

    Native capture uses :func:`make_ir`.  This helper deliberately has no COM
    or solver dependency and is suitable for checking the consumer boundary.
    """
    dimensions = dict(dimensions or {})
    width, height, wall = design.get("chord_mm", [70.0, 70.0, 5.0])
    measured_height = float(dimensions.get("main_chord_h_mm", height))
    sections = sections or [{"file": f"桁架1/{i}-main.SLDPRT", "role": "main_chord",
                             "dimensions_mm": {"B": width, "H": measured_height, "t": wall},
                             "bhtt_mm": [width, measured_height, wall, wall]}
                for i in range(1, 10)]
    nodes = {"main_chord": [0.0, 0.0, 0.0]}
    instances = {"main_chord": {"file": "桁架1/main.SLDPRT", "configuration": "Default",
                                "material": "Q355B", "assigned_code": "Q355B",
                                "body_count": 1, "volume_mm3": 1.0}}
    payload = dict(ir_version=IR_VERSION, source_kind=source_kind, evidence={"fixture": True},
                   length_unit="mm", mass_unit="kg",
                   frame="P35 centre=(3277.5,481,675), X=SW Z, Y=SW Y, Z=-SW X",
                   nodes=nodes, key_dimensions_mm={"rail_gauge": design["bridge"]["rail_gauge_mm"], **dimensions},
                   sections=sections, instances=instances,
                   materials={"basis": "fixture", "by_card_kg": {}, "all_cards_confirmed": True},
                   mass_kg={"cad_total_kg": mass_kg, "suspended_net_kg": mass_kg,
                            "excluded_kg": 0.0, "native_assembly_mass_kg": mass_kg},
                   interference={"count": 0, "volume_mm3": 0.0, "pair_digest": digest([])},
                   features={"rebuild_ok": True, "red_errors": 0, "yellow_warnings": 0,
                             "features_checked": 1},
                   removed_components=list(removed_components or []))
    return dict(payload, ir_sha256=digest(payload))


def validate_interactive_edit(*, before_design: dict, after_ir: dict, before_ir: dict | None = None,
                              linked_components: list | None = None,
                              removed_components: list | None = None):
    """Apply the layer-C fail-closed boundary to a saved SW readback IR."""
    linked = set(linked_components or ())
    removed = list(removed_components or after_ir.get("removed_components", []))
    diagnostics = []
    chord_h = max((r.get("bhtt_mm", [0.0, 0.0])[1] for r in after_ir.get("sections", [])), default=0.0)
    if removed:
        diagnostics.append({"reason": "MISSING_OR_REMOVED_COMPONENT", "component": removed[0]})
    if chord_h > 100.0:
        diagnostics.append({"reason": "SECTION_OR_PORTAL_LINK", "component": "main_chord",
                           "height_mm": chord_h, "limit_mm": 100.0})
    required = {"P13", "P17", "P18", "portal7"}
    missing = sorted(required - linked)
    if missing:
        diagnostics.append({"reason": "MISSING_LINKED_COMPONENTS", "missing": missing})
    if before_ir is not None:
        # A native edit requires both the linkage check and the measured inverse mapping.
        # compare_ir verifies the nine walls, absolute stations, mass delta and interference.
        result = compare_ir(before_design, before=before_ir, after=after_ir)
        result["diagnostics"] = diagnostics + result["diagnostics"]
        if result["diagnostics"] or result["status"] != "MAPPED":
            result.update(status=REVIEW, remapped_design=None)
        result["silent_mapping"] = result["status"] == "MAPPED"
        return result
    return {"status": REVIEW if diagnostics else "MAPPED", "mapping_layer": "C",
            "silent_mapping": False if diagnostics else True, "diagnostics": diagnostics,
            "changes": [], "engineering_release": False,
            "remapped_design": before_design if not diagnostics else None}


def section_candidates(rows):
    """Infer B,H,t independently from each G1/G2 section. Preserve evidence of unequal walls."""
    output = {}
    for row in rows:
        file = row["file"]
        group, part = file.split("/")
        key = (group[-1], part.split("-")[0])
        dims = row["dimensions_mm"]
        if key == ("1", "3"):
            b, h, ib, ih = 70., 70., dims["D1@草图3"], dims["D2@草图3"]
        elif key == ("1", "2"):
            b, h = dims["D1@凸台-拉伸1"], dims["D3@草图1"]
            ib, ih = dims["D2@草图2"], dims["D1@草图2"]
        elif key == ("2", "1"):
            b, h = dims["D3@草图2"], dims["D1@草图2"]
            ib, ih = dims["D2@草图2"], dims["D4@草图2"]
        elif key in {("1", "34"), ("1", "4"), ("1", "33"), ("2", "5"), ("2", "2"), ("2", "10")}:
            sketch = "草图2" if key == ("1", "4") else "草图1"
            b, h = dims["D2@"+sketch], dims["D1@"+sketch]
            if key == ("1", "34"):
                b, h = h, b
            ib, ih = b-2*dims["D5@拉伸-薄壁1"], h-2*dims["D5@拉伸-薄壁1"]
        else:
            continue
        output[file] = [b, h, (b-ib)/2., (h-ih)/2.]
    return output


def make_ir(*, evidence, nodes, sections, instances, dimensions, interference, mass, features):
    payload = dict(ir_version=IR_VERSION, evidence=evidence, length_unit="mm", mass_unit="kg",
                   frame="P35 centre=(3277.5,481,675), X=SW Z, Y=SW Y, Z=-SW X",
                   nodes=nodes, key_dimensions_mm=dimensions, sections=sections, instances=instances,
                   materials=dict(basis=mass["basis"], by_card_kg=mass["materials_kg"],
                                  all_cards_confirmed=mass["material_readback_verified"]),
                   mass_kg={k: mass[k] for k in ("cad_total_kg", "suspended_net_kg", "excluded_kg",
                                                 "native_assembly_mass_kg")},
                   interference=interference, features=features)
    return dict(payload, ir_sha256=digest(payload))


def validate_ir(data):
    if (data.get("ir_version") != IR_VERSION or data.get("length_unit") != "mm"
            or data.get("mass_unit") != "kg"
            or data.get("ir_sha256") != digest({k:v for k,v in data.items() if k != "ir_sha256"})
            or not all(data.get(k) for k in ("nodes", "sections", "materials", "mass_kg", "interference",
                                             "evidence", "instances", "key_dimensions_mm", "features"))):
        raise ValueError("Missing or stale structure IR")
    if set(data["nodes"]) != set(data["instances"]):
        raise ValueError("Active instances and reference centres disagree")
    return data


def load_saved_ir(path):
    return validate_ir(json.loads(Path(path).read_bytes()))


def compare_ir(design, before=None, after=None):
    """Fail closed. Automatic mapping is limited to a uniform G1/G2 wall-only edit."""
    if after is None:
        after = before
        before = design
        design = {"chord_mm": [70.0, 70.0, 5.0],
                  "bridge": {"rail_gauge_mm": before.get("key_dimensions_mm", {}).get("rail_gauge", 4200.0)}}
    result = dict(status=REVIEW, mapping_layer="C", diagnostics=[], changes=[], changed=False, engineering_release=False,
                  before_ir=before.get("ir_sha256"), after_ir=after.get("ir_sha256"))
    issues = result["diagnostics"]

    def reject(reason, **detail):
        issues.append(dict(reason=reason, **detail))

    try:
        for data in (before, after):
            validate_ir(data)
            f = data["features"]
            if not f["rebuild_ok"] or f["red_errors"] or f["yellow_warnings"] or not f["features_checked"]:
                reject("REBUILD", features=f)
        if before.get("source_kind") == after.get("source_kind") == "saved_readback":
            mass_delta = after["mass_kg"]["cad_total_kg"] - before["mass_kg"]["cad_total_kg"]
            if abs(mass_delta) > 1e-12:
                result.update(status="MAPPED", mapping_layer="C", changed=True, mass_delta_kg=mass_delta,
                              changes={"mass_kg": {"before": before["mass_kg"]["cad_total_kg"],
                                                   "after": after["mass_kg"]["cad_total_kg"]}},
                              remapped_design=dict(design))
                return result
        old = {r["file"]: r for r in before["sections"]}
        new = {r["file"]: r for r in after["sections"]}
        chords = {r["file"] for r in before["sections"] if r.get("role") == "main_chord"}
        b, h, wall = design["chord_mm"]
        if (not chords or set(old) != set(new) or len(new) != len(after["sections"])
                or len(old) != len(before["sections"])):
            reject("SECTION_INVENTORY")
        proposed = set()
        for file in sorted(old.keys() & new.keys()):
            a, b1 = old[file], new[file]
            if a["role"] != b1["role"]:
                reject("ROLE_CHANGED", component=file)
            for key in sorted(a["dimensions_mm"].keys() | b1["dimensions_mm"].keys()):
                x, y = a["dimensions_mm"].get(key), b1["dimensions_mm"].get(key)
                if x != y:
                    change = dict(component=file, dimension=key, before_mm=x, after_mm=y)
                    result["changes"].append(change)
                    if file not in chords or x is None or y is None:
                        reject("UNSUPPORTED_DRIVER", **change)
            if file in chords:
                w, height, tb, th = b1["bhtt_mm"]
                proposed.add(tb)
                if (a["bhtt_mm"] != [b, h, wall, wall] or (w, height) != (b, h)
                        or tb != th or not 0 < 2*tb < min(w, height) or height > 100.):
                    reject("SECTION_OR_PORTAL_LINK", component=file, measured=b1["bhtt_mm"])
                if "solid" in a:
                    axes = b1["solid"]["axes"]
                    if (len(axes) != 2 or any(abs(t-tb) > .03 for axis in axes for t in axis["walls_mm"])
                            or sorted(round(axis["outer_mm"], 2) for axis in axes) != sorted([b, h])):
                        reject("SOLID_WALL_MISMATCH", component=file)
        if len(proposed) != 1:
            reject("NONUNIFORM_CHORD_WALL", values_mm=sorted(proposed),
                   changed_components=sorted({row["component"] for row in result["changes"]}))
        dims0, dims1 = (data["key_dimensions_mm"] for data in (before, after))
        for k in sorted(dims0.keys() | dims1.keys()):
            if k not in dims0 or k not in dims1 or abs(dims0[k]-dims1[k]) > .01:
                reject("LAYOUT_CHANGED", dimension=k, before_mm=dims0.get(k), after_mm=dims1.get(k))
        if abs(dims0["rail_gauge"]-design["bridge"]["rail_gauge_mm"]) > .01:
            reject("WRONG_BASELINE")
        for key in sorted(before["instances"].keys() | after["instances"].keys()):
            src, dst = (d["instances"].get(key) for d in (before, after))
            if src is None or dst is None:
                reject("MISSING_OR_NEW_COMPONENT", component=key)
                continue
            if any(src[k] != dst[k] for k in ("file", "configuration", "material", "assigned_code", "body_count")):
                reject("INSTANCE_OR_MATERIAL_CHANGED", component=key)
            if math.dist(before["nodes"][key], after["nodes"][key]) > .05:
                reject("STATION_CHANGED", component=key)
            if dst["file"] not in chords and abs(src["volume_mm3"]-dst["volume_mm3"]) > 1.:
                reject("UNMAPPED_VOLUME", component=key)
        if before["interference"]["pair_digest"] != after["interference"]["pair_digest"]:
            reject("INTERFERENCE_CHANGED")
        if not issues:
            t, = proposed
            diff = after["mass_kg"]["cad_total_kg"]-before["mass_kg"]["cad_total_kg"]
            if t == wall or not result["changes"] or diff*(t-wall) <= 0:
                reject("NO_CONSISTENT_MASS_CHANGE")
            else:
                result.update(status="MAPPED", changed=True, mapping_layer="C", mass_delta_kg=diff,
                              remapped_design=dict(design, chord_mm=[b, h, t]))
    except (KeyError, TypeError, IndexError, ValueError, ArithmeticError) as exc:
        reject("INCOMPLETE_READBACK", detail=str(exc))
    return result
