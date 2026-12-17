#!/usr/bin/env python3
"""Offline replay of immutable v2 raw replies under v2.1 normalization/scoring.

No credentials, network calls, ANSYS or CAD. Importing the frozen runner loads
functions only. Raw rule output was not saved: reconstruct it before the common
normalizer and require exact parity with all 24 saved v2 rule results first.
New runs require a fresh destination; an existing run is never overwritten.
"""
import argparse
from copy import deepcopy
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from v2_1.requirement_contract import normalize_requirement
from v2_1.scoring import SCORING_VERSION, grade_repair_verdict, recorded_repair_verdict, score_parser
import run_step2_independent_benchmark as legacy
from envelope_solver_v2 import BridgeCrossSectionInput, solve_cross_section_v2
from llm_closed_loop_engine import build_bridge_from_parsed


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def signature(parsed, name):
    try:
        solved = solve_cross_section_v2(build_bridge_from_parsed(name, parsed))
        candidate = solved.get("recommended")
        return [solved["status"], [candidate["n1"], candidate["n2"]] if candidate else None]
    except (ValueError, TypeError, KeyError, OverflowError):
        return ["INVALID_PARSED_CONTRACT", None]


def raw_rule(task):
    normalizer = legacy.normalize_requirement_load
    try:
        legacy.normalize_requirement_load = lambda parsed, text: deepcopy(parsed)
        return legacy.rule_parse_desktop_v2(task["text"], task.get("current_state"))
    finally:
        legacy.normalize_requirement_load = normalizer


def read_raw_model(row):
    text = row["meta"]["raw_content"]
    # Only reproduce the documented JSON/fence extraction, never salvage fields
    # from scored/normalized v2 output when an actual raw reply is available.
    text = text.strip()
    if text.startswith("```"):
        text = text[text.index("\n")+1:text.rfind("```")].strip()
    result = json.loads(text)
    if not isinstance(result, dict):
        raise ValueError("Raw reply is not a JSON object")
    return result


def run(output):
    started = time.perf_counter()
    if output.exists():
        raise FileExistsError("Refusing to overwrite an existing replay: " + str(output))
    protocol_path = ROOT / "step2_independent_eval_protocol_v2.json"
    results_path = ROOT / "step2_independent_results_v2.json"
    manifest_path = ROOT / "system_v2_freeze_manifest.json"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    old = json.loads(results_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = {Path(p) for p in manifest["files_sha256"]} | {protocol_path, results_path, manifest_path, ROOT / "run_step2_independent_benchmark.py", ROOT / "step2_independent_protocol_v2.py", ROOT / "ch5_step2_independent_benchmark_report.md"}
    before = {str(p): sha(p) for p in sorted(sources)}
    mismatches = [p for p, expected in manifest["files_sha256"].items() if before[p] != expected]
    if mismatches or sha(protocol_path) != old["protocol_sha256"]:
        raise RuntimeError("Frozen baseline identity mismatch; not replaying a moving baseline")
    task_map = {t["id"]: t for t in protocol["suite_a_tasks"]}
    # Verify that reconstructed rule output really belongs to this baseline.
    for row in old["suite_a"]["rule_desktop_v2"]["cases"]:
        task = task_map[row["id"]]
        if legacy.rule_parse_desktop_v2(task["text"], task.get("current_state")) != row["parsed"]:
            raise RuntimeError("Rule reconstruction parity failed: " + task["id"])
    output.mkdir(parents=True, exist_ok=False)
    baseline = output / "baseline_v2"
    baseline.mkdir()
    for path in (protocol_path, results_path, manifest_path, ROOT / "design_contract.py", ROOT / "run_step2_independent_benchmark.py", ROOT / "ch5_step2_independent_benchmark_report.md"):
        (baseline / path.name).write_bytes(path.read_bytes())
    suite_a, csv_rows, corrections = {}, [], []
    for arm, group in old["suite_a"].items():
        cases = []
        for row in group["cases"]:
            task = task_map[row["id"]]
            raw = raw_rule(task) if arm == "rule_desktop_v2" else read_raw_model(row)
            normalized = normalize_requirement(raw, task["text"], task.get("current_state"))
            got_sig = signature(normalized["requirement"], task["id"])
            ref_sig = signature(task["ref"], task["id"] + "_ref")
            score = score_parser(raw, normalized, task["ref"], got_sig, ref_sig)
            old_audit = {"requirement": row["parsed"], "blocking_issues": []}
            old_score = score_parser(raw, old_audit, task["ref"], row["score"]["solver_signature"], ref_sig)
            changed = [{"field": field, "v2": row["parsed"].get(field), "v2_1": normalized["requirement"].get(field)}
                       for field in sorted(set(row["parsed"]) | set(normalized["requirement"]))
                       if row["parsed"].get(field) != normalized["requirement"].get(field)]
            if changed:
                corrections.append({"arm": arm, "id": task["id"], "changes": changed})
            case = {"id": task["id"], "group": task["group"], "text": task["text"],
                    "raw_source": "reconstructed_pre_postprocess_rule_24_of_24_parity" if arm == "rule_desktop_v2" else "saved_meta.raw_content",
                    "raw_reply": raw, "normalization": normalized, "score_v2_1": score,
                    "v2_scored_by_same_v2_1_rubric": old_score, "original_v2_score": row["score"],
                    "changes_from_saved_v2": changed}
            cases.append(case)
            csv_rows.append({"arm": arm, "id": task["id"], "raw_all_fields": score["raw_fields"]["all_fields_match"],
                             "normalized_all_fields": score["normalized_fields"]["all_fields_match"],
                             "normalized_operational_fields": score["normalized_fields"]["operational_fields_match"],
                             "geometry_signature": score["geometry_signature_match"],
                             "strict_parser_geometry_acceptance": score["strict_parser_geometry_acceptance"],
                             "end_to_end_cad_cae": "NOT_EVALUATED"})
        summary = {"n": len(cases)}
        for name, selector in {
            "raw_all_fields_match": lambda c: c["score_v2_1"]["raw_fields"]["all_fields_match"],
            "normalized_all_fields_match": lambda c: c["score_v2_1"]["normalized_fields"]["all_fields_match"],
            "normalized_operational_fields_match": lambda c: c["score_v2_1"]["normalized_fields"]["operational_fields_match"],
            "geometry_signature_match": lambda c: c["score_v2_1"]["geometry_signature_match"],
            "strict_parser_geometry_acceptance": lambda c: c["score_v2_1"]["strict_parser_geometry_acceptance"],
            "operational_parser_geometry_acceptance": lambda c: c["score_v2_1"]["operational_parser_geometry_acceptance"],
            "v2_strict_acceptance_under_same_rubric": lambda c: c["v2_scored_by_same_v2_1_rubric"]["strict_parser_geometry_acceptance"],
        }.items():
            summary[name] = sum(bool(selector(c)) for c in cases)
        summary["end_to_end_cad_cae_evaluated"] = 0
        suite_a[arm] = {"summary": summary, "cases": cases}

    b_tasks = {t["id"]: t for t in protocol["suite_b_tasks"]}
    suite_b = {}
    for arm, group in old["suite_b"].items():
        rows = []
        for row in group["tasks"]:
            task = b_tasks[row["id"]]
            bridge = BridgeCrossSectionInput(**task["bridge"])
            geometry = solve_cross_section_v2(bridge)
            operational_record = {key: deepcopy(row.get(key)) for key in ("accepted_design", "apdl_history", "decisions", "hard_lock_violations", "protocol_violations")}
            verdict = recorded_repair_verdict(bridge, geometry, operational_record, task.get("mass_cap_kg"), task.get("mass_waivable", False))
            grade = grade_repair_verdict(verdict, task["expected_outcome"])
            rows.append({"id": row["id"], "old_status": row["final_status"], "old_success": row["task_success"],
                         "operational_verdict": verdict, "grading": grade,
                         "expected_outcome_for_grading_only": task["expected_outcome"]})
        suite_b[arm] = {"summary": {"n": len(rows), "trace_supported_matches": sum(r["grading"]["matches_expected_with_evidence"] for r in rows),
                                  "insufficient_evidence": sum(r["grading"]["evidence_insufficient"] for r in rows),
                                  "unproven_mass_infeasibility": sum(r["grading"]["unproven_infeasibility"] for r in rows),
                                  "known_feasible_not_solved": sum(r["grading"]["known_feasible_not_solved"] for r in rows),
                                  "new_ansys_runs": 0, "new_cad_runs": 0}, "tasks": rows}
    after = {p: sha(p) for p in before}
    if before != after:
        raise RuntimeError("A protected source changed during replay")
    record = {"version": SCORING_VERSION, "dataset_role": "posthoc_correction_and_regression_not_new_blind_test",
              "created_at": datetime.now(timezone.utc).isoformat(), "duration_s": round(time.perf_counter()-started, 3),
              "source_protocol_sha256": sha(protocol_path), "source_results_sha256": sha(results_path),
              "suite_a": suite_a, "suite_b_trace_only": suite_b, "corrections": corrections,
              "limitations": ["No new model outputs or statistical superiority claim", "No CAD/FEA end-to-end replay", "Geometry uses unchanged v2 approximation pending separate original-drawing correction", "Mass cap component scope requires engineering confirmation", "Suite B trace checks are not independent FEA re-execution"]}
    write_json(output / "replay_results_v2_1.json", record)
    write_json(output / "preservation_check.json", {"old_files_unchanged": before == after, "before": before, "after": after,
               "frozen_manifest_mismatches": mismatches, "rule_reconstruction_parity": "24/24", "new_api_calls": 0, "new_ansys_runs": 0, "cad_modified": False})
    with (output / "suite_a_scores_v2_1.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(csv_rows[0]))
        writer.writeheader()
        writer.writerows(csv_rows)
    lines = ["## Material Passport", "", "- Origin Skill: academic-research-suite / experiment-agent", "- Origin Mode: validate / authorized offline replay",
             "- Origin Date: 2026-12-11", "- Verification Status: VERIFIED (deterministic contract replay only; no live CAD/FEA/API)",
             "- Version Label: v2.1.0-posthoc-replay", "", "## 本次修复", "",
             "保留冻结v2全部代码和结果，新增显式v2.1入口。显式单位转换只在载荷角色内进行；保留模型语义转译结果并单独评分；未提及改变载荷的增量请求沿用上一轮载荷。质量上限独立保存，不再把6.2吨当成60.80123kN载荷。硬性不许超重不会被`允许超重`子串误判为可让步。", "",
             "自重实值、质量上限和载荷分开；`总重`的组成不自动等同结构自重。总重是否包括载荷、行走机构等仍待工程确认，不能直接拿APDL结构质量作总重验收。", "", "## 评分定义（事后修订口径）", "",
             "主指标为全部14个指定字段正确＋几何签名一致＋无阻断性契约问题。原始回复、后处理结果、几何签名分别报告。保留hard_locks标签评分；剔除该标签的可执行字段匹配只作次指标。缺失键不再自动当作null/false。", "",
             "CAD/CAE完整验收一律标记NOT_EVALUATED，不把A解析与B修正合并成34个端到端成功。下面是旧任务的修正回放，不能称为新的未见盲测或据此主张统计优越性。", "",
             "| 方法 | 原始全部字段 | 修正后全部字段 | 修正后可执行字段 | 几何签名 | 主指标 | 旧结果按同一主指标重评 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for arm, group in suite_a.items():
        s = group["summary"]
        keys = ("raw_all_fields_match", "normalized_all_fields_match", "normalized_operational_fields_match", "geometry_signature_match", "strict_parser_geometry_acceptance", "v2_strict_acceptance_under_same_rubric")
        lines.append("| " + arm + " | " + " | ".join(f"{s[k]}/24" for k in keys) + " |")
    lines += ["", "规则原始输出未落盘，表中该列是从相同源代码重建的共同后处理前结果，已验证旧入口24/24与保存结果完全一致；三模型均直接读取保存的meta.raw_content。", "", "## IND-P09复核", "",
              "| 方法 | 旧额定载荷/kN | 原始或重建载荷/kN | v2.1载荷/kN | 质量上限/kg | 可豁免 |",
              "|---|---:|---:|---:|---:|---|"]
    for arm, group in suite_a.items():
        c = next(c for c in group["cases"] if c["id"] == "IND-P09")
        old_case = next(c for c in old["suite_a"][arm]["cases"] if c["id"] == "IND-P09")
        p = c["normalization"]["requirement"]
        lines.append(f"| {arm} | {old_case['parsed']['rated_load_kn']} | {c['raw_reply'].get('rated_load_kn')} | {p.get('rated_load_kn')} | {p.get('soft_mass_cap_kg')} | {p.get('soft_mass_waivable')} |")
    lines += ["", "## B组既有轨迹的证据分级", "",
              "运行判定函数不接收expected_outcome；仅在独立评分函数中对照答案。几何拒判以冻结v2有限模板求解器为证，已接受方案复核记录中的实测力学、质量、轨距和布局。未找到方案且无完整无解证书的R05改为NO_SOLUTION_FOUND_IN_RECORDED_SEARCH，不把预算耗尽算成已证明无解。这表示证据不足，不直接判定模型拒判推理错误。", "",
              "| 方法 | 有记录证据支持的结果 | 无解证据未完备 | 已知可行但未找到 |", "|---|---:|---:|---:|"]
    for arm, group in suite_b.items():
        s = group["summary"]
        lines.append(f"| {arm} | {s['trace_supported_matches']}/10 | {s['unproven_mass_infeasibility']}/10 | {s['known_feasible_not_solved']}/10 |")
    lines += ["", "## 复现与保留", "", "- 原始结果、协议、冻结清单及所有封存源文件哈希在回放前后相同。另附baseline_v2字节副本。",
              "- 无API请求、无ANSYS求解、无CAD修改。几何采用未改的v2，因此原图映射误差并未在本步骤被修复。",
              "- 来源及逐字段差异见replay_results_v2_1.json；文件哈希见preservation_check.json；逐题表见suite_a_scores_v2_1.csv。",
              "- 新入口：`E:\\python3.12.0\\python.exe -X utf8 v2_1\\replay_saved_parser.py --output <新目录>`。已有输出目录会被拒绝覆盖。",
              "", "## 统计解释检查", "", "本轮不新增p值检验。11类检查覆盖：Simpson（不混合A/B）；生态（不外推全部桥梁）；选择偏差（旧任务回归）；碰撞点（不比较不同成功子集质量）；基率（解析/修正分开）；回归均值（不作前后因果归因）；幸存者（保留全部96条解析）；多重比较（无新增检验）；分析路径（明确事后修订）；因果归因（共同后处理修复不冒称模型提升）；反向因果（不适用）。覆盖11/11。", ""]
    (output / "修复与离线复核报告.md").write_text("\n".join(lines), encoding="utf-8")
    code_files = [*Path(__file__).resolve().parent.glob("*.py"), Path(__file__).resolve().parent / "README.md", Path(__file__).resolve().parent / "scoring_policy.json"]
    write_json(output / "revision_manifest.json", {"version": "2.1.0", "source_sha256": {str(p): sha(p) for p in code_files if p.exists()}, "input_sha256": {str(protocol_path): sha(protocol_path), str(results_path): sha(results_path)}, "report_sha256": sha(output / "修复与离线复核报告.md")})
    print(json.dumps({"output": str(output), "old_files_unchanged": True,
                      "suite_a": {arm: g["summary"] for arm, g in suite_a.items()},
                      "suite_b_trace_only": {arm: g["summary"] for arm, g in suite_b.items()},
                      "corrected_rows": len(corrections)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    def offline_only(*unused_args, **unused_kwargs):
        raise RuntimeError("Live network / FEA tools are disabled in the offline replay")
    with patch.object(legacy, "call_model_json", offline_only), patch.object(legacy, "evaluate_apdl_calibrated", offline_only), patch("urllib.request.urlopen", offline_only):
        run(args.output.resolve())
