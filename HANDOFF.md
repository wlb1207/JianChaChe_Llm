# 项目交接备忘（HANDOFF）

> 更新时间：2026-12-02 18:06 | 工作区根目录：`E:\反力架\反力架\三六重工v2`

## 1. 当前核心目标与整体进度

正在持续演进「三六重工 · 不可伸缩单层桥梁检查车（JC-GD-NG）智能设计平台」（`LlmWpfPrototype`，.NET 8 WPF + SolidWorks 2018 + ANSYS APDL 18.0 + AutoCAD 2024 2D DWG + 云端大模型 `gpt-6.1-sol`）。

**当前节点**：前期三大里程碑与本轮 **P0 真机交互验收 + P1 ReAct 与异材上下文全套调优** 已**全部实现、0 警告 0 错误编译通过、全量 58/58 自动化回归（Stages 1–18）PASS、真机云端 `gpt-6.1-sol` + 本机 ANSYS 18.0 多轮闭环实测验收完成**：
1. **V5 规格配置台与底层引擎 5 项扩充升级**（G1/G2 正方管⇄矩形管宽/高分控、G6 水平/斜坡走道板分调、G7 30~40 mm 护栏外廓+端距补偿、3 根直方管工作副本自愈、工况边界区与联动零件角标）——已完成并经真机 SolidWorks 2018 / ANSYS 18.0 实算验收。
2. **归档/删除最后活动项目后的空工作台修复**（解决主页面残留幽灵卡片与抽屉未关闭问题）——已完成并经 Stage 16.6a–16.6f 验证。
3. **LLM 优先路由、首页 ReAct 自主寻优入口与消息来源透明标识**（解除静态材料目录对首页卡片 1 的劫持、放宽 ReAct 与定制 4D 大模型拟参触发、新增首页顶部 ReAct 横幅及三色来源胶囊）——已完成并经真机实测与高清视觉巡检验收。
4. **P0 真机三路径验收与 P1 ReAct / 异材上下文 / 超时容错全套调优**（修复 ReAct 静默抹除材质与 V5 参数及 `"3003"` 铝板识别缺陷、放开 V5 矩形强轴与 30~40 mm 护栏护栏、新增 1024px/Q82 云图压缩 + 多模态超时纯数值降级与 5xx 退避重试、修正诚实非收敛与 Pareto 支配保护、动态注入主对话选材与 V5 工况上下文、明确 APDL 质量恒等式与动态风级文案、修复超时兜底提示与纯咨询状态栏）——已完成并经 **Stage 18** 与真机 6061-T6 铝车 + 7 级风 195 Pa 双轮 ANSYS 18.0 实算验证。

---

## 2. 关键文件清单

### A. LLM 优先路由、ReAct 闭环调优与异材上下文同步（最新变更）
- `LlmWpfPrototype\Services\Design\LlmDesignAgentService.cs`：
  - `ParseTargetFromJson` 完整保留并透传 `TrussMaterialCode`/`PortalMaterialCode`/`GuardrailMaterialCode`/`PlateMaterialCode`/`GuardrailB`/`WindPressurePa`，支持直接识别具体合金牌号（如 `"3003"`/`"5052-H32"`）；
  - `ValidateParametersAgainstGuardrails` 同步放开 V5 矩形强轴截面（`B,H∈[60,100]`）、护栏外廓 `[30,40]`、风压 `[80,350]` 与铝材最小壁厚；
  - `LoadContourImagesForLlm` 在内存中将 >1024px 的 3D 云图自适应压缩为 1024px JPEG（Q82），大幅降低多模态上传体积；
  - `ReflectOnSimulationAsync` 在多模态超时时自动降级为纯数值快速反思（且遇瞬时 HTTP 502/503/504 自动 2 s 退避重试）；
  - `RunAutonomousOptimizationLoopAsync` 修复反思超时误标收敛问题、引入 Pareto 严格支配保护（劣解不覆盖更优合规解）、精确化 APDL 质量恒等式（明确护栏已含在 `MassSteelKg` 分项中）、动态展示 6/7/8 级风文案与附图清单。
- `LlmWpfPrototype\ViewModels\MainViewModel.Projects.cs`、`LlmWpfPrototype\Services\Design\BridgeCarDesignKnowledgeService.cs`：主对话 `RuntimeContextSummary` 动态注入当前四部位选材、许用应力、JT/T 1430 挠度红线（`L'/250` vs `L'/400`）与 V5 工况边界，并附加异材一致性硬约束（零对话历史切铝车也能准确推演）。
- `LlmWpfPrototype\ViewModels\MainViewModel.cs`、`LlmWpfPrototype\ViewModels\MainViewModel.Simulation.cs`：纯咨询超时输出清晰 `⚙️ 云端超时兜底` 文案与「🔄 立即重试刚才的提问」快捷按钮；纯咨询正常完成后刷新洁净状态栏（`"已完成大模型工程分析。"`）；单次反思接入降级进度回调。
- `LlmWpfPrototype\Services\Design\VehicleMaterialCatalogService.cs`、`LlmWpfPrototype\Services\Simulation\FiveDomainApdlVerificationService.cs`、`LlmWpfPrototype\Models\ChatMessage.cs`、`LlmWpfPrototype\MainWindow.xaml`、`LlmWpfPrototype\ViewModels\MainViewModel.WelcomeDashboard.cs`：LLM 优先路由、首页 ReAct 横幅、三色来源胶囊与持久化。

### B. V5 参数微调台、工作副本自愈与 2D/CAE 联动
- `LlmWpfPrototype\ViewModels\MainViewModel.ParameterWorkbench.cs`（新建）：右侧 8 域规格与截面力学配置台（含矩形强轴 `B×H`、G6 分调、G7 30~40 mm、工况边界区 ⑤、各部位联动零件数角标）。
- `LlmWpfPrototype\Services\SolidWorksService.WorkingCopyHealer.cs`（新建）、`LlmWpfPrototype\Services\ISolidWorksService.cs`、`LlmWpfPrototype\Services\Design\FiveDomainSolidWorksPlanService.cs`、`LlmWpfPrototype\Config\editable-truss-members.json`：3 根扫描直方管（`3-方管70×70×5-1603`、`5-方管50×50×5-1603`、`7-方管50×50×5×1748`）工作副本自愈升级为受控薄壁件（受控构件扩至 74 件 / 451 实例 / 91.8% 整车质量）；补齐 `1-1159` 矩形管内腔 `D2/D4` 配对及 G7 护栏端距防穿模补偿。
- `LlmWpfPrototype\Templates\jc_gd_ng_5domain_verified.inp`、`LlmWpfPrototype\Services\Simulation\FatigueAndModalEvaluationService.cs`、`LlmWpfPrototype\Services\Simulation\CadCaeApdlSyncService.cs`：打通 ANSYS `SECDATA,H,B` 强轴截面、7~8 级工作风压与 E1~E8 8 角点有符号循环疲劳校核。
- `LlmWpfPrototype\Services\CAD\AutoCad2DDrawingExportService.cs`、`AutoCad2DModels.cs`、`Config\dwg-2d-sheet-mapping.json`、`ViewModels\MainViewModel.ReleaseDelivery.cs`（新建）：AutoCAD 2024 14 张 2D DWG/PDF 生产图与 BOM 质量联动导出、定型发布集成。
- `LlmWpfPrototype\Services\Project\DesignProjectStoreService.cs`、`LlmWpfPrototype\ViewModels\MainViewModel.Projects.cs`：修复归档/删除最后活动项目时自动清空活动态、收起全部右侧抽屉且冷启动不复活隐藏归档项目。

### C. 自动化回归测试与视觉验收入口
- `Tests\RagEntryChecks\Program.cs`：覆盖 Stages 1–18 共 58 项回归（含 Stage 16 V5 升级与空工作台、Stage 17 LLM 优先路由与来源标识、Stage 18 P1 ReAct 材质/V5 保留、云图超时降级与 5xx 退避重试、Pareto 支配保护、动态主对话选材注入及超时/状态栏优化），并内置 `--render-param-workbench-preview <png>`、`--render-llm-routing-proof <png>`、`--live-card1-llm`、`--live-apdl`。

---

## 3. 当前卡点与已验证结论

- **当前无阻塞性报错**：最新构建 `LlmWpfPrototype.csproj` 0 警告 0 错误，全量 `RagEntryChecks` **58/58 PASS**。
- **已验证结论**：
  - **真机云端大模型（钢车 & 零对话历史铝车）**：`--live-card1-llm` 对钢车卡片 1 耗时 117.9 s 返回 3,208 字；无历史直接切换 `6061-T6/Q355B/3003` + `GuardrailB=35` + `195 Pa` 后点击卡片 1，TTFT **13.0 s**、307 次流式分片、总耗时 **60.6 s** 返回 2,593 字，精准识别 `6061-T6`/`3003`/`29.40 mm`/`195 Pa` 且状态栏洁净显示 `已完成大模型工程分析。`。
  - **真机 ReAct + 本机 ANSYS 18.0 闭环（全钢与铝钢混材双实测）**：
    - 全钢 ReAct（2 轮 ANSYS 实算 26.1 s / 28.0 s）净减重 **563.1 kg（5,024.5 kg，-10.1%）**，全部合规；
    - 6061-T6 铝桁架 + 3003 铝板 + 7 级风 195 Pa ReAct（2 轮 ANSYS 实算 27.2 s / 32.6 s，挂载 6 张 3D 云图），大模型自主设计 `100×100×6` / `90×100×6` V5 矩形强轴铝弦杆（悬挂重 **2,439.8 kg**，LC2 **50.7 MPa / 22.30 mm < 29.4 mm**），1024px 压缩云图首轮多模态反思仅 **45.5 s** 即精准读出全部 4 位小数图例，末轮超时自动降级至纯数值反思（92.7 s）成功完成诊断。
  - **真机硬件闭环**：V5 升级已在实机 SolidWorks 2018（50 件 / 82 尺寸写入 + 13 项回读零穿模）与 ANSYS 18.0 4D 实算（195 Pa 7 级风 / E6 疲劳）通过验证。
  - **已排除/已修复的无效方向与踩坑**：
    1. 同进程内先执行 WPF 离屏渲染（`--render-llm-routing-proof` 在独立 STA 线程创建 `Application.Current` 后退出）再执行 `--live-card1-llm`，会导致流式 `Dispatcher.Invoke` 挂死——两类参数须分进程运行。
    2. `ScenarioCards` 若直接增至 5 张会破坏现有 UI 布局与 `ScenarioCards.Count == 4` 断言——因此 ReAct 入口以独立顶部横幅挂载在「第二步」卡片上方。
    3. `1-方管70×70×5-1159` 修改矩形管时仅改外廓不改内腔 `D2/D4` 会导致 SW 重建报错——已通过 `D2@草图2 = B-2t`、`D4@草图2 = H-2t` 彻底解决。
    4. `MainWindow.xaml` 紫色 ReAct 横幅标题使用 `Horizontal StackPanel` 在 1180px 宽下会裁切末尾文字——已改为 `WrapPanel` 并二次视觉验收确认零截断。
- **P2 基线核查结论**：
  - `LlmWpfPrototype/KnowledgeBase/GB_T_3811_2008/verified/gb_t_3811_key_rules.json` 已证实为 0 字节空冗余文件，真正被 `knowledge_base_manifest.json` 与 `KnowledgeBaseLoader.cs` 引用的 `GB_T_3811_2008/gb_t_3811_key_rules.json`（28,127 字节）完整无损；
  - 原始母型目录 `初始模型` 零改动，全量 45 个改动/新增文件通过明文 API Key 扫描（仅保留 Stage 5 DPAPI 单元测试内置合成假串），已按用户明确指令完成本地阶段性基线提交（未 push）。

---

## 4. 必须遵守的约束与避坑点

1. **严格只读原始母型模型**：严禁修改、覆盖或写入 `E:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型` 下的任何文件；所有 SolidWorks 改模与自愈只能在项目隔离工作副本中进行。
2. **严禁强杀用户进程**：构建或测试前可检查 `Get-Process LlmWpfPrototype`，绝不擅自结束用户正在运行的 `LlmWpfPrototype`、可见 SolidWorks 或 ANSYS 窗口。
3. **严禁擅自执行 Git 写操作**：除非用户明确指令，禁止执行 `git add`、`git commit`、`git push`。
4. **构建与回归标准命令**（注意 Windows PowerShell 5.1 不支持 `&&`，需使用 `; if ($LASTEXITCODE -eq 0) { ... }`）：
   - 构建：`dotnet build "E:\反力架\反力架\三六重工v2\LlmWpfPrototype\LlmWpfPrototype.csproj" --nologo`
   - 回归：`dotnet run --project "E:\反力架\反力架\三六重工v2\Tests\RagEntryChecks\RagEntryChecks.csproj" -p:AppOutput="E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows"`
5. **契约与红线保护**：
   - 保持 `WelcomeDashboard.ScenarioCards.Count == 4` 与 `ChatMessage.RoleDisplay` 原有取值（`"AI"` / `"智能设计助手"` / `"系统"`），来源标识仅通过 `SourceBadgeText` / `SourceKind` 扩展。
   - APDL 模板 `jc_gd_ng_5domain_verified.inp` 受哈希与 Token 校验约束，改动须同步核对 `FiveDomainApdlVerificationService` 与 Stage 14/16 断言；矩形强轴为 `SECDATA,H,B`（非 `B,H`）。
   - 修改 WPF 界面后必须离屏渲染高清 PNG 并用 `read_file` 人工视觉巡检，确认零重叠、零截断后再交付。
6. **严禁泄露任何明文密钥**：云端 API Key 经 DPAPI / 环境变量读取，日志、测试输出与文档中禁止打印密钥明文。

---

## 5. 下一步行动清单

1. **【可选 · 桌面体感体验】启动最新构建 `LlmWpfPrototype` 实机交互**：当前最新版本已编译落盘至 `E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows\LlmWpfPrototype.exe` 且本地 Git 基线已归档洁净，用户可随时在桌面端切换铝车/钢车、体验首页紫色 ReAct 横幅与卡片 1 的流式响应与 3D 云图回传。
2. **【按需 · 后续演进】**：如需将本次本地基线推送至远端仓库，或继续扩展新的 CAD/CAE/2D 出图/智能体能力，请在新需求中显式下达指令。
