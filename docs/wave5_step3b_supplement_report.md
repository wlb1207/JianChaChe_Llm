# Step 3B 独立补充试验记录

本附录接续[主试验报告](wave5_step3b_agent_report.md)。原 77 个单元、449 份完整回执、通过率、检验与盲测结果均冻结。补试使用同一模型和 11 工况判官，从各自既有失败迭代出发，提供缺口、目录及一般工程提示，由模型逐步提出 JSON 增量修改。每个缺案总计最多 8 次联网尝试、3 次实质提交。未使用自动调参器。补试受起点和提示变化影响，不合并估计原矩阵的成功概率。

本轮 gpt-6.1-sol 共 39 次 SSE 调用、183,286 Token。7 个缺案中，3 个形成通过原生校核的补试终案。

## 单元账本

|单元|失败起点及步号|调用|提交|Token|结果|
|---|---|---:|---:|---:|---|
|L3_02 移轨|l3_L3_02_3 第 8 步|8|0|40,512|未形成待批方案|
|L3_01 换材|l3_L3_01_2 第 6 步|8|0|43,924|未形成待批方案|
|L2_02 声屏障|cold_L2_02_1 第 8 步|8|1|32,127|提交未通过|
|L4_02 双箱梁|cold_L4_02_2 第 8 步|3|1|11,320|原生复核通过|
|L4_02 截面锁|lock_L4_02_1 第 8 步|8|1|40,309|原生平衡未过，续试无提交|
|L4_01 刚度安全|preference_L4_01_2 第 8 步|2|1|7,343|原生复核通过|
|L4_01 轮压|preference_L4_01_3 第 8 步|2|1|7,751|原生复核通过|

### 协商与未通过项

两道 L3 均进行 8 次真实松弛探测，无通过提案，未启动 L3 补试求解。原矩阵的自主谈判仍为 0/6。主报告的移轨截面敏感性算例仍单独归属工程研究。

|任务|步号|协商变更|未过项|
|---|---:|---|---|
|L3_01 换材|1|wheel_count=6|mass (差 2462 kg)、CHORD_SLENDER_FACE (差 4.955 )、steel_stair_mm (差 0.5 mm)、stress_utilization (差 0.6617 )|
|L3_01 换材|2|wheel_count=6|mass (差 1459 kg)、frequency (差 0.01903 Hz)、stress_utilization (差 0.2705 )|
|L3_01 换材|3|wheel_count=8|mass (差 2126 kg)、stress_utilization (差 0.2646 )|
|L3_01 换材|4|wheel_count=6|mass (差 891.3 kg)、BETA_BELOW_LIMIT (差 0.05 )、stress_utilization (差 2.557 )|
|L3_01 换材|5|material=6061-T6、wheel_count=6|kq_case1 (差 0.09994 )、kq_case2 (差 0.07142 )、adhesion (差 0.2498 kN)、BETA_BELOW_LIMIT (差 0.08333 )、frequency (差 0.207 Hz)、min_kq (差 0.33 )、stair_handrail_n (差 93.66 )、stress_utilization (差 1.48 )|
|L3_01 换材|6|wheel_count=4|mass (差 1302 kg)、stress_utilization (差 0.5027 )、wheel_limit_kn (差 4.581 kn)|
|L3_01 换材|7|wheel_count=6|mass (差 1674 kg)、stress_utilization (差 0.5065 )|
|L3_01 换材|8|material=6061-T6、wheel_count=6|min_kq (差 0.06538 )、stress_utilization (差 0.8315 )|
|L3_02 移轨|1|—|protected_or_invalid_change|
|L3_02 移轨|2|rail_gauge=2700、wheel_count=8|kq_case1 (差 0.2867 )、kq_case2 (差 0.328 )、uplift (差 5.354 kN)、adhesion (差 0.3959 kN)、BETA_BELOW_LIMIT (差 0.06667 )、frequency (差 0.6603 Hz)、min_kq (差 0.6719 )、stress_utilization (差 0.114 )|
|L3_02 移轨|3|rail_gauge=6000、wheel_count=8|mass (差 314.9 kg)、adhesion (差 0.8126 kN)、frequency (差 0.6982 Hz)、stress_utilization (差 0.1132 )|
|L3_02 移轨|4|rail_gauge=6000、wheel_count=8|mass (差 51.37 kg)、adhesion (差 0.4419 kN)、BETA_BELOW_LIMIT (差 0.06667 )、frequency (差 0.02173 Hz)、stress_utilization (差 1.379 )|
|L3_02 移轨|5|rail_gauge=6000、wheel_count=8|mass (差 690.5 kg)、adhesion (差 1.52 kN)、stress_utilization (差 0.1214 )|
|L3_02 移轨|6|rail_gauge=5200、wheel_count=8|invalid_geometry_or_spec|
|L3_02 移轨|7|rail_gauge=6000、wheel_count=8|outside_catalog|
|L3_02 移轨|8|rail_gauge=6000、wheel_count=8|invalid_geometry_or_spec|
|L2_02 声屏障|1|—|portal_passage_width_exceeded|
|L2_02 声屏障|2|—|shoulder_portal_clearance (差 47 mm)、portal_headroom|
|L2_02 声屏障|3|—|portal_headroom|
|L2_02 声屏障|4|—|portal_passage_width_exceeded|
|L2_02 声屏障|5|—|frequency (差 0.6479 Hz)、wheel_limit_kn (差 0.4884 kn)|
|L2_02 声屏障|6|—|frequency (差 0.04478 Hz)|
|L2_02 声屏障|7|—|stress_utilization (差 0.03838 )|
|L2_02 声屏障|8|—|BETA_BELOW_LIMIT (差 0.05 )|

## 原生复核与平衡门限

各批包含 11 个静力工况和 6 阶预应力模态。力残差小于 0.01 N、矩残差小于 2 N·mm 是必要条件。下表残差为绝对值最大的分量。原生完成、物理判定和 WLB 读回分别核对。

|任务|质量/kg|轮压/kN|Kq|基频/Hz|最大位移/mm|力残差/N|矩残差/N·mm|判定|
|---|---:|---:|---:|---:|---:|---:|---:|---|
|L4_02 双箱梁|14366.4964|33.3167|2.7481|1.2759|13.4674|0.0002212|1.001708|通过|
|L4_02 截面锁|—|—|—|1.2236|19.7254|0.0002109|2.125721|平衡不通过|
|L4_02 截面锁（细化坐标）|—|—|—|1.2236|19.7254|0.0002237|2.153572|平衡不通过|
|L4_01 刚度安全|11399.5115|29.7154|2.5579|1.4338|20.7807|0.0002167|0.080974|通过|
|L4_01 轮压|13476.6818|42.2949|2.9504|3.1012|16.1914|0.0000390|0.217723|通过|

L4_02 双弦锁为 80×100×6 mm。首个已提交方案快筛通过，原生矩残差超限。保留骨架、材料和网格连接，将插值节点坐标从小数点后 7 位提高至 11 位另算一次，矩残差仍超限。两批均标为 REJECTED_EQUILIBRIUM，归档仅依据求解与结果文件完整性。原生拒绝反馈后，模型剩余 6 次调用均为快筛，未再次提交。未将诊断结果提升为终案。

本轮 5 批求解的日志均为 0 ERROR、0 WARNING。ETABLE 与二进制 SENE 的最大相对 L1 差为 9.049e-17。已归档并读回 28 个大型结果，待归档为零。

## L4_01 三个偏好来源的独立路线

保留主试验经济快交组，加入刚度安全与低轮压补试通过案。以同一硬约束复筛后，按三组权重重新评价原生七目标损失。各路线标签指生成时的目标。三者在该候选集中均非支配。

|生成偏好|制造费/元|质量/kg|轮压/kN|Kq|最大位移/mm|基频/Hz|
|---|---:|---:|---:|---:|---:|---:|
|经济快交|157076.187|14165.194|43.720|3.063|24.655|3.099|
|高刚度高安全|124976.890|11399.512|29.715|2.558|20.781|1.434|
|低轮压护桥|149309.771|13476.682|42.295|2.950|16.191|3.101|

|评估权重|经济快交组|刚度安全组|低轮压组|最低损失路线|
|---|---:|---:|---:|---|
|经济快交|1.4359|1.3646|1.3906|高刚度高安全|
|高刚度高安全|0.9774|1.2830|0.9665|低轮压护桥|
|低轮压护桥|1.2162|1.0833|1.1791|高刚度高安全|

刚度安全组的成本与轮压最低，但一阶基频处于避让带下方，刚度损失偏高。低轮压组的最大位移最小，在刚度安全权重下更优。经济快交组的抗倾覆系数最高，在三种权重下均未取得最低损失。生成偏好和实际排序并不一致，故不能从三条可行路线推出模型已稳定遵循偏好。

## 验签

原矩阵证据摘要为 `1923cd8a17a78e592353cefd77456a124fe15d32b4e31843dec7dd5354753406`。[补试证据](wave5_step3b_supplement_evidence.json)包含各步请求封签、轨迹摘要、失败原因、原生回执及归档凭据。使用 `--offline --supplement` 独立回放。engineering_release=false。
