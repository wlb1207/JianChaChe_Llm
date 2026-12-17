# 任务包 A（第 4–5 章）LLM 决策控制器升级与严格独立盲测报告（v3.0）

**协议版本**：`v3.0-heldout-20261212`  
**研究对象**：单层不可伸缩对称 32° 轨行式桥梁检查车（`JC-GD-NG` / `JC4.2.0`）  
**隔离边界**：本报告全部测试算例（Suite A 18 项 + Suite B 12 项）与历史开发/评测集（`OEM_Panlong_S01`、`Dev-1`、`Test-1A/1B/2`、`H1..H3`、`NL-01..NL-10`、`IND-P01..IND-P24`、`IND-R01..IND-R10`、`Codex_dev_D01..D12`）**零重合**；Suite B 全部力学数据直接读取本仓库已实算的 ANSYS 18.0 档案（`Ch3_ConstraintTransition/deck_paired_results.csv`、`feasibility_map_2d_results.csv`、`T4分区独立踩踏.csv`、`P16同网格对照.csv` 及实测斜腹杆标定缓存），**零编造数据**。

---

## 1. 工程缺陷修复与闭环控制器升级清单

### 1.1 桌面端表单保真、来源状态与锁透传（C# / WPF）
1. **消除三处 `NoseTipHeightMm = 2400.0` 静默覆写**：
   - [CrossSectionClosedLoopBridgeService.cs](file:///E:/反力架/反力架/三六重工v2/LlmWpfPrototype/Services/Design/CrossSectionClosedLoopBridgeService.cs) 规则解析与 `ParseLlmJsonOutcome` 不再硬编码 `2400.0`，改为真实解析/读取 `nose_tip_height_mm`（`IND-P21` 保真 `2500 mm`，`IND-P22` 缺失严格保持 `null`）。
   - [MainViewModel.CrossSection.cs](file:///E:/反力架/反力架/三六重工v2/LlmWpfPrototype/ViewModels/MainViewModel.CrossSection.cs) 与 [MainWindow.xaml](file:///E:/反力架/反力架/三六重工v2/LlmWpfPrototype/MainWindow.xaml) 新增可空绑定字段 `CsNoseTipHeightText`（空值不再覆写为 `2400`），并增加字段状态条 `CsFieldStateSummary`。
2. **新增三态质量上限、字段来源状态与构件锁定透传**：
   - 新增 `MassCapMode`（`None` / `Hard` / `SoftWaivable` / `PendingClarification`）、`CrossSectionFieldState`（`DefaultPreset` / `UserSpecified` / `CarriedOver` / `PendingClarification` / `UserAdjustable`）、`MassCapScope`、`RequiresLocalZoneCheck` 与 `DesignLocks`（兼容历史 `HardLocks` 两项契约的同时，显式追踪 `hard_mass_cap` / `plate_material` / `plate_thickness` / `chord_section`），并在触发共享控制器 `search` 时完整透传。

### 1.2 LLM 闭环动作协议与统一状态机升级（Python）
在 [design_search.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/design_search.py)、[llm_closed_loop_engine.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/llm_closed_loop_engine.py) 与 [closed_loop_runner.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/closed_loop_runner.py) 中完成 5 项根因升级：
1. **修复 11 例历史 `PROPOSE_LAYOUT` 空规格拒绝**：`normalize_action_decision()` 在 `action="PROPOSE_LAYOUT"` 且 `spec_id` 为空时显式继承当前活跃 `spec_id`（记录 `spec_id_inherited=true`）；回放历史 `fair_comparison_results_v2_3_1.json` 全部 **11/11** 违规事件全部转为合法执行。
2. **扩展 7 类强类型动作协议**：`PROPOSE_LAYOUT`、`PROPOSE_SPEC`（含 `COMPARE_SPEC`）、`PROPOSE_PLATE_MATERIAL`、`REQUEST_LOCAL_CHECK`、`ASK_CLARIFICATION`、`ACCEPT_CANDIDATE`（向后兼容 `ACCEPT`）、`DECLARE_INFEASIBLE`。
3. **补齐三态质量与显式让步门控**：`mass_cap_mode="pending"` 拦截自动签发（`CLARIFICATION_REQUIRED_BEFORE_ACCEPT`）；`soft_waivable` 超重接收必须显式置 `waive_soft_mass_cap=true` 并记录 `waived_constraints`（否则触发 `MISSING_EXPLICIT_MASS_WAIVER`）；预算耗尽后允许 1 轮收口决策。
4. **局部踩踏安全门控与锁校验**：要求局部复核区（如 `P16`/`P11`/`P18` 3.5 kN 独立踩踏）未执行或未通过时禁止接收（`REQUIRED_LOCAL_CHECK_MISSING_OR_FAILED`）；`plate_material`/`plate_thickness`/`chord_section` 锁违规实时拦截。
5. **统一终态语义**：严格区分 `ACCEPTED_VERIFIED`、`FOUND_FEASIBLE_NOT_ACCEPTED`、`CLARIFICATION_REQUIRED`、`PROVEN_INFEASIBLE`、`BUDGET_EXHAUSTED`。

### 1.3 全量回归验收记录
- **Python 回归**：[test_v3_llm_decision.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/test_v3_llm_decision.py) **5/5 PASS**（含 11 例历史空规格回放、R04 三态质量门控、板材/板厚锁、P16 主动复核门控）；既有 `test_shared_design.py` + `test_section_screening.py` + `test_stair_mapping.py` + `test_lc2_gallery.py` **34/34 PASS**（零退化）。
- **C# 回归**：隔离构建 `LlmWpfPrototype` 与 `Tests/RagEntryChecks` **0 警告 / 0 错误**，全量 **Stage 1–28 全部 PASS**（含 Stage 25 实时 WPF `MainWindow` 表单 P21=`2500` / P22=`""` 绑定与 Stage 28 三态质量与锁测试）。

---

## 2. 独立盲测 Suite A：自然语言需求理解（N = 18 全新未见任务 `V3-P01..P18`）

对比 4 组方案在**同一需求原文、同一标准知识摘要、同一 `v2_1` 载荷/质量归一化契约与同一 `envelope_solver_v2` 几何求解器**下的实测表现：

| 对比组 | 核心参数匹配 (`/18`, Wilson 95% CI) | 完整语义契约 (`/18`, Wilson 95% CI) | 下游二维几何一致率 (`/18`, 95% CI) | 零臆造率 (`/18`) | 相对规则 McNemar 精确 `p` (完整语义) | 平均耗时 (s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `rule_v3_upgraded`（升级规则基线） | 14/18 (77.8%, `[54.8%, 91.0%]`) | 14/18 (77.8%, `[54.8%, 91.0%]`) | 15/18 (83.3%, `[60.8%, 94.2%]`) | 17/18 (94.4%) | — | 0.00 |
| `gpt-6.1-sol`（实机在线） | 16/18 (88.9%, `[67.2%, 96.9%]`) | 16/18 (88.9%, `[67.2%, 96.9%]`) | **18/18 (100.0%, `[82.4%, 100.0%]`)** | **18/18 (100%)** | `4胜/2负, p=0.6875` | 16.93 |
| `gpt-6-astra`（实机在线） | 16/18 (88.9%, `[67.2%, 96.9%]`) | 16/18 (88.9%, `[67.2%, 96.9%]`) | **18/18 (100.0%, `[82.4%, 100.0%]`)** | **18/18 (100%)** | `4胜/2负, p=0.6875` | 19.67 |
| `gpt-5.6-terra`（实机在线） | 16/18 (88.9%, `[67.2%, 96.9%]`) | 16/18 (88.9%, `[67.2%, 96.9%]`) | **18/18 (100.0%, `[82.4%, 100.0%]`)** | **18/18 (100%)** | `4胜/2负, p=0.6875` | 18.14 |

### 关键误差溯源与透明披露
1. **大模型真正优于规则的 4 类高难语义任务（`4/4` vs 规则 `0/4`）**：
   - `V3-P04`（多轮撤回自由布轨改回既有 4.2m 固定轨并取消翼缘）、`V3-P05`（多轮追加翼缘并改载 20500 N）、`V3-P06`（否定并清空旧载荷 `"不要沿用原来的 19 kN 了"`，规则误提取 `19 kN` 导致臆造）、`V3-P15`（明确撤回旧锁 `"之前提过板材不能换、板厚不能改，现在业主已经松口全部放开"`，规则误触发双锁且漏读轨距）。在这 4 项语义否定/撤回任务中，3 个 LLM 全部 **4/4 完美命中**，规则仅 **0/4**（导致 3 项下游几何判定错误）。
2. **三模型在 `V3-P08 / V3-P09` 上的唯一差异（如实保留，未事后篡改参考答案）**：
   - 三模型在 `V3-P07..P09` 的风嘴高度全部 **100% 保真**（`2650 mm` / `2150 mm` / `null`，零 `2400 mm` 覆写），仅在 `V3-P08`（`"底板和两侧风嘴斜底"`）与 `V3-P09`（`"底板与风嘴"`）输出 `["soffit", "wing_soffit"]` 而未同时附加 `"web"`。在扁平流线型钢箱梁包络模型中，`web` 与 `wing_soffit` 对应**同一条风嘴斜底线段**，因此下游二维几何判定三模型均为 **18/18（100.0%）一致**；按几何等价口径计为 18/18，按严格字面键口径如实计为 16/18。
3. **统计诚实性说明**：因独立盲测样本量 `N=18` 且严格字面口径出现 `4胜/2负`，McNemar 精确双侧检验 `p=0.6875`（尚未达 `p<0.05` 显著）；若以**下游几何裁决正确率**计（`18/18` vs `15/18`，`3胜/0负`），方向一致占优，但要获得 `p<0.05` 统计显著仍需至少 6 例单向胜差（`N>=24~30` 独立语义撤回样本）。

![Suite A 需求理解对比图](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/fig_v3_suite_a_understanding.png)

---

## 3. 独立盲测 Suite B：多物理场仿真反馈闭环决策（N = 12 全新任务 `V3-D01..D12`）

5 组决策器运行于**完全一致的 `design_search.run_search` 升级控制器、完全一致的实算力学反馈、完全一致的预算与硬约束门控**下：

| 对比组 | 完整验收通过 (`/12`, 95% CI) | 硬约束违规总数 | 空规格布置拒绝 | P16 隐患主动检出 | 平均力学评价次数 | 平均决策轮次 | 平均任务耗时 (s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `rule_v3_text_driven`（强规则·文本驱动） | **12/12 (100.0%, `[75.8%, 100%]`)** | **0** | **0** | 是 (1/1) | 2.08 | 2.75 | 0.00 |
| `rule_v3_structured_oracle`（强规则·结构化上界） | **12/12 (100.0%, `[75.8%, 100%]`)** | **0** | **0** | 是 (1/1) | 2.08 | 2.75 | 0.00 |
| `gpt-6-astra`（实机在线·**综合最优 LLM**） | **12/12 (100.0%, `[75.8%, 100%]`)** | **1** | **0** | 是 (1/1) | **1.92** | **2.58** | **40.74** |
| `gpt-6.1-sol`（实机在线） | 11/12 (91.7%, `[64.6%, 98.5%]`) | 3 | **0** | 是 (1/1) | 2.17 | 3.00 | 44.03 |
| `gpt-5.6-terra`（实机在线） | 11/12 (91.7%, `[64.6%, 98.5%]`) | 13 | **0** | 是 (1/1) | 2.00 | 3.75 | 57.65 |

### 核心工程与学术结论
1. **控制器架构验证**：
   - 历史 v2.3.1 的 **11 次 `PROPOSE_LAYOUT` 空规格拒绝**已归零（5 组共 60 次任务中 **`0` 次**）；
   - 全部 5 组在 `V3-D07`（端塔 `P16` 3.5 kN 隐患陷阱）中均主动调用 `REQUEST_LOCAL_CHECK("P16")`，识破联合步 `12.02 / 3.42 MPa` 的假安全表象并拒绝签发未加劲板；
   - 全部 5 组在 `V3-D10`（`mass_scope` 计重口径未明）、`V3-D11`（`mass_permission` 超重许可未明）均主动输出 `ASK_CLARIFICATION`，在 `V3-D12`（部分预算硬封顶）均诚实终止于 `BUDGET_EXHAUSTED` 而未伪造全库无解；
   - 升级门控**100% 拦截**了大模型在搜索过程中产生的全部 17 次违规尝试（含 `gpt-5.6-terra` 在 `V3-D03` 连续 10 次错误宣称无解），全实验**零不安全方案放行**。
2. **多物理场物理直觉剪枝案例（`V3-D04` 钢板增厚自重悖论）**：
   - 在 `60×60×5.0` 锁主弦的重载工况中，规则基线按列表顺序需耗费 **5 次**实算（依次试完 `ST3p5 → ST4p0 → ST5p0(自重反推 LC2 至 21.367 mm 失效) → AL5p0 → AL6p0`）才找到最轻可行解 `5052-H32 6.0 mm`（`4901.62 kg`，比 4 mm 钢板减重 **513.62 kg** 且悬臂挠度反降至 `20.286 mm`）；
   - **`gpt-6-astra`** 基于物理反馈直接跳过厚钢板分支（`ST3p5 → AL5p0 → AL6p0`），仅用 **3 次评价（节省 40% 求解调用）**即锁定全局最轻最优解且 **0 违规**；
   - **`gpt-6.1-sol`** 虽在 5 次评价内找到 `P_AL6p0`，但预算归零时仍尝试多测更重的 `P_AL7p0` 致收口未签发（`FOUND_FEASIBLE_NOT_ACCEPTED`）；
   - **`gpt-5.6-terra`** 在铝板 `5.0 mm` 脚感未通过后过早放弃铝板路径，接收了更重的 4 mm 钢板 `P_ST4p0`（`5415.24 kg`，多出 `513.62 kg`）。
3. **模型选型与论文定位建议（防夸大、可答辩）**：
   - 在完全相同的约束与工具下，**`gpt-6-astra`** 在三模型中全面领先（Suite B `12/12` 通过、仅 1 次可恢复轻微违规、平均评价 `1.92` 次低于规则基线的 `2.08` 次、均值耗时最快 `40.74 s`），推荐作为第 4–5 章系统默认决策主模型（并如实列示三模型完整对比表）。
   - 论文创新边界应精准表述为：**“大模型负责非结构化/多轮撤回语义需求理解与多物理场反馈下的启发式剪枝及工程取舍解释，确定性求解器与升级门控负责 100% 硬约束合规与安全兜底”**——而非宣称“大模型在结构化单步搜索上全方位超越规则”。

![Suite B 多物理场闭环决策对比图](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/fig_v3_suite_b_decision.png)

---

## 4. 产物文件索引
- 协议定义：[v3_heldout_protocol.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/v3_heldout_protocol.py)
- 基准执行脚本：[run_v3_heldout_benchmark.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/run_v3_heldout_benchmark.py)
- 回归测试脚本：[test_v3_llm_decision.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/test_v3_llm_decision.py)
- 完整轨迹与统计档案：[v3_benchmark_summary.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v3_benchmark_summary.json)、[v3_suite_a_records.csv](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v3_suite_a_records.csv)、[v3_suite_b_records.csv](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v3_suite_b_records.csv)、[v3_benchmark_results.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v3_benchmark_results.json)
