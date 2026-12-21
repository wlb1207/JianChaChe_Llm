# 桥梁检查车物理口径锁定 · 0A-2C

[机器清单](physics_convention_lock.json)与本文同版，基线为 `fbb4858`。本机已验证规范指本机知识块或标准转写可追溯。研究约定用于对照与筛选。待核原件的条目不得作为合规结论。1A 已修正 Ch5 梯梁和输入链。1B、1C、1D 已完成限定范围的实算，波次 1 完成。整车、焊接和工程适用性仍待复核。

| 模型 | SHA-256 | 边界 |
|---|---|---|
| `ch3_historical` | `7FD061F24862F0C6A7B1352010E7CF2F804D9EF61DDF87A7DDBF536B6051E718` | 两份 Ch3 脚本的 EXPECTED_SHA256，封存只读，未重算历史原件 |
| `v3_template_current` | `5F9BE4ED026D4887E99DAE2EC0BE43E4A4F90CEEF1C979957B9106AE78DE9C1D` | [当前模板](../LlmWpfPrototype/Templates/jc_gd_ng_5domain_verified.inp)磁盘实测 |
| `v4_clean_target` | 未冻结，JSON 为 null | 梯梁无折返、P16 真实方管支承、统一工况与测点。支承验证按算例记录，名义与对照为 false，历史 Preview 原字节封存，新设计统一由 Ch5 逐案登记 |

## 1B 已核验范围

[端载敏感性实算](wave1_1b_p16_sensitivity.md) · [实测几何、指标与 WLB 回执](wave1_1b_p16_sensitivity.json)。4×5、4200 mm、Q355B、125 Pa，七组左偏静力，全部 0E/0W，14 份大结果已归档。m0 为 1600 kg、75% 偏载、周边支承、原端节点、1A 无折返及 1B 修正板向的对照，LC2 全局下挠 **14.8835 mm**，仅限该口径。

实测每侧 P17 三根、P20 一根。仅 `bearing` 或 `translation_control` 有实测 TSV 映射且实际 `roof.csv` 审计通过才可标记 `p16_support_verified=true`。本轮实算五例 bearing 通过，两个周边对照为 false。焊缝及壁厚未独验。20 kN 左偏 100%、40 mm 承压组中，nodes、feet、plate 的 LC2 全局下挠依次为 25.3917、25.1798、26.0485 mm。板面组 P16 应力 42.6842 MPa，加密至 25 mm 为 38.0499 MPa，局部未证实收敛。旧 LC7 同时加载两处，实测合计约 7 kN。1C 已分为两个独立单点。

## 1C 已核验范围

[三例 33 步静力对照与判据](wave1_1c_loads_audit.md) · [分区荷载、六分量、测点与 WLB 回执](wave1_1c_loads_audit.json)。4×5、4200 mm、Q355B、承压带 40 mm。c1 为 1600 kg 原节点 75% 偏载，c2、c3 为 20 kN 板面满偏载。三例独立 RST 复核通过，0E/0W，6 份大结果完成归档。

- 全包络结果顺序为 LC1～LC6、LC7_P35、LC7_P17、LC8、LC9、LC10。两个脚印各自相对 LC6 增加 3500 N。默认兼容模式的第 7 步分两子步，按结果集映射取值。
- LC5 用固定跨中及左右悬臂端评价静刚度，三例满足。组合层只报告四个偏载有风步包络，专项示例单列 48 mm。三例下挠均由右偏正风 LC8 控制，依次 15.2970、26.2653、26.7898 mm。按表 20、22 采用 A 对 LC1、B 对 LC2/8/9/10、C 对 LC3/4，主域均满足。
- 按实际桥形和梁节点截面半宽筛查，c2、c3 最小净距分别 148.0887、147.8498 mm，均由左偏反风 LC9 控制，低于 150 mm。c3 的 100 mm 脚印使 P17 达 239.5771 MPa，须复核局部网格、接触与脚印依据。

## 1D 新设计登记

[未登记 4×6 实算](wave1_1d_unregistered_e2e.md) · [单次摘要、11 步读回与归档](wave1_1d_unregistered_e2e.json)。历史回放严格校验 18 份 Preview 与 6 份 Evidence，仍使用原 6 轮、8 车和 12 步协议。新入口独立登记设计、CAD 极值、工况、宏及结果 SHA-256，以 `step_map` 解释结果集，禁用固定车重断言。历史脚本仅供回放，未切换为薄包装。

4×6、4200 mm、20 kN、125 Pa、Cₓ=1.30、板面满偏载，40 mm 实测支承。LC5 静刚度通过。LC8 下挠 31.8318 mm，低于 48 mm 专项限值，总位移 50.5822 mm 单列。LC9 最小净距 243.6286 mm，要求 150 mm。主域 A/B/C 通过。0E/0W，独立 RST 复核及两份 WLB 回执通过。模态、疲劳专项、屈曲及整车放行仍待核。

## 五项口径

1. **端载位置（研究约定）**　`nodes` 约 5 m 原端节点、`feet` 塔脚四点等分、`plate` 约 7 m P16 塔顶 L 形板均布面压。三组对照与两档偏载交叉，左右镜像，逐指标取最不利包络，保留控制组、方向、工况和测点。1B 仅覆盖单构型和左偏子集，继续保留三组包络。1C 已核对两种端载子集的左右及正反风。局部收敛、受载净距、三种端载全交叉复核前，不将 `plate100` 定为正式训练基准。
2. **额定与偏载（研究约定）**　母型 1600 kg = 15.69064 kN，中部 800 kg、左右端各 400 kg，旧 LC2 只有中部及单端，实际 11.768 kN。跨断面额定 20 kN。下表比例均以额定值为分母。按各区保存比例、力、作用中心、共同参考原点 O、合力 ΣF 和力矩 Σ[(r−O)×F]（N、mm、N·mm），面压按实际受载面积分，不能只记 `live_total_n`。

   | 工况 | 中部 | 受载端 | 另一端 | 活载合力大小 |
   |---|---|---|---|---|
   | 均衡 | 50% · 10 kN | 25% · 5 kN | 25% · 5 kN | 20 kN |
   | 75% 偏载 | 50% · 10 kN | 25% · 5 kN | 0 | 15 kN |
   | 100% 偏载 | 50% · 10 kN | 50% · 10 kN | 0 | 20 kN |

   **本机已验证规范**　JT/T 1430—2022 §5.1.3 总额定 ≥15 kN、任意位置集中 ≥3.5 kN。附录 A.4.3 动载 1.25×、A.4.4 静载 1.5×。**研究约定**　c3 的 LC3/LC4 按 3.5 kN 集中与 16.5 kN 人员均布分别乘倍率，合计 25/30 kN。按力臂选 P16 外角，三块额定承载面等压。**待核原件**　最不利位置、人员分布及 LC7 脚印适用依据。GB_50429 知识块 100×100 mm 与主模板 200×200 mm 均已实算并独立积分面积。
3. **工作风载**　研究约定保留 125 Pa。按本机已验证规范独立校核 JT/T 1430—2022 §5.1.4 的 13.8 m/s（GB/T 3811—2008 式 10，`p=0.625*v_s^2`，119.025 ≈ 119.0 Pa < 125 Pa）及表 15 内陆一般工作态 150 Pa（表列 15.5 m/s）。逐组记录风速及来源、风压、体型系数 C_x、有效迎风面积 A_net。1C 全包络按梁端从属投影权重分配，前后片正向 (1, 0.7)、反向 (−0.7, −1) 均除以 1.70。1.30 为研究基线，1.70 为表 16 单片直边型钢平面桁架的对照。矩形方管双片遮挡及三角形桁架适用性待核。未单跑 13.8 m/s。
4. **挠度与应力**　分列额定载荷静刚度（本机已验证规范 JT/T 1430—2022 表 3，跨中与悬臂端钢 L/800、L′/400，铝 L/500、L′/250）、组合工况总响应、任务专项（研究约定，例如 48 mm）。固定记录跨中、左悬臂端、右悬臂端、端塔顶、全局最不利点，注明跨度、悬长、节点、方向及基准。禁止用 14.678 mm 跨口径对比。GB/T 3811—2008 表 20 确定组合，表 22 给出安全系数（本机已验证规范）。按 Q355B 屈服 355 MPa 换算，A 无风 n=1.48 对应 239.9 MPa，B 有风 n=1.34 对应 264.9 MPa，C 特殊或非工作 n=1.22 对应 291.0 MPa。含风 LC2 若用 239.9 MPa，必须标为保守专项筛选值。
5. **质量（研究约定）**　并列总装 CAD、悬挂净实体、FEA、未映射残差（同范围悬挂净实体减 FEA），单位 kg。逐项追溯残差，严禁将残差整块集中补重到跨中。

## 斜臂与踏步

2B 用 143 个原生文件逐一比对 SHA-256，独立打开母型副本。两侧桁架 2 和四根 P5 的总装轴向在水平、竖直方向的绝对分量为 45/53、28/53。**结构弦杆倾角为 atan2(28,45) = 31.890791802°**。沿臂调长和 P13 阵列平移沿此方向计算。

**踏步特征基准为 32°**。桁架 2 局部坐标下，母型 12 根 P13 的 44 mm 平面边均给出 32°，P18 的 D5@草图2 为 122°，扣除直角后吻合。两种基准相差 0.109208198°。P17 基准宽、高为 425、258 mm，两列阵距为 509.5467 mm。只有阵距增量按 32° 投影到宽、高，独立上端踏步保留原尺寸。具体变体的配合偏差留在实测记录中。见[2B 证据](wave2_2b_sw_blindzone.md)。

GB 50017—2017 §13.2.1（本机已验证规范）主支管夹角不宜小于 30°，按 ≥30° 筛选，节点夹角与整臂倾角分别检查。GB 4053.2—2009 钢斜梯 **待核正式标准原文**，30°～75°、优选 30°～35°、经常双向 ≤38°、偶尔 ≤42°，550 ≤ g+2r ≤ 700 mm。2E 末尾研究约定为 30°～45°，优先 30°～38°，保持踏步面水平，联动踏步宽 g 与步高 r，按通行频次进一步收窄。

## 层级 C（研究约定）

- `INPUT_INCOMPLETE`　缺少或冲突的输入须补正。
- `GEOMETRY_INFEASIBLE_WITHIN_SCOPE`　在声明的几何范围内已查明无可行布置。
- `MAPPING_REVIEW_REQUIRED`　几何、支承、载荷或测点映射证据不足。
- `MECHANICS_FAILED`　有效力学结果违反明确的判据。
- `BUDGET_EXHAUSTED`　预算耗尽，尚不能判定范围内无解。
- `VERIFIED_PENDING_REVIEW`　约定检查通过，仍须人工工程复核。

## 2A 历史设计空间与拒判边界（截至 2A）

[共享数据](../ThesisExperiments/Ch5_CrossSectionDesign/design_space_contract.json)由 Ch5 和桌面桥接层共用。[重分类报告](wave2_2a_212_reclass.md)与[逐行证据](wave2_2a_212_reclass.json)保留三个有限窗口、额外敏感性及失败见证。历史 1D 实算保留原版本。

| 层级 | 判据 | 证据含义 |
|---|---|---|
| 搜索 | 正整数节数、有限单侧调长，矩形管 b、h 均大于 2t 且 t > 0。默认窗 2～7 × 3～7，可按轴扩窗或锁定。支持 S0～S6、自定义截面、分区材料、受控构型标签 | 40～200 mm 为扩展参数示例。默认调长半径 100 mm 可调整。模板外构型只作研究提案 |
| APDL | 名义 2～7 × 3～7 通过 30 组离线检查。现有端节映射限 ±100 mm，连续内跨另有适用条件。每个变体仍须过 P12 和下弦审计 | 超域或审计失败返回映射待审。未运行求解的候选没有力学结论 |
| CAD | 仅按实际节数、补偿、臂长和截面精确匹配已绑定记录。5 组绑定几何证据，另外 36 组仅有未绑定回读 | 生成资格、历史参数见证、当前模型验收分别记录。6×5、4×7 及调长绝对值大于 100 mm 均待实测 |

自由轨保留每侧 600 mm 退距，缺安装位置须查吊点和加劲肋。左右轮廓分别计算，障碍物用带符号坐标。未改门架 7 按固定侧投影余量 85 − h mm 标记偏移需求。多材质须另核原生材料和板厚。新模式以层级 C 为判据，保留桌面阶段名。三档有布局数依次为 100、101、101。扩大调长与截面后另有 105 组命中，新增 4 组均需端节映射。任一有限搜索结论均不证明整类车辆物理无解。


## 2B 交付机器证据绑定

本批次实际修改目录为 E:\反力架\反力架\三六重工v2，分支为 feature-intelligent-design-v3，基线为 fbb48581a42599041f390864b08af9443bedab1e。2B 完整证据为 wave2_2b_sw_blindzone.json，SHA-256 为 516bbea38a2b38728734a7beccb6f4e3fa403a2209ea3a947b27bfa06a3b4dcb。可读报告为 wave2_2b_sw_blindzone.md，SHA-256 为 1f5f0ff24eebab64267358d083fbfdfac68a73422d468954e2be8f6f642f0d63。

### 角度锁定

- 主结构弦杆角度为 atan2(28,45) = 31.890791801845708°，来源为 OEM 桁架 2 和 P5 轴向。
- 踏步特征基准为 32°，来源为 P13 局部 44 mm 平面边和 P18 D5@草图2 = 122° 减直角。
- 两者差值为 0.10920819815429184°。
- 31.890791801845708°用于结构斜臂、臂长调节和阵列平移。32°只用于踏步阵距在 P17 上的投影。

### 几何和映射锁定

- 2A 的 151 组通过、36 组下弦折返和 2 组 P12 站位问题经 2B 重放后为 189/189 通过。
- P20 根座、第一竖腹杆和外端阵列作为统一物理锚点。
- 0.05 mm 竖向连接保护和 0.6 mm 接头合并保护均保留。
- 连续轨距探针为 22 个，数值零点为 0.000002 mm。4200.5 mm、4350 mm 和 4450 mm 的单侧补偿分别为 0.25 mm、75 mm 和 125 mm。
- 原有固定轨盲区 111 组。首次命中 51 组，其中扩臂长 5 组（±150、±200、±300 mm 分别命中 2、2、1 组），纯平段 42 组，平段与扩臂长联合 4 组（B07、B19、B31、B43），平段与走道联合 0 组。单项独立集合的并集为 47 组，等于 |arm_delta| ≤ 100 mm 的平段独立集合，另加上述联合 4 组才是 51 组。尚有 60 组未命中。半径筛查通过 44 组，7 组保留为负例。
- custom_outer_flat_mm 只属于 APDL_CONCEPT。walkway_range 为搜索参数，不代表原标准母型具有任意走道调节能力。

### CAD 和 MAPDL 边界

- 6 个 SolidWorks 26.0.0 副本完成双级验收并绑定到 cad_verified_domain。原生干涉仍保留，整车和工程放行均为 false。
- 4 个 11 步 MAPDL 算例完成独立 RST 审计。6 个大结果共 1438121984 字节完成 WLB 归档，pending 为 0。
- 7 个失败诊断算例的 10 个大文件共 3021012992 字节留在 E 盘，不属于待归档项。
- FATIGUE_ESTIMATED 和 MODAL_NOT_RUN 仍保留。焊接、疲劳、模态、整车工程放行和登乘路径不由本批次锁定。

## 2C 截面、偏心和质量证据锁定

[2C 可读报告](wave2_2c_section_material_portal.md)与[原始证据索引及实例账](wave2_2c_section_material_portal.json)同属 0A-2C。前文按 1B～2B 当时口径封存。历史质量空项以本次补账为准，旧结果未回写。

| 文件 | SHA-256 |
| --- | --- |
| 2C 报告 | `3918afed158fe4362a1333f1009d5404ae08ca05966e0e3f49529ddac857ed10` |
| 2C 证据 | `e7da00233d45a18f1fa49557948c3b114666b9c6883dc79ce705d0dec9e0a8be` |
| 当前 [design_space_contract.json](../ThesisExperiments/Ch5_CrossSectionDesign/design_space_contract.json) | `ffcfefea65db578c08747a868c9a9c6a0bdfd377dccd31f8ad0aa7af27d1375f` |

### 域与结构

- 40–200 mm 名义库新增 91 个命名项，连同 S0–S6 为 98 个，允许自定义。4×5 参考构型 43 项通过强轴和离线 APDL，29 项兼过连接筛查。实测域保留原 11 项，新增 7 项，重复 S0 对照不重复计数。双级参数证据只覆盖记录中的精确尺寸、材料、构型和偏移。
- B、H 均须大于 2t。钢箱壁净宽厚比和方矩管节点最大外缘宽厚比分开校核，均按 40√(235/fᵧ) 作静力预筛。默认外角半径 2t、座宽 30 mm、孔端净边 10 mm。铝局部稳定和直接动力荷载另核。
- 以 P35 为参照。h ≤ 85 时偏移 o = 0，h > 85 时 o = h − 85 + 5 mm，固定和活动投影分别为 85 − h + o、105 − h + o。85 mm 为贴边审查点。100 mm 高时 P17 加厚 20 mm、P2 延至 1222 mm，吊板和销孔随动，固定侧由 −15 变 +5 mm，轨距保持 4200 mm。4×5 与 4×7 同截面对照均消除 4 个固定门架 7 与 P34 的干涉区，各减少 74,591.72 mm³，未清除整车干涉。
- `SECDATA,H,B` 和 ASCII 不变。四个支承点向 −Y 移 20 mm，用 `CERIG,ALL` 传递偏心，R27 质量为 0。四个 R26 在实测增量形心处共增加 12.589977 kg。外部门架不入悬挂梁网格。每台 H100 以 RST 验证 44 组刚臂六自由度。SEC21/22 依实测斜腹杆外壁、内腔与壁向同步投影，首轮 6 例只作对照。

### 材料、响应与质量

- 主域按冻结材料卡评估 A/B/C，系数 1.48、1.34、1.22。高屈强比钢另列 GB/T 3811 式 28 敏感性。铝按项目热影响区 120 MPa 预筛。LC5 钢为 L/800、L′/400，铝为 L/500、L′/250。48 mm 仅为专项下挠。Q460C 和 6061-T6 分区副本的 P16 读回 5 mm，其他板 4 mm。Q460D 原生赋材未通过。
- 按相同修正版截面、20 kN、125 Pa、Cx = 1.30、承压 40 mm 的 11 步结果，4×7 从 S0 改为联动 H100，LC8 下挠 45.3840→36.4536 mm，合位移 72.2301→56.3547 mm。悬挂增重 627.646 kg，LC9 净空 248.4598→233.2434 mm。钢铝混合方案 B 组及下挠超限，最小竖反力 −2106.85 N。
- 4×5 S0 臂差 −150 mm 主入口已验证。G13 原桥实际为 4×4，吊环螺栓投影 104.8099 mm，未入域。G04 每侧 +1150 mm 保持 15 kN 周边对照和原壁向，加载净空 146.2511 mm。固定装配仅作质量计量，仍为 `APDL_CONCEPT`。
- 四账保留总装 CAD、扣除 108 个外门架实例的悬挂净实体、梁壳及 MASS21 分截面质量、净实体减 FEA 的有符号残差。未用差额补重。11 套 7882 个实例关联 27 份账，含 1B、1C、1D 的 11 份与 2B 的 1 份补账，`by_role` 对照部件白名单将过渡立柱单列为 SEC18。
- 15 个有效归档算例、165 步，均 0E/0W，独立 6-DOF、EMS、位移与净空重读。WLB 15 份 RST 共 5096079360 字节，pending = 0。3 例求解诊断和 1 例生成宏前拒绝保留在 E 盘，未入有效数。
- 干涉计数区分实体区与去重实例对，体积容差 0.01 mm³。2B N65b 为 +33/−6，N47b 为 +16/−0。焊缝、疲劳、模态、接触防抬、全行程和人员通行仍未放行。整车与工程放行均为 false。

## 2D　多轮廓断面与旋转加载净空

[工程报告](wave2_2d_complex_profiles.md) · [六例逐步复核、哈希和回执](wave2_2d_complex_profiles.json) · [断面示意](wave2_2d_complex_profiles.svg)。本节以 `3ef1583` 为基线。此前各节沿用封存时的原始口径。

- 轨道中点为 X 零点，梁底基准独立声明。桥体与障碍物各自闭合，允许中线留空、左右支承面不同和多肋凹槽。逐边编号从 0 开始。图纸必须显式提供比例、单位、基准、轨道、逐段顶点、支承和障碍物并确认，缺项或冲突返回 `INPUT_INCOMPLETE`。
- 保留 `clearance` 作为旧梁节点半宽对照。加载净空以 `clearance_3d` 为准。BEAM188 采用 I、J、M 二次插值，K 为可选定向点，局部 y/z 半尺寸来自 RST。主弦仍为 `SECDATA,H,B`。三向弧度转角与两端 SMISC 扭率及曲率交叉复核。每梁四角、四边中点初取 9 站，SHELL181 双面边与对角线初取 5 站，再按轨迹下界加密。逐轮廓计算带符号距离，内部为负。
- 1C 归档重读仍为 LC9 右侧控制。c2 从 148.0887 变为 148.0525 mm，c3 从 147.8498 变为 147.8048 mm。两例由节点 2224 转为单元 2163 内部角点。每步记录全部梁节点六自由度哈希，控制梁另存 I、J、M 原始坐标和六分量读数。
- 新增 4 组 44 步，20 kN、125 Pa、Cx=1.30、P16 承压 40 mm。三种代表断面的三维净空依次为 263.6253、200.3297、262.6052 mm。右凸缘反例由节点筛查的 155.6961 mm 降至 149.6253 mm，缺 0.3747 mm，层级 C 在限定候选内拒绝。保持同一内点与控制轮廓并单独去掉转角仍只有 149.6439 mm。四例均 0E/0W，通过六分量、EMS、位移独立复核。WLB 新归档 4 份 RST，原路径重读一致，待归档 0。
- 断面沿 Z 等截面延伸。仅验证悬挂结构线性静力及上述轨迹。复用 2C 已绑定车体的计量输入，未扩充原生 CAD 域。连续面内点、桥车耦合、焊接、登临、模态、疲劳、接触和全行程均待复核，整车与工程放行均为 false。
- 本批构建 0 警告、0 错误。RagEntryChecks 68 项、PairedV3Checks 302 项（含 4 份真实登记只读回验）、Ch5 递归 356 项（含新增 36 项）、v3 决策 5 项、归档 26 项及存储入口 10 项通过。归档轮转测试显式错开两张临时回执时间，生产归档模块未改动。C# 实盘回验与 Python 整份 RST 重读应串行执行，同读一份结果时曾出现 Windows 文件占用，串行复查通过。只读快照、主程序及检查回执摘要见机器锁的 `wave2_2d.validation`。

## 2E precise repair lock

The `0A-2E` lock is the single authoritative 2E record. It covers the wave 2 batch 2E repair and keeps `engineering_release=false` and `whole_vehicle_verified=false`. There is no temporary `_2e.json` lock.

The 2E screen evaluates independent `n2_left` and `n2_right` values, a 610 mm half-bay on either side, and controlled arm angles from 30 deg through 45 deg. Stair geometry uses `g = r / tan(theta)` with `r = 185 mm`. The sampled angles are 30, 31.890791802, 32, 34, 36, 38, 40, 42, and 45 deg.

### 2E reassessment of 60 fixed-rail blind zones

| layer | unlock count | detail IDs |
|---|---:|---|
| search_domain | 1 | G21_new |
| apdl_concept_domain | 1 | G21_new |
| cad_verified_domain | 0 | none |

The reassessment covered 60 rows and 233280 candidate combinations. Fifty-nine sections remain unresolved. The primary reason distribution is `MAX_REACH=46` and `MIN_CLEARANCE=13`. The APDL concept representative for `G21_new` uses N2 7/7, a 610 mm half-bay on both sides, 45 deg, 184.640 mm minimum planar clearance, and 3266.147 mm maximum reach. Its mapping status is `MAPPING_REVIEW_REQUIRED`. No candidate is included in `cad_verified_domain`.

### 2E four-topology comparison

| topology | FEA mass kg | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | 3D clearance mm |
|---|---:|---:|---:|---:|---:|
| standard | 5456.583 | -15.239 | -15.611 | 120.592 | 259.952 |
| FRXFR | 5465.276 | -23.436 | -23.436 | 147.766 | 253.771 |
| K_BRACE | 5506.330 | -13.624 | -14.129 | 100.884 | 259.954 |
| X_BRACE | 5573.432 | -13.056 | -13.612 | 102.936 | 259.948 |

### 2E repaired angle, asymmetry, half-bay, and collision control

The three positive cases use the repaired P11/P18 support coupling and P16 end-tower following behavior. The wide-flat case is a collision control with a healthy structural response.

| case | FEA mass kg | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | minimum LC2 support RFY N | LC7 peak stress MPa | 3D clearance mm |
|---|---:|---:|---:|---:|---:|---:|---:|
| asymmetric_half_x | 5653.107 | -16.547 | -16.709 | 122.542 | 7623.106 | 157.939 | 757.034 |
| angle_36 | 5262.401 | -13.718 | -13.902 | 115.116 | 5406.359 | 157.991 | 757.036 |
| angle_42 | 5632.004 | -12.261 | -12.359 | 112.716 | 6943.497 | 115.193 | 757.800 |
| wide_flat_36_control | 5262.401 | -13.718 | -13.902 | 115.116 | 5406.359 | 157.991 | -209.246 |

The positive-case LC2 A/B/C stress values are 136.129 / 237.116 / 182.872 MPa for `asymmetric_half_x`, 72.240 / 118.753 / 82.169 MPa for `angle_36`, and 73.415 / 116.238 / 82.981 MPa for `angle_42`. The corresponding limits are 239.9 / 264.9 / 291.0 MPa.

### Retained obsolete diagnostic records

These three directories remain on E: unchanged. They document the original defect and are excluded from positive-case acceptance.

| directory | status | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | 3D clearance mm |
|---|---|---:|---:|---:|---:|
| `asym_half_x_36_p11beamnearest3_2e` | DEPRECATED_DIAGNOSTIC | -16.767 | -114.781 | 310.746 | 230.754 |
| `angle_36_p11beamnearest3_2e` | DEPRECATED_DIAGNOSTIC | -14.969 | -115.243 | 308.515 | -28.477 |
| `angle_42_p11beamnearest3_2e` | DEPRECATED_DIAGNOSTIC | -14.250 | -115.247 | 308.468 | -177.421 |

### CAD, RST, and archive boundary

The 11 SolidWorks saved-copy checks remain separate from APDL concept evidence. `cad_verified_domain` remains empty. The 2E result ledger contains 8 valid large-result records and `pending=0`. The three positive cases satisfy the LC2 beam/global displacement difference below 5 mm, positive support reactions, the A/B/C stress limits, and loaded 3D clearance of at least 150 mm. Engineering release remains false.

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

## 3B 统一闭环、修订复核与加载净空修复

基线 `0c66d00`，运行批次 `wave3_3b_20261220`。3B 控制协议沿用 0A-3A 静力求解口径。全部算例以毫米、牛顿和兆帕计量。未调用线上 LLM。

### 1C 实算复核

固定 4×5、轨距 4200 mm、Q355B、20 kN、bearing 40 mm、全板端载 plate100。桥面宽 16410 mm。复用 1C 的桥形与 P16 实测表，SHA-256 为 `f05df1c6f10c63b57b39e9040080635563e04e765e36a0b23cf52a85d91cb336`。1C 和 2D 封存文件记录了不同的风荷载、LC7 足印和试验载荷分配，plate100 表示端部偏载比例 1.0。

- c2 采用 125 Pa、Cx 1.30、LC7 足印 200 mm、`legacy_scaled`。
- c3 采用 150 Pa、Cx 1.70、LC7 足印 100 mm、`jtt1430_split`。

两例均由 70×70×5 开始，在 LC9 右侧 G4 塔架单元 2163 控制。先试全局加厚至 6 mm，实测净空进一步下降。控制器随后改为 80×85×5，满足加载净空下限 150 mm。以下为旋转后截面外缘与桥形的最小距离，单位 mm。结论仅限本次候选集，未证明全局最轻或最优。

| 工况 | 原净空 | 原裕量 | 70×70×6 | 80×85×5 | 修后裕量 | 控制单元 |
|---|---:|---:|---:|---:|---:|---:|
| c2 | 148.0525 | -1.9475 | 147.7430 | 158.6016 | +8.6016 | 2163 |
| c3 | 147.8048 | -2.1952 | 147.5223 | 158.4090 | +8.4090 | 2163 |

另设两组 200 mm 足印、`jtt1430_split` 的单独对照，各自实算 70×70×5 与 80×85×5。`c3_200` 保留 150 Pa、Cx 1.70。`c3_200_matched` 改为 125 Pa、Cx 1.30。两组都不替代封存 c3。

- `c3_200` 从 147.7721 mm 提升到 158.4098 mm。
- `c3_200_matched` 从 148.0190 mm 提升到 158.6016 mm。

### 独立 RST 审计

各行均为 11 步、0E/0W。力残差不高于 0.01 N，力矩残差不高于 2.0 N·mm，LC2 全局与梁位移差不超过 5.0 mm。A/B/C 限值为 239.9 / 264.9 / 291.0 MPa。LC5 跨中和悬臂限值为 5.25 / 18.1731 mm。支承列取 11 步共 44 个竖向反力的最小值。

| 验收对象 | 3D 净空 mm | 力 N | 力矩 N·mm | LC2 全局 / 梁 mm | A / B / C MPa | LC5 跨中 / 悬臂 mm | 最小反力 N |
|---|---:|---:|---:|---:|---:|---:|---:|
| c2 | 158.6016 | 0.0025116 | 1.2157255 | -23.5023 / -23.5023 | 80.4102 / 138.7435 / 91.3469 | 0.1606 / 2.6727 | 4454.29 |
| c3 | 158.4090 | 0.0033387 | 1.6205857 | -23.9169 / -23.9169 | 80.2774 / 143.8250 / 119.9821 | 0.1568 / 2.6722 | 3495.60 |
| c3_200 | 158.4098 | 0.0036008 | 1.7466930 | -23.9172 / -23.9172 | 80.4102 / 144.1184 / 120.2338 | 0.1606 / 2.6727 | 3495.75 |
| c3_200_matched | 158.6016 | 0.0018495 | 0.8747633 | -23.5023 / -23.5023 | 80.4102 / 138.7435 / 120.2338 | 0.1606 / 2.6727 | 4454.29 |
| Base45 | 253.0367 | 0.0027502 | 1.3211314 | -25.9576 / -25.9576 | 90.7470 / 157.1595 / 103.5073 | 0.1725 / 3.1410 | 4447.46 |
| Wall6 | 252.7652 | 0.0039643 | 1.8918288 | -24.5703 / -24.5703 | 88.9801 / 153.4203 / 101.1691 | 0.1808 / 2.8134 | 4447.69 |

### 控制与最终验收边界

- 每个修复工况的决策、评价、修订预算分别为 3、3、2，实际为 2、2、1。硬锁在求解前核对。Clean PI-GP 使用 3A 封存的 42 条去重样本。`IN_DOMAIN_HIGH_CONFIDENCE` 只参与排序。c2 先按尺寸改动量、再按预测质量排序。`BORDERLINE_ACTIVE_VERIFY_REQUIRED` 和 `OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY` 均绕过代理结论。c3 原工况直接实算。
- c2、c3 和 200 mm 对照的修复状态均为 `APDL_CONCEPT_VERIFIED_PENDING_CAD`，`cad_verified_domain=false`。2C 的 H85a 提供截面参数见证，其桥面宽与 1C 不同，未将其提升为同构型 CAD 验收。
- 原生 SW 2018 正例单独使用 2E 的 Base45 与 Wall6 流线型桥形。2E 原注册记录没有当前必需的口径版本与力矩容差字段，本批用原设计和原实测表重新求解 `review_base45`，再读取 `structure-readback-1`，检查保存重开、零件哈希、联动件、内外壁和实测表。全局壁厚 5→6 mm 共 12 项尺寸变化，`validate_interactive_edit` 与差异映射均为 `MAPPED`。本批生成新宏并重新求解 `review_wall6`。最终状态为 `CAD_READBACK_MAPPED_ANSYS_VERIFIED`，层级 C 为 `VERIFIED_PENDING_REVIEW`，`cad_verified_domain=true`。该验收只适用于这份回读与载荷组合。
- 原生 IR 摘要为 `6f45a507634f40979c38ed581a097301a9d3c1ebae3c1e67c4652aa899770937`，修订设计文件摘要为 `285f971a7d4f7059ec45155f545a1517e4d0a6e9a907932a45220073e6412c21`，ASCII 宏摘要为 `afd5c201d4e65f251a904bae328d6ad4fef8200dc154d644b1acf31d1fb78ff6`，RST 摘要为 `1b0c83088022e09c3f6f51e569fa602123b9e640c16073b78aae83641019ae9d`。主弦强轴顺序为 `SECDATA,H,B`。
- Partial6 检出 `NONUNIFORM_CHORD_WALL`，返回 `MAPPING_REVIEW_REQUIRED`。轨距改为 4300 mm 和实测 CAD 总质量超过 6400 kg 的请求分别返回 `HARD_LOCK_VIOLATION:rail_gauge` 与 `HARD_LOCK_VIOLATION:mass_cap_hard`。仅凭代理预测请求最终验收返回 `MAPPING_REVIEW_REQUIRED`。三类拒判均未发起求解。
- 按 500 mm 目标重放同一实算序列，`evaluation_budget=1` 时返回层级 C `BUDGET_EXHAUSTED`。已评 1 个，剩余 2 个，保留首个未通过记录。没有复用修改前的通过状态。
- 静力与加载净空通过不代表整车、模态、疲劳、局部峰值收敛或工程放行。所有状态均保持 `engineering_release=false` 和 `whole_vehicle_verified=false`。

### 复现与归档

通过 `dynamic_case_registry.py` 在 E 盘串行求解并由既有归档入口提交 WLB。本批归档 13 份 RST，其中 10 份用于正式链和对照，另有 3 份使用 2E 支承表的探索记录单独保留，未计入 1C 验收。`sealed_c2_80x85x5` 登记文件最后一次原子替换遇到文件占用。核对注册器临时文件与完整输出哈希、回执后续写完成，并通过 `verify_registration`，没有重复求解。WLB 待归档 0。新增 Python 测试 23 项，C# 断言 46 项。

`wave3b_evidence.py --offline` 核对源文件、登记、原路径哈希、保存的审计和报告。无参数运行时另行重读正式 RST。两种模式校验同一份 `wave3b_evidence.json`，SHA-256 为 `fcf01c72730dab2f22f191fd6648f115712f4dbd18fa33aa0f9346d2c88ec388`。
## 3C 统一工程知识库、多模型接入、动作扩展与主界面闭环

本节对应 wave3c_evidence.json，版本为 0A-3C，基线 e96cf5f。
六类只读工程知识库均返回 1 条结构化命中，命中数为
standards=1 / cases=1 / mother_vehicle=1 / parameter_constraints=1 / functional_modules=1 / simulation_knowledge=1。
每条命中都保留 StoreId、SourceId、Title、Snippet 和 Provenance，案例源只读 clean_pigp_v3_dataset.csv，显式排除 217 条 QUARANTINED 旧样本。

自定义材料从 JC_CUSTOM_MATERIALS_PATH 优先读取，缺失时回到 %LOCALAPPDATA%/SanliuIntelligentDesign/custom-materials.json，再缺失则保持内置材料卡逐字节结果。字段校验 fail-closed，合法材料带有 isCustomAiRetrieved=True、custom_material_source=True 和 native_sw_material_review_required=True。自定义材料使用真实 E、rho、yield 物理先验，特征域外返回 OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY，不会静默回退 Q355B。

模型 ID 允许 gpt-*、deepseek-*、qwen*、claude-*、gemini-*、glm-*、doubao-* 和 org/model:tag 等安全 ID，保留模式、协议、HTTPS 或本地回环 URI 与路由指纹校验。3C 回归实际覆盖 deepseek-reasoner 与 qwen-max，非法空白、空格、换行和注入字符均拦截。

决策动作 PROPOSE_TOPOLOGY 只允许 standard / FRXFR / K_BRACE / X_BRACE 与 30°–45° 连续倾角，输出范围固定为 APDL_CONCEPT，不进入 cad_verified_domain。RELAX_CONSTRAINT 只形成包含 field、current_value、proposed_value、reason 和 requires_user_confirmation=true 的提案，控制器强制返回 CLARIFICATION_REQUIRED，不改硬锁，不启动求解。

主窗口保持 4 张欢迎卡和原有 RoleDisplay 取值。断面抽屉按 1–5 排列。需求框显示完整的四行预填文本，风嘴选项、高度标签和输入框成组排列。卡片 5 的母型模式锁定名义倾角 32°，另列实测弦杆轴线 31.8908°。概念模式允许在 30°–45° 内连续调节。卡片同时显示受控腹杆拓扑、Clean 0A-3A 三态 OOD、预算与硬锁、验收层级和六类知识命中摘要。待预筛和待验收为灰蓝色，可用和已验证为绿色，边界、占用中和待 CAD 为琥珀色，拒判和超限为红色。

离屏渲染输出 3 张 1920×1200 PNG。

- 主页 `E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/01_main_home.png`
- 抽屉首屏，卡片 1–3 与完整 2D 断面图 `E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/02_main_cross_section_drawer.png`
- 抽屉底部，卡片 4–5 与闭环控件 `E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/03_main_cross_section_3c_card.png`

本地 Python 3C 测试 5 项，C# 3C 断言 13 项，非 GPT 模型 2 个，拓扑与松弛动作协议测试 5 项。在线与离线证据均不调用线上 LLM，wave3c_evidence.json SHA-256 为 8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008，两种模式必须逐字节一致。
