"""Chinese-language research report. Machine field names stay in the JSON artifact."""
from __future__ import annotations

from . import ARMS
from .statistics import METRICS

NAMES = dict(zip(ARMS, ("强规则", "非支配排序遗传算法", "单次提议", "无记忆反馈",
                        "乱序记忆反馈", "因果记忆反馈"), strict=True))
TYPES = {"standard_box": "标准箱梁", "streamlined_wind_nose": "流线型风嘴梁",
         "deep_fishbelly": "深鱼腹梁", "obstacle_duct": "带管道障碍梁"}
GATES = {
    "stress": "应力", "strength": "强度利用率", "arm": "悬臂挠度", "bay": "跨间挠度",
    "buckling": "屈曲", "rail": "轨道反力", "seat": "支座反力", "wheel": "轮压",
    "overturn": "抗倾覆", "overload": "超载抗倾覆", "park": "停放抗倾覆",
    "FRF_Z": "行走向宽频响应", "FRF_Y": "竖向宽频响应", "walking_floor": "行走一阶频率",
    "interface_lock": "接口锁定", "stability": "稳定性", "portal": "门架", "deck_plate": "铺板",
    "loaded_clearance": "受载净空", "clash_guard": "碰撞", "dfm": "可制造性",
    "full_kg": "全工况屈曲校核", "resolved_band": "频带覆盖",
}
LABELS = dict(zip(METRICS, ("修复成功率", "首次可行计分", "违约量降幅", "选中质量（千克）",
                           "可行质量（千克）"), strict=True))
TITLES = {"H1": "闭环反馈", "H2": "记忆与筛查", "H3": "真实因果配对"}


def fmt(x):
    if x is None:
        return "—"
    if isinstance(x, (list, tuple)):
        return "［" + "，".join(map(fmt, x)) + "］"
    if isinstance(x, float):
        return f"{x:.5f}"
    return str(x)


def line(*cells):
    return "| " + " | ".join(map(fmt, cells)) + " |"


def percent(x):
    return "—" if x is None else f"{x:.1%}"


def markdown(r):
    b, prior, screens = r["budget"], r["prior"], r["prior_screening"]
    mode = "离线模拟" if r["mode"] == "mock" else "在线提议"
    status = "已完成" if r["status"] == "complete" else "已达调用上限，待续跑"
    out = [
        "# 跨断面检查车修复试验（第四版第三次修订）", "",
        f"**{mode}，{status}。** 工程放行标记为 `engineering_release: false`。",
        "",
        f"共完成 {len(r['trials'])}/60 项试验。累计模型请求 {b['calls_used']}/{b['max_api_calls']} 次，"
        f"本次新增 {b['calls_this_run']} 次，网络请求 {b['http_attempts']} 次。"
        f"已完成试验中，模型直接提出并实际校核的方案占 {r['direct_proposals']}/{r['model_proposals']}，"
        f"直接提议率为 {percent(r['direct_proposal_rate'])}。",
        "",
        "离线提议仅用于检验流程，不能推断在线模型效果。" if r["mode"] == "mock" else
        "在线请求失败或动作无效均占用一次机会。",
        "物理证据来自进程内计算。未进行原生软件复核，结果仅供研究。",
        "", "## 断面筛选与独立开发集", "",
        f"从 {len(r['screening'])} 个候选断面中选出十座初始失败且可修复的桥。"
        f"候选筛选共校核 {r['screening_measurements']} 个设计，"
        f"另用 {len(r['development'])} 座开发桥的 {r['support_measurements']} 个设计建立先验。"
        "各设计均检查两向宽频响应、全部二百一十六个有符号屈曲工况及含空载的二百一十七个净空状态。"
        "可行数仅指统一的十二种修复动作。选择条件限定了推断范围，成功率不能外推到随机桥群。",
        "",
        "| 桥号 | 跨度（米） | 梁型 | 轨数 | 初始失效 | 可行设计数 | 适用正向卡 | 展示正向建议 |",
        "|---|---:|---|---:|---|---:|---:|---:|",
    ]
    for record in r["cohort"]:
        q = record["qualification"]
        out.append(line(q["bridge_id"], f"{q['span_mm']/1000:.1f}", TYPES[q["stratum"]], q["rails"],
                        "、".join(GATES[k] for k in q["initial_failures"]), q["feasible_pool_count"],
                        q["eligible_positive_cards"], q["displayed_positive_cards"]))
    out += [
        "", f"开发集形成 {prior['positive_count']} 张正向卡、{prior['boundary_count']} 条失败边界。"
        f"物理信息高斯过程使用 {prior['bank_size']} 条开发集模态观测。"
        f"共有 {r['applicable_causal_card_hits']}/10 座测试桥收到适用正向卡，"
        f"命中率为 {percent(r['applicable_causal_card_hit_rate'])}，"
        f"威尔逊百分之九十五区间为 {fmt(r['applicable_causal_card_wilson_95'])}。"
        "测试桥的观测不进入训练，域外弃判不提供安全概率。每个选中动作仍须通过完整物理校核。",
        "",
        "| 开发桥序号 | 跨度（米） | 梁型 | 轨数 | 正向卡 | 失败边界 | 训练观测 |",
        "|---|---:|---|---:|---:|---:|---:|",
    ]
    for record in r["development"]:
        bid, env = record["bridge_id"], record["envelope"]
        source = [e["source_passed"] for e in prior["evidence"].values() if e["source_id"] == bid]
        admitted = sum(t["bridge_id"] == bid for t in prior["observation_index"])
        out.append(line(bid.removeprefix("DEV"), f"{env['span_m']:.1f}", TYPES[record["mesh"]["stratum"]],
                        env["rails"], sum(source), len(source) - sum(source), admitted))
    out += [
        "",
        f"先验筛查覆盖 {screens['total']} 个不同的修复方案，"
        f"其中 {screens['abstentions']} 个因域外或不确定性过高而弃判。"
        "下表的弃判数只统计实际提交的修复，排除共同基线。"
        + ("本次全部弃判，筛查未提供可区分方案的建议。" if screens["total"] == screens["abstentions"] else ""),
        "",
        f"已核对 {r['memory_parity_pairs']} 座桥的 {r['memory_parity_turns']} 对反馈提示。"
        "乱序组保留条件和卡数，在不同失效模式之间置换措施及其效应。"
        "两组逐轮的记忆词元数、完整提示本地词元数相等。本地分词不代表在线计费量。",
        "", "## 预算与修复结果", "",
        "各组每桥上限为四次，首次共用失败基线。单次提议组只提交一次修复，其余各组有三次机会。"
        "无效、重复或中断的提议占用一次机会，不补选方案，不计为物理评估，不能获得质量或可行性成绩。"
        f"已完成试验实际计入 {r['completed_evaluations']} 次评估，涉及 {r['distinct_test_measurements']} 个不同的物理设计。",
        "",
        "| 组别 | 请求数 | 通过桥数 | 成功率 | 威尔逊百分之九十五区间 | 平均首次可行计分 | 平均可行质量（千克） | 直接提议率 | 无效数 | 弃判数／筛查数 |",
        "|---|---:|---:|---:|---|---:|---:|---:|---:|---:|",
    ]
    for arm in ARMS:
        s = r["summary"][arm]
        out.append(line(NAMES[arm], b["calls_by_arm"][arm], f"{s['feasible']}/{s['n']}", percent(s["pass_rate"]),
                        s["wilson_95"], s["mean_capped_evals_to_feasible"], s["mean_feasible_mass_kg"],
                        percent(s["direct_proposal_rate"]), s["invalid_actions"],
                        f"{s['abstentions']}/{s['screened']}" if s["screened"] else None))
    out += [
        "", "成功取首次可行的序号，计入初始校核及此前消耗的机会，失败统一记五分。分数越低，修复越快。"
        "可行质量取每桥通过校核的最轻方案。直接提议率以实际校核的修复提议数除以提议总数。"
        "两种算法的提议来自本地计算。破折号表示没有可用观测。未完成的试验只计入已发生的请求。",
        "", "### 逐桥结果", "",
        "各格依次给出首次可行序号和最终最轻可行质量（千克）。两者可能来自不同轮次。",
        "", line("桥号", *(NAMES[a] for a in ARMS)), "|---|" + "---:|" * len(ARMS),
    ]
    cells = {(t["case_id"], t["arm"]): t for t in r["trials"]}
    for record in r["cohort"]:
        bid = record["bridge_id"]
        entries = []
        for arm in ARMS:
            trial = cells.get((bid, arm))
            if not trial or not trial["feasible"]:
                entries.append("未完成" if not trial else "未修复")
            else:
                entries.append(f"{trial['first_feasible']} ／ {trial['feasible_mass_kg']:.1f}")
        out.append(line(bid, *entries))
    out += [
        "", "## 三项预注册主检验", "",
        "差值均为因果记忆反馈组减去对照组。第一项用修复成功率的双侧精确麦克内马尔检验。"
        "后两项用首次可行计分的双侧精确威尔科克森符号秩检验。仅这三项采用霍尔姆－邦费罗尼校正。"
        f"家族错误率为百分之五，首个阈值为 {r['holm_first_threshold']:.6f}。"
        f"十对差异均有效时，双侧最小精确概率为 {r['min_exact_two_sided_p']:.8f}。"
        "零差或相同结局会降低有效样本数。未检出差异不等于证明等效。",
        "",
        "第一项同时改变反馈次数、记忆及筛查条件，第二项同时引入记忆和筛查。"
        "第三项保持筛查和词元预算一致，考察措施与失效条件的配对价值。",
        "",
    ]
    if not r["contrasts"]:
        return "\n".join([*out, "六十项试验尚未齐全，暂不进行统计推断。"])
    out += ["| 假设 | 对照组 | 主终点 | 有效对数 | 最小可达概率 | 平均差 | 配对自助法百分之九十五区间 | 原始概率 | 校正概率 | 达到阈值 |",
            "|---|---|---|---:|---:|---:|---|---:|---:|---|"]
    for item in r["contrasts"]:
        p = item["primary"]
        if p:
            h = p["hypothesis"]
            metric = item["metrics"][p["endpoint"]]
            out.append(line(f"{h} {TITLES[h]}", NAMES[item["arm_b"]], LABELS[p["endpoint"]],
                            p["effective_pairs"], p["min_exact_two_sided_p"], metric["delta"],
                            metric["bootstrap_95"], p["p_value"], p["holm_p"], "是" if p["reject"] else "否"))
    out += [
        "", "## 配对结果与探索性比较", "",
        "强规则与非支配排序遗传算法仅作探索性对照。下表列出全部双侧精确检验的原始概率。"
        "自助法以桥为单位，配对重采样 20,000 次，固定种子 20261231，用第 2.5 和第 97.5 百分位数构造区间。"
        "符号秩检验剔除零差，并列值取平均秩。选中质量包含双方有直接提议但未通过的方案。"
        "可行质量只比较双方均通过的桥，不足十对时存在选择效应。"
        "违约量降幅取基线减所选方案，全部提议无效时降幅记零，两项质量均缺失。",
        "",
        "| 对照组 | 指标 | 配对数 | 非零差数 | 平均差 | 自助法区间 | 符号翻转 | 符号秩 | 麦克内马尔 |",
        "|---|---|---:|---:|---:|---|---:|---:|---:|",
    ]
    for item in r["contrasts"]:
        for key in METRICS:
            m = item["metrics"][key]
            out.append(line(NAMES[item["arm_b"]], LABELS[key], m["n_pairs"], m["n_nonzero"], m["delta"],
                            m["bootstrap_95"], m["sign_flip"], m["wilcoxon"],
                            item["mcnemar"]["p_value"] if key == "feasible" else None))
    return "\n".join(out)
