# 钢管名义规格与原生尺寸复核

批次 `r2r3`　·　基线 `b787360`　·　`engineering_release: false`

**两车共 1,372 件 Q355B 方、矩形管，15 种名义规格全部命中。另有 44 件 6082-T6 管，单独核对外形与内腔。**

核对范围包括 [GB/T 6728—2025 版次](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=D2862F3B35CBDC75C7262BEAEE5B47FD)及 [方形](https://steel.cnacss.com/zh/gb/cold-f/)、[矩形](https://steel.cnacss.com/zh/gb/cold-j/)名义规格表。在线尺寸表核对日期为 2026-12-29 UTC。供货状态、生产公差、圆角半径和材质证明仍需按批次确认。

## 从复开尺寸核对壁厚

按车身实例编号关联原生零件、纯车总装和车桥场景。分别读取 ProfileSketch 的 SectionHeight、SectionWidth、InnerHeight 和 InnerWidth。两方向壁厚等于相应内外尺寸差的一半。对照切料规格时保留截面方向，查型材表时才将长边排在前面。

两车共 401 份管件模板、1,416 个实例。按两处复开记录和原始建件记录核对，四项尺寸与切料名义值的最大绝对差为 0.000 mm。共用模板的实例按装配数量计数。圆角和壁厚生产偏差未建模。

[逐件外廓、内腔及两向壁厚](section_readback.csv) · [规格汇总](rhs_schedule.csv) · [核对来源](steel_schedule_source.json)

| 钢管规格 mm | M1 件数 | C02 件数 | 合计 |
|---|---:|---:|---:|
| F30×30×3 | 34 | 30 | 64 |
| F40×40×3 | 98 | 84 | 182 |
| F50×50×4 | 0 | 33 | 33 |
| F60×60×3 | 11 | 8 | 19 |
| F60×60×4 | 18 | 180 | 198 |
| F60×60×5 | 66 | 48 | 114 |
| F80×80×4 | 0 | 12 | 12 |
| F80×80×6 | 248 | 33 | 281 |
| J40×30×3 | 55 | 46 | 101 |
| J80×50×5 | 144 | 66 | 210 |
| J80×60×5 | 12 | 60 | 72 |
| J100×60×3 | 8 | 8 | 16 |
| J100×80×5 | 4 | 4 | 8 |
| J160×80×8 | 28 | 28 | 56 |
| J300×100×12 | 2 | 4 | 6 |
| **钢管合计** | **728** | **644** | **1,372** |

M1 的 44 件 6082-T6 管截面均为 50×50×4 mm。其材质、供货与验收须按适用的铝材标准另核。

## 实物质量可能与建模质量相差多少

建模使用内外直角的空心矩形。以 80×60×5 mm 钢管为例，按钢密度 7,850 kg/m³ 计算的单位长度质量为 10.205 kg/m，[矩形管名义表](https://steel.cnacss.com/zh/gb/cold-j/)列值为 9.700 kg/m。两者相差约 4.95%。

为估计差异的量级，对各钢管的复开净质量乘以表列每米质量与理想直角截面每米质量之比，逐件求和。其余零件质量保持不变。该估算保留斜切及局部加工的相对减重比例，未重新计算圆角、孔位、焊接和连接干涉。

| 车型 | 原生纯车 kg | 其中钢管 kg | 折算后钢管 kg | 质量变化 kg | 占原生纯车 |
|---|---:|---:|---:|---:|---:|
| M1 | 17,505.69 | 12,681.09 | 11,963.36 | -717.73 | -4.10% |
| C02 | 14,505.78 | 10,466.71 | 9,878.36 | -588.35 | -4.06% |

这一差异只用于评估名义截面与直角模型的质量偏差，未修改原生总装、M2 或 ANSYS 的结果。实物的面积、惯性矩和局部刚度会一起变化，不能把质量折算当作可用减重，也不能据此直推频率、应力或屈曲余量。

## 复核输入

下列文件使用 SHA-256 校验。现场确认材质与截面后，可按实例编号复核。

| 文件 | SHA-256 |
|---|---|
| [C02_DEEP_TWIN_OBS_38M_occurrences.csv](C02_DEEP_TWIN_OBS_38M_occurrences.csv) | `3c6ee59183e8c75c10363891068a0939169995455cd0589b3d2638edaad3fd9d` |
| [C02_DEEP_TWIN_OBS_38M_sw_readback.json](C02_DEEP_TWIN_OBS_38M_sw_readback.json) | `8e1e90141b4979d14579683a9861c7a5a9c8dc0d73b25ed9fa0adc9dc148ecb8` |
| [M1_L3_FISHBELLY_35_4M_occurrences.csv](M1_L3_FISHBELLY_35_4M_occurrences.csv) | `f6168249ddc3c296f25a84d3e5852454e4ca602f3c8b24408c3606b5fa1644a1` |
| [M1_L3_FISHBELLY_35_4M_sw_readback.json](M1_L3_FISHBELLY_35_4M_sw_readback.json) | `0491aec7485694a0e8d898ad6c6db4ff859c44b11475b6db2fb98586a371a89d` |
| [custom_m2.json](custom_m2.json) | `4e0499123f89e090c117fb293b1e6f7dd15015ffb04a0e03f4bbffb28c625477` |
| [fish_m2.json](fish_m2.json) | `10db0e78d252a06e3834377cb7d790aa0c23aa4c6925dc738254db7a6de8d7e7` |
| [section_readback.csv](section_readback.csv) | `3c4c601366c019519bfe8cf931c49be1e929bb08ff5db8c720a9061e84ffe3c8` |
| [steel_schedule_source.json](steel_schedule_source.json) | `dabfd357219945a30dde96b75d52e0a5a76f43e08a3ba802cc130fa1d1f3761a` |
