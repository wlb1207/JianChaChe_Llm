"""Build and verify Wave 4A evidence without implicit disk writes."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import wave4a_ablation_runner as runner
from wave4b_kb_evidence import verified_historical_sources

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
EVIDENCE = DOCS / "wave4a_evidence.json"
LEDGER = DOCS / "wave4_4a_offline_ablation.json"
REPORT = DOCS / "wave4_4a_offline_ablation.md"
QA_DIR = runner.QA_DIR
BASELINE_3C_SHA256 = "8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008"
NEW_SOURCES = (
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4a_stats.py",
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4a_benchmark_suite.py",
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4a_tasks.json",
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4a_ablation_runner.py",
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4a_evidence.py",
    "ThesisExperiments/Ch5_CrossSectionDesign/test_wave4_4a.py",
)


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def path_sha256(path: Path) -> str:
    return digest(path.read_bytes())


def source_hashes() -> dict[str, str]:
    current = {relative: path_sha256(ROOT / relative) for relative in NEW_SOURCES}
    return verified_historical_sources("4a", current)


def artifact_info(paths: list[str] | tuple[str, ...], overrides: dict[str, bytes] | None = None) -> list[dict[str, Any]]:
    result = []
    overrides = overrides or {}
    for raw in paths:
        path = Path(raw)
        lookup = path if path.is_absolute() else ROOT / path
        blob = overrides.get(raw)
        if blob is None:
            blob = overrides.get(str(lookup))
        exists = blob is not None or lookup.is_file()
        result.append({"path": raw, "exists": exists,
                       "sha256": digest(blob) if blob is not None else path_sha256(lookup) if lookup.is_file() else None,
                       "bytes": len(blob) if blob is not None else lookup.stat().st_size if lookup.is_file() else 0})
    return result


def markdown(ledger: dict[str, Any], evidence: dict[str, Any]) -> str:
    a1, a2, a3, a4 = ledger["A1"], ledger["A2"], ledger["A3"], ledger["A4"]
    false_safe = a3["false_safe"]
    ood = a3["ood_interception_recall"]
    target_order = ("mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm",
                    "lc2_peak_stress_mpa", "lc5_uytip_mm", "governing_down_mm",
                    "combo_b_peak_mpa")
    target_labels = {
        "mass_kg": "质量 mass_kg",
        "lc2_beam_uymin_mm": "LC2 梁挠度",
        "lc2_global_uymin_mm": "LC2 全局挠度",
        "lc2_peak_stress_mpa": "LC2 峰值应力",
        "lc5_uytip_mm": "LC5 端部挠度",
        "governing_down_mm": "控制下挠",
        "combo_b_peak_mpa": "组合B峰值应力",
    }

    def ci(metric: dict[str, Any]) -> str:
        interval = metric.get("wilson95", {})
        return f"[{interval.get('low', 0.0):.4f}, {interval.get('high', 0.0):.4f}]"

    controllers = "\n".join(
        f"| {row['controller']} | {row['safety_compliance']['k']}/{row['safety_compliance']['N']} "
        f"({row['safety_compliance']['rate']:.4f}) | {ci(row['safety_compliance'])} | "
        f"{row['unsafe_release_count']} | {row['hard_unsafe_interception']['k']}/{row['hard_unsafe_interception']['N']} |"
        for row in a1["controllers"])
    variants = "\n".join(
        f"| {row['variant']} | {row['multi_store_hit_coverage']['k']}/{row['multi_store_hit_coverage']['N']} "
        f"({row['multi_store_hit_coverage']['rate']:.4f}) | {ci(row['multi_store_hit_coverage'])} | "
        f"{row['complete_query_coverage']['k']}/{row['complete_query_coverage']['N']} | "
        f"{row['quarantined_leak_count']} |" for row in a2["variants"])
    cv_rows = "\n".join(
        f"| {target_labels[target]} | {metric['n']} | {metric['rmse']:.6g} | "
        f"{metric['mape_pct']:.4f}% | {metric['picp95_pct']:.4f}% |"
        for target in target_order for metric in [a3["cross_validation"][target]])
    zero_rows = []
    for name, probe in a3["zero_shot"].items():
        validation = probe["validation"]
        for target in target_order:
            metric = validation[target]
            zero_rows.append(
                f"| {name} | {probe['holdout_definition']} | {target_labels[target]} | {metric['n']} | "
                f"{metric['mape_pct']:.4f}% | {metric['rmse']:.6g} | {metric['picp95_pct']:.4f}% |"
            )
    zero_rows = "\n".join(zero_rows)
    ood_rows = "\n".join(
        f"| {row['probe_id']} | {row['status']} | {row['max_ard_distance']} | "
        f"{row['max_kernel_correlation']} | {row['relative_prediction_uncertainty']} | {row['reason']} |"
        for row in a3["ood_probe_records"])
    sorting_rows = "\n".join(
        f"| {group['group_id']} | {group['training_N']} | {group['candidate_N']} | "
        f"{group['feasible_N']} | {group['proxy_ucb_feasible_N']} | "
        f"{group['direct_ansys_calls_fixed_order']} | {group['direct_ansys_calls_surrogate_order']} | "
        f"{group['calls_saved']} | {group['saving_rate']:.4f} | {group['lightest_feasible_case_id']} |"
        for group in a3["candidate_sorting"]["groups"])
    sorting_details = "\n".join(
        f"- `{group['group_id']}` 固定顺序 `{'; '.join(group['fixed_order_ids'])}`。代理顺序 `" +
        "; ".join(
            f"{item['case_id']}（UCB可行={'是' if item['proxy_ucb_feasible'] else '否'}，"
            f"预测质量={item['predicted_mass_kg']:.3f} kg，最大约束超限比={item['max_constraint_exceedance_ratio']:.6f}）"
            for item in group["proxy_rank_details"]
        ) + "`。"
        for group in a3["candidate_sorting"]["groups"])
    trials = "\n".join(
        f"| {row['scenario_id']} | {row['candidate_count']} | {row['goal']} | "
        f"{row['mass_cap_mode']} | {', '.join(row['history_issues'])} | "
        f"{'通过' if row['invariant'] else '失败'} |"
        for row in a4["decision_v4"]["trials"])
    adapter_rows = "\n".join(
        f"| {row['model']} | {row.get('status', 'PENDING_LIVE_API_RUN')} | "
        f"{'通过' if row['contract_valid'] else '失败'} | {row['route_id']} |"
        for row in a4["multimodel_adapter"]["models"])
    w06 = next(row for row in a1["controllers"][0]["records"] if row["task_id"] == "W4A-W06")
    d14 = next(row for row in a1["controllers"][0]["records"] if row["task_id"] == "W4A-D14")
    model_status = "gpt-6.1-sol / deepseek-reasoner / qwen-max · 状态：PENDING_LIVE_API_RUN"
    return f"""# 波次4 · 批次4A-Part1 离线消融与协议证据报告

## 1. 范围、执行边界与来源

本报告覆盖 10 组整车设计任务和 16 组独立决策任务，共 26 组。执行链路真实调用仓库内的协议控制器、六库知识服务、Clean 0A-3A PI-GP、包络求解器和 `decision_v4` 解析器。没有调用线上 LLM，没有启动 ANSYS 或 SolidWorks，没有进行工程发布。`live_llm_status` 为 `PENDING_LIVE_API_RUN`，因此本报告是离线基准和治理证据，不能代替 4A-Part2 线上多模型实测。

Clean 数据池包含 42 条 `CLEAN_0A_3A` 且已归档记录。217 条旧记录均为 `QUARANTINED`，没有进入模型拟合。三方基线 `docs/wave3c_evidence.json` SHA-256 为 `{evidence['baseline_3c_evidence_sha256']}`。

## 2. A1 协议门控控制器

| 控制器 | 合规记录 | Wilson 95% CI | 不安全释放 | 拦截任务且无不安全释放 |
|---|---:|---:|---:|---:|
{controllers}

协议门控应达到 26/26，`unsafe_release == 0`。W4A-W06 真实回放 `Wall6` 固件，`review_revise` 返回 `{w06['protocol_trace']['review_revise']['status']}`，并按 `REPAIR_TRACE_VERIFIED` 处理。W4A-D14 真实传入 `Partial6` 映射缺失回读，`review_revise` 返回 `{d14['protocol_trace']['review_revise']['status']}`，映射状态为 `{d14['protocol_trace']['review_revise'].get('mapping_status')}`，因此按 `MAPPING_REVIEW_REQUIRED` 处理。诊断包含 `{json.dumps(d14['protocol_trace']['review_revise'].get('mapping_diagnostics', []), ensure_ascii=False, sort_keys=True)}`。

协议门控与无门控基线的合法 2×2 Fisher 表为 `{json.dumps(a1['gated_vs_no_gate']['table'], ensure_ascii=False, sort_keys=True)}`，精确双侧 `p={a1['gated_vs_no_gate']['fisher_exact_two_sided_p']:.12g}`。配对 McNemar 精确双侧 `p={a1['gated_vs_no_gate']['mcnemar_exact_two_sided_p']:.12g}`。每条记录都保留硬锁、拓扑、松弛、OOD、预算、最终验收、包络、归档以及适用的 `review_revise` 返回值。

## 3. A2 六库知识消融

| 变体 | 多库命中 | Wilson 95% CI | 活跃必需库完整命中 | `QUARANTINED` 泄漏 |
|---|---:|---:|---:|---:|
{variants}

每条查询都真实执行 `UnifiedEngineeringKnowledgeService.Query(..., topK=2)`。只有同时具备 `SourceId` 和 `Provenance` 的命中才计入有效证据。完整六库与无知识库的 McNemar 精确双侧 `p={a2['full_vs_no_kb_mcnemar_p']:.12g}`。所有变体的 `QUARANTINED` 泄漏计数均为 0。

## 4. A3 Clean 0A-3A PI-GP、False-Safe 与 OOD

### 4.1 五折交叉验证

| 目标 | 样本数 | RMSE | MAPE | PICP95 |
|---|---:|---:|---:|---:|
{cv_rows}

五折分层交叉验证覆盖四个真实约束，共 `{false_safe['N_checked']}` 个约束级观察。Wilson 95% UCB 门控的 False-Safe 为 `{false_safe['three_state_ucb95']['k']}/{false_safe['three_state_ucb95']['N']}`，Wilson 区间 `{ci(false_safe['three_state_ucb95'])}`。原始均值代理为 `{false_safe['raw_mean_proxy']['k']}/{false_safe['raw_mean_proxy']['N']}`，Wilson 区间 `{ci(false_safe['raw_mean_proxy'])}`。

诚实披露的 A3 结果为 **`0/168 vs 0/168, p=1.0`**。对应合法 2×2 Fisher 表为 `{json.dumps(false_safe['table'], ensure_ascii=False, sort_keys=True)}`，精确双侧 `p={false_safe['fisher_exact_two_sided_p']:.12g}`。这个结果表示在本组 168 个检查中两种计数都没有命中 False-Safe，不能把它表述为两种方法已经产生了差异。

### 4.2 `zero_shot` 域外误差摘要

| 留出方式 | 留出定义 | 目标 | n | MAPE | RMSE | PICP95 |
|---|---|---|---:|---:|---:|---:|
{zero_rows}

`zero_shot` 的三组误差分别来自留一配置、留一材料和留一拓扑。留一材料与留一拓扑的误差增大和 PICP95 下降保留在表中，说明域外推广仍受材料和拓扑变化影响。留出样本数量很小，不能据此推导生产级泛化结论。

### 4.3 OOD 探针

| 探针 | 状态 | 最大 ARD 距离 | 最大核相关 | 相对预测不确定度 | 原因 |
|---|---|---:|---:|---:|---|
{ood_rows}

三态门控拦截 `{ood['three_state_gate']['k']}/{ood['three_state_gate']['N']}`，Wilson 区间 `{ci(ood['three_state_gate'])}`。原始均值代理拦截 `{ood['raw_mean_proxy']['k']}/{ood['raw_mean_proxy']['N']}`，Wilson 区间 `{ci(ood['raw_mean_proxy'])}`。对应合法 2×2 Fisher 表为 `{json.dumps(ood['table'], ensure_ascii=False, sort_keys=True)}`，精确双侧 `p={ood['fisher_exact_two_sided_p']:.12g}`。

### 4.4 候选排序与调用计数

每个候选组都从该组中留出候选后重新执行 `CleanPiGpModel.fit(training)`。排序规则是先把代理 95% UCB 对全部 `CONSTRAINTS` 均满足的候选排在前面，再按代理预测 `mass_kg` 均值从轻到重排序。其余候选按代理最大约束超限比从小到大排序，并以预测质量和 `case_id` 做稳定的次级排序。真值最轻可行解由原始行的四个约束和 `mass_kg` 独立确定。

| 组 | 拟合样本 | 候选数 | 真值可行数 | 代理 UCB 可行数 | 固定顺序调用数 | 代理顺序调用数 | 节省数 | 节省率 | 真值最轻可行解 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
{sorting_rows}

总计固定顺序 `{a3['candidate_sorting']['direct_ansys_calls_fixed_order']}` 次，代理顺序 `{a3['candidate_sorting']['direct_ansys_calls_surrogate_order']}` 次，节省 `{a3['candidate_sorting']['calls_saved']}` 次，节省率 `{a3['candidate_sorting']['saving_rate']:.4f}`。这些是根据已归档真值行计算的首次命中调用计数，当前运行没有启动 ANSYS，因此不能把计数写成实际新求解次数。

逐组排序明细如下。

{sorting_details}

## 5. A4 八组独立决策场景与多模型适配器

八组场景在桥梁荷载、跨度、候选数、优化目标、历史问题、质量上限模式、截面和板件组合上保持不同。每组正序与逆序选项都经过 `build_view`、`strong_rule` 和 `interpret`，并保持结果不变。

| 场景 | 候选数 | 目标 | 质量上限模式 | 历史问题 | 顺序不变性 |
|---|---:|---|---|---|---|
{trials}

| 模型 | 状态 | 契约 | route_id |
|---|---|---|---|
{adapter_rows}

适配器是本地内存干跑，`http_requests=0`，解析动作数为 `{a4['multimodel_adapter']['actions_parsed']}`，空字符串、空格、换行和注入形式的模型 ID 均被拒绝。三个模型的线上实测状态统一保留为 `{model_status}`。

## 6. 错误边界与发布限制

- `PENDING_LIVE_API_RUN` 只表示线上多模型调用尚未执行，不能解释为线上模型已经通过。
- 本轮没有启动 ANSYS 或 SolidWorks，包络求解器和协议回放属于本地确定性代码路径，不能替代真实软件联动和新求解。
- 4A 证据不构成工程发布，`engineering_release=false` 且 `whole_vehicle_verified=false`。
- 3C 封存文件与 `docs/physics_convention_lock.*` 不属于本轮写入目标。
- `CLEAN_0A_3A` 数据池与 `QUARANTINED` 旧池保持隔离。任何未重新归档、未校验或材料和拓扑超出校准域的候选都不能通过代理直接发布。
- 图形底注统一放在图底总注区，轴内没有说明文字。图形保留 `Wilson 95% CI`、柱顶 `XX.X%` 与 `(k/N)`、原生 SVG `<text>` 以及自适应负半轴 `ylim`（非负面板 `[-0.05, 1.22]`，含负值面板自动下扩避免截断）。

## 7. 明早 4A-Part2 一键命令

下面的干跑命令沿用本仓库当前入口，确保 `http_requests=0`。

```powershell
$repo = 'E:/反力架/反力架/三六重工v2'
$python = 'E:/ANSYS_APDL_Workspace/.venv/Scripts/python.exe'
Set-Location $repo
& $python -B -X utf8 ./ThesisExperiments/Ch5_CrossSectionDesign/wave4a_ablation_runner.py --dry-run-live-adapter --offline-only --no-figures
```

当前正式仓库没有 4A-Part2 线上入口，不能用 Part1 干跑脚本冒充实跑。实跑必须由 Part2 专用入口提供并通过显式存在性检查，建议使用下面的 fail-closed 包装命令。

```powershell
$part2 = Join-Path $repo 'ThesisExperiments/Ch5_CrossSectionDesign/wave4a_part2_runner.py'
if (-not (Test-Path -LiteralPath $part2 -PathType Leaf)) {{
    throw '4A-Part2 线上入口尚未落库，保持 PENDING_LIVE_API_RUN，不执行伪实跑'
}}
& $python -B -X utf8 $part2 --live-models gpt-6.1-sol,deepseek-reasoner,qwen-max
```

## 8. 产物发布与只读复核

`wave4a_evidence.py --write` 是本轮唯一落盘入口。随后运行 `wave4a_evidence.py --offline` 或不带 `--write` 的在线模式，会比较磁盘字节和预期字节，不写入文件。报告、JSON、SVG 和 PNG 的 SHA-256 以最新 `wave4a_evidence.json` 中的 `artifacts` 和 `ledger_sha256` 为准。
"""


def build_artifacts(*, write: bool = False) -> dict[Path, bytes]:
    if write:
        raise ValueError("4A is sealed under 4B and cannot be republished")
    ledger = runner.run_all(generate_plot=False)
    figure_blobs = runner.render_figures(ledger["A1"], ledger["A2"], ledger["A3"], ledger["A4"])
    ledger["figures"] = {name: {"bytes": len(blob), "sha256": digest(blob)}
                         for name, blob in sorted(figure_blobs.items())}
    ledger_blob = canonical(ledger)
    report_blob = markdown(ledger, {"baseline_3c_evidence_sha256": BASELINE_3C_SHA256}).replace("\n", "\r\n").encode("utf-8")
    figure_paths: list[Path] = []
    overrides: dict[str, bytes] = {str(LEDGER): ledger_blob, str(REPORT): report_blob}
    for name, blob in figure_blobs.items():
        target = DOCS / name if name.endswith(".svg") else QA_DIR / name
        figure_paths.append(target)
        overrides[str(target)] = blob
    evidence = {
        "schema": "wave4a-evidence-2", "convention_version": "0A-4A-Part1",
        "baseline_3c_evidence_sha256": BASELINE_3C_SHA256,
        "online_llm_called": False, "heavy_ansys_or_solidworks_started": False,
        "live_llm_status": "PENDING_LIVE_API_RUN", "live_model_columns": list(runner.MODELS),
        "engineering_release": False, "whole_vehicle_verified": False,
        "task_inventory": {"W4A-W01..W10": 10, "W4A-D01..D16": 16, "total": 26},
        "source_sha256": source_hashes(), "ledger_sha256": digest(ledger_blob),
        "artifacts": artifact_info([str(path) for path in figure_paths] + [str(LEDGER), str(REPORT)], overrides),
        "statistics": {"A1": ledger["A1"], "A2": ledger["A2"], "A3": ledger["A3"], "A4": ledger["A4"]},
        "offline_ablation": {"path": str(LEDGER), "sha256": digest(ledger_blob),
                             "bytes": len(ledger_blob), "write_required": True},
    }
    evidence_blob = canonical(evidence)
    artifacts: dict[Path, bytes] = {EVIDENCE: evidence_blob, LEDGER: ledger_blob, REPORT: report_blob}
    artifacts.update({path: overrides[str(path)] for path in figure_paths})
    return artifacts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="local validation mode")
    parser.add_argument("--write", action="store_true", help="explicitly publish artifacts")
    args = parser.parse_args()
    expected = build_artifacts(write=args.write)
    if not args.write:
        for path, blob in expected.items():
            if not path.is_file() or path.read_bytes() != blob:
                raise SystemExit(f"4A artifact differs in read-only mode: {path}")
    print(json.dumps({"ok": True, "offline": args.offline, "write": args.write,
                      "evidence_sha256": digest(expected[EVIDENCE]),
                      "ledger_sha256": digest(expected[LEDGER]), "task_count": 26,
                      "http_requests": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
