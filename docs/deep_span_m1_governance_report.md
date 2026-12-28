# Wave 1 A2 治理与代理模型离线复核

`engineering_release: false`

## 身份与判定

按 Step 1 封存图、输入和启动记录追溯构造 16.4 m 母型回执。650 个 BEAM188 单元按 L1 梁理想化归类，求解器为历史 ANSYS 18.0。未重读归档二进制，未取得人工签发。内容摘要用于识别变更，审批链的 Ed25519 测试使用临时密钥。
本次未启动求解、CAD 内核或在线模型。

|破坏|结果|定位|
|---|---|---|
|missing_diagonal|BLOCKED / FAIL|MISSING_MEMBER P00005/E165 x=[-8456.697191,-7793.827106] mm|
|rotated_chord|BLOCKED / FAIL|ORIENTATION_TAMPERING P00083/E51 x=[-3225.234442,-3130.234442] mm|
|stale_native|BLOCKED / UNVERIFIED|STALE_RECEIPT_MISMATCH  |

双规范使用同一物理图上的合成有符号节点位移。钢桁净活载悬臂与跨中比值分别为 1.12 和 1.12，旧总挠度分别为 0.75 和 0.64，差为 +0.37 和 +0.48。取消额定试验后，旧规范总判定降为 UNVERIFIED。这些数值只验证判定逻辑。

|编辑|命中 / 失效|CAD / FEA 重算|
|---|---:|---:|
|paraphrase|9 / 0|0 / 0|
|limit|7 / 2|0 / 0|
|stock|2 / 7|0 / 1|
|material|2 / 7|0 / 1|
|obstacle|0 / 9|1 / 1|
|boundary|5 / 4|0 / 1|
|norm|7 / 2|0 / 0|

各编辑相对同一基线，统计解析后的九阶段键。CAD 缓存仅指中心线布局，截面实体和下料数据随 mass_bom 失效。未计时或执行真实重算。
另按冷启动、改写、限值、换材、制动、规范、恢复原方案连续更新。在无淘汰且前序均成功的假设下，失效数依次为 9、0、2、7、4、2、0。恢复原方案命中全部九阶段。

## Wave 4C 台账

56 行中 Q355B、6061-T6、Q460C 分别为 47、5、4 行。全部为 20 kN、125 Pa，46 行 n1=4，56 行未经 CAD 域验证。
lc2_peak_stress_mpa 与 combo_b_peak_mpa 完全相等。lc2_global_uymin_mm 与 governing_down_mm 互为相反数，原值最大差 137.0512 mm，统一方向后最大差 0.0 mm。剩余五列的统计独立性未获证明。
按逐例诊断筛出 42 行。A、B 在表内，C 为外部 MPP 角点。历史 39 应更正为 **40**。见 [逐行台账](m1_governance/wave4c_audit_ledger.json) 和 [隔离清单](m1_governance/wave4c_quarantine_manifest.csv)。本次未改动旧数据或训练入口。

## 分桥留一

9 个锚点按 7 座桥留出。34 m 名义与 MPP 同组，35.4 m 修复前后同组。RMSE 按 9 条留出预测汇总，区间为名义 95% 观测区间。

|响应|快速 RMSE|GP RMSE|覆盖|策略|复核|
|---|---:|---:|---:|---|---|
|stress_mpa|0.111025803|0.108985753|6/9|GP_CORRECTED|UNDER_COVERED_ESCALATE|
|tip_mm|0.048819447|0.041181529|8/9|GP_CORRECTED|LIMITED_SAMPLE_REVIEW|
|mid_mm|0.009397565|0.037654896|6/9|RAW_FAST_SOLVER_FALLBACK|UNDER_COVERED_ESCALATE|
|f1_hz|0.006122800|0.004255492|6/9|GP_CORRECTED|UNDER_COVERED_ESCALATE|
|f2_hz|0.009974725|0.008798989|8/9|GP_CORRECTED|LIMITED_SAMPLE_REVIEW|
|wheel_n|3.512980769|2.265639343|8/9|GP_CORRECTED|LIMITED_SAMPLE_REVIEW|

GP 未改善 RMSE 时回退。覆盖少于 8/9 时升级复核，复核范围纳入留出最大绝对误差。全部通道低于 95%，扩大范围没有新的覆盖保证。选择和评价共用小样本，缺少独立外测。

保守筛查仅接受 16.41–35.4 m 双轨对称钢桁。标准化最近邻距离上限 1.0，归一化预测标准差上限 0.40，利用率达到 0.88 即弃权。这些是策略参数。构造挑战中域内接受 3/3，域外弃权 9/9，临界弃权 2/2，误接受 0/11。该比例不能估计现场失效概率。

## 复核边界

完整旧入口受 WLB 隔离及工作树 CRLF 差异限制。补充检查只在内存中采用原摘要验证过的文本换行，重建 5 份全局输入，复核 4 份壳模型记录、7 个 Origin 工程及 Elevation 的 57 份记录和 48 次运行。未执行 WLB 回读或完整原生回放，不能据此声称三项原命令全部通过。

复现命令为 `python -B -X utf8 -m IntelligentDesignEngine.deep_span.m1_governance.run_m1_governance_verify --offline`。需保留本机 E 盘历史元数据和原项目依赖。
