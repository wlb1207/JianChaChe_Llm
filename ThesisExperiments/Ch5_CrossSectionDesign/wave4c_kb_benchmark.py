"""A2. Fixed, source-level retrieval tasks for the six public 4B stores.

Each expected source is fixed before retrieval. A query never receives the
answer key, a case path or a hint about which store is required.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import knowledge_layer as kb
from knowledge_layer import STORE_IDS, UnifiedEngineeringKnowledgeService
from wave4a_stats import fisher_exact_two_sided, mcnemar_exact_two_sided, rate_record

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / kb.LAB
SEAL = "docs/wave4b_kb_evidence.json"
SEAL_LF_SHA256 = "7f0ef692869aaa7be1eddd3507e61749d2748568386e269fc9b6783bfebd3de2"
COUNTS = dict(zip(STORE_IDS, (54, 46, 23, 121, 13, 15), strict=True))
LABELS = dict(zip(STORE_IDS, ("标准", "案例", "母型", "参数约束", "功能模块", "仿真知识"), strict=True))
CLEAN = "clean_pigp_v3_dataset.csv#"
REPAIR = "wave3_3b_closed_loop_unification.json#"


def _task(number: int, question: str, **gold: str) -> dict:
    return {"id": f"W4C-KB-{number:02d}", "question": question,
            "required_stores": list(gold),
            "gold_source_patterns": {store: [pattern] for store, pattern in gold.items()}}


def load_tasks() -> list[dict]:
    """Four singles per store, six two-store and six three-store questions."""
    return [
        _task(1, "钢斜梯踏板要防滑，踏板深度和相邻踏板重叠量应按哪条规定复核？",
              standards="GB_4053_2_2009/verified/02_treads_and_slip_resistance.md"),
        _task(2, "桥梁检查车做抗风试验时，动载和静载试验工况分别怎么选？",
              standards="JT_T_1430_2022/verified/06_test_methods_and_wind_test.md"),
        _task(3, "按起重机设计规范，如何组合风载荷、计算载荷与动力系数？",
              standards="GB_T_3811_2008/verified/05_load_combination.md"),
        _task(4, "箱形截面板件的宽厚比等级如何影响局部稳定限值？",
              standards="GB_50017_2017/verified/02_section_width_thickness_class.md"),
        _task(5, "有没有 6061-T6 的检查车对照案例？要能回查节数、质量和归档依据。",
              cases=CLEAN + "wave2_2c_20261218/alh85_a"),
        _task(6, "想复核 Q460C 弦杆高度 85 mm 那台对照车的质量，能找出归档案例吗？",
              cases=CLEAN + "wave2_2c_20261218/q460ch85_a"),
        _task(7, "FRXFR 腹杆在倾角 30° 时有哪条已算案例可用来核对质量？",
              cases=CLEAN + "wave3_3a_clean_20261220/active_topology_frxfr_30_retry1"),
        _task(8, "请找出倾角 36° 的 K_BRACE 桁架实算记录，便于核对材料和质量。",
              cases=CLEAN + "wave3_3a_clean_20261220/active_topology_kbrace_36_retry2"),
        _task(9, "母型门架 7 下移后，固定侧与活动侧的接触余量和支座偏心有何见证？",
              mother_vehicle="mother.portal"),
        _task(10, "端座法兰承托出现负余量时，母型如何调整 P2 长度修复 P19 座面？",
              mother_vehicle="mother.seat"),
        _task(11, "连续轨距微调后，哪组保存重开和二次编辑证据能证明轨距仍可改？",
              mother_vehicle="mother.gauge-edit"),
        _task(12, "空心矩形弦杆从 80×85×5 换到 80×100×6，有哪些实测内腔尺寸可比对？",
              mother_vehicle="mother.cavity"),
        _task(13, "固定轨距改到 4350 mm，中跨两侧内节如何分摊补偿量？",
              parameter_constraints="constraint.gauge"),
        _task(14, "弦杆高度超过 85 mm 后，门架 7 已验证的联动量怎么算？等于临界高度时呢？",
              parameter_constraints="constraint.portal"),
        _task(15, "方矩管扩外廓后，草图内腔尺寸怎样联动才不会把壁厚和截面方向改错？",
              parameter_constraints="constraint.section"),
        _task(16, "搜索预算耗尽后能自动放宽硬约束吗？哪些变更必须先确认？",
              parameter_constraints="constraint.lock"),
        _task(17, "K_BRACE 靠哪些杆件增强刚度？汇交节点还需复核什么？",
              functional_modules="module.k-brace"),
        _task(18, "左右有不对称障碍，如何给单侧斜臂独立增加 610 mm 端部半节？",
              functional_modules="module.half-bay"),
        _task(19, "X_BRACE 交叉撑杆的交点是否连接，会影响哪些构造检查？",
              functional_modules="module.x-brace"),
        _task(20, "分离双箱梁和多肋桥的断面轮廓怎样建模，才能保留箱间空隙和障碍物？",
              functional_modules="module.profile"),
        _task(21, "P16 端塔只看联合步会漏掉哪种独立踩踏？局部峰值能说明网格收敛吗？",
              simulation_knowledge="sim.p16"),
        _task(22, "四吊点的 6-DOF 支反力平衡怎样验算，梁壳一致性和力矩残差门槛是什么？",
              simulation_knowledge="sim.balance"),
        _task(23, "加载后应怎样计入截面转角来求三维旋转净空，哪一侧控制最小净距？",
              simulation_knowledge="sim.clearance"),
        _task(24, "做 Goodman 疲劳修正时，8 个角点的有符号应力循环和平均应力怎样取？",
              simulation_knowledge="sim.fatigue"),

        # Two distinct evidence needs in each question.
        _task(25, "钢斜梯踏步高与踏步宽组合依据哪条规定？项目的斜臂调长与倾角筛查边界又是多少？",
              standards="GB_4053_2_2009/verified/01_inclination_and_step_formula.md",
              parameter_constraints="constraint.arm"),
        _task(26, "门架 7 的联动量按什么高度规则计算？母型门架两侧实际接触余量有何见证？",
              parameter_constraints="constraint.portal", mother_vehicle="mother.portal"),
        _task(27, "单层母型对照工况用的轨距和吊点是什么？吊轨行走门架通过 H150 支座怎样传力？",
              mother_vehicle="mother.reference", functional_modules="module.h150"),
        _task(28, "倾角 42° 的 X_BRACE 有没有可追溯的质量案例？交叉撑杆模块要复核哪些连接？",
              functional_modules="module.x-brace",
              cases=CLEAN + "wave3_3a_clean_20261220/active_topology_xbrace_42_retry1"),
        _task(29, "请追溯 c2 断面修复的 3D 旋转净空记录，并解释加载净空为何要按转角修补。",
              cases=REPAIR + "sealed_c2_80x85x5", simulation_knowledge="sim.clearance"),
        _task(30, "校核悬臂垂直静挠度该查哪条起重机规范？仿真时如何选纯活载测点排除风的影响？",
              simulation_knowledge="sim.deflection",
              standards="GB_T_3811_2008/verified/09_deflection_requirement.md"),

        # Joint questions require three independent citations, even after a drop.
        _task(31, "复用 6061-T6 铝车案例前，请找出该记录、铝合金低弹模与悬臂挠度限值依据，以及 PI-GP 的三态 OOD 判据。",
              standards="GB_50429_2007/verified/03_bending_deflection_and_walkway_plates.md",
              cases=CLEAN + "wave2_2c_20261218/alh85_a", simulation_knowledge="sim.ood"),
        _task(32, "采用防滑花纹走道板时，钢斜梯踏板防滑条款、踩踏区与踢脚板分区限厚、铝板替换模块各有什么要求？",
              standards="GB_4053_2_2009/verified/02_treads_and_slip_resistance.md",
              parameter_constraints="constraint.plate", functional_modules="module.deck"),
        _task(33, "P18 侧接触与干涉审查有哪份母型回读？它能替代焊缝质量等级核查或有符号循环疲劳分析吗？",
              standards="GB_50017_2017/verified/07_welded_connections.md",
              mother_vehicle="mother.witness", simulation_knowledge="sim.fatigue"),
        _task(34, "对照 FRXFR 约 31.89° 的已算质量，受控腹杆重组有什么限制？母型 CAD 绑定域能直接覆盖概念方案吗？",
              cases=CLEAN + "wave2_2e_20261219/verified_frxfr",
              mother_vehicle="mother.domain", functional_modules="module.frxfr"),
        _task(35, "请找出 Q460C 高强钢截面 100×100×6 的案例和 Q460C 材料卡，并说明未校准自定义材料为何要直连 ANSYS。",
              cases=CLEAN + "wave3_3a_clean_20261220/clean40_sec_100x100x6_retry1",
              parameter_constraints="material-catalog.json#Q460C", simulation_knowledge="sim.material"),
        _task(36, "中跨标准节要适配连续轨距，怎样用内节补偿固定轨距？母型有二次编辑回读吗，改后须复核哪些连接？",
              mother_vehicle="mother.gauge-edit", parameter_constraints="constraint.gauge",
              functional_modules="module.midspan"),
    ]



def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def canonical(value) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lf_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _linked_main(root: Path) -> Path:
    """Resolve a local linked checkout, never a configured external repository."""
    link = root / ".git"
    require(link.is_file(), "Unavailable 4B inventory and no linked checkout")
    prefix, _, name = link.read_text(encoding="utf-8").strip().partition(": ")
    gitdir = (root / name).resolve()
    require(prefix == "gitdir" and gitdir.parent.name == "worktrees"
            and gitdir.parent.parent.name == ".git" and gitdir.is_dir(), "Invalid worktree link")
    return gitdir.parents[2]


def public_service(root: Path = ROOT):
    """Prefer the current checkout. No patched reader, private database or cached hits.

    A linked checkout can have Windows EOL conversion on md/json files whose
    raw bytes the public service pins. Only allow a second, byte-authenticated
    local copy if *every* input matches the working tree modulo CRLF.
    """
    seal_bytes = lf_bytes(root / SEAL)
    require(sha256(seal_bytes) == SEAL_LF_SHA256, "4B knowledge receipt changed")
    seal = json.loads(seal_bytes)
    selected_root = root
    service = UnifiedEngineeringKnowledgeService(root, include_user_data=False)
    try:
        inventory = service.inventory()
    except ValueError:
        selected_root = _linked_main(root)
        service = UnifiedEngineeringKnowledgeService(selected_root, include_user_data=False)
        inventory = service.inventory()
    paths = {kb.LOCK, kb.SPACE, kb.MANIFEST, kb.ENGINEERING_CATALOG, kb.CATALOG, kb.REPORT,
             kb.LAB + "knowledge_layer.py", kb.LAB + "pigp_legacy_217_audit.csv",
             kb.LAB + "clean_pigp_v3_dataset.csv"}
    paths.update(row["SourceId"] for row in inventory["standards"])
    paths.update("LlmWpfPrototype/KnowledgeBase/" + pack["rulesFile"]
                 for pack in json.loads((selected_root / kb.MANIFEST).read_bytes())["packs"])
    for name in sorted(paths):
        original = (selected_root / name).read_bytes()
        require(sha256(original) == seal["source_sha256"][name], "Unsealed 4B input: " + name)
        require(lf_bytes(root / name) == original.replace(b"\r\n", b"\n"), "Content mismatch: " + name)
    counts = {s: len(rows) for s, rows in inventory.items()}
    hashes = {s: sha256(canonical(rows)) for s, rows in inventory.items()}
    require(counts == COUNTS == seal["store_counts"] and sum(counts.values()) == seal["total_count"] == 272,
            "Wrong 4B store inventory")
    require(hashes == seal["store_sha256"], "4B inventory digest mismatch")
    tags = quarantine_tags(root)
    for store, rows in inventory.items():
        require(len({r["SourceId"] for r in rows}) == len(rows), "Duplicate SourceId in " + store)
        for row in rows:
            require(set(row) == set(kb.FIELDS) and row["StoreId"] == store and
                    all(isinstance(v, str) and v.strip() for v in row.values()), "Invalid inventory entry")
            require(not is_leak(row, tags), "Quarantined inventory entry")
    clean = sum(r["SourceId"].startswith(kb.LAB + CLEAN) and
                r["Provenance"].startswith("CLEAN_0A_3A / ARCHIVED") for r in inventory["cases"])
    repairs = sum(r["SourceId"].startswith(kb.REPORT + "#") for r in inventory["cases"])
    require((clean, repairs) == (42, 4), "Unexpected case pool")
    receipt = dict(store_counts=counts, total_count=sum(counts.values()), store_sha256=hashes,
                   bound_inputs=sorted(paths), seal=SEAL, include_user_data=False,
                   clean_cases=clean, repair_controls=repairs, quarantined_excluded=len(tags))
    return service, inventory, tags, receipt


def quarantine_tags(root: Path) -> set[str]:
    with (root / kb.LAB / "pigp_legacy_217_audit.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    tags = {r["run_tag"].strip().casefold() for r in rows}
    require(len(tags) == len(rows) == 217 and "" not in tags and all(
        r["classification"] == "QUARANTINED" and r["hard_isolation"] == "True" and
        r["train_eligible_clean_0a_3a"] == "False" for r in rows), "Invalid isolation ledger")
    return tags


def is_leak(hit: dict, tags: set[str]) -> bool:
    # The provenance of an archived clean row explicitly documents the exclusion.
    sid = str(hit.get("SourceId") or "")
    provenance = str(hit.get("Provenance") or "").replace("217 QUARANTINED excluded", "")
    fields = [sid, str(hit.get("Title")), str(hit.get("Snippet")), str(hit.get("classification")), provenance]
    return (sid.split("#")[-1].strip().casefold() in tags or
            "pigp_legacy_217_audit" in sid.casefold() or "QUARANTINED" in " ".join(fields).upper())


def validate_tasks(tasks: list[dict], inventory: dict) -> dict:
    require([t["id"] for t in tasks] == [f"W4C-KB-{i:02d}" for i in range(1, 37)], "Invalid task IDs")
    require(len({t["question"].strip() for t in tasks}) == 36, "Repeated prompt")
    single, required = Counter(), Counter()
    for task in tasks:
        stores = task["required_stores"]
        gold = task["gold_source_patterns"]
        require(task["question"].strip() and 1 <= len(stores) <= 3 and
                len(set(stores)) == len(stores) and set(stores) == set(gold) <= set(STORE_IDS),
                "Invalid evidence key: " + task["id"])
        if len(stores) == 1:
            single.update(stores)
        required.update(stores)
        for store in stores:
            require(bool(gold[store]), "Empty source key")
            for pattern in gold[store]:
                require(pattern.strip() and sum(pattern in r["SourceId"] for r in inventory[store]) == 1,
                        "Missing or ambiguous source: " + pattern)
    require(single == dict.fromkeys(STORE_IDS, 4) and all(required[s] >= 8 for s in STORE_IDS),
            "Unbalanced task map")
    return dict(single_store_count=sum(single.values()), multi_store_count=len(tasks) - sum(single.values()),
                required_task_count=dict(required), single_by_store=dict(single), required_slots=sum(required.values()))


def paired_tests(first: list[bool], second: list[bool]) -> dict:
    """Rows = two policies. Fisher uses marginal counts, McNemar uses pairs."""
    n = len(first)
    require(n == len(second) and n > 0, "Unpaired comparison")
    first_only = sum(a and not b for a, b in zip(first, second))
    second_only = sum(b and not a for a, b in zip(first, second))
    k, m = sum(first), sum(second)
    return dict(first_only=first_only, second_only=second_only, both=k - first_only,
                neither=n - k - second_only, fisher_table=[[k, n-k], [m, n-m]],
                fisher_p_two_sided=fisher_exact_two_sided(k, n-k, m, n-m),
                mcnemar_p_two_sided=mcnemar_exact_two_sided(first_only, second_only))


def score_query(task: dict, hits: list[dict], tags: set[str]) -> dict:
    """Always score the original slots. A removed store contributes a miss."""
    def traceable(hit):
        return all(isinstance(hit.get(k), str) and hit[k].strip() for k in ("SourceId", "Provenance"))

    leaks = sum(is_leak(hit, tags) for hit in hits)
    untraceable = sum(not traceable(hit) for hit in hits)
    matches = {}
    for store in task["required_stores"]:
        patterns = task["gold_source_patterns"][store]
        ranked = [h for h in hits if h["StoreId"] == store][:3]
        matches[store] = [dict(rank=i, SourceId=h["SourceId"], Provenance=h["Provenance"])
                          for i, h in enumerate(ranked, 1)
                          if traceable(h)
                          and any(p in h["SourceId"] for p in patterns)]
    missing = [s for s, citations in matches.items() if not citations]
    return dict(task_id=task["id"], matched=matches, missing_required_stores=missing,
                full_evidence_pass=not missing and not leaks and not untraceable,
                untraceable_hit_count=untraceable, quarantined_leak_count=leaks,
                hit_count=len(hits), returned_source_ids=[h.get("SourceId", "") for h in hits])


def run_a2() -> dict:
    service, inventory, tags, receipt = public_service()
    tasks = load_tasks()
    balance = validate_tasks(tasks, inventory)
    index = {(s, hit["SourceId"]): hit for s in STORE_IDS for hit in inventory[s]}
    settings = {"full_6_stores": list(STORE_IDS), "no_kb": []}
    settings.update({"drop_" + dropped: [s for s in STORE_IDS if s != dropped] for dropped in STORE_IDS})
    variants, matrix = {}, {}
    full = None
    for name, active_stores in settings.items():
        records = []
        for task in tasks:
            response = service.Query(task["question"], stores=active_stores, topK=3)
            hits = response["hits"]
            counts = Counter(h["StoreId"] for h in hits)
            require(response["stores"] == active_stores and not response["unavailable_stores"]
                    and response["topK"] == 3 and len(hits) == response["hit_count"]
                    and set(counts) <= set(active_stores) and all(counts[s] == response["store_counts"][s] <= 3
                                                                  for s in STORE_IDS), "Unexpected query scope")
            require(all(index.get((h["StoreId"], h["SourceId"])) == h for h in hits), "Unverified query hit")
            records.append(dict(score_query(task, hits, tags), store_counts=response["store_counts"]))
        passes = [r["full_evidence_pass"] for r in records]
        if full is None:
            full = passes
        by_store, dedicated = {}, {}
        for s in STORE_IDS:
            slots = [bool(r["matched"][s]) for r in records if s in r["matched"]]
            singles = [r["full_evidence_pass"] for r in records if list(r["matched"]) == [s]]
            by_store[s] = rate_record(sum(slots), len(slots))
            dedicated[s] = rate_record(sum(singles), len(singles))
        if name.startswith("drop_"):
            matrix[name] = {s: dedicated[s]["rate"] for s in STORE_IDS}
        variants[name] = dict(active_stores=active_stores, full_evidence_pass=rate_record(sum(passes), len(tasks)),
                              required_clause_recall_at_3=rate_record(sum(r["k"] for r in by_store.values()),
                                                                     balance["required_slots"]),
                              recall_at_3_by_store=by_store, single_store_tasks=dedicated,
                              comparison_to_full=paired_tests(full, passes) if name != "full_6_stores" else None,
                              quarantined_leak_count=sum(r["quarantined_leak_count"] for r in records),
                              queries=records)
    leaks = sum(v["quarantined_leak_count"] for v in variants.values())
    queries = sum(len(v["queries"]) for v in variants.values())
    require(queries == 288 and leaks == 0, "Retrieval or quarantine failure")
    return dict(inventory=receipt, tasks=tasks, balance=balance, store_order=list(STORE_IDS),
                matrix_denominator_per_column=4, matrix_scope="exclusive single-store tasks",
                pairing_order=["full_6_stores", "variant"],
                variant_order=list(settings), top_k_per_store=3, query_count=queries,
                quarantined_leak_count=leaks, attribution_matrix=matrix, variants=variants)
