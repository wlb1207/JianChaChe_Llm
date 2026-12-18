# 项目交接备忘（HANDOFF）
> [波次 1 · 物理口径与模型版本](docs/physics_convention_lock.md) · [JSON 清单](docs/physics_convention_lock.json)

## 仿真存储交接（2026-12-17）

桥梁检查车的新会话先看 [AGENTS.md 第 7 节](AGENTS.md) 和 [归档入口及验证方法](LlmWpfPrototype/Research/Storage/README.md)。在本机 E 盘新目录求解，指定 WLB（F 盘）只存符合条件的大型结果。断盘时保留 E 盘原件，已登记文件可在“归档记录”中补存。新脚本也须接入同一程序。

本机首次归档完成时有 2,219 份历史文件、18 份当日新结果。记录在 `E:\ANSYS_APDL_Workspace\archive_state\reports\20261217`。实时状态以本机回执和界面为准。接手其他分支或副本先检查归档模块是否存在，不要假定本机未提交的文件已随 Git 同步。

---

> 更新时间：2026-12-08 20:25 | 分支：`feature-intelligent-design-v3` | 工作区根目录：`E:\反力架\反力架\三六重工v2`

## 1. 当前核心目标与整体进度

持续演进「三六重工 · 不可伸缩单层桥梁检查车（JC-GD-NG）智能设计平台」（`LlmWpfPrototype`，.NET 8 WPF + SolidWorks 2018 + ANSYS APDL 18.0 + AutoCAD 2024 2D DWG + SQLite 经验库 + 原生 C# PI-GP + 云端大模型 `gpt-6.1-sol`），同步支撑硕士论文实验与验证。

**「主代码修改V2」（2026-12-02 ~ 2026-12-08）已完成里程碑**（含 2 次提交 `ddb36ef`、`e4a5544` 及当前工作区 43 个修改文件 + 7 项新增）：
1. **梁壳耦合 APDL 模板与 3 分区走道板体系**（`ddb36ef` + 12/06 同步，Stage 19）：
   - `Templates\jc_gd_ng_5domain_verified.inp`（5,541 行、0 非 ASCII、SHA-256 `2A8DB065...1D8AD7`）升级为梁单元 + 29 块显式 `SHELL181` 走道板（含 3.5 kN 局部踩踏 LC7 五区校核，并统一青色网格与交互工具栏 `MESH_3D` / `LC7_DECK`）。
   - 新增 `WalkwayPlateMechanicsService.cs` 与 `WholeVehicleSafetyAuditService.cs`，打通中跨/斜坡/非踩踏踢脚板 3 分区厚度联动（SolidWorks 改模、APDL、2D DWG BOM、造价估算及 Release Gate 3 LC7 / 抗倾覆硬拦截）。
2. **嵌入式 SQLite 10 表经验库与 GB 50429 规范包**（`e4a5544`，Stage 20）：
   - 新增 `EngineeringDatabaseService.cs` / `EngineeringDatabaseBackfillService.cs` / `LhsDoeBatchSamplerService.cs` / `MainViewModel.DatabaseCenter.cs`，落地参数指纹缓存、历史实算回填、LHS 分层采样、CBR 检索与数据中心 UI；新增 `KnowledgeBase\GB_50429_2007\`（规范库扩至 7 包）并统一克制工程蓝灰 UI。
3. **原生 C# PI-GP 物理引导高斯过程代理模型与纯 4D 黄金池隔离**（未提交，Stages 21–23）：
   - 新增 `PhysicsInformedGaussianProcessService.cs` 与 `Config\pigr_surrogate_hyperparams.json`（v2.0，`N=65` 标定，LOO MAPE 0.10%~1.07%，95% UQ 门控），接入工作台实时预测与 ReAct 预筛；完成材料别名归一化、APDL 板厚先验、LHS 真铝采样及 Pure-4D 训练池隔离。
4. **独立审计闭环、运行时能力自省、叠加侧边追问与学术计算书升级**（未提交，Stages 23–24）：
   - 新增 `SystemCapabilityIntrospectionService.cs`（反射自省替代写死能力清单）；`MainViewModel.QuoteAndSideChat.cs` 支持多轮叠加侧边追问；`KeywordRagService.cs` 升级 BM25 + GB 50429 路由。
   - 升级 `DesignReportWordExporter.cs`（新增 `.Diagrams.cs` / `.OmmlAndBookmarks.cs`、`Assets\CalculationBook\` 12 张图与新版送审模板），支持原生 OMML 公式、书签联动与黑白学术表格；Stage 24 补齐全工况 Release Gate、5 区 LC7/`shell_elems` 完整性守卫、模态低频/共振分离拦截及禁止跨方案混拼。
5. **论文实验沉淀与旧日志清理**（未提交）：
   - `ThesisExperiments\` 沉淀 Ch0/Ch3/Ch4 仿真与画图脚本及数据；已删除过时的 `LlmWpfPrototype\logs\app.log`（旧 `2026-06-12` `gpt-5.4` 日志），消除模型名误判。

---

## 2. 编译与测试状态（2026-12-08 20:20 实测）

- **`dotnet build`（`LlmWpfPrototype.csproj --nologo`）**：**PASS（0 警告，0 错误，11.15 s）**
  - 产物：`E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows\LlmWpfPrototype.dll`
  - 模板校验：磁盘 `jc_gd_ng_5domain_verified.inp` SHA-256 与 `FiveDomainApdlVerificationService.ReviewedTemplateSha256`、`jc_gd_ng_lightweight_study.json` 一致。
- **`Tests\RagEntryChecks` 全量回归**：**FAIL（中断于 Stage 9，Stages 1–8 PASS，Stages 9–24 被阻塞未执行）**
  - 失败点：`Tests\RagEntryChecks\Program.cs:4787`
  - 报错：`Expected 131 canonical SLDPRT files in initial model, got 164`
  - 历史参考：在锁文件出现前（2026-12-06 13:41），**Stages 1–24（71 项 PASS 检查）曾全量通过**。

---

## 3. 未解决的 Bug 与隐患

1. **【P0 · 阻塞回归】Stage 9 零件审计未过滤 SolidWorks `~$` 锁文件**
   - **现象与根因**：`不伸缩单层检查车\Solidworks模型\初始模型\桁架2\` 当前存在 **33 个隐藏 SolidWorks 临时锁文件（`~$*.SLDPRT`）**（真实非隐藏 `.SLDPRT` 仍为 131 个）；`Tests\RagEntryChecks\Program.cs:4784` 仅排除 `\初始模型\初始模型\`，未过滤 `~$` 前缀，导致计数 164 ≠ 131 并阻断 Stages 9–24。
   - **关联代码隐患**：生产侧 `ModelWorkspaceManager.cs:445`、`DesignProjectStoreService.cs:1049`（工作副本拷贝）及 `SolidWorksService.ConnectionDiagnostics.cs:726` 也未过滤 `~$*.SLD*`，若目录残留锁文件会被一并复制到新项目工作副本。
2. **【P1 · 仓库未归档】当前工作区大量未提交改动与实验目录混杂**
   - 工作区存在 43 个已修改跟踪文件及 7 项未跟踪文件/目录（含 `ThesisExperiments\` 下 317 个论文实验文件与备份 `.db.bak`），尚未分类归档或设置 `.gitignore`。

---

## 4. 关键新增/高频改动文件索引

- **仿真与模板**：`LlmWpfPrototype\Templates\jc_gd_ng_5domain_verified.inp`、`Services\Simulation\FiveDomainApdlVerificationService.cs`、`FatigueAndModalEvaluationService.cs`
- **PI-GP / 走道板 / 整车安全**：`Services\Design\PhysicsInformedGaussianProcessService.cs`（新）、`Config\pigr_surrogate_hyperparams.json`（新）、`WalkwayPlateMechanicsService.cs`、`WholeVehicleSafetyAuditService.cs`、`FiveDomainSurrogateModelService.cs`、`LlmDesignAgentService.cs`
- **数据库与知识库**：`Services\Database\EngineeringDatabaseService.cs` / `EngineeringDatabaseBackfillService.cs` / `LhsDoeBatchSamplerService.cs`、`ViewModels\MainViewModel.DatabaseCenter.cs`、`KnowledgeBase\GB_50429_2007\`
- **交互自省与计算书**：`Services\Chat\SystemCapabilityIntrospectionService.cs`（新）、`ViewModels\MainViewModel.QuoteAndSideChat.cs`、`Services\Project\DesignReleaseGateService.cs`、`DesignReportWordExporter.cs` + `.Diagrams.cs`（新）+ `.OmmlAndBookmarks.cs`（新）、`Assets\CalculationBook\`（新）
- **回归测试**：`Tests\RagEntryChecks\Program.cs`（已扩展至 Stages 1–24，含 `--live-shell-e2e`、`--live-apdl`）

---

## 5. 必须遵守的约束与标准命令

1. **原始母型严格只读**：严禁修改或写入 `E:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型\` 下任何文件（包括禁止脚本擅自删除其中 `~$` 锁文件，须由用户在确认关闭 SolidWorks 后处理或仅在代码中过滤）。
2. **进程与 Git 边界**：严禁强杀用户运行中的 `LlmWpfPrototype` / SolidWorks / ANSYS 进程；未经用户明确指令，严禁执行 `git add` / `commit` / `push`。
3. **标准构建与回归命令**（PowerShell 5.1 不支持 `&&`，改用 `; if ($LASTEXITCODE -eq 0) { ... }`）：
   - 构建：`dotnet build "E:\反力架\反力架\三六重工v2\LlmWpfPrototype\LlmWpfPrototype.csproj" --nologo`
   - 回归：`dotnet run --project "E:\反力架\反力架\三六重工v2\Tests\RagEntryChecks\RagEntryChecks.csproj" -p:AppOutput="E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows"`
4. **物理/UI 契约与密钥安全**：保持 `WelcomeDashboard.ScenarioCards.Count == 4` 与 `ChatMessage.RoleDisplay` 原有取值；APDL 矩形强轴须为 `SECDATA,H,B` 且改动需同步哈希与 Stage 14/16/19/24；WPF 界面改动须离屏渲染 PNG 视觉巡检；严禁打印明文 API Key。

---

## 6. 下一步待办

1. **【P0】修复 `~$` 锁文件过滤并恢复全量 24 阶段绿灯**：
   - 在 `Tests\RagEntryChecks\Program.cs:4784` 过滤 `~$` 前缀（并同步在 `CadReferenceBoundary.IsWorkspaceMetadataFileName` 或 `ModelWorkspaceManager.cs` / `DesignProjectStoreService.cs` 跳过 `~$` 锁文件），随后重跑 `dotnet build` 与 `Tests\RagEntryChecks` 验证 **Stages 1–24 全通过**。
2. **【P1】清理工作区并由用户完成阶段性 Git 提交**：
   - 回归全绿后，确认 `ThesisExperiments\`（及其中 `.db.bak` 备份）是否忽略或拆分归档，由用户自行提交本轮 V2（PI-GP + 梁壳耦合 + Stage 21–24 + 计算书升级）。
3. **【P2】推进论文后半段与真机复验**：
   - 论文第 1–3 章终稿已落盘至 `E:\毕业论文\02已写论文\`；后续推进第 4–5 章（PI-GP 代理优化、LLM 智能体闭环与系统集成验证），并按需运行 `--live-shell-e2e` 与桌面端真机体验验收。
