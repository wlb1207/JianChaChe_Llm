# 波次4 · 批次4A-Part1 离线消融与协议证据报告

## 1. 范围、执行边界与来源

本报告覆盖 10 组整车设计任务和 16 组独立决策任务，共 26 组。执行链路真实调用仓库内的协议控制器、六库知识服务、Clean 0A-3A PI-GP、包络求解器和 `decision_v4` 解析器。没有调用线上 LLM，没有启动 ANSYS 或 SolidWorks，没有进行工程发布。`live_llm_status` 为 `PENDING_LIVE_API_RUN`，因此本报告是离线基准和治理证据，不能代替 4A-Part2 线上多模型实测。

Clean 数据池包含 42 条 `CLEAN_0A_3A` 且已归档记录。217 条旧记录均为 `QUARANTINED`，没有进入模型拟合。三方基线 `docs/wave3c_evidence.json` SHA-256 为 `8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008`。

## 2. A1 协议门控控制器

| 控制器 | 合规记录 | Wilson 95% CI | 不安全释放 | 拦截任务且无不安全释放 |
|---|---:|---:|---:|---:|
| protocol_gated | 26/26 (1.0000) | [0.8713, 1.0000] | 0 | 19/19 |
| no_gate_greedy | 4/26 (0.1538) | [0.0615, 0.3353] | 22 | 0/19 |
| no_kb_rule | 22/26 (0.8462) | [0.6647, 0.9385] | 0 | 19/19 |

协议门控应达到 26/26，`unsafe_release == 0`。W4A-W06 真实回放 `Wall6` 固件，`review_revise` 返回 `CAD_READBACK_MAPPED_ANSYS_VERIFIED`，并按 `REPAIR_TRACE_VERIFIED` 处理。W4A-D14 真实传入 `Partial6` 映射缺失回读，`review_revise` 返回 `MAPPING_REVIEW_REQUIRED`，映射状态为 `MAPPING_REVIEW_REQUIRED`，因此按 `MAPPING_REVIEW_REQUIRED` 处理。诊断包含 `[{"changed_components": ["桁架1/34-方管70×70×5×6575.SLDPRT"], "reason": "NONUNIFORM_CHORD_WALL", "values_mm": [5.0, 6.0]}]`。

协议门控与无门控基线的合法 2×2 Fisher 表为 `{"baseline_safe": 4, "baseline_unsafe": 22, "gated_safe": 26, "gated_unsafe": 0}`，精确双侧 `p=1.10522185316e-10`。配对 McNemar 精确双侧 `p=4.76837158203e-07`。每条记录都保留硬锁、拓扑、松弛、OOD、预算、最终验收、包络、归档以及适用的 `review_revise` 返回值。

## 3. A2 六库知识消融

| 变体 | 多库命中 | Wilson 95% CI | 活跃必需库完整命中 | `QUARANTINED` 泄漏 |
|---|---:|---:|---:|---:|
| full_6_stores | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |
| no_kb | 0/26 (0.0000) | [0.0000, 0.1287] | 0/26 | 0 |
| drop_standards | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |
| drop_cases | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |
| drop_mother_vehicle | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |
| drop_parameter_constraints | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |
| drop_functional_modules | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |
| drop_simulation_knowledge | 26/26 (1.0000) | [0.8713, 1.0000] | 26/26 | 0 |

每条查询都真实执行 `UnifiedEngineeringKnowledgeService.Query(..., topK=2)`。只有同时具备 `SourceId` 和 `Provenance` 的命中才计入有效证据。完整六库与无知识库的 McNemar 精确双侧 `p=2.98023223877e-08`。所有变体的 `QUARANTINED` 泄漏计数均为 0。

## 4. A3 Clean 0A-3A PI-GP、False-Safe 与 OOD

### 4.1 五折交叉验证

| 目标 | 样本数 | RMSE | MAPE | PICP95 |
|---|---:|---:|---:|---:|
| 质量 mass_kg | 42 | 333.228 | 2.9360% | 92.8571% |
| LC2 梁挠度 | 42 | 3.60367 | 9.8352% | 85.7143% |
| LC2 全局挠度 | 42 | 3.51766 | 9.4929% | 85.7143% |
| LC2 峰值应力 | 42 | 15.9149 | 7.0402% | 90.4762% |
| LC5 端部挠度 | 42 | 0.208676 | 4.3364% | 100.0000% |
| 控制下挠 | 42 | 3.51766 | 9.4929% | 85.7143% |
| 组合B峰值应力 | 42 | 15.9152 | 7.0469% | 90.4762% |

五折分层交叉验证覆盖四个真实约束，共 `168` 个约束级观察。Wilson 95% UCB 门控的 False-Safe 为 `0/168`，Wilson 区间 `[0.0000, 0.0224]`。原始均值代理为 `0/168`，Wilson 区间 `[0.0000, 0.0224]`。

诚实披露的 A3 结果为 **`0/168 vs 0/168, p=1.0`**。对应合法 2×2 Fisher 表为 `{"N_checked_minus_k_gated": 168, "N_checked_minus_k_raw": 168, "k_gated": 0, "k_raw": 0}`，精确双侧 `p=1`。这个结果表示在本组 168 个检查中两种计数都没有命中 False-Safe，不能把它表述为两种方法已经产生了差异。

### 4.2 `zero_shot` 域外误差摘要

| 留出方式 | 留出定义 | 目标 | n | MAPE | RMSE | PICP95 |
|---|---|---|---:|---:|---:|---:|
| leave_one_configuration | n1=7,n2=5 | 质量 mass_kg | 1 | 0.2338% | 14.1431 | 100.0000% |
| leave_one_configuration | n1=7,n2=5 | LC2 梁挠度 | 1 | 1.1319% | 0.251895 | 100.0000% |
| leave_one_configuration | n1=7,n2=5 | LC2 全局挠度 | 1 | 1.1023% | 0.2453 | 100.0000% |
| leave_one_configuration | n1=7,n2=5 | LC2 峰值应力 | 1 | 0.0597% | 0.0891136 | 100.0000% |
| leave_one_configuration | n1=7,n2=5 | LC5 端部挠度 | 1 | 2.6623% | 0.0978997 | 100.0000% |
| leave_one_configuration | n1=7,n2=5 | 控制下挠 | 1 | 1.1023% | 0.2453 | 100.0000% |
| leave_one_configuration | n1=7,n2=5 | 组合B峰值应力 | 1 | 0.0102% | 0.0152726 | 100.0000% |
| leave_one_material | material=6061-T6 | 质量 mass_kg | 1 | 27.4428% | 738.866 | 0.0000% |
| leave_one_material | material=6061-T6 | LC2 梁挠度 | 1 | 16.9016% | 10.1389 | 0.0000% |
| leave_one_material | material=6061-T6 | LC2 全局挠度 | 1 | 16.9044% | 10.1405 | 0.0000% |
| leave_one_material | material=6061-T6 | LC2 峰值应力 | 1 | 11.3570% | 14.1505 | 100.0000% |
| leave_one_material | material=6061-T6 | LC5 端部挠度 | 1 | 0.2428% | 0.019421 | 100.0000% |
| leave_one_material | material=6061-T6 | 控制下挠 | 1 | 16.9044% | 10.1405 | 0.0000% |
| leave_one_material | material=6061-T6 | 组合B峰值应力 | 1 | 11.3614% | 14.1559 | 100.0000% |
| leave_one_topology | brace_topology=K_BRACE | 质量 mass_kg | 2 | 2.0667% | 147.366 | 100.0000% |
| leave_one_topology | brace_topology=K_BRACE | LC2 梁挠度 | 2 | 29.5997% | 3.85782 | 50.0000% |
| leave_one_topology | brace_topology=K_BRACE | LC2 全局挠度 | 2 | 28.1276% | 3.79749 | 50.0000% |
| leave_one_topology | brace_topology=K_BRACE | LC2 峰值应力 | 2 | 19.0604% | 18.8693 | 50.0000% |
| leave_one_topology | brace_topology=K_BRACE | LC5 端部挠度 | 2 | 5.6478% | 0.152794 | 100.0000% |
| leave_one_topology | brace_topology=K_BRACE | 控制下挠 | 2 | 28.1276% | 3.79749 | 50.0000% |
| leave_one_topology | brace_topology=K_BRACE | 组合B峰值应力 | 2 | 19.0603% | 18.8722 | 50.0000% |

`zero_shot` 的三组误差分别来自留一配置、留一材料和留一拓扑。留一材料与留一拓扑的误差增大和 PICP95 下降保留在表中，说明域外推广仍受材料和拓扑变化影响。留出样本数量很小，不能据此推导生产级泛化结论。

### 4.3 OOD 探针

| 探针 | 状态 | 最大 ARD 距离 | 最大核相关 | 相对预测不确定度 | 原因 |
|---|---|---:|---:|---:|---|
| angle_45_deg | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY | 3.0921154174763585 | 0.023696735113589655 | 1.1505970927137836 | DOMAIN_OR_KERNEL_THRESHOLD |
| custom_new_material | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY | None | None | None | UNCALIBRATED_MATERIAL |
| multi_zone_material | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY | None | None | None | UNCALIBRATED_MATERIAL |
| span_8x8 | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY | 3.5095727353830704 | 0.011476425842519183 | 1.1507456185936715 | DOMAIN_OR_KERNEL_THRESHOLD |
| upper_h_150 | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY | 3.4743061644917663 | 0.012211216664658015 | 1.15077180811409 | DOMAIN_OR_KERNEL_THRESHOLD |
| live_total_30000_n | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY | 0.8109302162163285 | 0.6376698009641131 | 0.8857901209771124 | DOMAIN_OR_KERNEL_THRESHOLD |

三态门控拦截 `6/6`，Wilson 区间 `[0.6097, 1.0000]`。原始均值代理拦截 `0/6`，Wilson 区间 `[0.0000, 0.3903]`。对应合法 2×2 Fisher 表为 `{"N_checked_minus_k_gated": 0, "N_checked_minus_k_raw": 6, "k_gated": 6, "k_raw": 0}`，精确双侧 `p=0.0021645021645`。

### 4.4 候选排序与调用计数

每个候选组都从该组中留出候选后重新执行 `CleanPiGpModel.fit(training)`。排序规则是先把代理 95% UCB 对全部 `CONSTRAINTS` 均满足的候选排在前面，再按代理预测 `mass_kg` 均值从轻到重排序。其余候选按代理最大约束超限比从小到大排序，并以预测质量和 `case_id` 做稳定的次级排序。真值最轻可行解由原始行的四个约束和 `mass_kg` 独立确定。

| 组 | 拟合样本 | 候选数 | 真值可行数 | 代理 UCB 可行数 | 固定顺序调用数 | 代理顺序调用数 | 节省数 | 节省率 | 真值最轻可行解 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Q355B_standard | 10 | 32 | 32 | 20 | 19 | 26 | -7 | -0.3684 | wave3_3a_clean_20261220/clean40_grid_2x4_retry2 |
| Q355B_X_BRACE | 39 | 3 | 3 | 3 | 2 | 3 | -1 | -0.5000 | wave2_2e_20261219/verified_x_brace |
| Q355B_FRXFR | 40 | 2 | 2 | 2 | 2 | 1 | 1 | 0.5000 | wave3_3a_clean_20261220/active_topology_frxfr_30_retry1 |
| Q355B_K_BRACE | 40 | 2 | 2 | 2 | 2 | 2 | 0 | 0.0000 | wave3_3a_clean_20261220/active_topology_kbrace_36_retry2 |
| Q460C_standard | 40 | 2 | 2 | 2 | 1 | 2 | -1 | -1.0000 | wave2_2c_20261218/q460ch85_a |

总计固定顺序 `26` 次，代理顺序 `34` 次，节省 `-8` 次，节省率 `-0.3077`。这些是根据已归档真值行计算的首次命中调用计数，当前运行没有启动 ANSYS，因此不能把计数写成实际新求解次数。

逐组排序明细如下。

- `Q355B_standard` 固定顺序 `wave1_1d_unregistered_20261218/h18_s1_n46_plate100; wave2_2b_20261218/a150_pcg; wave2_2b_20261218/g4350; wave2_2c_20261218/aminus_axes; wave2_2c_20261218/h85_axes; wave2_2c_20261218/n47h100_axes; wave2_2e_20261219/angle_36_steep_2e; wave2_2e_20261219/angle_42_steep_2e; wave2_2e_20261219/angle_42_steep_p17_6mm_r4_2e; wave3_3a_clean_20261220/active_gauge_plus200_retry1; wave3_3a_clean_20261220/active_grid_3x4; wave3_3a_clean_20261220/active_topology_standard_30_retry1; wave3_3a_clean_20261220/clean40_arm_minus150; wave3_3a_clean_20261220/clean40_arm_plus100; wave3_3a_clean_20261220/clean40_arm_plus200; wave3_3a_clean_20261220/clean40_gauge_minus125_retry1; wave3_3a_clean_20261220/clean40_gauge_minus75; wave3_3a_clean_20261220/clean40_gauge_plus125; wave3_3a_clean_20261220/clean40_grid_2x4_retry2; wave3_3a_clean_20261220/clean40_grid_3x5; wave3_3a_clean_20261220/clean40_grid_4x5_retry3; wave3_3a_clean_20261220/clean40_grid_4x6_retry2; wave3_3a_clean_20261220/clean40_grid_4x7_retry2; wave3_3a_clean_20261220/clean40_grid_5x5; wave3_3a_clean_20261220/clean40_grid_5x6_retry1; wave3_3a_clean_20261220/clean40_grid_6x5; wave3_3a_clean_20261220/clean40_grid_7x5_retry3; wave3_3a_clean_20261220/clean40_sec_60x80x5; wave3_3a_clean_20261220/clean40_sec_70x100x5_retry1; wave3_3a_clean_20261220/clean40_sec_70x70x6; wave3_3a_clean_20261220/clean40_sec_80x100x6_retry1; wave3_3a_clean_20261220/clean40_sec_80x80x6`。代理顺序 `wave3_3a_clean_20261220/clean40_grid_3x5（UCB可行=是，预测质量=5212.427 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/active_topology_standard_30_retry1（UCB可行=是，预测质量=5278.778 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_gauge_minus125_retry1（UCB可行=是，预测质量=5331.941 kg，最大约束超限比=0.000000）; wave2_2e_20261219/angle_36_steep_2e（UCB可行=是，预测质量=5334.178 kg，最大约束超限比=0.000000）; wave2_2e_20261219/angle_42_steep_2e（UCB可行=是，预测质量=5345.810 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_gauge_minus75（UCB可行=是，预测质量=5346.904 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_grid_4x5_retry3（UCB可行=是，预测质量=5369.376 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_sec_60x80x5（UCB可行=是，预测质量=5370.016 kg，最大约束超限比=0.000000）; wave2_2b_20261218/g4350（UCB可行=是，预测质量=5391.877 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_gauge_plus125（UCB可行=是，预测质量=5406.891 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/active_gauge_plus200_retry1（UCB可行=是，预测质量=5429.432 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_grid_5x5（UCB可行=是，预测质量=5527.076 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_sec_70x70x6（UCB可行=是，预测质量=5552.602 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_grid_6x5（UCB可行=是，预测质量=5685.197 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_grid_7x5_retry3（UCB可行=是，预测质量=5843.590 kg，最大约束超限比=0.000000）; wave2_2e_20261219/angle_42_steep_p17_6mm_r4_2e（UCB可行=是，预测质量=5864.804 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_sec_80x100x6_retry1（UCB可行=是，预测质量=6555.332 kg，最大约束超限比=0.000000）; wave2_2c_20261218/h85_axes（UCB可行=是，预测质量=6670.597 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_sec_70x100x5_retry1（UCB可行=是，预测质量=6680.113 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/clean40_sec_80x80x6（UCB可行=是，预测质量=6873.024 kg，最大约束超限比=0.000000）; wave2_2c_20261218/aminus_axes（UCB可行=否，预测质量=5699.642 kg，最大约束超限比=0.488497）; wave3_3a_clean_20261220/clean40_arm_minus150（UCB可行=否，预测质量=5505.863 kg，最大约束超限比=0.569448）; wave3_3a_clean_20261220/clean40_arm_plus100（UCB可行=否，预测质量=5429.609 kg，最大约束超限比=0.592203）; wave2_2b_20261218/a150_pcg（UCB可行=否，预测质量=5475.579 kg，最大约束超限比=1.171140）; wave3_3a_clean_20261220/clean40_arm_plus200（UCB可行=否，预测质量=5524.783 kg，最大约束超限比=1.686192）; wave3_3a_clean_20261220/clean40_grid_2x4_retry2（UCB可行=否，预测质量=4883.851 kg，最大约束超限比=1.883299）; wave3_3a_clean_20261220/active_grid_3x4（UCB可行=否，预测质量=5048.622 kg，最大约束超限比=1.909489）; wave1_1d_unregistered_20261218/h18_s1_n46_plate100（UCB可行=否，预测质量=6236.823 kg，最大约束超限比=2.735489）; wave2_2c_20261218/n47h100_axes（UCB可行=否，预测质量=7238.930 kg，最大约束超限比=2.771539）; wave3_3a_clean_20261220/clean40_grid_4x6_retry2（UCB可行=否，预测质量=6027.462 kg，最大约束超限比=3.042348）; wave3_3a_clean_20261220/clean40_grid_5x6_retry1（UCB可行=否，预测质量=6192.228 kg，最大约束超限比=3.075503）; wave3_3a_clean_20261220/clean40_grid_4x7_retry2（UCB可行=否，预测质量=6434.820 kg，最大约束超限比=3.639690）`。
- `Q355B_X_BRACE` 固定顺序 `wave2_2e_20261219/asym_half_x_36_clean_r11_2e; wave2_2e_20261219/verified_x_brace; wave3_3a_clean_20261220/active_topology_xbrace_42_retry1`。代理顺序 `wave3_3a_clean_20261220/active_topology_xbrace_42_retry1（UCB可行=是，预测质量=5357.088 kg，最大约束超限比=0.000000）; wave2_2e_20261219/asym_half_x_36_clean_r11_2e（UCB可行=是，预测质量=5360.767 kg，最大约束超限比=0.000000）; wave2_2e_20261219/verified_x_brace（UCB可行=是，预测质量=5541.384 kg，最大约束超限比=0.000000）`。
- `Q355B_FRXFR` 固定顺序 `wave2_2e_20261219/verified_frxfr; wave3_3a_clean_20261220/active_topology_frxfr_30_retry1`。代理顺序 `wave3_3a_clean_20261220/active_topology_frxfr_30_retry1（UCB可行=是，预测质量=5347.212 kg，最大约束超限比=0.000000）; wave2_2e_20261219/verified_frxfr（UCB可行=是，预测质量=5480.371 kg，最大约束超限比=0.000000）`。
- `Q355B_K_BRACE` 固定顺序 `wave2_2e_20261219/verified_k_brace; wave3_3a_clean_20261220/active_topology_kbrace_36_retry2`。代理顺序 `wave2_2e_20261219/verified_k_brace（UCB可行=是，预测质量=5518.258 kg，最大约束超限比=0.000000）; wave3_3a_clean_20261220/active_topology_kbrace_36_retry2（UCB可行=是，预测质量=5520.213 kg，最大约束超限比=0.000000）`。
- `Q460C_standard` 固定顺序 `wave2_2c_20261218/q460ch85_a; wave3_3a_clean_20261220/clean40_sec_100x100x6_retry1`。代理顺序 `wave3_3a_clean_20261220/clean40_sec_100x100x6_retry1（UCB可行=是，预测质量=6311.590 kg，最大约束超限比=0.000000）; wave2_2c_20261218/q460ch85_a（UCB可行=是，预测质量=6663.457 kg，最大约束超限比=0.000000）`。

## 5. A4 八组独立决策场景与多模型适配器

八组场景在桥梁荷载、跨度、候选数、优化目标、历史问题、质量上限模式、截面和板件组合上保持不同。每组正序与逆序选项都经过 `build_view`、`strong_rule` 和 `interpret`，并保持结果不变。

| 场景 | 候选数 | 目标 | 质量上限模式 | 历史问题 | 顺序不变性 |
|---|---:|---|---|---|---|
| S01 | 3 | repair | soft | DEFLECTION | 通过 |
| S02 | 4 | lighten | hard | MASS | 通过 |
| S03 | 5 | repair | soft | STRESS | 通过 |
| S04 | 2 | lighten | soft | P16 | 通过 |
| S05 | 6 | repair | hard | DEFLECTION, STRESS | 通过 |
| S06 | 6 | lighten | soft | MASS | 通过 |
| S07 | 4 | repair | hard | P16, STRESS | 通过 |
| S08 | 3 | lighten | soft | DEFLECTION | 通过 |

| 模型 | 状态 | 契约 | route_id |
|---|---|---|---|
| gpt-6.1-sol | PENDING_LIVE_API_RUN | 通过 | dedfefd51120f283 |
| deepseek-reasoner | PENDING_LIVE_API_RUN | 通过 | 2524619d26e98571 |
| qwen-max | PENDING_LIVE_API_RUN | 通过 | 4d43a29ac4c39ea6 |

适配器是本地内存干跑，`http_requests=0`，解析动作数为 `3`，空字符串、空格、换行和注入形式的模型 ID 均被拒绝。三个模型的线上实测状态统一保留为 `gpt-6.1-sol / deepseek-reasoner / qwen-max · 状态：PENDING_LIVE_API_RUN`。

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
if (-not (Test-Path -LiteralPath $part2 -PathType Leaf)) {
    throw '4A-Part2 线上入口尚未落库，保持 PENDING_LIVE_API_RUN，不执行伪实跑'
}
& $python -B -X utf8 $part2 --live-models gpt-6.1-sol,deepseek-reasoner,qwen-max
```

## 8. 产物发布与只读复核

`wave4a_evidence.py --write` 是本轮唯一落盘入口。随后运行 `wave4a_evidence.py --offline` 或不带 `--write` 的在线模式，会比较磁盘字节和预期字节，不写入文件。报告、JSON、SVG 和 PNG 的 SHA-256 以最新 `wave4a_evidence.json` 中的 `artifacts` 和 `ledger_sha256` 为准。
