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
ENGINEERING_CATALOG = "LlmWpfPrototype/Config/engineering-knowledge-catalog.json"
AUDIT_SHA256 = "05189bc9576d3a75f0640868a597ee4a429409c599a11d3458390d711c5f7d70"
CATALOG_SHA256 = "52c7548aec010a0846663147243602b70c72cd289c0cae74bb3ff3f1eda15337"
MANIFEST = "LlmWpfPrototype/KnowledgeBase/knowledge_base_manifest.json"
MANIFEST_SHA256 = "8b858f24ff8dfdcfe9fdf90dede6e8125b8b3de97f7241f8d684a93ced7566cf"
FIELDS = ("StoreId", "SourceId", "Title", "Snippet", "Provenance")
# A request word, a drive, a unit or a standard prefix alone is not a match.
STOP_WORDS = frozenset("规范 标准 工程 设计 如何 什么 要求 条文 查询 规定 依据 是否 哪些 多少 相关 怎么 关于 解释 请问 检索 资料 定义 参考 说明 技术 gb jt jtg jb nb yb mm mpa kn".split())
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

    def __init__(self, root=None, database_path=None, *, include_user_data=True):
        self.root = Path(root or ROOT).resolve()
        self.include_user_data = include_user_data
        self._sealed_manifest = None
        database = database_path or os.environ.get("JC_ENGINEERING_DATABASE_PATH")
        self.database = Path(database) if database else self.root / "LlmWpfPrototype/data/engineering_experience.db"

    def _shared_catalog(self):
        data = json.loads(_verified(self.root / ENGINEERING_CATALOG, CATALOG_SHA256))
        if data["schemaVersion"] != 1:
            raise ValueError("Unknown catalog version")
        rows = data["entries"]
        seen = set()
        for row in rows:
            if (set(row) != set(FIELDS) or not all(isinstance(s, str) and s.strip() for s in row.values())
                    or row["StoreId"] not in STORE_IDS[2:] or row["SourceId"] in seen
                    or "QUARANTINED" in " ".join(row.values()).upper()):
                raise ValueError("Invalid catalog entry")
            seen.add(row["SourceId"])
        return rows

    def _read(self, selected, terms):
        # An inventory requests every row, independently of the per-query topK.
        lock, catalog = {}, None
        if any(s != "standards" for s in selected):
            try:
                lock = json.loads((self.root / LOCK).read_bytes())
            except (OSError, ValueError):
                pass
        for store in selected:
            try:
                rows = list(getattr(self, "_" + store)(lock, terms))
                if self._sealed_manifest is None and store in STORE_IDS[2:]:
                    if catalog is None:
                        catalog = self._shared_catalog()
                    rows.extend(row for row in catalog if row["StoreId"] == store)
                yield store, rows
            except (KeyError, IndexError, TypeError, ValueError, OSError, csv.Error):
                yield store, []

    def inventory(self):
        """Full verified rows. Disable user data for a reproducible release inventory."""
        rows = dict(self._read(STORE_IDS, None))
        if missing := [store for store in STORE_IDS if not rows[store]]:
            raise ValueError(f"Unavailable engineering sources: {missing}")
        return rows

    def Query(self, question, stores=None, topK=3):
        selected = list(dict.fromkeys(STORE_IDS if stores is None else [stores] if isinstance(stores, str) else stores))
        if any(store not in STORE_IDS for store in selected):
            raise ValueError("Unknown engineering knowledge store")
        limit = max(1, min(int(topK), 20))
        terms = _terms(question or "")
        historical = self._sealed_manifest is not None
        if not historical:
            terms = {t for t in terms - STOP_WORDS if len(t) >= 2 and any(c.isalnum() for c in t)}
        hits, counts, unavailable = [], dict.fromkeys(STORE_IDS, 0), []

        def score(item):
            title = item["Title"].lower()
            text = (item["SourceId"] + " " + item["Snippet"]).lower()
            def contains(t, value):
                if not historical and t.isdecimal():
                    return bool(re.search(r"(?<![0-9.])" + t + r"(?![0-9])", value))
                return t in value
            return sum(3 * contains(t, title) + contains(t, text) for t in terms)

        for store, rows in self._read(selected, terms):
            if not rows and (store != "standards" or not historical):
                unavailable.append(store)
            ranked = sorted(((score(row), row) for row in rows), key=lambda pair: pair[0], reverse=True)
            matches = [row for weight, row in ranked if historical or weight > 0][:limit]
            counts[store] = len(matches)
            hits.extend(matches)
        return dict(question=question or "", stores=selected, topK=limit, hits=hits,
                    store_counts=counts, hit_count=len(hits), unavailable_stores=unavailable)

    def query(self, question, stores=None, top_k=3):
        return self.Query(question, stores, top_k)

    def _standards(self, _, terms):
        root = (self.root / "LlmWpfPrototype/KnowledgeBase").resolve()
        manifest = self._sealed_manifest or json.loads(_verified(self.root / MANIFEST, MANIFEST_SHA256))
        for pack in manifest["packs"]:
            if "rulesSha256" in pack:
                _verified(root / pack["rulesFile"], pack["rulesSha256"])
            for rule in pack["rules"]:
                path = root / rule["sourceDocument"]
                if not path.is_file():
                    path = root / pack["packId"] / rule["sourceDocument"]
                path = path.resolve()
                if not path.is_relative_to(root) or path.suffix.lower() != ".md":
                    raise ValueError("Invalid rule path")
                text = _verified(path, rule["sha256"]).decode("utf-8-sig")
                title = f"{pack['standard']} · {rule['topic']}"
                if self._sealed_manifest is not None and terms is not None and not any(t in (title + " " + text).lower() for t in terms):
                    continue
                lines = [line.strip() for line in text.splitlines() if line.strip()
                         and not line.startswith(("#", "Source:", "Topic:", "Clause:", "Keywords:"))]
                if lines:
                    start = (max(range(len(lines)), key=lambda i: sum(t in lines[i].lower() for t in terms))
                             if self._sealed_manifest is not None and terms else 0)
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

    def _quarantine(self, lock):
        raw = _verified(self.root / LAB / "pigp_legacy_217_audit.csv", AUDIT_SHA256)
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        tags = {row["run_tag"].strip().casefold() for row in rows}
        if (len(tags) != len(rows) or len(tags) != 217 or len(tags) != lock["wave3_3a"]["legacy_217"]["quarantined"]
                or any(r["classification"] != "QUARANTINED" or r["hard_isolation"] != "True" or
                       r["train_eligible_clean_0a_3a"] != "False" for r in rows)):
            raise ValueError("Invalid quarantine audit")
        return tags

    def _cases(self, lock, _):
        a, b = lock["wave3_3a"], lock["wave3_3b"]
        path = LAB + "clean_pigp_v3_dataset.csv"
        legacy = self._quarantine(lock)
        evidence = _verified(self.root / path, a["dataset_sha256"])
        rows = list(csv.DictReader(io.StringIO(evidence.decode("utf-8-sig"))))
        allowed = set(a["clean_pool"]["archived_case_ids"])
        if len(rows) != a["clean_pool"]["count"] or {r["case_id"] for r in rows} != allowed:
            raise ValueError("Clean index mismatch")
        for r in rows:
            if (r["case_id"].strip().casefold() in legacy or r["classification"] != "CLEAN_0A_3A" or r["archive_status"] != "ARCHIVED" or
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
            if row["case_id"].strip().casefold() in legacy:
                raise ValueError("Quarantined repair case")
            if row["steps"] == 11 and row["errors"] == row["warnings"] == 0 and row["status"] == "APDL_CONCEPT_VERIFIED_PENDING_CAD":
                yield _hit("cases", REPORT + "#" + row["case_id"], "3B 断面修复 · " + row["case_id"],
                           f"3D 旋转净空 {row['clearance_mm']:.4f} mm · {row['status']}",
                           f"wave3_3b / RST {row['rst_sha256']} / excluded from 3A training")
        if self.include_user_data:
            for hit in self._database_cases():
                if hit["SourceId"].split("#", 1)[-1].strip().casefold() not in legacy:
                    yield hit

    def _space(self, lock):
        return json.loads(_verified(self.root / SPACE, lock["wave2_2d"]["contract_sha256"]))

    def _mother_vehicle(self, lock, _):
        points = self._space(lock)["cad_verified_domain"]["verified"]
        if self._sealed_manifest is None:
            # Four historical copy names collide with isolated legacy simulation IDs.
            forbidden = self._quarantine(lock)
            points = [p for p in points if p["copy"].strip().casefold() not in forbidden]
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
        cards = (material_cards(self.root / CATALOG) if self.include_user_data else
                 {card["code"]: card for card in json.loads((self.root / CATALOG).read_bytes())["materials"]})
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
