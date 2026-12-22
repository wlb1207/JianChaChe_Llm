# Wave 4C-1 ANSYS 11 步增量批跑报告

- study：`wave4_4c_clean_20261222`
- 历史基线：42 条，新增归档：14 条，尝试算例：16 项，总计：56 条
- 增量数据集 SHA-256：`1c7a5a99debc02eb15f4c3d4efd4c392dfc727b6aa2f27ae7b8c309bcdcf8e15`

## 验收结果

- 16 项 dry-run：通过，指纹唯一，历史碰撞 0。
- 归档审计：14/16 通过，已归档记录 `case_pending=0`，`case_unconfirmed=0`。
- PI-GP fit：通过，CV：`{"combo_b_peak_mpa": {"mape_pct": 7.022384377309615, "n": 56, "picp95_pct": 94.64285714285714, "rmse": 14.65766947440691}, "false_safe": {"checked": 224, "count": 0, "rate_pct": 0.0}, "governing_down_mm": {"mape_pct": 8.870791769530637, "n": 56, "picp95_pct": 89.28571428571429, "rmse": 3.2626345537628265}, "lc2_beam_uymin_mm": {"mape_pct": 9.225139506350231, "n": 56, "picp95_pct": 89.28571428571429, "rmse": 3.336602476059552}, "lc2_global_uymin_mm": {"mape_pct": 8.870791769530637, "n": 56, "picp95_pct": 89.28571428571429, "rmse": 3.2626345537628265}, "lc2_peak_stress_mpa": {"mape_pct": 7.0340434605877284, "n": 56, "picp95_pct": 94.64285714285714, "rmse": 14.682212517006043}, "lc5_uytip_mm": {"mape_pct": 4.429885780235293, "n": 56, "picp95_pct": 100.0, "rmse": 0.22008957806753718}, "mass_kg": {"mape_pct": 4.082510539565054, "n": 56, "picp95_pct": 94.64285714285714, "rmse": 455.64955029531734}}`
- 临界或近限样本：8，超限样本：5
- 材料计数：`{"6061-T6": 5, "Q355B": 47, "Q460C": 4}`
- 拓扑计数：`{"FRXFR": 3, "K_BRACE": 4, "X_BRACE": 4, "standard": 45}`

## 门架轨距兼容调整

h=100 的锁定 PORTAL_SOURCE_TSV 实测轨距为 4200 mm。原矩阵中的两个 n1=5 请求会要求 5250 mm，因此保留请求标签并按同材料、同截面、同高度的 n1=4 合法变体执行。两份被拒绝的输入目录已保留在 `_preflight_rejections`。

未归档项保留首跑与 sparse 目录，未进入 Clean 数据集。它们的残差和失败原因见 JSON `cases`。

## 16 项归档结果

| case_id | 实际 n1×n2 | 材料 | 拓扑 | mass_kg | lc2_global_uymin_mm | combo_b_peak_mpa | max_moment_error_nmm | 超限 | WLB |
|---|---:|---|---|---:|---:|---:|---:|---|---|
| `w4c_crit_3x7_70x70x5` | 3×7 | Q355B | standard | 6143.4954 | -47.3515 | 218.3342 | 1.119687 | 否 | ARCHIVED |
| `w4c_crit_4x7_arm200_70x70x5` | 4×7 | Q355B | standard | 6391.5622 | -47.7314 | 197.8339 | 1.849829 | 否 | ARCHIVED |
| `w4c_crit_4x7_60x60x5` | 4×7 | Q355B | standard | 6137.5657 | -49.5379 | 213.2319 | 2.286033 | 是 | NOT_ARCHIVED |
| `w4c_crit_4x6_60x60x5_arm200` | 4×6 | Q355B | standard | 5757.1811 | -40.8429 | 195.7903 | 1.273353 | 否 | ARCHIVED |
| `w4c_crit_2x6_70x70x5` | 2×6 | Q355B | standard | 5502.4433 | -43.5773 | 266.5604 | 9.614602 | 是 | NOT_ARCHIVED |
| `w4c_crit_2x5_60x60x5` | 2×5 | Q355B | standard | 4899.2030 | -35.6583 | 253.1846 | 0.751246 | 是 | ARCHIVED |
| `w4c_al_4x5_100x100x6` | 4×5 | 6061-T6 | standard | 2895.4443 | -51.4069 | 104.4297 | 1.173491 | 是 | ARCHIVED |
| `w4c_al_3x4_80x85x5` | 3×4 | 6061-T6 | standard | 2330.7359 | -46.8662 | 129.6615 | 0.771867 | 否 | ARCHIVED |
| `w4c_al_5x5_80x100x6` | 4×5 | 6061-T6 | standard | 2824.1452 | -53.8099 | 109.6006 | 1.680033 | 是 | ARCHIVED |
| `w4c_al_4x6_100x100x6` | 4×6 | 6061-T6 | standard | 3202.9102 | -68.5256 | 118.6132 | 1.630303 | 是 | ARCHIVED |
| `w4c_q460_4x6_70x70x5` | 4×6 | Q460C | standard | 5898.6891 | -34.6461 | 175.7962 | 1.809059 | 否 | ARCHIVED |
| `w4c_q460_5x6_80x100x6` | 4×6 | Q460C | standard | 6682.5375 | -28.2221 | 134.5529 | 1.041856 | 否 | ARCHIVED |
| `w4c_kbrace_4x5_ang42` | 4×5 | Q355B | K_BRACE | 5262.3149 | -11.0719 | 93.8962 | 1.352540 | 否 | ARCHIVED |
| `w4c_kbrace_4x5_ang30` | 4×5 | Q355B | K_BRACE | 5308.4178 | -14.3987 | 99.1683 | 0.562849 | 否 | ARCHIVED |
| `w4c_frxfr_4x5_ang36` | 4×5 | Q355B | FRXFR | 5271.0935 | -20.9944 | 139.4421 | 1.574123 | 否 | ARCHIVED |
| `w4c_xbrace_4x5_ang36` | 4×5 | Q355B | X_BRACE | 5379.2492 | -12.1737 | 98.4764 | 1.328270 | 否 | ARCHIVED |
