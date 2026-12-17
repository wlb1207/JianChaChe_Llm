# 第 1 步自查闭环与第 2 步独立未见多模型单变量对照实验报告（v2.0 封版）

> **研究对象**：单层不可伸缩对称 32° 轨行式桥梁检查车（原厂母型盘龙柳江特大桥 `JC4.2.0` / `JC-GD-NG`）  
> **冻结系统基线**：`v2.0-sealed-20261211`（`system_v2_freeze_manifest.json`）  
> **冻结测试协议**：`step2_independent_eval_protocol_v2.json`（`SHA-256`: `75806e5078b62a91d1b997c45df0f37f8e24124a7eb71b213b43a798f23501aa`，在首次调用任何模型前锁定，全程零修改）  
> **实测原始数据**：`step2_independent_results_v2.json` ｜ CSV 导出：`step2_suite_a_summary.csv` / `step2_suite_b_summary.csv` / `step2_paired_mcnemar.csv` ｜ 图表：`step2_independent_multimodel_comparison.png`

---

## 一、第 1 步系统改造（v2.0 封版）自查复核与修复记录

在启动第 2 步之前，对第 1 步同步改造后的 Python 求解核心与 .NET 8 WPF 桌面端执行了逐项源码与原生三维坐标复核，共检出并闭环修复 **3 处隐蔽工程缺陷**，随后完成全量复测与重新封版：

| 序号 | 检出位置 | 缺陷表现与实测偏差 | 修复措施 | 复核验证结果 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `envelope_solver_v2.py`、`CrossSectionEnvelopeService.cs` | 弦杆高度由 `70 mm` 升至 `80 mm`（V3 实测模型 `(4,6)+S4`）时，门架底面相对标高公式符号取反（算出 `-688.75 mm`），偏离 SolidWorks 原生三维实测值 `-673.00 mm`（误差 `-15.75 mm`） | 按母型门架连接关系修正为 `portal_base_y = -683.0 + 1.0 × (chord_h - 70)`，吊孔中心对应 `1353.00 mm` | 与 V3 实测吻合 `< 0.05 mm`，已写入回归单测 |
| 2 | `envelope_solver_v2.py`、`CrossSectionEnvelopeService.cs` | 桥-车最小净距判定函数 `_signed_clearance_car_to_bridge` 内部硬编码平段顶标高 `1151.8 mm`，未随弦杆高度动态同步 | 新增 `_signed_clearance_car_to_bridge_v2` 并在 C# 端同步改为动态读取 `car_inner[0].Y` | Python / C# 两端所有变截面工况一致 |
| 3 | `MainViewModel.CrossSection.cs` | 切换或刷新 `OEM-Panlong`（翼缘根厚 `1500 mm`、端厚 `1400 mm`）及流线型箱梁预设时，自定义翼缘厚度与风嘴高度被默认回退覆盖 | 引入可空持久化字段 `_csWingRootThickMm`、`_csWingTipThickMm`、`_csNoseTipHeightMm` 保留预设几何 | WPF 端实时 2D 画布渲染与校验全通过 |

**封版复测结论**：`envelope_solver.py`（v1 冻结版）未修改；`test_shared_design.py` **22/22 PASS**；`seal_system_v2.py` **PASS**；`dotnet build` + `RagEntryChecks.exe` **0 Warning / 0 Error，Stage 1E–25 全通过**。

---

## 二、第 2 步独立未见单变量对照结果汇总

### 2.1 Suite A：24 条独立未见自然语言需求解析（`IND-P01 ~ IND-P24`）

| 解析方法 | 求解器签名匹配 (核心闭环) | Wilson 95% CI | 可执行参数精确匹配 (去辅助标签) | Wilson 95% CI | 全字段严格匹配 (含 `hard_locks`) | 缺失输入安全召回 (A3) | 编造必填数 | 单条平均耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `rule_desktop_v2`（生产版规则） | **20/24 (83.3%)** | [64.1%, 93.3%] | **17/24 (70.8%)** | [50.8%, 85.1%] | 17/24 (70.8%) | 6/6 | 0 | 0.00 s |
| `gpt-6.1-sol` | **24/24 (100.0%)** | [86.2%, 100.0%] | **23/24 (95.8%)** | [79.8%, 99.3%] | 16/24 (66.7%) | 6/6 | 0 | 31.55 s |
| `gpt-6-astra` | **24/24 (100.0%)** | [86.2%, 100.0%] | **23/24 (95.8%)** | [79.8%, 99.3%] | 15/24 (62.5%) | 6/6 | 0 | 30.24 s |
| `gpt-5.6-terra` | **24/24 (100.0%)** | [86.2%, 100.0%] | **23/24 (95.8%)** | [79.8%, 99.3%] | 14/24 (58.3%) | 6/6 | 0 | 26.51 s |

- `IND-P09` 溯源：三个 GPT 模型均准确解析 `rated_load_value=18.0 kN`、`soft_mass_cap_kg=6200.0`，唯共用后处理 `normalize_requirement_load()` 误匹配“总重严格封顶 6.2 吨”并覆盖 `rated_load_kn=60.80123`（已如实记作 `23/24`，不改动冻结数据）。
- `hard_locks` 差异：规则基线默认填入 `"inspection_coverage"`，模型仅在原文显式强调锁定时填入，说明辅助元数据应采用确定性派生。

### 2.2 Suite B：10 个独立未见跨双层复合冲突修正（`IND-R01 ~ IND-R10` × 实时 ANSYS 18.0）

| 决策方法 | 任务成功率 | Wilson 95% CI | 首层归因 | 硬约束违规 | 协议违规 | 总 APDL 候选评价数 | 新增实时 ANSYS / 缓存 | 可行任务平均评价数 | 可行任务平均最优质量 | 单任务平均 LLM 耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `rule_heuristic`（同信息局部规则） | **7/10 (70.0%)** | [39.7%, 89.2%] | 10/10 | 0 | 0 | 14 组 | 16 新增 / 12 缓存 | 2.67 | 6161.0 kg *(仅3题)* | 0.00 s |
| `rule_solver_guided`（全局求解上限） | **10/10 (100.0%)** | [72.2%, 100.0%] | 10/10 | 0 | 0 | 19 组 | 26 新增 / 12 缓存 | **2.17** | **5906.0 kg** | 0.00 s |
| `gpt-6.1-sol`（同信息，零答案泄露） | **10/10 (100.0%)** | [72.2%, 100.0%] | 10/10 | 0 | 0 | **18 组** | 28 新增 / 8 缓存 | 2.33 | **5906.0 kg** | 79.75 s |
| `gpt-6-astra`（同信息，零答案泄露） | **10/10 (100.0%)** | [72.2%, 100.0%] | 10/10 | 0 | 0 | **18 组** | 26 新增 / 10 缓存 | **2.17** | **5906.0 kg** | **53.25 s** |
| `gpt-5.6-terra`（同信息，零答案泄露） | **10/10 (100.0%)** | [72.2%, 100.0%] | 10/10 | 0 | 0 | **18 组** | 28 新增 / 8 缓存 | 2.33 | **5906.0 kg** | 87.14 s |

- 全部 5 组累计调用本地 ANSYS Mechanical APDL 18.0 **124 次新增求解 + 50 次已校验缓存读取**，全程 `0 Error / 0 Warning`。
- `rule_heuristic` 在 `IND-R02 / R04 / R10` 三道跨层/反直觉布置冲突题上耗尽 12 步几何预算失败；三个 GPT 模型在零答案泄露条件下全部达成 `10/10`、平均质量 `5906.0 kg`，且在 `IND-R05` 提前剪枝，总评价数 `18` 低于全局上限 `19`。

### 2.3 配对精确 McNemar 统计检验

| 对比项（各 GPT 模型 vs 对照基线） | `N` | 模型 / 基线 | `a_only / b_only` | 双侧精确 `p` | 结论 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| Suite A 求解器签名 vs `rule_desktop_v2` | 24 | 24 vs 20 | 4 / 0 | `0.1250` | 方向性占优 |
| Suite A 可执行结构化参数 vs `rule_desktop_v2` | 24 | 23 vs 17 | 6 / 0 | **`0.03125`** | **统计显著 (`p < 0.05`)** |
| Suite A 含 `hard_locks` 全字段 vs `rule_desktop_v2` | 24 | 14–16 vs 17 | 2–3 / 4–6 | `0.5078–1.000` | 无优势 |
| Suite B 复合修正 vs `rule_heuristic` | 10 | 10 vs 7 | 3 / 0 | `0.2500` | 方向性占优 |
| Suite B 复合修正 vs `rule_solver_guided` | 10 | 10 vs 10 | 0 / 0 | `1.0000` | 追平全局上限且少 1 组评价 |
| **合并独立全集 (`N=34`) vs 同信息规则** | **34** | **34 vs 27** | **7 / 0** | **`0.015625`** | **统计显著 (`p < 0.05`)** |

---

## 三、后续免返工追加 DeepSeek-V3 / Qwen-Plus 命令

配置 `.env.local`（已加入 `.gitignore`）后执行：

```powershell
python "E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch5_CrossSectionDesign\run_step2_independent_benchmark.py" --suite both --models deepseek-chat qwen-plus
python "E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch5_CrossSectionDesign\plot_step2_independent_benchmark.py"
```
