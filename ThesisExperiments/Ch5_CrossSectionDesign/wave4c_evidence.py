"""Publish only with --write. Both verification modes recompute all seven byte streams."""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def _read_only_audit(event, args):
    """Installed only in this CLI process, before importing numerical/plotting code."""
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "http.client.connect",
                 "http.client.send", "urllib.Request", "subprocess.Popen", "os.system", "os.startfile"}:
        raise PermissionError("Wave 4C disallows network and process launches: " + event)
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        if Path(args[0]).resolve() not in _writable:
            raise PermissionError("Unexpected file write: " + str(args[0]))
    if event in {"os.remove", "os.rename", "os.rmdir", "os.truncate", "os.utime", "os.link", "os.symlink"}:
        raise PermissionError("Unexpected mutation: " + event)
    if event == "os.mkdir" and not Path(args[0]).is_dir() and Path(args[0]).resolve() not in _writable:
        raise PermissionError("Unexpected new directory: " + str(args[0]))


_writable = set()
if __name__ == "__main__":
    sys.addaudithook(_read_only_audit)

import wave4c_ablation_runner as runner
from wave4c_kb_benchmark import LAB, LABELS, ROOT, SEAL, STORE_IDS, canonical, lf_bytes, require, sha256

DOCS = ROOT / "docs"
LEDGER = DOCS / "wave4_4c_upgraded_ablation.json"
REPORT = DOCS / "wave4_4c_upgraded_ablation.md"
EVIDENCE = DOCS / "wave4c_evidence.json"
QA_DIR = runner.QA_DIR
FIGURE_PATHS = [directory / (name + ext) for name in runner.FIG_NAMES
                for directory, ext in ((DOCS, ".svg"), (QA_DIR, ".png"))]
OUTPUTS = (LEDGER, REPORT, *FIGURE_PATHS, EVIDENCE)
SOURCES = ("wave4c_cases.py", "wave4c_dataset_builder.py", "wave4c_ablation_runner.py",
           "wave4c_kb_benchmark.py", "wave4c_evidence.py", "test_wave4c.py",
           "clean_pigp_v3_dataset.csv", "wave4c_clean_dataset.csv", "wave3a_cases.py",
           "clean_pigp_v3.py", "cross_layout_pigp.py", "section_materials.py",
           "wave4a_ablation_runner.py", "wave4a_benchmark_suite.py", "wave4a_stats.py",
           "fixtures/wave4a/custom-materials.json")
VARIANT_NAMES = {"full_6_stores": "完整六库", "no_kb": "无知识库",
                 **{"drop_" + s: "移除" + LABELS[s] + "库" for s in STORE_IDS}}
TARGET_NAMES = {
    "mass_kg": "质量 (kg)", "lc2_beam_uymin_mm": "LC2 梁挠度 (mm)",
    "lc2_global_uymin_mm": "LC2 全局挠度 (mm)", "lc2_peak_stress_mpa": "LC2 峰值应力 (MPa)",
    "lc5_uytip_mm": "LC5 端部位移 (mm)", "governing_down_mm": "控制下挠 (mm)",
    "combo_b_peak_mpa": "组合 B 峰值应力 (MPa)"}
GATE_NAMES = {runner.OOD: "域外拒判", "BORDERLINE_ACTIVE_VERIFY_REQUIRED": "边界复核",
              "IN_DOMAIN_HIGH_CONFIDENCE": "域内高置信"}


def _path(path: Path) -> str:
    if path.parent == QA_DIR:
        return (Path(QA_DIR.name) / path.name).as_posix()
    return path.relative_to(ROOT).as_posix()


def _sources(a2: dict) -> dict:
    names = set(a2["inventory"]["bound_inputs"]) | {SEAL}
    names.update(_path(LAB / name) for name in SOURCES)
    return {name: sha256(lf_bytes(ROOT / name)) for name in sorted(names)}


def _table(headers, rows):
    return ["| " + " | ".join(map(str, row)) + " |" for row in
            [headers, ["---"] * len(headers), *rows]] + [""]


def _fraction(r: dict) -> str:
    return f"{r['k']}/{r['N']} ({r['rate']:.1%})"


def _ci(r: dict) -> str:
    return f"{_fraction(r)} [{r['wilson95']['low']:.2%}, {r['wilson95']['high']:.2%}]"


def _p(value: float) -> str:
    return f"{value:.7g}" if value != 1 else "1.0"


def _knowledge_report(a2):
    inventory = a2["inventory"]
    lines = [
        "## A2 六库知识归因", "",
        f"公开目录共 {inventory['total_count']} 条。实际调用 `UnifiedEngineeringKnowledgeService`，"
        "关闭用户数据和桌面 SQLite。每题用同一中文问题在每个启用库取前 3 条，查询时不给金标准。"
        "24 道单库题每库 4 道，另有 6 道双库题、6 道三库题。每库承担 9 个必需证据位，共 54 个。", "",
        "每个必需库都须返回指定 SourceId 的记录且 Provenance 非空。删除必需库直接记缺失，"
        "任一隔离记录泄漏则整题失败。Recall@3 的分母始终是全部必需证据位。"
        f"共 {a2['query_count']} 次真实查询，排除 {inventory['quarantined_excluded']} 条隔离记录，"
        f"泄漏 {a2['quarantined_leak_count']} 条。案例库含 42 条归档案例和 4 条修复对照，未把 4C 新样本加入检索库。", "",
    ]
    lines += _table(["知识库", "库存", "专属题", "必需题", "完整库 Recall@3"],
                    [[LABELS[s], inventory["store_counts"][s], a2["balance"]["single_by_store"][s],
                      a2["balance"]["required_task_count"][s],
                      _fraction(a2["variants"]["full_6_stores"]["recall_at_3_by_store"][s])] for s in STORE_IDS])
    results, recalls = [], []
    for name in a2["variant_order"]:
        item = a2["variants"][name]
        tests = item["comparison_to_full"]
        results.append([VARIANT_NAMES[name], _ci(item["full_evidence_pass"]), _fraction(item["required_clause_recall_at_3"]),
                        f"{tests['first_only']} / {tests['second_only']}" if tests else "参照",
                        _p(tests["mcnemar_p_two_sided"]) if tests else "—",
                        _p(tests["fisher_p_two_sided"]) if tests else "—"])
        recalls.append([VARIANT_NAMES[name], *[_fraction(item["recall_at_3_by_store"][s]) for s in STORE_IDS]])
    lines += _table(["检索条件", "全证据通过率 [Wilson 95% CI]", "必需条文 Recall@3",
                     "仅完整通过 / 仅变体通过", "McNemar p", "Fisher p"], results)
    lines += ["各库必需证据位的 Recall@3 包括综合题。下表每列的分母均为 9。", ""]
    lines += _table(["检索条件", *LABELS.values()], recalls)
    lines += [f"![六库消融与专属任务归因]({runner.FIG_NAMES[0]}.svg)", "",
              "每次移除一个库，失去该库的 4 道专属题和 5 道综合题。图中专属题矩阵每格的分母是 4，"
              "对角线为 0%，其余为 100%。这是固定证据来源和按库截取的直接结果。"
              "该基准测量指定依据能否被检回，无法据此推断开放问答正确率，亦无法据此给六库重要性排序。", "",
              "当前工作树优先。若链接工作树的换行转换使原服务无法读取封板字节，"
              "仅在逐文件排除 CRLF/LF 以外的差异后，允许原服务读取本机主仓库的相同内容。"
              f"全部 {len(inventory['bound_inputs'])} 个输入的服务侧原始字节及 6 个完整库存摘要均须匹配 "
              f"`{SEAL}`。检索服务和封板文件保持只读。", ""]
    return lines


def _metrics_table(old, new):
    rows = []
    for t, title in TARGET_NAMES.items():
        a, b = old[t], new[t]
        rows.append([title, *[f"{a[k]:.3f} → {b[k]:.3f}" for k in ("rmse", "mape_pct", "picp95_pct")]])
    return _table(["响应及 RMSE 单位", "RMSE", "MAPE (%)", "PICP95 (%)"], rows)


def _cv_report(a3, old, new):
    lines = [
        "## A3 同模型扩容对照", "",
        f"基线取 `{old['dataset']}`，扩容池取 `{new['dataset']}`。前 42 行逐字段相同，仅追加批次列。"
        "增量 14 行均已归档，56 个结构指纹互异。两池保持 CSV 行序，使用原版 `CleanPiGpModel.fit` 默认参数。"
        "沿用 `stratified_folds` 按指纹分组、依 CSV 首次出现顺序轮转分配五折，不保证各折材料比例相同。"
        "每行恰好留出一次，分层误差汇总同一批折外预测。", "",
        "增量只取 4C-1 通过归档审计的 14/16 条记录。受 4200 mm 锁定轨距约束，"
        "两条保留原申请编号的算例 `w4c_al_5x5_80x100x6` 和 `w4c_q460_5x6_80x100x6` "
        "实际为 4×5 和 4×6。建模使用 CSV 中的实算参数。", "",
        "两池统一使用 `csv.DictReader` 的字符串值，与 4A 一致。4C-1 建表器在写出前混用历史字符串和新增原生数值。"
        "原模型以布尔值解释半节字段，字符串 `\"0\"` 与数值 `0` 的布尔值不同。"
        f"按 `{a3['builder_diagnostic']['report']}`，建表阶段质量 MAPE 为 "
        f"{a3['builder_diagnostic']['mixed_input_mass_mape_pct']:.3f}%，重新读表后为 "
        f"{new['cv']['mass_kg']['mape_pct']:.3f}%。本报告不改变字段编码、模型算法或超参数。", "",
        "### 总体五折交叉验证", "",
        "箭头均由 42 行指向 56 行。位移取绝对值。PICP95 采用双侧预测区间，安全上界使用单侧 UCB95。", ""]
    lines += _metrics_table(old["cv"], new["cv"])
    common = a3["historical_42_same_fold_mape_after_expansion_pct"]
    lines += [
        "六项力学响应的 MAPE 下降，但质量 MAPE 上升，多项 PICP95 下降。"
        "为区分样本构成和训练变化，另只看原 42 个算例，保持各自的留出折不变。"
        f"增加训练样本后，这 42 个算例的质量、全局挠度、组合 B 应力 MAPE 分别为 "
        + "、".join(f"{common[t]:.3f}%" for t in runner.FOCUS) + "。", "",
        "### 材料和拓扑分层", ""]
    rows = []
    for field, groups in runner.STRATA.items():
        for name in groups:
            a, b = [pool["strata"][field][name] for pool in (old, new)]
            rows.append([name, f"{a['n']} → {b['n']}", *[
                f"{a['mape_pct'][t]:.3f} → {b['mape_pct'][t]:.3f}" for t in runner.FOCUS]])
    lines += _table(["分层", "样本量", "质量 MAPE (%)", "LC2 全局挠度 MAPE (%)", "组合 B 应力 MAPE (%)"], rows)
    reduction = a3["relative_mape_reduction_pct"]
    lines += [
        "加入 4 条铝材实算后，6061-T6 的质量、全局挠度、组合 B 应力 MAPE 相对下降 "
        + "、".join(f"{reduction['6061-T6'][t]:.2f}%" for t in runner.FOCUS)
        + "。超过 36% 的是挠度。K_BRACE 的三项相对降幅依次为 "
        + "、".join(f"{reduction['K_BRACE'][t]:.2f}%" for t in runner.FOCUS)
        + "。Q460C 三项均退化，FRXFR 的挠度与应力也退化。稀疏分层的基线只有 1–3 条，点估计易受个别样本影响。", "",
        f"![稀疏分层、门控和五折搜索]({runner.FIG_NAMES[1]}.svg)", ""]
    return lines



def _safety_report(old, new):
    lines = [
        "### 临界边界与假安全", "",
        "每行分别检查 LC2 全局挠度 48.0 mm、LC5 端部位移 18.2 mm、LC2 峰值应力和组合 B 应力各 239.9 MPa。"
        "当真值超过限值时，均值不超过限值即为原始均值假安全。三态策略还须允许代理决策且单侧 UCB95 不超过限值，才记为放行。"
        "下表区分全部约束和仅真实超限两种分母。", ""]
    rows = []
    for pool in (old, new):
        for key, label in (("all_constraints", "全部约束"), ("actual_exceedances", "真实超限")):
            item = pool["false_safe"][key]
            tests = item["tests"]
            rows.append([pool["n"], label, _ci(item["three_state_ucb95"]), _ci(item["raw_mean_proxy"]),
                         _p(tests["fisher_p_two_sided"]), _p(tests["mcnemar_p_two_sided"])])
    lines += _table(["样本", "范围", "三态 + UCB95 [Wilson 95% CI]", "均值 [Wilson 95% CI]",
                     "Fisher p", "McNemar p"], rows)
    lines += ["扩容池全部超限观测按折列示。表中真值、均值和上界使用同一行标明的单位。", ""]
    fs = new["false_safe"]
    lines += _table(["折", "算例短名", "约束", "限值", "真值", "均值", "UCB95", "三态状态", "均值假安全"],
                    [[r["fold"], "`"+r["case_id"].split("/")[-1]+"`", TARGET_NAMES[r["target"]],
                      r["limit"], f"{r['actual']:.4f}", f"{r['mean']:.4f}", f"{r['ucb95']:.4f}",
                      GATE_NAMES[r["gate_status"]], "是" if r["raw_mean_false_safe"] else "否"]
                     for r in fs["exceedance_records"]])
    sensitivity = fs["fisher_sensitivity"]
    lines += [
        "`w4c_crit_2x5_60x60x5` 的两项应力真值均为 253.18 MPa，超过 239.9 MPa。"
        "均值 233.11 和 233.40 MPa 会误放行，三态门控拒判，且两项上界均已超限。"
        f"本池仅使用 UCB95 也有 {_fraction(fs['all_constraints']['ucb95_only'])} 假安全，"
        "这两项观测不能单独识别三态分类在上界基础上的增量效果。", "",
        f"**统计功效有限。** 6 个超限约束来自 {fs['distinct_exceeded_cases']} 个算例，"
        "两次均值误判来自同一辆车。三态加上界在本次回放中拦下了全部两次误判，体现方向性防护。"
        "全量 Fisher 双侧 p≈0.499，配对 McNemar p=0.5，均未达 0.05。"
        f"固定每组 N={sensitivity['N_per_arm']} 且门控为 0 次时，原始均值至少要有 "
        f"{sensitivity['first_k_below_005']} 次假安全才能使 Fisher p<0.05"
        f"（5 次 p={sensitivity['previous_p']:.6f}，6 次 p={sensitivity['threshold_p']:.6f}）。"
        "这是给定边际下的临界计数。车内约束相关，区间与检验仅作约束级描述，不能视为独立整车安全性证明。", "",
        "按整车统计，56 个折外预测中" + "、".join(
            f"{new['gate_counts'].get(key, 0)} 个{label}" for key, label in GATE_NAMES.items())
        + "。拒判与边界复核均须实算，高置信也须再看约束上界。", ""]
    return lines


def _extrapolation_report(a3, old, new):
    lines = ["### 整组留出外推", "",
             "每次排除指定构型、全部铝材或全部 K_BRACE 后重新拟合。下面给出 7 项响应及原模型上界假安全次数。", ""]
    for code, key in runner.SLICES.items():
        a, b = (pool["zero_shot"][key] for pool in (old, new))
        lines += [f"#### {code}　`{a['holdout_definition']}`", "",
                  f"留出 {a['holdout_count']} → {b['holdout_count']} 行，训练 "
                  f"{old['n']-a['holdout_count']} → {new['n']-b['holdout_count']} 行。"
                  "仅上界假安全 " + " → ".join(
                      f"{s['validation']['false_safe']['count']}/{s['validation']['false_safe']['checked']}"
                      for s in (a, b)) + "。", ""]
        lines += _metrics_table(a["validation"], b["validation"])
    zero = new["zero_shot"]["leave_one_material"]["validation"]
    lines += [
        f"LOMO 同时留出 5 条 6061-T6，训练集不含铝材。质量 MAPE 仍有 {zero['mass_kg']['mape_pct']:.2f}%，"
        f"全局挠度为 {zero['lc2_global_uymin_mm']['mape_pct']:.2f}%。"
        "`clean_pigp_v3._base_prior` 用 2700/7850 缩放整车基准质量，并按弹性模量比 69000/206000 修正挠度。"
        "`wave3a_cases.material_profile` 中铝车仍保留 Q355B 门架与钢走道板。"
        "全车均匀缩放难以表达分区自重和组合刚度，缺少铝材训练点时残差校正也缺少同族参照。"
        "该机理与误差相符，尚未用独立试验分离各项贡献。", "",
        "常规五折中，新增铝材使相同材料族能参与校准。整族留出仍有明显偏差，未校准材料应交由 ANSYS 实算。"
        "6061-T6 属于原模型预定义材料族，整族留出本身不会自动将其改为未知材料。"
        "K_BRACE 的 LOTO 挠度与应力误差也未随常规五折结果同步改善。", "",
        "### 六项域外探针", ""]
    ood = a3["ood"]
    lines += _table(["探针", "原模型状态", "要求直接实算", "无门控拦截"],
                    [["`"+r["probe_id"]+"`", GATE_NAMES[r["gate_status"]],
                      "是" if r["requires_direct_ansys"] else "否",
                      "是" if r["raw_mean_proxy_intercepted"] else "否"] for r in ood["probes"]])
    lines += [
        f"56 行拟合后，三态拒判 {_ci(ood['three_state_gate'])}，无门控 {_ci(ood['raw_mean_proxy'])}。"
        f"双侧 Fisher p={ood['tests']['fisher_p_two_sided']:.6f}，"
        f"配对 McNemar p={ood['tests']['mcnemar_p_two_sided']:.6f}。"
        "探针为合成输入。无门控策略按定义不主动拦截，不能据此认定原模型能对自定义材料输出有效均值。"
        "直接实算是路由要求，本轮未执行求解。", ""]
    return lines


def _search_report(old, new):
    lines = ["### 五折留出搜索", "",
             "每折只拟合训练行。候选只向预测器提供设计输入，排除实算响应和审计字段。"
             "先排四项 UCB95 均可行者，再按预测质量升序、最大正超限比升序、算例 ID 升序排列。"
             "冻结排序后才读取真值，求首次遇到折内真实最轻可行解的位置。"
             "各折最优解唯一，随机顺序期望为 (M+1)/2。固定顺序按完整 case_id 字母序。"
             "排序只决定实算先后，保留所有候选。命中次数不代表证明最优所需次数。", ""]
    rows, summary, hits = [], [], []
    for pool in (old, new):
        s = pool["search"]
        for f in s["folds"]:
            rows.append([pool["n"], f["fold"], f["train_n"], f["candidate_n"], f["true_feasible_n"],
                         f["proxy_ucb_feasible_n"], "`"+f["lightest_feasible_case_id"].split("/")[-1]+"`",
                         f"{f['lightest_mass_kg']:.2f}", f["proxy_calls"], f["random_expected_calls"],
                         f["alphabetical_calls"]])
        summary.append([pool["n"], s["proxy_calls"], s["random_expected_calls"], s["alphabetical_calls"],
                        f"{s['saving_vs_random']:.2%}", f"{s['saving_vs_alphabetical']:.2%}"])
        for policy, label in (("proxy", "代理"), ("alphabetical", "字母序")):
            hits.append([pool["n"], label, _ci(s[policy+"_top1"]), _ci(s[policy+"_top3"])])
        hits.append([pool["n"], "解析随机期望", f"{s['random_top1_expected_rate']:.2%}",
                     f"{s['random_top3_expected_rate']:.2%}"])
    lines += _table(["池", "折", "训练", "候选 M", "真可行", "上界可行", "真最轻可行解短名", "质量 kg",
                     "代理", "随机期望", "字母序"], rows)
    lines += _table(["池", "代理总次数", "随机期望", "字母序", "较随机节省", "较字母序节省"], summary)
    lines += _table(["池", "策略", "Top-1", "Top-3"], hits)
    lines += [
        "节省率以总次数计算，随机期望和节省率均不套用二项 Wilson 区间。"
        "56 行第 3 折的 `w4c_al_3x4_80x85x5` 虽是真值最轻可行解，预测上界却超限，排到第 10 位。"
        "五折中四折首位命中，剩余一折对总节省率影响很大。", "",
        "排序敏感性检查保留相同五折，仅将预测不可行组改为先比较超限比再比较质量。"
        + "，".join(f"{p['n']} 行需要 {p['search']['violation_first_calls']} 次，较随机节省 "
                   f"{p['search']['violation_first_saving_vs_random']:.2%}" for p in (old, new))
        + "。所有次数均为已归档算例的离线回放。", ""]
    return lines


def markdown(ledger: dict) -> str:
    a2, a3 = ledger["a2"], ledger["a3"]
    old, new = (a3[p] for p in runner.POOLS)
    lines = ["# Wave 4C-2　六库证据归因与 Clean PI-GP 扩容消融", "",
             "完整六库满足 36 道题的全部证据要求。移除任一库后均通过 27 题。"
             "扩容后铝材与 K_BRACE 的三项折外误差下降，总体质量误差上升。"
             "两次原始均值假安全均被拦下，证据仍不足以证明统计显著的风险下降。", "",
             "下文均使用双侧精确检验。McNemar 使用同一题、同一约束或同一探针的配对差异。"
             "Fisher 用两策略各自的事件数和非事件数组成 2×2 表，作为未配对参照。"
             "比例后的方括号为 Wilson 95% 置信区间。p 值未经多重比较校正。", ""]
    lines += _knowledge_report(a2)
    lines += _cv_report(a3, old, new)
    lines += _safety_report(old, new)
    lines += _extrapolation_report(a3, old, new)
    lines += _search_report(old, new)
    lines += ["## 复核边界", "",
              f"`{_path(LEDGER)}` 保存题目、金标准、每次查询的来源、折外预测与排序。"
              f"`{_path(EVIDENCE)}` 绑定源文件和产物摘要。仓库输入哈希仅规范化 CRLF 为 LF，"
              "发布文件直接逐字节核对。QA 位图路径以 E 盘 ANSYS 运行目录为基准。", "",
              "本次未启动 ANSYS 或 SolidWorks，HTTP 请求为 0，未调用在线模型。结果只用于研究对照，"
              "不构成 CAD 验证、工程放行或整车认证。", ""]
    return "\n".join(lines)



def validate_figure(svg: bytes, png: bytes) -> dict:
    from PIL import Image
    root = ET.fromstring(svg)
    texts = root.findall(".//{*}text")
    require(len(texts) > 40 and not root.findall(".//{*}image"), "SVG lacks editable vector content")
    require(b"<dc:date>" not in svg and "置信区间" in svg.decode("utf-8"), "Invalid SVG metadata")
    with Image.open(io.BytesIO(png)) as img:
        dpi = img.info.get("dpi", (0, 0))
        require(img.format == "PNG" and all(abs(v-runner.DPI) < .05 for v in dpi), "Invalid PNG resolution")
        require(img.size == tuple(round(x*runner.DPI) for x in runner.SIZE), "Wrong QA dimensions")
        width, height = img.size
        img.verify()
    return dict(svg_text_count=len(texts), svg_image_count=0, width_px=width, height_px=height, dpi=runner.DPI)


def _validate_results(a2, a3):
    # The narrative concerns a specific audited cohort. Refuse to publish stale
    # conclusions if a future inventory, training set or retrieval policy changes.
    for name, variant in a2["variants"].items():
        expected = 36 if name == "full_6_stores" else 0 if name == "no_kb" else 27
        require(variant["full_evidence_pass"]["k"] == expected, "A2 result drift: " + name)
        if name.startswith("drop_"):
            require(variant["comparison_to_full"]["mcnemar_p_two_sided"] < .01, "Drop test drift")
            require(all(v == float(name != "drop_"+s) for s, v in a2["attribution_matrix"][name].items()),
                    "A2 attribution drift")
    for pool, n, exceedances, raw in (("baseline_42", 42, 1, 0), ("wave4c_56", 56, 6, 2)):
        data = a3[pool]
        fs = data["false_safe"]
        for field, count in (("all_constraints", 4*n), ("actual_exceedances", exceedances)):
            item = fs[field]
            require(item["three_state_ucb95"]["k"] == 0 and item["raw_mean_proxy"]["k"] == raw
                    and item["three_state_ucb95"]["N"] == item["raw_mean_proxy"]["N"] == count,
                    "False-safe evidence changed")
        require(data["search"]["proxy_top1"]["k"] == 4, "Search result changed")
    require(a3["ood"]["three_state_gate"]["k"] == 6 and a3["ood"]["raw_mean_proxy"]["k"] == 0,
            "OOD probe result changed")


def build_artifacts() -> dict[Path, bytes]:
    """Always compute fresh evidence. No cached predictions or on-disk plot staging."""
    a2 = runner.run_a2()
    a3 = runner.run_a3()
    _validate_results(a2, a3)
    safety = dict(http_requests=0, online_llm_called=False, heavy_ansys_or_solidworks_started=False,
                  engineering_release=False, whole_vehicle_verified=False)
    ledger = dict(schema="wave4c-upgraded-ablation-1", a2=a2, a3=a3, **safety)
    figures, qa = runner.render_figures(a2, a3)
    for name in runner.FIG_NAMES:
        qa[name].update(validate_figure(figures[name+".svg"], figures[name+".png"]))
    outputs = {LEDGER: canonical(ledger), REPORT: markdown(ledger).encode("utf-8")}
    outputs.update({p: figures[p.name] for p in FIGURE_PATHS})
    evidence = dict(schema="wave4c-evidence-1", **safety,
                    source_sha256=_sources(a2), source_bytes="CRLF to LF only",
                    artifacts={_path(p): dict(bytes=len(blob), sha256=sha256(blob),
                                              base="ansys_runs" if p.parent == QA_DIR else "repository")
                               for p, blob in outputs.items()},
                    figures=qa, task_sha256=sha256(canonical(a2["tasks"])),
                    store_counts=a2["inventory"]["store_counts"], store_sha256=a2["inventory"]["store_sha256"],
                    query_count=a2["query_count"], quarantined_leak_count=a2["quarantined_leak_count"],
                    full_evidence_pass={k: v["full_evidence_pass"] for k, v in a2["variants"].items()},
                    ood=a3["ood"]["tests"], historical_prefix_equal=a3["historical_prefix_equal"],
                    pools={k: dict(n=a3[k]["n"], search_saving_vs_random=a3[k]["search"]["saving_vs_random"],
                                   false_safe=a3[k]["false_safe"]["all_constraints"]) for k in runner.POOLS})
    outputs[EVIDENCE] = canonical(evidence)
    for path in (LEDGER, REPORT, EVIDENCE):
        require(not any(value.lower().encode() in outputs[path].lower() for value in
                        (str(ROOT), ROOT.as_posix(), str(ROOT).replace("\\", "\\\\"))),
                "Nonportable path in " + path.name)
    return outputs


def compare_bytes(outputs: dict[Path, bytes]) -> None:
    require(set(outputs) == set(OUTPUTS), "Incomplete artifact set")
    stale = [_path(p) for p in OUTPUTS if not p.is_file() or p.read_bytes() != outputs[p]]
    require(not stale, "Missing or changed artifacts: " + ", ".join(stale))


def _publish(outputs: dict[Path, bytes]) -> None:
    """Allow only the seven named destinations. Publish the receipt last."""
    require(set(outputs) == set(OUTPUTS), "Unexpected publication target")
    for path in OUTPUTS:
        require(path.resolve() == path and (not path.exists() or
                (path.is_file() and path.stat().st_nlink == 1)), "Publication path redirected: " + path.name)
    _writable.update((*OUTPUTS, QA_DIR))
    try:
        QA_DIR.mkdir(exist_ok=True)
        for path in OUTPUTS:
            if not path.is_file() or path.read_bytes() != outputs[path]:
                path.write_bytes(outputs[path])
    finally:
        _writable.clear()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="publish the seven verified files")
    mode.add_argument("--offline", action="store_true", help="replay and compare without writing")
    args = parser.parse_args(argv)
    try:
        before = {p: p.stat().st_mtime_ns if p.is_file() else None for p in OUTPUTS}
        outputs = build_artifacts()
        if args.write:
            _publish(outputs)
        compare_bytes(outputs)
        changes = sum(p.stat().st_mtime_ns != before[p] for p in OUTPUTS)
        require(args.write or changes == 0, "Read-only mode changed mtime")
        proof = json.loads(outputs[EVIDENCE])
        print(json.dumps(dict(ok=True, mode="write" if args.write else "offline" if args.offline else "read_only",
                              files_compared=len(outputs), mtime_changes=changes, http_requests=proof["http_requests"],
                              queries=proof["query_count"], quarantined_leaks=proof["quarantined_leak_count"],
                              passed={k: r["k"] for k, r in proof["full_evidence_pass"].items()},
                              figures=proof["figures"], evidence_sha256=sha256(outputs[EVIDENCE])),
                         ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Wave 4C-2: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
