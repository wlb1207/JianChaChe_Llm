# JC-GD-NG 跨断面智能设计闭环验证与单变量消融实验报告（第 4–6 章核心实证）

> [!IMPORTANT]
> **研究主线**：**“系统能识别当前问题出在需求、总体布置还是构件规格，并把修改送回正确的环节；大语言模型理解工程需求并参与方案生成与修正，几何规则和有限元负责判断方案是否成立。”**
>
> **实验防泄露与可复现承诺**：本报告全部结果严格基于冻结后启封验证与实机求解产生——[benchmark_protocol.md](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/benchmark_protocol.md)（`SHA-256: A4C3669A...`）与 [envelope_solver.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/envelope_solver.py)（`SHA-256: 12DEBA69...`）全程未篡改；基准母模 [总装配体.SLDASM](file:///E:/反力架/反力架/三六重工v2/不伸缩单层检查车/Solidworks模型/初始模型/总装配体.SLDASM) 自 `2026-05-14` 保持只读零改动；所有三维建模均在 SolidWorks 2018 实机执行，所有力学数据均由 ANSYS Mechanical APDL 18.0 实算（`0 Error / 0 Warning`），所有大模型对照均实时调用平台内置 `gpt-6.1-sol` 接口并完整留存原始 JSON 日志。

![JC-GD-NG 跨断面智能设计闭环验证与单变量消融实验总览](C:/Users/12556/.gemini/antigravity/brain/a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8/ch5_closed_loop_ablation_summary.png)

---

## 一、五步技术路线闭环总览与跨软件一致性

```mermaid
flowchart LR
    U["客户自然语言需求<br/>(NL-01..NL-10)"] --> P["需求解析层<br/>LLM + JT/T 1430 KB"]
    P -->|"缺项→INPUT_INCOMPLETE"| Q["精准追问缺项<br/>(绝不瞎填/误判无解)"]
    P -->|"完整结构化参数"| S["冻结二维断面求解器<br/>envelope_solver.py"]
    S -->|"30组合全空→INFEASIBLE"| R["越界拒判 + 碰撞坐标<br/>(Test-2: 28m扁平箱梁)"]
    S -->|"CANDIDATES_FOUND<br/>Test-1盲选 (4,6)"| CAD["SolidWorks 2018<br/>131件实机重建+干涉"]
    CAD -->|"0红0黄 / 新增干涉=0"| FEA["可变节数 ANSYS 18.0<br/>build_parametric_apdl.py"]
    FEA -->|"15kN: 19.81<=20.97mm"| OK["合格交付方案"]
    FEA -->|"25kN: 24.90>20.97mm<br/>跨层归因→构件规格层"| REP["锁定(4,6)升级截面<br/>80x100x6 + 腹杆6mm"]
    REP -->|"ANSYS复核: 18.99mm"| OK
```

1. **几何真值标定与坐标对齐（第 1 步）**：基于 4 台实机 SolidWorks 装配体 `(3,4), (4,5), (5,5), (5,6)` 提取 B-Rep 物理测点（残差 `≤ 0.25 mm`），证实斜臂实测倾角 `31.891°`、单节步长 `(Δs = 1035.85 mm, Δy = 644.52 mm)`，彻底澄清早期 `GetBox` 导致的 `647 mm vs 932 mm` 包围盒旋转假象，并建立 `SW ↔ APDL` 精确刚体坐标变换。详见 [four_cars_physical_calibration.md](file:///C:/Users/12556/.gemini/antigravity/brain/a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8/four_cars_physical_calibration.md)。
2. **协议冻结与留出盲选（第 2–3 步）**：仅在开发断面 `Dev-1`（15.0 m 箱梁）上完成规则校准并冻结 `envelope_solver.py`，随后启封留出公开断面算例：
   - **`Test-1A / 1B`**（17.6 m 宽幅深腹箱梁，未预设节数）：冻结求解器在 30 组 `(N1, N2)` 中自主盲选非对角解耦构型 **`(4, 6)`**（最小净距 `+252.2 mm ≥ 150 mm`，最远覆盖 `3188.3 mm ≤ 3300 mm`，预估质量 `6976.0 kg`）；
   - **`Test-2A / 2B`**（28.0 m 扁平流线型钢箱梁，固定轨距与自由布轨均测试）：穷举 30 组全空，准确输出 **`INFEASIBLE_IN_TEMPLATE`** 并给出翼缘/风嘴碰撞坐标 `(11882.9, 3383.8)` / `(14000.0, 4400.0) mm`；
   - **SolidWorks 2018 实机零缺陷重建**：通用生成器 [generate_car.py](file:///E:/SolidWorks_CAD_Workspace/models/generate_car.py) 一次性重建盲选新构型 `oem_test1_4_6` **`(4, 6)`**，`0 红错 / 0 黄警`，踏步标高漂移 `0.0 mm`，实测质量 `6975.9 kg`（与二维求解器预测仅差 `0.1 kg`），三维实体干涉相对基准车 **`新增 ≥ 1 cm³ = 0 处、桁架1-桁架2跨装干涉 = 0 处`**。

---

## 二、可变节数 `(N1, N2)` 参数化 APDL 改造与 Gate A/B 实算验收（第 4 步）

通过提取基准 `(4, 5)` 模型的全部 `1431` 条活跃 `BEAM188` 梁线（[baseline_active_lines.csv](file:///E:/ANSYS_APDL_Workspace/runs/ch5_baseline_4_5/baseline_active_lines.csv)），确认中跨 `[2227.5, 3277.5]`（70 线）与左右斜臂周期节段（各 58 线）均可零跨线精确切分；据此编写参数化生成器 [build_parametric_apdl.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/build_parametric_apdl.py)，同步实现 `SHELL181` 走道/踏步/端塔平台板、4 销轴支承窗口 `X_pin = 3277.5 ∓ 525·N1`、偏载/风载面积及 `JT/T 1430-2022` 动态挠度限值（跨中 `L/800`、悬臂 `L'/400`）全参数化联动，并在运行前对全部 `30` 组 `(N1∈[2..7], N2∈[3..7])` 通过单连通图 BFS 与支承对齐自检。

### 2.1 ANSYS 18.0 实算验收汇总表（共 8 次实算，含消融 2 实时增算）

| 验收项 / 工况 | `(N1, N2)` | 主弦杆 / 腹杆 (`Q355B`) | 额定载荷 (kN) | 支承节点 `SUP` & 平衡误差 | APDL 总质量 (kg) | LC2 `\|UY_tip\|` / 限值 `L'/400` (mm) | LC2 主应力 `SMAIN` (MPa) | LC5 纯活载 `\|UY_tip\|` (mm) | 结论 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **原版基准参考** | `(4, 5)` | `70×70×5 / 5` | 15.69 | 4 节点 / `0.0000%` | 5587.65 | `15.199 / 18.375` | 111.46 | 2.343 | **Ref** |
| **Gate A 1:1 复现** | `(4, 5)` | `70×70×5 / 5` | 15.69 | `(1,1,1,1)` / `0.0000%` | **5587.65** (`0.000%`) | **`15.199 / 18.375`** | **111.46** | **2.343** | **PASS** |
| **Gate B 紧凑变轨距** | `(3, 4)` | `70×70×5 / 5` | 15.69 | `(1,1,1,1)` / `0.0000%` | 4777.09 | `10.894 / 15.785` | 97.99 | 1.680 | **PASS** |
| **Gate B 宽跨变轨距** | `(5, 6)` | `70×70×5 / 5` | 15.69 | `(1,1,1,1)` / `0.0000%` | 6064.67 | `19.138 / 20.965` | 120.90 | 3.160 | **PASS** |
| **Gate B `Test-1A` 盲选** | **`(4, 6)`** | `70×70×5 / 5` | **15.69** | `(1,1,1,1)` / `0.0000%` | 5863.78 | **`19.809 / 20.965`** | 121.44 | 2.948 | **PASS** |
| **Gate B `Test-1B` 重载初版** | **`(4, 6)`** | `70×70×5 / 5` | **25.00** | `(1,1,1,1)` / `0.0000%` | 5863.78 | **`24.899 > 20.965`** (`+18.8%`) | 142.97 | 4.697 | **FAIL (刚度)** |
| **消融 2 规则轻升级 (`R4`)** | `(4, 6)` | `80×80×5 / 5` | 25.00 | `(1,1,1,1)` / `0.0000%` | 6051.50 | `22.955 > 20.965` (`+9.5%`) | 130.97 | 4.128 | **FAIL** |
| **Gate B 截面升级第 1 阶** | `(4, 6)` | `80×80×6 / 5` | 25.00 | `(1,1,1,1)` / `0.0000%` | 6343.76 | `21.488 > 20.965` (`+2.5%`) | 126.59 | 3.621 | **FAIL** |
| **Gate B 截面升级终版** | **`(4, 6)`** | **`80×100×6 / 6`** | **25.00** | `(1,1,1,1)` / `0.0000%` | 6813.10 | **`18.993 / 20.965`** (`-9.4%`) | **104.35** | 3.112 | **PASS** |

> [!TIP]
> **真实物理工程分化**：全部 8 次 ANSYS 18.0 实算均满足 `0 Error / 0 Warning`、`SUP=(1,1,1,1)`、端平台施载节点 `29/29` 及 `LC1/LC2/LC5/LC6` 四工况 `FSUM` 静力平衡误差 `0.0000%`（所有 `LC4` 1.5 倍静载应力与 `LC7` 3.5 kN 局部踩踏走道应力均显著低于许用值 `239.9 MPa`）。尤为关键的是，盲选出的 `(4, 6)` 在 `15.69 kN` 下天然合格（`19.81 mm`），而在 `Test-1B` 的 `25.0 kN` 重载下天然出现纯刚度超限（`24.90 mm > 20.97 mm`，应力 `142.97 MPa` 未超限），为“锁几何改截面”的跨层归因提供了零造假的真实力学算例。

---

## 三、两组单变量公平对照实验结果（第 5 步）

### 3.1 对照实验 1：需求解析与任务形成（10 条冻结考题 `NL-01 ~ NL-10`）

**控制变量**：完全相同的 10 条冻结客户原话、完全相同的本地 `JT/T 1430-2022` 知识库（[jt_t_1430_key_rules.json](file:///E:/反力架/反力架/三六重工v2/LlmWpfPrototype/KnowledgeBase/JT_T_1430_2022/jt_t_1430_key_rules.json)）、完全相同的冻结求解器 `envelope_solver.py`。脚本见 [run_ablation1_parser.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/run_ablation1_parser.py)，完整原始日志见 [ablation1_parser_results.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/ablation1_parser_results.json) 与初版留档 [ablation1_parser_v0_undoc_schema.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/ablation1_parser_v0_undoc_schema.json)。

| 对照组 | 数值/单位错误数 | 硬约束/软偏好极性误判 | 必要追问召回率 (`NL-03/07`) | 不必要追问误报数 | 需人工纠正次数 | 冻结求解器决策一致率 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **人工填表参照组（Human Ref）** | `0` | `0` | `4/4 (100%)` | `0` | `0` | **`10/10 (100%)`** |
| **规则解析基线（Rule Parser）** | `4` | `2` | `4/4 (100%)` | `3` | `6` | **`9/10 (90%)`** |
| **大模型解析组 v0（未注字段语义）** | `0` | `8` | `4/4 (100%)` | `9` | `8` | `6/10 (60%)` |
| **大模型解析组 v1（标准字段契约）** | **`0`** | **`0`** | **`4/4 (100%)`** | **`0`**\* | **`0`** | **`10/10 (100%)`** |

*\*注：在 `NL-03` 中大模型在 `missing_fields` 键名后附加了中文解释后缀（如 `"walkway_to_soffit_mm：请提供…"`），原始字符串集合匹配计为 2 处冗余，按字段键名规范化切分后实为 0 误报，真实缺项识别 100% 精准。*

**客观分析（含规则优势、大模型优势与工程教训）**：
1. **规则基线绝非稻草人**：在 `NL-01 ~ NL-08` 共 8 条相对规整的表达（含混合单位 `cm/mm/m/吨`、缺项追问 `NL-03/07`、`JT/T 1430` 1.5 m 净高违规 `NL-04` 及扁平钢箱梁 `NL-08`）上，规则解析器全部取得 `0` 错误并追平大模型，证明常规字段抽取并不必然需要大模型。
2. **大模型的真实差异化价值集中在非规整语序与语义极性反转**：
   - **`NL-09`（倒序口语）**：*“还是那座 28 米宽、18 米平底、3 米高的扁平钢箱梁，就算轨道还没装允许你们自己选轨距，净高 2.0 米、载重 15 kN”*——正则规则因数值前置漏抽全部 3 项尺寸，并把“轨距，净高 2.0 米”误抽成固定轨距 `2000 mm`，导致求解器错误返回 `INPUT_INCOMPLETE`；大模型 `0` 误差还原并正确触发 `INFEASIBLE_IN_TEMPLATE`。
   - **`NL-10`（约束让步语义）**：*“但减重目标可以让步”*——关键词规则命中“减重”并赋予相反极性 `lightweight`；大模型准确识别为 `waive_lightweight`。
3. **契约工程启示（v0 → v1）**：未对 `rail_mode ("fixed"|"free")` 补充中文工程定义时，大模型即使在开发题 `NL-01` 上也会保守反问“固定式还是自由式轨道”（一致率仅 `60%`）；按协议仅依据 `Dev-1` 补齐 JSON 字段语义文档后，全部 10 题一致率跃升至 **`100%`**。这直接证明：**大模型不是“黑箱魔法”，必须配合清晰的领域数据结构契约才能稳定释放语义理解优势。**

---

### 3.2 对照实验 2：仿真/几何反馈下的跨层故障归因与方案修正（预算 `≤ 3` 轮）

**控制变量**：从完全相同的 4 个不合格初始方案出发，接收完全相同的冲突报告，共享相同的 Q355B 可调参数空间（`N1∈[2..7], N2∈[3..7], chord∈{70x70x5..100x100x6}, web_t/col70_t∈{5,6}, waive_soft_mass_cap`）与 `≤ 3` 轮修复预算，且每一步均由**冻结二维求解器 + 真实 ANSYS 18.0** 判别真伪。脚本见 [run_ablation2_repair.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/run_ablation2_repair.py)，完整日志见 [ablation2_repair_results.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/ablation2_repair_results.json)。

| 测试案例（不合格初始方案） | 真实故障层级 | 规则修正基线（Rule Repair）轨迹与结果 | 大模型辅助修正（`gpt-6.1-sol`）轨迹与结果 |
| :--- | :---: | :--- | :--- |
| **`R1` 覆盖不足**<br/>`Test-1B` 自由布轨 `(5,6)`<br/>`web` 覆盖 `3465.6 > 3300 mm` | 总体布置层 | 轮 1 试加长斜臂 `(5,7)` 仍 `3465.5 mm` 且端塔悬空（**无效 1 次**）→ 轮 2 缩中跨 `(4,6)` **合格**<br/>（`2 轮 / 1 次 ANSYS / 0 越界`） | 轮 1 准确识别中跨过宽导致斜臂远离腹板，直接减 `N1: 5→4` 得 `(4,6)` **合格**<br/>（**`1 轮 / 1 次 ANSYS / 0 无效`**） |
| **`R2` 桥体碰撞**<br/>`Test-1A` 固定轨 4.2 m `(4,5)`<br/>翼缘撞穿 `-441.4 mm` | 总体布置层 | 轮 1 锁定 `N1=4`、增斜臂 `(4,6)` **合格**<br/>（`1 轮 / 1 次 ANSYS / 0 越界`） | 轮 1 锁定 `N1=4`、增斜臂 `(4,6)` **合格**<br/>（`1 轮 / 1 次 ANSYS / 0 越界`）——**与规则持平** |
| **`R3` 重载挠度超限**<br/>`Test-1B` 25 kN `(4,6)` 70×70×5<br/>ANSYS `24.90 > 20.97 mm` | **构件规格层** | 锁定 `(4,6)`，轮 1 升 `80×80×6` 实算 `21.49 mm` 仍超限（**浪费 1 次昂贵 ANSYS**）→ 轮 2 升 `80×100×6+w6` 实算 `18.99 mm` **合格**<br/>（`2 轮 / 2 次 ANSYS / 1 无效`） | 锁定 `(4,6)`，据 `18.8%` 刚度缺口一步到位升级 `80×100×6 + w6`，实算 `18.99 mm` **合格**<br/>（**`1 轮 / 1 次 ANSYS / 0 无效`**） |
| **`R4` `NL-10` 优先级权衡**<br/>`Test-1A` 固定 4.2 m + 25 kN + 原软目标 `≤5900 kg` + “减重可让步” | **构件规格层 + 软硬权衡** | 无法理解口语让步仍死守 `≤5900 kg`：轮 1 试 `80×80×5`（实算 `6051.5 kg` 且 `22.96 mm` 双失败）→ 轮 2 缩 `(4,5)` 撞桥 `-441 mm` → 轮 3 退回 `(4,6)` 仍超限 → **超预算失败 (`0/1`)**<br/>（`3 轮 / 2 次 ANSYS / 3 无效`） | 读取“轨道 4.2 m 绝不能改、减重目标可让步”，锁定 `(4,6)`、显式放宽质量软目标（`waive=true`）并升至 `80×100×6+w6`，实算 `18.99 mm` **合格**<br/>（**`1 轮 / 1 次 ANSYS / 0 无效`**） |

#### 消融 2 汇总指标对比

| 对照组 | 预算内可行恢复率 | 跨层首轮归因准确率 | 误改硬约束次数 | 总消耗轮次 | 真实 ANSYS 求解次数 | 无效重算次数 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **规则修正基线（Rule Repair）** | `3/4 (75.0%)` | `4/4 (100%)` | `0` | `8` | `6` | `5` |
| **大模型辅助修正（LLM-Assisted）** | **`4/4 (100.0%)`** | **`4/4 (100%)`** | **`0`** | **`4` (`-50%`)** | **`4` (`-33.3%`)** | **`0` (`5→0`)** |

---

## 四、可审计交付物索引（论文直接引用）

- **协议与冻结核心**：[benchmark_protocol.md](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/benchmark_protocol.md)、[envelope_solver.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/envelope_solver.py)、[frozen_blind_eval_results.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/frozen_blind_eval_results.json)、[envelope_3bridges_frozen.png](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/envelope_3bridges_frozen.png)
- **通用三维 CAD 实机模型**：[generate_car.py](file:///E:/SolidWorks_CAD_Workspace/models/generate_car.py)、盲选新构型 `(4, 6)` 沙箱 `E:\SolidWorks_CAD_Workspace\models\oem_test1_4_6\`
- **可变节数 APDL 与实算存档**：[build_parametric_apdl.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/build_parametric_apdl.py)、`E:\ANSYS_APDL_Workspace\runs\ch5_gateA_4_5\`、`ch5_gateB_4_6_15kN\`、`ch5_gateB_4_6_25kN\`、`ch5_gateB_4_6_25kN_up1\`、`ch5_gateB_4_6_25kN_up2\`、`ch5_gateB_3_4_15kN\`、`ch5_gateB_5_6_15kN\`、`ch5_ab2_cache\n4_n6_80x80x5_w5_c5_2500\`
- **单变量消融脚本、数据与总图**：[run_ablation1_parser.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/run_ablation1_parser.py)、[ablation1_parser_results.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/ablation1_parser_results.json)、[run_ablation2_repair.py](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/run_ablation2_repair.py)、[ablation2_repair_results.json](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/ablation2_repair_results.json)、[ch5_closed_loop_ablation_summary.png](file:///E:/反力架/反力架/三六重工v2/ThesisExperiments/Ch5_CrossSectionDesign/ch5_closed_loop_ablation_summary.png)
