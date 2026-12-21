"""Replay the Wave 3B evidence chain. --offline checks saved audits, online reopens each RST.

Only --write publishes reports. Replaying a report never reseals a changed file.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
from pathlib import Path

from closed_loop_protocol import (
    APDL_CONCEPT_VERIFIED_PENDING_CAD as CONCEPT, CAD_READBACK_MAPPED_ANSYS_VERIFIED as MAPPED,
    MAPPING_REVIEW_REQUIRED as REVIEW, BudgetLedger, bounded_repair, clean_route,
    final_acceptance_gate, review_revise,
)
from dynamic_case_registry import sha256, verify_registration
from wave3b_closed_loop import (
    ROOT, LOADS, PROFILES, RUNS_ROOT, STUDY, LOCKS, archive_status, load_inputs, read_json,
    repair_plans, review_baseline, run_controls, run_repairs, saved_request,
)

DOCS = ROOT / "docs"
OUTPUT = DOCS / "wave3b_evidence.json"
REPORT = DOCS / "wave3_3b_closed_loop_unification.json"
MARKDOWN = REPORT.with_suffix(".md")
LOCK = DOCS / "physics_convention_lock.json"
LOCK_MD = LOCK.with_suffix(".md")
PREFIX_MD_SHA = "7a385f825b461ab7043fe592d76934aae9fef35d82091c1b7f769858185f91bd"
PREFIX_JSON_SHA = "9bce485b6dca2005e7353f2ee921c42b7ac3db0e94d11dec4c42403d9f0b9842"
VERSION = "0A-3B"
HEAD = "0c66d00f95a0aa518bd96455701c2b86536b468d"
EXPLORATIONS = ("c2_repair_70x70x6", "c2_repair_80x85x5", "c3_repair_70x70x6")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False, sort_keys=True) + "\n").encode("utf-8")


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def inventory():
    root = Path(__file__).parent
    tests = ast.parse((root / "test_wave3_3b.py").read_text(encoding="utf-8-sig"))
    python = [v.name for v in ast.walk(tests) if isinstance(v, ast.FunctionDef) and v.name.startswith("test_")]
    probe = (ROOT / "Tests/PairedV3Checks/Check.cs").read_text(encoding="utf-8-sig")
    csharp = re.findall(r'"(3b\.[a-z0-9._-]+)"', probe)
    require(len(set(python)) == len(python) > 0 and len(set(csharp)) == len(csharp) > 0, "Test inventory")
    return dict(python_tests=len(python), csharp_assertions=len(csharp), python_names=python, csharp_names=csharp)


# 3B recorded Windows working bytes, including CRLF in some sources. Check
# both revisions of each shared source. Never replace a hash by a saved value.
SEALED_COMMIT = "e96cf5feea0be9630110ee268074ffa1abd7fdc5"
SEALED_EVIDENCE = "fcf01c72730dab2f22f191fd6648f115712f4dbd18fa33aa0f9346d2c88ec388"
SEALED_LOCK_SHA = {LOCK_MD: "3dc20b8249ec7e14638b910308c95438f70a37a1b0be2b35b9263afa38c8386d",
                   LOCK: "8e57f1e1c26326a0d6734caae67641ce0f2c6e4760c2069cdd41074171e28dfa"}


def sealed_bytes(path):
    blob = path.read_bytes()
    if path == LOCK_MD:
        blob = blob.partition(b"## 3C ")[0]
    if path == LOCK and b',\r\n  "wave3_3c":' in blob:
        blob = blob.partition(b',\r\n  "wave3_3c":')[0] + b"\r\n}\r\n"
    if path in SEALED_LOCK_SHA:
        require(digest(blob) == SEALED_LOCK_SHA[path], "3B lock changed: " + path.name)
    if path == OUTPUT:
        require(digest(blob) == SEALED_EVIDENCE, "3B evidence changed")
    return blob


def verify_shared_sources(current, published, revised):
    require(current.keys() == published.keys(), "3B source inventory changed")
    result = {}
    for name, actual in current.items():
        if actual != published[name]:
            require(revised.get(name) == actual, "Unsealed working source: " + name)
            original = subprocess.check_output(["git", "cat-file", "blob", SEALED_COMMIT + ":" + name], cwd=ROOT)
            historical = digest(original)
            if historical != published[name]:
                historical = digest(original.replace(b"\n", b"\r\n"))
            require(historical == published[name], "3B original source mismatch: " + name)
            actual = historical
        result[name] = actual
    return result


def source_hashes():
    lab = Path(__file__).parent
    sources = [lab / name for name in ("closed_loop_protocol.py", "closed_loop_runner.py", "joint_candidates.py",
        "wave3b_closed_loop.py", "wave3b_evidence.py", "test_wave3_3b.py", "clean_pigp_v3.py",
        "clean_pigp_v3_dataset.csv", "sw_interactive_readback.py", "dynamic_case_registry.py",
        "build_parametric_apdl.py", "fea_post_audit.py", "wave3a_evidence.py")]
    sources += [ROOT / "LlmWpfPrototype/Services/Design" / name for name in (
        "CrossSectionSharedController.cs", "CrossSectionClosedLoopBridgeService.cs", "Wave3BClosedLoopContract.cs",
        "LlmDesignAgentService.cs", "CleanPiGpGateService.cs")]
    sources += [LOADS, PROFILES, DOCS / "wave2_2e_asymmetric_topology_angle.json", DOCS / "wave3a_evidence.json",
                ROOT / "Tests/PairedV3Checks/Check.cs"]
    current = {p.relative_to(ROOT).as_posix(): sha256(p) for p in sources}
    published = json.loads(sealed_bytes(OUTPUT))["source_sha256"]
    if current == published:
        return current
    # Check the full later receipt, including the binding to both lock files.
    from wave3c_evidence import verify_publication
    revised = verify_publication()["source_sha256"]
    return verify_shared_sources(current, published, revised)


def check_result(row):
    m, g = row["metrics"], row["gate"]
    require(g["status"] == CONCEPT and g["mechanics_pass"] and not g["cad_verified_domain"]
            and not g["engineering_release"] and m["rst_independent_audit"] and row["apdl_ascii"]
            and row["macro_reproduced"] and len(row["step_map"]) == 11
            and (m["ansys_errors"], m["ansys_warnings"]) == (0, 0)
            and 0 <= m["max_force_error_n"] <= .01 and 0 <= m["max_moment_error_nmm"] <= 2.
            and abs(m["beam_uymin_mm"] - m["global_uymin_mm"]) <= 5.
            and all(m["stress_combinations"][k]["ok"] for k in "ABC")
            and m["lc5_static_stiffness"]["ok"] and min(m["support_reactions_positive"]) > 0
            and row["lc9"]["clearance_mm"] >= 150 and row["minimum"]["clearance_mm"] >= 150
            and row["archive_receipt"]["case_archived"] == 1 and row["archive_receipt"]["pending"] == 0,
            "Static verification failed: " + row["case_id"])


def build_evidence(*, offline):
    source = load_inputs()
    require(sha256(LOADS) == "9db409eaeca7d5700b2071bc5060659f74ee3802feea0d743958bc681affe4fd"
            and sha256(PROFILES) == "588d4ef15df510e083c2df76192dfd527c6521bcc1950eb807792dbcf78b6ee8",
            "Historical inputs changed")
    if not offline:
        archive_status()
    baseline = {}
    for key, case in source["cases"].items():
        ref = source["comparison"][key]
        baseline[key] = dict(case_id=case["case_id"], step=ref["step"], control_element=ref["element"],
                             clearance_3d_mm=ref["rotated_mm"], margin_mm=ref["signed_margin_mm"],
                             params=case["params"], bridge=source["loads"]["cad"]["bridge_geometry_source"])
        require(abs(ref["rotated_mm"] - 150 - ref["signed_margin_mm"]) < 1e-8, "Signed margin")
    repairs = run_repairs(reread=not offline)
    controls = run_controls(reread=not offline)
    audited = []
    for key, result in {**repairs, **controls}.items():
        attempts = result["attempts"]
        require(result["status"] == CONCEPT and len(attempts) == 2
                and result["budget"]["evaluations_used"] == 2 and result["budget"]["revisions_used"] == 1
                and attempts[0]["minimum"]["clearance_mm"] < 150 and attempts[0]["gate"]["status"] == REVIEW
                and attempts[-1]["section"] == [80., 85., 5.], "Repair trajectory: " + key)
        for row in attempts:
            p = row["project"]
            require(row["cad_extremes_sha256"] == source["loads"]["cad"]["tsv_sha256"]
                    and (row["n1"], row["n2"], row["material"]) == (4, 5, "Q355B")
                    and p["rail_gauge_mm"] == 4200 and p["rated_load_kn"] == 20
                    and p["p16_mode"] == "bearing" and p["p16_mesh_mm"] == 40.
                    and p["end_load_mode"] == "plate" and p["eccentric_ratio"] == 1
                    and row["minimum"]["step"] == "LC9" and row["minimum"]["element"] == 2163
                    and row["minimum"]["clearance_mm"] == row["lc9"]["clearance_mm"],
                    "Bridge, support or LC9 mismatch: " + key)
            if key in repairs:
                params = baseline[key]["params"]
                require(all(p[k] == params[k] for k in ("wind_q_pa", "wind_cx", "lc7_footprint_mm", "test_load_split")),
                        "Incorrect load case " + key)
            audited.append(row)
        check_result(attempts[-1])

    request = saved_request()
    original = review_baseline()
    check_result(original)
    audited.append(original)
    positive = review_revise(**request, execute_solver=False)
    require(positive["status"] == MAPPED and positive["level_c"] == "VERIFIED_PENDING_REVIEW"
            and positive["mapping"]["status"] == positive["mapping"]["validate_interactive_edit"] == "MAPPED"
            and positive["cad_verified_domain"] and positive["design_hash_before"] != positive["design_hash_after"]
            and positive["analysis"]["section"] == [70, 70, 6]
            and positive["design_hash_after"] == positive["analysis"]["design_sha256"]
            and positive["design_hash_before"] == original["design_sha256"]
            and positive["baseline_registration_sha256"] == original["registration_sha256"]
            and positive["baseline_rst_sha256"] == original["rst_sha256"]
            and not positive["engineering_release"] and positive["new_solver_runs"] == 0,
            "SW-ANSYS chain: " + str(positive.get("reason")))
    check_result(positive["analysis"])
    audited.append(positive["analysis"])
    partial = review_revise(**saved_request("Partial6"), execute_solver=False)
    require(partial["status"] == REVIEW and partial["mapping"]["validate_interactive_edit"] == REVIEW
            and any(x["reason"] == "NONUNIFORM_CHORD_WALL"
                                                for x in partial["mapping"]["diagnostics"]), "Partial6")
    hard = review_revise(**dict(request, proposed_design={"bridge": {"rail_gauge_mm": 4300.}}), execute_solver=False)
    mass = review_revise(**dict(request, hard_locks=dict(LOCKS, mass_cap_hard=6400.)), execute_solver=False)
    require(hard["status"] == "HARD_LOCK_VIOLATION:rail_gauge" and mass["status"] == "HARD_LOCK_VIOLATION:mass_cap_hard"
            and all(r["new_solver_runs"] == 0 for r in (partial, hard, mass)), "Hard lock")
    plans = repair_plans(source, "c2")
    actual = {row["case_id"]: row for row in repairs["c2"]["attempts"]}
    narrow = bounded_repair(plans, BudgetLedger(3, 1, 2), LOCKS, lambda p: actual[p["case_id"]], target_clearance_mm=500.)
    require(narrow["status"] == "BUDGET_EXHAUSTED" and narrow["evaluated_count"] == 1
            and narrow["budget"]["remaining_candidates"] == 2 and narrow["budget"]["best_in_flight"]["case_id"] == plans[0]["case_id"],
            "Narrow budget")
    narrow.pop("attempts")
    narrow.update(target_clearance_mm=500., source="same-case independent audit replay")
    gate = plans[0]["ood"]
    borderline = clean_route(dict(plans[0]["design"], chord_mm=[70., 78., 6.]), plans[0]["analysis"])
    ood = repairs["c3"]["attempts"][0]["ood"]
    require([x["status"] for x in (gate, borderline, ood)] == ["IN_DOMAIN_HIGH_CONFIDENCE",
            "BORDERLINE_ACTIVE_VERIFY_REQUIRED", "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"], "Clean routing")
    proxy = final_acceptance_gate(apdl_verified=False, cad_mapped=False, rst_independent_audit=False,
                                  surrogate_only=True, require_cad=True)
    require(proxy["status"] == REVIEW and not proxy["cad_verified_domain"], "Proxy bypass")
    diagnostics = []
    for name in EXPLORATIONS:
        folder = RUNS_ROOT / STUDY / name
        reg = verify_registration(folder)
        require(reg["status"] == "ARCHIVED" and reg["archive_receipt"]["pending"] == 0
                and reg["cad_extremes_sha256"] != source["loads"]["cad"]["tsv_sha256"], "Exploration receipt")
        diagnostics.append(dict(case_id=name, registration_sha256=sha256(folder / "registration.json"),
                                rst_sha256=reg["files_sha256"]["case.rst"], receipt=reg["archive_receipt"],
                                excluded_reason="2E support table differs from sealed 1C"))
    archive = {r["case_id"]: r["rst_sha256"] for r in audited + diagnostics}
    require(len(archive) == len(audited + diagnostics), "Duplicate archive id")
    if not offline:
        archive_status()
    return dict(schema="wave3b-evidence-1", convention_version=VERSION, baseline_head=HEAD,
                engineering_release=False, whole_vehicle_verified=False, online_llm_called=False,
                study=STUDY, runs_root=str(RUNS_ROOT), source_sha256=source_hashes(), locks=LOCKS,
                baseline=baseline, repairs=repairs, controls=controls,
                ood_gate=dict(in_domain=gate, borderline=borderline, ood=ood),
                review_revise=dict(baseline_base45=original, positive_wall6=positive, negative_partial6=partial),
                guarded_rejections=dict(rail_gauge=hard, mass_cap_hard=mass, budget=narrow, proxy=proxy),
                archive=dict(registered=len(archive), archived=len(archive), pending=0, formal=len(audited),
                             rst_sha256_by_case=archive, excluded_explorations=diagnostics),
                assertion_inventory=inventory())

def summary(row):
    m = row["metrics"]
    return dict(case_id=row["case_id"], section_mm=row["section"], step=row["minimum"]["step"],
                control_element=row["minimum"]["element"], clearance_mm=m["clearance_3d_mm"],
                margin_mm=m["clearance_3d_mm"] - 150., errors=m["ansys_errors"], warnings=m["ansys_warnings"],
                steps=m["ansys_steps"], force_n=m["max_force_error_n"], moment_nmm=m["max_moment_error_nmm"],
                lc2_global_uymin_mm=m["global_uymin_mm"], lc2_beam_uymin_mm=m["beam_uymin_mm"],
                gap_mm=abs(m["global_uymin_mm"] - m["beam_uymin_mm"]),
                stress_mpa=[m["stress_combinations"][k]["peak_mpa"] for k in "ABC"],
                stress_limits_mpa=[m["stress_combinations"][k]["limit_mpa"] for k in "ABC"],
                lc5_mid_mm=m["lc5_static_stiffness"]["mid_mm"], lc5_cant_mm=m["lc5_static_stiffness"]["cant_mm"],
                min_rfy_n=min(m["support_reactions_positive"]), support_minima_n=m["support_reactions_positive"],
                registration_sha256=row["registration_sha256"], rst_sha256=row["rst_sha256"],
                status=row["gate"]["status"])


def report(data):
    positive = data["review_revise"]["positive_wall6"]
    rows = {}
    for k, result in {**data["repairs"], **data["controls"]}.items():
        items = result["attempts"]
        before = data["baseline"][k]["clearance_3d_mm"] if k in data["repairs"] else items[0]["metrics"]["clearance_3d_mm"]
        rows[k] = dict(before_mm=before, first_mm=items[0]["metrics"]["clearance_3d_mm"],
                       final=summary(items[-1]), budget=result["budget"])
    return dict(schema="wave3b-unification-1", convention_version=VERSION, baseline_head=HEAD,
                report=MARKDOWN.name, evidence=OUTPUT.name, evidence_sha256=digest(encode(data)), study=STUDY,
                engineering_release=False, whole_vehicle_verified=False, online_llm_called=False,
                hard_locks=LOCKS, ood_states={k: v["status"] for k, v in data["ood_gate"].items()},
                repair_and_controls=rows, cad_review=dict(case_id=positive["case_id"], status=positive["status"],
                    level_c=positive["level_c"], cad_verified_domain=positive["cad_verified_domain"],
                    binding=positive["final_gate"]["binding"], mechanics=summary(positive["analysis"]),
                    before_sha256=positive["design_hash_before"], after_sha256=positive["design_hash_after"],
                    partial6=data["review_revise"]["negative_partial6"]["status"]),
                rejection_codes={k: v["status"] for k, v in data["guarded_rejections"].items()},
                archive={k: data["archive"][k] for k in ("registered", "archived", "formal", "pending")},
                tests={k: data["assertion_inventory"][k] for k in ("python_tests", "csharp_assertions")})


def markdown(data, doc):
    def table_line(name, m):
        abc = " / ".join(f"{v:.4f}" for v in m["stress_mpa"])
        return (f"| {name} | {m['clearance_mm']:.4f} | {m['force_n']:.7f} | {m['moment_nmm']:.7f} | "
                f"{m['lc2_global_uymin_mm']:.4f} / {m['lc2_beam_uymin_mm']:.4f} | {abc} | "
                f"{m['lc5_mid_mm']:.4f} / {m['lc5_cant_mm']:.4f} | {m['min_rfy_n']:.2f} |")

    repairs, controls = doc["repair_and_controls"], data["controls"]
    positive = data["review_revise"]["positive_wall6"]
    mapped = doc["cad_review"]
    wall = mapped["mechanics"]
    base = summary(data["review_revise"]["baseline_base45"])
    archive, tests = doc["archive"], doc["tests"]
    table = "\n".join([table_line(k, item["final"]) for k, item in repairs.items()]
                      + [table_line("Base45", base), table_line("Wall6", wall)])
    def trajectory(key):
        b = repairs[key]
        f = b["final"]
        return (f"| {key} | {b['before_mm']:.4f} | {b['before_mm'] - 150.:+.4f} | {b['first_mm']:.4f} | "
                f"{f['clearance_mm']:.4f} | {f['margin_mm']:+.4f} | {f['control_element']} |")
    lines = "\n".join(trajectory(k) for k in ("c2", "c3"))
    compare = "\n".join(f"- `{k}` 从 {repairs[k]['before_mm']:.4f} mm 提升到 "
                        f"{repairs[k]['final']['clearance_mm']:.4f} mm。" for k in controls)
    return f"""## 3B 统一闭环、修订复核与加载净空修复

基线 `0c66d00`，运行批次 `{STUDY}`。3B 控制协议沿用 0A-3A 静力求解口径。全部算例以毫米、牛顿和兆帕计量。未调用线上 LLM。

### 1C 实算复核

固定 4×5、轨距 4200 mm、Q355B、20 kN、bearing 40 mm、全板端载 plate100。桥面宽 16410 mm。复用 1C 的桥形与 P16 实测表，SHA-256 为 `{data['repairs']['c2']['attempts'][0]['cad_extremes_sha256']}`。1C 和 2D 封存文件记录了不同的风荷载、LC7 足印和试验载荷分配，plate100 表示端部偏载比例 1.0。

- c2 采用 125 Pa、Cx 1.30、LC7 足印 200 mm、`legacy_scaled`。
- c3 采用 150 Pa、Cx 1.70、LC7 足印 100 mm、`jtt1430_split`。

两例均由 70×70×5 开始，在 LC9 右侧 G4 塔架单元 2163 控制。先试全局加厚至 6 mm，实测净空进一步下降。控制器随后改为 80×85×5，满足加载净空下限 150 mm。以下为旋转后截面外缘与桥形的最小距离，单位 mm。结论仅限本次候选集，未证明全局最轻或最优。

| 工况 | 原净空 | 原裕量 | 70×70×6 | 80×85×5 | 修后裕量 | 控制单元 |
|---|---:|---:|---:|---:|---:|---:|
{lines}

另设两组 200 mm 足印、`jtt1430_split` 的单独对照，各自实算 70×70×5 与 80×85×5。`c3_200` 保留 150 Pa、Cx 1.70。`c3_200_matched` 改为 125 Pa、Cx 1.30。两组都不替代封存 c3。

{compare}

### 独立 RST 审计

各行均为 11 步、0E/0W。力残差不高于 0.01 N，力矩残差不高于 2.0 N·mm，LC2 全局与梁位移差不超过 5.0 mm。A/B/C 限值为 239.9 / 264.9 / 291.0 MPa。LC5 跨中和悬臂限值为 5.25 / 18.1731 mm。支承列取 11 步共 44 个竖向反力的最小值。

| 验收对象 | 3D 净空 mm | 力 N | 力矩 N·mm | LC2 全局 / 梁 mm | A / B / C MPa | LC5 跨中 / 悬臂 mm | 最小反力 N |
|---|---:|---:|---:|---:|---:|---:|---:|
{table}

### 控制与最终验收边界

- 每个修复工况的决策、评价、修订预算分别为 3、3、2，实际为 2、2、1。硬锁在求解前核对。Clean PI-GP 使用 3A 封存的 42 条去重样本。`IN_DOMAIN_HIGH_CONFIDENCE` 只参与排序。c2 先按尺寸改动量、再按预测质量排序。`BORDERLINE_ACTIVE_VERIFY_REQUIRED` 和 `OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY` 均绕过代理结论。c3 原工况直接实算。
- c2、c3 和 200 mm 对照的修复状态均为 `{CONCEPT}`，`cad_verified_domain=false`。2C 的 H85a 提供截面参数见证，其桥面宽与 1C 不同，未将其提升为同构型 CAD 验收。
- 原生 SW 2018 正例单独使用 2E 的 Base45 与 Wall6 流线型桥形。2E 原注册记录没有当前必需的口径版本与力矩容差字段，本批用原设计和原实测表重新求解 `review_base45`，再读取 `structure-readback-1`，检查保存重开、零件哈希、联动件、内外壁和实测表。全局壁厚 5→6 mm 共 {len(positive['mapping']['changes'])} 项尺寸变化，`validate_interactive_edit` 与差异映射均为 `MAPPED`。本批生成新宏并重新求解 `review_wall6`。最终状态为 `{mapped['status']}`，层级 C 为 `{mapped['level_c']}`，`cad_verified_domain=true`。该验收只适用于这份回读与载荷组合。
- 原生 IR 摘要为 `{mapped['binding']['ir_sha256']}`，修订设计文件摘要为 `{mapped['binding']['design_sha256']}`，ASCII 宏摘要为 `{mapped['binding']['macro_sha256']}`，RST 摘要为 `{mapped['binding']['rst_sha256']}`。主弦强轴顺序为 `SECDATA,H,B`。
- Partial6 检出 `NONUNIFORM_CHORD_WALL`，返回 `MAPPING_REVIEW_REQUIRED`。轨距改为 4300 mm 和实测 CAD 总质量超过 6400 kg 的请求分别返回 `HARD_LOCK_VIOLATION:rail_gauge` 与 `HARD_LOCK_VIOLATION:mass_cap_hard`。仅凭代理预测请求最终验收返回 `MAPPING_REVIEW_REQUIRED`。三类拒判均未发起求解。
- 按 500 mm 目标重放同一实算序列，`evaluation_budget=1` 时返回层级 C `BUDGET_EXHAUSTED`。已评 1 个，剩余 2 个，保留首个未通过记录。没有复用修改前的通过状态。
- 静力与加载净空通过不代表整车、模态、疲劳、局部峰值收敛或工程放行。所有状态均保持 `engineering_release=false` 和 `whole_vehicle_verified=false`。

### 复现与归档

通过 `dynamic_case_registry.py` 在 E 盘串行求解并由既有归档入口提交 WLB。本批归档 {archive['archived']} 份 RST，其中 {archive['formal']} 份用于正式链和对照，另有 3 份使用 2E 支承表的探索记录单独保留，未计入 1C 验收。`sealed_c2_80x85x5` 登记文件最后一次原子替换遇到文件占用。核对注册器临时文件与完整输出哈希、回执后续写完成，并通过 `verify_registration`，没有重复求解。WLB 待归档 {archive['pending']}。新增 Python 测试 {tests['python_tests']} 项，C# 断言 {tests['csharp_assertions']} 项。

`wave3b_evidence.py --offline` 核对源文件、登记、原路径哈希、保存的审计和报告。无参数运行时另行重读正式 RST。两种模式校验同一份 `wave3b_evidence.json`，SHA-256 为 `{doc['evidence_sha256']}`。
"""


def prior_lock():
    old_md = LOCK_MD.read_bytes().split(b"\r\n## 3B ", 1)[0]
    old_json = LOCK.read_bytes().split(b',\r\n  "wave3_3b":', 1)[0]
    if not old_json.endswith(b"\r\n}\r\n"):
        old_json += b"\r\n}\r\n"
    require(digest(old_md) == PREFIX_MD_SHA and digest(old_json) == PREFIX_JSON_SHA,
            "Prior 2C/2D/2E/3A convention lock changed")
    return old_md, old_json


def artifacts(data):
    doc = report(data)
    section = markdown(data, doc).replace("\n", "\r\n").encode("utf-8")
    md, source = prior_lock()
    node = json.loads(encode(doc))
    node["report_sha256"] = digest(encode(doc))
    node["section_sha256"] = digest(section)
    lock = json.loads(source)
    lock["wave3_3b"] = node
    blob = (json.dumps(lock, ensure_ascii=False, indent=2, allow_nan=False) + "\n").replace("\n", "\r\n").encode()
    require(blob.startswith(source[:-5] + b',\r\n  "wave3_3b":'), "Non-additive JSON lock update")
    return {OUTPUT: encode(data), REPORT: encode(doc), MARKDOWN: section,
            LOCK_MD: md + b"\r\n" + section, LOCK: blob}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.offline and args.write:
        parser.error("Publication requires live RST replay")
    if args.write and "wave3_3c" in read_json(LOCK):
        parser.error("3B is sealed under 3C and cannot be republished")
    data = build_evidence(offline=args.offline)
    outputs = artifacts(data)
    for path, content in outputs.items():
        if args.write and (not path.exists() or path.read_bytes() != content):
            path.write_bytes(content)
        require(sealed_bytes(path) == content, f"3B artifact differs: {path}")
    print(json.dumps(dict(ok=True, offline=args.offline, evidence_sha256=sha256(OUTPUT), tests=report(data)["tests"],
                          archive=report(data)["archive"]), ensure_ascii=False))


if __name__ == "__main__":
    main()
