"""Evidence-linked Chinese manuscript tables. Keep authored findings next to measured values."""
from __future__ import annotations

from typing import Any

from .section_geometry_parser import TIER_1, TIER_2, TIER_3

Json = dict[str, Any]
DOMAIN = {TIER_1: "母型候选", TIER_2: "非标 STEP", TIER_3: "跨构型拒识", None: "待补边界"}


def _spec(values: list[int] | tuple[int, ...]) -> str:
    return "×".join(map(str, values))


def _gap(g: Json) -> str:
    if "gap" not in g:
        return "估算频带与人行激励带相交"
    sign = ">" if g["direction"] == "max" else "<"
    unit = "" if g["unit"] == "1" else " "+g["unit"]
    name = {"kq": "估算 Kq", "wheel": "单轮压力", "mass": "估算自重",
            "factored_moment": "分工况恢复力矩余量"}.get(g["key"], g["label"])
    return f"{name} {g['value']:.3f} {sign} {g['limit']:g}{unit}，差 {g['gap']:.3f}{unit}"


def _conflict_table(code: str, result: Json) -> list[str]:
    screen = result["screen"]
    ref = screen["reference"]
    cores = ["＋".join(c["labels"]) for c in result["conflicting_constraints"]]
    floors = screen["mass_floors_at_original_layout"]
    out = [f"### {code}　{result['title']}", "", f"> {result['task']}", "",
           f"原锁定条件下检查 {screen['original_count']} 个候选，未发现全部通过项。允许提出变更后共检查 "
           f"{screen['evaluated']} 个候选，其中 {screen['eligible_offer_count']} 个通过预筛。"
           f"用于解释冲突的原方案为 {ref['material']}、{_spec(ref['chord_mm'])} mm。", "",
           *["- "+_gap(g)+"。" for g in result["quantified_gaps"]], "",
           f"在原轨距和轮数下，仅按跨中与悬臂挠度筛选，目录内钢桁架 Q355B 的最低估算质量为 "
           f"{floors['Q355B']['min_mass_kg']:.1f} kg，其中 v4 悬挂结构先验为 "
           f"{floors['Q355B']['mass_prior_kg']:.1f} kg。6061-T6 主桁的对应值为 "
           f"{floors['6061-T6']['min_mass_kg']:.1f} kg。达到这一质量仍须通过抗倾覆、轮压、稳定与净空等检查。", "",
           f"得到 {len(cores)} 个包含意义下的最小冲突集。每一组单独无解，删除其中任一项后可在同一枚举表中找到见证行。"
           "机器账本记录每次单项删除后满足其余核内约束的行数。该诊断不授权删除任何条款。", "",
           *[f"{i}. {item}" for i, item in enumerate(cores, 1)], "",
           "| 顺位 | 待批变更 | 主弦 B×H×t / mm | 综合代价 | 质量 / kg | Kq | 单轮 / kN | 悬臂挠度 / 限值（mm） | 净空 / mm |",
           "|---:|---|---|---:|---:|---:|---:|---:|---:|"]
    notes: list[str] = []
    for i, offer in enumerate(result["compromise_options"], 1):
        c = offer["candidate"]
        m = c["indicators"]
        out.append(f"| {i} | {offer['relaxed_constraint']} | {_spec(c['chord_mm'])} | {offer['cost_index']:.3f} "
                   f"| {c['mass_kg']:.1f} | {m['kq']:.3f} | {m['wheel_kn']:.2f} "
                   f"| {m['cantilever_mm']:.2f} / {m['cantilever_limit_mm']:.2f} | {m['screened_clearance_mm']:.1f} |")
        notes.append(f"- 方案 {i}　{offer['engineering_tradeoff']}")
    return [*out, "", "各方案均保留额定载荷、原自重硬上限、单轮限值及全部安全门槛。每项改动都须工程师批准，原契约仍生效。", "",
            *notes, ""]


def write_report(data: Json) -> str:
    cases, probes = data["benchmarks"], data["probes"]
    kb, fig = data["knowledge"], data["figure"]
    first = cases["L3_01"]["screen"]["reference"]
    proposal = cases["L3_01"]["compromise_options"][0]["candidate"]
    last = cases["L3_02"]["compromise_options"][0]["candidate"]
    q = probes["PROBE_INCOMPLETE_MISSING_BOUNDARY"]["clarification_questions"]
    out = [
        "# 第 4 章　桥梁检查车结构智能设计的需求认知、规范裁决与冲突协商", "",
        "**Step 2A 离线研究记录**　`engineering_release: false`　[机器账本](wave5_step2a_cognition_evidence.json)"
        "　[可编辑矢量图](fig_wave5_step2a_cognition_architecture.svg)　[300 DPI 图](fig_wave5_step2a_cognition_architecture.png)", "",
        "八个结构设计任务中，六个形成可供后续搜索的契约，两个进入协商。缺项探针提出两个问题，必须伸缩的任务在选型前被拒识。"
        "这些结果验证了离线流程的分支和约束保持能力。题库没有独立抽样，不能据此推断现场设计成功率。", "",
        f"两个冲突任务给出不同的决策。L3_01 的首选提案更换主桁材料，估算质量从 {first['mass_kg']:.0f} kg "
        f"降至 {proposal['mass_kg']:.0f} kg，同时保留 8.5 m 悬臂、4.2 t 自重硬上限和 25 kN 单轮限制。"
        f"L3_02 的首选提案把轨距扩大至 {last['gauge_mm']:.0f} mm，采用 {last['wheels']} 轮，"
        f"预估 Kq 为 {last['indicators']['kq']:.3f}，距 1.5 筛查线仅 "
        f"{last['indicators']['kq']-1.5:.3f}。保持其余参数不变时，作业风压增加约 "
        f"{last['indicators']['work_wind_margin_to_kq_pa']:.1f} Pa 即触及该线。应优先复核风载、均载和重心。", "",
        "![四级规范裁决、冲突协商与八题紧度矩阵](fig_wave5_step2a_cognition_architecture.svg)", "",
        "**图 4-A　安全约束如何改变结构选型。** a，上部是单独设置的四层裁决试验。下部比较两道 L3 的原冲突见证与首选待批提案。"
        "b，每行代表一道题，L3 使用变更前的见证行，其余用通过初筛且综合得分最低的方案。"
        "上限型紧度取估算值除以上限，下限型取下限除以估算值。挠度列取跨中和悬臂中的较大比值。"
        "核数统计包含意义下的最小冲突集，不等同于单个候选超限的指标个数。", "",
        "## 4.1　认知接口与知识治理", "",
        "### 4.1.1　模型接口与六库追溯", "",
        "本次仅注入 DeterministicMockProvider。离线规则解析意图与偏好，数值角色交给确定性解析及证据检查。"
        "两种令牌参数分别回放一次错误类型和一次正确对象，均经两次响应后通过 JSON Schema。"
        "未读真实凭据，未调用在线模型、CAD 或求解器。这里检验的是协议和约束逻辑，无法评价云端模型的中文理解质量。", "",
        "| 标准 | 案例 | 母型 | 参数约束 | 功能模块 | 仿真知识 | 合计 |",
        "|---:|---:|---:|---:|---:|---:|---:|",
        "| "+" | ".join(str(kb["store_counts"][k]) for k in ("standards", "cases", "mother_vehicle",
            "parameter_constraints", "functional_modules", "simulation_knowledge"))+f" | **{kb['total_count']}** |", "",
        f"工程知识目录含 {kb['catalog_count']} 条。九个规则包的 {kb['rule_count']} 个规则 ID 与原始标准摘录一一匹配，"
        f"另有 {kb['supplemental_count']} 条来自 Wave 4B 离线核验的六库 JSON。"
        "补充快照保留这 178 条及 54 条标准摘录的 SourceId、Provenance 和原顺序，目录记录按运行时只读加载。"
        "重组后逐库复算 SHA-256，六项与[封存回执](wave4b_kb_evidence.json)相同，共 272 个不同来源标识。"
        "未接入桌面数据库或隔离案例。", "",
        "### 4.1.2　规范优先级与不可放宽条款", "",
        "约束先取交集。下限取大，上限取小，禁止频带取并集。等强度时依次由业主合同、企业内控、国家或行业标准、历史案例主控。"
        "安全底线不因来源级别而失效。四层试验中业主 L′/500、企业 L′/450 和标准 L′/400 同时存在，"
        "历史案例企图以 L′/350 替换，触发 `CONFLICT_ILLEGAL_RELAXATION`。企业 450 和历史 350 均为试验输入。"
        "L2_02 另行演示合法收紧，主控值变为 L′/500、200 mm。", "",
        "| 控制量 | 本次口径 | 依据与适用范围 |",
        "|---|---|---|",
        "| 额载与静挠度 | ≥15 kN，集中载荷 ≥3.5 kN。钢跨中 L/800、悬臂 L′/400，铝 L/500、L′/250 | JT1430-02。换材提案继续保持任务中较严的钢桁架门槛 |",
        "| 作业与驻车 | 作业抗风 ≥13.8 m/s。p = 0.625v²，风速及压力约束均保留 | JT1430-02、GB3811-05。125 Pa 和驻车 30 m/s 是研究基线，驻车能力还须高于实桥基准风速 |",
        "| 净距与舒适度 | 默认 ≥150 mm，频率避开 1.5–3.0 Hz | sim.clearance 与任务约定。局部振型及人员通行仍待复核 |",
        "| 踩踏与护栏 | 钢平板 ≥3.5 mm，固定钢斜梯花纹板 ≥4 mm，指定铝板 ≥5 mm。平台护栏 ≥1200 mm，水平力 300L N（L 以 m 计），斜梯扶手另核 890 N | constraint.plate、GB4053-2-02/03、GB50429-03、JT1430-05、GB3811-16。不同部件分项校核 |",
        "| 强度与稳定 | 应力与压杆稳定利用率均 ≤1，Kq ≥1.5，单轮限值逐桥指定 | 材料卡及 GB3811-07/11/15。Kq 是项目预筛值，不能替代分工况整机核验 |", "",
        "九包含八类产品、结构与材料规则及一包制图规则。适用性与强制性以正式标准和合同复核为准。"
        "直接条款使用 `NORM_DIRECT`，带校准区间的代理预测及同构型求解回执分别保留 "
        "`CALIBRATED_SURROGATE`、`ANSYS_VERIFIED`。本轮力学估算未授予后两级徽章。", "",
    ]
    out.extend([
        "## 4.2　需求编译和最小代价谈判", "",
        "### 4.2.1　物理量口径、权重与缺项处理", "",
        "直接复用 v2.1 的角色归一化函数。载重 1600 kg 按 g = 9.80665 m/s² 计为 15.69064 kN。"
        "实测自重、自重上限、可让步目标和含载总重保留各自口径。遇到含载总重或未注明范围的限重时先追问，禁止自行相减。"
        "契约保留七项权重，依次为质量、刚度、抗倾覆、轮压、越障可达、造价与现货交期。"
        "未指定偏好时等权，强调项的原始权重为 2，其他为 1，随后统一归一化。支持调用方给定完整权重。", "",
        f"缺项探针只提出两问。第一问为“{q[0]}”第二问为“{q[1]}”伸缩探针返回 "
        "`OOD_REJECTED`，不生成契约、报价或候选。", "",
        "### 4.2.2　有限规格集与力学边界", "",
        f"采用 {len(data['search_chord_specs_mm'])} 组上下弦同规格方矩管，在 Q355B、Q460C、6061-T6 范围内按锁值筛选。"
        "主弦尺寸与可提议的新轨距、4/6/8 轮布置均为离散选项。两条斜臂分别取桥缘和障碍物外伸至轨道的水平距离，再加 400 mm 塔架偏置。"
        "母型按完整节阵列取覆盖该需求的跨度。超母型取有效斜长对应的整节、半节和平均余量。", "",
        "1. **质量。** 调用 `pigp_calibrated_v4.mass_components`，采用主桁随密度变化、塔架和走道等保留钢基重的 "
        "`m_prior`，不套用历史 APDL 材料切换偏置。另计每轮 40 kg 的研究附加量、增设撑杆、加高护栏与端塔。"
        "钢、铝主桁均沿用钢走道。若有实称自重，分别用较重值查轮压与强度，较轻值查恢复力矩。未建模总装附件须另行清点。", "",
        "2. **刚度与强度。** 额载一半置于跨中，一半置于不利侧端部。两片桁架、弦杆中心距 1200 mm，"
        "空心截面面积 A = BH − (B−2t)(H−2t)，等效惯性矩 I = 4I₀ + A·1200²。"
        "端部活载 P 作用下，悬臂纯弯曲所需惯性矩下界为 P·L′³/(3Eδ限)，另计 1220 mm 节间、900 mm² 腹杆的轴向柔度。"
        "跨中计入集中活载及端部弯矩。弦杆按控制弯矩验算，许用值取材料卡 A 组与焊接热影响区强度除以 1.48 的较小者。"
        "压杆以弱轴欧拉应力和许用应力的倒数相加作保守筛查。K/X 撑计入新增质量，不预支节点刚度收益。", "",
        "3. **抗倾覆与轮压。** 记轨距 S、重力 G、额载 F、不利偏心 e 和横坡 i。研究重心高取 2 m，"
        "风矩 Mᵥ = 1.30pA风·2/1000（kN·m），净迎风面积按桁架投影的 30% 及两端塔架估算。"
        "工作态 Kq = [G(S/2−e−2i)+FS/4] / [FL′/2+2Fi+Mᵥ]，同时检查驻车、偏载放大和轨道最小反力。"
        "单轮压力取较大侧反力除以该侧轮数再乘 1.10。均载能力、抗滑、突然卸载、夹轨及桥面局部承载需另验。", "",
        "4. **净空与频率。** 静态间距扣除端部荷载、分布自重及横风等效位移预留。以悬臂端柔度和等效集中质量估算空载至额载一阶频率区间。"
        "只有预筛通过才可提出变更。实际净空还需计入三维转角与全行程，频率需检验预应力模态与局部振型。", "",
        "5. **冲突与排序。** 汇总每个候选的违约集合，求与每个集合均相交且不能再删项的约束组。"
        "对可行提案先最少变更锁项，再按七目标加权代价加上相对轨距、轮数变化排序。"
        "质量、轮压分别按目标或 6000 kg、30 kN 归一化，刚度、抗倾覆和净空用紧度。"
        "成本采用材料卡单价乘质量与制造系数并按 75000 元归一化。现货交期采用相对序值，未询价。"
        "每类材料与轮数组合保留最低代价代表。只有当前有限集内的结论成立。", "",
    ])
    for code in ("L3_01", "L3_02"):
        out.extend(_conflict_table(code, cases[code]))
    out.extend([
        "## 4.3　断面解析与适用域", "",
        "### 4.3.1　矢量断面与图片叠图确权", "",
        "按[波次 2D 断面约定](wave2_2d_complex_profiles.md)统一到毫米。轨道中点为横向原点，梁底基准为竖向原点，向右、向上为正。"
        "仅与已知示例摘要完全一致的文件继承该文档的 4200 mm 轨距与 2000 mm 踏板净高。普通 DXF 需明确尺度与基准。"
        "断面总宽包含风嘴，底板宽为各标注梁底、肋底水平投影宽度之和，保留肋间凹槽和箱间缝隙。", "",
        "| 文件 | 总宽 / mm | 底板宽 / mm | 梁高 / mm | 左右挂轨标高 / mm | 左右所需伸展 / mm | 可用倾角 / ° | 静态净空下界 / mm |",
        "|---|---:|---:|---:|---|---|---:|---:|",
    ])
    for name, s in data["profiles"].items():
        lo, hi = s["angle_range_deg"]
        out.append(f"| `{name}` | {s['deck_total_width_mm']:.0f} | {s['bottom_width_mm']:.0f} "
                   f"| {s['girder_height_mm']:.0f} | {s['left_rail_elevation_mm']:g} / {s['right_rail_elevation_mm']:g} "
                   f"| {s['left_arm_mm']:g} / {s['right_arm_mm']:g} | {lo:g}–{hi:.2f} | {s['clearance_mm']:.1f} |")
    out.extend([
        "", "五肋 T 梁两种输入的 26 个主体顶点、逐边分区、障碍物与挂轨边 4/12 一致。"
        "双箱梁未跨中封口。确认图按 10 mm/图上单位换算。将其改为图片反例后，未确认、缺比例、轨距冲突或缺梁底基准均返回 "
        "`INPUT_INCOMPLETE`，不推测图像尺寸。", "",
        "在 30°–45° 内，检查所有实心多边形相对于水平走道、左右斜段上缘和外侧塔架的保守净距。"
        "斜段起点离轨道 1870 mm，塔架半宽 100 mm。半平面距离沿每条直边线性变化，逐顶点检查后对角度上界二分求解。"
        "名义角为 32°，母型实测轴线为 atan2(28,45)。角度上界显示值已四舍五入，实际锁定前须按机器值复算。", "",
        "### 4.3.2　八道分级题与两个边界探针", "",
        "L1 两题逐项核对[1C 箱梁](wave1_1c_loads_audit.json)与[1D 箱梁](wave1_1d_unregistered_e2e.json)的八个几何参数。"
        "L2_01 和 L4_02 直接取五肋 T 梁 DXF 与双箱梁 CSV。其余四题采用明确给定的研究箱梁边界。"
        "所复用的是既有研究断面，未取得或使用新现场图纸。", "",
        "| 题号 | 场景 | 状态 | 适用域 | 原锁定域通过 / 评估 | 提案 |",
        "|---|---|---|---|---:|---:|",
    ])
    for code, row in {**cases, **probes}.items():
        s = row["screen"]
        counts = f"{s['original_feasible_count']} / {s['original_count']}" if s else "—"
        out.append(f"| `{code}` | {row['title']} | `{row['status']}` | {DOMAIN[row['applicability_tier']]} "
                   f"| {counts} | {len(row['compromise_options'])} |")
    out.extend([
        "", "## 4.4　后续搜索与人工锁定接口", "",
        "母型通道只表示 JC-GD-NG 八域谱系的初筛候选。采用 4×5、4×7、6×5 标准节窗口，"
        "中跨至少 3 节才可连续补偿，单侧不超过 262.5 mm。斜臂常规调长不超过 100 mm，最多预留 1000 mm 沿臂富余。"
        "复杂多轮廓、非对称、偏离名义倾角或重组腹杆均进入 Step 2C 的 CadQuery STEP 通道。"
        "跨度窗口及代价系数是本次离线研究取值，不扩展 CAD 验证域。", "",
        "| Lock & Re-Solve | 原主弦 / mm | 人工锁定 / mm | 重算回读 / mm | 刚度紧度 | 状态 |",
        "|---|---|---|---|---:|---|",
    ])
    for code, lock in data["lock_and_resolve"].items():
        c = lock["reference"]
        orig = cases[code]["screen"]["reference"]["chord_mm"]
        u = max(c["utilization"][k] for k in ("cantilever", "midspan"))
        out.append(f"| {code} | {_spec(orig)} | {_spec(lock['requested_chord_mm'])} | {_spec(c['chord_mm'])} "
                   f"| {u:.1%} | `{lock['status']}` |")
    out.extend([
        "", "两次锁定均重新枚举并保留原始契约。后续步骤可读取 `DesignContract.json_schema()`、"
        "`CompilationResult.to_dict()` 以及 `BENCHMARKS`。只有 `CONTRACT_READY` 可自动进入下一步研究搜索。"
        "谈判、拒识或缺项均禁止自动派发 CAD/CAE。本轮未生成 STEP 实体，也未开展整车称重或实桥承载验收。", "",
        "## 离线复核", "",
        f"矢量图含 {fig['svg_text_count']} 个可编辑文字对象、{fig['svg_image_count']} 张嵌入位图。"
        f"采用 {fig['font']}，最小字号 {fig['min_font_pt']:.1f} pt，画布检查重叠 {fig['overlapping_boxes']} 处、"
        f"裁切 {fig['clipped_boxes']} 处。PNG 为 {fig['width_px']} × {fig['height_px']} px、{fig['dpi']} DPI。", "",
        "```powershell",
        r"$py = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'",
        r"& $py -B -X utf8 IntelligentDesignEngine\run_step2a_demo.py",
        r'& $py -B -X utf8 -m unittest discover -s IntelligentDesignEngine\tests -p "test_step2a*.py" -v',
        "```", "",
    ])
    return "\n".join(out)
