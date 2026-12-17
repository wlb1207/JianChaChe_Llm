# 当前实验与验收版本

旧版原始结果文件保留作历史记录。当前方法采用以下统一入口和数据：

- 桌面与实验共享：`design_contract.py`、`design_search.py`、`closed_loop_runner.py`。
- 单方案原生校核和CAD：`run_section_design.py`；设计哈希、实际参数和证据完整性决定验收状态。
- 目标搜索：`step3_goal_search_trace_v2.json`。
- 六类构造任务：`step5_multitask_results_v2.json`，T2显式复用Step 3。
- 同预算方法比较：`step4_fair_search_protocol_v2.json`、`step4_fair_search_results_v2.json`。完整结束须检查结果中的`completed`，不能只依据文件存在。
- 汇总：运行`collect_gap_acceptance.py --output <验收目录>`，从原始结果重新生成CSV和报告；完整比较图使用`plot_gap_acceptance.py --output <同一目录>`。

搜索的最优性范围为选定布置与冻结规格库。每个候选均计入名义与实测截面两次物理评价；已验证缓存和新增求解分别记录。没有当前方案的原生CAD证据只报告力学可行；有干涉时仍须工程审查。重复构造任务不视为独立外部泛化测试，也不以缓存命中后的耗时宣称加速。

2026-12-11工程图修复：当前同一T4副本为 `E:\SolidWorks_CAD_Workspace\models\drawing_t4_20261211_v3`，全实例及三类固定构件二维BOM核验通过，仍有166项干涉待工程复核。V2后经二维BOM发现31号筋板多1块，已被当前版本替代，不再单独列为当前通过记录。38件结构截面按原生文件SHA256一致性复用保存回读；APDL沿用同参数已核验记录，本轮没有新增求解。

详见[CAD装配修复报告](C:/Users/12556/Documents/Codex/2026-12-09/ni-k/outputs/缺口修复验收/CAD装配修复报告.md)。
