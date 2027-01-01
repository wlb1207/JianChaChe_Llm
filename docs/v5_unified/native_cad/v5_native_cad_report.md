# V5.1 双方案原生总装与三维净距验收

阶段 3B　·　SolidWorks 2018 SP0（26.0.0）　·　OCCT 7.8.1.1.post1　·　MMGS　·　`engineering_release: false`

**两案静态几何检查通过。** 三个指定障碍中，V5-N05 跨中电缆槽与根弦 P00164 的净距最小，实测 **130.000 mm**，超过 60 mm 门槛 **70.000 mm**。两案车体自干涉、车桥干涉、车轨干涉和车障干涉均为 **0.0 mm³**。

本次归档读取已落盘的原生会话、装配回执、STEP 实体匹配记录、逐对求交及测距明细和成图。归档期间未重启 SolidWorks 或 OCCT。两案保留 [V5.1 选型](../stage3_native_selection_v51.json) 的暂定状态，结论只适用于指定静态安装位置。未验证受载挠曲、全行程运动扫掠、人员通行或工程放行条件。

[审计数据](v5_native_cad_summary.json)　·　[文件校验清单](SHA256SUMS)　·　[4K 原图目录](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views)　·　[阶段 3A 质量原表](../native_cae/v5_comparison.csv)

## 1　SolidWorks 原生装配与冷重开

模板和实例按车体＋参考件列出。配合按车体＋参考子装＋安装场景直接配合列出。各层只计一次，固定基准单列。

| 方案 | 桥宽 / 轨数 | 零件模板 | 装配实例 | 装配文件 | AddMate5 | 复开读回 | 重建错误 / 警告 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| V5-B12 | 43.45 m / 4 | 266＋9＝275 | 2,593＋32＝2,625 | 25 | 3,070＋31＋3＝3,104 | 3,104 | 0 / 0 |
| V5-N05 | 36.00 m / 3 | 268＋6＝274 | 2,482＋21＝2,503 | 24 | 2,905＋20＋3＝2,928 | 2,928 | 0 / 0 |

每次重新打开装配前，先关闭会话内的全部文档。49 个装配文件均从磁盘重新载入并执行 `ForceRebuild3(False)`。6,032 条真实 AddMate5 成功记录与冷重开特征按类型、配合两端及重复次数匹配。每个装配只固定一个基准，所有直接子项均完全约束。

| 方案 | 纯车 / 场景打开掩码 | 子装打开掩码 32 | 最终保存异常 | 重建后仍需重建 | 轮轨接触 | 最大轮轨间隙 |
| --- | --- | --- | --- | --- | --- | --- |
| V5-B12 | 0 / 0 | 22 | 0 | 0 | 32 | 0 mm |
| V5-N05 | 0 / 0 | 21 | 0 | 0 | 24 | 0 mm |

掩码 32 为 `swFileLoadWarning_NeedsRegen`，提示打开时需要重建。所有装配强制重建后的 `NeedsRebuild2` 均为 0，保存和重建检查各自独立。

### 质量交叉复核

SolidWorks 通过 CreateMassProperty 以系统单位读取 kg。纯车总装单独测量，并用安装场景减去整套桥梁、轨道及障碍参考件复算。表中相对误差为（SW 纯车 − 阶段 3A）÷ 阶段 3A × 100%。误差按未舍入值计算。

| 方案 | 原生纯车 kg | 场景扣参考 kg | V5 kg | 阶段 3A ANSYS kg | SW − ANSYS kg | 相对误差 % |
| --- | --- | --- | --- | --- | --- | --- |
| V5-B12 | 15,248.762650645 | 15,248.762650634 | 15,248.762650667 | 15,248.762649965 | +6.804476e-07 | +4.462319e-09 |
| V5-N05 | 12,924.754393310 | 12,924.754393296 | 12,924.754393335 | 12,924.754391360 | +1.949618e-06 | +1.508438e-08 |

- **V5-B12**　场景 1,228,198.306706633 kg，扣除 32 个参考实例共 1,212,949.544055999 kg。用 OCCT 读回的独立实体体积乘以原生材料密度，仅汇总 2,593 个车体实例，得到 15,248.762650645 kg。
- **V5-N05**　场景 1,085,119.944418057 kg，扣除 21 个参考实例共 1,072,195.190024761 kg。用 OCCT 读回的独立实体体积乘以原生材料密度，仅汇总 2,482 个车体实例，得到 12,924.754393310 kg。

## 2　独立 OCCT 实体复核

既有核验先按制造清单独立生成 AP214，再于原生进程退出后分别重读 AP214、SolidWorks 纯车和安装场景 STEP。实体按极值、体积和质心一对一匹配，执行 BRepCheck。两案未发现无效、遗漏或歧义实体。下表采用原生场景 STEP 的实体求交结果。

| 方案 | 车体 / 场景实体 | 场景总对数 | 首轮布尔求交 | 自干涉 mm³ | 车桥 mm³ | 车轨 mm³ | 车障 mm³ | 参考件间 mm³ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V5-B12 | 2,593 / 2,625 | 3,444,000 | 8,749 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| V5-N05 | 2,482 / 2,503 | 3,131,253 | 8,546 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

首轮仅剔除包围盒明确分离的实体对，保留 0.00001 mm 保护带。候选对由 BRepAlgoAPI_Common 求交，累计公共实体体积绝对值，面接触可为零体积。校验算例分别复现重叠体积 24 mm³、接触 0 mm³、空间对角距离 13 mm。另对 7,557 对车障实体逐一求交并运行 BRepExtrema_DistShapeShape，无包围盒筛除，各对交体积均为 0。

### 有限三维障碍与 60 mm 门槛

V5 列来自 `obstacle_reconfig.py` 的已封存复算结果，已与 V5.1 选型逐项核对。SW 列来自原生 ClosestDistance。AP214 列来自独立建模，实测列来自独立 OCCT 对原生场景 STEP 的读回。净距和偏差均以 mm 计。

| 方案 / 障碍 | 最近制造件 | V5 预测 | 原生 SW | 独立 AP214 | OCCT 实测 | OCCT − V5 | 超出 60 mm | 门槛 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V5-B12 / 右塔管槽 | P02361 塔柱 | 200.000000000 | 200.000000000 | 200.000000000 | 200.000000000 | +3.637979e-12 | 140.000000 | 通过 |
| V5-N05 / 跨中梁底电缆槽 | P00164 根弦 | 130.000000000 | 130.000000000 | 130.000000000 | 130.000000000 | -1.136868e-13 | 70.000000 | 通过 |
| V5-N05 / 左翼声屏障挑檐 | P02169 踢脚板 | 139.283882772 | 139.283882772 | 139.283882772 | 139.283882772 | 0 | 79.283883 | 通过 |

偏差使用存储的未取整数值，最大绝对差低于 4×10⁻¹² mm。X 为桥横向，Y 竖直向上，Z 沿行走方向。下表列出各障碍的一组最近点，单位为 mm。

| 障碍 | 车体点 (X, Y, Z) | 障碍点 (X, Y, Z) | 逐对求交 / 测距 | 交体积 mm³ |
| --- | --- | --- | --- | --- |
| 右塔管槽 | (23276, 2806, 610) | (23476, 2806, 610) | 2,593 / 2,593 | 0.0 |
| 跨中梁底电缆槽 | (270, -910, 610) | (270, -780, 610) | 2,482 / 2,482 | 0.0 |
| 左翼声屏障挑檐 | (-19600, 3950, -610) | (-19730, 4000, -610) | 2,482 / 2,482 | 0.0 |

左翼挑檐与踢脚板的最近点横向相差 130 mm、竖向相差 50 mm、Z 坐标相同，因此三维距离为 √(130²＋50²) ≈ 139.284 mm。

### 桥梁参考件的单独检查

参考切片沿行走方向为 −1,850 至 +1,850 mm。B12 两侧给定高度为 969 / 0 mm，含左防撞墙基座。N05 两侧给定高度均为 0，左翼声屏障挑檐按有限障碍盒单独核验。两案未提供连续声屏障面板，结论仅覆盖实际建模的参考件。

| 方案 | 非轨道参考体 | 参考件 / 最近制造件 | 该类最小净距 mm |
| --- | --- | --- | --- |
| V5-B12 | 箱梁混凝土 | P02618 / P01601 | 50.000000 |
| V5-B12 | 管槽吊件 | P02622 / P00230 | 1527.642163 |
| V5-B12 | 防撞墙基座 | P02624 / P02122 | 414.335656 |
| V5-B12 | 悬吊管槽 | P02619 / P00230 | 1227.038887 |
| V5-N05 | 箱梁混凝土 | P02501 / P01663 | 50.000000 |

**两案轨端座至混凝土均为 50 mm。** 60 mm 的判据来自三个 ObstacleBox3D 的输入字段，仅对这三个盒子使用。轨端座与混凝土之间的接口间隙需按其设计条件单独判定。

## 3　指纹、原生文件与制造属性

两案的结构图与原始 SW 清单指纹均与选型一致。原始指纹在工作路径重定位前计算，实际装配包另有路径和参考体摘要。车体几何、姿态、材料和原始配合清单保持一致。

选型文件 SHA-256 为 `f9da304694f6f7b3fc18fd65a61cddd279984cedce16979858ebee32ad758208`。

### V5-B12

[含障碍总装](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/V5-B12_BridgeScene.SLDASM)　·　[纯车总装](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/V5-B12.SLDASM)　·　[桥轨参考子装](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/subassemblies/SubAsm_Ref_Bridge_And_Rails.SLDASM)　·　[场景 STEP](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/V5-B12_BridgeScene.STEP)　·　[纯车 STEP](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/V5-B12.STEP)　·　[独立 AP214](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/occt/V5-B12.step)　·　[全量车障明细](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/occt/box_full_scan.json)

- `structural_graph_sha256`　`0dc2dfccd53178c61406f3aaf60eb52e76700fc32621febdce9d93ea6b087450`
- `sw_manifest_sha256`　`28a5d2246bdc4a79bbf7d9295121e2e2af7760f7107777a40f960f1d171f834c`
- `cut_list_sha256`　`7fdfc202166ab20562e1bfaf7848724e10c551eb2345b29a6518eb719570931a`

共 275 个唯一原生件号，沿用原编译器的 V4 件号前缀，方案版本由 V5.1 选型和上述指纹确定。冷开读回件号、材料、截面、端切角度、防腐、焊接、紧固件、公差、标准条款、BOM 共 10 个必填字段，缺项 0。属性核对不代替焊接工艺评定或制造审批。

根弦共 3 种模板、12 件，外廓 160×80 mm，内腔 140×60 mm，壁厚 10 mm。门架斜撑 24 件、底部 X 撑 0 件、横向 X 撑 0 件。

车体各层共 60 个 Coincident、438 个 Concentric、438 个 Distance、2,134 个 Lock。所有装配共 25 个固定基准。场景实体匹配包围盒最大偏差 6.592e-09 mm。

- [Ref_Obstacle_3D_RightTower](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/subassemblies/parts/Ref_Obstacle_3D_RightTower_781c529026.SLDPRT)　`BOM=Exclude`，RGB (255, 85, 8)，透明度 24%。包围盒从 (23476, 2806, 610) 至 (23696, 3126, 720) mm。

本案的 625 个清单条目已逐一复算 SHA-256。核心回执可从下列链接读取。

[case_audit.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/case_audit.json)　·　[completed.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/completed.json)　·　[native_inventory.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/native_inventory.json)　·　[occt_boxes.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/occt_boxes.json)　·　[occt_independent.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_b12/occt_independent.json)

### V5-N05

[含障碍总装](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/V5_36M_3R_BridgeScene.SLDASM)　·　[纯车总装](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/V5_36M_3R.SLDASM)　·　[桥轨参考子装](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/subassemblies/SubAsm_Ref_Bridge_And_Rails.SLDASM)　·　[场景 STEP](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/V5_36M_3R_BridgeScene.STEP)　·　[纯车 STEP](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/V5_36M_3R.STEP)　·　[独立 AP214](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/occt/V5_36M_3R.step)　·　[全量车障明细](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/occt/box_full_scan.json)

- `structural_graph_sha256`　`764a1425e44ceb23149dbdf928d11cf785627da455fdd7edf948b779e3a3f328`
- `sw_manifest_sha256`　`864e7afc293870698ad1a5a0289abac6364b071b43a4e20a2ba171bd6acadc85`
- `cut_list_sha256`　`97504ae328e51b1a782fc9e6c2f94e9089abea48805b4e82bfb5035d9e4f8d5c`

共 274 个唯一原生件号，沿用原编译器的 V4 件号前缀，方案版本由 V5.1 选型和上述指纹确定。冷开读回件号、材料、截面、端切角度、防腐、焊接、紧固件、公差、标准条款、BOM 共 10 个必填字段，缺项 0。属性核对不代替焊接工艺评定或制造审批。

根弦共 2 种模板、8 件，外廓 140×80 mm，内腔 128×68 mm，壁厚 6 mm。门架斜撑 0 件、底部 X 撑 48 件、横向 X 撑 33 件。

车体各层共 57 个 Coincident、386 个 Concentric、386 个 Distance、2,076 个 Lock。所有装配共 24 个固定基准。场景实体匹配包围盒最大偏差 8.9021e-09 mm。

- [Ref_Obstacle_3D_CableTrough](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/subassemblies/parts/Ref_Obstacle_3D_CableTrough_67b42cd7cd.SLDPRT)　`BOM=Exclude`，RGB (255, 85, 8)，透明度 24%。包围盒从 (270, -780, 590) 至 (370, -600, 710) mm。
- [Ref_Obstacle_3D_LeftWing](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/subassemblies/parts/Ref_Obstacle_3D_LeftWing_77b9dcec04.SLDPRT)　`BOM=Exclude`，RGB (255, 85, 8)，透明度 24%。包围盒从 (-19940, 4000, -640) 至 (-19730, 4840, -480) mm。

本案的 620 个清单条目已逐一复算 SHA-256。核心回执可从下列链接读取。

[case_audit.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/case_audit.json)　·　[completed.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/completed.json)　·　[native_inventory.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/native_inventory.json)　·　[occt_boxes.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/occt_boxes.json)　·　[occt_independent.json](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/v5_n05/occt_independent.json)

## 4　4K 无损成图

全部 10 张图均为 3840×2160 PNG，采用白底、着色并显示边线（Shaded With Edges）。原图目录为 `E:\SolidWorks_CAD_Workspace\exports\v5_native\views`。归档复核已解码各图，确认图像非空、无黑屏，与原生 BMP 逐像素 RGB 一致。每张全景和立视图都保留完整主体，且每个障碍投影区分别检出橙色像素。特写以指定节点或障碍为主体，周边构件可延展至画框外。

| 方案 / 原图链接 | 分辨率 | 主体像素数 | 读图复核 |
| --- | --- | --- | --- |
| [v5_b12_01_iso_full.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_b12_01_iso_full.png) | 3840×2160 | 2,029,313 | 两端塔架、四轨、箱梁及右塔橙色管槽完整入画，障碍与立柱轮廓分离。 |
| [v5_b12_02_elev_front.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_b12_02_elev_front.png) | 3840×2160 | 1,054,577 | 正投影展示全宽和四处轨位，左右塔架、坡段、腹杆及右侧管槽可辨。 |
| [v5_b12_03_closeup_right_tower_obstacle.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_b12_03_closeup_right_tower_obstacle.png) | 3840×2160 | 3,357,321 | 前侧塔柱与管槽之间保留清晰白色间隙，能同时看到门架交叉撑和梯档。 |
| [v5_b12_04_closeup_truss_stays.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_b12_04_closeup_truss_stays.png) | 3840×2160 | 5,359,209 | 第四轨门架及 P00164 的 160×80×10 mm 管口。仅在该视图临时隐藏相邻弦杆、腹杆及连接件共 20 件，未保存显示变更。 |
| [v5_b12_05_portal_splice_assembled.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_b12_05_portal_splice_assembled.png) | 3840×2160 | 5,557,602 | 第四轨同一节点的原装配状态，保留相邻根弦、拼接法兰、紧固件与交叉撑。 |
| [v5_n05_01_iso_full.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_n05_01_iso_full.png) | 3840×2160 | 2,401,070 | 仰视全车，三轨与底部 X 撑完整入画，左上方挑檐和跨中橙色管槽同时可见。 |
| [v5_n05_02_elev_front.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_n05_02_elev_front.png) | 3840×2160 | 1,284,094 | 全宽正投影保留深梁、三轨和两端塔架。跨中电缆槽位于第二轨右侧，挑檐在左塔外侧。 |
| [v5_n05_03_closeup_midspan_cable_trough.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_n05_03_closeup_midspan_cable_trough.png) | 3840×2160 | 5,223,374 | 第二轨门架、轮组及根弦同框。电缆槽下缘与根弦上表面之间的间隙可见。 |
| [v5_n05_04_closeup_left_wing_overhang.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_n05_04_closeup_left_wing_overhang.png) | 3840×2160 | 2,957,918 | 左翼橙色挑檐与上部护栏、踢脚板轮廓分离，可见平台和桥翼相对位置。 |
| [v5_n05_05_left_wing_clearance.png](file:///E:/SolidWorks_CAD_Workspace/exports/v5_native/views/v5_n05_05_left_wing_clearance.png) | 3840×2160 | 1,490,470 | 左翼正投影。挑檐右下角与踢脚板左上角的横向和竖向间隙可分辨，最近点 Z 坐标重合。 |

四张主视图的最小外边距按主体包围框到四边的最短距离计算。

| 方案 | 全景最小边距 px | 立视图最小边距 px | 全景各障碍橙色像素 | 立视图各障碍橙色像素 |
| --- | --- | --- | --- | --- |
| V5-B12 | 142 | 143 | 340 | 345 |
| V5-N05 | 142 | 143 | 205 / 1971 | 124 / 1275 |

N05 像素分别对应跨中电缆槽和左翼挑檐。B12 第 4 图只在取景时隐藏 20 个遮挡件，第 5 图保留同一节点的原装配。显示更改未写回原生模型，几何复核使用完整实体。

### PNG 文件 SHA-256

| 文件 | SHA-256 |
| --- | --- |
| `v5_b12_01_iso_full.png` | `4642c14640a14b39473d27129debf93ff010e8419746969dd3c1a3d0ce318de7` |
| `v5_b12_02_elev_front.png` | `e7a8209f2c091fef810a8e993f1e4bc7d841119b77e987a999fe939e14465546` |
| `v5_b12_03_closeup_right_tower_obstacle.png` | `14df867e4c97812f70dbe9058c9ee88b9163a6eafcf7b1e589d243a1f4b7647f` |
| `v5_b12_04_closeup_truss_stays.png` | `4eb1ff224c8aba2d83c107f7f9b2827de7f49d21fd4d3ea97431da026915f45c` |
| `v5_b12_05_portal_splice_assembled.png` | `b0011ec8afa7e18a3ac95764fbf685dac5b45900d2987823a7e255b9bde35d04` |
| `v5_n05_01_iso_full.png` | `e68e141cd55163951749b263c5bbae321405e837197cdb212d85cfb2867aaa8c` |
| `v5_n05_02_elev_front.png` | `f181d386a83166909d1ab23e2b4d2fded8139762b9aba61c560d6f33e00448f7` |
| `v5_n05_03_closeup_midspan_cable_trough.png` | `6ece0aa4e4a6c46a2bfeac2b9edb0556e7a5b5a4bb8c8274b25b33f640927cc3` |
| `v5_n05_04_closeup_left_wing_overhang.png` | `6d33761dc33f06b9d8df7574a4b486cf706561df1a4ff0333226884a69542a16` |
| `v5_n05_05_left_wing_clearance.png` | `c9aadf2c8ce933665d73a7b41dcfd75324868f7f9c93ccb8e927726706102d9b` |

## 5　串行执行与归档核验

| 方案 | PID | 连接时间 UTC | 结束时间 UTC | ExitApp | 退出码 |
| --- | --- | --- | --- | --- | --- |
| V5-B12 | 21532 | 2026-12-31 23:25:54 | 2026-12-31 23:58:59 | 通过 | 0 |
| V5-B12 | 48844 | 2027-01-01 00:06:12 | 2027-01-01 00:12:01 | 通过 | 0 |
| V5-N05 | 19780 | 2027-01-01 00:17:15 | 2027-01-01 00:49:29 | 通过 | 0 |

B12 的建模和补拍会话均已退出，完成审计后才开始 N05。新建会话均正常退出，PID 20820 保持未连接和未关闭状态。归档复核时活跃 SolidWorks、OCCT 驱动、ANSYS 求解器、Origin 和原生模型锁文件均为 0。WLB 已连接，`pending=0`。

复核 3,122 份保护文件，包含 197 份既有 V5 文件和 4 份 V5 锁文件，变更 0。历史 V5 与阶段 3A 清单分别核对 18 项、158 项。未访问母型模型，未改业务源码。工作流未执行 Git 命令或在线 HTTP 调用。

本次只在归档目录新增汇总 JSON、报告和 SHA256SUMS。三份归档文件、外部回执、材料表及 STEP 文本的 `find_vendor_markers()` 结果为空。保留 `engineering_release: false`。校验清单采用两空格分隔，归档文件使用相对路径，E 盘证据使用绝对路径。原生零件与各级装配的逐文件摘要还可在两案的 native_inventory.json 中核查。

复核时间为 2027-01-01T01:06:24.503197+00:00。
