using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private readonly SimulationOptions _simulationOptions;
    private readonly Action<string> _startAnsysLauncher;
    private FiveDomainDesignOption? _lastRecommendedFiveDomainOption;
    private IReadOnlyList<FiveDomainDesignOption> _lastPresentedFiveDomainOptions = [];
    private IReadOnlyList<ChatSuggestedAction> _pendingTurnSuggestedActions = [];
    private FiveDomainVerificationReport? _lastVerifiedFiveDomainReport;

    /// <summary>
    /// Optional test seam for deterministic in-loop ANSYS 5-domain verification checks without launching MAPDL.
    /// </summary>
    public Func<ApdlBatchRequest, CancellationToken, Task<ApdlBatchRunResult>>? FiveDomainApdlBatchRunnerOverride { get; set; }

    /// <summary>
    /// Optional test seam for CAD/CAE auto-sync output directory isolation.
    /// </summary>
    public string? CadCaeApdlSyncDirectoryOverride { get; set; }

    /// <summary>
    /// Optional test seam for standalone APDL export directory isolation.
    /// </summary>
    public string? ApdlExportDirectoryOverride { get; set; }

    /// <summary>
    /// Optional test seam for ANSYS GUI .db launcher verification without spawning external GUI windows.
    /// </summary>
    public Action<string, string, bool>? AnsysGuiDbLauncherOverride { get; set; }

    private enum SimulationCommand { None, OpenAnsys, ReadBaseline, RunStudy }

    private static SimulationCommand ParseSimulationCommand(string text) =>
        NormalizeIntentText(text.Trim()).TrimEnd('。', '！', '.', '!') switch
        {
            "打开ansysapdl" or "启动ansysapdl" or "请打开ansysapdl" or "帮我打开ansysapdl"
                or "打开ansys" or "打开apdl" or "启动ansys" => SimulationCommand.OpenAnsys,
            "读取轻量化基线" or "查看轻量化基线" or "查询轻量化基线" => SimulationCommand.ReadBaseline,
            "运行轻量化仿真" or "运行轻量化分析" => SimulationCommand.RunStudy,
            _ => SimulationCommand.None
        };

    private static bool IsSimulationChatCommand(string text) => ParseSimulationCommand(text) != SimulationCommand.None;

    private static bool IsSimulationEntryInput(string text) =>
        IsSimulationChatCommand(text) || ApdlLaunchIntentPolicy.IsCandidate(text);

    private bool IsConfiguredAnsysLauncherAvailable()
    {
        return !string.IsNullOrWhiteSpace(ResolveEffectiveAnsysLauncherPath());
    }

    private bool IsConfiguredAnsysSolverAvailable()
    {
        return !string.IsNullOrWhiteSpace(ResolveEffectiveAnsysSolverPath());
    }

    private string ResolveEffectiveAnsysLauncherPath()
    {
        var configured = _simulationOptions.LauncherPath;
        if (!string.IsNullOrWhiteSpace(configured))
        {
            // If explicitly configured (including unit tests injecting fake paths), honor it strictly when valid.
            if (Path.IsPathFullyQualified(configured) &&
                File.Exists(configured) &&
                string.Equals(Path.GetFileName(configured), "launcher.exe", StringComparison.OrdinalIgnoreCase))
            {
                return configured;
            }

            // If explicitly set to an invalid/non-launcher path during tests, do NOT auto-substitute another PC binary
            // unless it looks like an old machine's missing launcher.exe.
            if (!string.Equals(Path.GetFileName(configured), "launcher.exe", StringComparison.OrdinalIgnoreCase))
            {
                return string.Empty;
            }
        }

        var detected = AnsysInstallationDetector.DetectBestInstallation();
        if (detected is not null && !string.IsNullOrWhiteSpace(detected.LauncherPath))
        {
            _simulationOptions.LauncherPath = detected.LauncherPath;
            if (string.IsNullOrWhiteSpace(_simulationOptions.SolverPath) && !string.IsNullOrWhiteSpace(detected.SolverPath))
            {
                _simulationOptions.SolverPath = detected.SolverPath;
            }
            return detected.LauncherPath;
        }

        return string.Empty;
    }

    private string ResolveEffectiveAnsysSolverPath()
    {
        var configured = _simulationOptions.SolverPath;
        if (Path.IsPathFullyQualified(configured) && File.Exists(configured))
        {
            return configured;
        }

        var detected = AnsysInstallationDetector.DetectBestInstallation();
        if (detected is not null && !string.IsNullOrWhiteSpace(detected.SolverPath))
        {
            _simulationOptions.SolverPath = detected.SolverPath;
            return detected.SolverPath;
        }

        return string.Empty;
    }

    private bool IsConfiguredLightweightStudyAvailable()
    {
        if (string.IsNullOrWhiteSpace(_simulationOptions.StudyFile))
        {
            return false;
        }

        try
        {
            var studyFile = Path.GetFullPath(_simulationOptions.StudyFile, AppPaths.BundledConfigDirectory);
            return File.Exists(studyFile);
        }
        catch
        {
            return false;
        }
    }

    private async Task HandleSimulationChatAsync(
        string input,
        bool launcherSelectedByLlm = false,
        SimulationCommand? explicitCommand = null)
    {
        var command = explicitCommand ?? ParseSimulationCommand(input);
        try
        {
            if (command == SimulationCommand.OpenAnsys || launcherSelectedByLlm)
            {
                var started = StartConfiguredAnsysLauncher(out var launcherReply);
                _memoryStore.RecordActionTurn(
                    input,
                    launcherReply,
                    "open_apdl_launcher",
                    started ? "启动本地 ANSYS APDL 启动器" : "未找到配置的 ANSYS 启动器",
                    started,
                    ConversationTurnKind.SimulationAction);
                PersistActiveConversationSnapshot(input);
                return;
            }

            switch (command)
            {
                case SimulationCommand.ReadBaseline:
                    if (_solidWorksService is not SolidWorksService cad ||
                        (!_workspaceManager.HasOpenedWorkingModel && !IsActiveDocumentInCurrentProjectWorkspace()))
                    {
                        const string referenceReply = "轻量化对比参考尺寸为 70×70×5 mm（用户提供）。要读取实际尺寸，请先在程序中打开工作模型，再发送“读取轻量化基线”。";
                        AddAssistantMessage(referenceReply);
                        _memoryStore.RecordActionTurn(
                            input,
                            referenceReply,
                            "read_lightweight_baseline",
                            "当前未打开工作模型，返回轻量化参考尺寸提示",
                            succeeded: false,
                            ConversationTurnKind.SimulationAction);
                        PersistActiveConversationSnapshot(input);
                        return;
                    }

                    var baseline = await cad.ReadConfiguredLightweightBaselineAsync(
                        _workspaceManager.GetWorkingAssemblyPath(), _editableTrussMemberCatalogService.GetEnabledMembers().ToArray(),
                        message => AppendLog(message));
                    var baselineReply = FormatLightweightBaseline(baseline);
                    AddAssistantMessage(baselineReply);
                    _memoryStore.RecordActionTurn(
                        input,
                        baselineReply,
                        "read_lightweight_baseline",
                        baseline.AssemblyVerified ? "已读取工作模型轻量化基线尺寸" : "轻量化基线读取未通过完整校验",
                        baseline.AssemblyVerified,
                        ConversationTurnKind.SimulationAction);
                    PersistActiveConversationSnapshot(input);
                    return;

                case SimulationCommand.RunStudy:
                    if (string.IsNullOrWhiteSpace(_simulationOptions.StudyFile))
                    {
                        const string unconfiguredReply = "当前还没有配置这辆检查车的 APDL 算例。请先配置分析输入、材料、载荷、支承、对比尺寸和校核限值。现有的 APDL 调试模板不包含完整工况。";
                        AddAssistantMessage(unconfiguredReply);
                        _memoryStore.RecordActionTurn(
                            input,
                            unconfiguredReply,
                            "run_lightweight_study",
                            "未配置轻量化 APDL 算例文件，未启动求解",
                            succeeded: false,
                            ConversationTurnKind.SimulationAction);
                        PersistActiveConversationSnapshot(input);
                        return;
                    }

                    var studyFile = Path.GetFullPath(_simulationOptions.StudyFile, AppPaths.BundledConfigDirectory);
                    var studyProtectedPaths = BuildSimulationProtectedPaths();
                    var runRoot = FiveDomainApdlVerificationService.ResolveIsolatedRunRoot(studyProtectedPaths);
                    var studySolver = ResolveEffectiveAnsysSolverPath();
                    AddAssistantMessage("正在按算例中的截面和工况进行比较。每组求解都有独立的输入、日志和结果。");
                    var study = await LightweightStudy.RunAsync(studyFile, studySolver, runRoot, studyProtectedPaths);
                    var studyReply = Regex.Replace(study.ToDisplayText(), @"[A-Za-z]:\\[^\s；;。，,]+", "[本地隔离算例目录]", RegexOptions.CultureInvariant);
                    AddAssistantMessage(studyReply);
                    var studySucceeded = string.IsNullOrWhiteSpace(study.Error) && study.Cases.Count > 0;
                    _memoryStore.RecordActionTurn(
                        input,
                        studyReply,
                        "run_lightweight_study",
                        studySucceeded ? $"完成轻量化仿真比较（{study.Cases.Count} 组算例）" : "轻量化仿真未完全成功",
                        studySucceeded,
                        ConversationTurnKind.SimulationAction);
                    PersistActiveConversationSnapshot(input);
                    return;
            }
        }
        catch (Exception exception) when (exception is IOException or Win32Exception or InvalidOperationException
            or UnauthorizedAccessException or ArgumentException)
        {
            AppendLog($"[APDL] {command} Failed: {exception.Message}");
            var failureReply = $"操作未完成。{exception.Message}";
            AddAssistantMessage(failureReply);
            _memoryStore.RecordActionTurn(
                input,
                failureReply,
                command.ToString(),
                $"仿真操作失败：{exception.Message}",
                succeeded: false,
                ConversationTurnKind.SimulationAction);
            PersistActiveConversationSnapshot(input);
        }
    }

    private bool StartConfiguredAnsysLauncher(out string assistantReply)
    {
        var path = ResolveEffectiveAnsysLauncherPath();
        if (string.IsNullOrWhiteSpace(path) && System.Windows.Application.Current?.MainWindow is { } owner)
        {
            var picker = new Microsoft.Win32.OpenFileDialog
            {
                Title = "未自动检测到本机 ANSYS APDL，请定位 launcher.exe（仅需选择一次）",
                Filter = "ANSYS APDL 启动器 (launcher.exe)|launcher.exe|可执行文件 (*.exe)|*.exe"
            };
            if (picker.ShowDialog(owner) == true &&
                File.Exists(picker.FileName) &&
                string.Equals(Path.GetFileName(picker.FileName), "launcher.exe", StringComparison.OrdinalIgnoreCase))
            {
                path = picker.FileName;
                _simulationOptions.LauncherPath = path;
                AnsysInstallationDetector.SaveUserPickedLauncherPath(path);
                AppendLog($"[APDL] 用户已手动定位本机 ANSYS 启动器并缓存：{path}");
            }
        }

        if (string.IsNullOrWhiteSpace(path))
        {
            AppendLog("[APDL] LauncherValidationFailed=True");
            assistantReply = "未在本机自动检测到 ANSYS APDL 安装目录（支持 ANSYS 18.0 ~ 2025 R1+）。请确认本机已安装 ANSYS Mechanical APDL。";
            AddAssistantMessage(assistantReply);
            return false;
        }

        _startAnsysLauncher(path);
        var versionTag = AnsysInstallationDetector.ExtractVersionTagFromPath(path);
        assistantReply = versionTag != "auto"
            ? $"已自动识别本机 ANSYS APDL（{versionTag}），启动器已启动。您可以在启动器中选择运行方式。"
            : "ANSYS APDL 启动器已启动。您可以在启动器中选择运行方式。";
        AddAssistantMessage(assistantReply);
        AppendLog($"[APDL] LauncherProcessStarted=True; Version={versionTag}");
        return true;
    }

    private static string FormatLightweightBaseline(LightweightBaselineResult baseline)
    {
        const string reference = "轻量化对比参考尺寸 70×70×5 mm（用户提供）。";
        if (!baseline.AssemblyVerified)
            return $"{reference}\n{string.Join("\n", baseline.Issues)}";

        var text = new StringBuilder(reference)
            .AppendLine().AppendLine($"已读取工作装配 {Path.GetFileName(baseline.AssemblyPath)}，配置 {baseline.AssemblyConfiguration}。");
        foreach (var member in baseline.Members)
        {
            text.AppendLine()
                .AppendLine($"{member.MemberName} · {FirstReported(member.ComponentName, member.ExpectedComponentName, Path.GetFileName(member.PartPath))}");
            if (!string.IsNullOrWhiteSpace(member.Configuration))
                text.AppendLine($"引用配置 {member.Configuration}。");
            text.AppendLine($"外宽 {Mm(member.OuterWidth.ValueMm)}，外高 {Mm(member.OuterHeight.ValueMm)}，壁厚 {Mm(member.ConsistentWallThicknessMm)}，杆长 {Mm(member.MemberLength.ValueMm)}。");
            if (member.ConsistentWallThicknessMm is null && member.ConfiguredThickness.ValueMm is decimal configuredWall)
                text.AppendLine($"映射的壁厚尺寸读数 {Mm(configuredWall)}，待核对。");
            if (member.MassKg is decimal measuredMass)
                text.AppendLine($"该实例的 CAD 质量 {measuredMass.ToString("0.###", CultureInfo.InvariantCulture)} kg。");
            if (!string.IsNullOrWhiteSpace(member.Material))
                text.AppendLine($"CAD 材料 {member.Material}。");
            if (member.HasUnsavedChanges == true)
                text.AppendLine("当前读数来自含未保存更改的文档。");
            foreach (var note in new[] { member.MappingNote,
                member.OuterWidth.ValueMm is null ? member.OuterWidth.Detail : "",
                member.OuterHeight.ValueMm is null ? member.OuterHeight.Detail : "",
                member.MemberLength.ValueMm is null ? member.MemberLength.Detail : "" }.Distinct())
                if (!string.IsNullOrWhiteSpace(note)) text.AppendLine(note);
        }

        if (baseline.MappedMembersMassKg is decimal mass)
            text.AppendLine().AppendLine($"已配置弦杆的 CAD 质量合计 {mass.ToString("0.###", CultureInfo.InvariantCulture)} kg。");
        foreach (var issue in baseline.Issues) text.AppendLine(issue);
        return text.ToString().TrimEnd();

        static string Mm(decimal? value) => value is decimal amount
            ? $"{amount.ToString("0.###", CultureInfo.InvariantCulture)} mm" : "待核实";
        static string FirstReported(params string[] values) =>
            values.FirstOrDefault(value => !string.IsNullOrWhiteSpace(value)) ?? "构件未确认";
    }

    private void StartAnsysLauncher(string path)
    {
        var startInfo = new ProcessStartInfo
        {
            FileName = path,
            WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            UseShellExecute = false
        };
        startInfo.Environment.Remove("OPENAI_API_KEY");
        if (!string.IsNullOrWhiteSpace(_options.ApiKeyEnvName))
            startInfo.Environment.Remove(_options.ApiKeyEnvName);
        using var process = Process.Start(startInfo);

        if (process is null)
            throw new InvalidOperationException("无法创建 ANSYS 启动器进程。");
    }

    private string[] BuildSimulationProtectedPaths() =>
        new[]
        {
            AppPaths.ProjectRoot,
            _workspaceManager.InitialModelFolder,
            _workspaceManager.WorkingModelFolder
        }.Where(p => !string.IsNullOrWhiteSpace(p) && Path.IsPathFullyQualified(p))
         .Distinct(StringComparer.OrdinalIgnoreCase)
         .ToArray();

    private CadCaeSyncAuditRecord? TrySyncProjectToApdlAfterCadCommit(
        DesignProjectRecord project,
        ActiveConversationTask? task)
    {
        try
        {
            var audit = CadCaeApdlSyncService.SyncProjectToApdl(
                project,
                syncDirectoryOverride: CadCaeApdlSyncDirectoryOverride,
                protectedPaths: BuildSimulationProtectedPaths());
            _projectStore?.SaveProject(project);
            var logLine = $"[CadCaeSync] Version={audit.VersionTag}; TripleCheck={audit.TripleCheckPassed}; MaxDiffMm={audit.MaxAbsDiffMm:0.0000}; Params={audit.VerifiedParameterCount}; File={audit.SyncedFileName}";
            if (task is not null) AppendLogForTask(task, logLine);
            else AppendLog(logLine);
            return audit;
        }
        catch (Exception ex)
        {
            var errLine = $"[CadCaeSync] Failed: {ex.Message}";
            if (task is not null) AppendLogForTask(task, errLine, ex);
            else AppendLog(errLine, ex);
            return null;
        }
    }

    private async Task<bool> TryHandleApdlSyncAndPostActionsAsync(string input, ActiveConversationTask task)
    {
        if (string.IsNullOrWhiteSpace(input))
        {
            return false;
        }

        var text = input.Trim();
        var isQuestion = text.Contains('?') || text.Contains('？') ||
                         text.Contains("怎么", StringComparison.Ordinal) ||
                         text.Contains("如何", StringComparison.Ordinal) ||
                         text.Contains("吗", StringComparison.Ordinal);
        if (isQuestion)
        {
            return false;
        }

        // 1. Export standalone runnable APDL script (.mac) for current project state
        if ((text.Contains("导出", StringComparison.Ordinal) || text.Contains("生成", StringComparison.Ordinal)) &&
            (text.Contains("APDL", StringComparison.OrdinalIgnoreCase) || text.Contains("命令流", StringComparison.Ordinal)) &&
            !text.Contains("Word", StringComparison.OrdinalIgnoreCase) &&
            !text.Contains("计算书", StringComparison.Ordinal))
        {
            var project = ActiveProject ?? new DesignProjectRecord { Id = "default", Name = "默认检查车项目" };
            var includeModal = text.Contains("模态", StringComparison.Ordinal);
            var exportDir = !string.IsNullOrWhiteSpace(ApdlExportDirectoryOverride)
                ? ApdlExportDirectoryOverride
                : Path.Combine(AppPaths.BaseDirectory, "reports", "apdl_exports");
            var (_, audit) = CadCaeApdlSyncService.ExportStandaloneRunnableApdl(
                project,
                exportDir,
                includeModal: includeModal,
                renderContours: true);

            var reply = new StringBuilder();
            reply.AppendLine($"### 📄 已导出当前方案独立可运行 APDL 命令流（版本 **{audit.VersionTag}**）");
            reply.AppendLine();
            reply.AppendLine($"- **导出脚本文件名**：`{audit.SyncedFileName}`（纯 ASCII 编码，已包含实车几何、BC3 支座、4+1 国标工况、白底全彩 3D 云图输出{(includeModal ? "及前 6 阶模态分析" : string.Empty)}）");
            reply.AppendLine($"- **对应整车规格**：`{audit.CompactParameterSpec}`");
            reply.AppendLine($"- **CAD/CAE 三重一致性校验**：{(audit.TripleCheckPassed ? "✅ 全部通过" : "⚠️ 存在偏差")}（{audit.AuditSummary}）");
            reply.AppendLine("- **使用方式**：可在 ANSYS Mechanical APDL 中直接通过 `File -> Read Input from...` 或命令行 `/INPUT` 导入运行；也可直接点击下方按钮由系统在后台本机实算。");

            var msg = reply.ToString().TrimEnd();
            IReadOnlyList<ChatSuggestedAction> actions =
            [
                new ChatSuggestedAction("🔬 立即用本机 ANSYS 实算当前模型", "用本地 ANSYS 实算复核刚同步模型", "Sim"),
                new ChatSuggestedAction("〰️ 实算当前模型（含前6阶模态）", "用本地 ANSYS 对刚同步模型做模态分析并实算", "Sim")
            ];
            AddAssistantMessageForTask(task, msg, suggestedActions: actions);
            _memoryStore.RecordActionTurn(input, msg, "export_standalone_apdl", $"导出独立可运行 APDL 命令流：{audit.SyncedFileName}", audit.TripleCheckPassed, ConversationTurnKind.SimulationAction);
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = $"已导出当前版本完整 APDL 命令流：{audit.SyncedFileName}";
                PersistActiveConversationSnapshot(input);
            }
            return true;
        }

        // 2. Open ANSYS Mechanical APDL GUI with latest solved .db database
        if ((text.Contains("ANSYS GUI", StringComparison.OrdinalIgnoreCase) ||
             text.Contains("查看云图", StringComparison.Ordinal) ||
             text.Contains("打开结果", StringComparison.Ordinal) ||
             text.Contains("打开实算结果", StringComparison.Ordinal) ||
             text.Contains("交互查看", StringComparison.Ordinal)) &&
            (text.Contains("ANSYS", StringComparison.OrdinalIgnoreCase) ||
             text.Contains("云图", StringComparison.Ordinal) ||
             text.Contains("结果", StringComparison.Ordinal) ||
             text.Contains(".db", StringComparison.OrdinalIgnoreCase)))
        {
            var caseDir = _lastVerifiedFiveDomainReport?.CaseDirectory;
            var isModal = _lastVerifiedFiveDomainReport?.ModalFrequenciesHz is { Count: > 0 };
            if (string.IsNullOrWhiteSpace(caseDir))
            {
                var lastSim = ActiveProject?.FiveDomainSimulations?.LastOrDefault(s => !string.IsNullOrWhiteSpace(s.CaseDirectory));
                if (lastSim is not null)
                {
                    caseDir = lastSim.CaseDirectory;
                    isModal = lastSim.ModalFrequenciesHz is { Length: > 0 };
                }
            }

            bool launched;
            string guiMsg;
            if (AnsysGuiDbLauncherOverride is not null)
            {
                if (string.IsNullOrWhiteSpace(caseDir))
                {
                    launched = false;
                    guiMsg = "当前还没有可供查看的本机 ANSYS 实算数据库（.db）。请先执行一次本机 ANSYS 实算复核。";
                }
                else
                {
                    var solverPath = ResolveEffectiveAnsysSolverPath();
                    AnsysGuiDbLauncherOverride(string.IsNullOrWhiteSpace(solverPath) ? "TEST_SOLVER" : solverPath, caseDir, isModal);
                    launched = true;
                    guiMsg = "已拉起本机 ANSYS Mechanical APDL 交互界面，并自动加载最近一次实算的 `truss_case.db` 三维有限元数据库与云图脚本（`resume_view.mac`）。";
                }
            }
            else
            {
                var solverPath = ResolveEffectiveAnsysSolverPath();
                launched = FiveDomainApdlVerificationService.LaunchAnsysGuiWithDatabase(solverPath, caseDir ?? string.Empty, isModal, out guiMsg);
            }

            AddAssistantMessageForTask(task, guiMsg);
            _memoryStore.RecordActionTurn(input, guiMsg, "open_ansys_gui_with_db", launched ? "带 .db 数据库启动 ANSYS GUI 查看 3D 结果" : "未能带 .db 打开 ANSYS GUI", launched, ConversationTurnKind.SimulationAction);
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = launched ? "已启动 ANSYS GUI 并自动加载最近一次实算数据库。" : "未检测到可打开的实算数据库。";
                PersistActiveConversationSnapshot(input);
            }
            return true;
        }

        // 3. One-click run deterministic auto-diagnosis next-round target (auto-fix or next-round lightweighting)
        if (text.Contains("自动修正方案", StringComparison.Ordinal) ||
            text.Contains("下一轮减重建议", StringComparison.Ordinal) ||
            text.Contains("智能调参建议", StringComparison.Ordinal) ||
            text.Contains("一键实算 5 mm 铝板深度减重", StringComparison.Ordinal))
        {
            var diag = _lastVerifiedFiveDomainReport?.AutoDiagnosis;
            if (diag?.SuggestedNextTarget is null)
            {
                const string noDiagReply = "当前暂无待验证的自动反推调参建议。请先运行一次本机 ANSYS 实算复核，系统将根据实算受力分布自动生成下一轮优化或修正建议。";
                AddAssistantMessageForTask(task, noDiagReply);
                PersistActiveConversationSnapshot(input);
                return true;
            }

            var nextRequest = new FiveDomainVerificationRequest(
                CaseLabel: "verify_auto_suggested",
                SchemeLabel: diag.SuggestedNextLabel ?? "系统智能反推建议方案",
                ScenarioTag: "AUTO_DIAGNOSIS_SUGGESTED",
                TargetParameters: diag.SuggestedNextTarget,
                CorrosionLevel: _lastVerifiedFiveDomainReport!.CorrosionLevel,
                ResolutionSource: "auto_diagnosis_next_step",
                IncludeModal: false,
                RenderContours: true);
            await ExecuteFiveDomainVerificationRequestAsync(input, nextRequest, task);
            return true;
        }

        return false;
    }

    private async Task<bool> TryHandleFiveDomainApdlVerificationAsync(string input, ActiveConversationTask task)
    {
        if (!FiveDomainApdlVerificationService.TryParseVerificationRequest(
                input,
                ActiveProject,
                _lastRecommendedFiveDomainOption,
                out var request,
                _lastPresentedFiveDomainOptions) || request is null)
        {
            return false;
        }

        await ExecuteFiveDomainVerificationRequestAsync(input, request, task);
        return true;
    }

    private async Task ExecuteFiveDomainVerificationRequestAsync(
        string input,
        FiveDomainVerificationRequest request,
        ActiveConversationTask task)
    {
        AppendLogForTask(task, $"[APDL 5-Domain] Matched={request.ScenarioTag}; Source={request.ResolutionSource}; Case={request.CaseLabel}; Modal={request.IncludeModal}; Png={request.RenderContours}");
        var solverPath = FiveDomainApdlBatchRunnerOverride is null ? ResolveEffectiveAnsysSolverPath() : "TEST_OVERRIDE";
        if (FiveDomainApdlBatchRunnerOverride is null && string.IsNullOrWhiteSpace(solverPath))
        {
            const string missingSolverReply = "未在本机自动检测到 ANSYS Mechanical APDL 批处理求解器（支持 ANSYS 18.0 ~ 2025 R1+）。请先确认本机已安装 ANSYS 或先发送“打开 APDL”定位启动器目录。";
            AddAssistantMessageForTask(task, missingSolverReply);
            _memoryStore.RecordActionTurn(
                input,
                missingSolverReply,
                "verify_five_domain_apdl",
                "未检测到本机 ANSYS 批处理求解器，未启动实算",
                succeeded: false,
                ConversationTurnKind.SimulationAction);
            PersistActiveConversationSnapshot(input);
            return;
        }

        UpdateTaskProgress(task, request.IncludeModal
            ? $"正在运行本地 ANSYS 整车多工况 + 前 6 阶模态实算与 3D 云图渲染（{request.SchemeLabel}）..."
            : $"正在运行本地 ANSYS 整车多工况实算复核与 3D 云图渲染（{request.SchemeLabel}）...");
        var protectedPaths = BuildSimulationProtectedPaths();

        var report = await FiveDomainApdlVerificationService.VerifyAsync(
            request,
            solverPath,
            protectedPaths,
            customRunner: FiveDomainApdlBatchRunnerOverride,
            cancellationToken: task.Cancellation.Token);

        var (contourAttachments, dispRelPath, stressRelPath, modalRelPath) = ArchiveVerificationContours(report);
        var receiptMarkdown = report.ToChatReceiptMarkdown();
        if (report.Succeeded)
        {
            _lastVerifiedFiveDomainReport = report;
            if (ActiveProject is { } activeProj)
            {
                var record = report.ToPersistedRecord(dispRelPath, stressRelPath, modalRelPath);
                activeProj.FiveDomainSimulations.Add(record);
                activeProj.Metrics.VerifiedApdlRuns++;
                if (!string.IsNullOrWhiteSpace(report.ScenarioTag) && report.ScenarioTag.StartsWith("S0", StringComparison.OrdinalIgnoreCase))
                {
                    activeProj.LastRecommendedScenarioTag = report.ScenarioTag;
                }
                activeProj.UpdatedAt = DateTime.Now;
                _projectStore.SaveProject(activeProj);
            }

            AppendLogForTask(task,
                $"[APDL 5-Domain] Succeeded=True; Mass={report.MassTotalKg:0.0}kg; LC1={report.Lc1StressMpa:0.0}MPa/{report.Lc1DeflectionMm:0.00}mm; LC2={report.Lc2StressMpa:0.0}MPa/{report.Lc2DeflectionMm:0.00}mm/uz={report.Lc2WindSwayMm:0.00}mm; Contours={contourAttachments.Count}; ModalCount={report.ModalFrequenciesHz?.Count ?? 0}; Compliant={report.CompliancePassed}");
        }
        else
        {
            AppendLogForTask(task, $"[APDL 5-Domain] Failed={report.ErrorMessage}");
        }

        var simActionsList = new List<ChatSuggestedAction>();
        if (report.Succeeded)
        {
            if (report.CompliancePassed)
            {
                simActionsList.Add(new ChatSuggestedAction("🔧 预演同步改模到 SolidWorks", "应用刚复核的方案到模型", "Cad"));
            }
            if (report.AutoDiagnosis?.SuggestedNextTarget is not null && !string.IsNullOrWhiteSpace(report.AutoDiagnosis.SuggestedNextActionLabel))
            {
                var prompt = !report.CompliancePassed
                    ? "一键实算自动修正方案"
                    : report.AutoDiagnosis.SuggestedNextActionLabel.Contains("铝", StringComparison.Ordinal)
                        ? "一键实算 5 mm 铝板深度减重"
                        : "一键实算下一轮减重建议";
                simActionsList.Add(new ChatSuggestedAction(report.AutoDiagnosis.SuggestedNextActionLabel, prompt, "Sim"));
            }
            if (!string.IsNullOrWhiteSpace(report.DbFilePath) || AnsysGuiDbLauncherOverride is not null)
            {
                simActionsList.Add(new ChatSuggestedAction("🖥️ 在 ANSYS GUI 中打开 3D 结果", "在 ANSYS GUI 中打开结果", "Explore"));
            }
            simActionsList.Add(new ChatSuggestedAction("📄 导出当前方案完整 APDL 命令流", "导出当前方案完整 APDL 命令流", "Explore"));
        }

        AddAssistantMessageForTask(
            task,
            receiptMarkdown,
            suggestedActions: simActionsList.Count > 0 ? simActionsList : null,
            attachedImages: contourAttachments.Count > 0 ? contourAttachments : null);
        _memoryStore.RecordActionTurn(
            input,
            receiptMarkdown,
            "verify_five_domain_apdl",
            report.Succeeded
                ? $"完成 {report.SchemeLabel} 本地 ANSYS 实算复核（总重 {report.MassTotalKg:0.0} kg，LC1 {report.Lc1StressMpa:0.0} MPa / {report.Lc1DeflectionMm:0.00} mm，{(report.CompliancePassed ? "合规通过" : "存在红线告警")}）"
                : $"本地 ANSYS 实算复核未完成：{report.SchemeLabel}",
            report.Succeeded && report.CompliancePassed,
            ConversationTurnKind.SimulationAction);
        if (IsTaskActiveOnUi(task))
        {
            StatusMessage = report.Succeeded
                ? $"已完成 {report.SchemeLabel} 的本地 ANSYS 实算复核（{report.ElapsedMs / 1000.0:0.0} s）。"
                : "本地 ANSYS 实算复核未完成。";
            PersistActiveConversationSnapshot(input);
            RefreshWelcomeDashboard();
        }
    }

    private (List<ChatImageAttachment> Attachments, string? DispRel, string? StressRel, string? ModalRel) ArchiveVerificationContours(
        FiveDomainVerificationReport report)
    {
        var list = new List<ChatImageAttachment>();
        string? dispRel = null;
        string? stressRel = null;
        string? modalRel = null;

        if (!report.Succeeded)
        {
            return (list, dispRel, stressRel, modalRel);
        }

        var scope = string.IsNullOrWhiteSpace(ActiveProject?.Id) ? "ansys_contours" : $"{ActiveProject.Id}_contours";

        ChatImageAttachment? TryArchiveOne(string? sourcePath, string friendlyTitle)
        {
            if (string.IsNullOrWhiteSpace(sourcePath) || !File.Exists(sourcePath))
            {
                return null;
            }

            try
            {
                var att = ChatImageAttachmentService.SaveFromFile(sourcePath, scopeFolder: scope);
                att.FileName = friendlyTitle;
                return att;
            }
            catch
            {
                return null;
            }
        }

        var dispAtt = TryArchiveOne(report.ContourDisplacementSourcePath, $"LC2_3D总位移云图（挠度{report.Lc2DeflectionMm:0.00}mm）.png");
        if (dispAtt is not null) { list.Add(dispAtt); dispRel = dispAtt.RelativePath; }

        var stressAtt = TryArchiveOne(report.ContourStressSourcePath, $"LC2_3D等效应力云图（{report.Lc2StressMpa:0.0}MPa）.png");
        if (stressAtt is not null) { list.Add(stressAtt); stressRel = stressAtt.RelativePath; }

        if (report.ModalFrequenciesHz is { Count: > 0 } && !string.IsNullOrWhiteSpace(report.ContourModalSourcePath))
        {
            var modalAtt = TryArchiveOne(report.ContourModalSourcePath, $"第1阶模态3D振型云图（{report.ModalFrequenciesHz[0]:0.00}Hz）.png");
            if (modalAtt is not null) { list.Add(modalAtt); modalRel = modalAtt.RelativePath; }
        }

        return (list, dispRel, stressRel, modalRel);
    }
}
