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
using LlmWpfPrototype.Services.Database;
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
    private CustomMaterialLookupDraft? _pendingCustomMaterialDraft;
    private bool _autoOpenAnsysGuiAfterSolve;
    public bool AutoOpenAnsysGuiAfterSolve
    {
        get => _autoOpenAnsysGuiAfterSolve;
        set => SetProperty(ref _autoOpenAnsysGuiAfterSolve, value);
    }

    private const string ForceRunPrompt = "强制本机重新实算（跳过缓存）";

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

    /// <summary>
    /// Optional test seam for Phase 1 Freeze/Release package directory isolation.
    /// </summary>
    public string? ReleaseOutputDirectoryOverride { get; set; }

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
        // A user can change the job inside the external launcher. Give each session
        // a clean E: directory without reusing a completed or archived case.
        var folder = SolverResultArchive.RequireLocal(Path.Combine(SolverResultArchive.RunsRoot,
            "manual_launcher", Guid.NewGuid().ToString("N")));
        Directory.CreateDirectory(folder);
        var startInfo = new ProcessStartInfo
        {
            FileName = path,
            WorkingDirectory = folder,
            UseShellExecute = false
        };
        SolverResultArchive.UseLocalScratch(startInfo, folder);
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

    private bool TryOpenSolvedDatabase(string? caseDir, bool isModal, out string message)
    {
        if (string.IsNullOrWhiteSpace(caseDir))
        {
            message = "当前还没有可供查看的本机 ANSYS 实算数据库（.db）。请先执行一次本机 ANSYS 实算复核。";
            return false;
        }
        try
        {
            var solver = ResolveEffectiveAnsysSolverPath();
            if (AnsysGuiDbLauncherOverride is not null)
            {
                AnsysGuiDbLauncherOverride(string.IsNullOrWhiteSpace(solver) ? "TEST_SOLVER" : solver, caseDir, isModal);
                message = "已拉起本机 ANSYS Mechanical APDL 交互界面，并自动加载最近一次实算的 `truss_case.db` 三维有限元数据库与云图脚本（`resume_view.mac`）。";
                return true;
            }
            return FiveDomainApdlVerificationService.LaunchAnsysGuiWithDatabase(solver, caseDir, isModal, out message);
        }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            message = "未能启动 APDL 界面，请检查程序路径和本轮数据库。";
            return false;
        }
    }

    private string OpenGuiAfterSolve(bool requested, FiveDomainVerificationReport? report, ActiveConversationTask task)
    {
        if (!requested || report is not { Succeeded: true, IsFromCache: false } ||
            task.Cancellation.IsCancellationRequested ||
            (FiveDomainApdlBatchRunnerOverride is not null && AnsysGuiDbLauncherOverride is null)) return string.Empty;
        UpdateTaskProgress(task, "本机实算完成，正在打开本轮 APDL 数据库…");
        TryOpenSolvedDatabase(report.CaseDirectory, report.ModalFrequenciesHz is { Count: > 0 }, out var status);
        return "\n\n" + status;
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

        // 0. Genuine LLM-Driven Autonomous Multi-Round ReAct Optimization Loop (up to 3 ANSYS 18.0 rounds)
        if (LlmDesignAgentService.IsAutonomousOptimizationCommand(text, out var requestedMaxRounds))
        {
            await ExecuteAutonomousLlmOptimizationLoopAsync(input, requestedMaxRounds, task);
            return true;
        }

        // 1. Export standalone runnable APDL script (.mac) for current project state
        if ((text.Contains("导出", StringComparison.Ordinal) || text.Contains("生成", StringComparison.Ordinal)) &&
            (text.Contains("APDL", StringComparison.OrdinalIgnoreCase) || text.Contains("命令流", StringComparison.Ordinal)) &&
            !text.Contains("Word", StringComparison.OrdinalIgnoreCase) &&
            !text.Contains("计算书", StringComparison.Ordinal))
        {
            var project = ActiveProject ?? new DesignProjectRecord { Id = "default", Name = "默认检查车项目" };
            var includeModal = text.Contains("模态", StringComparison.Ordinal) ||
                               text.Contains("四维", StringComparison.Ordinal) ||
                               text.Contains("全套", StringComparison.Ordinal);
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
            reply.AppendLine($"- **导出脚本文件名**：`{audit.SyncedFileName}`（已包含整车几何、支座边界、静力/疲劳工况与 3D 云图输出{(includeModal ? "，含前 12 阶预应力模态" : string.Empty)}）");
            reply.AppendLine($"- **对应整车规格**：`{audit.CompactParameterSpec}`");
            reply.AppendLine($"- **CAD/CAE 三重一致性校验**：{(audit.TripleCheckPassed ? "✅ 全部通过" : "⚠️ 存在偏差")}（{audit.AuditSummary}）");
            reply.AppendLine("- **使用方式**：可在 ANSYS Mechanical APDL 中直接通过 `File -> Read Input from...` 或命令行 `/INPUT` 导入运行；也可直接点击下方按钮由系统在后台本机实算。");

            var msg = reply.ToString().TrimEnd();
            IReadOnlyList<ChatSuggestedAction> actions =
            [
                new ChatSuggestedAction("🔬 立即用本机 ANSYS 实算当前模型", "用本地 ANSYS 实算复核刚同步模型", "Sim"),
                new ChatSuggestedAction("〰️ 四维全套实算（含12阶预应力模态+疲劳）", "用本地 ANSYS 对刚同步模型做强度刚度、前12阶预应力模态与 E4 疲劳全套实算", "Sim")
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
        if (!FiveDomainApdlVerificationService.RequestsGuiAfterSolve(text) &&
            (text.Contains("ANSYS GUI", StringComparison.OrdinalIgnoreCase) ||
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

            var launched = TryOpenSolvedDatabase(caseDir, isModal, out var guiMsg);
            AddAssistantMessageForTask(task, guiMsg);
            _memoryStore.RecordActionTurn(input, guiMsg, "open_ansys_gui_with_db", launched ? "带 .db 数据库启动 ANSYS GUI 查看 3D 结果" : "未能带 .db 打开 ANSYS GUI", launched, ConversationTurnKind.SimulationAction);
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = launched ? "已启动 ANSYS GUI 并自动加载最近一次实算数据库。" : "未打开实算结果，请查看会话提示。";
                PersistActiveConversationSnapshot(input);
            }
            return true;
        }

        // 3. One-click run post-solve next-round target (LLM multimodal reflection or offline mock diagnosis)
        if (text.Contains("自动修正方案", StringComparison.Ordinal) ||
            text.Contains("下一轮减重建议", StringComparison.Ordinal) ||
            text.Contains("大模型推荐的下一轮参数", StringComparison.Ordinal) ||
            text.Contains("大模型合规修正方案", StringComparison.Ordinal) ||
            text.Contains("智能调参建议", StringComparison.Ordinal) ||
            text.Contains("一键实算 5 mm 铝板深度减重", StringComparison.Ordinal))
        {
            var diag = _lastVerifiedFiveDomainReport?.AutoDiagnosis;
            if (diag?.SuggestedNextTarget is null)
            {
                const string noDiagReply = "当前暂无待验证的下一轮调参建议。请先运行一次本机 ANSYS 实算复核，大模型将结合真实有限元指标与 3D 云图自动生成下一轮优化或修正建议。";
                AddAssistantMessageForTask(task, noDiagReply);
                PersistActiveConversationSnapshot(input);
                return true;
            }

            var isLlmNext = diag.DiagnosisSource.Contains("大模型", StringComparison.Ordinal) ||
                            diag.DiagnosisSource.Contains("LLM", StringComparison.OrdinalIgnoreCase);
            var nextRequest = new FiveDomainVerificationRequest(
                CaseLabel: isLlmNext ? "verify_llm_reflected" : "verify_auto_suggested",
                SchemeLabel: diag.SuggestedNextLabel ?? (isLlmNext ? "大模型反思推荐方案" : "系统智能反推建议方案"),
                ScenarioTag: isLlmNext ? "LLM_REFLECTION_SUGGESTED" : "AUTO_DIAGNOSIS_SUGGESTED",
                TargetParameters: diag.SuggestedNextTarget,
                CorrosionLevel: _lastVerifiedFiveDomainReport!.CorrosionLevel,
                ResolutionSource: isLlmNext ? "llm_reflection_next_step" : "auto_diagnosis_next_step",
                IncludeModal: false,
                RenderContours: true);
            await ExecuteFiveDomainVerificationRequestAsync(input, nextRequest, task);
            return true;
        }

        return false;
    }

    private async Task ExecuteAutonomousLlmOptimizationLoopAsync(
        string input,
        int requestedMaxRounds,
        ActiveConversationTask task)
    {
        if (!_llmService.IsLiveLlmAvailable)
        {
            const string offlineReply =
                "当前未连接云端大模型（未检测到 API Key 或处于离线模拟模式），无法启动 **大模型 ReAct 自主多轮实算寻优**。\n\n" +
                "- 请点击界面右上角 **「🔑 配置 Key」** 填入您的 API Key 并保存测试，待状态胶囊变为绿色 **● ChatGPT / 在线** 后，再次点击即可启用大模型自主参数推演、物理护栏自修正与 3D 云图多轮闭环寻优。";
            AddAssistantMessageForTask(task, offlineReply);
            _memoryStore.RecordActionTurn(input, offlineReply, "llm_autonomous_optimization", "未连接云端大模型，未启动自主多轮寻优", succeeded: false, ConversationTurnKind.SimulationAction);
            PersistActiveConversationSnapshot(input);
            return;
        }

        var solverPath = FiveDomainApdlBatchRunnerOverride is null ? ResolveEffectiveAnsysSolverPath() : "TEST_OVERRIDE";
        if (FiveDomainApdlBatchRunnerOverride is null && string.IsNullOrWhiteSpace(solverPath))
        {
            const string missingSolverReply = "未在本机自动检测到 ANSYS Mechanical APDL 批处理求解器，无法启动大模型闭环实算寻优。请先确认本机已安装 ANSYS 18.0+。";
            AddAssistantMessageForTask(task, missingSolverReply);
            _memoryStore.RecordActionTurn(input, missingSolverReply, "llm_autonomous_optimization", "未检测到本机 ANSYS 求解器", succeeded: false, ConversationTurnKind.SimulationAction);
            PersistActiveConversationSnapshot(input);
            return;
        }

        var corrosion = LlmDesignAgentService.InferCorrosionLevel(input);
        var effectiveGoal = input.Trim();
        if (effectiveGoal.Length <= 28 && !string.IsNullOrWhiteSpace(ActiveProject?.DesignGoalSummary))
        {
            effectiveGoal = $"{effectiveGoal}（结合当前项目目标：{ActiveProject.DesignGoalSummary}）";
        }

        var protectedPaths = BuildSimulationProtectedPaths();
        AppendLogForTask(task, $"[LLM ReAct Loop] Started; MaxRounds={requestedMaxRounds}; Corrosion={corrosion}");
        UpdateTaskProgress(task, $"🤖 正在启动大模型 ReAct 自主闭环寻优（最多 {requestedMaxRounds} 轮真实 ANSYS 18.0 求解）...");

        var showResult = AutoOpenAnsysGuiAfterSolve || FiveDomainApdlVerificationService.RequestsGuiAfterSolve(input);
        var loopResult = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
            _llmService,
            effectiveGoal,
            ActiveProject,
            corrosion,
            requestedMaxRounds,
            solveRunner: (req, ct) => FiveDomainApdlVerificationService.VerifyAsync(
                req,
                solverPath,
                protectedPaths,
                customRunner: FiveDomainApdlBatchRunnerOverride,
                cancellationToken: ct,
                includeDeterministicPostDiagnosis: false,
                onProgress: msg => UpdateSolverProgress(task, msg)),
            onProgress: msg => UpdateTaskProgress(task, msg),
            cancellationToken: task.Cancellation.Token,
            enforceStandardCatalog: IsStandardCatalogLocked && FiveDomainApdlBatchRunnerOverride is null,
            enableSurrogatePreFlightGate: FiveDomainApdlBatchRunnerOverride is null);

        SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");

        var finalReport = loopResult.FinalReport;
        var loopReceipt = loopResult.ReceiptMarkdown + OpenGuiAfterSolve(showResult, finalReport, task);
        List<ChatImageAttachment> contourAttachments = [];
        string? dispRel = null, stressRel = null, modalRel = null, fatigueRel = null, modal2Rel = null, modal3Rel = null, shellArchRel = null, walkwayLc7Rel = null;
        if (finalReport is { Succeeded: true })
        {
            _lastVerifiedFiveDomainReport = finalReport;
            (contourAttachments, dispRel, stressRel, modalRel, fatigueRel, modal2Rel, modal3Rel, shellArchRel, walkwayLc7Rel) = ArchiveVerificationContours(finalReport);
        }

        if (ActiveProject is { } activeProj)
        {
            activeProj.LlmOptimizationTrajectories.Add(loopResult.Trajectory);
            if (finalReport is { Succeeded: true })
            {
                activeProj.FiveDomainSimulations.Add(finalReport.ToPersistedRecord(dispRel, stressRel, modalRel, fatigueRel, modal2Rel, modal3Rel, shellArchRel, walkwayLc7Rel));
                activeProj.Metrics.VerifiedApdlRuns += loopResult.Trajectory.Rounds.Count(r => r.AnsysSucceeded);
            }
            activeProj.UpdatedAt = DateTime.Now;
            _projectStore.SaveProject(activeProj);
        }

        AppendLogForTask(task,
            $"[LLM ReAct Loop] Finished; Succeeded={loopResult.Succeeded}; Converged={loopResult.Converged}; Rounds={loopResult.Trajectory.Rounds.Count}; SelfCorrected={loopResult.Trajectory.Rounds.Any(r => r.SelfCorrectedByLlm)}");

        var loopActions = new List<ChatSuggestedAction>();
        if (finalReport is { Succeeded: true })
        {
            if (finalReport.CompliancePassed)
            {
                loopActions.Add(new ChatSuggestedAction("🔧 预演将大模型收敛方案同步改模到 SolidWorks", "应用刚复核的方案到模型", "Cad"));
            }
            if (!string.IsNullOrWhiteSpace(finalReport.DbFilePath) || AnsysGuiDbLauncherOverride is not null)
            {
                loopActions.Add(new ChatSuggestedAction("🖥️ 在 ANSYS GUI 中打开 3D 结果", "在 ANSYS GUI 中打开结果", "Explore"));
            }
            loopActions.Add(new ChatSuggestedAction("📄 导出当前方案完整 APDL 命令流", "导出当前方案完整 APDL 命令流", "Explore"));
        }

        AddAssistantMessageForTask(
            task,
            loopReceipt,
            suggestedActions: loopActions.Count > 0 ? loopActions : null,
            attachedImages: contourAttachments.Count > 0 ? contourAttachments : null,
            sourceBadgeText: "🤖 大模型多轮自主寻优 · ReAct",
            sourceKind: "LlmAgent");
        _memoryStore.RecordActionTurn(
            input,
            loopReceipt,
            "llm_autonomous_optimization",
            loopResult.Trajectory.FinalVerdict,
            loopResult.Succeeded,
            ConversationTurnKind.SimulationAction);
        if (IsTaskActiveOnUi(task))
        {
            StatusMessage = $"大模型自主闭环寻优完成（共 {loopResult.Trajectory.Rounds.Count} 轮实算）。";
            PersistActiveConversationSnapshot(input);
            RefreshWelcomeDashboard();
        }
    }

    private async Task<bool> TryHandleFiveDomainApdlVerificationAsync(string input, ActiveConversationTask task)
    {
        if (input.StartsWith(ForceRunPrompt, StringComparison.Ordinal))
        {
            // Bind a replay to the original cached receipt, even if the active design has since changed.
            var record = ActiveProject?.FiveDomainSimulations.LastOrDefault(s =>
                s.IsFromCache && (input == ForceRunPrompt || input == $"{ForceRunPrompt} · 回执 #{s.CacheReceiptId}"));
            if (record is null || !record.Succeeded ||
                !string.Equals(record.TemplateSha256, FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(record.ParamFingerprint, EngineeringDatabaseService.ComputeParameterFingerprint(
                    record.Parameters.ToParameterTarget(), record.Parameters.CorrosionLevelEnum, record.TemplateSha256), StringComparison.OrdinalIgnoreCase))
            {
                AddAssistantMessageForTask(task, "找不到对应的缓存回执或其参数已变更。本次未启动求解，请明确指定要复核的方案。");
                return true;
            }
            var replay = new FiveDomainVerificationRequest("verify_recompute", record.SchemeLabel, record.ScenarioTag,
                record.Parameters.ToParameterTarget(), record.Parameters.CorrosionLevelEnum, "cached_receipt",
                IncludeModal: record.ModalFrequenciesHz.Length > 0, ModalPrestressed: record.ModalPrestressed,
                FatigueWorkClass: record.FatigueWorkClass, ForceRecompute: true, BypassFingerprintCache: true);
            await ExecuteFiveDomainVerificationRequestAsync(input, replay, task);
            return true;
        }

        if (!FiveDomainApdlVerificationService.TryParseVerificationRequest(
                input,
                ActiveProject,
                _lastRecommendedFiveDomainOption,
                out var request,
                _lastPresentedFiveDomainOptions) || request is null)
        {
            return false;
        }

        string? llmSynthesisHeader = null;
        var explicitlyTargetsCurrentModel =
            (request.AutoOpenAnsysGuiAfterSolve && FiveDomainApdlVerificationService.IsSimpleSolveAndOpenCommand(input)) ||
            input.Contains("当前模型", StringComparison.Ordinal) ||
            input.Contains("当前材料", StringComparison.Ordinal) ||
            input.Contains("当前方案", StringComparison.Ordinal) ||
            input.Contains("刚同步", StringComparison.Ordinal) ||
            input.Contains("当前项目", StringComparison.Ordinal) ||
            input.Contains("当前5域", StringComparison.OrdinalIgnoreCase) ||
            input.Contains("母型", StringComparison.Ordinal) ||
            input.Contains("基准车", StringComparison.Ordinal);

        // Allow LLM to synthesize custom 8-domain parameters whenever the user states a custom engineering goal
        // (even if they also ask for 4D / modal / fatigue, or mention target loads/wind grades without explicit mm section dims!),
        // unless they explicitly targeted the already-configured current model or an explicit scheme code/option number.
        var canLlmSynthesizeTarget =
            string.Equals(request.ResolutionSource, "active_project_state", StringComparison.Ordinal) ||
            string.Equals(request.ResolutionSource, "inline_goal_boundary", StringComparison.Ordinal) ||
            request.ResolutionSource.StartsWith("descriptive_preset_", StringComparison.Ordinal);

        if (canLlmSynthesizeTarget &&
            !explicitlyTargetsCurrentModel &&
            _llmService.IsLiveLlmAvailable)
        {
            UpdateTaskProgress(task, "🧠 正在由大模型根据您的定制工程目标自主拟定整车 8 域参数...");
            var synth = await LlmDesignAgentService.SynthesizeCustomVerificationTargetAsync(
                _llmService,
                input,
                ActiveProject,
                request.CorrosionLevel,
                task.Cancellation.Token);
            if (synth.Succeeded && synth.TargetParameters is not null)
            {
                SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");
                var mergedTarget = request.TargetParameters.WindPressurePa > 130.0 && synth.TargetParameters.WindPressurePa <= 130.0
                    ? synth.TargetParameters with { WindPressurePa = request.TargetParameters.WindPressurePa }
                    : synth.TargetParameters;
                request = request with
                {
                    CaseLabel = "verify_llm_custom",
                    SchemeLabel = synth.SchemeLabel,
                    ScenarioTag = "LLM_CUSTOM_SYNTHESIZED",
                    TargetParameters = mergedTarget,
                    ResolutionSource = "llm_agent_synthesized"
                };
                var sbHeader = new StringBuilder();
                sbHeader.AppendLine($"- **🤖 大模型自主定制决策**：{synth.Thought}");
                if (synth.SelfCorrected && synth.GuardrailNotes.Count > 0)
                {
                    sbHeader.AppendLine($"- **🛡️ 物理护栏交互自修正**：初稿触及硬约束并已由大模型自行修正（{string.Join("；", synth.GuardrailNotes)}）。");
                }
                llmSynthesisHeader = sbHeader.ToString().TrimEnd();
            }
        }

        await ExecuteFiveDomainVerificationRequestAsync(input, request, task, llmSynthesisHeader);
        return true;
    }

    private async Task ExecuteFiveDomainVerificationRequestAsync(
        string input,
        FiveDomainVerificationRequest request,
        ActiveConversationTask task,
        string? llmSynthesisHeader = null)
    {
        var owner = ActiveProject;
        if (AutoOpenAnsysGuiAfterSolve || request.AutoOpenAnsysGuiAfterSolve)
            request = request with { AutoOpenAnsysGuiAfterSolve = true, ForceRecompute = true };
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
            ? $"正在运行本地 ANSYS 整车四维全套实算（静力强度刚度 + 12阶预应力模态 + {request.FatigueWorkClass} 疲劳）与 3D 云图渲染（{request.SchemeLabel}）..."
            : $"正在运行本地 ANSYS 整车多工况 + {request.FatigueWorkClass} 疲劳实算复核与 3D 云图渲染（{request.SchemeLabel}）...");
        var protectedPaths = BuildSimulationProtectedPaths();

        var isOfflineMockMode = string.Equals(_options.Mode, "Mock", StringComparison.OrdinalIgnoreCase);
        var useDeterministicMockDiagnosis = isOfflineMockMode && !_llmService.IsLiveLlmAvailable;

        var report = await FiveDomainApdlVerificationService.VerifyAsync(
            request,
            solverPath,
            protectedPaths,
            customRunner: FiveDomainApdlBatchRunnerOverride,
            cancellationToken: task.Cancellation.Token,
            includeDeterministicPostDiagnosis: useDeterministicMockDiagnosis,
            experienceDb: _engineeringDatabaseOverride,
            // SQLite retains only the first three modes, never substitute these for a 12-mode solve.
            allowFingerprintCache: !request.IncludeModal,
            projectId: owner?.Id ?? string.Empty,
            onProgress: msg => UpdateSolverProgress(task, msg));
        var guiNote = OpenGuiAfterSolve(request.AutoOpenAnsysGuiAfterSolve, report, task);

        var (contourAttachments, dispRelPath, stressRelPath, modalRelPath, fatigueRelPath, modal2RelPath, modal3RelPath, shellArchRelPath, walkwayLc7RelPath) = ArchiveVerificationContours(report);

        if (report.Succeeded)
        {
            if (_llmService.IsLiveLlmAvailable)
            {
                UpdateTaskProgress(task, report.IsFromCache
                    ? "已读取历史实算，正在由 ChatGPT 复核云图与工况数据…"
                    : $"本机 ANSYS 实算已完成（{report.ElapsedMs / 1000.0:0.0} s），正在由大模型结合多工况数据与 3D 云图深度反思...");
                var reflection = await LlmDesignAgentService.ReflectOnSimulationAsync(
                    _llmService,
                    report,
                    userGoal: input,
                    contourAttachments: contourAttachments,
                    cancellationToken: task.Cancellation.Token,
                    onProgress: msg => UpdateTaskProgress(task, msg));
                if (reflection.Succeeded && reflection.Diagnosis is not null)
                {
                    report = report with { AutoDiagnosis = reflection.Diagnosis };
                    SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");
                    AppendLogForTask(task, $"[LLM Reflection] Succeeded=True; Source={reflection.Diagnosis.DiagnosisSource}; Converged={reflection.Converged}; HasNextTarget={reflection.Diagnosis.SuggestedNextTarget is not null}");
                }
                else
                {
                    report = report with
                    {
                        AutoDiagnosis = new PostSolveDiagnosisResult(
                            $"云端大模型本轮反思未完成（{reflection.ErrorMessage}），以上数据均为本机 ANSYS 18.0 真实求解结果。",
                            null, null, null, "云端大模型暂不可达")
                    };
                    AppendLogForTask(task, $"[LLM Reflection] Failed={reflection.ErrorMessage}");
                }
            }
            else if (!isOfflineMockMode)
            {
                report = report with
                {
                    AutoDiagnosis = new PostSolveDiagnosisResult(
                        "当前未连接云端大模型（未检测到 API Key），以上仅展示本机 ANSYS 18.0 真实物理校核数据。点击右上角 **「🔑 配置 Key」** 连接 ChatGPT 后，将自动启用大模型多模态云图反思与自主多轮寻优。",
                        null, null, null, "本地物理校核（云端未连接）")
                };
            }
        }

        var receiptMarkdown = report.ToChatReceiptMarkdown() + guiNote;
        string? replayPrompt = null;
        if (!string.IsNullOrWhiteSpace(llmSynthesisHeader) && report.Succeeded)
        {
            var firstNewline = receiptMarkdown.IndexOf('\n');
            receiptMarkdown = firstNewline > 0
                ? receiptMarkdown.Insert(firstNewline + 1, "\n" + llmSynthesisHeader + "\n")
                : llmSynthesisHeader + "\n\n" + receiptMarkdown;
        }
        if (report.Succeeded)
        {
            if (ActiveProject?.Id == owner?.Id) _lastVerifiedFiveDomainReport = report;
            if (owner is { } activeProj)
            {
                var record = report.ToPersistedRecord(dispRelPath, stressRelPath, modalRelPath, fatigueRelPath, modal2RelPath, modal3RelPath, shellArchRelPath, walkwayLc7RelPath);
                activeProj.FiveDomainSimulations.Add(record);
                if (report.IsFromCache)
                {
                    record.CacheReceiptId = Guid.NewGuid().ToString("N")[..12];
                    replayPrompt = $"{ForceRunPrompt} · 回执 #{record.CacheReceiptId}";
                }
                else activeProj.Metrics.VerifiedApdlRuns++;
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
        if (replayPrompt is not null)
            simActionsList.Add(new ChatSuggestedAction("🔄 " + ForceRunPrompt, replayPrompt, "Sim"));
        if (report.Succeeded)
        {
            if (report.CompliancePassed)
            {
                simActionsList.Add(new ChatSuggestedAction("🔧 预演同步改模到 SolidWorks", "应用刚复核的方案到模型", "Cad"));
            }
            if (report.AutoDiagnosis?.SuggestedNextTarget is not null && !string.IsNullOrWhiteSpace(report.AutoDiagnosis.SuggestedNextActionLabel))
            {
                var isLlmDiag = report.AutoDiagnosis.DiagnosisSource.Contains("大模型", StringComparison.Ordinal) ||
                                report.AutoDiagnosis.DiagnosisSource.Contains("LLM", StringComparison.OrdinalIgnoreCase);
                var prompt = isLlmDiag
                    ? (!report.CompliancePassed ? "一键实算大模型合规修正方案" : "一键实算大模型推荐的下一轮参数")
                    : !report.CompliancePassed
                        ? "一键实算自动修正方案"
                        : report.AutoDiagnosis.SuggestedNextActionLabel.Contains("铝", StringComparison.Ordinal)
                            ? "一键实算 5 mm 铝板深度减重"
                            : "一键实算下一轮减重建议";
                simActionsList.Add(new ChatSuggestedAction(report.AutoDiagnosis.SuggestedNextActionLabel, prompt, "Sim"));
            }
            if (_llmService.IsLiveLlmAvailable)
            {
                simActionsList.Add(new ChatSuggestedAction("🤖 让大模型自主多轮实算寻优（最多3轮）", "让大模型基于当前结果自主多轮实算寻优（最多3轮）", "Sim"));
            }
            if (!request.IncludeModal)
            {
                simActionsList.Add(new ChatSuggestedAction("〰️ 补充 12 阶预应力模态 + 疲劳全套实算", "用本地 ANSYS 对当前模型做强度刚度、前12阶预应力模态与 E4 疲劳全套实算", "Sim"));
            }
            if (!string.IsNullOrWhiteSpace(report.DbFilePath) || AnsysGuiDbLauncherOverride is not null)
            {
                simActionsList.Add(new ChatSuggestedAction("🖥️ 在 ANSYS GUI 中打开 3D 结果", "在 ANSYS GUI 中打开结果", "Explore"));
            }
            if (report.CompliancePassed)
            {
                simActionsList.Add(new ChatSuggestedAction("🔒 确认定型并发布交付包", "确认最终定型并发布交付包", "Explore"));
            }
            simActionsList.Add(new ChatSuggestedAction("📄 导出当前方案完整 APDL 命令流", "导出当前方案完整 APDL 命令流", "Explore"));
        }

        var hasLlmSynthesis = !string.IsNullOrWhiteSpace(llmSynthesisHeader);
        var hasLlmReflection = report.AutoDiagnosis?.DiagnosisSource is { } diagSrc &&
                               (diagSrc.Contains("大模型", StringComparison.Ordinal) ||
                                diagSrc.Contains("LLM", StringComparison.OrdinalIgnoreCase));
        var (simBadgeText, simSourceKind) = (hasLlmSynthesis, hasLlmReflection) switch
        {
            (true, true) => ("🤖 大模型拟参 + 云图反思 + ANSYS 实算", "LlmAgent"),
            (true, false) => ("🤖 大模型拟参 + ANSYS 实算", "LlmAgent"),
            (false, true) => ("🤖 大模型看图反思 + ANSYS 实算", "LlmAgent"),
            _ => ("⚙️ 本机 ANSYS 求解引擎", "LocalEngine")
        };

        if (report.IsFromCache)
            simBadgeText = simSourceKind == "LlmAgent" ? "ChatGPT · 历史实算复核" : "ANSYS · 历史实算缓存";

        AddAssistantMessageForTask(
            task,
            receiptMarkdown,
            suggestedActions: simActionsList.Count > 0 ? simActionsList : null,
            attachedImages: contourAttachments.Count > 0 ? contourAttachments : null,
            sourceBadgeText: simBadgeText,
            sourceKind: simSourceKind);
        _memoryStore.RecordActionTurn(
            input,
            receiptMarkdown,
            "verify_five_domain_apdl",
            report.Succeeded
                ? $"{(report.IsFromCache ? "复用历史" : "完成")} {report.SchemeLabel} 本地 ANSYS 实算复核（总重 {report.MassTotalKg:0.0} kg，LC1 {report.Lc1StressMpa:0.0} MPa / {report.Lc1DeflectionMm:0.00} mm，{(report.CompliancePassed ? "合规通过" : "存在红线告警")}）"
                : $"本地 ANSYS 实算复核未完成：{report.SchemeLabel}",
            report.Succeeded && report.CompliancePassed,
            ConversationTurnKind.SimulationAction);
        if (IsTaskActiveOnUi(task))
        {
            StatusMessage = report.IsFromCache
                ? $"已复用 {report.SchemeLabel} 的历史实算结果，本轮未启动求解器。"
                : report.Succeeded
                ? $"已完成 {report.SchemeLabel} 的本地 ANSYS 实算复核（{report.ElapsedMs / 1000.0:0.0} s）。{report.ArchiveNote}"
                : "本地 ANSYS 实算复核未完成。";
            PersistActiveConversationSnapshot(input);
            RefreshWelcomeDashboard();
        }
    }

    private (List<ChatImageAttachment> Attachments, string? DispRel, string? StressRel, string? ModalRel, string? FatigueRel, string? Modal2Rel, string? Modal3Rel, string? ShellArchRel, string? WalkwayLc7Rel) ArchiveVerificationContours(
        FiveDomainVerificationReport report)
    {
        var list = new List<ChatImageAttachment>();
        string? dispRel = null;
        string? stressRel = null;
        string? modalRel = null;
        string? fatigueRel = null;
        string? modal2Rel = null;
        string? modal3Rel = null;
        string? shellArchRel = null;
        string? walkwayLc7Rel = null;

        if (!report.Succeeded)
        {
            return (list, dispRel, stressRel, modalRel, fatigueRel, modal2Rel, modal3Rel, shellArchRel, walkwayLc7Rel);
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
                att.StartedAt = report.StartedAt;
                att.CompletedAt = report.CompletedAt;
                att.IsFromCache = report.IsFromCache;
                att.OriginalRunTimestamp = report.OriginalRunTimestamp;
                // MAPDL opens the PNG at plot time and may finish writing it several seconds later.
                // A copied historical file can have a new creation date, so bound it to the original run.
                var created = File.GetCreationTimeUtc(sourcePath);
                var stamp = report.CompletedAt is { } end && created > end.UtcDateTime
                    ? File.GetLastWriteTimeUtc(sourcePath) : created;
                att.CapturedAt = (report.CompletedAt is null || stamp <= report.CompletedAt.Value.UtcDateTime) &&
                                 (report.StartedAt is null || stamp >= report.StartedAt.Value.UtcDateTime)
                    ? stamp : report.OriginalRunTimestamp ?? report.CompletedAt;
                return att;
            }
            catch
            {
                return null;
            }
        }

        var dispAtt = TryArchiveOne(report.ContourDisplacementSourcePath, report.DisplacementCaption());
        if (dispAtt is not null) { list.Add(dispAtt); dispRel = dispAtt.RelativePath; }

        var stressAtt = TryArchiveOne(report.ContourStressSourcePath, report.StressCaption());
        if (stressAtt is not null) { list.Add(stressAtt); stressRel = stressAtt.RelativePath; }

        if (!string.IsNullOrWhiteSpace(report.ContourFatigueSourcePath))
        {
            var fatTitle = report.PlotFatigueSeqvMaxMpa is { } peak
                ? $"LC5_疲劳工况3D等效应力云图（峰值{peak:0.00}MPa）.png"
                : "LC5_疲劳工况3D等效应力云图.png";
            var fatAtt = TryArchiveOne(report.ContourFatigueSourcePath, fatTitle);
            if (fatAtt is not null) { list.Add(fatAtt); fatigueRel = fatAtt.RelativePath; }
        }

        if (report.ModalFrequenciesHz is { Count: > 0 } && !string.IsNullOrWhiteSpace(report.ContourModalSourcePath))
        {
            var modalAtt = TryArchiveOne(report.ContourModalSourcePath, $"第1阶模态3D振型云图（{report.ModalFrequenciesHz[0]:0.00}Hz）.png");
            if (modalAtt is not null) { list.Add(modalAtt); modalRel = modalAtt.RelativePath; }
        }

        if (report.ModalFrequenciesHz is { Count: > 1 } && !string.IsNullOrWhiteSpace(report.ContourModal2SourcePath))
        {
            var modal2Att = TryArchiveOne(report.ContourModal2SourcePath, $"第2阶模态3D振型云图（{report.ModalFrequenciesHz[1]:0.00}Hz）.png");
            if (modal2Att is not null) { list.Add(modal2Att); modal2Rel = modal2Att.RelativePath; }
        }

        if (report.ModalFrequenciesHz is { Count: > 2 } && !string.IsNullOrWhiteSpace(report.ContourModal3SourcePath))
        {
            var modal3Att = TryArchiveOne(report.ContourModal3SourcePath, $"第3阶模态3D振型云图（{report.ModalFrequenciesHz[2]:0.00}Hz）.png");
            if (modal3Att is not null) { list.Add(modal3Att); modal3Rel = modal3Att.RelativePath; }
        }

        if (!string.IsNullOrWhiteSpace(report.ContourShellArchSourcePath))
        {
            var archAtt = TryArchiveOne(report.ContourShellArchSourcePath, "全车梁-壳一体29块走道板3D网格图.png");
            if (archAtt is not null) { list.Add(archAtt); shellArchRel = archAtt.RelativePath; }
        }

        if (!string.IsNullOrWhiteSpace(report.ContourShellMidZoomSourcePath))
        {
            var midZoomAtt = TryArchiveOne(report.ContourShellMidZoomSourcePath, "中跨走道板与斜梯踏步3D网格放大图.png");
            if (midZoomAtt is not null) { list.Add(midZoomAtt); }
        }

        if (!string.IsNullOrWhiteSpace(report.ContourShellHatchZoomSourcePath))
        {
            var hatchZoomAtt = TryArchiveOne(report.ContourShellHatchZoomSourcePath, "端塔顶P16检修口平台3D网格放大图.png");
            if (hatchZoomAtt is not null) { list.Add(hatchZoomAtt); }
        }

        if (!string.IsNullOrWhiteSpace(report.ContourWalkwayLc7SourcePath))
        {
            var standKn = (report.TargetParameters.StandingLoadN > 100.0 ? report.TargetParameters.StandingLoadN : 3500.0) / 1000.0;
            var lc7Title = report.PlotLc7SeqvMaxMpa is { } peak
                ? $"LC7_走道板{standKn:0.#}kN踩踏3D应力云图（峰值{peak:0.00}MPa）.png"
                : $"LC7_走道板{standKn:0.#}kN踩踏3D应力云图.png";
            var lc7Att = TryArchiveOne(report.ContourWalkwayLc7SourcePath, lc7Title);
            if (lc7Att is not null) { list.Add(lc7Att); walkwayLc7Rel = lc7Att.RelativePath; }
        }

        return (list, dispRel, stressRel, modalRel, fatigueRel, modal2Rel, modal3Rel, shellArchRel, walkwayLc7Rel);
    }

    // =========================================================================
    // Phase 1: Per-Domain Material Presets, AI Out-of-Catalog Lookup & Freeze/Release Gate
    // =========================================================================
    private async Task<bool> TryHandleMaterialAndReleaseCommandsAsync(string input, ActiveConversationTask task)
    {
        if (ActiveProject is null)
        {
            return false;
        }

        // 0. Pending AI-retrieved custom material confirmation / cancellation
        if (_pendingCustomMaterialDraft is { Succeeded: true, Material: not null } pendingMat)
        {
            var norm = input.Trim();
            if (norm.Contains("取消新材料", StringComparison.Ordinal) ||
                norm.Contains("取消入库", StringComparison.Ordinal) ||
                string.Equals(norm, "取消", StringComparison.Ordinal))
            {
                _pendingCustomMaterialDraft = null;
                var cancelReply = $"已取消将 `{pendingMat.Material.Code}` 加入本机自定义材料库，当前项目材料配置未作修改。";
                AddAssistantMessageForTask(task, cancelReply);
                if (IsTaskActiveOnUi(task)) PersistActiveConversationSnapshot(input);
                return true;
            }

            if (norm.Contains("确认保存并应用新材料", StringComparison.Ordinal) ||
                norm.Contains("确认入库", StringComparison.Ordinal) ||
                norm.Contains("确认保存新材料", StringComparison.Ordinal))
            {
                _pendingCustomMaterialDraft = null;
                var savedMat = pendingMat.Material;
                VehicleMaterialCatalogService.SaveCustomMaterial(savedMat);
                RefreshMaterialOptionLists();

                if (string.Equals(pendingMat.TargetZone, "CatalogOnly", StringComparison.OrdinalIgnoreCase) || !pendingMat.CanApplyToRequestedZone)
                {
                    var saveOnlyReply = $"### ✅ 已将新材料 `{savedMat.Code}` 永久写入本机自定义材料库\n\n- **牌号**：{savedMat.DisplayName}（{savedMat.StandardRef}）\n- **核心参数**：E = {savedMat.ElasticModulusMpa:0} MPa，ρ = {savedMat.DensityKgPerM3:0} kg/m³，组合 A/B/C 许用 **{savedMat.AllowableComboAMpa:0.0} / {savedMat.AllowableComboBMpa:0.0} / {savedMat.AllowableComboCMpa:0.0} MPa**\n- 现已同步出现在顶部 **「🧪 选材」** 下拉菜单中，您可随时点选或通过对话调用。";
                    AddAssistantMessageForTask(task, saveOnlyReply, suggestedActions: BuildMaterialPresetSuggestedActions());
                    if (IsTaskActiveOnUi(task))
                    {
                        StatusMessage = $"已将新材料 {savedMat.Code} 永久保存至本机材料库。";
                        PersistActiveConversationSnapshot(input);
                    }
                    return true;
                }

                var parsedApply = new ParsedMaterialSwitchCommand(
                    IsQueryOnly: false,
                    PresetId: null,
                    TrussMaterialCode: string.Equals(pendingMat.TargetZone, "Truss", StringComparison.OrdinalIgnoreCase) ? savedMat.Code : null,
                    PortalMaterialCode: string.Equals(pendingMat.TargetZone, "Portal", StringComparison.OrdinalIgnoreCase) ? savedMat.Code : null,
                    GuardrailMaterialCode: string.Equals(pendingMat.TargetZone, "Guardrail", StringComparison.OrdinalIgnoreCase)
                        ? savedMat.Code
                        : (string.Equals(pendingMat.TargetZone, "Truss", StringComparison.OrdinalIgnoreCase) ? savedMat.Code : null),
                    PlateMaterialCode: string.Equals(pendingMat.TargetZone, "WalkwayPlate", StringComparison.OrdinalIgnoreCase) ? savedMat.Code : null,
                    SummaryDescription: $"入库并应用 AI 检索新材料 `{savedMat.Code}` → {LlmMaterialLookupService.TranslateZoneName(pendingMat.TargetZone)}");

                ApplyMaterialSwitchToProject(ActiveProject, parsedApply, out var applyReply, out var applyActions);
                var combinedReply = $"✅ 已将 **`{savedMat.Code}`** 永久保存至本机自定义材料库（下拉菜单已实时同步）！\n\n{applyReply}";
                AddAssistantMessageForTask(task, combinedReply, suggestedActions: applyActions.Count > 0 ? applyActions : null);
                _memoryStore.RecordActionTurn(
                    input,
                    combinedReply,
                    "save_custom_material",
                    $"确认入库并应用自定义材料 {savedMat.Code}",
                    succeeded: true,
                    ConversationTurnKind.SimulationAction);
                if (IsTaskActiveOnUi(task))
                {
                    PersistActiveConversationSnapshot(input);
                }
                return true;
            }
        }

        // 1. Explicit Freeze & Release Gate command (Task 4 async + 2D drawings toggle + graceful degradation)
        if (Services.Project.DesignReleaseGateService.IsReleaseCommand(input, out _))
        {
            bool? explicitExport2D = Services.Project.DesignReleaseGateService.TryResolveExplicit2DToggleInCommand(input, out var exp2D)
                ? exp2D
                : null;
            var (releaseReply, releaseActions, relResult) = await ExecuteFreezeAndReleaseCoreAsync(ActiveProject, explicitExport2D, task);
            AddAssistantMessageForTask(task, releaseReply, suggestedActions: releaseActions.Count > 0 ? releaseActions : null);
            _memoryStore.RecordActionTurn(
                input,
                releaseReply,
                "freeze_and_release",
                relResult.Succeeded
                    ? $"定型发布成功：{ActiveProject.FrozenVersionTag}（2D状态：{relResult.ReleaseRecord?.Cad2DStatus}）"
                    : "定型发布闸门拦截，待补跑同源实算",
                relResult.Succeeded,
                ConversationTurnKind.SimulationAction);
            if (IsTaskActiveOnUi(task))
            {
                PersistActiveConversationSnapshot(input);
            }
            return true;
        }

        // 1.2 Standalone 2D Production Drawings supplement / re-export for an existing released milestone
        if (Services.Project.DesignReleaseGateService.IsSupplement2DDrawingsCommand(input, out var targetReleaseTag))
        {
            var (suppReply, suppActions, suppResult) = await ExecuteSupplement2DDrawingsCoreAsync(ActiveProject, targetReleaseTag, task);
            AddAssistantMessageForTask(task, suppReply, suggestedActions: suppActions.Count > 0 ? suppActions : null);
            _memoryStore.RecordActionTurn(
                input,
                suppReply,
                "supplement_2d_drawings",
                suppResult.Succeeded
                    ? $"补打 2D 生产图成功：{suppResult.ReleaseRecord?.VersionTag}-{suppResult.ReleaseRecord?.ReleaseTag}"
                    : (suppResult.IsEnvironmentDegraded ? "无 AutoCAD 环境自动降级预生成脚本" : "2D 生产图补打未完成"),
                suppResult.Succeeded || suppResult.IsEnvironmentDegraded,
                ConversationTurnKind.CadAction);
            if (IsTaskActiveOnUi(task))
            {
                PersistActiveConversationSnapshot(input);
            }
            return true;
        }

        // 1.3 Quick-open latest 2D binder PDF or release folder from suggested action pills
        var trimmedQuick = input.Trim();
        if (string.Equals(trimmedQuick, "打开最新2D生产图合订本PDF", StringComparison.OrdinalIgnoreCase))
        {
            OpenRelease2DBinderCommand.Execute(null);
            var latestItem = ActiveReleaseHistory.FirstOrDefault();
            var openMsg = latestItem?.CanOpen2DBinder == true
                ? $"已为您调用系统阅读器打开 `{latestItem.MilestoneHeaderText}` 的全套 **{latestItem.Record.Cad2DSheetPdfCount} 页 A3 矢量生产图合订本**：`{Path.GetFileName(latestItem.BinderPdfFullPath)}`。"
                : "当前最新定型包尚未生成 2D 矢量合订本 PDF，请先点击下方「独立补打 14 张 2D 生产图」。";
            AddAssistantMessageForTask(task, openMsg, suggestedActions: BuildPostReleaseSuggestedActions(latestItem?.Record));
            if (IsTaskActiveOnUi(task)) PersistActiveConversationSnapshot(input);
            return true;
        }

        if (string.Equals(trimmedQuick, "打开最新正式交付包目录", StringComparison.OrdinalIgnoreCase))
        {
            OpenReleaseFolderCommand.Execute(null);
            var latestItem = ActiveReleaseHistory.FirstOrDefault();
            var openDirMsg = latestItem is not null
                ? $"已在资源管理器打开正式交付包目录：`reports/{latestItem.Record.ReleaseFolderName}`。"
                : "当前项目尚无已发布的正式交付包目录。";
            AddAssistantMessageForTask(task, openDirMsg, suggestedActions: BuildPostReleaseSuggestedActions(latestItem?.Record));
            if (IsTaskActiveOnUi(task)) PersistActiveConversationSnapshot(input);
            return true;
        }

        // 1.5 SolidWorks 3D Material Writeback & Assembly Mass/CoM Sync
        if (SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand(input))
        {
            await ExecuteSolidWorksMaterialSyncCoreAsync(input, task);
            return true;
        }

        // 2. Per-domain material catalog query or built-in/custom switch command
        if (VehicleMaterialCatalogService.TryParseMaterialCommand(input, out var matCmd) && matCmd is not null)
        {
            if (matCmd.IsQueryOnly)
            {
                var state = ActiveProject.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
                var overview = VehicleMaterialCatalogService.BuildMaterialCatalogOverviewMarkdown(state);
                var actions = BuildMaterialPresetSuggestedActions();
                AddAssistantMessageForTask(task, overview, suggestedActions: actions, sourceBadgeText: "⚙️ 本机材料库", sourceKind: "LocalEngine");
                _memoryStore.RecordActionTurn(
                    input,
                    overview,
                    "query_material_catalog",
                    "展示分部位可选材料库与 3 套整车预设",
                    succeeded: true,
                    ConversationTurnKind.SimulationAction);
                if (IsTaskActiveOnUi(task))
                {
                    PersistActiveConversationSnapshot(input);
                }
                return true;
            }

            var applied = ApplyMaterialSwitchToProject(ActiveProject, matCmd, out var switchReply, out var switchActions);
            AddAssistantMessageForTask(
                task,
                switchReply,
                suggestedActions: switchActions.Count > 0 ? switchActions : null,
                sourceBadgeText: applied ? "⚙️ 本机工程引擎" : "⚙️ 本机工程护栏",
                sourceKind: "LocalEngine");
            _memoryStore.RecordActionTurn(
                input,
                switchReply,
                "switch_vehicle_material",
                applied ? $"已更新分部位材料：{matCmd.SummaryDescription}" : $"材料切换被护栏拦截：{matCmd.SummaryDescription}",
                applied,
                ConversationTurnKind.SimulationAction);
            if (IsTaskActiveOnUi(task))
            {
                PersistActiveConversationSnapshot(input);
            }
            return true;
        }

        // 3. Out-of-catalog new material -> LLM auto-lookup + deterministic formula verification + confirmation card
        if (VehicleMaterialCatalogService.TryParseUnknownMaterialRequest(input, out var unknownReq) && unknownReq is not null)
        {
            await ExecuteAiMaterialLookupCoreAsync(unknownReq.RequestedGrade, unknownReq.TargetZone, input, task);
            return true;
        }

        return false;
    }

    private async Task ExecuteAiMaterialLookupCoreAsync(
        string requestedGrade,
        string targetZone,
        string originalInput,
        ActiveConversationTask? task)
    {
        if (ActiveProject is null) return;
        var state = ActiveProject.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        if (task is not null)
        {
            UpdateTaskProgress(task, $"🔍 正在调用大模型检索库外材料 `{requestedGrade}` 物理参数并用国标公式确定性复核...");
        }
        else
        {
            StatusMessage = $"正在检索新材料 {requestedGrade} 并执行确定性公式校核...";
        }

        var ct = task?.Cancellation.Token ?? CancellationToken.None;
        var draft = await LlmMaterialLookupService.LookupAndVerifyAsync(_llmService, requestedGrade, targetZone, state, ct);
        var actions = new List<ChatSuggestedAction>();
        if (draft.Succeeded && draft.Material is not null)
        {
            _pendingCustomMaterialDraft = draft;
            if (draft.CanApplyToRequestedZone)
            {
                var label = string.Equals(draft.TargetZone, "CatalogOnly", StringComparison.OrdinalIgnoreCase)
                    ? $"✅ 确认参数无误，永久保存 {draft.Material.Code} 到材料库"
                    : $"✅ 确认入库并应用 {draft.Material.Code} 到{LlmMaterialLookupService.TranslateZoneName(draft.TargetZone)}";
                actions.Add(new ChatSuggestedAction(label, "确认保存并应用新材料", "Cad"));
            }
            actions.Add(new ChatSuggestedAction("❌ 取消入库", "取消新材料入库", "Explore"));
        }
        else
        {
            _pendingCustomMaterialDraft = null;
            actions.AddRange(BuildMaterialPresetSuggestedActions());
        }

        var lookupBadge = _llmService.IsLiveLlmAvailable ? "🧠 大模型检索 + 国标公式核验" : "⚙️ 本机工程引擎";
        var lookupKind = _llmService.IsLiveLlmAvailable ? "Llm" : "LocalEngine";
        if (task is not null)
        {
            AddAssistantMessageForTask(task, draft.ConfirmationMarkdown, suggestedActions: actions, sourceBadgeText: lookupBadge, sourceKind: lookupKind);
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = draft.Succeeded ? $"已完成新材料 {draft.Material?.Code} 检索与复核，等待工程师确认入库。" : $"未完成新材料 {requestedGrade} 检索。";
                PersistActiveConversationSnapshot(originalInput);
            }
        }
        else
        {
            AddAssistantMessage(draft.ConfirmationMarkdown, suggestedActions: actions, sourceBadgeText: lookupBadge, sourceKind: lookupKind);
            StatusMessage = draft.Succeeded ? $"已完成新材料 {draft.Material?.Code} 检索与复核，请在对话中确认入库。" : $"未完成新材料 {requestedGrade} 检索。";
            PersistActiveConversationSnapshot();
        }
        _memoryStore.RecordActionTurn(
            originalInput,
            draft.ConfirmationMarkdown,
            "ai_lookup_custom_material",
            draft.Succeeded ? $"AI 检索新材料 {draft.Material?.Code}（待工程师确认入库）" : $"AI 检索新材料 {requestedGrade} 未通过或离线",
            draft.Succeeded && draft.CanApplyToRequestedZone,
            ConversationTurnKind.SimulationAction);
    }

    private static IReadOnlyList<ChatSuggestedAction> BuildMaterialPresetSuggestedActions() =>
    [
        new ChatSuggestedAction("全钢重载标准版（Q355B）", "切换为全钢标准版预设", "Explore"),
        new ChatSuggestedAction("钢架 + 5052 铝板轻量化版", "切换为钢桁架+铝走道板预设", "Explore"),
        new ChatSuggestedAction("全铝桁架 + 钢门架超轻版（6061-T6）", "切换为全铝桁架+钢门架超轻版预设", "Explore"),
        new ChatSuggestedAction("🔬 四维全套实算当前材料方案", "用本地 ANSYS 对当前材料方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算", "Sim")
    ];

    private bool ApplyMaterialSwitchToProject(
        DesignProjectRecord project,
        ParsedMaterialSwitchCommand parsed,
        out string replyMarkdown,
        out IReadOnlyList<ChatSuggestedAction> actions)
    {
        project.FiveDomainState ??= FiveDomainStateRecord.CreateBaseline();
        var state = project.FiveDomainState;

        var nextTruss = parsed.TrussMaterialCode ?? state.TrussMaterialCode;
        var nextPortal = parsed.PortalMaterialCode ?? state.PortalMaterialCode;
        var nextGuard = parsed.GuardrailMaterialCode ?? state.GuardrailMaterialCode;
        var nextPlate = parsed.PlateMaterialCode ?? state.EffectivePlateMaterialCode;
        if (HasCurrentSectionConversation && ReferenceEquals(project, ActiveProject))
        {
            var section = SectionMaterials();
            if (_csHardLocks.Contains("plate_material") && nextPlate != section.EffectivePlateMaterialCode ||
                _csHardLocks.Contains("truss_material") && nextTruss != section.TrussMaterialCode ||
                _csHardLocks.Contains("portal_material") && nextPortal != section.PortalMaterialCode ||
                _csHardLocks.Contains("guardrail_material") && nextGuard != section.GuardrailMaterialCode ||
                _csDecisionMemory.PermittedPlates is { Length: > 0 } allowed && !allowed.Contains(nextPlate, StringComparer.OrdinalIgnoreCase) ||
                _csHardLocks.Contains("plate_thickness") && VehicleMaterialCatalogService.TryGetMaterial(nextPlate, out var lockedPlate) &&
                    lockedPlate is not null && Math.Min(section.PlateMidT, section.PlateIncT) < lockedPlate.MinWalkwayPlateMm)
            {
                replyMarkdown = StatusMessage = "材料选择与当前断面的锁定条件冲突，已保留原方案。";
                actions = [];
                return false;
            }
        }

        var val = VehicleMaterialCatalogService.ValidateAndResolveLimits(nextTruss, nextPortal, nextGuard, nextPlate);
        if (!val.IsValid)
        {
            var errSb = new StringBuilder();
            errSb.AppendLine("### 🛡️ 分部位选材工程护栏拦截");
            errSb.AppendLine();
            errSb.AppendLine($"您请求的切换（{parsed.SummaryDescription}）未通过规范与焊接工艺相容性核验，**当前项目材料未改动**：");
            foreach (var err in val.Errors)
            {
                errSb.AppendLine($"- ❌ {err}");
            }
            errSb.AppendLine();
            errSb.Append("请直接点击下方 3 套合法整车材料预设，或修正冲突部位后再切换。");
            replyMarkdown = errSb.ToString();
            actions = BuildMaterialPresetSuggestedActions();
            StatusMessage = "分部位材料切换已被工程护栏拦截。";
            return false;
        }

        var plateSpec = VehicleMaterialCatalogService.GetMaterial(nextPlate, "Q355B");
        var trussSpec = VehicleMaterialCatalogService.GetMaterial(nextTruss, "Q355B");
        var preset = parsed.PresetId is not null ? VehicleMaterialCatalogService.GetPreset(parsed.PresetId) : null;

        state.TrussMaterialCode = trussSpec.Code;
        state.PortalMaterialCode = VehicleMaterialCatalogService.GetMaterial(nextPortal, "Q355B").Code;
        state.GuardrailMaterialCode = VehicleMaterialCatalogService.GetMaterial(nextGuard, trussSpec.Code).Code;
        state.PlateMaterialCode = plateSpec.Code;
        state.PlateMatRatio = plateSpec.DensityRatioVsSteel;
        _lastCrossSectionApdl = null;
        if (project.CrossSectionDesign is { } prior)
        {
            prior.ApdlVerified = false;
            prior.ApdlOverallPass = false;
            prior.ApdlWorkdir = string.Empty;
            prior.CadAcceptanceStatusText = "材料变更，待核对装配材料及质量";
        }
        state.MaterialPresetId = VehicleMaterialCatalogService.InferPresetId(
            state.TrussMaterialCode, state.PortalMaterialCode, state.GuardrailMaterialCode, state.PlateMaterialCode);

        var recommendedPlate = Math.Max(plateSpec.MinWalkwayPlateMm, preset?.RecommendedPlateThicknessMm ?? 0m);
        var thicknessReview = Math.Min(state.PlateMidT, state.PlateIncT) < recommendedPlate;

        state.Source = $"分部位材料配置（{parsed.SummaryDescription}）";
        state.UpdatedAt = DateTime.Now;

        var wasFrozen = project.IsFrozen;
        project.DesignStage = "Exploring";
        project.UpdatedAt = DateTime.Now;
        _projectStore.SaveProject(project);
        RefreshProjectHudProperties();
        NotifyParameterWorkbenchChanged();
        RebuildProjectSidebarItems();

        var deflRule = trussSpec.IsAluminum ? "JT/T 1430 表 3 铝合金桁架 L'/250" : "JT/T 1430 表 3 钢桁架 L'/400";
        var sb = new StringBuilder();
        sb.AppendLine($"### 🧪 已更新整车分部位材料配置 · {project.Name}（{project.VersionTag}）");
        sb.AppendLine();
        sb.AppendLine($"- **生效配置**：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(state)}");
        sb.AppendLine($"- **主桁架材料卡（APDL MAT,1）**：`{trussSpec.Code}`（E = {trussSpec.ElasticModulusMpa:0} MPa，ρ = {trussSpec.DensityKgPerM3:0} kg/m³，组合 A/B/C 许用 **{trussSpec.AllowableComboAMpa:0.0} / {trussSpec.AllowableComboBMpa:0.0} / {trussSpec.AllowableComboCMpa:0.0} MPa**）");
        sb.AppendLine($"- **自动切换挠度红线**：纯活载悬臂 ≤ **{val.CantileverLiveDeflectionLimitMm:0.00} mm**（{deflRule}），满载总挠度 ≤ **{val.CantileverTotalDeflectionLimitMm:0.00} mm**，跨中 ≤ **{val.MidspanLiveDeflectionLimitMm:0.00} mm**");
        if (thicknessReview)
            sb.AppendLine($"- 当前中跨板 {state.PlateMidT:0.##} mm、踏步板 {state.PlateIncT:0.##} mm。材料与预设建议厚度为 {recommendedPlate:0.##} mm，请核对板厚并进行局部踩踏校核。");
        foreach (var adv in val.EngineeringAdvisories)
        {
            sb.AppendLine($"- **工程工艺提醒**：{adv}");
        }
        if (wasFrozen)
        {
            sb.AppendLine("- **阶段状态更新**：因材料方案发生变更，项目已自动切回「探索优化中」草稿态（历史已定型发布包保持只读留档）；完成新一轮 ANSYS 实算后可再次定型发布。");
        }
        sb.AppendLine();
        sb.Append("探索优化期不会自动生成计算说明书；请先点击下方按钮用本机 ANSYS 实算当前材料方案，确认最终定型后再一键发布正式交付包。");

        replyMarkdown = sb.ToString();
        actions =
        [
            new ChatSuggestedAction("🧠 让大模型分析当前材料的最优结构方案", "结合当前选定的材料和结构，帮我从提载升级、提刚抗风和减重三个角度分析这台检查车有哪些稳妥的优化方案？", "Explore"),
            new ChatSuggestedAction("🤖 大模型自主多轮寻优（ReAct + ANSYS）", "启动大模型自主多轮寻优：结合当前选定材料与结构，在满足全部国标红线前提下自动迭代并调用本机 ANSYS 实算与云图反思，找出综合最优轻量化方案", "Sim"),
            new ChatSuggestedAction("🔬 四维全套实算当前材料方案", "用本地 ANSYS 对当前材料方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算", "Sim"),
            new ChatSuggestedAction("🧊 回写 SolidWorks 三维材质与总重", "同步材料到 SolidWorks 三维模型", "Cad")
        ];
        StatusMessage = $"已更新分部位材料：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(state)}";
        AppendLog($"[Material] {project.Name} -> {VehicleMaterialCatalogService.FormatMaterialProfileCompact(state)}");
        return true;
    }

    private async Task ExecuteSolidWorksMaterialSyncCoreAsync(
        string originalInput,
        ActiveConversationTask? task)
    {
        if (ActiveProject is not { } active)
        {
            return;
        }

        var state = active.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var val = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            state.TrussMaterialCode,
            state.PortalMaterialCode,
            state.GuardrailMaterialCode,
            state.EffectivePlateMaterialCode);
        if (!val.IsValid)
        {
            var blockedMsg = "### 🛡️ SolidWorks 三维材质回写已被工程护栏拦截\n\n" +
                             string.Join("\n", val.Errors.Select(e => $"- ❌ {e}")) +
                             "\n\n请先修正材料组合冲突后再同步至三维模型。";
            if (task is not null)
                AddAssistantMessageForTask(task, blockedMsg, suggestedActions: BuildMaterialPresetSuggestedActions());
            else
                AddAssistantMessage(blockedMsg, suggestedActions: BuildMaterialPresetSuggestedActions());
            StatusMessage = "材料组合未通过规范护栏，未回写 SolidWorks。";
            PersistActiveConversationSnapshot(originalInput);
            return;
        }

        var ct = task?.Cancellation.Token ?? CancellationToken.None;
        _isGeneratingModel = true;
        NotifyTaskIsolationStateChanged();
        try
        {
            void ReportProgress(string msg)
            {
                if (task is not null)
                {
                    AppendLogForTask(task, msg);
                    if (msg.StartsWith("[Progress]", StringComparison.Ordinal))
                    {
                        UpdateTaskProgress(task, msg["[Progress]".Length..].Trim());
                    }
                }
                else
                {
                    AppendLog(msg);
                    if (msg.StartsWith("[Progress]", StringComparison.Ordinal))
                    {
                        StatusMessage = msg["[Progress]".Length..].Trim();
                    }
                }
            }

            ReportProgress("[Progress] 正在确认本项目独立 SolidWorks 工作副本目录...");
            await _workspaceManager.EnsureWorkspaceInitializedAsync(ReportProgress);
            if (!active.IsWorkspaceMaterialized)
            {
                active.IsWorkspaceMaterialized = true;
                _projectStore.SaveProject(active);
            }

            var workingAsm = _workspaceManager.GetWorkingAssemblyPath();
            ReportProgress("[Progress] 正在生成本机国标材料库 (.sldmat) 并回写 SolidWorks 装配体各部位零件材质...");
            var syncResult = await _solidWorksService.SyncAssemblyMaterialsAsync(
                workingAsm,
                state,
                ReportProgress,
                ct);

            if (syncResult.Succeeded)
            {
                _workspaceManager.MarkWorkingModelOpened(
                    workingAsm,
                    _solidWorksService.GetActiveDocumentPath(),
                    ReportProgress);
                active.LastSolidWorksMaterialSync = syncResult.ToPersistedRecord();
                active.UpdatedAt = DateTime.Now;
                _projectStore.SaveProject(active);
            }

            var receipt = syncResult.BuildMarkdownReceipt(active);
            var actions = new List<ChatSuggestedAction>();
            if (syncResult.Succeeded)
            {
                var latestSim = active.FiveDomainSimulations?.LastOrDefault(s => s.Succeeded);
                var simMatched = latestSim is not null &&
                                 Services.Project.DesignReleaseGateService.CompareParameters(state, latestSim.Parameters).Count == 0;
                if (simMatched)
                {
                    actions.Add(new ChatSuggestedAction("🔒 确认定型并发布正式交付包", "确认定型并发布正式交付包", "Explore"));
                }
                actions.Add(new ChatSuggestedAction("🔬 四维全套实算当前材料方案", "用本地 ANSYS 对当前材料方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算", "Sim"));
                actions.Add(new ChatSuggestedAction("🧪 切换其他材料方案", "查看分部位材料库与一键预设", "Explore"));
            }
            else
            {
                actions.Add(new ChatSuggestedAction("🔄 重试 SolidWorks 三维材质回写", "同步材料到 SolidWorks 三维模型", "Cad"));
                actions.Add(new ChatSuggestedAction("打开本项目三维模型", "打开当前模型", "Cad"));
            }

            if (task is not null)
            {
                AddAssistantMessageForTask(task, receipt, suggestedActions: actions, sourceBadgeText: "⚙️ 本机 SolidWorks 引擎", sourceKind: "LocalEngine");
            }
            else
            {
                AddAssistantMessage(receipt, suggestedActions: actions, sourceBadgeText: "⚙️ 本机 SolidWorks 引擎", sourceKind: "LocalEngine");
            }

            _memoryStore.RecordActionTurn(
                originalInput,
                receipt,
                "sync_solidworks_materials",
                syncResult.Succeeded
                    ? $"SolidWorks 材质回写成功：{syncResult.UpdatedPartCount}/{syncResult.TotalUniqueParts}件，实测总重 {syncResult.AssemblyMassKg:0.0} kg"
                    : $"SolidWorks 材质回写失败：{syncResult.FailureReason}",
                syncResult.Succeeded,
                ConversationTurnKind.CadAction);

            if (task is null || IsTaskActiveOnUi(task))
            {
                StatusMessage = syncResult.Succeeded
                    ? $"已完成 SolidWorks 三维材质回写（{syncResult.UpdatedPartCount} 件，实测总重 {syncResult.AssemblyMassKg:0.0} kg）。"
                    : $"SolidWorks 三维材质回写未完成：{syncResult.FailureReason}";
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
                PersistActiveConversationSnapshot(originalInput);
            }
        }
        catch (OperationCanceledException)
        {
            const string cancelMsg = "已取消 SolidWorks 三维零件材质回写操作。";
            if (task is not null)
                AddAssistantMessageForTask(task, cancelMsg, roleDisplay: "系统");
            else
                AddAssistantMessage(cancelMsg);
            StatusMessage = cancelMsg;
            PersistActiveConversationSnapshot(originalInput);
        }
        finally
        {
            _isGeneratingModel = false;
            NotifyTaskIsolationStateChanged();
        }
    }
}
