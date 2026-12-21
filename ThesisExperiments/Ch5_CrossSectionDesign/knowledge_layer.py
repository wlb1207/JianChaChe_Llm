"""Read-only, store-selectable engineering evidence for Ch5 and ablations."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3

from section_materials import material_cards

STORE_IDS = ("standards", "cases", "mother_vehicle", "parameter_constraints",
             "functional_modules", "simulation_knowledge")
ROOT = Path(__file__).resolve().parents[2]
LAB = "ThesisExperiments/Ch5_CrossSectionDesign/"
LOCK = "docs/physics_convention_lock.json"
SPACE = LAB + "design_space_contract.json"
CATALOG = "LlmWpfPrototype/Config/material-catalog.json"
REPORT = "docs/wave3_3b_closed_loop_unification.json"
TOPOLOGIES = ("standard", "FRXFR", "K_BRACE", "X_BRACE")


def _verified(path, expected):
    data = path.read_bytes()
    if not expected or hashlib.sha256(data).hexdigest() != expected.lower():
        raise ValueError("Source digest mismatch")
    return data


def _terms(text):
    parts = re.findall(r"[a-zA-Z0-9_.-]+|[\u4e00-\u9fff]{2,}", text.lower())
    return set(parts) | {s[i:i+2] for s in parts if s[0] >= "\u4e00" for i in range(len(s) - 1)}


def _hit(store, source, title, snippet, provenance):
    return dict(StoreId=store, SourceId=source, Title=title,
                Snippet=" ".join(snippet.split())[:420], Provenance=provenance)


class UnifiedEngineeringKnowledgeService:
    """topK applies per requested store. Empty subsets stay empty for ablations."""

    def __init__(self, root=None, database_path=None):
        self.root = Path(root or ROOT).resolve()
        database = database_path or os.environ.get("JC_ENGINEERING_DATABASE_PATH")
        self.database = Path(database) if database else self.root / "LlmWpfPrototype/data/engineering_experience.db"

    def Query(self, question, stores=None, topK=3):
        selected = list(dict.fromkeys(STORE_IDS if stores is None else [stores] if isinstance(stores, str) else stores))
        if any(store not in STORE_IDS for store in selected):
            raise ValueError("Unknown engineering knowledge store")
        limit = max(1, min(int(topK), 20))
        terms = _terms(question or "")
        hits, counts, unavailable = [], dict.fromkeys(STORE_IDS, 0), []
        lock = {}
        if any(s != "standards" for s in selected):
            try:
                lock = json.loads((self.root / LOCK).read_bytes())
            except (ValueError, OSError):
                pass
        for store in selected:
            try:
                rows = list(getattr(self, "_" + store)(lock, terms))
                def score(item):
                    title = item["Title"].lower()
                    text = (item["SourceId"] + " " + item["Snippet"]).lower()
                    return sum(3 * (t in title) + (t in text) for t in terms)
                rows.sort(key=score, reverse=True)
                if not rows and store != "standards":
                    unavailable.append(store)
                hits.extend(rows[:limit])
                counts[store] = min(limit, len(rows))
            except (KeyError, IndexError, TypeError, ValueError, OSError, csv.Error):
                unavailable.append(store)
        return dict(question=question or "", stores=selected, topK=limit, hits=hits,
                    store_counts=counts, hit_count=len(hits), unavailable_stores=unavailable)

    def query(self, question, stores=None, top_k=3):
        return self.Query(question, stores, top_k)

    def _standards(self, _, terms):
        root = (self.root / "LlmWpfPrototype/KnowledgeBase").resolve()
        manifest = json.loads((root / "knowledge_base_manifest.json").read_bytes())
        for pack in manifest["packs"]:
            for rule in pack["rules"]:
                path = root / rule["sourceDocument"]
                if not path.is_file():
                    path = root / pack["packId"] / rule["sourceDocument"]
                path = path.resolve()
                if not path.is_relative_to(root) or path.suffix.lower() != ".md":
                    continue
                try:
                    text = _verified(path, rule["sha256"]).decode("utf-8-sig")
                except (OSError, ValueError):
                    continue
                title = f"{pack['standard']} · {rule['topic']}"
                if not any(t in (title + " " + text).lower() for t in terms):
                    continue
                lines = [line.strip() for line in text.splitlines() if line.strip()
                         and not line.startswith(("#", "Source:", "Topic:", "Clause:", "Keywords:"))]
                if lines:
                    start = max(range(len(lines)), key=lambda i: sum(t in lines[i].lower() for t in terms))
                    yield _hit("standards", path.relative_to(self.root).as_posix(), title, " ".join(lines[start:]),
                               f"{rule['chunkId']} · {rule['clause']} · SHA-256 {rule['sha256'].lower()}")

    def _database_cases(self):
        if not self.database.is_file():
            return
        # Never expose FEA rows, notes, paths or unreviewed legacy records.
        try:
            connection = sqlite3.connect(self.database.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)
            try:
                for code, count in connection.execute(
                    """SELECT case_code,gates_passed_count FROM design_cases
                       WHERE instr(upper(case_code||title||scene_tags||release_tag||notes),'QUARANTINED')=0
                       AND is_official_release=1 ORDER BY id DESC LIMIT 100"""):
                    yield _hit("cases", f"design_cases#{code}", f"工程经验 {code}", f"历史门控通过 {count} 项，仅供检索。",
                               "EngineeringDatabaseService / SQLite read-only / design_cases")
            finally:
                connection.close()
        except sqlite3.Error:
            return

    def _cases(self, lock, _):
        a, b = lock["wave3_3a"], lock["wave3_3b"]
        path = LAB + "clean_pigp_v3_dataset.csv"
        with (self.root / LAB / "pigp_legacy_217_audit.csv").open(encoding="utf-8-sig", newline="") as stream:
            legacy = list(csv.DictReader(stream))
        if (len(legacy) != a["legacy_217"]["quarantined"] or len(legacy) != 217 or
                any(r["classification"] != "QUARANTINED" or r["train_eligible_clean_0a_3a"] != "False" for r in legacy)):
            raise ValueError("Invalid quarantine audit")
        evidence = _verified(self.root / path, a["dataset_sha256"])
        rows = list(csv.DictReader(io.StringIO(evidence.decode("utf-8-sig"))))
        allowed = set(a["clean_pool"]["archived_case_ids"])
        if len(rows) != a["clean_pool"]["count"] or {r["case_id"] for r in rows} != allowed:
            raise ValueError("Clean index mismatch")
        for r in rows:
            if (r["classification"] != "CLEAN_0A_3A" or r["archive_status"] != "ARCHIVED" or
                    json.loads(r["archive_receipt"])["case_pending"] != 0):
                raise ValueError("Unclean case")
            key = r["case_id"]
            yield _hit("cases", path + "#" + key, f"Clean 案例 · {key}",
                       f"{r['material']} · {r['brace_topology']} · 倾角 {float(r['arm_angle_deg']):.4f}° · "
                       f"{r['n1']}×{r['n2']} · {float(r['mass_kg']):.2f} kg",
                       f"CLEAN_0A_3A / ARCHIVED / {len(legacy)} QUARANTINED excluded / RST {r['rst_sha256']}")
        report = json.loads(_verified(self.root / REPORT, b["report_sha256"]))
        for group in report["repair_and_controls"].values():
            row = group["final"]
            if row["steps"] == 11 and row["errors"] == row["warnings"] == 0 and row["status"] == "APDL_CONCEPT_VERIFIED_PENDING_CAD":
                yield _hit("cases", REPORT + "#" + row["case_id"], "3B 断面修复 · " + row["case_id"],
                           f"3D 旋转净空 {row['clearance_mm']:.4f} mm · {row['status']}",
                           f"wave3_3b / RST {row['rst_sha256']} / excluded from 3A training")
        yield from self._database_cases()

    def _space(self, lock):
        return json.loads(_verified(self.root / SPACE, lock["wave2_2d"]["contract_sha256"]))

    def _mother_vehicle(self, lock, _):
        points = self._space(lock)["cad_verified_domain"]["verified"]
        angle = lock["wave2_2b"]["angle_lock"]
        yield _hit("mother_vehicle", SPACE + "#cad_verified_domain", "结构母型 · 倾角与 CAD 绑定域",
                   f"{len(points)} 个绑定点。名义设计倾角 {angle['tread_feature_deg']:g}°，原生实测弦杆轴线 "
                   f"atan2(28,45)={angle['structural_chord_deg']:.4f}°。只认逐项绑定。",
                   f"{SPACE} / {LOCK}#wave2_2b.angle_lock")
        for row in points:
            yield _hit("mother_vehicle", SPACE + "#" + row["copy"], row["copy"],
                       "绑定参数 " + ", ".join(f"{v:g}" for v in row["parameters"]),
                       f"cad_verified_domain / design SHA-256 {row['design_sha256']}")

    def _parameter_constraints(self, lock, _):
        space = self._space(lock)
        specs = space["search_domain"]["catalogue"]["ids"]
        native = space["native_copy"]
        start, gap = native["portal7_y_mm"], native["portal7_linked_gap_mm"]
        lo, hi = lock["wave2_2e"]["angle"]["range_deg"]
        cards = material_cards(self.root / CATALOG)
        builtins = sum(code != "Q460D" and not c.get("custom_material_source") for code,c in cards.items())
        custom = sum(bool(c.get("custom_material_source")) for c in cards.values())
        yield _hit("parameter_constraints", SPACE + "#search_domain.catalogue", "规格、材料与踏步倾角约束",
                   f"{len(specs)} 规格 · {builtins} 种内置材料 + {custom} 种自定义。h>{start} mm 时门架 7 偏移 "
                   f"h−{start}+{gap} mm，等值须复核接触。踏步舒适度筛查 {lo:g}°–{hi:g}°。",
                   f"portal_interface.offset_for / {LOCK}#wave2_2c.portal7 / {CATALOG}")
        for code, card in cards.items():
            if code == "Q460D":
                continue
            custom = bool(card.get("custom_material_source"))
            source = "custom-materials.json" if custom else CATALOG
            yield _hit("parameter_constraints", source + "#" + code, code,
                       f"E={card['elasticModulusMpa']:g} MPa · ρ={card['densityKgPerM3']:g} kg/m³ · "
                       f"屈服 {card['yieldStrengthMpa']:g} MPa · {', '.join(card['allowedZones'])}",
                       "用户材料，须复核原生 SW 材质，禁用代理" if custom else "VehicleMaterialCatalogService")
        for spec in specs:
            yield _hit("parameter_constraints", SPACE + "#" + spec, spec, "规格目录 " + spec, "search_domain.catalogue.ids")

    def _functional_modules(self, lock, _):
        e = lock["wave2_2e"]
        if set(e["topology"]["tags"]) != set(TOPOLOGIES):
            raise ValueError("2E topology mismatch")
        profiles = lock["wave2_2d"]["geometry"]["profiles"]
        yield _hit("functional_modules", LOCK + "#wave2_2e", "受控拓扑与桥梁断面模块",
                   f"{' / '.join(TOPOLOGIES)} · 半节 {e['asymmetric']['half_bay_mm']:g} mm · "
                   f"左右非对称斜臂 · 2D 多轮廓 {', '.join(profiles)}。拓扑重组限 APDL_CONCEPT。",
                   f"Wave2EContract / {LOCK}#wave2_2d.geometry")

    def _simulation_knowledge(self, lock, _):
        b, a = lock["wave3_3b"], lock["wave3_3a"]
        mesh = " / ".join(f"{r['mesh_mm']:g} mm → {r['peak_mpa']:g} MPa" for r in a["plate100"]["local_p16"])
        yield _hit("simulation_knowledge", LOCK + "#wave3_3b", "仿真口径与闭环验收",
                   f"{b['convention_version']} · {len(lock['wave1_1c']['step_map'])} 步工况 · 6-DOF 平衡 · 3D 旋转净空。"
                   f"Clean PI-GP 三态 OOD {' / '.join(b['ood_states'].values())}。"
                   f"plate100 局部 P16 {mesh}，仅 40 mm 入池，局部峰值未证收敛。",
                   f"{LOCK}#wave3_3a.plate100 / {LOCK}#wave3_3b.ood_states")


def decision_context(question, stores=None):
    """Only bounded, non-private design facts. No case scores, paths or user-supplied text."""
    package = Query(question, stores, topK=1)
    facts = []
    for hit in package["hits"]:
        store, source = hit["StoreId"], hit["SourceId"]
        entry = {"store": store, "reference": hashlib.sha256(source.encode()).hexdigest()[:16]}
        if store in ("functional_modules", "simulation_knowledge") or source in (
                SPACE + "#cad_verified_domain", SPACE + "#search_domain.catalogue"):
            entry["summary"] = hit["Snippet"]
        facts.append(entry)
    return facts


def Query(question, stores=None, topK=3):
    return UnifiedEngineeringKnowledgeService().Query(question, stores, topK)


query = Query
