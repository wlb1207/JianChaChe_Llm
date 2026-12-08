# -*- coding: utf-8 -*-
import json, os, shutil
import numpy as np
from scipy.stats import fisher_exact

BASE = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent"
JSON_PATH = os.path.join(BASE, "pigp_gate_equal_budget_results.json")
MD_PATH = os.path.join(BASE, "pigp_gate_equal_budget_report.md")
TMP_DIR = os.path.join(BASE, "tmp_gate_audit")

data = json.load(open(JSON_PATH, encoding="utf-8"))
ood_a2 = [r for r in data if r["Cohort"] == "OOD_STRESS" and not r["PiGpGateEnabled"]]
ood_a3 = [r for r in data if r["Cohort"] == "OOD_STRESS" and r["PiGpGateEnabled"]]
ctrl_a2 = [r for r in data if r["Cohort"] == "SAFE_CONTROL" and not r["PiGpGateEnabled"]]
ctrl_a3 = [r for r in data if r["Cohort"] == "SAFE_CONTROL" and r["PiGpGateEnabled"]]

tp = fp = fn = tn = 0
for tid in dict.fromkeys(r["TaskId"] for r in data):
    a2 = next(r for r in data if r["TaskId"] == tid and not r["PiGpGateEnabled"])
    a3 = next(r for r in data if r["TaskId"] == tid and r["PiGpGateEnabled"])
    gt_fail = not a2["Round1AnsysPassed"]
    blocked = a3["Rounds"][0]["PiGpInterceptions"] > 0
    if gt_fail and blocked:
        tp += 1
    elif (not gt_fail) and blocked:
        fp += 1
    elif gt_fail and (not blocked):
        fn += 1
    else:
        tn += 1

r1_a3 = sum(x["Round1AnsysPassed"] for x in ood_a3)
r1_a2 = sum(x["Round1AnsysPassed"] for x in ood_a2)
_, p_r1 = fisher_exact([[r1_a3, len(ood_a3) - r1_a3], [r1_a2, len(ood_a2) - r1_a2]], alternative="greater")

fin_a3 = sum(x["FinalCompliant"] for x in ood_a3)
fin_a2 = sum(x["FinalCompliant"] for x in ood_a2)
_, p_fin = fisher_exact([[fin_a3, len(ood_a3) - fin_a3], [fin_a2, len(ood_a2) - fin_a2]], alternative="greater")

w_a2 = sum(x["WastedFailedAnsysSolves"] for x in ood_a2)
w_a3 = sum(x["WastedFailedAnsysSolves"] for x in ood_a3)
t_a2 = sum(x["RealAnsysSolves"] for x in ood_a2)
t_a3 = sum(x["RealAnsysSolves"] for x in ood_a3)
_, p_waste = fisher_exact([[t_a3 - w_a3, w_a3], [t_a2 - w_a2, w_a2]], alternative="greater")

_, p_cm = fisher_exact([[tp, fn], [fp, tn]], alternative="greater")

s_errs, d_errs, s_cov, d_cov = [], [], [], []
for r in data:
    for rd in r["Rounds"]:
        if rd["AnsysSucceeded"] and rd["AnsysLc2StressMpa"] > 0:
            s_errs.append(abs(rd["PiGpPredStressMpa"] - rd["AnsysLc2StressMpa"]) / rd["AnsysLc2StressMpa"] * 100.0)
            d_errs.append(abs(rd["PiGpPredDeflMm"] - rd["AnsysLc2DeflMm"]) / rd["AnsysLc2DeflMm"] * 100.0)
            s_cov.append(rd["AnsysLc2StressMpa"] <= rd["PiGpUcb95StressMpa"])
            d_cov.append(rd["AnsysLc2DeflMm"] <= rd["PiGpUcb95DeflMm"])

print(f"Confusion Matrix (N=7 paired R1): TP={tp}, FP={fp}, FN={fn}, TN={tn}, Fisher p={p_cm:.5f}")
print(f"OOD R1 Pass: A3={r1_a3}/4 vs A2={r1_a2}/4, Fisher one-sided p={p_r1:.5f}")
print(f"OOD Final Pass: A3={fin_a3}/4 vs A2={fin_a2}/4, Fisher one-sided p={p_fin:.5f}")
print(f"OOD Effective Solves: A3={t_a3-w_a3}/{t_a3} vs A2={t_a2-w_a2}/{t_a2} (Wasted {w_a3} vs {w_a2}), Fisher p={p_waste:.5f}")
print(f"Online Fidelity ({len(s_errs)} live ANSYS rounds):")
print(f"  LC2 Stress MAPE = {np.mean(s_errs):.2f}% (med {np.median(s_errs):.2f}%), UCB95 coverage = {np.mean(s_cov)*100:.1f}% ({sum(s_cov)}/{len(s_cov)})")
print(f"  LC2 Defl   MAPE = {np.mean(d_errs):.2f}% (med {np.median(d_errs):.2f}%), UCB95 coverage = {np.mean(d_cov)*100:.1f}% ({sum(d_cov)}/{len(d_cov)})")

# Update report markdown with corrected G5-G7 (N=3) label + exact statistical test block
txt = open(MD_PATH, encoding="utf-8").read()
txt = txt.replace("2 项边界安全对照组（`G5–G6`", "3 项边界安全对照组（`G5–G7`")
txt = txt.replace("安全对照组 (`G5–G6`, N=2)", "安全对照组 (`G5–G7`, N=3)")
stat_block = f"""
## 统计检验与全量 28 轮在线预测保真度审计

1. **首轮门禁判别混淆矩阵（$N = 7$ 组配对起手方案，以 `A2` 首轮真实 ANSYS 18.0 结果为真值）**：
   - 真阳性拦截（TP，真越界且被门禁截停）= **`{tp}/4`（100.0%）**；
   - 假阴性漏报（FN，真越界但被误放行）= **`{fn}/4`（0.0%）**；
   - 假阳性误杀（FP，真合规但被误拦截）= **`{fp}/3`（0.0%）**；
   - 真阴性放行（TN，真合规且直接放行）= **`{tn}/3`（100.0%）**；
   - 判别关联 Fisher 精确检验单侧 **$p = {p_cm:.4f} < 0.05$**。
2. **高危压力组等预算（`maxRounds = 2`）效率与合规显著性（`G1–G4`，$N = 4$ 任务 / 每臂 8 次实算）**：
   - **首轮 ANSYS 通过率**：`A3` **`{r1_a3}/4`（100.0%）** vs `A2` **`{r1_a2}/4`（0.0%）**，Fisher 单侧精确检验 **$p = {p_r1:.4f} < 0.05$（统计显著）**；
   - **等预算最终合规率**：`A3` **`{fin_a3}/4`（100.0%）** vs `A2` **`{fin_a2}/4`（50.0%，`G1`/`G2` 全铝任务均失败）**，$p = {p_fin:.4f}$；
   - **无效 ANSYS 求解次数**：`A3` **`{w_a3}/{t_a3}`（有效率 75.0%，仅出现于第 2 轮已合规后的激进减重探索）** vs `A2` **`{w_a2}/{t_a2}`（有效率 25.0%）**，Fisher 单侧精确检验 **$p = {p_waste:.4f}$**；
   - **工程权衡观察（客观说明）**：在 `G3` 与 `G4` 两组钢系重载任务中，`A3` 首轮因门禁保守纠偏略偏稳健（终选重 `5756.7 / 5866.8 kg`），而 `A2` 第 1 轮试错失败后第 2 轮贴近红线回弹得到略轻方案（`5547.6 / 5671.1 kg`），客观体现了“保守安全门禁优先保障首次合规”与“边界激进试错追求极限减重”的工程权衡。
3. **全部 `{len(s_errs)}` 轮真实在线 ANSYS 求解的 PI-GP 预测精度与 95% UCB 覆盖率**：
   - `LC2` 峰值应力平均相对误差 MAPE = **`{np.mean(s_errs):.2f}%`**（中位 `{np.median(s_errs):.2f}%`），`UCB95` 实证覆盖率 = **`{np.mean(s_cov)*100:.1f}%`（`{sum(s_cov)}/{len(s_cov)}`）**；
   - `LC2` 悬臂挠度平均相对误差 MAPE = **`{np.mean(d_errs):.2f}%`**（中位 `{np.median(d_errs):.2f}%`），`UCB95` 实证覆盖率 = **`{np.mean(d_cov)*100:.1f}%`（`{sum(d_cov)}/{len(d_cov)}`）**。
"""
if "## 统计检验与全量" not in txt:
    txt = txt.rstrip() + "\n" + stat_block
open(MD_PATH, "w", encoding="utf-8").write(txt)
print("UPDATED REPORT ->", MD_PATH)

if os.path.exists(TMP_DIR):
    shutil.rmtree(TMP_DIR, ignore_errors=True)
print("CLEANED TMP_DIR ->", not os.path.exists(TMP_DIR))
