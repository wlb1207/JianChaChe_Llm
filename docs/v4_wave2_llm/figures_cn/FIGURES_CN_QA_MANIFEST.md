---
engineering_release: false
vendor_markers: []
reviewed: 2026-12-31
backend: python
figure_count: 6
panel_count: 18
width_mm: 180
raster_dpi: 600
alignment_tolerance_pt: 1.5
gutter_tolerance_pt: 1.5
minimum_required_pt: 5
gate_failures: 0
gate_warnings: 0
alignment_exemptions: 0
file_count: 71
---

# 桥梁检查车智能设计研究图件与质量核验清单

**6 幅图、18 个面板，24 项检查全部通过。** 六份源数据表共 2,096 行。图件用于论文与研究复核，不构成工程放行依据。各图中的观测值和统计量均源于仓库记录或基于记录的复算结果。

## 成品与数据下载

| 图 | 主题 | 排版文件 | 可编辑矢量 | 600 dpi 位图 | 源数据 | 核验记录 |
|---|---|---|---|---|---|---|
| 1 | 规范条款检索与裁决 | [PDF](fig01_norm_rag_arbitration.pdf) | [SVG](fig01_norm_rag_arbitration.svg) | [PNG](fig01_norm_rag_arbitration.png) | [CSV · 111 行](fig01_norm_rag_arbitration.source-data.csv) | [汇总](fig01_norm_rag_arbitration.qa.json) |
| 2 | 神经符号混合需求解析 | [PDF](fig02_suite_a_neurosymbolic.pdf) | [SVG](fig02_suite_a_neurosymbolic.svg) | [PNG](fig02_suite_a_neurosymbolic.png) | [CSV · 180 行](fig02_suite_a_neurosymbolic.source-data.csv) | [汇总](fig02_suite_a_neurosymbolic.qa.json) |
| 3 | 跨桥修复与因果记忆消融 | [PDF](fig03_cross10_causal_ablation.pdf) | [SVG](fig03_cross10_causal_ablation.svg) | [PNG](fig03_cross10_causal_ablation.png) | [CSV · 240 行](fig03_cross10_causal_ablation.source-data.csv) | [汇总](fig03_cross10_causal_ablation.qa.json) |
| 4 | 设计中途变更与重构 | [PDF](fig04_steering16_hot_reconfig.pdf) | [SVG](fig04_steering16_hot_reconfig.svg) | [PNG](fig04_steering16_hot_reconfig.png) | [CSV · 157 行](fig04_steering16_hot_reconfig.source-data.csv) | [汇总](fig04_steering16_hot_reconfig.qa.json) |
| 5 | 拼接法兰接触子模型复核 | [PDF](fig05_multifidelity_flange_submodel.pdf) | [SVG](fig05_multifidelity_flange_submodel.svg) | [PNG](fig05_multifidelity_flange_submodel.png) | [CSV · 67 行](fig05_multifidelity_flange_submodel.source-data.csv) | [汇总](fig05_multifidelity_flange_submodel.qa.json) |
| 6 | 三路二维出图与制造图样复用 | [PDF](fig06_3way_2d_drawing_benchmark.pdf) | [SVG](fig06_3way_2d_drawing_benchmark.svg) | [PNG](fig06_3way_2d_drawing_benchmark.png) | [CSV · 1,341 行](fig06_3way_2d_drawing_benchmark.source-data.csv) | [汇总](fig06_3way_2d_drawing_benchmark.qa.json) |

## 逐图审计结果

点击各检查列可查看原始报告。脚本列按通过、警告、失败顺序排列，字号列列出实测最小字号，碰撞列按失败、警告顺序排列。每图四项检查的退出状态均为 0。

| 图 | 尺寸（mm） | 像素 | 面板对齐 | 脚本校验 | PDF 字号 | 碰撞审计 | 核对叠图 |
|---|---:|---:|---|---|---|---|---|
| 1 | 180 × 123 | 4251 × 2905 | [通过](fig01_norm_rag_arbitration.alignment.json) | [21 / 0 / 0](fig01_norm_rag_arbitration.source-audit.json) | [通过 · 6.6 pt](fig01_norm_rag_arbitration.text-audit.json) | [通过 · 0 / 0](fig01_norm_rag_arbitration.collision-audit.json) | [对齐](fig01_norm_rag_arbitration.alignment.svg) · [碰撞](fig01_norm_rag_arbitration.collision-audit.pdf) |
| 2 | 180 × 123 | 4251 × 2905 | [通过](fig02_suite_a_neurosymbolic.alignment.json) | [21 / 0 / 0](fig02_suite_a_neurosymbolic.source-audit.json) | [通过 · 6.6 pt](fig02_suite_a_neurosymbolic.text-audit.json) | [通过 · 0 / 0](fig02_suite_a_neurosymbolic.collision-audit.json) | [对齐](fig02_suite_a_neurosymbolic.alignment.svg) · [碰撞](fig02_suite_a_neurosymbolic.collision-audit.pdf) |
| 3 | 180 × 123 | 4251 × 2905 | [通过](fig03_cross10_causal_ablation.alignment.json) | [21 / 0 / 0](fig03_cross10_causal_ablation.source-audit.json) | [通过 · 6.6 pt](fig03_cross10_causal_ablation.text-audit.json) | [通过 · 0 / 0](fig03_cross10_causal_ablation.collision-audit.json) | [对齐](fig03_cross10_causal_ablation.alignment.svg) · [碰撞](fig03_cross10_causal_ablation.collision-audit.pdf) |
| 4 | 180 × 124 | 4251 × 2929 | [通过](fig04_steering16_hot_reconfig.alignment.json) | [21 / 0 / 0](fig04_steering16_hot_reconfig.source-audit.json) | [通过 · 6.6 pt](fig04_steering16_hot_reconfig.text-audit.json) | [通过 · 0 / 0](fig04_steering16_hot_reconfig.collision-audit.json) | [对齐](fig04_steering16_hot_reconfig.alignment.svg) · [碰撞](fig04_steering16_hot_reconfig.collision-audit.pdf) |
| 5 | 180 × 117 | 4251 × 2763 | [通过](fig05_multifidelity_flange_submodel.alignment.json) | [21 / 0 / 0](fig05_multifidelity_flange_submodel.source-audit.json) | [通过 · 6.6 pt](fig05_multifidelity_flange_submodel.text-audit.json) | [通过 · 0 / 0](fig05_multifidelity_flange_submodel.collision-audit.json) | [对齐](fig05_multifidelity_flange_submodel.alignment.svg) · [碰撞](fig05_multifidelity_flange_submodel.collision-audit.pdf) |
| 6 | 180 × 116 | 4251 × 2740 | [通过](fig06_3way_2d_drawing_benchmark.alignment.json) | [21 / 0 / 0](fig06_3way_2d_drawing_benchmark.source-audit.json) | [通过 · 6.6 pt](fig06_3way_2d_drawing_benchmark.text-audit.json) | [通过 · 0 / 0](fig06_3way_2d_drawing_benchmark.collision-audit.json) | [对齐](fig06_3way_2d_drawing_benchmark.alignment.svg) · [碰撞](fig06_3way_2d_drawing_benchmark.collision-audit.pdf) |

共复核 568 个文本对象、3,089 个字符。下表列出各面板的数据行数，以及投影相交的文字框在另一方向上的最小净距。净距与页边距单位为 pt，页边距按四边最小值计算。

| 图 | a 面板 | b 面板 | c 面板 | a / b / c 数据行数 | 水平净距 | 垂直净距 | 页边距 |
|---|---|---|---|---:|---:|---:|---:|
| 1 | 逐域与总体配对 | 拦截、采纳及多跳命中 | 主控规则与腐蚀等级 | 80 / 4 / 27 | 7.01 | 1.82 | 10.00 |
| 2 | 五组四项通过率 | 非法放宽召回与 F1 | 逐题补救与漏拦 | 20 / 10 / 150 | 7.01 | 9.07 | 10.00 |
| 3 | 按桥首次可行轮次 | 修复率与首次可行计分 | 配对差值与精确检验 | 150 / 72 / 18 | 4.80 | 5.10 | 10.00 |
| 4 | 正确处理与冲突拦截 | 逐场景决策状态 | 质量、净距与候选筛选 | 13 / 48 / 96 | 7.01 | 4.21 | 10.00 |
| 5 | 分站利用率 | 逐栓增量与张开 | 接触、平衡与读回 | 8 / 30 / 29 | 4.14 | 5.21 | 10.00 |
| 6 | 五项出图质量 | 斜切补长与法兰图号 | 累计与单件时间 | 18 / 1310 / 13 | 4.90 | 7.74 | 10.00 |

## 可直接引用的中文图注

### 图 1｜结构化混合检索的条款命中率与规范裁决结果

**a**　18 套规范共含 99 条主控规则，每条规则对应 1 条单目标查询。相较于关键词匹配，结构化混合检索的首位命中率（R@1）由 90.91%（90/99）升至 98.99%（98/99），平均倒数排名（MRR）由 0.9529 升至 0.9949。按查询配对，倒数排名有 9 条上升、89 条不变、1 条下降。双侧精确威尔科克森符号秩检验得 p = 0.0195。**b**　非法放宽请求全部被拦截（59/59），合法加严请求全部获采纳（43/43），无误拦。12 条多跳查询中有 11 条同时满足逐跳命中与裁决值一致的要求。点和线段分别表示样本比例及威尔逊 95% 置信区间。**c**　原有与增补规范的主控规则数，以及项目采用的 ISO 12944 腐蚀等级与涂层干膜厚度下限的映射。

### 图 2｜神经符号混合方案的需求解析与违规放宽拦截

**a**　五组方案在同一组 30 道需求题上接受严格匹配、几何签名、规范仲裁及下游通过四项评价。甲、乙分别表示 gpt-6-astra 和 gpt-6.1-sol。混合组由大模型解析语义，再由本地确定性规则裁决。与纯规则组相比，混合甲组的严格匹配率由 76.7%（23/30）升至 90.0%（27/30），下游通过率由 90.0%（27/30）升至 96.7%（29/30）。**b**　4 道非法放宽题中，纯模型甲、乙分别拦截 3 道和 2 道，两混合组均拦截 4 道。线段表示比例的威尔逊 95% 置信区间，F1 为精确率与召回率的调和平均值。**c**　基础题与扩展题的逐题结果。加号表示经规范裁决补救后严格匹配，菱形表示已纠正漏拦但仍未严格匹配。

### 图 3｜相同评估预算下因果记忆对跨桥修复的影响

**a**　10 座桥的初始方案均未通过硬约束。每座桥的物理评估上限为 4 次，包含初始方案评估。矩阵从首次修复提议起计轮次。因果记忆组首轮修复 8 座，最终修复全部 10 座。**b**　修复率及威尔逊 95% 置信区间。首次可行计分取首次满足约束时的累计评估次数，未修复记 5 分，分数越低越好。因果记忆组平均为 2.30 分，无记忆反馈组和乱序记忆组分别为 3.40 和 3.90 分。**c**　按桥配对计算因果记忆组与各对照组的差值。实心圆为所检验的终点，空心方块为补充指标，线段表示配对自助法 95% 置信区间。三项预注册检验的霍尔姆校正 p 值依次为 0.0625、0.0625 和 0.0586，均未达到 0.05 的显著性水平。强规则与 NSGA-II 为探索性对照。

### 图 4｜设计中途变更的正确处理率、冲突拦截与重构结果

**a**　16 个变更场景中，神经符号混合组和单轮模型组均正确处理 16 个，仅编译器组正确处理 9 个（56.25%）。混合组相对仅编译器组的正确处理率提高 43.75 个百分点，双侧精确麦克尼马尔检验原始 p = 0.0156，霍尔姆校正后 p = 0.0313。线段表示威尔逊 95% 置信区间。**b**　S01–S08 为基础变更，S09–S16 涵盖口语、撤销和复合变更。三组均拦截全部 4 项危险请求或工装冲突，拦截后的无效评估次数均为 0。**c**　混合组完成重构的 12 个场景按结果合并列示，其中 10 个场景的质量下降，2 个保持不变。各场景变更前后的最小净距均为 50 mm。涉及右塔障碍物的 4 个场景均保留 230.29 mm 局部余量。条形表示合规候选数及已评估候选总数。

### 图 5｜加劲拼接法兰的利用率复核与受拉张开响应

**a**　采用 ANSYS 18.0 的 SHELL181 接触子模型复核后，M1 受压控制站 P01083 和受拉控制站 P01101、P01065 的利用率分别由 1.094、1.072、1.071 降至 0.683、0.572、0.571，均低于限值 U = 1.0。C02 控制站 P00710 保留简化值 0.893。**b**　以装配预紧状态为基准，给出四根螺栓的轴力增量与加载后的法兰峰值张开量。两处受拉站在工作及 105% 试验荷载下的峰值张开量约为 0.30 mm，单栓最大正增量为 7.6–7.9 kN。受压站最大正增量为 0 kN。**c**　6 个拼接工况的最大接触穿透、力残差及力矩残差均低于相应限值。4 个受拉工况的轴力二进制读回最大差值为 0 N。现有记录不足以判定网格收敛，M1 仍有 7 个拼接站待核。

### 图 6｜三路二维出图的质量比较与整车制造图样复用

**a**　对 30 种零件和 2 套子装配比较外部 STEP、SolidWorks 原生关联和 V4.1 语义制造包三路出图结果。原生关联的零件尺寸完整率为 108/108，计入子装配后为 108/114，物料清单（BOM）属性一致率为 32/32。语义制造包的数控（CNC）净图纯净度为 8/8，其余两路均为 0/8。**b**　按整车制造清单计算，M1 和 C02 斜切杆件的最大毛坯补长分别为 109.86 mm 和 132.85 mm。按制造内容归并后，两车分别有 56 件和 48 件法兰，各需 4 种独立图样。**c**　逐图累计耗时采用对数坐标，均值按各路实际计时件数计算。原生关联整批计时和两台整车制造包的导出耗时另列。各路计时环节不同，不能据此直接估计端到端加速比。

## 统计口径与适用范围

### 规范检索与需求解析

- **图 1**　汇总指标按查询加权。符号秩检验使用逐题倒数排名差，剔除 89 个零差，等绝对差取平均秩，枚举 10 对非零差的符号组合，统计量为 5，精确 p = 0.01953125。该 p 值对应倒数排名检验。GB/T 3811 的首位命中率从 16/16 降至 15/16，图中保留了这一下降。
- **规范裁决**　加严采纳率与特异度共用 43 个请求。多跳成功要求每一跳的目标规则均进入前三位，且全部裁决值与预期一致。12 次离线复核所得的裁决摘要与封存记录逐条相符。C2、C3 对应内陆 240 μm，C4 对应工业 280 μm，C5、C5-I、C5-M 和 CX 对应沿海 320 μm。这是本项目的筛查映射，不能将这些厚度直接归为 ISO 12944 的通用规定。
- **图 2**　五组共 150 个题目与方案组合，统计单位为 30 道题。两个模型各有 30 条已核验记录。第 01–18 题为基础题，其中第 04–06 题包含多轮撤回。第 19–22 题考查口语化多轮否定，第 23–26 题考查违规放宽，第 27–30 题考查加严和腐蚀等级。混合甲在第 25 题、混合乙在第 25 和 26 题仅纠正漏拦。四项通过率与召回率采用二项比例区间，F1 仅报告点估计。混合甲组与纯规则组在严格匹配、下游通过和非法放宽拦截三项比较中的校正 p 值均为 1.0，图中差异按样本结果描述。

### 跨桥消融与中途变更

**图 3**　各组按同一批桥配对。已核对预注册文件中的 10 座桥，初始方案与几何参数逐座一致。10 座桥跨度为 26.0–46.0 m，每座桥的候选池含 12 种动作。每桥评估上限均为 4 次，单次提议组只用 2 次，其余各组各用 4 次。总共记录 220 次评估。矩阵中的第 1 轮修复对应计分 2，计分包含初始评估。因果记忆组修复率为 10/10，无记忆反馈组 7/10，乱序记忆组 6/10，单次提议组 5/10，强规则组 6/10，NSGA-II 组 7/10。

| 比较 | 所检验的终点 | 配对差值［95% 区间］ | 双侧精确检验 | 原始 p | 霍尔姆校正 p |
|---|---|---:|---|---:|---:|
| H1 对单次提议 | 修复率 | +50［20，80］个百分点 | 麦克尼马尔 | 0.0625 | 0.0625 |
| H2 对无记忆反馈 | 首次可行计分 | −1.10［−1.80，−0.40］分 | 威尔科克森符号秩 | 0.03125 | 0.0625 |
| H3 对乱序记忆 | 首次可行计分 | −1.60［−2.40，−0.80］分 | 威尔科克森符号秩 | 0.01953125 | 0.05859375 |
| 探索性对强规则 | 首次可行计分 | −1.70［−2.40，−1.00］分 | 威尔科克森符号秩 | 0.0078125 | — |
| 探索性对 NSGA-II | 首次可行计分 | −1.20［−1.80，−0.60］分 | 威尔科克森符号秩 | 0.0078125 | — |

差值均为因果记忆组减对照组。修复率差为正、计分差为负表示因果记忆组的观测结果更优。区间来自按桥配对的百分位自助法，重复 20 000 次，种子 20261231。用逐桥数据复算 5 个对照的两项区间，10 个区间均与原始记录一致。区间未作多重校正。横线表示探索性比较未纳入三项主检验的校正范围。图中 p 值取四位小数，显著性判定使用未舍入值。

**图 4**　16 个场景在 28.6 m 和 31.6 m 两种桥跨上形成 48 条已核验记录。混合组与仅编译器组的不一致配对为 7 比 0，精确 p = 0.015625，两项比较经霍尔姆校正后该值为 0.03125。混合组和单轮模型组共享全部 16 个首轮回复，额外反馈为 0 轮，校正 p = 1。三组均在 S04、S12 拦截危险请求，在 S05、S13 识别工装冲突。12 个成功场景按相同结果归并为 5 行，其中 2 个场景减重 603.2 kg，8 个减重 435.0 kg。全局最小净距与右塔局部余量分别统计。右塔余量等于可用净距 470.29 mm 减所需净距 240 mm。合规候选数只描述本轮筛选结果，未推断连续迭代的收敛轨迹。

### 法兰复核与二维出图

**图 5**　按工作荷载和 105% 试验荷载分列两处受拉站。第 1、2 栓和第 3、4 栓采用不同横轴范围，栓号按各站原记录中的顺序排列。增量为加载步轴力减装配预紧步轴力，包含连接受力的多种作用，不能单独解释为纯撬力。受压站保留微小负增量，加载后的最大张开量约为 0.004 mm。C02 控制站虽有复核记录，其简化利用率低于限值，保留原值。

接触与平衡校核覆盖原始两处拼接工况和新增四处受拉工况。六个工况中的最大接触穿透为 0.001659 mm，最大力残差为 2.63 × 10⁻⁶%，最大力矩残差为 0.0331%。0.01 mm 与 1% 为试验方案的校核限值，按同目录报告核对，仅用作判据文字。受拉工况的 0 N 指 RST 二进制轴力与命令流文本结果的最大绝对差。壳单元数 20 530–21 586 来自不同模型，不能充当同一模型的网格加密序列。三个站的利用率复核通过不代表整车通过。

**图 6**　比例按各指标的可评价对象计算。图面无重叠率等于 1 减去有文字或视图重叠的比例。制造包有 7 项缺图，相关对象没有计入该项分母。不同组的评估覆盖范围和计时范围见下表。

| 路径 | 几何保真 | 尺寸完整 | 图面无重叠 | BOM 属性一致 | CNC 净图纯净 | 逐图累计（s） | 计时件数 | 平均（s/件） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 外部 STEP | 30/30 | 76/114 | 32/32 | 0/32 | 0/8 | 412.188749 | 32 | 12.88 |
| 原生关联 | 25/27 | 108/114 | 32/32 | 32/32 | 0/8 | 415.463003 | 32 | 12.98 |
| 语义制造包 | 24/32 | 51/114 | 25/25 | 30/32 | 8/8 | 0.061390 | 25 | 0.00246 |

整车补长与法兰图样数超出 32 项抽样表的覆盖范围。用已封存的两份整车规格在内存中重建制造清单，逐一核对基准中的修订清单、制造包和一致性审计三项 SHA-256，两车共 6 项均匹配。两车各核验 15 种抽样零件。按 522 件和 416 件斜切实例分别取锯切毛坯长与轴线长之差的最大值。法兰按制造内容对应的唯一图号计数，图样复用不减少实体件数。

原生关联的整批时间为 428.956664 s，启动和重开检查单列。制造包逐件时间不分摊共享表格、磁盘写入及整包校验。两台整车完整制造包的导出时间合计 39.117714 s。外部基线仅有逐件累计时间，未提供单独的整批时间。三路比较均为描述性结果。

## 来源与源数据路径

下列路径均相对仓库根目录。每图的 CSV 以字段名称或计算式标记数据来源。辅助索引用于核实样本与清单的一致性。

### 图 1　规范条款检索与裁决

- 检索和裁决基准　[`docs/v4_norms/v4_rag_benchmark_results.json`](../../../docs/v4_norms/v4_rag_benchmark_results.json)
- 涂层干膜厚度规则　[`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_COATING_TOLERANCE_JTT_722_1804_19804.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_COATING_TOLERANCE_JTT_722_1804_19804.json)
- 18 套规范索引　[`docs/v4_norms/v4_18_standards_catalog.json`](../../../docs/v4_norms/v4_18_standards_catalog.json)
- 源数据　[`docs/v4_wave2_llm/figures_cn/fig01_norm_rag_arbitration.source-data.csv`](fig01_norm_rag_arbitration.source-data.csv)

### 图 2　神经符号混合需求解析

- 需求解析与裁决结果　[`ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v43_suite_a_neurosymbolic_summary.json`](../../../ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v43_suite_a_neurosymbolic_summary.json)
- 源数据　[`docs/v4_wave2_llm/figures_cn/fig02_suite_a_neurosymbolic.source-data.csv`](fig02_suite_a_neurosymbolic.source-data.csv)

### 图 3　跨桥修复与因果记忆消融

- 10 座桥的配对试验　[`docs/v4_wave2_llm/v43_cross10/v43_cross10_results.json`](../../../docs/v4_wave2_llm/v43_cross10/v43_cross10_results.json)
- 预注册设计复核　[`docs/v4_wave2_llm/v43_cross10/v43_cross10_preregistration.json`](../../../docs/v4_wave2_llm/v43_cross10/v43_cross10_preregistration.json)
- 源数据　[`docs/v4_wave2_llm/figures_cn/fig03_cross10_causal_ablation.source-data.csv`](fig03_cross10_causal_ablation.source-data.csv)

### 图 4　设计中途变更与重构

- 16 个场景的变更记录　[`docs/v4_wave2_llm/v43_steering16/v43_steering16_results.json`](../../../docs/v4_wave2_llm/v43_steering16/v43_steering16_results.json)
- 源数据　[`docs/v4_wave2_llm/figures_cn/fig04_steering16_hot_reconfig.source-data.csv`](fig04_steering16_hot_reconfig.source-data.csv)

### 图 5　拼接法兰接触子模型复核

- 原始拼接站及复核记录　[`docs/v4_flagships/submodel_v4/v41_multi_fidelity_factory_checks.json`](../../../docs/v4_flagships/submodel_v4/v41_multi_fidelity_factory_checks.json)
- 受拉拼接站与合并复核结果　[`docs/v4_flagships/submodel_v4/tensile_splice/m1_tensile_splice_evidence.json`](../../../docs/v4_flagships/submodel_v4/tensile_splice/m1_tensile_splice_evidence.json)
- 试验方案及限值文字核对　[`docs/v4_flagships/submodel_v4/tensile_splice/m1_tensile_splice_report.md`](../../../docs/v4_flagships/submodel_v4/tensile_splice/m1_tensile_splice_report.md)
- 源数据　[`docs/v4_wave2_llm/figures_cn/fig05_multifidelity_flange_submodel.source-data.csv`](fig05_multifidelity_flange_submodel.source-data.csv)

### 图 6　三路二维出图与制造图样复用

- 三路二维出图基准　[`ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.json`](../../../ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.json)
- 整车规格摘要索引　[`docs/v4_flagships/v4_flagships_evidence.json`](../../../docs/v4_flagships/v4_flagships_evidence.json)
- M1 整车规格　[`docs/v4_flagships/fish_m2.json`](../../../docs/v4_flagships/fish_m2.json)
- C02 整车规格　[`docs/v4_flagships/custom_m2.json`](../../../docs/v4_flagships/custom_m2.json)
- 计时范围说明　[`ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.md`](../../../ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.md)
- 源数据　[`docs/v4_wave2_llm/figures_cn/fig06_3way_2d_drawing_benchmark.source-data.csv`](fig06_3way_2d_drawing_benchmark.source-data.csv)

<details>
<summary>图 1 规范裁决复核所用的 18 份规则文件及 3 份扩展文件</summary>

规范目录与基准中的摘要按 LF 换行核验。规则文件逐份核对原始字节或 LF 规范化摘要，图 1 的核验记录另存本地原始字节的 SHA-256。

- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_BRIDGE_LOAD_WIND_JTG_D60_3360.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_BRIDGE_LOAD_WIND_JTG_D60_3360.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_COATING_TOLERANCE_JTT_722_1804_19804.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_COATING_TOLERANCE_JTT_722_1804_19804.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_ELECTRICAL_SAFETY_GB_T_5226_1_4208.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_ELECTRICAL_SAFETY_GB_T_5226_1_4208.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_FASTENERS_GB_T_1231_3632_3098.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_FASTENERS_GB_T_1231_3632_3098.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_GB_1589_2016.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_GB_1589_2016.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_GB_4053_1_2009.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_GB_4053_1_2009.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_GB_4053_3_2009.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_GB_4053_3_2009.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_JTG_D81_2017_JTT_646.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_JTG_D81_2017_JTT_646.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_SECTIONS_GB_T_11263_6892_YBT_4001_3618.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_SECTIONS_GB_T_11263_6892_YBT_4001_3618.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/extensions/GB_50017_2017.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/extensions/GB_50017_2017.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/extensions/GB_50661_2011.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/extensions/GB_50661_2011.json)
- [`IntelligentDesignEngine/deep_span/v4_norms/kb_v4/extensions/JT_T_1430_2022.json`](../../../IntelligentDesignEngine/deep_span/v4_norms/kb_v4/extensions/JT_T_1430_2022.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_4053_2_2009/gb_4053_2_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_4053_2_2009/gb_4053_2_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_50017_2017/gb_50017_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_50017_2017/gb_50017_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_50429_2007/gb_50429_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_50429_2007/gb_50429_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_50661_2011/gb_50661_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_50661_2011/gb_50661_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_T_1591_2018/gb_t_1591_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_T_1591_2018/gb_t_1591_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_T_3811_2008/gb_t_3811_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_T_3811_2008/gb_t_3811_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_T_6728_2025/gb_t_6728_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_T_6728_2025/gb_t_6728_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/GB_T_DRAWING_SPEC/gb_t_drawing_spec_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/GB_T_DRAWING_SPEC/gb_t_drawing_spec_key_rules.json)
- [`LlmWpfPrototype/KnowledgeBase/JT_T_1430_2022/jt_t_1430_key_rules.json`](../../../LlmWpfPrototype/KnowledgeBase/JT_T_1430_2022/jt_t_1430_key_rules.json)

</details>

## 复核方法

- **版面**　制图时先检查三个面板的实际矩形和字母锚点，再写出成品。边界与间距容差均为 1.5 pt，强制要求面板字母，启用严格模式。各图三个面板均参与检查，没有排除项。图 1 至图 6 的相邻面板间距依次为 17、17、16、14、18、18 pt，各图内部间距差均小于 0.001 pt。小写粗体字母为 9 pt，锚点位于面板左上角正下方 5.5 pt。无裁边缩放。
- **字体**　正文、刻度与分面标题为 6.6–8 pt，中文采用微软雅黑。PDF 嵌入字体，SVG 保留可编辑文本。图 5 的科学计数法使用支持上标字形的备用字体。跨设备排版以 PDF 为准，SVG 的实际显示取决于本机可用字体。
- **审计**　每次生成均对共用绘图脚本单独执行源代码预检。每张 PDF 均按 5 pt 下限核验实际字号，并执行文字间碰撞、文字与线条相交、页面裁切检查。无发现时用同一审计工具的叠图函数写出无标注副本，逐页以 144 dpi 核实其与原图像素相同。图 1 的总体行有一处完整包含文字的浅色底纹，审计未将其列为冲突。
- **附加检查**　独立复查启用了严格模式，并另以文字内缩 0 pt、最小重叠比例 1%、裁切容差 0 pt 重查，6 张 PDF 均无发现。逐个核对 PDF 文字框属于唯一面板，PDF 与 SVG 的文字序列一致，无缺失字形。PNG 的像素与内存中的同尺寸无损样张相同。已复看彩色、灰度和可编辑矢量输出。
- **数据**　CSV 采用带字节序标记的 UTF-8 长表，每行包含面板、对象、组别、指标、数值、单位、可用的分子分母及区间、仓库相对路径、字段或计算方法。比例以 0–1 保存，百分数轴按百分比显示。图 3 未修复的首次轮次为空，其计分保存在独立行。空白不作零值处理。图中数值仅在显示时舍入。
- **离线复核**　复用已封存的试验记录。未请求在线模型，未启动求解器、原生建模软件或几何内核。图 6 的制造清单复核在隔离的只读 Python 进程中执行，禁止外部程序、网络和文件写入，未启用求解结果读取接口。脚本只在本目录生成图件、数据表和审计文件，运行期间的缓存随进程清理。

### 复现命令

从仓库根目录使用指定解释器运行。省略图号生成六图，末尾追加空格分隔的图号可单独重建。每张图的 `.qa.json` 含输入、脚本与输出文件的 SHA-256，以及检查结果和统计口径。本文记录本次核验快照。

```powershell
& 'E:\python3.12.0\python.exe' -B -X utf8 .\docs\v4_wave2_llm\figures_cn\plot_figures_cn.py
```

| 脚本 | 用途 |
|---|---|
| [plot_figures_cn.py](plot_figures_cn.py) | 统一版面、绘制六图、先检查对齐再导出 |
| [figure_sources.py](figure_sources.py) | 核验分母、区间、精确检验与逐条记录，输出 CSV |
| [replay_manufacturing.py](replay_manufacturing.py) | 在内存中复核整车制造清单、图号、补长与校验摘要 |
| [figure_audit.py](figure_audit.py) | 执行脚本、文字、碰撞检查，核对成品尺寸、字体、边距与摘要 |

运行环境为 Python 3.12.0、Matplotlib 3.11.2 和 PyMuPDF 1.27.2.3。仓库提供的 `find_vendor_markers()` 对成品文本及交付文件的扫描结果为空。

## 交付文件全表

目录 `docs/v4_wave2_llm/figures_cn/` 下共 71 个文件，含本清单、4 个 Python 脚本及每图 11 个文件。以下按文件名排序。

```text
FIGURES_CN_QA_MANIFEST.md
fig01_norm_rag_arbitration.alignment.json
fig01_norm_rag_arbitration.alignment.svg
fig01_norm_rag_arbitration.collision-audit.json
fig01_norm_rag_arbitration.collision-audit.pdf
fig01_norm_rag_arbitration.pdf
fig01_norm_rag_arbitration.png
fig01_norm_rag_arbitration.qa.json
fig01_norm_rag_arbitration.source-audit.json
fig01_norm_rag_arbitration.source-data.csv
fig01_norm_rag_arbitration.svg
fig01_norm_rag_arbitration.text-audit.json
fig02_suite_a_neurosymbolic.alignment.json
fig02_suite_a_neurosymbolic.alignment.svg
fig02_suite_a_neurosymbolic.collision-audit.json
fig02_suite_a_neurosymbolic.collision-audit.pdf
fig02_suite_a_neurosymbolic.pdf
fig02_suite_a_neurosymbolic.png
fig02_suite_a_neurosymbolic.qa.json
fig02_suite_a_neurosymbolic.source-audit.json
fig02_suite_a_neurosymbolic.source-data.csv
fig02_suite_a_neurosymbolic.svg
fig02_suite_a_neurosymbolic.text-audit.json
fig03_cross10_causal_ablation.alignment.json
fig03_cross10_causal_ablation.alignment.svg
fig03_cross10_causal_ablation.collision-audit.json
fig03_cross10_causal_ablation.collision-audit.pdf
fig03_cross10_causal_ablation.pdf
fig03_cross10_causal_ablation.png
fig03_cross10_causal_ablation.qa.json
fig03_cross10_causal_ablation.source-audit.json
fig03_cross10_causal_ablation.source-data.csv
fig03_cross10_causal_ablation.svg
fig03_cross10_causal_ablation.text-audit.json
fig04_steering16_hot_reconfig.alignment.json
fig04_steering16_hot_reconfig.alignment.svg
fig04_steering16_hot_reconfig.collision-audit.json
fig04_steering16_hot_reconfig.collision-audit.pdf
fig04_steering16_hot_reconfig.pdf
fig04_steering16_hot_reconfig.png
fig04_steering16_hot_reconfig.qa.json
fig04_steering16_hot_reconfig.source-audit.json
fig04_steering16_hot_reconfig.source-data.csv
fig04_steering16_hot_reconfig.svg
fig04_steering16_hot_reconfig.text-audit.json
fig05_multifidelity_flange_submodel.alignment.json
fig05_multifidelity_flange_submodel.alignment.svg
fig05_multifidelity_flange_submodel.collision-audit.json
fig05_multifidelity_flange_submodel.collision-audit.pdf
fig05_multifidelity_flange_submodel.pdf
fig05_multifidelity_flange_submodel.png
fig05_multifidelity_flange_submodel.qa.json
fig05_multifidelity_flange_submodel.source-audit.json
fig05_multifidelity_flange_submodel.source-data.csv
fig05_multifidelity_flange_submodel.svg
fig05_multifidelity_flange_submodel.text-audit.json
fig06_3way_2d_drawing_benchmark.alignment.json
fig06_3way_2d_drawing_benchmark.alignment.svg
fig06_3way_2d_drawing_benchmark.collision-audit.json
fig06_3way_2d_drawing_benchmark.collision-audit.pdf
fig06_3way_2d_drawing_benchmark.pdf
fig06_3way_2d_drawing_benchmark.png
fig06_3way_2d_drawing_benchmark.qa.json
fig06_3way_2d_drawing_benchmark.source-audit.json
fig06_3way_2d_drawing_benchmark.source-data.csv
fig06_3way_2d_drawing_benchmark.svg
fig06_3way_2d_drawing_benchmark.text-audit.json
figure_audit.py
figure_sources.py
plot_figures_cn.py
replay_manufacturing.py
```
