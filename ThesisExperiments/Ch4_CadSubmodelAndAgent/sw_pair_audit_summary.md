# SolidWorks 2018 逐对 B-rep 干涉审计报告（C0 / C1 / C4）

- **只读母版零污染核验**：`289 -> 289` 文件，主装配 SHA-256 `AD2C28F66AEA04E8A350B38F3EBBEE3F0196B1DE2DB2B1277FC7E35FA4F45C43` 完全一致。
- **C0 母型基线**：总质量 `6526.86 kg`，总干涉对 `183` 处，总干涉体积 `14579.689 cm³`。
- **C1 壁厚内缩 (70×70×4)**：总质量 `6312.94 kg`，总干涉对 `183` 处，总干涉体积 `14573.520 cm³`（`ΔV = -6.170 cm³`）；**新增干涉对 = `0` 处，消失干涉对 = `0` 处，既有对体积变化 = `24` 处**。
- **C4 全 8 域扩廓换材 (80×80×6 + 5083 铝板)**：总质量 `6659.22 kg`，总干涉对 `231` 处，总干涉体积 `17215.376 cm³`（`ΔV_raw = +2635.686 cm³`）；**新增干涉对 = `76` 处，消失干涉对 = `36` 处，既有对体积变化 = `103` 处**。

## C4 相对 C0 逐类干涉变动拆解

| 变动类型 | 工程位置分类 | 干涉对数 | 净体积变动 ΔV (cm³) |
| :--- | :--- | :---: | :---: |
| 新增干涉对 (ADDED) | `WALKWAY_PLATE_OR_STAIR_CONTACT` | 18 | +355.670 |
| 新增干涉对 (ADDED) | `TUBE_TO_TUBE_WELD_JOINT` | 42 | +111.888 |
| 新增干涉对 (ADDED) | `PORTAL_OR_STIFFENER_INTERFACE` | 12 | +49.172 |
| 新增干涉对 (ADDED) | `FLANGE_JOINT_INTERFACE` | 4 | +0.752 |
| 既有对体积变化 (CHANGED) | `OEM_DUPLICATE_TUBE` | 2 | +1925.475 |
| 既有对体积变化 (CHANGED) | `PORTAL_OR_STIFFENER_INTERFACE` | 24 | +139.229 |
| 既有对体积变化 (CHANGED) | `TUBE_TO_TUBE_WELD_JOINT` | 62 | +92.493 |
| 既有对体积变化 (CHANGED) | `WALKWAY_PLATE_OR_STAIR_CONTACT` | 5 | +13.578 |
| 既有对体积变化 (CHANGED) | `FLANGE_JOINT_INTERFACE` | 8 | -6.063 |
| 既有对体积变化 (CHANGED) | `FASTENER_OR_HARDWARE` | 2 | +0.031 |
| 消失干涉对 (REMOVED) | `TUBE_TO_TUBE_WELD_JOINT` | 30 | -36.560 |
| 消失干涉对 (REMOVED) | `FLANGE_JOINT_INTERFACE` | 4 | -9.977 |
| 消失干涉对 (REMOVED) | `WALKWAY_PLATE_OR_STAIR_CONTACT` | 2 | -0.000 |
