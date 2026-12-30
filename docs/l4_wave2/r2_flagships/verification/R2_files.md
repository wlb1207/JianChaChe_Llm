# Track A 交付与变更清单

批次 `r2r3`　·　基线 `b787360`　·　`engineering_release: false`

本页按授权目录与基线比较。只计本批变更，未动其他通道的文件。历史试算只用于说明选型和模型复核。

[复核报告](../R2_report.md) · [两车视图](../R2_inspection.html) · [钢管尺寸与圆角对质量的影响](../section_readback.md) · [原生证据](../r2_flagships_evidence.json) · [四套回归](../pytest.xml) · [离线复核回执](offline.json)

## SolidWorks 2018 文件

[原生文件逐项清单](native_files.csv)列出 45 份装配、802 份零件、2 份材料库、2 份 STEP 和 20 张原生 PNG，共 871 份。每项附字节数、绝对路径及 SHA-256。

打开总装时请保留相应车型的完整目录结构，包括 parts、subassemblies 与材料库。共用的 363 份几何模板以独立文件复制到新批次。所有模型文件均从新目录校验。

独立零件文件按名称与内容识别，装配实例按层级路径计数。复开警告 32 的 39 份文件均为子装配。4 份顶层总装的打开警告均为 0。

### C02_DEEP_TWIN_OBS_38M

- 纯车总装　`E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\C02_DEEP_TWIN_OBS_38M.SLDASM`
- 车桥总装　`E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\C02_DEEP_TWIN_OBS_38M_BridgeScene.SLDASM`
- 纯车 STEP　`E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\C02_DEEP_TWIN_OBS_38M.STEP`
- OCCT 对照 STEP　`E:\SolidWorks_CAD_Workspace\exports\r2_flagships\occt\C02_DEEP_TWIN_OBS_38M_77a6427fa8ca\C02_DEEP_TWIN_OBS_38M.step`

### M1_L3_FISHBELLY_35_4M

- 纯车总装　`E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\M1_L3_FISHBELLY_35_4M.SLDASM`
- 车桥总装　`E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\M1_L3_FISHBELLY_35_4M_BridgeScene.SLDASM`
- 纯车 STEP　`E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\M1_L3_FISHBELLY_35_4M.STEP`
- OCCT 对照 STEP　`E:\SolidWorks_CAD_Workspace\exports\r2_flagships\occt\M1_L3_FISHBELLY_35_4M_911f5e5bbf97\M1_L3_FISHBELLY_35_4M.step`

## 20 张原生视口图

图号链接打开仓库内的无损副本。最右列给出 E 盘原生导出目录下的 PNG 路径。两份文件 SHA-256 一致。

| 车型 | 图号 | 像素 | PNG 绝对路径 |
|---|---|---|---|
| M1 | [01_pure_iso](../screenshots/M1_L3_FISHBELLY_35_4M_01_pure_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_01_pure_iso.png` |
| M1 | [02_pure_front](../screenshots/M1_L3_FISHBELLY_35_4M_02_pure_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_02_pure_front.png` |
| M1 | [03_bridge_iso](../screenshots/M1_L3_FISHBELLY_35_4M_03_bridge_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_03_bridge_iso.png` |
| M1 | [04_bridge_front](../screenshots/M1_L3_FISHBELLY_35_4M_04_bridge_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_04_bridge_front.png` |
| M1 | [05_closeup_chord_elbow_flange](../screenshots/M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png` |
| M1 | [06_closeup_ramp_tower_doorway](../screenshots/M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png` |
| M1 | [07_closeup_web_miter_node](../screenshots/M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png` |
| M1 | [08_closeup_bottom_bracing_seat](../screenshots/M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png` |
| M1 | [09_closeup_portal_bogie](../screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png` |
| M1 | [10_closeup_tower_ladder_hatch](../screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png) | 2304 × 3200 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\M1_L3_FISHBELLY_35_4M_a89c8caf61a2\screenshots\M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png` |
| C02 | [01_pure_iso](../screenshots/C02_DEEP_TWIN_OBS_38M_01_pure_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_01_pure_iso.png` |
| C02 | [02_pure_front](../screenshots/C02_DEEP_TWIN_OBS_38M_02_pure_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_02_pure_front.png` |
| C02 | [03_bridge_iso](../screenshots/C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png` |
| C02 | [04_bridge_front](../screenshots/C02_DEEP_TWIN_OBS_38M_04_bridge_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_04_bridge_front.png` |
| C02 | [05_closeup_chord_elbow_flange](../screenshots/C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png` |
| C02 | [06_closeup_ramp_tower_doorway](../screenshots/C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png` |
| C02 | [07_closeup_web_miter_node](../screenshots/C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png` |
| C02 | [08_closeup_bottom_bracing_seat](../screenshots/C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png` |
| C02 | [09_closeup_portal_bogie](../screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png` |
| C02 | [10_closeup_tower_ladder_hatch](../screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png) | 2304 × 3200 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r3\C02_DEEP_TWIN_OBS_38M_f1c6b7910fbb\screenshots\C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png` |

## 源码、模板与测试（41 个文件）

| 变更 | 相对仓库根目录的文件路径 |
|---|---|
| 更新 | [`IntelligentDesignEngine/deep_span/elevation_v1/_occt.py`](../../../../IntelligentDesignEngine/deep_span/elevation_v1/_occt.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/elevation_v1/headroom_reconfig.py`](../../../../IntelligentDesignEngine/deep_span/elevation_v1/headroom_reconfig.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/elevation_v1/mechanistic_diagnosis.py`](../../../../IntelligentDesignEngine/deep_span/elevation_v1/mechanistic_diagnosis.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/l4_physics/dfm_logistics.py`](../../../../IntelligentDesignEngine/deep_span/l4_physics/dfm_logistics.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/l4_physics/run_l4_physics_verify.py`](../../../../IntelligentDesignEngine/deep_span/l4_physics/run_l4_physics_verify.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/dual_boundary.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/dual_boundary.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/graph_dsl.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/graph_dsl.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/loads_extended.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/loads_extended.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/native.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/native.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/reconstruct.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/reconstruct.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/results.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/results.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m1_physics/signed_audit.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/signed_audit.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m1_physics/spatial_stability.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/spatial_stability.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m1_physics/splices.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/splices.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m1_physics/ssot_audit.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/ssot_audit.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m1_physics/stability_checks.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/stability_checks.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m1_physics/wind.py`](../../../../IntelligentDesignEngine/deep_span/m1_physics/wind.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/builder.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/builder.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/campaign.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/campaign.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/chronology.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/chronology.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/crosscheck.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/crosscheck.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/inspection.html`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/inspection.html) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/occurrences.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/occurrences.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/proof.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/proof.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_band.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_band.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_campaign.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_campaign.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_comparison.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_comparison.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_interfaces.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_interfaces.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_physics.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_physics.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_report.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_report.py) |
| 新增 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_sections.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_sections.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/r2_worker.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/r2_worker.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/rejected_diagnostic.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/rejected_diagnostic.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/m4_cad_sw/views.py`](../../../../IntelligentDesignEngine/deep_span/m4_cad_sw/views.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/mfg/auto_envelope.py`](../../../../IntelligentDesignEngine/deep_span/mfg/auto_envelope.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/mfg/mfg_assembly.py`](../../../../IntelligentDesignEngine/deep_span/mfg/mfg_assembly.py) |
| 更新 | [`IntelligentDesignEngine/deep_span/mfg/run_mfg_v2_showcase.py`](../../../../IntelligentDesignEngine/deep_span/mfg/run_mfg_v2_showcase.py) |
| 更新 | [`IntelligentDesignEngine/tests/test_m1_physics.py`](../../../../IntelligentDesignEngine/tests/test_m1_physics.py) |
| 更新 | [`IntelligentDesignEngine/tests/test_m4_cad_sw.py`](../../../../IntelligentDesignEngine/tests/test_m4_cad_sw.py) |
| 更新 | [`IntelligentDesignEngine/tests/test_r1_ssot_geom_fea.py`](../../../../IntelligentDesignEngine/tests/test_r1_ssot_geom_fea.py) |
| 更新 | [`IntelligentDesignEngine/tests/test_r2_flagships.py`](../../../../IntelligentDesignEngine/tests/test_r2_flagships.py) |

## 报告、图像及证据（81 个文件）

| 变更 | 相对仓库根目录的文件路径 |
|---|---|
| 新增 | [`docs/l4_wave2/r2_flagships/C02_50x40_comparison.json`](../C02_50x40_comparison.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/C02_DEEP_TWIN_OBS_38M_mates_gaps.json`](../C02_DEEP_TWIN_OBS_38M_mates_gaps.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/C02_DEEP_TWIN_OBS_38M_occurrences.csv`](../C02_DEEP_TWIN_OBS_38M_occurrences.csv) |
| 更新 | [`docs/l4_wave2/r2_flagships/C02_DEEP_TWIN_OBS_38M_sw_readback.json`](../C02_DEEP_TWIN_OBS_38M_sw_readback.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/C02_guide_candidate_occt.json`](../C02_guide_candidate_occt.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/C02_guide_sensitivity.json`](../C02_guide_sensitivity.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/C02_web_sections.json`](../C02_web_sections.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/M1_L3_FISHBELLY_35_4M_mates_gaps.json`](../M1_L3_FISHBELLY_35_4M_mates_gaps.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/M1_L3_FISHBELLY_35_4M_occurrences.csv`](../M1_L3_FISHBELLY_35_4M_occurrences.csv) |
| 更新 | [`docs/l4_wave2/r2_flagships/M1_L3_FISHBELLY_35_4M_sw_readback.json`](../M1_L3_FISHBELLY_35_4M_sw_readback.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/M1_band_comparison.json`](../M1_band_comparison.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/M1_band_sections.json`](../M1_band_sections.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/R2_inspection.html`](../R2_inspection.html) |
| 更新 | [`docs/l4_wave2/r2_flagships/R2_report.md`](../R2_report.md) |
| 更新 | [`docs/l4_wave2/r2_flagships/additional_occt.json`](../additional_occt.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/ansys_vs_m2.csv`](../ansys_vs_m2.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/axial_only_diagnostic.json`](../axial_only_diagnostic.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/b787360_baseline.json`](../b787360_baseline.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/bracing_comparison.json`](../bracing_comparison.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/custom_integrated.json`](../custom_integrated.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/custom_m2.json`](../custom_m2.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/custom_native.json`](../custom_native.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/custom_occt.json`](../custom_occt.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/custom_paired.json`](../custom_paired.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/custom_projections.json`](../custom_projections.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/custom_seat_rejected.json`](../custom_seat_rejected.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/custom_tube_faces.json`](../custom_tube_faces.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/dfm_joint_map.csv`](../dfm_joint_map.csv) |
| 更新 | [`docs/l4_wave2/r2_flagships/fish_integrated.json`](../fish_integrated.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/fish_m2.json`](../fish_m2.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/fish_native.json`](../fish_native.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/fish_occt.json`](../fish_occt.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/fish_paired.json`](../fish_paired.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/fish_projections.json`](../fish_projections.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/fish_tube_faces.json`](../fish_tube_faces.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/frequency_response.csv`](../frequency_response.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/member_stability.csv`](../member_stability.csv) |
| 更新 | [`docs/l4_wave2/r2_flagships/pytest.xml`](../pytest.xml) |
| 更新 | [`docs/l4_wave2/r2_flagships/r2_flagships_evidence.json`](../r2_flagships_evidence.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/raw_m2.json`](../raw_m2.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/rhs_contacts.csv`](../rhs_contacts.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/rhs_schedule.csv`](../rhs_schedule.csv) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_01_pure_iso.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_01_pure_iso.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_02_pure_front.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_02_pure_front.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_04_bridge_front.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_04_bridge_front.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png`](../screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_01_pure_iso.png`](../screenshots/M1_L3_FISHBELLY_35_4M_01_pure_iso.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_02_pure_front.png`](../screenshots/M1_L3_FISHBELLY_35_4M_02_pure_front.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_03_bridge_iso.png`](../screenshots/M1_L3_FISHBELLY_35_4M_03_bridge_iso.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_04_bridge_front.png`](../screenshots/M1_L3_FISHBELLY_35_4M_04_bridge_front.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png`](../screenshots/M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png`](../screenshots/M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png`](../screenshots/M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png`](../screenshots/M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png`](../screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png) |
| 更新 | [`docs/l4_wave2/r2_flagships/screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png`](../screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png) |
| 新增 | [`docs/l4_wave2/r2_flagships/section_readback.csv`](../section_readback.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/section_readback.md`](../section_readback.md) |
| 更新 | [`docs/l4_wave2/r2_flagships/serial_history.json`](../serial_history.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/signed_buckling.csv`](../signed_buckling.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/signed_static.csv`](../signed_static.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/splice_schedule.csv`](../splice_schedule.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/steel_schedule_source.json`](../steel_schedule_source.json) |
| 更新 | [`docs/l4_wave2/r2_flagships/storage_checks.json`](../storage_checks.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/support_gaps.csv`](../support_gaps.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/support_states.csv`](../support_states.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/tower_moments.json`](../tower_moments.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/transition_angles.csv`](../transition_angles.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/verification/R2_files.md`](../verification/R2_files.md) |
| 新增 | [`docs/l4_wave2/r2_flagships/verification/isolated_regression.json`](../verification/isolated_regression.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/verification/native_files.csv`](../verification/native_files.csv) |
| 更新 | [`docs/l4_wave2/r2_flagships/verification/offline.json`](../verification/offline.json) |
| 新增 | [`docs/l4_wave2/r2_flagships/wind_attribution.csv`](../wind_attribution.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/wind_nodes.csv`](../wind_nodes.csv) |
| 新增 | [`docs/l4_wave2/r2_flagships/wind_screens.csv`](../wind_screens.csv) |

## 回读

四套车辆测试通过 195 项。离线验证退出码 0，核对 80 个源文件、78 个交付文件和 159 处本地链接。独立存储检查另见 [storage_checks.json](../storage_checks.json)。

主程序和 RagEntryChecks 在 E 盘隔离副本构建，预先比对 211 个源文件的哈希。构建均为 0 警告、0 错误，离线回归退出码 0，另有 3 个既有 DFM 用例通过。详见 [隔离回归回执](isolated_regression.json)。该回归与原生软件验收分开计数。

归档模块独立测试 26/26。入口盘点 9/10，遗留的两处直接求解入口位于本次授权目录外，保留基线和失败记录。此项与 6 组原生验收、WLB 回读结果分列。

原生文件清单 SHA-256　`aa1468e0a770a696e274215c4c0c6619e9f7338ec7b973b4a412a18c041f80d8`

证据 SHA-256　`1931e170c69f17915c7af3039ad7a03702018711e5277ae4d459c7f4547c6262`

离线回执 SHA-256　`0ddf650ea4c3d62bbac4287ea63da4f00513dda35cd258d983a6be7e1f263b1a`
