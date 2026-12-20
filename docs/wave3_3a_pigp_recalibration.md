# 波次 3A Clean 0A-3A PI-GP 重校准报告

## 3A Clean 0A-3A PI-GP 重校准

- 证据版本 `0A-3A`，基线 HEAD `0c66d00f95a0aa518bd96455701c2b86536b468d`
- Clean 唯一构型数 `42`，其中 3A 新增归档 `27`，主动学习已验证补点 `6`
- 所有入池记录均满足 `status=ARCHIVED`、`case_pending=0`、`max_force_error_n <= 0.01 N`、`max_moment_error_nmm <= 2.0 N·mm`，并且 `abs(global-beam) <= 5.0 mm`
- 历史 217 条样本全部 `QUARANTINED`，故障诊断目录和上轮失败目录保留在 E 盘原位，未进入 Clean 池
- 训练只使用结构指纹去重后的 Clean 0A-3A 40 mm 记录，`modal_f1=MODAL_NOT_RUN`，边界与 OOD 状态强制转 ANSYS

### plate100 局部 4 mm 壳网格敏感性

| P16 局部网格 mm | 质量 kg | LC2 梁 UY 最小值 mm | LC2 全局 UY 最小值 mm | LC2 峰值应力 MPa | LC5 端部 UY mm | P16 局部峰值 MPa |
|---:|---:|---:|---:|---:|---:|---:|
| 40 | 5455.7821 | -25.9576 | -25.9576 | 157.1595 | -3.1410 | 42.6946 |
| 25 | 5455.7821 | -25.9578 | -25.9578 | 157.1592 | -3.1410 | 38.0242 |
| 15 | 5455.7821 | -25.9584 | -25.9584 | 157.1591 | -3.1405 | 34.5095 |

P16 局部峰值由 40 mm 到 25 mm 变化 `-10.94%`，由 25 mm 到 15 mm 变化 `-9.24%`。全局响应与训练基线采用 40 mm 记录，25 mm 与 15 mm 作为独立网格敏感性证据。

### Round-0 与 Round-1 五折交叉验证

| 目标 | Round-0 RMSE | Round-1 RMSE | Round-0 MAPE | Round-1 MAPE | Round-0 PICP-95% | Round-1 PICP-95% |
|---|---:|---:|---:|---:|---:|---:|
| mass_kg | 376.3952 | 332.7931 | 3.41% | 2.91% | 91.67% | 92.86% |
| lc2_beam_uymin_mm | 3.0574 | 3.6046 | 7.46% | 9.91% | 86.11% | 85.71% |
| lc2_global_uymin_mm | 3.0060 | 3.5191 | 7.20% | 9.57% | 86.11% | 85.71% |
| lc2_peak_stress_mpa | 13.2613 | 15.9122 | 5.63% | 7.05% | 94.44% | 90.48% |
| lc5_uytip_mm | 0.2167 | 0.2065 | 3.95% | 4.37% | 100.00% | 100.00% |
| governing_down_mm | 3.0060 | 3.5191 | 7.20% | 9.57% | 86.11% | 85.71% |
| combo_b_peak_mpa | 13.2090 | 15.9130 | 5.62% | 7.06% | 94.44% | 90.48% |

Round-0 留出集 False-Safe `0/32`，Round-1 留出集 `0/32`。五折 Round-0 `0/144`，Round-1 `0/168`。

### 主动学习补点

| case_id | 排序分数 | OOD 状态 |
|---|---:|---|
| active_topology_xbrace_42 | 2.1704 | OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY |
| active_grid_3x4 | 2.0146 | BORDERLINE_ACTIVE_VERIFY_REQUIRED |
| active_gauge_plus200 | 1.9359 | BORDERLINE_ACTIVE_VERIFY_REQUIRED |
| active_topology_kbrace_36 | 1.7068 | BORDERLINE_ACTIVE_VERIFY_REQUIRED |
| active_topology_standard_30 | 1.4258 | BORDERLINE_ACTIVE_VERIFY_REQUIRED |
| active_topology_frxfr_30 | 1.3817 | BORDERLINE_ACTIVE_VERIFY_REQUIRED |

### 复现边界

- 证据 JSON SHA-256 `be8c8b0740c0b35771b8197c7a1bfbfa99234723434bca6ec5d3bf411749d1e0`
- Clean 数据集 SHA-256 `90b428a550fecea827d89870667275f92c0b6b8f690387b08713c4fd1097579f`
- 归档状态实测为 `wlb=true`、`pending=0`
- `engineering_release=false`、`cad_verified_domain=false`
