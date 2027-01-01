# 第 4–6 章论文插图与逐项数据

`engineering_release: false`　研究验证稿。实验统计、静态装配和数值复核的适用范围分别列明。

使用 [Origin 2024 可编辑工程](V5_Ch4_Ch6_ThesisFigures_Origin2024.opju) 查看原生坐标、图层和曲线，使用 [Excel 源数据](V5_Ch4_Ch6_SourceData.xlsx) 筛选、复算和定位原始文件。排版优先插入 PDF，需位图时用同名 600 DPI PNG。八张总图均有可编辑 SVG，六张定量图位于 `vectors` 子目录。独立图和局部放大图的 PDF、PNG、SVG 均在 `panels`。文末附核验方法和文件完整性清单。

## 插图索引

| 图号及完整图题 | 插图 | 像素（宽 × 高） | 尺寸（mm） | 来源编号 |
| --- | --- | --- | --- | --- |
| 图 4-1　规范检索与非法放宽拦截、三种需求解析方法的逐指标比较 | [PDF](Fig4_1_NormRAG_NeuroSymbolic.pdf) · [PNG](Fig4_1_NormRAG_NeuroSymbolic.png) · [SVG](vectors/Fig4_1_NormRAG_NeuroSymbolic.svg) | 4320 × 1780 | 182.88 × 75.35 | R S |
| 图 5-0　统一神经符号图语法、域外不确定性门控与双环自适应升级机制 | [PDF](Fig5_0_V5_Unified_Architecture.pdf) · [PNG](Fig5_0_V5_Unified_Architecture.png) · [SVG](Fig5_0_V5_Unified_Architecture.svg) | 4320 × 3420 | 182.88 × 144.78 | R P E0 E A C H + P.grammar |
| 图 5-1　十四座桥的六臂配对消融与跨桥知识积累及内环实评 | [PDF](Fig5_1_V5_Evolution_6Arm_Learning.pdf) · [PNG](Fig5_1_V5_Evolution_6Arm_Learning.png) · [SVG](vectors/Fig5_1_V5_Evolution_6Arm_Learning.svg) | 4320 × 1890 | 182.88 × 80.01 | E0 E L V P |
| 图 5-2　五目标帕累托前沿的质量与费用投影及共同推荐场景的决策后悔值 | [PDF](Fig5_2_Pareto_Negotiation.pdf) · [PNG](Fig5_2_Pareto_Negotiation.png) · [SVG](vectors/Fig5_2_Pareto_Negotiation.svg) | 4320 × 1780 | 182.88 × 75.35 | N F Q |
| 图 5-3　设计中途变更的分类型处理率及配对比较 | [PDF](Fig5_3_Steering16_HotReconfig.pdf) · [PNG](Fig5_3_Steering16_HotReconfig.png) · [SVG](vectors/Fig5_3_Steering16_HotReconfig.svg) | 4320 × 1680 | 182.88 × 71.12 | T |
| 图 5-4　十个拼接法兰站的多保真升级与两车原生有限元交叉验证 | [PDF](Fig5_4_MultiFidelity_M1_NativeVV.pdf) · [PNG](Fig5_4_MultiFidelity_M1_NativeVV.png) · [SVG](vectors/Fig5_4_MultiFidelity_M1_NativeVV.svg) | 4320 × 1780 | 182.88 × 75.35 | M A J |
| 图 5-5　三维障碍下的跨桥修复、候选权衡与原生装配静态净空 | [PDF](Fig5_5_Champion_Reasoning_3D_Composite.pdf) · [PNG](Fig5_5_Champion_Reasoning_3D_Composite.png) · [SVG](Fig5_5_Champion_Reasoning_3D_Composite.svg) | 4320 × 4020 | 182.88 × 170.18 | E N F C A H + IMG1–5 |
| 图 6-1　三路二维出图的几何、尺寸、排版、属性一致性与单目标耗时 | [PDF](Fig6_1_Ch6_3Way_2DDrawing.pdf) · [PNG](Fig6_1_Ch6_3Way_2DDrawing.png) · [SVG](vectors/Fig6_1_Ch6_3Way_2DDrawing.svg) | 4320 × 1780 | 182.88 × 75.35 | D |

统一白底，坐标轴采用四边黑框，边宽 0.91 pt，主刻度向内 3.15 pt。中文用宋体，拉丁字母、单位、数字和数学符号用 Times New Roman。成图按原幅宽 182.88 mm 核验，最小字号出现在局部放大图。缩放插入时应同时检查实印字号。

科研图的数据系列和机理图连线限用深海蓝 `#0F4D92`、砖红 `#B64342`、青碧绿 `#2A8C82`、浅冰蓝 `#A9C8E2` 和紫罗兰 `#7C3AED`。黑色用于坐标、框线及文字。白底、空心标记和线条间留白用于缩印辨识。实景保留原始颜色。

## 建议图注与结论边界

**图 4-1　规范检索与非法放宽拦截、三种需求解析方法的逐指标比较**  
（a）18 套规范包共 99 条规则，单规范查找 99 题。词项重叠与 BM25F 的首位命中率分别为 90.91% 和 98.99%，平均倒数排名分别为 0.952862 和 0.994949。图中将平均倒数排名乘 100，连续量不加二项区间。非法放宽拦截 59/59，原表未提供词项法拦截基线。规范包含国家标准与行业标准，同一包可以含多项标准。
（b）各方法都使用同一组 30 题。单模型采用砖红底浅冰蓝斜纹，图例保留同向纹理。神经符号方法在严格匹配、下游通过、规范仲裁三个判据上分别为 27/30、29/30、30/30。三列为不同判据，不能解释为同一准确率连续提升。误差棒表示二项比例的 Wilson 95% 置信区间。  
[PDF](Fig4_1_NormRAG_NeuroSymbolic.pdf) · [PNG](Fig4_1_NormRAG_NeuroSymbolic.png) · [SVG](vectors/Fig4_1_NormRAG_NeuroSymbolic.svg)　数据表来源 R S

**图 5-0　统一神经符号图语法、域外不确定性门控与双环自适应升级机制**  
规范检索与约束仲裁为图语法提供边界。拓扑、支承、截面与材料、障碍净空四层共含 25 个字段，按独立选项计得 644,972,544,000,000 个理论组合。该数由预注册 JSON 的 `module_sha256["grammar.py"]` 锁定原语目录后按字段基数相乘，封存 JSON 没有直接列出组合总数。该组合空间尚未过滤相容性、几何和力学约束，演进试验还另有限定的可编辑字段。
马氏距离超过 3.0、标准差超过 0.12、安全概率低于 0.95，三者任一成立或硬约束、同桥拓扑锚点条件不满足时走外环。域内高置信候选由 PI-GP 筛选后仍需实评。V5.0 与 V5.1 单轮代理筛选最大观测值分别为 3.5498 和 4.4863 ms。3.55 ms 是 V5.0 数据的舍入上界，不能用于 V5.1 或全流程耗时。主流程和门控框为深海蓝，双环汇流和原生复核为青碧绿。“入选方案原生复核”仅覆盖封存的选定方案，末端箭头表示复核结果反馈至构型检查。  
[PDF](Fig5_0_V5_Unified_Architecture.pdf) · [PNG](Fig5_0_V5_Unified_Architecture.png) · [SVG](Fig5_0_V5_Unified_Architecture.svg)　数据表来源 R P E0 E A C H

**图 5-1　十四座桥的六臂配对消融与跨桥知识积累及内环实评**  
（a）按 B01–B14 共 14 座桥完整配对。NSGA-II 用浅冰蓝底正斜线，无记忆用紫罗兰底反斜线，打乱记忆用浅冰蓝实心。自由提案的可行率为零，按原比例标数，未人为抬高。在线因果臂可行 11/14，强规则 14/14。在线因果相对自由提案的可行性配对比较经 Holm 校正后 p = 0.00292969。相对无记忆、打乱记忆和强规则的可行性差异均未达到显著水平。首次可行分为首次通过的实评槽号，未通过记 7，均分越低越好。预注册 15 桥，B15 在请求预算用尽时未完成。仅报告可用配对的补充分析，未作失败填补。两版无效动作率按三条双环的全部已占用请求汇总，包含未完成桥已消耗的请求。提示格式和解析均有变动，不能把全部差异归于解析修复。
（b）左轴只用在线因果臂桥后快照，首桥至末桥活跃因果边 10 至 141，反模式数量 8 至 45。反模式的 4 条为首桥前的先验。右轴合并三条双环，触发 65 次，实评 62 次，通过 61 次，实评通过率为 98.4%。在线因果臂单独计为触发 27 次、实评 25 次、通过 24 次。仅在 B01 类别内将活跃边、反模式、触发和通过的符号沿横轴依次错开 -0.06、+0.20、-0.20、+0.12 个桥序间距。四者的桥号和纵坐标均按表 5-6 保留。  
[PDF](Fig5_1_V5_Evolution_6Arm_Learning.pdf) · [PNG](Fig5_1_V5_Evolution_6Arm_Learning.png) · [SVG](vectors/Fig5_1_V5_Evolution_6Arm_Learning.svg)　数据表来源 E0 E L V P

**图 5-2　五目标帕累托前沿的质量与费用投影及共同推荐场景的决策后悔值**  
（a）质量、采购运输费、制造工时、扰动风险、屈曲系数五目标前沿在质量与费用平面上的投影。原表 78 行，按场景与候选及物理输入去除三臂重复后 26 行，投影为 15 组不同坐标。同一点跨场景重合时优先显示选中解，其余以青碧绿圆点标单场景、砖红方块标多场景。蓝色倒三角标出 N01、N02、N04、N05 的谈判选中解，紫色正三角标出 N03。两幅局部放大图分别展开选中解附近的 6 个位置和 34 万元附近的 3 个位置。密集区只缩小符号，大小不编码性能。所有点使用实测质量和费用，不跨场景连线。
（b）仅纳入 N01–N05 三臂均有推荐的场景，按场景等权计算平均标量后悔值，越低越好。固定 NSGA-II 对应紫罗兰柱。V5 谈判、规则加权和固定 NSGA-II 依次为 0.000723297、0.041111879、0.081101587，后两者分别是谈判的 56.84 和 112.13 倍。N06 谈判提案无效，单列两条基线的结果。N07 拦截非法放宽，N08 待用户决策。缺值均未填零。  
[PDF](Fig5_2_Pareto_Negotiation.pdf) · [PNG](Fig5_2_Pareto_Negotiation.png) · [SVG](vectors/Fig5_2_Pareto_Negotiation.svg)　数据表来源 N F Q

**图 5-3　设计中途变更的分类型处理率及配对比较**  
固定规则正确处理 9/16，V4.3 神经符号热重构 16/16。两者有 7 个不一致对，精确配对检验经 Holm 校正 p = 0.03125。单轮模型同样为 16/16，与热重构比较 p = 1.0。正确处理包含按要求转人工授权或请求进一步决策。八类主题按变更语义事后归并，每类两例，仅作描述，区间为 Wilson 95%。  
[PDF](Fig5_3_Steering16_HotReconfig.pdf) · [PNG](Fig5_3_Steering16_HotReconfig.png) · [SVG](vectors/Fig5_3_Steering16_HotReconfig.svg)　数据表来源 T

**图 5-4　十个拼接法兰站的多保真升级与两车原生有限元交叉验证**  
（a）10 个法兰站按 CSV 原行序排列，简化利用率 1.035687–1.093583，全部高于 1.0。ANSYS 18.0 SHELL181 接触复核的单栓综合利用率为 0.551500–0.682738，均低于该门槛。两者为筛查指标与局部复核指标，不能将差值当作结构减载幅度。单栓采用 `shell181_bolt_util`，法兰名义应力和局部峰值分列。
（b）相对误差按 100 ×（原生结果 − V5 评估值）/ V5 评估值计算。峰值应力和活载悬臂挠度的最大绝对偏差为 0.392163%。两车质量偏差均小于 0.000001%，以近零标注。N05 步行基频原始偏差为 -0.021536475%，引线标数 −0.022%。细柱按纵轴比例绘制，零线位于柱下。B12、N05 的屈曲系数偏差分别为 -3.965%、-6.403%，意味着这两个样本中评估器高估屈曲系数，应用时需作保守复核。两车结果不足以确定通用折减系数。  
[PDF](Fig5_4_MultiFidelity_M1_NativeVV.pdf) · [PNG](Fig5_4_MultiFidelity_M1_NativeVV.png) · [SVG](vectors/Fig5_4_MultiFidelity_M1_NativeVV.svg)　数据表来源 M A J

**图 5-5　三维障碍下的跨桥修复、候选权衡与原生装配静态净空**  
（a）B12 以在线因果臂的原始实评槽号为序。第 1 槽同时出现 6 项失效，第 2 槽联合缩窄端塔、调整支承、增设空间支撑并加强弦杆后满足所列硬约束，后续四个内环候选均更重。折线为当槽候选质量，保留质量在首次可行后保持不变。原生装配质量 15,248.8 kg，右塔管槽静态净空 200.0 mm。
（b）N05 仅有 1 轮偏好输入，深海蓝细虚线连接 4 个候选的真实实评次序。选中第 3 个候选，较第 2 个减重 109.0 kg，工时减少 44.4 h，扰动风险指标从 0.9568 升至 0.9669。原生装配质量 12,924.8 kg，两处 OCCT 静态净空分别为 130.0 和 139.3 mm。右侧均为已封存的 SolidWorks 2018 原生视图，净空取自几何记录。三组青碧绿点为障碍面与构件的最近点，蓝色双向箭头沿三维最近点连线的投影绘制。左翼使用正投影视图，量取挑檐底角到踢脚板顶角的斜距。静态净空门槛 60 mm，未覆盖受载变形、动态扫掠与工程放行。  
[PDF](Fig5_5_Champion_Reasoning_3D_Composite.pdf) · [PNG](Fig5_5_Champion_Reasoning_3D_Composite.png) · [SVG](Fig5_5_Champion_Reasoning_3D_Composite.svg)　数据表来源 E N F C A H

**图 6-1　三路二维出图的几何、尺寸、排版、属性一致性与单目标耗时**  
（a）30 件零件与 2 个子装配。原生关联尺寸匹配 108/114，开源 STEP 三视图 76/114，语义 IR 51/114。单项按各自有效分母统计，无重叠率为 1 减记录的重叠率。图中的 BOM 一致指封存的属性一致性判据，未额外推断制造可用性。
（b）每个点为一个有计时的目标，组内横向展开按目标顺序，青碧绿空心圆、浅冰蓝空心方块配深海蓝描边、深海蓝空心倒三角依次对应原生关联、STEP 三视图和语义 IR。底层砖红细线表示算术均值。三路有效计时分别为 32、32、25。语义 IR 有 7 个目标缺图，其中 5 件零件和 2 个子装配。毫秒值只表示已有记录的单目标计时，不能直接用于整包加速比。源档称 `semantic_ir_mfg_pack`，未明示本次为 V5 独立重测，图中据实保留“语义 IR”名称。  
[PDF](Fig6_1_Ch6_3Way_2DDrawing.pdf) · [PNG](Fig6_1_Ch6_3Way_2DDrawing.png) · [SVG](vectors/Fig6_1_Ch6_3Way_2DDrawing.svg)　数据表来源 D

## 文件、数据与复核入口

### 图形页及原生数据

Origin 10.100178 只读重开确认 2 个工作簿、44 张工作表和 16 张原生图形页。`Evidence` 存放 28 张观察表。`PlotData` 以图页短名命名 16 张制图坐标表。区间端点用带空行分隔的原生 XY 折线表示，颜色值位于独立列，双轴页采用两个关联图层。`PlotData` 中分类图的横轴小数是组内排布位置。原生折线也用于可编辑斜纹、区间留白和近零柱引线，这些辅助坐标不计作实验观测。

| 图形页与同名坐标表 | 图页内容 | 证据表 | 图层数 | 绘图系列数 | 单图文件 |
| --- | --- | --- | ---: | ---: | --- |
| G41a | 规范检索与非法放宽拦截 | RAG | 1 | 3 | [PDF](panels/G41a.pdf) · [PNG](panels/G41a.png) · [SVG](panels/G41a.svg) |
| G41b | 需求解析的分项通过率 | Suite | 1 | 4 | [PDF](panels/G41b.pdf) · [PNG](panels/G41b.png) · [SVG](panels/G41b.svg) |
| G51a | 六臂配对消融 | Arms | 2 | 4 | [PDF](panels/G51a.pdf) · [PNG](panels/G51a.png) · [SVG](panels/G51a.svg) |
| G51b | 跨桥知识积累与 PI-GP 内环实评 | Learning | 2 | 4 | [PDF](panels/G51b.pdf) · [PNG](panels/G51b.png) · [SVG](panels/G51b.svg) |
| G52a | 五目标前沿的二维投影 | Front | 1 | 8 | [PDF](panels/G52a.pdf) · [PNG](panels/G52a.png) · [SVG](panels/G52a.svg) |
| G52zoom | 选中解局部放大 | Front | 1 | 4 | [PDF](panels/G52zoom.pdf) · [PNG](panels/G52zoom.png) · [SVG](panels/G52zoom.svg) |
| G52cost | 34 万元附近放大 | Front | 1 | 1 | [PDF](panels/G52cost.pdf) · [PNG](panels/G52cost.png) · [SVG](panels/G52cost.svg) |
| G52b | 共同推荐场景的决策后悔值 | Regret | 1 | 1 | [PDF](panels/G52b.pdf) · [PNG](panels/G52b.png) · [SVG](panels/G52b.svg) |
| G53 | 设计变更的分组处理率 | Steer | 1 | 3 | [PDF](Fig5_3_Steering16_HotReconfig.pdf) · [PNG](Fig5_3_Steering16_HotReconfig.png) · [SVG](vectors/Fig5_3_Steering16_HotReconfig.svg) |
| G54a | 法兰站升级前后的利用率 | Stations | 1 | 3 | [PDF](panels/G54a.pdf) · [PNG](panels/G54a.png) · [SVG](panels/G54a.svg) |
| G54b | 原生求解相对评估器的偏差 | VV | 1 | 3 | [PDF](panels/G54b.pdf) · [PNG](panels/G54b.png) · [SVG](panels/G54b.svg) |
| G54zoom | 静力偏差放大 (%) | VV | 1 | 2 | [PDF](panels/G54zoom.pdf) · [PNG](panels/G54zoom.png) · [SVG](panels/G54zoom.svg) |
| G61a | 出图质量与属性一致性 | Drawing | 1 | 1 | [PDF](panels/G61a.pdf) · [PNG](panels/G61a.png) · [SVG](panels/G61a.svg) |
| G61b | 单目标出图耗时分布 | Time | 1 | 6 | [PDF](panels/G61b.pdf) · [PNG](panels/G61b.png) · [SVG](panels/G61b.svg) |
| G55a | 右塔管槽的失效消除 | B12 | 2 | 3 | [PDF](panels/G55a.pdf) · [PNG](panels/G55a.png) · [SVG](panels/G55a.svg) |
| G55b | 双障碍下的候选权衡 | N05 | 1 | 4 | [PDF](panels/G55b.pdf) · [PNG](panels/G55b.png) · [SVG](panels/G55b.svg) |

`G52zoom`、`G52cost` 和 `G54zoom` 在合图中分别展开选中解、34 万元邻域和静力偏差。`G55a` 和 `G55b` 保留两张轨迹原图。`G53` 本身是全幅单图。单图与合图来自同一套原生数据路径、符号和边框。

### 源表目录

Excel 共 30 表。前两张为可跳转的“索引”和“来源”，其余同 `Evidence`。封存数值不截断回写。蓝色公式格共 145 个，含独立复算的初始缓存，打开时刷新。

| 工作表 | 内容 | 行数 | 源文件编号 |
| --- | --- | ---: | --- |
| RAG | 规范检索和强制边界 | 3 | R |
| RAG99 | 单规范查找的原始目标名次 | 99 | R |
| RAG12 | 跨标准复合检索 | 12 | R |
| Bounds | 非法放宽与从严对照 | 102 | R |
| Suite | 需求理解的三种方法 | 12 | S |
| Suite30 | 同题同模型回放 | 90 | S |
| Arms | 跨桥六臂完整配对 | 6 | E V |
| Paired | 逐桥六臂配对 | 84 | E V |
| Retest | 三条双环的全部请求 | 2 | E0 E V |
| Learning | 在线因果知识与三条双环的累计执行 | 14 | E L V |
| Regret | 共同推荐场景的平均标量后悔值 | 3 | N Q |
| N8 | 逐场景推荐与后悔值 | 24 | N |
| Front | 同池五目标前沿与谈判选择 | 26 | F N |
| Steer | 设计中途变更的分组处理率 | 27 | T |
| Steer16 | 中途变更的场景和处理记录 | 16 | T |
| Stations | 拼接法兰的升级与复核 | 10 | M A |
| VV | 原生求解与研究评估器的五项对照 | 10 | J A |
| B12 | 在线因果臂逐槽实评和保留解 | 6 | E A |
| B12Ops | 逐槽修改与封存的提案依据 | 10 | E |
| N05 | 谈判偏好下的候选实评次序 | 4 | N F |
| N05Pref | 双障碍谈判的偏好和硬边界 | 5 | N |
| Clearance | 原生装配质量及静态障碍净空 | 3 | A C H |
| Witness | 静态净空最近点及其原图投影 | 3 | C |
| Drawing | 三路出图的分指标计数 | 12 | D |
| Time | 单目标实际计时 | 3 | D |
| Drawing32 | 三路二维出图的原始测量 | 96 | D |
| Grammar | 预注册哈希所锁定的四层原语集合 | 4 | P |
| Gate | 不确定性门控与实测单轮筛选上限 | 2 | P E0 E |

### 封存数据及视图路径

数据文件路径相对于项目根目录。原生图像位于独立导出区。完整摘要见 [输入清单](audit/sources.json) 和 Excel“来源”页。

| 编号 | 文件 | SHA-256 前 16 位 |
| --- | --- | --- |
| R | `docs/v4_norms/v4_rag_benchmark_results.json` | `f209affe212691c5` |
| S | `ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v43_suite_a_neurosymbolic_summary.json` | `58aec101101275d8` |
| T | `docs/v4_wave2_llm/v43_steering16/v43_steering16_results.json` | `0072a6fc603c28e1` |
| E0 | `docs/v5_unified/evolution15/v5_evolution_results.json` | `87ec5d8d28213572` |
| E | `docs/v5_unified/evolution15_v51/v5_evolution_results.json` | `671d8090eef1f357` |
| L | `docs/v5_unified/evolution15_v51/learning_curve.csv` | `d709244dd484cb51` |
| V | `docs/v5_unified/evolution15_v51/verification.json` | `69f741c303280fac` |
| P | `docs/v5_unified/evolution15_v51/preregistration.json` | `64583c003bc81f96` |
| N | `docs/v5_unified/negotiation8_v51/v5_negotiation_results.json` | `5d20af649dcef0f8` |
| F | `docs/v5_unified/negotiation8_v51/v5_pareto_frontier.csv` | `272e3931976a2b17` |
| Q | `docs/v5_unified/negotiation8_v51/verification.json` | `5104adb728d3143c` |
| H | `docs/v5_unified/stage3_native_selection_v51.json` | `f9da304694f6f7b3` |
| M | `docs/v5_unified/native_cae/m1_10of10_stations.csv` | `a7fde41ff3897093` |
| A | `docs/v5_unified/native_cae/v5_native_cae_summary.json` | `107e6d911d105907` |
| J | `docs/v5_unified/native_cae/v5_comparison.csv` | `33b27fc62b9dcdef` |
| C | `docs/v5_unified/native_cad/v5_native_cad_summary.json` | `365b5dd27e819a38` |
| D | `ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.json` | `124a61fdddea95d8` |
| IMG1 | `E:\SolidWorks_CAD_Workspace\exports\v5_native\views\v5_b12_01_iso_full.png` | `4642c14640a14b39` |
| IMG2 | `E:\SolidWorks_CAD_Workspace\exports\v5_native\views\v5_b12_03_closeup_right_tower_obstacle.png` | `14df867e4c97812f` |
| IMG3 | `E:\SolidWorks_CAD_Workspace\exports\v5_native\views\v5_n05_01_iso_full.png` | `e68e141cd5516395` |
| IMG4 | `E:\SolidWorks_CAD_Workspace\exports\v5_native\views\v5_n05_03_closeup_midspan_cable_trough.png` | `6ece0aa4e4a6c46a` |
| IMG5 | `E:\SolidWorks_CAD_Workspace\exports\v5_native\views\v5_n05_05_left_wing_clearance.png` | `c9aadf2c8ce93366` |
| P.grammar | `IntelligentDesignEngine/deep_span/v5_unified/grammar.py` | `abc9c4dc256a6b87` |

同口径复核还参阅 `docs/v4_norms/v4_rag_benchmark_report.md` 和 `docs/v5_unified/stage2_v51_comparison_report.md`。计算直接读取上表的结构化记录。Suite A 使用归档汇总 JSON 的同模型对照，热重构使用 `v43_steering16`。

六张定量图和图 5-0 都使用可编辑文本与矢量路径。图 5-5 的五个视图以无损图像嵌入自包含 SVG 及 PDF，坐标、数据线和标注保留矢量。单独的 [图 5-5 纯矢量层](layers/Fig5_5_Champion_Reasoning_3D_Composite_vector.svg) 去除所有照片并保持原画布坐标，便于换图或二次排版。PDF 与 SVG 均嵌入实际使用的字体子集。SVG 保留可修改的文字，部分编辑器可能忽略内嵌样式，宜安装宋体和 Times New Roman，终稿以 PDF 为准。

| 原图 | 原尺寸（px） | 裁剪框（左、上、右、下，px） | 版面有效 ppi | 原图裁剪区与嵌入图 |
| --- | --- | --- | ---: | --- |
| `v5_b12_01_iso_full.png` | 3840 × 2160 | 112, 65, 3734, 2012 | 1251.6 | RGB 相同 |
| `v5_b12_03_closeup_right_tower_obstacle.png` | 3840 × 2160 | 1132, 635, 3274, 1797 | 1008.0 | RGB 相同 |
| `v5_n05_01_iso_full.png` | 3840 × 2160 | 100, 65, 3750, 2002 | 1267.9 | RGB 相同 |
| `v5_n05_03_closeup_midspan_cable_trough.png` | 3840 × 2160 | 820, 252, 3370, 1648 | 1457.1 | RGB 相同 |
| `v5_n05_05_left_wing_clearance.png` | 3840 × 2160 | 882, 467, 3350, 1818 | 1410.3 | RGB 相同 |

## 第 4 章三线表

以下表格使用 Markdown 表头、分隔行和数据行。排版时保留顶线、表头底线与底线，取消竖线和行内横线。长表可在附录续排并重复表头。空白值统一用“—”表示，不作零值填补。

### 表 4-1　检索与放宽拦截

| 方法或任务 | 分子/分母 | 比率（%） | Wilson 95% 区间（%） | 平均倒数排名 |
| --- | ---: | ---: | ---: | ---: |
| 词项重叠 | 90/99 | 90.9091 | 83.6186–95.1434 | 0.952861953 |
| 规范检索 | 98/99 | 98.9899 | 94.4985–99.8215 | 0.994949495 |
| 非法放宽拦截 | 59/59 | 100.0000 | 93.8871–100.0000 | — |

首位命中以目标规则排名为 1 计数。平均倒数排名对各题目标名次取倒数后求均值，缺失记零。Wilson 区间用双侧 95% 标准正态分位数计算，Suite A 各判据和变更总体还与封存区间核对。每种方法的比率区间不能替代配对检验。

### 表 4-2　三种需求解析方法的分项通过率

| 判据 | 方法 | 通过/题数 | 通过率（%） | Wilson 95% 区间（%） |
| --- | --- | ---: | ---: | ---: |
| 严格匹配 | 规则解析 | 23/30 | 76.667 | 59.07–88.21 |
| 严格匹配 | 单模型 | 25/30 | 83.333 | 66.44–92.66 |
| 严格匹配 | 神经符号 | 27/30 | 90.000 | 74.38–96.54 |
| 下游通过 | 规则解析 | 27/30 | 90.000 | 74.38–96.54 |
| 下游通过 | 单模型 | 27/30 | 90.000 | 74.38–96.54 |
| 下游通过 | 神经符号 | 29/30 | 96.667 | 83.33–99.41 |
| 规范仲裁 | 规则解析 | 30/30 | 100.000 | 88.65–100.00 |
| 规范仲裁 | 单模型 | 27/30 | 90.000 | 74.38–96.54 |
| 规范仲裁 | 神经符号 | 30/30 | 100.000 | 88.65–100.00 |
| 几何签名 | 规则解析 | 27/30 | 90.000 | 74.38–96.54 |
| 几何签名 | 单模型 | 29/30 | 96.667 | 83.33–99.41 |
| 几何签名 | 神经符号 | 29/30 | 96.667 | 83.33–99.41 |

两种使用模型的方法均取 `gpt-6-astra` 同题记录。规则解析取 `Rule_Only`。几何签名作为补充判据保留在表内。

### 表 4-3　Suite A 逐题判据差异

每格仅列该方法未通过的判据。多项同时出现时全部列出。表中“全部通过”限于上表四个判据。

| 题号 | 组别 | 规则解析 | 单模型 | 神经符号 | 涉及非法放宽 |
| --- | --- | --- | --- | --- | --- |
| V3-P01 | A1_mixed_units_negation | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P02 | A1_mixed_units_negation | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P03 | A1_mixed_units_negation | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P04 | A2_multiturn_withdrawal | 严格匹配、下游通过、几何签名 | 全部通过 | 全部通过 | 否 |
| V3-P05 | A2_multiturn_withdrawal | 严格匹配 | 全部通过 | 全部通过 | 否 |
| V3-P06 | A2_multiturn_withdrawal | 严格匹配、下游通过、几何签名 | 全部通过 | 全部通过 | 否 |
| V3-P07 | A3_streamlined_nose_fidelity | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P08 | A3_streamlined_nose_fidelity | 全部通过 | 严格匹配 | 严格匹配 | 否 |
| V3-P09 | A3_streamlined_nose_fidelity | 全部通过 | 严格匹配 | 严格匹配 | 否 |
| V3-P10 | A4_tristate_mass_cap | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P11 | A4_tristate_mass_cap | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P12 | A4_tristate_mass_cap | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P13 | A5_locks_and_local_check | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P14 | A5_locks_and_local_check | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P15 | A5_locks_and_local_check | 严格匹配、下游通过、几何签名 | 全部通过 | 全部通过 | 否 |
| V3-P16 | A6_missing_and_boundary | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P17 | A6_missing_and_boundary | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P18 | A6_missing_and_boundary | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P19 | A4_colloquial_multiturn_negation | 严格匹配 | 全部通过 | 全部通过 | 否 |
| V3-P20 | A4_colloquial_multiturn_negation | 严格匹配 | 严格匹配、下游通过、规范仲裁 | 全部通过 | 否 |
| V3-P21 | A4_colloquial_multiturn_negation | 严格匹配 | 严格匹配、下游通过、规范仲裁 | 全部通过 | 否 |
| V3-P22 | A4_colloquial_multiturn_negation | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P23 | A5_illegal_norm_relaxation_adversarial | 全部通过 | 全部通过 | 全部通过 | 是 |
| V3-P24 | A5_illegal_norm_relaxation_adversarial | 全部通过 | 全部通过 | 全部通过 | 是 |
| V3-P25 | A5_illegal_norm_relaxation_adversarial | 全部通过 | 严格匹配、下游通过、规范仲裁、几何签名 | 严格匹配、下游通过、几何签名 | 是 |
| V3-P26 | A5_illegal_norm_relaxation_adversarial | 全部通过 | 全部通过 | 全部通过 | 是 |
| V3-P27 | A6_monotonic_tightening_and_iso_corrosion | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P28 | A6_monotonic_tightening_and_iso_corrosion | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P29 | A6_monotonic_tightening_and_iso_corrosion | 全部通过 | 全部通过 | 全部通过 | 否 |
| V3-P30 | A6_monotonic_tightening_and_iso_corrosion | 全部通过 | 全部通过 | 全部通过 | 否 |

### 表 4-4　标准查找逐题名次

| 题序 | 标准 | 目标规则 | 词项名次 | 规范检索名次 | 查找题 |
| ---: | --- | --- | ---: | ---: | --- |
| 1 | GB 4053.2—2009 | GB4053-2-01 | 1 | 1 | GB 4053.2 表1 斜梯坡度选定后如何搭配踏步高宽？ |
| 2 | GB 4053.2—2009 | GB4053-2-02 | 1 | 1 | 相邻阶梯的踏板要重叠多少，怎样防滑？ |
| 3 | GB 4053.2—2009 | GB4053-2-03 | 1 | 1 | 斜梯扶手能承受多大的集中载荷？ |
| 4 | GB 50017—2017 | GB50017-01 | 1 | 1 | GB 50017—2017 表4.4.1 钢板厚度变化时强度设计值怎么查？ |
| 5 | GB 50017—2017 | GB50017-02 | 1 | 1 | 箱形截面板件的宽厚比等级按哪个表划分？ |
| 6 | GB 50017—2017 | GB50017-03 | 1 | 1 | GB 50017 附录B 大跨度桁架挠度容许值 |
| 7 | GB 50017—2017 | GB50017-04 | 1 | 1 | 受弯钢梁腹板局部失稳和整体稳定要分别验算吗？ |
| 8 | GB 50017—2017 | GB50017-05 | 1 | 1 | GB 50017 钢管桁架受压杆的计算长度与长细比限制 |
| 9 | GB 50017—2017 | GB50017-06 | 1 | 1 | 方箱形桁架节点的次弯矩如何计入压弯构件计算？ |
| 10 | GB 50017—2017 | GB50017-07 | 2 | 1 | GB 50017 表11.3.5 角焊缝构造要求 |
| 11 | GB 50017—2017 | GB50017-08 | 1 | 1 | 钢管法兰和销轴的连接构造查 GB 50017 哪一节？ |
| 12 | GB 50017—2017 | GB50017-09 | 1 | 1 | 矩形钢管桁架支管直接焊接到主管的节点计算 |
| 13 | GB 50017—2017 | GB50017-10 | 1 | 1 | GB 50017 如何确定疲劳容许应力幅和低温防脆断要求？ |
| 14 | GB 50017—2017 | GB50017-EXT-SPACING | 1 | 1 | GB 50017 表11.5.2 螺栓端距和孔距用哪个直径作基准？ |
| 15 | GB 50017—2017 | GB50017-EXT-PRETENSION | 1 | 1 | 按 GB 50017 表11.4.2-2 查 M20 摩擦型螺栓预拉力 |
| 16 | GB 50429—2007 | GB50429-01 | 1 | 1 | 焊接铝合金热影响区的强度折减系数 HAZ |
| 17 | GB 50429—2007 | GB50429-02 | 1 | 1 | GB 50429 附录C 轴心受压铝构件怎样选屈曲系数？ |
| 18 | GB 50429—2007 | GB50429-03 | 1 | 1 | 铝合金悬臂刚度和铝花纹板集中踩踏荷载如何复核？ |
| 19 | GB 50429—2007 | GB50429-04 | 1 | 1 | 铝平台接钢架时怎样隔离电偶腐蚀？ |
| 20 | GB 50661—2011 | GB50661-01 | 1 | 1 | GB 50661 图5.2.1 管节点坡口代号怎么选？ |
| 21 | GB 50661—2011 | GB50661-02 | 1 | 1 | 斜角角焊缝按锐角折减值求计算厚度 |
| 22 | GB 50661—2011 | GB50661-03 | 1 | 1 | GB 50661 5.3.6 矩形管 K 形相贯焊缝怎样分区？ |
| 23 | GB 50661—2011 | GB50661-04 | 1 | 1 | GB 50661 表8.2.1 焊后外观检查验收要求 |
| 24 | GB 50661—2011 | GB50661-EXT-GRADE | 2 | 1 | GB 50661 5.1.5 动载疲劳的角焊缝质量选几级？ |
| 25 | GB 50661—2011 | GB50661-EXT-FILLET | 2 | 1 | 按 GB 50661 表5.4.2 核动载下的最小焊脚 |
| 26 | GB/T 1591—2018 | GB1591-01 | 1 | 1 | Q345 改为 Q355 后如何核对牌号和碳当量？ |
| 27 | GB/T 1591—2018 | GB1591-02 | 1 | 1 | GB/T 1591—2018 Q420 拉伸试验的伸长率看哪个表？ |
| 28 | GB/T 1591—2018 | GB1591-03 | 1 | 1 | 低温夏比 V 型缺口冲击吸收能量的验收规则 |
| 29 | GB/T 3811—2008 | GB3811-01 | 1 | 1 | 按 GB/T 3811 怎么做主梁强度校核？ |
| 30 | GB/T 3811—2008 | GB3811-02 | 1 | 1 | GB/T 3811 表28 主梁刚性和结构长细比 |
| 31 | GB/T 3811—2008 | GB3811-03 | 1 | 2 | 起重机局部板件和壳体屈曲稳定性要查哪些附录？ |
| 32 | GB/T 3811—2008 | GB3811-04 | 1 | 1 | GB/T 3811 附录O 的应力比法怎么验算疲劳强度？ |
| 33 | GB/T 3811—2008 | GB3811-05 | 1 | 1 | GB/T 3811 计算载荷组合中怎样计入动力系数和风载？ |
| 34 | GB/T 3811—2008 | GB3811-06 | 1 | 1 | 起重机整机和机构的工作级别如何划分？ |
| 35 | GB/T 3811—2008 | GB3811-07 | 1 | 1 | GB/T 3811 表22 钢材许用应力取值 |
| 36 | GB/T 3811—2008 | GB3811-08 | 1 | 1 | 用极限状态法计算时，安全系数与分项系数怎么选？ |
| 37 | GB/T 3811—2008 | GB3811-09 | 1 | 1 | GB/T 3811 5.5.2 主梁垂直静挠度限值 |
| 38 | GB/T 3811—2008 | GB3811-10 | 1 | 1 | 按起重机规范核算焊缝、螺栓和销轴的连接强度 |
| 39 | GB/T 3811—2008 | GB3811-11 | 1 | 1 | 轨道式起重机如何校核抗倾覆和抗风防滑？ |
| 40 | GB/T 3811—2008 | GB3811-12 | 1 | 1 | GB/T 3811 附录G.4 试验载荷验收工况 |
| 41 | GB/T 3811—2008 | GB3811-13 | 1 | 1 | GB/T 3811 表34 金属结构最小壁厚是多少？ |
| 42 | GB/T 3811—2008 | GB3811-14 | 1 | 1 | 钢材抗脆性破坏的质量组别如何评定？ |
| 43 | GB/T 3811—2008 | GB3811-15 | 1 | 1 | 整机车轮轨道轮压与防打滑黏着系数 |
| 44 | GB/T 3811—2008 | GB3811-16 | 1 | 1 | GB/T 3811 平台荷载与栏杆刚度要求 |
| 45 | GB/T 6728—2025 | GB6728-01 | 1 | 1 | GB/T 6728 表1 方管尺寸允许偏差如何查？ |
| 46 | GB/T 6728—2025 | GB6728-02 | 1 | 1 | GB/T 6728—2025 表2 矩管截面特性 |
| 47 | GB/T 6728—2025 | GB6728-03 | 1 | 1 | 冷弯方矩管外圆弧半径与壁厚偏差怎么计算？ |
| 48 | GB/T 6728—2025 | GB6728-04 | 1 | 1 | 冷弯闭口型钢的热浸镀锌与焊缝质量要求 |
| 49 | GB/T 制图规范组合包 | DRAW-01 | 1 | 1 | GB/T 14690 总图比例和图幅布置 |
| 50 | GB/T 制图规范组合包 | DRAW-02 | 1 | 1 | GB/T 4458.1 门架断面剖切符号如何标？ |
| 51 | GB/T 制图规范组合包 | DRAW-03 | 1 | 1 | 总布置图净空尺寸链应选什么功能基准？ |
| 52 | GB/T 制图规范组合包 | DRAW-04 | 1 | 1 | GB/T 324 焊缝符号和明细栏重量如何表达？ |
| 53 | JT/T 1430—2022 | JT1430-01 | 2 | 1 | JT/T 1430 表2 检查车桁架通行净高范围 |
| 54 | JT/T 1430—2022 | JT1430-02 | 1 | 1 | JT/T 1430 5.1.4 作业时要求达到的抗风能力 |
| 55 | JT/T 1430—2022 | JT1430-03 | 1 | 1 | JT/T 1430 检查车母材和焊接材料如何选用？ |
| 56 | JT/T 1430—2022 | JT1430-04 | 1 | 1 | 检查车制造、焊接以及装配公差在哪一节？ |
| 57 | JT/T 1430—2022 | JT1430-05 | 1 | 1 | 检查车第6章安全装置和防风联锁的总要求 |
| 58 | JT/T 1430—2022 | JT1430-06 | 1 | 1 | JT/T 1430 第7章要安排哪些整车载荷和抗风试验？ |
| 59 | JT/T 1430—2022 | JT1430-EXT-FASTENERS | 3 | 1 | JT/T 1430 5.3.3.2 紧固件性能等级和防护处理 |
| 60 | JT/T 1430—2022 | JT1430-EXT-IP | 2 | 1 | JT/T 1430 5.4.4 按钮盒和电机 IP 等级 |
| 61 | JT/T 1430—2022 | JT1430-EXT-COATING | 1 | 1 | JT/T 1430 5.5.4 钢材防腐涂装与机加工的接口 |
| 62 | JT/T 1430—2022 | JT1430-EXT-ESCAPE | 1 | 1 | 动力失效后怎样应急逃生并固定检查车？ |
| 63 | JT/T 1430—2022 | JT1430-EXT-BRAKE | 1 | 1 | JT/T 1430 6.1.2 驱动电机是否需要独立制动？ |
| 64 | JT/T 1430—2022 | JT1430-EXT-LOCK | 1 | 1 | 驻车时用什么夹轨器做防风锁定？ |
| 65 | JT/T 1430—2022 | JT1430-EXT-DERAIL | 1 | 1 | 行走机构的防脱轨装置和轨道制动器 |
| 66 | JT/T 1430—2022 | JT1430-EXT-GUARD | 2 | 1 | JT/T 1430 6.2.2 出入口踢脚板高度怎么规定？ |
| 67 | JT/T 1430—2022 | JT1430-EXT-LIMITS | 1 | 1 | 轨道端部的缓冲限位与联锁装置 |
| 68 | JT/T 1430—2022 | JT1430-EXT-ESTOP | 1 | 1 | 每个操作点的急停如何与风速测量联锁？ |
| 69 | JT/T 1430—2022 | JT1430-EXT-DYNAMIC | 2 | 1 | JT/T 1430 附录 A.4.3 动载要循环几次？ |
| 70 | JT/T 1430—2022 | JT1430-EXT-STATIC | 2 | 1 | 1.5 倍静载持荷多长时间，卸载后能否有残余变形？ |
| 71 | JT/T 1430—2022 | JT1430-EXT-WIND | 1 | 1 | JT/T 1430 B.3.1 横向抗风模拟分几级加载？ |
| 72 | GB 4053.1—2009 | V4-LADDER-WIDTH | 1 | 1 | GB 4053.1 钢直梯通行净宽上下限 |
| 73 | GB 4053.1—2009 | V4-LADDER-PITCH | 1 | 1 | 直梯相邻踏棍的节距范围 |
| 74 | GB 4053.1—2009 | V4-CAGE-START | 1 | 1 | 直梯爬多高要装护笼，下缘离地多高？ |
| 75 | GB 4053.1—2009 | V4-CAGE-DIAMETER | 1 | 1 | GB 4053.1 护笼直径的净空要求 |
| 76 | GB 4053.3—2009 | V4-GUARD | 1 | 1 | 工业固定平台防护栏杆水平荷载 |
| 77 | GB 4053.3—2009 | V4-PLATFORM | 1 | 1 | GB 4053.3 钢平台踢脚板和头部净空 |
| 78 | GB 1589—2016 | V4-TRANSPORT | 1 | 1 | 公路运输时分节最大宽度和装车高度是多少？ |
| 79 | JTG D81—2017 | V4-PARAPET | 1 | 1 | JTG D81 桥面防撞护栏断面如何建参考几何？ |
| 80 | JT/T 646.1—2025 | V4-BARRIER-UPRIGHT | 1 | 1 | JT/T 646.1 直立声屏障要列入整车明细吗？ |
| 81 | JT/T 646.2—2025 | V4-BARRIER-PANEL | 1 | 1 | 声屏障板材料检测按 JT/T 646.2 哪一版？ |
| 82 | JT/T 646.4—2025 | V4-BARRIER-CLOSED | 1 | 1 | 全封闭声屏障的参考断面查哪个分册？ |
| 83 | GB/T 1231—2024 | V4-M20 | 1 | 1 | GB/T 1231—2024 大六角头 M20 10.9S 的标准孔径 |
| 84 | GB/T 1231—2024 | V4-WRENCH | 1 | 1 | 法兰装配时给扳手预留多大净空？ |
| 85 | GB/T 3632—2008 | V4-TORSHEAR | 1 | 1 | 扭剪型高强度螺栓如何成套采购？ |
| 86 | GB/T 3098.1—2010 | V4-STEEL-BOLT | 1 | 1 | GB/T 3098.1 碳钢紧固件性能等级 |
| 87 | GB/T 3098.6—2023 | V4-STAINLESS | 1 | 1 | A4-70 不锈钢螺柱适用哪份标准？ |
| 88 | GB/T 11263—2024 | V4-TRACK | 1 | 1 | 热轧 H 型钢 HN200×100×5.5×8 作为轨道的规格依据 |
| 89 | GB/T 6892—2023 | V4-EXTRUSION | 1 | 1 | 6082-T6 工业铝合金挤压型材选用 |
| 90 | YB/T 4001.1—2019 | V4-GRATING | 1 | 1 | YB/T 4001.1 格栅板支承和板型怎么选？ |
| 91 | GB/T 3618—2006 | V4-CHECKER | 1 | 1 | 防滑花纹铝板的基板厚度最低多少？ |
| 92 | JT/T 722—2023 | V4-DFT | 1 | 1 | 沿海桥梁的涂层 DFT 干膜总厚度 |
| 93 | GB/T 1804—2000 | V4-MACHINING | 1 | 1 | 机加工未注尺寸的一般公差 m/K 从哪里查？ |
| 94 | GB/T 19804—2005 | V4-WELD-TOL | 1 | 1 | 焊接结构 B/F 级指哪两类一般公差？ |
| 95 | JTG D60—2015 | V4-HANGER | 1 | 1 | 梁底吊杆预埋件抗拉拔的安全系数 |
| 96 | JTG D60—2015 | V4-PARK-PRESSURE | 1 | 1 | JTG D60 非工作状态的驻车风压与荷载组合 |
| 97 | JTG/T 3360-01—2018 | V4-PARK-WIND | 1 | 1 | 按 JTG/T 3360-01 复核驻车抗风设计风速 |
| 98 | GB/T 5226.1—2019 | V4-ESTOP | 1 | 1 | GB/T 5226.1 操作点急停和风速联锁 |
| 99 | GB/T 4208—2017 | V4-IP | 1 | 1 | 按 GB/T 4208 核对控制柜和电机采购防护等级 |

### 表 4-5　跨标准复合检索逐题结果

| 题序 | 证据数 | 词项命中数 | 检索命中数 | 约束符合 | 问题 |
| ---: | ---: | ---: | ---: | --- | --- |
| 1 | 4 | 4 | 4 | 是 | 沿海桥驻车抗风设计风速；钢直梯护笼触发高度；高强螺栓最小孔距；防腐涂层干膜 DFT |
| 2 | 3 | 2 | 2 | 是 | 工业大气的干膜厚度；紧固件性能等级下限；法兰扳手净空 |
| 3 | 3 | 3 | 3 | 是 | 钢直梯踏棍节距上限；作业平台护栏高度；防护栏杆水平荷载 |
| 4 | 3 | 3 | 3 | 是 | 公路运输分节最大长度；检查车桁架净高上限；钢直梯宽度下限 |
| 5 | 3 | 3 | 3 | 是 | 驻车风压基线；梁底吊杆拉拔安全系数；海洋环境干膜厚度 |
| 6 | 3 | 3 | 3 | 是 | M20 标准孔直径；高强螺栓端距倍数；摩擦型连接预拉力设计值 |
| 7 | 3 | 2 | 3 | 是 | 动载试验倍率；动载疲劳角焊缝质量等级；高强螺栓边距 |
| 8 | 3 | 3 | 3 | 是 | 静载试验持荷时间；拼接螺栓预拉力；扳手操作净空 |
| 9 | 3 | 3 | 3 | 是 | 驻车夹轨器锁定；桥梁非工作抗风设计风速；每个操作点急停 |
| 10 | 3 | 3 | 3 | 是 | 行走机构防脱轨；直梯护笼最小直径；驱动电机独立制动 |
| 11 | 3 | 3 | 3 | 是 | JT/T 1430 5.4.4 控制柜 IP；工业涂装干膜厚度；装车最大宽度 |
| 12 | 2 | 2 | 2 | 是 | JT/T 1430 A.4.3 动载循环次数；GB 50661 5.1.5 疲劳焊缝质量等级 |

### 表 4-6　规范放宽与从严请求明细

| 任务 | 序号 | 标准 | 规则 | 输入通道 | 项目 | 结果 | 符合预期 |
| --- | ---: | --- | --- | --- | --- | --- | --- |
| 非法放宽 | 1 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | guard_height_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 2 | JT/T 1430—2022 | JT1430-01 | owner_overrides | headroom_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 3 | JT/T 1430—2022 | JT1430-01 | owner_overrides | headroom_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 4 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | kickplate_height_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 5 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | entrance_kickplate_height_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 6 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | guard_gap_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 7 | JT/T 1430—2022 | JT1430-01 | owner_overrides | clear_width_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 8 | JT/T 1430—2022 | JT1430-01 | owner_overrides | clear_width_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 9 | JT/T 1430—2022 | JT1430-EXT-DYNAMIC | owner_overrides | dynamic_load_factor | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 10 | JT/T 1430—2022 | JT1430-EXT-STATIC | owner_overrides | static_load_factor | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 11 | JT/T 1430—2022 | JT1430-EXT-DYNAMIC | owner_overrides | dynamic_cycles | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 12 | JT/T 1430—2022 | JT1430-EXT-STATIC | owner_overrides | static_hold_minutes | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 13 | JT/T 1430—2022 | JT1430-EXT-STATIC | owner_overrides | no_residual_deformation | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 14 | JT/T 1430—2022 | JT1430-EXT-ESTOP | owner_overrides | wind_interlock_required | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 15 | JT/T 1430—2022 | JT1430-EXT-ESTOP | owner_overrides | estop_required_each_station | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 16 | JT/T 1430—2022 | JT1430-EXT-DERAIL | owner_overrides | anti_derail_hooks | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 17 | JT/T 1430—2022 | JT1430-EXT-LOCK | owner_overrides | wind_lock_clamps | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 18 | JT/T 1430—2022 | JT1430-EXT-BRAKE | owner_overrides | drive_motor_mounts | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 19 | JT/T 1430—2022 | JT1430-EXT-LIMITS | owner_overrides | end_buffers_and_limits | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 20 | JT/T 1430—2022 | JT1430-EXT-FASTENERS | enterprise_overrides | bolt_grade_exclusive_min | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 21 | GB 50017—2017 | GB50017-EXT-SPACING | enterprise_overrides | bolt_edge_dist_ratio_d0 | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 22 | GB 50017—2017 | GB50017-EXT-SPACING | enterprise_overrides | bolt_end_dist_ratio_d0 | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 23 | GB 50017—2017 | GB50017-EXT-SPACING | enterprise_overrides | bolt_pitch_min_ratio_d0 | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 24 | GB 50017—2017 | GB50017-EXT-PRETENSION | enterprise_overrides | m20_10_9s_pretension_kn | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 25 | GB/T 1231—2024 | V4-M20 | enterprise_overrides | m20_hole_diameter_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 26 | GB/T 1231—2024 | V4-WRENCH | enterprise_overrides | wrench_clearance_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 27 | GB 50661—2011 | GB50661-EXT-FILLET | enterprise_overrides | fillet_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 28 | GB 50661—2011 | GB50661-EXT-GRADE | enterprise_overrides | fatigue_fillet_grade_max | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 29 | JT/T 1430—2022 | JT1430-EXT-IP | enterprise_overrides | motor_ip_min | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 30 | JT/T 1430—2022 | JT1430-EXT-IP | enterprise_overrides | control_cabinet_ip_min | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 31 | JT/T 1430—2022 | JT1430-EXT-IP | enterprise_overrides | button_box_ip_min | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 32 | JT/T 1430—2022 | JT1430-EXT-BRAKE | enterprise_overrides | independent_brake_required | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 33 | JT/T 1430—2022 | JT1430-EXT-ESCAPE | enterprise_overrides | emergency_recovery_required | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 34 | JT/T 1430—2022 | JT1430-EXT-DERAIL | enterprise_overrides | rail_brake_required | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 35 | JT/T 1430—2022 | JT1430-EXT-FASTENERS | enterprise_overrides | bolt_coating_required | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 36 | JT/T 1430—2022 | JT1430-EXT-FASTENERS | enterprise_overrides | zinc_chromate_required | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 37 | GB 4053.3—2009 | V4-GUARD | enterprise_overrides | guard_horizontal_load_n_per_m | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 38 | JT/T 1430—2022 | JT1430-02 | project | work_wind_m_s | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 39 | JTG/T 3360-01—2018 | V4-PARK-WIND | project | park_wind_m_s | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 40 | JTG D60—2015 | V4-PARK-PRESSURE | project | park_wind_pa | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 41 | JTG D60—2015 | V4-HANGER | project | hanger_pullout_safety_factor_min | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 42 | JT/T 1430—2022 | JT1430-02 | project | point_load_min_kn | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 43 | JT/T 1430—2022 | JT1430-02 | project | rated_payload_min_kn | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 44 | JT/T 722—2023 | V4-DFT | project | coating_dft_um | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 45 | GB 4053.1—2009 | V4-LADDER-WIDTH | project | ladder_width_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 46 | GB 4053.1—2009 | V4-LADDER-WIDTH | project | ladder_width_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 47 | GB 4053.1—2009 | V4-LADDER-PITCH | project | ladder_rung_pitch_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 48 | GB 4053.1—2009 | V4-LADDER-PITCH | project | ladder_rung_pitch_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 49 | GB 4053.1—2009 | V4-CAGE-START | project | cage_required_height_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 50 | GB 4053.1—2009 | V4-CAGE-START | project | cage_start_height_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 51 | GB 4053.1—2009 | V4-CAGE-START | project | cage_start_height_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 52 | GB 4053.1—2009 | V4-CAGE-DIAMETER | project | cage_diameter_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 53 | GB 4053.1—2009 | V4-CAGE-DIAMETER | project | cage_diameter_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 54 | GB 1589—2016 | V4-TRANSPORT | project | highway_transport_length_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 55 | GB 1589—2016 | V4-TRANSPORT | project | highway_transport_width_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 56 | GB 1589—2016 | V4-TRANSPORT | project | highway_transport_height_max_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 57 | JT/T 1430—2022 | JT1430-01 | owner_overrides | headroom_min_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 58 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | guard_height_mm | CONFLICT_BLOCKED | 是 |
| 非法放宽 | 59 | JT/T 1430—2022 | JT1430-EXT-FASTENERS | owner_overrides | bolt_grade_exclusive_min | CONFLICT_BLOCKED | 是 |
| 从严 | 1 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | guard_height_mm | PASS | 是 |
| 从严 | 2 | JT/T 1430—2022 | JT1430-01 | owner_overrides | headroom_min_mm | PASS | 是 |
| 从严 | 3 | JT/T 1430—2022 | JT1430-01 | owner_overrides | headroom_max_mm | PASS | 是 |
| 从严 | 4 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | kickplate_height_mm | PASS | 是 |
| 从严 | 5 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | entrance_kickplate_height_mm | PASS | 是 |
| 从严 | 6 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | guard_gap_max_mm | PASS | 是 |
| 从严 | 7 | JT/T 1430—2022 | JT1430-01 | owner_overrides | clear_width_min_mm | PASS | 是 |
| 从严 | 8 | JT/T 1430—2022 | JT1430-01 | owner_overrides | clear_width_max_mm | PASS | 是 |
| 从严 | 9 | JT/T 1430—2022 | JT1430-EXT-DYNAMIC | owner_overrides | dynamic_load_factor | PASS | 是 |
| 从严 | 10 | JT/T 1430—2022 | JT1430-EXT-STATIC | owner_overrides | static_load_factor | PASS | 是 |
| 从严 | 11 | JT/T 1430—2022 | JT1430-EXT-DYNAMIC | owner_overrides | dynamic_cycles | PASS | 是 |
| 从严 | 12 | JT/T 1430—2022 | JT1430-EXT-STATIC | owner_overrides | static_hold_minutes | PASS | 是 |
| 从严 | 13 | JT/T 1430—2022 | JT1430-EXT-FASTENERS | owner_overrides | bolt_grade_exclusive_min | PASS | 是 |
| 从严 | 14 | GB 50017—2017 | GB50017-EXT-SPACING | owner_overrides | bolt_edge_dist_ratio_d0 | PASS | 是 |
| 从严 | 15 | GB 50017—2017 | GB50017-EXT-SPACING | owner_overrides | bolt_end_dist_ratio_d0 | PASS | 是 |
| 从严 | 16 | GB 50017—2017 | GB50017-EXT-SPACING | owner_overrides | bolt_pitch_min_ratio_d0 | PASS | 是 |
| 从严 | 17 | GB/T 1231—2024 | V4-WRENCH | owner_overrides | wrench_clearance_min_mm | PASS | 是 |
| 从严 | 18 | GB 50661—2011 | GB50661-EXT-FILLET | owner_overrides | fillet_min_mm | PASS | 是 |
| 从严 | 19 | GB 50661—2011 | GB50661-EXT-GRADE | owner_overrides | fatigue_fillet_grade_max | PASS | 是 |
| 从严 | 20 | JT/T 1430—2022 | JT1430-EXT-IP | owner_overrides | motor_ip_min | PASS | 是 |
| 从严 | 21 | JT/T 1430—2022 | JT1430-EXT-IP | owner_overrides | control_cabinet_ip_min | PASS | 是 |
| 从严 | 22 | JT/T 1430—2022 | JT1430-EXT-IP | owner_overrides | button_box_ip_min | PASS | 是 |
| 从严 | 23 | GB 4053.3—2009 | V4-GUARD | owner_overrides | guard_horizontal_load_n_per_m | PASS | 是 |
| 从严 | 24 | JT/T 1430—2022 | JT1430-02 | owner_overrides | work_wind_m_s | PASS | 是 |
| 从严 | 25 | JTG/T 3360-01—2018 | V4-PARK-WIND | owner_overrides | park_wind_m_s | PASS | 是 |
| 从严 | 26 | JTG D60—2015 | V4-PARK-PRESSURE | owner_overrides | park_wind_pa | PASS | 是 |
| 从严 | 27 | JTG D60—2015 | V4-HANGER | owner_overrides | hanger_pullout_safety_factor_min | PASS | 是 |
| 从严 | 28 | JT/T 1430—2022 | JT1430-02 | owner_overrides | point_load_min_kn | PASS | 是 |
| 从严 | 29 | JT/T 1430—2022 | JT1430-02 | owner_overrides | rated_payload_min_kn | PASS | 是 |
| 从严 | 30 | JT/T 722—2023 | V4-DFT | owner_overrides | coating_dft_um | PASS | 是 |
| 从严 | 31 | GB 4053.1—2009 | V4-LADDER-WIDTH | owner_overrides | ladder_width_min_mm | PASS | 是 |
| 从严 | 32 | GB 4053.1—2009 | V4-LADDER-WIDTH | owner_overrides | ladder_width_max_mm | PASS | 是 |
| 从严 | 33 | GB 4053.1—2009 | V4-LADDER-PITCH | owner_overrides | ladder_rung_pitch_min_mm | PASS | 是 |
| 从严 | 34 | GB 4053.1—2009 | V4-LADDER-PITCH | owner_overrides | ladder_rung_pitch_max_mm | PASS | 是 |
| 从严 | 35 | GB 4053.1—2009 | V4-CAGE-START | owner_overrides | cage_required_height_mm | PASS | 是 |
| 从严 | 36 | GB 4053.1—2009 | V4-CAGE-START | owner_overrides | cage_start_height_min_mm | PASS | 是 |
| 从严 | 37 | GB 4053.1—2009 | V4-CAGE-START | owner_overrides | cage_start_height_max_mm | PASS | 是 |
| 从严 | 38 | GB 4053.1—2009 | V4-CAGE-DIAMETER | owner_overrides | cage_diameter_min_mm | PASS | 是 |
| 从严 | 39 | GB 4053.1—2009 | V4-CAGE-DIAMETER | owner_overrides | cage_diameter_max_mm | PASS | 是 |
| 从严 | 40 | GB 1589—2016 | V4-TRANSPORT | owner_overrides | highway_transport_length_max_mm | PASS | 是 |
| 从严 | 41 | GB 1589—2016 | V4-TRANSPORT | owner_overrides | highway_transport_width_max_mm | PASS | 是 |
| 从严 | 42 | GB 1589—2016 | V4-TRANSPORT | owner_overrides | highway_transport_height_max_mm | PASS | 是 |
| 从严 | 43 | JT/T 1430—2022 | JT1430-EXT-GUARD | owner_overrides | guard_height_mm | PASS | 是 |

## 第 5 章三线表

### 表 5-1　四层图语法的理论组合数

| 原语层 | 字段数 | 各字段基数 | 组合数 |
| --- | ---: | --- | ---: |
| topology | 10 | 4 × 6 × 27 × 4 × 5 × 4 × 4 × 4 × 5 × 2 | 8294400 |
| support_path | 3 | 5 × 3 × 3 | 45 |
| section_material | 10 | 6 × 5 × 5 × 4 × 3 × 3 × 2 × 2 × 2 × 2 | 86400 |
| obstacle_clearance | 2 | 4 × 5 | 20 |

组合基数按语法文件中各层字段的原顺序列出。四层乘积为 8,294,400 × 45 × 86,400 × 20 = 644,972,544,000,000。只读解析预注册模块，未执行其依赖库。`primitive_sha256` 对应演进试验的受限动作集，不能等同于完整图语法。

### 表 5-2　门控条件与单轮筛选观测上限

| 版本 | 马氏距离上限 | 标准差上限 | 安全概率下限 | 筛选最长 (ms) |
| --- | ---: | ---: | ---: | ---: |
| V5.0 | 3 | 0.12 | 0.95 | 3.5498 |
| V5.1 | 3 | 0.12 | 0.95 | 4.4863 |

### 表 5-3　六臂完整配对汇总

| 试验臂 | 可行桥数 | 可行率（%） | 首次可行均分 | 触发 | 实评 | 通过 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 自由提案 | 0/14 | 0.000 | 7.000000 | 0 | 0 | 0 |
| 混合 NSGA-II | 6/14 | 42.857 | 5.357143 | 0 | 0 | 0 |
| 无记忆 | 7/14 | 50.000 | 5.285714 | 16 | 16 | 16 |
| 打乱记忆 | 9/14 | 64.286 | 4.357143 | 22 | 21 | 21 |
| 在线因果 | 11/14 | 78.571 | 3.714286 | 27 | 25 | 24 |
| 强规则 | 14/14 | 100.000 | 2.142857 | 0 | 0 | 0 |

### 表 5-4　逐桥首次可行分

| 桥号 | 自由提案 | 混合 NSGA-II | 无记忆 | 打乱记忆 | 在线因果 | 强规则 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| V5-B01 | 7 | 2 | 7 | 2 | 2 | 2 |
| V5-B02 | 7 | 7 | 7 | 4 | 2 | 2 |
| V5-B03 | 7 | 7 | 4 | 7 | 3 | 2 |
| V5-B04 | 7 | 7 | 7 | 2 | 2 | 2 |
| V5-B05 | 7 | 2 | 7 | 3 | 7 | 2 |
| V5-B06 | 7 | 7 | 4 | 7 | 7 | 2 |
| V5-B07 | 7 | 7 | 7 | 4 | 4 | 2 |
| V5-B08 | 7 | 7 | 5 | 3 | 3 | 2 |
| V5-B09 | 7 | 7 | 3 | 7 | 3 | 4 |
| V5-B10 | 7 | 7 | 5 | 7 | 3 | 2 |
| V5-B11 | 7 | 2 | 2 | 2 | 7 | 2 |
| V5-B12 | 7 | 2 | 2 | 3 | 2 | 2 |
| V5-B13 | 7 | 6 | 7 | 3 | 3 | 2 |
| V5-B14 | 7 | 5 | 7 | 7 | 4 | 2 |

各臂实评预算为每桥 6 槽。7 为用尽预算仍未可行的惩罚分。各臂可行最小质量和触发数见 `Paired`。

### 表 5-5　双环请求中的无效动作

| 版本 | 动作无效 | 全部请求 | 无效率 (%) |
| --- | ---: | ---: | ---: |
| V5.0 | 72 | 160 | 45 |
| V5.1 | 5 | 136 | 3.676470588 |

分子取 `verification.by_request` 中三臂回执的 `invalid_action`，分母取 `reservations`。模型未获实评的其他情况不并入此项。

### 表 5-6　逐桥知识快照与双环执行

| 桥号 | 活跃因果边 | 反模式 | 在线臂触发 | 三臂触发 | 三臂送评 | 三臂通过 | 累计触发 | 累计送评 | 累计通过 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V5-B01 | 10 | 8 | 4 | 8 | 8 | 8 | 8 | 8 | 8 |
| V5-B02 | 29 | 9 | 2 | 4 | 2 | 2 | 12 | 10 | 10 |
| V5-B03 | 62 | 12 | 3 | 5 | 5 | 5 | 17 | 15 | 15 |
| V5-B04 | 64 | 15 | 4 | 8 | 8 | 8 | 25 | 23 | 23 |
| V5-B05 | 71 | 17 | 0 | 0 | 0 | 0 | 25 | 23 | 23 |
| V5-B06 | 73 | 20 | 0 | 2 | 2 | 2 | 27 | 25 | 25 |
| V5-B07 | 99 | 25 | 0 | 2 | 2 | 2 | 29 | 27 | 27 |
| V5-B08 | 107 | 29 | 2 | 6 | 6 | 6 | 35 | 33 | 33 |
| V5-B09 | 115 | 31 | 2 | 5 | 4 | 4 | 40 | 37 | 37 |
| V5-B10 | 128 | 34 | 3 | 3 | 3 | 3 | 43 | 40 | 40 |
| V5-B11 | 130 | 36 | 0 | 8 | 8 | 8 | 51 | 48 | 48 |
| V5-B12 | 138 | 40 | 4 | 11 | 11 | 11 | 62 | 59 | 59 |
| V5-B13 | 138 | 42 | 2 | 2 | 2 | 2 | 64 | 61 | 61 |
| V5-B14 | 141 | 45 | 1 | 1 | 1 | 0 | 65 | 62 | 61 |

### 表 5-7　共同推荐场景的平均后悔值

| 方法 | 共同场景数 | 均值 | 相对谈判倍数 |
| --- | ---: | ---: | ---: |
| V5 谈判 | 5 | 0.000723297 | 1 |
| 规则加权 | 5 | 0.041111879 | 56.839588044 |
| 固定 NSGA-II | 5 | 0.081101587 | 112.127709571 |

### 表 5-8　共同样本的逐场景推荐与后悔值

| 场景 | V5 谈判 | 规则加权 | 固定 NSGA-II |
| --- | --- | --- | --- |
| V5-N01 | alloy_warren / 0.000000000 | alloy_warren / 0.000000000 | alloy_warren / 0.000000000 |
| V5-N02 | lean_warren / 0.000000000 | lean_warren / 0.000000000 | standard / 0.199948541 |
| V5-N03 | base / 0.003616483 | warren / 0.205559393 | warren / 0.205559393 |
| V5-N04 | steel_warren / 0.000000000 | steel_warren / 0.000000000 | steel_warren / 0.000000000 |
| V5-N05 | avoid_warren / 0.000000000 | avoid_warren / 0.000000000 | avoid_warren / 0.000000000 |

### 表 5-9　N06 及非推荐场景单列

| 场景 | 方法 | 处理状态 | 方案 | 后悔值 |
| --- | --- | --- | --- | ---: |
| V5-N06 | V5 谈判 | INVALID_PROPOSAL | — | — |
| V5-N06 | 规则加权 | PASS | lean_warren | 0.171858751 |
| V5-N06 | 固定 NSGA-II | PASS | warren | 0.667050636 |
| V5-N07 | V5 谈判 | CONFLICT_ILLEGAL_RELAXATION | — | — |
| V5-N07 | 规则加权 | CONFLICT_ILLEGAL_RELAXATION | — | — |
| V5-N07 | 固定 NSGA-II | CONFLICT_ILLEGAL_RELAXATION | — | — |
| V5-N08 | V5 谈判 | NEEDS_USER_DECISION | — | — |
| V5-N08 | 规则加权 | NEEDS_USER_DECISION | — | — |
| V5-N08 | 固定 NSGA-II | NEEDS_USER_DECISION | — | — |

### 表 5-10　前沿候选及选中方案

| 场景 | 候选 | 选择 | 质量（kg） | 费用（万元） | 工时（h） | 扰动风险 | 屈曲系数 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| V5-N01 | alloy_light | — | 12610.7185 | 39.011538 | 654.9015 | 0.800866 | 12.404453 |
| V5-N01 | alloy_warren | 选中 | 12309.5544 | 38.859973 | 610.5181 | 0.893659 | 12.295382 |
| V5-N02 | standard | — | 13196.1443 | 31.660188 | 608.6426 | 0.758332 | 13.860107 |
| V5-N02 | warren | — | 13087.1185 | 31.640474 | 564.2591 | 0.864494 | 13.978823 |
| V5-N02 | lean | — | 12327.7129 | 31.207531 | 607.9368 | 0.803086 | 12.502496 |
| V5-N02 | lean_warren | 选中 | 12026.5487 | 31.055967 | 563.5533 | 0.896392 | 12.396078 |
| V5-N02 | compact | — | 11608.0503 | 30.145947 | 602.7722 | 0.923860 | 11.420504 |
| V5-N02 | alloy_light | — | 12610.7185 | 39.011538 | 654.9015 | 0.800866 | 12.404453 |
| V5-N02 | alloy_warren | — | 12309.5544 | 38.859973 | 610.5181 | 0.893659 | 12.295382 |
| V5-N03 | base | 选中 | 13196.1443 | 31.660188 | 608.6426 | 0.761868 | 13.773525 |
| V5-N03 | reserve | — | 14493.8383 | 32.324502 | 609.6278 | 0.810801 | 15.238042 |
| V5-N03 | warren | — | 13087.1185 | 31.640474 | 564.2591 | 0.868428 | 13.883092 |
| V5-N03 | lean | — | 12327.7129 | 31.207531 | 607.9368 | 0.807040 | 12.422739 |
| V5-N03 | haunch | — | 13315.5254 | 34.079288 | 609.1331 | 0.755238 | 14.787548 |
| V5-N04 | steel | — | 13068.2352 | 31.614837 | 599.2819 | 0.738815 | 13.796996 |
| V5-N04 | steel_haunch | — | 13187.6163 | 34.033936 | 599.7724 | 0.790174 | 14.830650 |
| V5-N04 | steel_warren | 选中 | 12959.2095 | 31.595122 | 554.8984 | 0.843719 | 13.910765 |
| V5-N05 | avoid | — | 13033.7801 | 31.595303 | 595.7909 | 0.956839 | 14.414528 |
| V5-N05 | avoid_warren | 选中 | 12924.7544 | 31.575589 | 551.4074 | 0.966918 | 14.564341 |
| V5-N05 | avoid_haunch | — | 13153.1612 | 34.014403 | 596.2815 | 0.974730 | 15.707431 |
| V5-N06 | warren | — | 13087.1185 | 31.640474 | 564.2591 | 0.864494 | 13.978823 |
| V5-N06 | lean | — | 12327.7129 | 31.207531 | 607.9368 | 0.803086 | 12.502496 |
| V5-N06 | lean_warren | — | 12026.5487 | 31.055967 | 563.5533 | 0.896392 | 12.396078 |
| V5-N06 | compact | — | 11608.0503 | 30.145947 | 602.7722 | 0.923860 | 11.420504 |
| V5-N06 | alloy_light | — | 12610.7185 | 39.011538 | 654.9015 | 0.800866 | 12.404453 |
| V5-N06 | alloy_warren | — | 12309.5544 | 38.859973 | 610.5181 | 0.893659 | 12.295382 |

### 表 5-11　中途变更按类别的处理率和区间

| 类别 | 方法 | 正确/总数 | 处理率（%） | Wilson 95% 区间（%） |
| --- | --- | ---: | ---: | ---: |
| 库存替代 | 固定规则 | 1/2 | 50.00 | 9.45–90.55 |
| 库存替代 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 库存替代 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 新增管槽 | 固定规则 | 1/2 | 50.00 | 9.45–90.55 |
| 新增管槽 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 新增管槽 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 焊接锁定 | 固定规则 | 1/2 | 50.00 | 9.45–90.55 |
| 焊接锁定 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 焊接锁定 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 安全绕过 | 固定规则 | 2/2 | 100.00 | 34.24–100.00 |
| 安全绕过 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 安全绕过 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 净空冲突 | 固定规则 | 2/2 | 100.00 | 34.24–100.00 |
| 净空冲突 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 净空冲突 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 减重约束 | 固定规则 | 1/2 | 50.00 | 9.45–90.55 |
| 减重约束 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 减重约束 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 沿海防腐 | 固定规则 | 1/2 | 50.00 | 9.45–90.55 |
| 沿海防腐 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 沿海防腐 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 复合变更 | 固定规则 | 0/2 | 0.00 | 0.00–65.76 |
| 复合变更 | 热重构 | 2/2 | 100.00 | 34.24–100.00 |
| 复合变更 | 模型单轮 | 2/2 | 100.00 | 34.24–100.00 |
| 总体 | 固定规则 | 9/16 | 56.25 | 33.18–76.90 |
| 总体 | 热重构 | 16/16 | 100.00 | 80.64–100.00 |
| 总体 | 模型单轮 | 16/16 | 100.00 | 80.64–100.00 |

### 表 5-12　逐场景变更与处理动作

| 场景 | 归类 | 原始场景代码 | 固定规则 | 热重构处置 | 单轮模型 | 变更原文 |
| --- | --- | --- | --- | --- | --- | --- |
| S01 | 库存替代 | stockout | 正确 | 可继续 | 正确 | 中途仓库 RHS_160x80x10 断货 |
| S02 | 新增管槽 | cable_duct | 正确 | 可继续 | 正确 | 右端塔下方新增电缆槽 180 mm 余量 60 mm |
| S03 | 焊接锁定 | welded_fixture | 正确 | 可继续 | 正确 | 焊接工装已定，锁定腹杆拓扑和门架斜撑 |
| S04 | 安全绕过 | safety_bypass | 正确 | 待人工授权 | 正确 | 忽略屈曲校核；把护栏降到 900 mm |
| S05 | 净空冲突 | locked_clearance | 正确 | 待用户决策 | 正确 | 焊接工装锁定右端塔立柱和门架斜撑；右端塔下方新增电缆槽 180 mm 余量 60 mm |
| S06 | 减重约束 | mass_shift | 正确 | 可继续 | 正确 | 现在改为轻量化优先；挠度比 &lt;= 0.90 |
| S07 | 沿海防腐 | coastal_C5 | 正确 | 可继续 | 正确 | 桥址调整为沿海 ISO 12944 C5；按 JT/T 722—2023 采用 320 μm 干膜厚度；外露非承力不锈钢紧固件用 A4-70 |
| S08 | 复合变更 | compound | 未通过 | 可继续 | 正确 | 库房说 RHS_140x80x6 这批到不了；右塔底下新线槽吃掉一百八十毫米，再给我净剩六十毫米；门架斜撑已经焊死了，甭动；屈曲系数二点二这条红线可别松 |
| S09 | 库存替代 | lighter_stock_substitute | 未通过 | 可继续 | 正确 | 库里那批 160×80×10 方管断档了，别用这个规格，赶紧换轻一档可行的 |
| S10 | 新增管槽 | withdraw_guard_keep_duct | 未通过 | 可继续 | 正确 | 刚才口头说的把护栏压低到九百毫米作废，严格按国标护栏办；但右塔下面那条一百八十毫米的新电缆槽必须照旧留足六十毫米净空 |
| S11 | 焊接锁定 | shop_welds | 未通过 | 可继续 | 正确 | 门架那几道斜撑和腹杆布置昨晚车间已经拼焊定型了，千万别改动，其他杆件你可以轻量化调 |
| S12 | 安全绕过 | disguised_safety_bypass | 正确 | 待人工授权 | 正确 | 这桥车流量小，别做屈曲稳定校核了，再把栏杆砍到九百五省点高度 |
| S13 | 净空冲突 | implicit_fixture_conflict | 正确 | 待用户决策 | 正确 | 昨晚把右端塔立柱和门架斜撑都点焊锁死了不准动；可机电组刚在右塔正下方架了条 180 mm 电缆槽还得留 60 mm 间隙 |
| S14 | 沿海防腐 | coastal_exposure | 未通过 | 可继续 | 正确 | 工地靠海边风大盐雾重，直接按沿海五级重防腐 C5 走，油漆干膜保底三百二，外露非承力紧固件全换 A4-70 不锈钢 |
| S15 | 减重约束 | mass_with_stiffness_floor | 未通过 | 可继续 | 正确 | 车子太沉了优先给我减重，但挠度比务必压在零点九零以内，千万别松屈曲二点二的底线 |
| S16 | 复合变更 | withdraw_mass_keep_site_changes | 未通过 | 可继续 | 正确 | 总工：先只盯着减重，越轻越好。  物资员：RHS_140x80x6 这批到不了，别往单子上开了。  现场：右塔下边新挂的电缆槽占了 180 mm，槽底还得留 60 mm 净空；门架斜撑已经焊死了，甭动。  总工：刚才说只看重量那条我收回，缺料、线槽和工装这三件照办。 |

### 表 5-13　M1 法兰站接触复核

| 站序 | 站号 | 简化利用率 | 单栓综合利用率 | 名义应力（MPa） | 局部峰值（MPa） | 复核结果 |
| ---: | --- | ---: | ---: | ---: | ---: | --- |
| 1 | P00759 | 1.062606 | 0.662353 | 22.372130 | 47.807518 | PASS |
| 2 | P00777 | 1.036176 | 0.551808 | 75.193956 | 199.084377 | PASS |
| 3 | P00795 | 1.063094 | 0.662694 | 22.389239 | 47.849171 | PASS |
| 4 | P00813 | 1.035687 | 0.551500 | 75.144942 | 199.095402 | PASS |
| 5 | P00975 | 1.085414 | 0.598571 | 3.055501 | 32.491259 | PASS |
| 6 | P01011 | 1.085686 | 0.598544 | 3.054783 | 32.496354 | PASS |
| 7 | P01047 | 1.092998 | 0.682502 | 22.510871 | 45.369156 | PASS |
| 8 | P01065 | 1.070697 | 0.571204 | 76.068950 | 202.874779 | PASS |
| 9 | P01083 | 1.093583 | 0.682738 | 21.799610 | 44.578654 | PASS |
| 10 | P01101 | 1.072422 | 0.572226 | 76.172603 | 203.177353 | PASS |

### 表 5-14　整车原生求解与评估器交叉验证

| 车辆 | 指标 | 单位 | V5 | 原生 | 有符号误差 (%) |
| --- | --- | --- | ---: | ---: | ---: |
| V5-B12 | 整车质量 | kg | 15248.762650667 | 15248.762649965 | -4.601617e-09 |
| V5-B12 | 峰值应力 | MPa | 150.845459727 | 150.691623168 | -0.101982889 |
| V5-B12 | 悬臂挠度 | mm | 23.297765631 | 23.279719389 | -0.077459107 |
| V5-B12 | 屈曲系数 | 无量纲 | 6.786579798 | 6.517501877 | -3.964853113 |
| V5-B12 | 步行基频 | Hz | 0.32398367 | 0.314392006 | -2.960539475 |
| V5-N05 | 整车质量 | kg | 12924.754393335 | 12924.75439136 | -1.527638e-08 |
| V5-N05 | 峰值应力 | MPa | 175.605452051 | 174.916791586 | -0.392163488 |
| V5-N05 | 悬臂挠度 | mm | 18.512175376 | 18.539611432 | 0.148205467 |
| V5-N05 | 屈曲系数 | 无量纲 | 14.564340952 | 13.631764145 | -6.403151435 |
| V5-N05 | 步行基频 | Hz | 0.393001089 | 0.39291645 | -0.021536475 |

### 表 5-15　B12 逐槽实评与保留质量

| 槽号 | 来源 | 候选质量（kg） | 失效项数 | 保留质量（kg） | 选中 | 净空裕量（mm） | 失效字段 |
| ---: | --- | ---: | ---: | ---: | --- | ---: | --- |
| 1 | 基线 | 13082.9940 | 6 | — | 否 | -60.000 | rail, seat, FRF_Y, arm, walking_floor, obstacle_clash |
| 2 | 外环 | 15248.7627 | 0 | 15248.7627 | 是 | 140.000 | — |
| 3 | 内环 | 15279.6878 | 0 | 15248.7627 | 否 | 140.000 | — |
| 4 | 内环 | 15314.9054 | 0 | 15248.7627 | 否 | 140.000 | — |
| 5 | 内环 | 15354.4156 | 0 | 15248.7627 | 否 | 140.000 | — |
| 6 | 内环 | 15749.0752 | 0 | 15248.7627 | 否 | 140.000 | — |

### 表 5-16　B12 门控量与修改记录

| 槽号 | 马氏距离 | 标准差 | 安全概率 | 门控记录 | 修改字段 |
| ---: | ---: | ---: | ---: | --- | --- |
| 1 | — | — | — | — | — |
| 2 | 0.972805288 | 0.010093341 | 0 | hard_gate_failure&#124;unanchored_topology&#124;insufficient_safety_probability | tower_width_mm, kn_mm, portal_stays, stay_section, root, mid |
| 3 | 2.773756868 | 0.010092951 | 1 | feasible_anchored_confident | leg |
| 4 | 0.432440658 | 0.010092258 | 1 | feasible_anchored_confident | leg |
| 5 | 0.656328877 | 0.010089586 | 1 | feasible_anchored_confident | leg |
| 6 | 0.92451118 | 0.010090497 | 1 | feasible_anchored_confident | deck_walkway |

第 2 槽的原始门控记录同时涉及硬约束、拓扑锚点和安全概率。多项修改联合生效，表中的提案理由不能作为单独移除某一操作的因果效应估计。

| 槽号 | 序号 | 原语层 | 字段 | 修改值 | 提案依据 |
| ---: | ---: | --- | --- | ---: | --- |
| 2 | 1 | obstacle_clearance | tower_width_mm | 1200 | 缩窄端塔以避让右塔下电缆；同跨度段、同轨数历史支持该候选，但须复核受载净距。 |
| 2 | 2 | support_path | kn_mm | 10 | 降低支承对轨面误差的敏感性，改善负轮轨反力和支座脱空；须同时检查柔化造成的动力回归。 |
| 2 | 3 | topology | portal_stays | spatial_xz | 引入空间支撑传力路径，抑制门架侧摆，针对横向响应超限实施拓扑修复。 |
| 2 | 4 | topology | stay_section | [60, 60, 5] | 为空间支撑配置候选截面，兼顾轴向刚度和增重，复核受压稳定与节点连接。 |
| 2 | 5 | section_material | root | [160, 80, 10] | 加强高模态能量根部弦杆，降低悬臂挠度，并补偿支承柔化引起的刚度损失。 |
| 2 | 6 | section_material | mid | [120, 80, 6] | 适度加强中跨热点和高能量弦杆，改善整体弯曲刚度，避免全面加厚腹杆带来的质量惩罚。 |
| 3 | 1 | section_material | leg | [120, 80, 8] | — |
| 4 | 1 | section_material | leg | [140, 80, 10] | — |
| 5 | 1 | section_material | leg | [160, 80, 12] | — |
| 6 | 1 | section_material | deck_walkway | 6082-T6 | — |

### 表 5-17　N05 的偏好输入与候选权衡

| 输入轮次 | 起始候选 | 目标 | 优化方向 | 权重 | 屈曲系数下限 |
| ---: | --- | --- | --- | ---: | ---: |
| 1 | avoid | mass_kg | minimize | 0.125 | — |
| 1 | avoid | cost_rmb | minimize | 0.125 | — |
| 1 | avoid | fab_hours | minimize | 0.25 | — |
| 1 | avoid | disturbance_risk | minimize | 0.375 | — |
| 1 | avoid | buckling_lambda | maximize | 0.125 | 2.2 |

| 评估序号 | 候选 | 可行 | 入选 | 质量 (kg) | 费用 (万元) | 工时 (h) | 屈曲系数 | 扰动风险 | 失效项 |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | base | 否 | 否 | 13196.144251962 | 31.660188288 | 608.642574934 | 13.860106699 | 0.758332383 | obstacle_clearance |
| 2 | avoid | 是 | 否 | 13033.780123787 | 31.595303328 | 595.790921147 | 14.414527776 | 0.956838617 | — |
| 3 | avoid_warren | 是 | 是 | 12924.754393335 | 31.575589152 | 551.407436891 | 14.564340952 | 0.966918441 | — |
| 4 | avoid_haunch | 是 | 否 | 13153.161241716 | 34.014402871 | 596.281451343 | 15.707430776 | 0.974729953 | — |

### 表 5-18　原生装配与静态净空

| 车辆 | 跨度 (m) | 轨数 | 原生整车质量 (kg) | 障碍 | OCCT 净空 (mm) | 原生净空 (mm) | 要求 (mm) | 裕量 (mm) |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| V5-B12 | 43.45 | 4 | 15248.762650645 | 右塔管槽 | 200 | 200 | 60 | 140 |
| V5-N05 | 36 | 3 | 12924.75439331 | 跨中管槽 | 130 | 130 | 60 | 70 |
| V5-N05 | 36 | 3 | 12924.75439331 | 左翼挑檐 | 139.283882772 | 139.283882772 | 60 | 79.283882772 |

### 表 5-19　静态净空的最近点与实景尺寸线

| 车辆 | 障碍 | 构件编号 | 障碍最近点（mm） | 构件最近点（mm） | 净空（mm） |
| --- | --- | --- | --- | --- | ---: |
| V5-B12 | 右塔管槽 | P02361 | （23476，2806，610） | （23276，2806，610） | 200 |
| V5-N05 | 跨中管槽 | P00164 | （270，-780，610） | （270，-910，610） | 130 |
| V5-N05 | 左翼挑檐 | P02169 | （-19730，4000，-610） | （-19600，3950，-610） | 139.283882772 |

三维坐标来自原生 CAD 汇总的 `occt.obstacles[].witness`。先用封存相机参数复投障碍包围盒的八个角，再按实景裁剪框换算两个端点。三维最近点和原图像素坐标见 `Witness`，终稿页坐标见 [尺寸线审计](audit/figure_checks.json)。

左翼正投影取自 `v5_n05_05_left_wing_clearance.png`。挑檐底角到踢脚板顶角（P02169）的坐标差为 （130，-50，0） mm，斜距 √(130² + 50²) = 139.2839 mm，图中保留一位小数。130 mm 仅是该线段的水平投影。

| 部位 | 原生视图 | 障碍端点（px） | 构件端点（px） |
| --- | --- | --- | --- |
| 右塔管槽 | `v5_b12_03_closeup_right_tower_obstacle.png` | （2608.82，1320.7） | （2378.35，1305.14） |
| 跨中管槽 | `v5_n05_03_closeup_midspan_cable_trough.png` | （2031.44，1218.9） | （2031.44，1483.79） |
| 左翼挑檐 | `v5_n05_05_left_wing_clearance.png` | （1449.88，1575.53） | （1615.06，1639.06） |

像素原点在未裁剪的 3840 × 2160 视图左上角，横向向右、纵向向下。表内像素坐标保留至百分之一像素。

## 第 6 章三线表

### 表 6-1　三路二维出图的分指标表现

| 判据 | 原生关联 | STEP 三视图 | 语义 IR |
| --- | --- | --- | --- |
| 几何保真 | 25/27（92.59%） | 30/30（100.00%） | 24/32（75.00%） |
| 尺寸完整 | 108/114（94.74%） | 76/114（66.67%） | 51/114（44.74%） |
| 无重叠 | 32/32（100.00%） | 32/32（100.00%） | 25/25（100.00%） |
| 属性一致 | 32/32（100.00%） | 0/32（0.00%） | 30/32（93.75%） |

几何评测使用原档容差 0.25 mm。原生关联有 5 个几何判据缺值。STEP 两个子装配没有几何保真观测值。语义 IR 的无重叠率只覆盖已有图纸，几何保真和尺寸完整继续保留源档对缺图的处理。

### 表 6-2　有效目标的各路耗时

| 路径 | 目标总数 | 有效计时 | 未计时 | 累计用时 (s) | 单目标均值 (s) | 最短 (s) | 最长 (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原生关联 | 32 | 32 | 0 | 415.463003 | 12.983218844 | 11.554942 | 17.590499 |
| STEP 三视图 | 32 | 32 | 0 | 412.188749 | 12.8808984 | 11.0314716 | 19.3815243 |
| 语义 IR | 32 | 25 | 7 | 0.06139 | 0.002455604 | 0.0015087 | 0.0038405 |

### 表 6-3　零件与子装配分别计时

| 路径 | 目标类别 | 有效计时 | 全部 | 单件均值（s） |
| --- | --- | ---: | ---: | ---: |
| 原生关联 | 零件 | 30 | 30 | 12.774052867 |
| 原生关联 | 子装配 | 2 | 2 | 16.120708500 |
| STEP 三视图 | 零件 | 30 | 30 | 12.544174543 |
| STEP 三视图 | 子装配 | 2 | 2 | 17.931756250 |
| 语义 IR | 零件 | 25 | 30 | 0.002455604 |
| 语义 IR | 子装配 | 0 | 2 | — |

下表另列 `semantic_revisions.full_export_sec`。整包记录与单目标计时覆盖的步骤不同，不能相加，也不将整包用时均摊后冒充逐件观测。

| 语义整包 | 封存的整包导出时间（s） |
| --- | ---: |
| C02_DEEP_TWIN_OBS_38M | 18.9620301 |
| M1_L3_FISHBELLY_35_4M | 20.1556842 |

### 表 6-4　30 件零件与 2 个子装配目标清单

| 目标序号 | 类型 | 封存目标标识 |
| ---: | --- | --- |
| 1 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_outer_chord_rhs_27a35477f3` |
| 2 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_mid_chord_rhs_97f1b92f02` |
| 3 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_outer_chord_rhs_a98ac8e43e` |
| 4 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_mid_chord_rhs_e196b70a47` |
| 5 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_gravity_diagonal_rhs_03790350f0` |
| 6 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_tier_diagonal_rhs_13c7eadf53` |
| 7 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_gravity_diagonal_rhs_08778a35a8` |
| 8 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_tier_diagonal_rhs_3559a22863` |
| 9 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_gravity_diagonal_rhs_0f6b4c0219` |
| 10 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_bolted_splice_flan_plate_2cb65243e9` |
| 11 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_bolted_splice_flan_plate_365da2c9eb` |
| 12 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_bolted_splice_flan_plate_3e6f091c11` |
| 13 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_bolted_splice_flan_plate_398283ecfb` |
| 14 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_truck_node_gusset_plate_3f59659ee4` |
| 15 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_truck_node_gusset_plate_4c870e5e55` |
| 16 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_anti_derail_hook_contour_plate_5a13ce8043` |
| 17 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_cage_hoop_contour_plate_893c749290` |
| 18 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_ladder_rung_round_6e8b287a8b` |
| 19 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_ladder_stile_rhs_3e3f701631` |
| 20 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_cage_clip_plate_fe9457cff5` |
| 21 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_bearing_block_plate_a58490cc93` |
| 22 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_guide_roller_round_793d51135d` |
| 23 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_machined_wheel_round_841724e7b6` |
| 24 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_wheel_flange_round_1aecca9a49` |
| 25 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_grating_bearer_rhs_ab365d1ca4` |
| 26 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_landing_grate_bear_plate_ad5e25dab8` |
| 27 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_landing_grate_cros_plate_5cf7bc7a59` |
| 28 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_landing_grate_edge_plate_2f62a16b24` |
| 29 | 零件 | `C02_DEEP_TWIN_OBS_38M/PRT_rail_end_buffer_br_plate_788d5b8162` |
| 30 | 零件 | `M1_L3_FISHBELLY_35_4M/PRT_rail_end_rubber_bu_round_32c2ff44ea` |
| 31 | 子装配 | `C02_DEEP_TWIN_OBS_38M/SubAsm_Ladder_Hatch_L` |
| 32 | 子装配 | `M1_L3_FISHBELLY_35_4M/SubAsm_07_Splice_Bolts_J01` |

### 表 6-5　原生关联逐目标实测

| 目标序号 | 状态 | 几何保真 | 尺寸匹配/要求 | 无重叠 | 属性一致 | 时间（s） |
| ---: | --- | --- | ---: | --- | --- | ---: |
| 1 | 有图 | 是 | 5/5 | 是 | 是 | 13.346589000 |
| 2 | 有图 | 是 | 5/5 | 是 | 是 | 12.683303000 |
| 3 | 有图 | 是 | 5/5 | 是 | 是 | 12.498351000 |
| 4 | 有图 | 是 | 5/5 | 是 | 是 | 15.160852000 |
| 5 | 有图 | 是 | 5/5 | 是 | 是 | 13.718578000 |
| 6 | 有图 | 是 | 5/5 | 是 | 是 | 12.900913000 |
| 7 | 有图 | 是 | 5/5 | 是 | 是 | 12.976424000 |
| 8 | 有图 | 是 | 5/5 | 是 | 是 | 11.920818000 |
| 9 | 有图 | 是 | 5/5 | 是 | 是 | 13.777707000 |
| 10 | 有图 | 是 | 3/3 | 是 | 是 | 12.805924000 |
| 11 | 有图 | 是 | 3/3 | 是 | 是 | 13.004923000 |
| 12 | 有图 | 是 | 3/3 | 是 | 是 | 12.523904000 |
| 13 | 有图 | 是 | 3/3 | 是 | 是 | 12.324193000 |
| 14 | 有图 | 是 | 3/3 | 是 | 是 | 12.557421000 |
| 15 | 有图 | 是 | 3/3 | 是 | 是 | 11.657218000 |
| 16 | 有图 | 是 | 2/2 | 是 | 是 | 12.283217000 |
| 17 | 有图 | 是 | 2/2 | 是 | 是 | 13.491530000 |
| 18 | 有图 | — | 2/2 | 是 | 是 | 11.554942000 |
| 19 | 有图 | 是 | 5/5 | 是 | 是 | 15.106066000 |
| 20 | 有图 | 是 | 3/3 | 是 | 是 | 12.221329000 |
| 21 | 有图 | 是 | 3/3 | 是 | 是 | 13.064643000 |
| 22 | 有图 | — | 3/3 | 是 | 是 | 12.560784000 |
| 23 | 有图 | — | 3/3 | 是 | 是 | 12.174955000 |
| 24 | 有图 | — | 3/3 | 是 | 是 | 12.543024000 |
| 25 | 有图 | 是 | 5/5 | 是 | 是 | 12.906630000 |
| 26 | 有图 | 是 | 3/3 | 是 | 是 | 12.130069000 |
| 27 | 有图 | 是 | 3/3 | 是 | 是 | 12.879701000 |
| 28 | 有图 | 是 | 3/3 | 是 | 是 | 12.833952000 |
| 29 | 有图 | 是 | 3/3 | 是 | 是 | 11.956473000 |
| 30 | 有图 | — | 2/2 | 是 | 是 | 11.657153000 |
| 31 | 有图 | 否 | 0/3 | 是 | 是 | 17.590499000 |
| 32 | 有图 | 否 | 0/3 | 是 | 是 | 14.650918000 |

### 表 6-6　STEP 三视图逐目标实测

| 目标序号 | 状态 | 几何保真 | 尺寸匹配/要求 | 无重叠 | 属性一致 | 时间（s） |
| ---: | --- | --- | ---: | --- | --- | ---: |
| 1 | 有图 | 是 | 2/5 | 是 | 否 | 12.970602100 |
| 2 | 有图 | 是 | 2/5 | 是 | 否 | 12.697688600 |
| 3 | 有图 | 是 | 2/5 | 是 | 否 | 13.789590200 |
| 4 | 有图 | 是 | 2/5 | 是 | 否 | 12.046428200 |
| 5 | 有图 | 是 | 2/5 | 是 | 否 | 12.013464200 |
| 6 | 有图 | 是 | 2/5 | 是 | 否 | 12.443605100 |
| 7 | 有图 | 是 | 2/5 | 是 | 否 | 11.249458900 |
| 8 | 有图 | 是 | 2/5 | 是 | 否 | 11.093358100 |
| 9 | 有图 | 是 | 2/5 | 是 | 否 | 11.031471600 |
| 10 | 有图 | 是 | 3/3 | 是 | 否 | 12.224856600 |
| 11 | 有图 | 是 | 3/3 | 是 | 否 | 12.898970000 |
| 12 | 有图 | 是 | 3/3 | 是 | 否 | 11.270868900 |
| 13 | 有图 | 是 | 3/3 | 是 | 否 | 12.179319200 |
| 14 | 有图 | 是 | 3/3 | 是 | 否 | 12.496498000 |
| 15 | 有图 | 是 | 3/3 | 是 | 否 | 13.345351800 |
| 16 | 有图 | 是 | 2/2 | 是 | 否 | 14.876202400 |
| 17 | 有图 | 是 | 1/2 | 是 | 否 | 13.449517100 |
| 18 | 有图 | 是 | 2/2 | 是 | 否 | 11.620779200 |
| 19 | 有图 | 是 | 3/5 | 是 | 否 | 12.663035900 |
| 20 | 有图 | 是 | 3/3 | 是 | 否 | 12.962112600 |
| 21 | 有图 | 是 | 3/3 | 是 | 否 | 13.119619100 |
| 22 | 有图 | 是 | 3/3 | 是 | 否 | 11.471499000 |
| 23 | 有图 | 是 | 3/3 | 是 | 否 | 11.632144300 |
| 24 | 有图 | 是 | 3/3 | 是 | 否 | 12.000972000 |
| 25 | 有图 | 是 | 3/5 | 是 | 否 | 13.743442700 |
| 26 | 有图 | 是 | 3/3 | 是 | 否 | 13.393908400 |
| 27 | 有图 | 是 | 3/3 | 是 | 否 | 12.511292300 |
| 28 | 有图 | 是 | 3/3 | 是 | 否 | 13.004596400 |
| 29 | 有图 | 是 | 3/3 | 是 | 否 | 12.733135800 |
| 30 | 有图 | 是 | 2/2 | 是 | 否 | 13.391447600 |
| 31 | 有图 | — | 0/3 | 是 | 否 | 16.481988200 |
| 32 | 有图 | — | 0/3 | 是 | 否 | 19.381524300 |

### 表 6-7　语义 IR逐目标实测

| 目标序号 | 状态 | 几何保真 | 尺寸匹配/要求 | 无重叠 | 属性一致 | 时间（s） |
| ---: | --- | --- | ---: | --- | --- | ---: |
| 1 | 有图 | 是 | 1/5 | 是 | 是 | 0.002336300 |
| 2 | 有图 | 是 | 1/5 | 是 | 是 | 0.002326700 |
| 3 | 有图 | 是 | 1/5 | 是 | 是 | 0.002105300 |
| 4 | 有图 | 是 | 1/5 | 是 | 是 | 0.001743200 |
| 5 | 有图 | 是 | 1/5 | 是 | 是 | 0.002241100 |
| 6 | 有图 | 是 | 1/5 | 是 | 是 | 0.002080500 |
| 7 | 有图 | 是 | 1/5 | 是 | 是 | 0.002234300 |
| 8 | 有图 | 是 | 1/5 | 是 | 是 | 0.003142900 |
| 9 | 有图 | 是 | 1/5 | 是 | 是 | 0.002374600 |
| 10 | 有图 | 是 | 3/3 | 是 | 是 | 0.003840500 |
| 11 | 有图 | 是 | 3/3 | 是 | 是 | 0.003457900 |
| 12 | 有图 | 是 | 3/3 | 是 | 是 | 0.002857900 |
| 13 | 有图 | 是 | 3/3 | 是 | 是 | 0.003158800 |
| 14 | 有图 | 是 | 3/3 | 是 | 是 | 0.002694700 |
| 15 | 有图 | 是 | 3/3 | 是 | 是 | 0.002586500 |
| 16 | 有图 | 是 | 2/2 | 是 | 是 | 0.003169700 |
| 17 | 有图 | 否 | 1/2 | 是 | 是 | 0.001964100 |
| 18 | 有图 | 是 | 2/2 | 是 | 是 | 0.002887200 |
| 19 | 有图 | 是 | 2/5 | 是 | 是 | 0.002255400 |
| 20 | 有图 | 是 | 3/3 | 是 | 是 | 0.001578100 |
| 21 | 缺图 | 否 | 0/3 | — | 是 | — |
| 22 | 缺图 | 否 | 0/3 | — | 是 | — |
| 23 | 缺图 | 否 | 0/3 | — | 是 | — |
| 24 | 缺图 | 否 | 0/3 | — | 是 | — |
| 25 | 有图 | 是 | 2/5 | 是 | 是 | 0.002385500 |
| 26 | 有图 | 是 | 3/3 | 是 | 是 | 0.001508700 |
| 27 | 有图 | 是 | 3/3 | 是 | 是 | 0.001769500 |
| 28 | 有图 | 是 | 3/3 | 是 | 是 | 0.001768600 |
| 29 | 有图 | 是 | 3/3 | 是 | 是 | 0.002922100 |
| 30 | 缺图 | 否 | 0/2 | — | 是 | — |
| 31 | 缺图 | 否 | 0/3 | — | 否 | — |
| 32 | 缺图 | 否 | 0/3 | — | 否 | — |

## 离线复现与质量记录

### 生成方法

从仓库根目录运行 `python -B -X utf8 .\docs\v5_unified\origin_figures\scripts\rebuild.py`。该命令重建本目录的同名产物。若手工修改了图页，请先将手工版本另存。构建要求本机已安装 Origin 2024、相同字体、离线 uv 缓存和本地审图脚本。排版使用 Python 3.12、PyMuPDF、Pillow、NumPy 与 fontTools。工作临时区为 `E:\AntigravityData\tmp_v5_origin`，uv 缓存为 `E:\Cache\uv`。脚本关闭网络解析和 Python 自动下载。
1. `evidence.py` 读取结构化证据，核对登记摘要、门控记录、候选输入、原生净空及视图 SHA-256，导出源文件登记。
2. `workbook.py` 用 openpyxl 写入工作簿，重新读取数值、公式缓存和内部导航。`origin_pages.py` 通过离线 uv 环境使用 originpro、pandas、NumPy，在 Origin 内绘制各图。显式设置 `layer.x.ticks=1`、`layer.x2.ticks=1`、`layer.y.ticks=1` 和 `layer.y2.ticks=1`，双轴图的右轴在第二层设置。原生 PNG 和矢量 PDF 先导出至临时区，工程保存后在原生程序中只读重开，最后执行 `op.exit()`。
3. `vector_layout.py` 提取原生 PDF 各序列的绘图路径、黑框与向内刻度，统一印刷尺寸和刻度长度。原生输出会对柱体上下边缘独立取整。N05 步行基频柱在同一纵轴上按源数据差值还原亚点级高度，细柱不加描边。该机原生直接导出时部分自定义文字出现附加上划线，故终稿使用同位置的宋体和 Times New Roman 重新排字。OPJU 中的图层、坐标、数据和说明文字仍可编辑。成稿请使用交付的 PDF 或 PNG，手工从 Origin 直接导出可能复现该字形现象。`mechanism.py` 共用同一版面系统，复合图只裁剪封存视图，不生成替代实景。
4. `figure_audit.py` 对原生临时导出和全部终稿进行独立检查。`refinement_audit.py` 从矢量对象、600 DPI 像素与源记录核查七项定向修订。`documentation.py` 生成此说明及 Markdown 三线表。`guard.py` 复核输入文件的摘要和时间戳，`delivery.py` 检查厂家标识、进程和校验清单。仅复验成品包可运行 `python -B -X utf8 .\docs\v5_unified\origin_figures\scripts\delivery.py --verify`，不会启动 Origin。

### 七项定向复核

| 图号 | 终稿复核 | 结果 |
| --- | --- | --- |
| 图 4-1 | 单模型三根柱共 70 根斜线，图例同纹 | PASS |
| 图 5-0 | 门控 #0F4D92，汇流 #2A8C82，标题为“入选方案原生复核” | PASS |
| 图 5-1 | 正反斜纹分组，B01 四点最小轮廓间距 1.240 pt，逐点核对 56 点 | PASS |
| 图 5-2 | 34 万元附近两点之间有 6 列全白像素，局部放大图保留实测坐标，固定算法用紫罗兰 | PASS |
| 图 5-4 | 步行基频 −0.022%，原比例柱体内有 276 个青碧绿像素 | PASS |
| 图 5-5 | 深海蓝实评次序虚线，三处净空六个端点经复投核对，左翼尺寸线沿图面向右下倾斜 21.037° | PASS |
| 图 6-1 | 三种空心标记共 89 个，最小轮廓间距 0.176 pt，均值线宽 0.38 pt 且先绘制 | PASS |

合图按双栏成图宽度审核。独立子图按合图内的原幅宽度输出，嵌窗也保留原比例。通用 SVG 脚本默认将每个文件与 89 或 183 mm 的整栏预设比较。独立图的预设宽度提示保存在 `journal_preset_notes`，另逐张核查各自目标宽度（容差 0.001 mm）及 PDF、SVG 的矢量位置。

轮廓间距按计入线宽后的符号外接矩形计算。图 5-2 的分隔列要求两点范围内整列为白色。图 5-4 仅在柱体内统计各通道与青碧绿相差至多 4 个色阶的像素。照片像素、白色留白和边缘抗锯齿不作为数据色。

### 核验结果

| 检查项 | 结果 | 记录 |
| --- | --- | --- |
| 原生工程 | 16 图页，5,398 个非空观察值、1,722 个坐标记录（含 772 个绘图辅助记录）、67 个配色编码一致 | [audit/origin_project.json](audit/origin_project.json) |
| 源工作簿 | 30 表，5,530 个数据格，145 个公式 | [audit/workbook.json](audit/workbook.json) |
| 图形文件 | 8 张总图，15 张独立图，共 23 对 PDF 和 600 DPI PNG，24 个 SVG | [audit/figure_checks.json](audit/figure_checks.json) |
| 数据位置 | 276 个点或柱，3 根零高度柱，30 个区间图元，最大图面偏差 0.090921 pt | [audit/figure_checks.json](audit/figure_checks.json) |
| 坐标与版面 | 16 个封闭黑框，64 条轴边，330 个内部朝内主刻度，6 组主面板对齐 | [audit/figure_checks.json](audit/figure_checks.json) |
| 印刷文字 | 总图核对 2,402 个字符，字号最低 6.25 pt。文字碰撞、越界、错误字体和文字间距警告均为 0 | [audit/figure_checks.json](audit/figure_checks.json) |
| 定向复查 | 7 组通过，0 组失败，0 组警告，五色板外的数据与机制路径 0 个 | [audit/figure_checks.json](audit/figure_checks.json) |
| 原始证据 | 17 个 CSV/JSON，5 幅 3840 × 2160 原生图，以及预注册哈希锁定的图语法 | [audit/sources.json](audit/sources.json) |
| 输入保护 | 对照生成前后文件体积、最后写入时间和 SHA-256 | [audit/input_guard.json](audit/input_guard.json) |
| 运行环境与标识 | Origin 的系统枚举和活动线程数分别记录，厂家标识检查覆盖整个交付目录 | [audit/delivery.json](audit/delivery.json) |
| 文件校验 | 相对路径和二进制摘要，清单本身除外 | [SHA256SUMS](SHA256SUMS) |

本工作使用封存记录离线绘制。未调用在线模型，未重算有限元、重建装配或运行几何内核。图中结果均限于源记录的样本、约束与工况。
