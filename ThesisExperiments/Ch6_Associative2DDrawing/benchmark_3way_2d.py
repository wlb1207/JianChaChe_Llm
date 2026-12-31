"""Ch6.2.2/6.2.3 paired drawing benchmark. No CAD, solver or network dependencies.

The default run selects the study population and writes the comparison matrix.
Archived evidence is scored only when explicitly supplied. An external adapter is
opt-in and must live entirely outside the checkout. See BENCHMARK.md.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from itertools import combinations, permutations
import json
import math
from pathlib import Path
import re
from typing import Iterable

if __package__:
    from . import v4_drawing_metadata as v4
    from . import drawing_evidence as evidence
else:
    import v4_drawing_metadata as v4
    import drawing_evidence as evidence

ROOT = Path(__file__).resolve().parents[2]
FLAGSHIPS = ROOT / "docs" / "v4_flagships"
PIPELINES = ("sw_native_associative", "external_step_3view_sandbox", "semantic_ir_mfg_pack")
QUOTAS = {"mitered_chord": 4, "web_diagonal": 5, "splice_flange": 4, "node_gusset": 2,
          "ladder_safety": 5, "wheel_bogie": 4, "walkway_grate": 4, "end_buffer": 2}
SUBASSEMBLIES = ("safety_subassembly", "splice_subassembly")
STRATUM_NAMES = {
    "mitered_chord": "斜切弦杆", "web_diagonal": "斜腹杆", "splice_flange": "螺栓拼接法兰",
    "node_gusset": "节点板", "ladder_safety": "笼梯及安全构件", "wheel_bogie": "车轮及台车零件",
    "walkway_grate": "走道及平台格栅", "end_buffer": "端部缓冲器及支架",
    "safety_subassembly": "安全子装配", "splice_subassembly": "桁架拼接子装配",
}
TOLERANCE_MM = 0.25
METRICS = ("geometry_fidelity_pass_rate", "dimension_completeness_rate", "text_or_view_overlap_rate",
           "bom_property_consistency_rate", "cnc_purity_rate", "wall_time_sec")


@dataclass(frozen=True)
class Target:
    design_id: str
    key: str
    kind: str
    stratum: str
    properties: dict
    quantity: int
    dimensions_mm: dict
    extents_mm: tuple
    components: dict
    cnc_required: bool
    source_digest: str
    holes_mm: tuple = ()
    source_manifest_sha256: str = ""
    instance_ids: tuple = ()
    stock_length_mm: float | None = None
    component_numbers: dict = field(default_factory=dict)

    @property
    def target_id(self) -> str:
        return f"{self.design_id}/{self.key}"

    @property
    def assembly(self) -> bool:
        return self.stratum in SUBASSEMBLIES


def _words(s: str) -> str:
    return re.sub(r"[_\s/-]+", " ", s.lower()).strip()


def _stratum(kind: str, name: str, row: dict, assembly: bool) -> str | None:
    if assembly:
        s = _words(name + " " + kind)
        if "splice" in s:
            return SUBASSEMBLIES[1]
        if any(word in s for word in ("ladder", "safety", "trolley", "cage")):
            return SUBASSEMBLIES[0]
        return None
    s = _words(kind)
    if "chord" in s:
        # The SW compiler uses BlankLength only for a non-square end cut.
        if ("miter" in s or "mitre" in s or "BlankLength@ExtrudeMember" in v4.semantic_dimensions(row)
                or any(row.get("miter_slopes", ())) or any(row.get("miter_slopes_y", ()))
                or any(float(a) != 0 for a in re.findall(r"\d+(?:\.\d+)?", v4.properties(row).get("CutAnglesDeg", "")))):
            return "mitered_chord"
    if "diagonal" in s:
        return "web_diagonal"
    if "splice flange" in s or s == "matched flange":
        return "splice_flange"
    if "gusset" in s:
        return "node_gusset"
    if "buffer" in s:
        return "end_buffer"
    if "grate" in s or "grating" in s:
        return "walkway_grate"
    if any(w in s for w in ("wheel", "bogie", "bearing block", "guide roller", "truck cheek", "axle")):
        return "wheel_bogie"
    if any(w in s for w in ("ladder", "cage", "safety", "anti derail", "wind lock", "hatch", "gate ")):
        return "ladder_safety"
    return None


def _extents(row: dict, dims: dict) -> tuple:
    """Full local extents including finite sloped caps, never the oversize SW blank."""
    if row.get("expected_bounds_mm"):
        lo, hi = row["expected_bounds_mm"]
        result = [b - a for a, b in zip(lo, hi)]
    elif row.get("extents_mm"):
        result = row["extents_mm"]
    elif row.get("contours_mm") and row.get("extrusion_mm"):
        xy = row["contours_mm"][0]
        depth = row["extrusion_mm"]
        sx, sy = row.get("miter_slopes", (0, 0)), row.get("miter_slopes_y", (0, 0))
        z = [(i - .5) * depth + x * sx[i] + y * sy[i] for i in (0, 1) for x, y in xy]
        result = [max(v) - min(v) for v in (*zip(*xy), z)]
    else:
        by_name = {k.split("@")[0]: v for k, v in dims.items()}
        for names in (("PlateLength", "PlateWidth", "PlateThickness"), ("OuterDiameter", "OuterDiameter", "CylinderLength"),
                      ("SectionHeight", "SectionWidth", "MemberLength"), ("length_mm", "width_mm", "height_mm")):
            if all(k in by_name for k in names):
                result = [by_name[k] for k in names]
                break
        else:
            return ()
    if len(result) != 3 or not all(math.isfinite(v) and v > 0 for v in result):
        raise ValueError("Invalid geometric reference")
    return tuple(round(v, 6) for v in result)


def _paths(inputs: Iterable[Path | str]) -> list[Path]:
    paths = set()
    for source in inputs:
        path = Path(source).resolve()
        if path.is_dir():
            paths.update(path.glob("*_sw_readback.json"))
            paths.update(path.glob("manifest.json"))
            paths.update(path.glob("*_manifest.json"))
        elif path.name == "v4_cad_bundles.json":
            for bundle in v4.read_manifest(path)["vehicles"].values():
                paths.add(path.with_name(bundle["design_id"] + "_sw_readback.json"))
        else:
            paths.add(path)
    if not paths:
        raise ValueError("No V4 manifests or readbacks found")
    return sorted(paths)


def _identifier(value: str) -> str:
    if not value or value in (".", "..") or re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or v4.find_vendor_markers(value):
        raise ValueError("Invalid V4 identifier")
    return value


def _inventory(inputs: Iterable[Path | str]) -> list[Target]:
    inventory = {}
    seals = {}
    numbers = defaultdict(dict)
    for path in _paths(inputs):
        data = v4.read_manifest(path)
        design = _identifier(v4.design_id(data) or path.stem.removesuffix("_sw_readback"))
        seal = v4.source_seal(data)
        if seal and seals.setdefault(design, seal) != seal:
            raise ValueError(f"Conflicting V4 manifests for {design}")
        instances = {i["instance_id"]: i for i in data.get("instances", ())}
        package_path = path.with_name("package.json")
        if instances and package_path.is_file() and not data.get("tree"):
            package = v4.read_manifest(package_path)
            if package.get("manifest") != data.get("manifest_sha256"):
                raise ValueError("Assembly tree does not belong to the supplied manifest")
            if package.get("sha256") != v4.canonical_digest({k: v for k, v in package.items() if k != "sha256"}):
                raise ValueError("Assembly tree SHA-256 mismatch")
            data = dict(data, tree=package["tree"])
        for role, key, row in v4.records(data):
            assembly = role == "subassembly"
            props = v4.properties(row)
            if not assembly and (number := props.get("PartNo")):
                if numbers[design].setdefault(number, key) != key:
                    raise ValueError("Ambiguous V4 component number")
            kind = str(row.get("kind") or row.get("category") or key)
            group = _stratum(kind, key, row, assembly)
            if not group:
                continue
            if props.get("BOM") == "Exclude" or row.get("group", "").startswith(("10_", "11_")):
                continue
            key = _identifier(key)
            dims = v4.semantic_dimensions(row)
            components = Counter()
            if assembly:
                occurrence = row.get("creation", {}).get("occurrence", {})
                for member, info in row.get("components", {}).items():
                    if isinstance(info, int):
                        components[member] += info
                    elif not info.get("excluded", False):
                        components[re.sub(r"-\d+$", "", occurrence.get(member, member))] += 1
                if not components and row.get("parts") and instances:
                    members = [instances[k] for k in row["parts"]]
                    components.update(m["part_key"] for m in members)
                    if all("world_bounds_mm" in m for m in members):
                        bounds = [[fn(m["world_bounds_mm"][i][j] for m in members) for j in range(3)]
                                  for i, fn in enumerate((min, max))]
                        row = dict(row, expected_bounds_mm=bounds)
            extents = _extents(row, dims)
            if not dims and extents:
                dims = dict(zip(("length_mm", "width_mm", "height_mm"), extents))
            holes = tuple(tuple(round(float(v), 6) for v in hole[:3]) for hole in row.get("holes_mm", ()))
            cnc = group in ("splice_flange", "node_gusset") or _words(kind) in ("anti derail hook", "rail end buffer bracket")
            ids = tuple(sorted(row.get("instance_ids") or ()))
            stock = row.get("stock_length_mm")
            target = Target(design, key, kind, group, props, int(row.get("instance_count", row.get("count", 1))),
                            dims, extents, dict(components), row.get("cnc_required", cnc),
                            row.get("part_sha256") or row.get("build", {}).get("part_sha256") or v4.canonical_digest(row),
                            holes, seal, ids, stock)
            if (target.quantity < 1 or not isinstance(target.cnc_required, bool)
                    or ids and len(set(ids)) != len(ids) or ids and len(ids) != target.quantity
                    or stock is not None and (not math.isfinite(stock) or stock <= 0)):
                raise ValueError("Invalid target quantity or CNC applicability")
            prior = inventory.get(target.target_id)
            if prior:
                if (prior.stratum != target.stratum or prior.quantity != target.quantity or
                        any(prior.properties[k] != props[k] for k in prior.properties.keys() & props.keys()) or
                        (prior.components and components and prior.components != components) or
                        (not assembly and prior.source_digest != target.source_digest)):
                    raise ValueError(f"Conflicting V4 records for {target.target_id}")
                # A compiled specification and a native readback can complement one another.
                full, other = sorted((target, prior), key=lambda t: (len(t.properties), t.source_digest), reverse=True)
                target = replace(full, properties={**other.properties, **full.properties},
                                 components=full.components or other.components, extents_mm=full.extents_mm or other.extents_mm,
                                 source_manifest_sha256=seal or prior.source_manifest_sha256,
                                 instance_ids=full.instance_ids or other.instance_ids,
                                 stock_length_mm=full.stock_length_mm or other.stock_length_mm,
                                 holes_mm=full.holes_mm or other.holes_mm,
                                 dimensions_mm=full.dimensions_mm or other.dimensions_mm)
            inventory[target.target_id] = target
    return [replace(t, component_numbers={n: k for n, k in sorted(numbers[t.design_id].items()) if k in t.components})
            if t.assembly else t for t in inventory.values()]


def select_targets(manifests: Iterable[Path | str] | Path | str = FLAGSHIPS) -> list[Target]:
    """Fixed quotas, diverse kinds and balanced designs. No replacement across flagships."""
    inputs = [manifests] if isinstance(manifests, (str, Path)) else manifests
    pools = defaultdict(list)
    for candidate in _inventory(inputs):
        pools[candidate.stratum].append(candidate)
    selected, used = [], set()
    designs, kinds = Counter(), Counter()
    for group, quota in {**QUOTAS, **dict.fromkeys(SUBASSEMBLIES, 1)}.items():
        for _ in range(quota):
            eligible = [t for t in pools[group] if t.key.casefold() not in used and t.source_digest not in used]
            if not eligible:
                raise ValueError(f"Insufficient distinct targets for {group} (need {quota})")
            def priority(t: Target):
                # Explicitly include a hoop, a ladder member and a running wheel before other variants.
                role = _words(t.kind)
                preferred = role in ("cage hoop", "ladder stile", "ladder rung", "anti derail hook",
                                     "machined wheel", "bearing block", "wheel flange", "guide roller")
                return kinds[role], not preferred, designs[t.design_id], t.target_id
            chosen = min(eligible, key=priority)
            selected.append(chosen)
            used.update((chosen.key.casefold(), chosen.source_digest))
            designs[chosen.design_id] += 1
            kinds[_words(chosen.kind)] += 1
    return selected


def _dimension_hits(required, named, anonymous):
    """One drawing dimension can satisfy at most one required dimension."""
    missing = set(required)
    for name, value in named.items():
        matches = [k for k in missing if name == k or name.startswith(k + "@")]
        if len(matches) == 1 and abs(required[matches[0]] - evidence._number(value)) <= TOLERANCE_MM:
            missing.remove(matches[0])
    # Ordered matching is maximal for one-dimensional values with the same tolerance.
    values = sorted(map(evidence._number, anonymous))
    i = 0
    for key in sorted(missing, key=lambda k: (required[k], k)):
        while i < len(values) and values[i] < required[key] - TOLERANCE_MM:
            i += 1
        if i < len(values) and abs(values[i] - required[key]) <= TOLERANCE_MM:
            missing.remove(key)
            i += 1
    return sorted(missing)


def _geometry(target: Target, observed: dict, failed: bool):
    expected_count = sum(target.components.values()) if target.assembly else 1
    count = observed.get("body_count")
    multibody = None
    if expected_count and count is not None:
        if type(count) is not int or count < 0:
            raise ValueError("Invalid body count")
        multibody = count == expected_count
    views = observed.get("views_mm")
    if failed or multibody is False:
        return False, multibody
    if not target.extents_mm or views is None or (target.assembly and multibody is None):
        return None, multibody
    # A manufacturing template has one true-size face or axial projection.
    # A labelled section must independently establish its remaining extent.
    profile = observed.get("profile_extents_mm")
    if not target.assembly and profile and len(views) == 1:
        return (len(profile) == 3 and all(length > 0 for length in profile) and
                all(abs(a - b) <= TOLERANCE_MM for a, b in zip(target.extents_mm, profile))), multibody
    # Rotation, projection order and principal view choice are irrelevant to the extents.
    expected = [sorted(pair) for pair in combinations(target.extents_mm, 2)]
    actual = [sorted(map(evidence._number, pair)) for pair in views]
    if len(actual) != 3 or any(len(pair) != 2 or min(pair) <= 0 for pair in actual):
        return False, multibody
    # Sorting pairs alone can swap two views when near-equal axes have opposite rounding errors.
    return any(all(abs(a - b) <= TOLERANCE_MM for ref, obs in zip(expected, order) for a, b in zip(ref, obs))
               for order in permutations(actual)), multibody


def _bom_issues(target, observed):
    props = v4.properties(observed.get("properties", {}))
    issues = set(observed.get("conflicting_properties", []))
    if target.assembly:
        counts = Counter()
        for name, quantity in observed.get("bom_counts", {}).items():
            key = re.sub(r"(?i)\.sldprt$", "", name.strip())
            if type(quantity) is not int or quantity < 1:
                issues.add("component_quantities")
                continue
            counts[target.component_numbers.get(key, key)] += quantity
        if not target.components or counts != target.components:
            issues.add("component_quantities")
    elif "quantity" not in observed and "links_verified" not in observed:
        issues.add("missing_bom")
    if observed.get("links_verified") is False:
        issues.add("unverified_prpsheet")
    if observed.get("bom_matches", 1) != 1:
        issues.add("missing_or_duplicate_row")
    if observed.get("part_key") not in (None, "", target.key):
        issues.add("part_key")
    if "quantity" in observed and (type(observed["quantity"]) is not int or observed["quantity"] != target.quantity):
        issues.add("quantity")
    # Each format must carry the fields that its V4 contract makes available.
    # Also check all additional fields that can be compared with the reference.
    required = {"PartNo", "MaterialGrade"}
    if "links_verified" in observed:
        required.update(target.properties)
    if observed.get("bom_source") == "cut_list.csv":
        required.update(target.properties.keys() & {"SectionSpec", "CutAnglesDeg", "WeldGrade", "CoatingSpec", "NormClauseIds"})
        if target.stock_length_mm is not None and ("stock_length_mm" not in observed or
                abs(observed["stock_length_mm"] - target.stock_length_mm) > TOLERANCE_MM):
            issues.add("stock_length_mm")
    if observed.get("bom_source") == "purchased_bom.csv" and "NormClauseIds" in target.properties:
        required.add("NormClauseIds")
    if "PartNo" not in target.properties and observed.get("part_key") == target.key:
        required.remove("PartNo")
    for key in required | (target.properties.keys() & props.keys()):
        if key == "NormClauseIds" and props.get(key) and target.properties.get(key):
            actual = set(props[key].split(" | "))
            expected = set(target.properties[key].split(" | "))
            if expected == actual or ("group_quantity" in observed and expected <= actual):
                continue
        if key not in props or (key in target.properties and props[key] != target.properties[key]):
            issues.add(key)
    if props.get("BOM") == "Exclude" or props.get("Ref_Only") == "True":
        issues.add("excluded")
    return sorted(issues)


def score_target(target: Target, observed: dict) -> dict:
    v4.require_research_only(observed)
    status = observed["status"]
    row = dict(target_id=target.target_id, status=status, engineering_release=False,
               geometry_fidelity=None, dimensions_matched=0, dimensions_required=0,
               text_or_view_overlap=None, bom_property_consistency=None, cnc_purity=None,
               wall_time_sec=None, multi_body_match=None)
    if status in ("DRY_RUN", "NO_NATIVE_RECEIPTS", "NO_MANUFACTURING_PACK", "MISSING_STEP_INPUT",
                  "NO_ASSEMBLY_EVIDENCE", evidence.UNAVAILABLE):
        return row
    for field_name in ("bom_source", "csv_files", "bom_row_sha256", "bom_fields", "quantity", "stock_length_mm",
                       *evidence.CUT_FIELDS, "consistency_audit_sha256"):
        if field_name in observed:
            row[field_name] = observed[field_name]
    if status == "BOM_ONLY":
        issues = _bom_issues(target, observed)
        row.update(bom_property_consistency=not issues, bom_issues=issues)
        return row
    failed = status != "OBSERVED"
    geometry, bodies = _geometry(target, observed, failed)
    missing = _dimension_hits(target.dimensions_mm, observed.get("dimensions_mm", {}),
                              observed.get("dimension_values_mm", [])) if not failed else sorted(target.dimensions_mm)
    issues = _bom_issues(target, observed)
    overlap = observed.get("overlap")
    if overlap is not None and type(overlap) is not bool:
        raise ValueError("Invalid layout observation")
    if not failed and overlap is None:
        boxes = [*observed.get("view_boxes_mm", []), *observed.get("text_boxes_mm", [])]
        overlap = evidence.overlaps(boxes) if boxes else None
    duration = observed.get("wall_time_sec")
    if duration is not None:
        duration = evidence._number(duration)
        if duration < 0:
            raise ValueError("Negative run time")
    row.update(geometry_fidelity=geometry, multi_body_match=bodies, body_count=observed.get("body_count"),
               missing_dimensions=missing, dimensions_matched=len(target.dimensions_mm) - len(missing),
               dimensions_required=len(target.dimensions_mm), text_or_view_overlap=overlap,
               layout_method=observed.get("layout_method"), bom_property_consistency=not issues,
               bom_issues=issues, cnc_purity=observed.get("cnc_pure") is True if target.cnc_required else None,
               wall_time_sec=duration)
    if observed.get("views_mm") is not None:
        row["orthographic_views"] = len(observed["views_mm"])
    if target.holes_mm and "drills_mm" in observed:
        # Separate diagnostic. A clean CNC DXF may still omit a drill or use the wrong diameter.
        actual, expected = sorted(observed["drills_mm"]), sorted(target.holes_mm)

        def drill_match(points):
            return len(points) == len(actual) and all(
                abs(a - b) <= TOLERANCE_MM for hole, drill in zip(sorted(points), actual)
                for a, b in zip(hole, drill, strict=True))

        if "template_to_representative_xyz" in observed:
            signs = observed["template_to_representative_xyz"]
            if (len(signs) != 3 or any(type(x) is not int or x not in (-1, 1) for x in signs)
                    or math.prod(signs) != 1):
                raise ValueError("Invalid rigid template rotation")
            row.update(template_to_representative_xyz=signs, drill_pattern_match_unrotated=drill_match(expected),
                       drills_mm=actual)
            sx, sy, _ = signs
            expected = [(x * sx, y * sy, diameter) for x, y, diameter in expected]
        row["drill_pattern_match"] = drill_match(expected)
    for field_name in ("cnc_present", "drill_count", "missing_formats", "exit_code", "profile_extents_mm",
                       "geometry_method", "mfg_drawing_id", "group_quantity", "views_mm", "links_verified",
                       "resolved_prpsheet", "measured_3d_extents_mm", "extent_method", "artifact_sha256",
                       "source_manifest_sha256", "manifest_differences", "layout_issues", "dimensions_mm",
                       "dimension_values_mm", "conversion"):
        if field_name in observed:
            row[field_name] = observed[field_name]
    return row


def summarize(rows: list[dict]) -> dict:
    """Pool counts, not per-sheet percentages. Missing evidence cannot become a perfect score."""
    counts = {}
    for metric in METRICS[:-1]:
        if metric == "dimension_completeness_rate":
            num = sum(row["dimensions_matched"] for row in rows)
            den = sum(row["dimensions_required"] for row in rows)
        else:
            field = metric.removesuffix("_rate").removesuffix("_pass")
            values = [row[field] for row in rows if row[field] is not None]
            num, den = sum(values), len(values)
        counts[metric] = {"numerator": num, "denominator": den}
    result = {k: round(v["numerator"] / v["denominator"], 6) if v["denominator"] else None
              for k, v in counts.items()}
    times = [r["wall_time_sec"] for r in rows if r["wall_time_sec"] is not None]
    return dict(result, wall_time_sec=round(math.fsum(times), 6) if times else None, timed_targets=len(times),
                counts=counts, targets=len(rows), status_counts=dict(sorted(Counter(r["status"] for r in rows).items())))


def _revision_sources(inputs):
    sources = {}
    for path in _paths(inputs):
        data = v4.read_manifest(path)
        if data.get("schema_version") != "m4_cad_sw.r2" or not data.get("instances"):
            continue
        design = v4.design_id(data)
        if (design in sources or data.get("engineering_release") is not False or
                data.get("units") != "MMGS" or not data.get("manifest_sha256")):
            raise ValueError("Revision pairing needs one sealed MMGS manifest per vehicle")
        # _inventory independently verifies the sibling package seal and its tree.
        package = v4.read_manifest(path.with_name("package.json"))
        nodes = {node["name"]: sorted(node["parts"]) for node in package["tree"]}
        instances = {i["instance_id"]: i for i in data["instances"]}
        parts = {p["part_key"]: p for p in data["parts"]}
        if (len(nodes) != len(package["tree"]) or len(instances) != len(data["instances"])
                or len(parts) != len(data["parts"])):
            raise ValueError("Duplicate revision identifiers")
        sources[design] = path, data, parts, instances, nodes
    return sources


def _revision_pairs(inputs, revised, targets, packs):
    """Retain the original sample. Never join a revised pack by a filename or strip its seal."""
    old, new = _revision_sources(inputs), _revision_sources(revised)
    designs = {t.design_id for t in targets}
    if set(old) != designs or set(new) != designs or set(packs) != designs:
        raise ValueError("Missing or foreign input to revision pairing")
    inventory = {t.target_id: t for t in _inventory(revised)}
    matched, receipts = {}, {}
    for design in sorted(designs):
        _, a, before, old_ids, old_nodes = old[design]
        path, b, after, new_ids, new_nodes = new[design]
        if (not a.get("structural_graph_sha256") or a["structural_graph_sha256"] != b["structural_graph_sha256"]
                or old_ids.keys() != new_ids.keys()):
            raise ValueError("Foreign graph or occurrence inventory")
        pack = packs[design]
        clocks = pack.verify_revision(path)
        receipt = receipts[design] = dict(original_manifest_sha256=a["manifest_sha256"],
            revised_manifest_sha256=b["manifest_sha256"], pack_sha256=pack.pack_sha256,
            consistency_audit_sha256=pack.audit_sha256, engineering_release=False)
        if clocks:
            receipt.update(full_export_sec=clocks["full_export_including_internal_checks_sec"],
                           timings_sha256=v4.file_sha256(path.with_name("timings.json")))
        for target in (t for t in targets if t.design_id == design):
            if target.source_manifest_sha256 != a["manifest_sha256"]:
                raise ValueError("Wrong original sample seal")
            if target.assembly:
                ids = old_nodes[target.key]
                if ids != new_nodes[target.key] or not ids or len(ids) != len(set(ids)):
                    raise ValueError("Revised subassembly membership differs")
                key = target.key
            else:
                ids = list(target.instance_ids)
                keys = {new_ids[i]["part_key"] for i in ids}
                if not ids or len(keys) != 1 or any(old_ids[i]["part_key"] != target.key for i in ids):
                    raise ValueError("Ambiguous revision occurrence match")
                key, = keys
            candidate = inventory[f"{design}/{key}"]
            if (candidate.source_manifest_sha256 != b["manifest_sha256"] or target.stratum != candidate.stratum
                    or target.assembly != candidate.assembly):
                raise ValueError("Recompiled target identity differs")
            changed = []
            for i in ids:
                left, right = old_ids[i], new_ids[i]
                # Ignore the regenerated name and stock allowance only. A change in
                # shape, pose, material, coating, holes or semantic dimensions counts.
                ignore = {"part_key", "part_no", "part_sha256", "file_name", "part_path", "stock_length_mm"}
                original, current = before[left["part_key"]], after[right["part_key"]]
                if (any(v != current.get(k) for k, v in original.items() if k not in ignore) or
                        any(v != right.get(k) for k, v in left.items() if k not in {"part_key", "component_name"})):
                    changed.append(i)
            if not target.assembly and (changed or candidate.instance_ids != target.instance_ids or
                    candidate.extents_mm != target.extents_mm or candidate.dimensions_mm != target.dimensions_mm or
                    candidate.quantity != target.quantity or candidate.cnc_required != target.cnc_required):
                raise ValueError("Changed part cannot be scored as a paired drawing: " + target.target_id)
            ident = "" if target.assembly else after[key].get("mfg_drawing_id", "")
            meta = dict(revised_target_id=candidate.target_id, revised_part_no=candidate.properties.get("PartNo"),
                        revised_manifest_sha256=b["manifest_sha256"], paired_occurrences=len(ids),
                        changed_occurrences=changed, paired_ids_sha256=v4.canonical_digest(ids))
            if clocks and ident:
                meta["generation_ns"] = clocks["by_drawing_ns"][ident]
            matched[target.target_id] = (candidate, meta)
    if len({t.target_id for t, _ in matched.values()}) != len(targets):
        raise ValueError("Non-unique revision mapping")
    return matched, receipts


def run_benchmark(manifests=FLAGSHIPS, *, dry_run=True, native_manifests=(), native_reopen=None, semantic_dirs=(), semantic_manifests=(),
                  sandbox_dir=None, sandbox_cli=None):
    inputs = [manifests] if isinstance(manifests, (str, Path)) else list(manifests)
    targets = select_targets(inputs)
    population = []
    for target in targets:
        ref = asdict(target)
        ids = ref.pop("instance_ids")
        population.append(dict(ref, target_id=target.target_id, type="subassembly" if target.assembly else "part",
                               instance_ids_sha256=v4.canonical_digest(ids) if ids else None, engineering_release=False))
    study = {"schema": "CH6-3WAY-2D-1", "engineering_release": False, "dry_run": dry_run,
             "tolerance_mm": TOLERANCE_MM, "part_count": len(targets) - len(SUBASSEMBLIES),
             "subassembly_count": len(SUBASSEMBLIES), "targets": population,
             "selection_sha256": v4.canonical_digest([t.target_id for t in targets]),
             "reference_sha256": v4.canonical_digest(population), "pipelines": {}}
    external = evidence.ExternalSandbox(sandbox_dir, sandbox_cli)
    native = {} if dry_run else evidence.native_index(native_manifests)
    if not dry_run and native_reopen:
        if len(native_manifests) != 1:
            raise ValueError("One native run is required for the independent drawing readback")
        study["native_run"] = evidence.verify_native_reopen(native_manifests[0], native_reopen,
                                                            [t.target_id for t in targets])
    packs = {} if dry_run else evidence.pack_index(semantic_dirs, {t.design_id for t in targets})
    pairings = {}
    if not dry_run and semantic_manifests:
        pairings, study["semantic_revisions"] = _revision_pairs(inputs, semantic_manifests, targets, packs)
    for pipeline in PIPELINES:
        rows = []
        for target in targets:
            reference, provenance = target, {}
            if pipeline == PIPELINES[1]:
                observation = external.observe(target, dry_run)
            elif dry_run:
                observation = {"status": "DRY_RUN"}
            elif pipeline == PIPELINES[0]:
                observation = evidence.native(target, native)
            else:
                pack = packs.get(target.design_id)
                reference, provenance = pairings.get(target.target_id, (target, {}))
                observation = pack.observe(reference) if pack else {"status": "NO_MANUFACTURING_PACK"}
                if provenance.get("changed_occurrences") and observation["status"] != "MISSING_DRAWING":
                    raise ValueError("Revised assembly geometry is not interchangeable with the native sample")
                if "generation_ns" in provenance and observation["status"] == "OBSERVED":
                    observation["wall_time_sec"] = sum(provenance["generation_ns"].values()) / 1e9
            row = score_target(reference, observation)
            row.update(provenance, target_id=target.target_id)
            rows.append(row)
        study["pipelines"][pipeline] = {"summary": summarize(rows), "parts": summarize(rows[:-2]),
                                        "subassemblies": summarize(rows[-2:]), "rows": rows}
    return study


def _live_notes(study):
    """Explain the recorded denominators and clocks without changing the rubric."""
    lines = ["", "## 实测范围与计时口径", ""]
    native, external, semantic = [study["pipelines"][k]["rows"] for k in PIPELINES]
    run = study.get("native_run")
    if run:
        lines += [
            f"- 原生批次使用 SolidWorks {run['revision']}，单位 {run['units']}。"
            f"{run['saved']} 张图分别保存为 SLDDRW、DWG、PDF，随后只读重开 {run['reopened']} 张，"
            f"打开警告 {run['open_warnings']} 张。逐图导出合计 {run['sheet_sum_sec']:.6f} s，"
            f"加上引用预载和清理后批次共 {run['batch_wall_sec']:.6f} s。"
            f"启动 {run['startup_sec']:.6f} s 与重开校验 {run['readback_sec']:.6f} s 单列。",
            "- 每张图的图号与材料由 $PRPSHEET 解析。重开核对四个视图的模型引用、"
            "关联尺寸、模型属性和 B-Rep 外廓。二维外廓另取三个正投影视图的可见顶点，"
            "三维读数不参与补值。原生重叠率只检查视图边界框和标题栏。",
        ]
        if run["model_blank_notes"]:
            lines.append(f"- {run['model_blank_notes']} 张斜切图重开后保留图纸级坯长说明，"
                         f"其中 {run['model_blank_prefixes']} 处模型尺寸前缀保留。"
                         "拉伸建模坯长、成品外廓和锯切毛坯长含义不同。")
        unmeasured = [str(i) for i, r in enumerate(native, 1) if r.get("geometry_method") == "VERTICES_UNAVAILABLE"]
        if unmeasured:
            lines.append("- 原生序号 " + "、".join(unmeasured) + " 无可用投影顶点，外廓项不计入分母。")
        for i, (r, t) in enumerate(zip(native, study["targets"]), 1):
            if t["type"] == "subassembly" and r.get("body_count") is not None:
                expected = sum(t["components"].values())
                lines.append(f"- 序号 {i} 合并各视图后识别 {r['body_count']}/{expected} 个可见实例。"
                             "遮挡会影响该计数。装配图 BOM 按实际表格行和数量独立核对。")
    converted = [r["conversion"] for r in external if "conversion" in r]
    if converted:
        versions = sorted({r["version"] + " / " + r["mode"] for r in converted})
        lines += [
            "- 外部沙箱运行 " + "、".join(versions) + f"，共 {len(converted)} 份转换回执。"
            "按主图可见轮廓句柄量取三个视图，按图上 DIMENSION 实体量取长度，"
            "重叠检查使用视图框和文字框。源 STEP 的实体数不能代替图上实例数。",
            f"- 外部 CLI 累计 {math.fsum(r['cli_sec'] for r in converted):.6f} s。"
            "主表外部耗时还含启动适配器和提取测量值。STEP 准备时间单列于输入回执。"
            f"共 {sum(r['review_required'] is True for r in converted)} 项需人工复核。"
            "多页输出仅评价三视图主页。",
        ]
        states = Counter(r["draft_state"] for r in converted)
        lines.append("- 外部工具自报的草图状态为 " + "，".join(f"{k} {n} 项" for k, n in sorted(states.items())) + "。")
    revisions = study.get("semantic_revisions")
    if revisions:
        lines.append("- 制造包按 V4.1 重编译，保留原 V4 样本序号。按结构图摘要与实例集合配对，"
                     "逐件核对材料、姿态、型面、孔和语义尺寸。制造图号与下料指标取自新版清单。")
        for design, receipt in sorted(revisions.items()):
            if "full_export_sec" in receipt:
                lines.append(f"- {design} 完整制造包导出 {receipt['full_export_sec']:.6f} s，"
                             f"包摘要为 {receipt['pack_sha256']}。")
        for i, row in enumerate(semantic, 1):
            if row.get("changed_occurrences"):
                lines.append(f"- 序号 {i} 的子装配成员标识未变，其中 {len(row['changed_occurrences'])} 个实例"
                             "的几何已修订。未把新版几何当作旧版关联图的实测证据。")
        purchased = sum(r.get("bom_source") == "purchased_bom.csv" and r["status"] == "MISSING_DRAWING"
                        for r in semantic)
        assemblies = sum(r["status"] == "MISSING_DRAWING" for r, t in zip(semantic, study["targets"])
                         if t["type"] == "subassembly")
        lines.append(f"- 制造包有 {purchased} 个采购件只有采购行，{assemblies} 个子装配缺图。"
                     "缺图项按原规则计入外廓和尺寸分母，重叠率只计有布局证据的图。"
                     "制造图核对真实模板和截面标记，展开料不能直接代表折弯后的外廓。")
        marked = [(i, r) for i, r in enumerate(semantic, 1) if "drill_pattern_match_unrotated" in r]
        if marked:
            raw = sum(r["drill_pattern_match_unrotated"] for _, r in marked)
            aligned = sum(r["drill_pattern_match"] for _, r in marked)
            lines.append(f"- 钻孔诊断直接比较为 {raw}/{len(marked)}，按制造索引记录的刚体旋转换算后为 "
                         f"{aligned}/{len(marked)}。坐标变换不影响 CNC 纯净率。")
            for pos, r in marked:
                if r["drill_pattern_match_unrotated"] != r["drill_pattern_match"]:
                    lines.append(f"- 序号 {pos} 的零件局部坐标到共用下料图的旋转对角元为 "
                                 f"{r['template_to_representative_xyz']}。孔径保持不变。")
        lines.append("- 制造包逐件耗时仅含首次生成下料几何、两种 DXF、SVG 和 PDF 的时间，"
                     "共享表格、磁盘写入和整包校验不分摊。三条路径的计时范围、尺寸语义和布局检测方法不同，"
                     "不可用表内合计直接推算加速倍数。")
    return lines


def _observation_tables(study):
    lines = ["", "## 逐件结果", "",
             "序号对应上表。外廓、BOM 和 CNC 栏的 1 表示通过，重叠栏的 1 表示发现交叠。"
             "0 表示相反结果，— 表示不适用或未测得。尺寸列为匹配数与登记数。"]
    for pipeline, result in study["pipelines"].items():
        lines += ["", "### " + pipeline, "",
                  "| 序号 | 状态 | 外廓 | 尺寸 | 重叠 | BOM | CNC | 耗时 / s |",
                  "|---:|---|---:|---:|---:|---:|---:|---:|"]
        for i, r in enumerate(result["rows"], 1):
            flags = ["—" if r[k] is None else str(int(r[k])) for k in (
                "geometry_fidelity", "text_or_view_overlap", "bom_property_consistency", "cnc_purity")]
            flags.insert(1, f"{r['dimensions_matched']}/{r['dimensions_required']}" if r["dimensions_required"] else "—")
            t = "—" if r["wall_time_sec"] is None else f"{r['wall_time_sec']:.9f}"
            lines.append("| " + " | ".join([str(i), r["status"], *flags, t]) + " |")
    return lines


def markdown(study: dict) -> str:
    targets = study["targets"]
    designs = sorted({t["design_id"] for t in targets})
    codes = {d: f"S{i}" for i, d in enumerate(designs, 1)}
    groups = Counter((t["stratum"], t["design_id"]) for t in targets)
    lines = [
        "# 6.2.2 三条二维出图路径的配对样本",
        "",
        "研究验证稿，engineering_release=false。按零件标识和来源摘要去重，三条路径复用同一有序样本。",
        f"共 {study['part_count']} 个零件和 {study['subassembly_count']} 个子装配，其中 "
        f"{sum(t['cnc_required'] for t in targets)} 个零件适用 CNC 检查。",
        f"样本中有 {sum(bool(t['extents_mm']) for t in targets)} 项具备外廓基准，"
        f"共登记 {sum(len(t['dimensions_mm']) for t in targets)} 个待核对尺寸。",
        "",
        "，".join(f"{codes[d]} 为 {d}" for d in designs) + "。",
        "",
        "| 分层 | " + " | ".join(codes.values()) + " | 合计 |",
        "|---|" + "---:|" * (len(codes) + 1),
    ]
    for key, name in STRATUM_NAMES.items():
        counts = [groups[key, d] for d in designs]
        lines.append("| " + " | ".join([name, *map(str, counts), str(sum(counts))]) + " |")
    lines += [
        "",
        f"样本顺序 SHA-256 为 {study['selection_sha256']}。",
        f"参考量 SHA-256 为 {study['reference_sha256']}。",
        "",
        "## 6.2.3 出图质量与耗时", "",
    ]
    if study["dry_run"]:
        lines += ["**离线预演。仅核对样本与路径，未运行出图程序。表内空值不表示通过或失败。**", ""]
    elif not any(row["status"] == "OBSERVED" for p in study["pipelines"].values() for row in p["rows"]):
        lines += ["**本次未取得可测图纸，不能据此对三条路径的出图质量或耗时排序。**", ""]
    rows = study["pipelines"]["semantic_ir_mfg_pack"]["rows"]
    if any(row["status"] == "BOM_ONLY" for row in rows):
        files = Counter(row.get("bom_source") for row in rows if row["status"] == "BOM_ONLY")
        lines += [f"仅有表格证据的零件中，{files['cut_list.csv']} 项取自下料表，"
                  f"{files['purchased_bom.csv']} 项取自外购件明细表。表格核对不计入图纸、CNC 或计时指标。", ""]
    lines += [
        "| 路径 | 样本 | 外廓符合率 | 尺寸完整率 | 文字或视图重叠率 ↓ | BOM 属性一致率 | CNC 纯净率 | 用时合计 (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for pipeline, data in study["pipelines"].items():
        for label, scope in (("全部", "summary"), ("零件", "parts"), ("子装配", "subassemblies")):
            summary = data[scope]
            values = []
            for metric in METRICS[:-1]:
                rate, n = summary[metric], summary["counts"][metric]
                values.append("—" if rate is None else f"{rate:.2%} ({n['numerator']}/{n['denominator']})")
            elapsed = summary["wall_time_sec"]
            values.append("—" if elapsed is None else f"{elapsed:.6f} ({summary['timed_targets']} 件)")
            lines.append("| " + " | ".join([pipeline, label, *values]) + " |")
    lines += ["", "| 路径 | 证据状态 | 数量 |", "|---|---|---:|"]
    for pipeline, data in study["pipelines"].items():
        for status, n in data["summary"]["status_counts"].items():
            lines.append(f"| {pipeline} | {status} | {n} |")
    lines += [
        "",
        f"三视图外廓与尺寸的绝对误差阈值均为 {study['tolerance_mm']:g} mm。尺寸按逐项匹配数汇总，"
        "其余比率按可评估的目标数计算。重叠率越低越好。括号列出分子和分母，耗时括号列出计时样本数。",
        "无证据的指标以 — 表示。请结合证据覆盖率解读，缺少实测时不得据此比较优劣。",
        "",
        "## 配对样本清单", "",
        "| 序号 | 设计 | 分层 | 零件或子装配 | 图号 | 尺寸项 | 外廓基准 | CNC |",
        "|---:|---|---|---|---|---:|---|---|",
    ]
    for i, t in enumerate(targets, 1):
        lines.append(f"| {i} | {codes[t['design_id']]} | {STRATUM_NAMES[t['stratum']]} | {t['key']} | "
                     f"{t['properties'].get('PartNo', '—')} | {len(t['dimensions_mm'])} | "
                     f"{'有' if t['extents_mm'] else '缺'} | {'是' if t['cnc_required'] else '—'} |")
    if study.get("native_run") or study.get("semantic_revisions"):
        pos = lines.index("## 配对样本清单")
        lines[pos:pos] = _live_notes(study) + [""]
        lines.extend(_observation_tables(study))
    return "\n".join(lines) + "\n"


def write_report(study: dict, out_dir: Path | str) -> tuple[Path, Path]:
    v4.require_research_only(study)
    payload = json.dumps(study, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    report = markdown(study)
    if v4.find_vendor_markers(payload) or v4.find_vendor_markers(report):
        raise ValueError("Non-neutral benchmark report")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    js, md = out / "benchmark_3way_2d.json", out / "benchmark_3way_2d.md"
    js.write_text(payload, encoding="utf-8", newline="\n")
    md.write_text(report, encoding="utf-8", newline="\n")
    return js, md


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append", help="V4 directory, manifest or readback. Repeat to merge.")
    parser.add_argument("--native-manifest", type=Path, action="append", default=[], help="Archived live associative export.")
    parser.add_argument("--native-reopen", type=Path, help="Read-only SLDDRW replay for one complete live batch.")
    parser.add_argument("--semantic-dir", type=Path, action="append", default=[], help="One manufacturing pack or parent of design folders.")
    parser.add_argument("--semantic-manifest", type=Path, action="append", default=[],
                        help="Explicit revised sealed IR per vehicle. Match original occurrences, geometry and package.")
    parser.add_argument("--sandbox-dir", type=Path, help="Optional isolated external CLI directory.")
    parser.add_argument("--sandbox-cli", help="Relative CLI entry inside the external sandbox.")
    parser.add_argument("--dry-run", action="store_true", help="Inventory only. Never run the external CLI.")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / ".build_out" / "benchmark")
    args = parser.parse_args(argv)
    if args.native_reopen and not args.native_manifest:
        parser.error("--native-reopen requires --native-manifest")
    if args.semantic_manifest and not args.semantic_dir:
        parser.error("--semantic-manifest requires a matching --semantic-dir")
    dry = args.dry_run or not (args.native_manifest or args.semantic_dir or args.sandbox_dir)
    try:
        study = run_benchmark(args.manifest or FLAGSHIPS, dry_run=dry, native_manifests=args.native_manifest, native_reopen=args.native_reopen,
                              semantic_dirs=args.semantic_dir, semantic_manifests=args.semantic_manifest,
                              sandbox_dir=args.sandbox_dir, sandbox_cli=args.sandbox_cli)
        js, md = write_report(study, args.out_dir)
    except (OSError, ValueError, KeyError, IndexError) as exc:
        parser.error(str(exc))
    print(f"30+2 targets, dry_run={dry}, engineering_release=false, selection={study['selection_sha256']}")
    for name, result in study["pipelines"].items():
        print(name, result["summary"]["status_counts"])
    print(js)
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
