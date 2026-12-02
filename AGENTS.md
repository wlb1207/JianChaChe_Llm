# 三六重工桥梁检查车智能设计平台 — 项目级工程规范（AGENTS.md）

本规则文件适用于 `E:\反力架\反力架\三六重工v2` 工作区内的所有开发、调试、测试与交付任务，任何新会话均须严格遵守：

1. **原始母型模型严格只读红线**
   - 严禁修改、覆盖、移动或写入 `E:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型` 下的任何文件。
   - 所有 SolidWorks 参数改模、工作副本自愈（含 3 根直方管升级）与材质回写，只能在项目隔离的工作副本目录中执行。

2. **进程保护与版本控制边界**
   - 严禁强杀或关闭用户正在运行的 `LlmWpfPrototype`、可见 SolidWorks 或 ANSYS 进程；构建前可先用 `Get-Process LlmWpfPrototype` 检查占用状态。
   - 未经用户明确指令，严禁执行 `git add`、`git commit`、`git push` 或任何改写 Git 历史的操作。

3. **LLM 优先路由与消息来源透明规范**
   - 严禁使用本机静态材料目录、固定模板或隐式预设劫持用户的自然语言工程优化分析、提载/抗风/减重咨询或定制工况目标求解。
   - 保持 `ChatMessage.RoleDisplay` 原有兼容取值（`"AI"` / `"智能设计助手"` / `"系统"`），所有回复通过 `SourceBadgeText` 与 `SourceKind`（`Llm` / `LlmAgent` / `LocalEngine`）清晰标明来源并支持会话持久化。

4. **标准构建与全量回归验收**
   - 本机默认 shell 为 Windows PowerShell 5.1，不支持 `&&` 连接符，链式命令请使用 `; if ($LASTEXITCODE -eq 0) { ... }`。
   - 任何代码改动交付前须确保主程序 0 警告 0 错误编译，并跑通 `Tests\RagEntryChecks` 全量回归测试：
     - 构建：`dotnet build "E:\反力架\反力架\三六重工v2\LlmWpfPrototype\LlmWpfPrototype.csproj" --nologo`
     - 回归：`dotnet run --project "E:\反力架\反力架\三六重工v2\Tests\RagEntryChecks\RagEntryChecks.csproj" -p:AppOutput="E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows"`
   - 离屏渲染参数（`--render-*`）会在独立 STA 线程初始化并退出 WPF `Application.Current`，与云端流式实测（`--live-*`）必须分进程运行，避免 `Dispatcher.Invoke` 阻塞。

5. **WPF 界面改动必做高清视觉巡检**
   - 任何涉及 `MainWindow.xaml`、抽屉、卡片或消息气泡样式的修改，交付前必须离屏渲染高清 PNG 并通过读图工具逐项核验，确认零重叠、零文字截断、状态颜色一致后再交付。

6. **CAD/CAE 物理契约与密钥安全红线**
   - **ANSYS APDL**：`jc_gd_ng_5domain_verified.inp` 受哈希与 Token 校验约束，矩形强轴截面严格使用 `SECDATA,H,B`（非 `B,H`），修改须同步通过 Stage 14/16 校验。
   - **SolidWorks 联动**：修改 `1-方管70×70×5-1159` 矩形管外廓时必须同步配对写入内腔尺寸 `D2@草图2 = B-2t`、`D4@草图2 = H-2t`；G1/G2 扩外廓须联动红管防穿模，G7 护栏调外廓须联动端距补偿。
   - **UI 契约**：保持首页 `WelcomeDashboard.ScenarioCards.Count == 4`，新增顶层能力入口以独立横幅或扩展区呈现，避免破坏既有回归契约。
   - **密钥安全**：严禁在代码、日志、测试输出或交接文档中打印任何明文 API Key。
