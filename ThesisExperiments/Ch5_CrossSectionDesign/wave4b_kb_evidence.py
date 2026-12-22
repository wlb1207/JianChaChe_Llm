"""Deterministic Wave 4B KB receipt. Only --write publishes the new receipt.

The 3C and 4A replay callers use their original manifest, per-store ranking and
source bytes. Current shared files are independently checked against 4B.
"""
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from wave4d_source_binding import CURRENT, REVISION, replay_sources, verify_versions
from knowledge_layer import (
    CATALOG, CATALOG_SHA256, ENGINEERING_CATALOG, FIELDS, LAB, MANIFEST, MANIFEST_SHA256,
    REPORT, ROOT, SPACE, STORE_IDS, UnifiedEngineeringKnowledgeService,
)

EVIDENCE = ROOT / "docs/wave4b_kb_evidence.json"
COMMIT = "0baa6bf03b29ad371df08e081ce5df0258dbee03"
BASELINES = {
    "3c": "8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008",
    "4a": "f84a7253e5735a2ec2c5f020ee1ae324a1ce593ca8572c11ea42f4be23d318d1",
}
ORIGINAL_MANIFEST = "9c0f9114e2ed40f557db07757444eccc2283657a2647e607e8f4bbaf92f47bf6"
KB = "LlmWpfPrototype/KnowledgeBase/"
# Neither the locks nor the older evidence can be re-baselined with --write.
PHYSICS = {
    "docs/physics_convention_lock.json": "b152010cac4c20a4a1a2f7c9c03ef48548431c9c281042cb38eda20ac0b8488c",
    "docs/physics_convention_lock.md": "5dae4d305f34a00d983b76e2684618f017d13e447e063b89ff1e2db7d2b319a7",
}
# The 3C digest list predates explicit loader and manifest bindings.
OTHER_BASELINE_BLOBS = {
    LAB + "solver_execution_lock.py": "9e7569d59fbce087e77ab62cb9ada3d3d555ca8e540f8998f32a46bd18d24ad2",
    "LlmWpfPrototype/BridgeFigure.cs": "d92fab958212aa7b7f5fb3036d737169e3c56c1a74f680561eef2b40c7d2a01a",
    MANIFEST: ORIGINAL_MANIFEST,
    LAB + "design_contract.py": "baad28b1ed8588a8272abdbe39026deaf39d4aa623e7d67bf6a9935b37a970bf",
    LAB + "run_section_design.py": "ff30ddecdab969fd51c68e5a8ae16efe2f2752f8ce5cc2ba0e5a3a6f19847b88",
    "LlmWpfPrototype/ViewModels/MainViewModel.AdaptiveLayout.cs": "27a38b13999260732e2cf3c00be1dbfeca62df10cc618aa92b1ce8bc4a9332df",
    "LlmWpfPrototype/ViewModels/MainViewModel.Projects.cs": "c65bba4e4db79b6ae56a94109fa9fe21c70a835418890f28740e7c85859a6728",
    "Tests/RagEntryChecks/Program.cs": "9caac56d6c2f027ed116a1b8f065cd961ee74b2167d8ebbce06f8a7cb67e9e65",
    "LlmWpfPrototype/Services/Rag/KnowledgeBaseLoader.cs": "b6419c1c4658f65bac99f6c2944a21dfc7ec87757ad888f4954a4557af600985",
}
# Only these reviewed paths can have two versions. Every other baseline
# source must still match the exact digest in the historical publication.
SHARED = (
    LAB + "wave3b_closed_loop.py",
    LAB + "knowledge_layer.py", LAB + "wave3a_evidence.py", LAB + "wave3c_evidence.py",
    LAB + "wave4a_ablation_runner.py", LAB + "wave4a_evidence.py",
    "LlmWpfPrototype/MainWindow.xaml", "LlmWpfPrototype/MainWindow.xaml.cs",
    "LlmWpfPrototype/App.xaml.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.CrossSection.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.UnifiedKnowledge.cs",
    "LlmWpfPrototype/Services/Design/CrossSectionClosedLoopBridgeService.cs",
    LAB + "build_parametric_apdl.py", LAB + "dynamic_case_registry.py",
    "LlmWpfPrototype/ViewModels/MainViewModel.LocalKnowledge.cs",
    "LlmWpfPrototype/Services/Knowledge/UnifiedEngineeringKnowledgeService.cs",
    "LlmWpfPrototype/Services/Rag/AutomaticKnowledgeChatService.cs",
    "Tests/PairedV3Checks/Check.cs",
)
SOURCES = SHARED + (
    LAB + "fixtures/wave4a/custom-materials.json",
    LAB + "solver_execution_lock.py",
    "LlmWpfPrototype/BridgeFigure.cs",
    ENGINEERING_CATALOG, MANIFEST, CATALOG, SPACE, REPORT,
    LAB + "clean_pigp_v3_dataset.csv", LAB + "pigp_legacy_217_audit.csv",
    LAB + "wave4b_kb_evidence.py", LAB + "test_wave4b_kb.py",
    "LlmWpfPrototype/LlmWpfPrototype.csproj",
    "LlmWpfPrototype/Presentation/BridgeSectionSchematic.cs",
    "LlmWpfPrototype/Services/Design/VehiclePreviewGeometryBuilder.cs",
    "LlmWpfPrototype/Presentation/Vehicle3DSceneBuilder.cs",
    "LlmWpfPrototype/Presentation/Vehicle3DPreviewControl.cs",
    "LlmWpfPrototype/Presentation/Vehicle3DZoomWindow.xaml",
    "LlmWpfPrototype/Presentation/Vehicle3DZoomWindow.xaml.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.AdaptiveLayout.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.Projects.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.DesignCanvas.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.SectionConversation.cs",
    "Tests/PairedV3Checks/Wave4BDesignCanvasChecks.cs",
    LAB + "wave4b_layout.py", LAB + "test_wave4b_layout.py",
    LAB + "design_contract.py", LAB + "run_section_design.py",
    "LlmWpfPrototype/Services/Knowledge/IWebKnowledgeFallbackService.cs",
    "LlmWpfPrototype/Services/Knowledge/WebKnowledgeFallbackService.cs",
    "LlmWpfPrototype/Services/Rag/KnowledgeBaseLoader.cs",
    "LlmWpfPrototype/Services/Rag/LocalKnowledgeChatService.cs",
    "LlmWpfPrototype/Services/Rag/LocalKnowledgeSearchService.cs",
    "LlmWpfPrototype/Services/Chat/ChatTurnRouter.cs",
    "LlmWpfPrototype/ViewModels/MainViewModel.TaskIsolation.cs",
    "LlmWpfPrototype/Models/ChatMessage.cs", "LlmWpfPrototype/Models/DesignProjectModels.cs",
    "Tests/RagEntryChecks/Program.cs", "Tests/RagEntryChecks/Wave4BKnowledgeChecks.cs",
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def sha256(relative):
    return digest((ROOT / relative).read_bytes())


def git_blob(relative):
    return subprocess.check_output(["git", "cat-file", "blob", COMMIT + ":" + relative], cwd=ROOT)


def sealed_document(wave):
    relative = f"docs/wave{wave}_evidence.json"
    original = git_blob(relative)
    require(digest(original) == BASELINES[wave] and (ROOT / relative).read_bytes() == original,
            f"Sealed {wave} Git or disk bytes differ")
    return json.loads(original)


def sealed_manifest():
    blob = git_blob(MANIFEST)
    require(digest(blob) == ORIGINAL_MANIFEST, "Unrecognized historical rule inventory")
    return json.loads(blob)


def sealed_knowledge_service(root):
    """Re-run the baseline query algorithm on verified inputs, never cached answers."""
    service = UnifiedEngineeringKnowledgeService(root, include_user_data=False)
    service._sealed_manifest = sealed_manifest()
    return service


def verify_shared_sources(current, published, revised):
    """As in 3B, verify both Git LF / historical Windows CRLF and live bytes."""
    require(current.keys() == published.keys(), "Baseline source inventory changed")
    original_hashes = {}
    for name, actual in current.items():
        historical = actual
        if actual != published[name]:
            require(name in SHARED and revised.get(name) == actual, "Unsealed working source: " + name)
            blob = git_blob(name)
            historical = digest(blob)
            if historical != published[name]:
                historical = digest(blob.replace(b"\n", b"\r\n"))
            require(historical == published[name], "Historical source mismatch: " + name)
        original_hashes[name] = historical
    return original_hashes


def verified_historical_sources(wave, current):
    # Verify the entire published 4B payload, not only a self-reported hash map.
    revised = verify_publication()["source_sha256"]
    versions = verify_versions(ROOT, sealed_document("3c")["source_sha256"])
    return verify_shared_sources(replay_sources(current, versions), sealed_document(wave)["source_sha256"], revised)


def standards():
    require(sha256(MANIFEST) == MANIFEST_SHA256, "Rule manifest digest mismatch")
    raw = json.loads((ROOT / MANIFEST).read_bytes())
    packs = raw["packs"]
    require(len(packs) == raw["packCount"] == 9 and raw["totalRuleCount"] == 54, "Expected 9 packs and 54 rules")
    require(packs[:7] == sealed_manifest()["packs"], "Original seven packs changed")
    counts, hashes, chunks = {}, {}, set()
    for pack in packs:
        key = KB + pack["rulesFile"]
        hashes[key] = sha256(key)
        if "rulesSha256" in pack:
            require(hashes[key] == pack["rulesSha256"].lower(), "Key rules digest mismatch: " + key)
        index = json.loads((ROOT / key).read_bytes())
        pid = pack["packId"]
        require(pid not in counts and index["standard"] == pack["standard"], "Invalid pack identity")
        counts[pid] = len(pack["rules"])
        require(counts[pid] == pack["ruleCount"] == len(index["rules"]), "Rule count mismatch: " + pid)
        for rule, definition in zip(pack["rules"], index["rules"], strict=True):
            name = rule["sourceDocument"]
            relative = KB + (pid + "/" if name.startswith("verified/") else "") + name
            require(relative == KB + pid + "/" + definition["file"] and
                    all(rule[k] == definition[k] for k in ("id", "clause", "topic")), "Rule identity mismatch: " + name)
            require(relative not in hashes and rule["chunkId"] not in chunks, "Duplicate rule: " + name)
            chunks.add(rule["chunkId"])
            hashes[relative] = sha256(relative)
            require(hashes[relative] == rule["sha256"].lower(), "Rule bytes changed: " + name)
    require(counts["GB_T_DRAWING_SPEC"] == 4 and counts["GB_4053_2_2009"] == 3 and len(chunks) == 54,
            "4B rule pack mismatch")
    return counts, hashes


def validate_inventory(rows):
    require(tuple(rows) == STORE_IDS and len(STORE_IDS) == 6, "Unexpected store order")
    counts = {store: len(items) for store, items in rows.items()}
    for store, items in rows.items():
        require(items and len({r["SourceId"] for r in items}) == len(items), "Empty or duplicate rows: " + store)
        require(all(r["StoreId"] == store and set(r) == set(FIELDS) and
                    all(isinstance(v, str) and v.strip() for v in r.values()) for r in items),
                "Bad evidence fields: " + store)
    require(counts["standards"] == 54 and min(counts["functional_modules"], counts["simulation_knowledge"]) >= 12,
            "Knowledge coverage incomplete")
    with (ROOT / LAB / "pigp_legacy_217_audit.csv").open(encoding="utf-8-sig", newline="") as stream:
        audit = list(csv.DictReader(stream))
    forbidden = {r["run_tag"].casefold() for r in audit}
    require(len(forbidden) == len(audit) == 217 and all(
        r["classification"] == "QUARANTINED" and r["hard_isolation"] == "True" and
        r["train_eligible_clean_0a_3a"] == "False" for r in audit), "Quarantine isolation mismatch")
    leaks = [h for group in rows.values() for h in group if
             h["SourceId"].split("#")[-1].casefold() in forbidden or
             "pigp_legacy_217_audit" in h["SourceId"].lower() or
             "QUARANTINED" in (h["Title"] + h["Snippet"] + h["SourceId"]).upper()]
    require(not leaks, "Quarantined row exposed")
    clean = sum(h["SourceId"].startswith(LAB + "clean_pigp_v3_dataset.csv#") and
                h["Provenance"].startswith("CLEAN_0A_3A / ARCHIVED") for h in rows["cases"])
    repairs = sum(h["SourceId"].startswith(REPORT + "#") for h in rows["cases"])
    require(clean == 42 and repairs == 4 and clean + repairs == counts["cases"], "Unexpected case source")
    return counts, dict(clean=clean, repair_controls=repairs, quarantined=len(audit), quarantined_leak_count=len(leaks))


def build_evidence():
    packs, rule_hashes = standards()
    # Verify the 4D-1 checkout and obtain Git-verified historical input bytes.
    # The resulting 4B receipt remains byte-for-byte reproducible.
    versions = verify_versions(ROOT, sealed_document("3c")["source_sha256"])
    source_hashes = replay_sources({name: sha256(name) for name in SOURCES}, versions)
    source_hashes.update(rule_hashes)
    for name, expected in PHYSICS.items():
        blob = (ROOT / name).read_bytes()
        require(digest(blob) == expected and blob.replace(b"\r\n", b"\n") == git_blob(name),
                "Sealed physics convention changed: " + name)
        source_hashes[name] = expected
    additional = {}
    for name, expected in OTHER_BASELINE_BLOBS.items():
        require(digest(git_blob(name)) == expected, "Historical catalog source mismatch: " + name)
        additional[name] = dict(git_blob_sha256=expected, working_sha256=source_hashes[name])
    require(source_hashes[ENGINEERING_CATALOG] == CATALOG_SHA256, "Catalog digest mismatch")
    snapshots = {}
    for wave, expected in BASELINES.items():
        published = sealed_document(wave)["source_sha256"]
        current = replay_sources({name: sha256(name) for name in published}, versions)
        original = verify_shared_sources(current, published, source_hashes)
        snapshots[wave] = dict(evidence_sha256=expected, source_count=len(published),
                               original_source_map_sha256=digest(encode(original)),
                               shared_files={k: dict(historical_sha256=v, working_sha256=current[k])
                                             for k, v in original.items() if k in SHARED})
    service = UnifiedEngineeringKnowledgeService(ROOT, include_user_data=False)
    rows = service.inventory()
    counts, isolation = validate_inventory(rows)
    catalog = json.loads((ROOT / ENGINEERING_CATALOG).read_bytes())["entries"]
    catalog_counts = {store: sum(row["StoreId"] == store for row in catalog) for store in STORE_IDS[2:]}
    require(min(catalog_counts[s] for s in STORE_IDS[4:]) >= 12, "Missing independent catalog articles")
    tests = ast.parse((ROOT / LAB / "test_wave4b_kb.py").read_text(encoding="utf-8-sig"))
    test_names = sorted(node.name for node in ast.walk(tests)
                        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"))
    require(test_names and len(test_names) == len(set(test_names)), "Missing or duplicate 4B test")
    layout_tests = ast.parse((ROOT / LAB / "test_wave4b_layout.py").read_text(encoding="utf-8-sig"))
    layout_names = sorted(node.name for node in ast.walk(layout_tests)
                          if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"))
    require(layout_names and len(layout_names) == len(set(layout_names)), "Missing or duplicate UI layout test")
    require(len(set(SOURCES)) == len(SOURCES) and all(k in source_hashes for k in SHARED),
            "Invalid 4B source inventory")
    return dict(schema="wave4b-kb-evidence-1", baseline_head=COMMIT,
                design_canvas=dict(python_tests=layout_names,
                                   paired_checks="Tests/PairedV3Checks/Wave4BDesignCanvasChecks.cs",
                                   macro_generation_only=True, engineering_release=False, whole_vehicle_verified=False),
                baseline_3c_evidence_sha256=BASELINES["3c"], baseline_4a_evidence_sha256=BASELINES["4a"],
                baseline_bindings=snapshots, additional_baseline_bindings=additional,
                physics_lock_sha256=PHYSICS, manifest_sha256=MANIFEST_SHA256,
                pack_count=len(packs), rule_count=sum(packs.values()), rules_per_pack=packs,
                catalog_sha256=CATALOG_SHA256, catalog_counts=catalog_counts,
                knowledge_stores=list(STORE_IDS), store_counts=counts, total_count=sum(counts.values()),
                inventory_scope="bundled and sealed sources only, excluding desktop SQLite and custom materials",
                store_sha256={store: digest(encode(items)) for store, items in rows.items()},
                isolation=isolation, quarantined_leak_count=isolation["quarantined_leak_count"],
                source_sha256=source_hashes, python_tests=test_names,
                online_llm_called=False, heavy_ansys_or_solidworks_started=False, http_requests=0,
                engineering_release=False, whole_vehicle_verified=False)


def verify_publication():
    data = build_evidence()
    require(EVIDENCE.read_bytes() == encode(data), "4B publication missing or stale")
    return data


def publish(blob):
    """The only writable target is this wave's receipt. No touching an identical receipt."""
    if EVIDENCE.is_file() and EVIDENCE.read_bytes() == blob:
        return
    with tempfile.NamedTemporaryFile(dir=EVIDENCE.parent, prefix=".wave4b-", delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(blob)
    try:
        os.replace(tmp, EVIDENCE)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.write:
        publish(encode(build_evidence()))
    data = verify_publication()
    print(json.dumps(dict(ok=True, offline=args.offline, write=args.write, evidence_sha256=digest(encode(data)),
                          pack_count=data["pack_count"], rule_count=data["rule_count"], store_counts=data["store_counts"],
                          catalog_sha256=data["catalog_sha256"], quarantined_leak_count=data["quarantined_leak_count"],
                          historical_revision=REVISION, wave4d_1_current_files=len(CURRENT),
                          wave4d_1_current_sha256=digest(encode(CURRENT)), http_requests=0), ensure_ascii=False))


if __name__ == "__main__":
    main()
