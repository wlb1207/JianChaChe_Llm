"""Read-only recheck of the 31.6 m demo and its CAD/physics/delivery cross-references."""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path, PureWindowsPath
import re
import sys
from xml.etree import ElementTree as XML
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from IntelligentDesignEngine.deep_span.m4_facade import UnifiedChiefFacade
from IntelligentDesignEngine.deep_span.m4_facade.contracts import (
    PROVENANCE_KEYS, neutral_copy, require_research_only)
from IntelligentDesignEngine.deep_span.m4_facade.universal import check_design


def require(ok, what):
    if not ok:
        raise ValueError(what)


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def check(folder):
    app = UnifiedChiefFacade()

    def read(name):
        value = json.loads((folder / name).read_bytes())
        if str(name).endswith(".sw_build_plan.json"):
            # Native SW custom properties are strings. Require the exact text
            # in that slot, then check all other fields as strict JSON booleans.
            require_research_only({k: v for k, v in value.items() if k != "steps"})
            labels = []
            for step in value["steps"]:
                props = step.get("custom_properties", {})
                if "engineering_release" in props:
                    labels.append(props["engineering_release"])
                require_research_only({k: v for k, v in props.items() if k != "engineering_release"})
                require_research_only({k: v for k, v in step.items() if k != "custom_properties"})
            require(labels and all(label == "false" for label in labels), "CAD text flag")
        else:
            require_research_only(value)
        require(value["engineering_release"] is False, str(name))
        return value

    inventory = {}
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        if path.suffix == ".docx":
            with ZipFile(path) as word:
                require(word.testzip() is None, "broken OOXML")
                raw = "\n".join(word.read(p).decode("utf8") for p in word.namelist() if p.endswith(".xml"))
                for p in word.namelist():
                    if p.endswith(".xml"):
                        XML.fromstring(word.read(p))
        else:
            raw = path.read_text(encoding="utf-8-sig")
        if path.suffix == ".json":
            read(path.relative_to(folder))
        require("engineering_release" in raw and not re.search(r"engineering_release\W{1,10}true\b", raw, re.I),
                "missing research disclosure: " + path.name)
        require(neutral_copy(raw) == raw and neutral_copy(path.name) == path.name, "manufacturer label")
        inventory[path.relative_to(folder).as_posix()] = digest(path)

    run, first, design = read("run.json"), read("initial_design.json"), read("steered_design.json")
    check_design(first)
    check_design(design)
    env = read("section/envelope.json")
    require(len(env["obstacles"]) == 1 and env["span_m"] == 31.6 and env["rails"] == 3, "wrong survey")
    require(run["source_sha256"] == digest(folder / "custom_31_6.dxf"), "input DXF identity")
    source = app.parse_dxf(dxf_path=folder / "custom_31_6.dxf", span_m=31.6, rail_count=3, name=env["name"])
    require(source["envelope"] == env == design["envelope"] == first["envelope"], "envelope drift")
    require(source["svg"] == (folder / "section/overlay.svg").read_text(encoding="utf8"), "overlay drift")
    require(design == read("delivery/design.json") and env == read("delivery/envelope.json"), "archive drift")
    revision = app.steering(run["steering_text"], design=first)
    require(revision.pop("design") == design and dict(revision, status="PASS") == read("steering.json"), "steering")
    require(first["selected_design_id"] != design["selected_design_id"] == run["selected_id"], "unchanged candidate")
    panel = app.evolution_panel()
    require(panel == design["evolution_panel"] and dict(panel, status="PASS") == read("evolution.json"), "events")
    require(len(panel["heldout_mae_curve"]) == len(panel["sigma_curve"]) == panel["accepted_count"], "chart")
    receipt = read("delivery/receipt.json")
    manifest = read("delivery/replay_manifest.json")
    joints = read("joints/shell181_joints.json")
    provenance = design["provenance"]
    require(run["provenance"] == receipt["provenance"] == joints["provenance"] == provenance, "provenance")
    require(joints["element"] == "SHELL181" and joints["analysis_run"] is False and
            "dfm_bolted_splice_flange" in {j["joint_kind"] for j in joints["joints"]}, "joint extraction")
    require(run["manifest_sha256"] == manifest["manifest_sha256"] == receipt["manifest_sha256"], "manifest")
    verdict = app.verify_replay(folder / "delivery/replay_manifest.json", expected_provenance=provenance)
    require(verdict == receipt["replay"] and dict(verdict, status="PASS") == read("verification.json")
            and verdict["verified"] and verdict["files_valid"] == verdict["files_checked"] == 9, "replay")
    for entry in manifest["files"]:
        require(inventory["delivery/" + entry["relative_path"]] == entry["sha256"], "payload digest")
    chosen = design["selected"]
    ledger = chosen["reaction_gate"]
    rows = ledger["cases"]
    require(ledger["passed"] and ledger["equilibrium_checked"] and len(rows) == ledger["states"]
            == chosen["buckling"]["evaluated_states"] == 132, "incomplete verification")
    for row in rows:
        require(len(row["rail_kn"]) == 3 and len(row["seat_kn"]) == 6
                and min(row["rail_kn"]) >= 6 and min(row["seat_kn"]) > 0
                and 0 <= row["max_residual_error_kn"] <= 1e-5, "reaction gate")
        for i, rail in enumerate(row["rail_kn"]):
            require(abs(sum(row["seat_kn"][2*i:2*i+2]) - rail) < 1e-6, "rail load")
        if row["overturning_group"]:
            require(row["overturning_factor"] >= ledger["limits"][row["overturning_group"]], "overturning")
    ir = read("cad/manifest.json")
    plan = read("cad/" + ir["design_id"] + ".sw_build_plan.json")
    require(plan["manifest_sha256"] == ir["manifest_sha256"] == chosen["cad_summary"]["manifest_sha256"],
            "CAD manifest")
    for key in ("physics_sha256", "structural_graph_sha256"):
        require(plan[key] == ir[key] == provenance[key], "CAD identity")
    for key in ("assembly_file", "step_export_file", "workspace_root"):
        require(PureWindowsPath(ir[key]).drive.upper() == "E:", "native path")
    kit = folder / "delivery"
    paths = {k: kit / v for k, v in receipt["paths"].items()}
    bundle = read("delivery/bundle.json")
    bom = read(paths["bom_json"].relative_to(folder))
    for artifact in (manifest, bundle, bom):
        require(all(artifact[k] == provenance[k] for k in PROVENANCE_KEYS), "four hashes")
    require(digest(paths["bom_csv"]) == bom["csv_sha256"], "BOM bytes")
    csv_rows = list(csv.DictReader(io.StringIO(paths["bom_csv"].read_text(encoding="utf-8-sig"))))
    require(len(csv_rows) == bom["total_line_count"] == len(bom["line_items"]) == receipt["bom_lines"], "line count")
    require(abs(sum(item["total_mass_kg"] for item in bom["line_items"]) - bom["total_mass_kg"]) < 1e-3,
            "BOM sum")
    parts = {part["part_key"]: part for part in ir["parts"]}
    instances = {item["instance_id"]: item for item in ir["instances"]}
    require(len(bundle["members"]) == len(instances) == len(ir["instances"]), "IR to BOM count")
    for member in bundle["members"]:
        node = instances.pop(member["member_id"])
        part = parts[node["part_key"]]
        start, end = member["start_mm"], member["end_mm"]
        mid = [(x + y) / 2 for x, y in zip(start, end)]
        require(abs(math.dist(start, end) - part["length_mm"]) < 1e-4
                and math.dist(mid, node["world_origin_mm"]) < 1e-4
                and member["material"] == node["material_grade"]
                and member["mass_kg_override"] == part["unit_mass_kg"], "member projection")
    require(abs(chosen["metrics"]["mass_kg"] - ir["expected_mass_kg"]) < 1e-3
            and abs(bom["total_member_mass_kg"] - ir["expected_mass_kg"]) < .02, "structure / IR / BOM")
    count = len(XML.parse(paths["drawing_svg"]).findall(".//{*}g[@id='layer-members']/{*}line"))
    require(count == 3 * len(ir["instances"]), "orthographic views")
    return dict(status="PASS", engineering_release=False, verified_files=verdict["files_valid"],
                states=len(rows), rail_values=sum(len(r["rail_kn"]) for r in rows),
                seat_values=sum(len(r["seat_kn"]) for r in rows), instances=len(ir["instances"]),
                member_view_lines=count, bom_rows=len(csv_rows), artifacts=inventory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE / "demo_31_6m")
    print(json.dumps(check(parser.parse_args().folder), indent=2))
