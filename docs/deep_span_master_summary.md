# 宽跨单层检查车研究证据总账

仅供方案筛查及论文复算，engineering_release = false。累计通过 23 批原生 ANSYS 18.0 复核，含 21 个整车锚点和 2 个局部子模型。9 个 STEP 车桥交体积均为零。8 幅图均提供 300 dpi PNG 和可编辑 SVG。

|阶段与封印|原生批次|STEP|实体|WLB 文件|单测|报告|
|---|---:|---:|---:|---:|---:|---|
|[P1 · 12adc3019625](deep_span_p1_evidence.json)|5|5|3370|7|15|[报告](deep_span_p1_report.md)|
|[P2 · 373b2533ca29](deep_span_p2_evidence.json)|10|2|2147|34|11|[报告](deep_span_p2_report.md)|
|[P3 · fa0d04373413](deep_span_p3_evidence.json)|4|1|1439|15|13|[报告](deep_span_p3_report.md)|
|[P4 · 完整封印见 sha256 字段](deep_span_p4_evidence.json)|4|1|1227|10|10|[报告](deep_span_p4_report.md)|
|合计|23|9|8183|66|49| |

P4 数值结果摘要为 aac30d1af4f981e54714162ca8ec0ce457126663dc25b2c4676b70d0974930ac。总账纳入最终封印，完整值保存在证据文件中。

## 按论文章节索引

- 第 2 章　统一节点、梁、板与轨道支承的几何输入，核对同源模型及车桥净空。碰撞检查只覆盖指定装配状态。
- 第 3 章　P1 以五个构型对照稀疏梁板模型与原生求解器，核查 3 640 项解析导数。P4 将整车六分量传至肩部。
- 第 4 章　P2 比较约束多目标搜索与工程锁定。P4 的敏度组平均 HV 高于随机组，桥级差异未达显著。
- 第 5 章　P3 引入语义约束、方案协商与跨会话记忆。P4 分层组优于固定型，未显示相对单用敏度的稳定优势。门控仍有一例负迁移。
- 第 6 章　34 m 协商条件下的名义与公差组合通过整体复核，局部补强使焊趾结构应力峰值降低 36.84%。该结果不构成疲劳寿命认证或业主批准。

## 图件和总装

- [fig_deep_span_p1_span_mechanics_and_stiffness_mass](fig_deep_span_p1_span_mechanics_and_stiffness_mass.png) · [SVG](fig_deep_span_p1_span_mechanics_and_stiffness_mass.svg)
- [fig_deep_span_p1_validation_and_sensitivity](fig_deep_span_p1_validation_and_sensitivity.png) · [SVG](fig_deep_span_p1_validation_and_sensitivity.svg)
- [fig_deep_span_p2_pareto_and_ablation](fig_deep_span_p2_pareto_and_ablation.png) · [SVG](fig_deep_span_p2_pareto_and_ablation.svg)
- [fig_deep_span_p2_residual_gp_and_robustness](fig_deep_span_p2_residual_gp_and_robustness.png) · [SVG](fig_deep_span_p2_residual_gp_and_robustness.svg)
- [fig_deep_span_p3_cross_span_evolution_and_phase_map](fig_deep_span_p3_cross_span_evolution_and_phase_map.png) · [SVG](fig_deep_span_p3_cross_span_evolution_and_phase_map.svg)
- [fig_deep_span_p3_llm_vs_nollm_and_negotiation](fig_deep_span_p3_llm_vs_nollm_and_negotiation.png) · [SVG](fig_deep_span_p3_llm_vs_nollm_and_negotiation.svg)
- [fig_deep_span_p4_four_arm_and_extrapolation](fig_deep_span_p4_four_arm_and_extrapolation.png) · [SVG](fig_deep_span_p4_four_arm_and_extrapolation.svg)
- [fig_deep_span_p4_flagship_e2e_and_submodel](fig_deep_span_p4_flagship_e2e_and_submodel.png) · [SVG](fig_deep_span_p4_flagship_e2e_and_submodel.svg)
- [deep_span_p1_DS_16_MOTHER](cad_step/deep_span_p1_DS_16_MOTHER.step)
- [deep_span_p1_DS_24_WIND_CHS](cad_step/deep_span_p1_DS_24_WIND_CHS.step)
- [deep_span_p1_DS_32_STAYED_VAR](cad_step/deep_span_p1_DS_32_STAYED_VAR.step)
- [deep_span_p1_DS_36_BOX_TRUSS](cad_step/deep_span_p1_DS_36_BOX_TRUSS.step)
- [deep_span_p1_DS_44_MULTIRAIL](cad_step/deep_span_p1_DS_44_MULTIRAIL.step)
- [deep_span_p2_DS_32_STAYED_VAR_knee](cad_step/deep_span_p2_DS_32_STAYED_VAR_knee.step)
- [deep_span_p2_DS_44_MULTIRAIL_knee](cad_step/deep_span_p2_DS_44_MULTIRAIL_knee.step)
- [deep_span_p3_H_WIDE_38_final](cad_step/deep_span_p3_H_WIDE_38_final.step)
- [deep_span_p4_FLAGSHIP_34M_final](cad_step/deep_span_p4_FLAGSHIP_34M_final.step)
