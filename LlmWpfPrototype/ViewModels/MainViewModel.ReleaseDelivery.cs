using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Cad;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Project;

namespace LlmWpfPrototype.ViewModels;

public sealed class DesignReleaseItemViewModel : ObservableObject
{
    public required DesignReleaseRecord Record { get; init; }

    public required string ReportsRootDirectory { get; init; }

    public string ReleaseTag => Record.ReleaseTag;

    public string MilestoneHeaderText => Record.MilestoneHeaderText;

    public string DocNumber => Record.DocNumber;

    public string SpecAndMaterialText =>
        string.IsNullOrWhiteSpace(Record.MaterialProfileSummary)
            ? Record.ParameterSummary
            : $"{Record.MaterialProfileSummary} · {Record.ParameterSummary}";

    public string ReleaseDirectoryFullPath =>
        Path.Combine(ReportsRootDirectory, Record.ReleaseFolderName);

    public string WordReportFullPath =>
        string.IsNullOrWhiteSpace(Record.WordReportFileName)
            ? string.Empty
            : Path.Combine(ReleaseDirectoryFullPath, Record.WordReportFileName);

    public string BinderPdfFullPath =>
        string.IsNullOrWhiteSpace(Record.Cad2DBinderPdfRelativePath)
            ? string.Empty
            : Path.Combine(
                ReleaseDirectoryFullPath,
                Record.Cad2DBinderPdfRelativePath.Replace('/', Path.DirectorySeparatorChar));

    public bool CanOpen2DBinder =>
        Record.IsCad2DExported &&
        !string.IsNullOrWhiteSpace(BinderPdfFullPath) &&
        File.Exists(BinderPdfFullPath);

    public bool IsCad2DExported => CanOpen2DBinder;

    public string Cad2DBadgeText => CanOpen2DBinder
        ? $"2D已出 ({Record.Cad2DSheetPdfCount}张)"
        : Record.Cad2DBadgeText;

    public string Supplement2DButtonText => CanOpen2DBinder ? "↻ 重出2D图" : "🖨️ 补打2D图纸";

    public string Cad2DSubStatusText
    {
        get
        {
            if (CanOpen2DBinder)
            {
                var wt = Record.Cad2DVehicleSelfWeightKg > 0 ? $" · 2D重算自重 {Record.Cad2DVehicleSelfWeightKg} kg" : string.Empty;
                return $"图号前缀 {Record.DrawingDocPrefix}{wt} · 含 2 份 DWG 与 14 页矢量合订本";
            }

            return !string.IsNullOrWhiteSpace(Record.Cad2DStatusNote)
                ? Record.Cad2DStatusNote
                : "可点击下方「补打2D图纸」按当前归档快照独立生成研究版图纸";
        }
    }
}

public sealed partial class MainViewModel
{
    private bool _isReleasePanelExpanded;
    private bool _isExportingReleaseOr2D;
    private bool _suppressReleaseDraftSave;
    private string _releaseOwnerNameDraft = string.Empty;
    private string _releaseCompanyNameDraft = string.Empty;
    private string _releaseBridgeNameDraft = string.Empty;
    private string _releaseDrawingPrefixDraft = "JC4.2";
    private string _releaseLiveStageStatus = string.Empty;
    private AutoCad2DEnvironmentStatus? _cachedAutoCadEnvStatus;

    /// <summary>
    /// Optional test seam for Task 4 2D AutoCAD batch export isolation without launching accoreconsole.exe.
    /// </summary>
    public Cad2DExportRunnerDelegate? Cad2DDrawingExportRunnerOverride { get; set; }

    /// <summary>
    /// Optional test seam for Task 4 AutoCAD 2D options / environment probe override.
    /// </summary>
    public AutoCad2DExportOptions? Cad2DExportOptionsOverride { get; set; }

    /// <summary>
    /// Optional test seam for verifying "Open 2D Binder PDF / Word / Folder" UI commands without spawning OS shell windows.
    /// </summary>
    public Action<string>? ExternalFileOpenerOverride { get; set; }

    public ObservableCollection<DesignReleaseItemViewModel> ActiveReleaseHistory { get; } = [];

    public RelayCommand ToggleReleasePanelCommand { get; private set; } = null!;
    public RelayCommand OpenReleasePanelCommand { get; private set; } = null!;
    public AsyncRelayCommand<DesignReleaseItemViewModel> SupplementRelease2DDrawingsCommand { get; private set; } = null!;
    public RelayCommand<DesignReleaseItemViewModel> OpenRelease2DBinderCommand { get; private set; } = null!;
    public RelayCommand<DesignReleaseItemViewModel> OpenReleaseWordReportCommand { get; private set; } = null!;
    public RelayCommand<DesignReleaseItemViewModel> OpenReleaseFolderCommand { get; private set; } = null!;

    public bool IsReleasePanelExpanded
    {
        get => _isReleasePanelExpanded;
        set
        {
            if (SetProperty(ref _isReleasePanelExpanded, value) && value)
            {
                if (IsMaterialConfigPanelExpanded)
                {
                    IsMaterialConfigPanelExpanded = false;
                }

                if (IsSideChatPanelExpanded)
                {
                    IsSideChatPanelExpanded = false;
                }
                if (IsParameterWorkbenchExpanded)
                {
                    IsParameterWorkbenchExpanded = false;
                }
                if (IsDatabaseCenterPanelExpanded)
                {
                    IsDatabaseCenterPanelExpanded = false;
                }
                if (IsCrossSectionPanelExpanded)
                {
                    IsCrossSectionPanelExpanded = false;
                }

                RefreshAutoCad2DEnvironmentStatus();
                SyncReleaseDraftFromActiveProject();
                RebuildActiveReleaseHistoryItems();
                NotifyReleaseReadinessChanged();
            }
        }
    }

    public bool IsExportingReleaseOr2D
    {
        get => _isExportingReleaseOr2D;
        private set
        {
            if (SetProperty(ref _isExportingReleaseOr2D, value))
            {
                OnPropertyChanged(nameof(CanTriggerReleaseOrSupplement));
                FreezeAndReleaseProjectCommand?.RaiseCanExecuteChanged();
                SupplementRelease2DDrawingsCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public bool CanTriggerReleaseOrSupplement => HasActiveProject && !IsExportingReleaseOr2D && !IsAssistantBusy;

    public bool AutoExport2DDrawingsOnRelease
    {
        get => ActiveProject?.AutoExport2DDrawingsOnRelease ?? true;
        set
        {
            if (ActiveProject is not { } proj)
            {
                return;
            }

            if (proj.AutoExport2DDrawingsOnRelease == value)
            {
                return;
            }

            proj.AutoExport2DDrawingsOnRelease = value;
            if (!_suppressReleaseDraftSave)
            {
                _projectStore.SaveProject(proj);
            }
            OnPropertyChanged();
            OnPropertyChanged(nameof(ReleasePrimaryActionButtonText));
        }
    }

    public string ReleaseOwnerNameDraft
    {
        get => _releaseOwnerNameDraft;
        set
        {
            if (SetProperty(ref _releaseOwnerNameDraft, value ?? string.Empty) && !_suppressReleaseDraftSave && ActiveProject is { } proj)
            {
                proj.ReleaseOwnerName = _releaseOwnerNameDraft.Trim();
                _projectStore.SaveProject(proj);
            }
        }
    }

    public string ReleaseCompanyNameDraft
    {
        get => _releaseCompanyNameDraft;
        set
        {
            if (SetProperty(ref _releaseCompanyNameDraft, value ?? string.Empty) && !_suppressReleaseDraftSave && ActiveProject is { } proj)
            {
                proj.ReleaseCompanyName = _releaseCompanyNameDraft.Trim();
                _projectStore.SaveProject(proj);
            }
        }
    }

    public string ReleaseLiveStageStatus
    {
        get => _releaseLiveStageStatus;
        private set
        {
            if (SetProperty(ref _releaseLiveStageStatus, value ?? string.Empty))
            {
                OnPropertyChanged(nameof(HasReleaseLiveStageStatus));
            }
        }
    }

    public bool HasReleaseLiveStageStatus => !string.IsNullOrWhiteSpace(_releaseLiveStageStatus);

    public string ReleaseBridgeNameDraft
    {
        get => _releaseBridgeNameDraft;
        set
        {
            if (SetProperty(ref _releaseBridgeNameDraft, value ?? string.Empty) && !_suppressReleaseDraftSave && ActiveProject is { } proj)
            {
                proj.ReleaseBridgeProjectName = _releaseBridgeNameDraft.Trim();
                _projectStore.SaveProject(proj);
            }
        }
    }

    public string ReleaseDrawingPrefixDraft
    {
        get => _releaseDrawingPrefixDraft;
        set
        {
            if (SetProperty(ref _releaseDrawingPrefixDraft, value ?? string.Empty) && !_suppressReleaseDraftSave && ActiveProject is { } proj)
            {
                var trimmed = _releaseDrawingPrefixDraft.Trim();
                proj.ReleaseDrawingDocPrefix = string.IsNullOrWhiteSpace(trimmed) ? "JC4.2" : trimmed;
                _projectStore.SaveProject(proj);
            }
        }
    }

    public string ReleasePrimaryActionButtonText =>
        AutoExport2DDrawingsOnRelease
            ? "🔒 归档研究交付包与 2D 图纸"
            : "🔒 归档研究交付包（跳过 2D 图纸）";

    public bool HasReleaseHistory => ActiveReleaseHistory.Count > 0;

    public bool ShowEmptyReleaseHistoryHint => ActiveReleaseHistory.Count == 0;

    public bool IsCurrentProjectReleaseReady
    {
        get
        {
            if (ActiveProject is not { } proj) return false;
            return DesignReleaseGateService.EvaluateReadiness(proj).CanRelease;
        }
    }

    public string CurrentReleaseReadinessHeadline
    {
        get
        {
            if (ActiveProject is not { } proj) return "尚未选择活动设计项目";
            var readiness = DesignReleaseGateService.EvaluateReadiness(proj);
            return readiness.CanRelease
                ? $"✓ 四维同源闸门已通过（{proj.VersionTag} 可归档研究版本）"
                : $"待打通定型闸门（请先对 {proj.VersionTag} 执行四维实算）";
        }
    }

    public string CurrentReleaseReadinessDetail
    {
        get
        {
            if (ActiveProject is not { } proj) return string.Empty;
            var readiness = DesignReleaseGateService.EvaluateReadiness(proj);
            if (readiness.CanRelease && readiness.MatchedSimulation is { } sim)
            {
                return $"同源仿真：{sim.SchemeLabel} · 总重 {sim.MassTotalKg:0.0} kg · LC2 应力 {sim.Lc2StressMpa:0.0} MPa / 悬臂挠度 {sim.Lc2DeflectionMm:0.00} mm";
            }

            var firstBlock = readiness.Checks.FirstOrDefault(c => !c.Passed && c.IsHardBlock);
            return firstBlock?.Detail ?? "请先完成本机 ANSYS 同源四维实算后再生成研究交付包。";
        }
    }

    public bool IsAutoCad2DEnvironmentReady => (_cachedAutoCadEnvStatus ?? ProbeAutoCadEnvCore()).IsReady;

    public string AutoCad2DEnvironmentBadgeText
    {
        get
        {
            var env = _cachedAutoCadEnvStatus ?? ProbeAutoCadEnvCore();
            return env.IsReady
                ? "● 本机 AutoCAD 2024 无头引擎与只读母版已就绪"
                : "● 未检测到本机 AutoCAD 环境（定型将自动无感降级不报错）";
        }
    }

    public string AutoCad2DEnvironmentTooltip
    {
        get
        {
            var env = _cachedAutoCadEnvStatus ?? ProbeAutoCadEnvCore();
            return env.IsReady
                ? $"引擎：{env.AcCoreConsolePath}\n母版目录：{env.SourceDwgDirectory}（只读克隆出图，SHA-256 零修改校验）"
                : $"{env.SummaryMessage}\n无 AutoCAD 环境时系统会自动生成 Word 计算书、APDL 命令流、release_manifest.json 及离线 AutoLISP 脚本，绝不报错中断。";
        }
    }

    private AutoCad2DEnvironmentStatus ProbeAutoCadEnvCore()
    {
        _cachedAutoCadEnvStatus = AutoCad2DDrawingExportService.ProbeEnvironment(Cad2DExportOptionsOverride);
        return _cachedAutoCadEnvStatus;
    }

    public void RefreshAutoCad2DEnvironmentStatus()
    {
        _cachedAutoCadEnvStatus = AutoCad2DDrawingExportService.ProbeEnvironment(Cad2DExportOptionsOverride);
        OnPropertyChanged(nameof(IsAutoCad2DEnvironmentReady));
        OnPropertyChanged(nameof(AutoCad2DEnvironmentBadgeText));
        OnPropertyChanged(nameof(AutoCad2DEnvironmentTooltip));
    }

    private void InitializeReleaseDeliveryCommands()
    {
        ToggleReleasePanelCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            IsReleasePanelExpanded = !IsReleasePanelExpanded;
        });

        OpenReleasePanelCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            IsReleasePanelExpanded = true;
        });

        FreezeAndReleaseProjectCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(async item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            await ExecuteFreezeAndReleaseFromUiAsync(target);
        }, _ => !IsExportingReleaseOr2D);

        SupplementRelease2DDrawingsCommand = new AsyncRelayCommand<DesignReleaseItemViewModel>(async relItem =>
        {
            if (ActiveProject is not { } proj) return;
            var tag = relItem?.ReleaseTag;
            await ExecuteSupplement2DDrawingsFromUiAsync(proj, tag);
        }, _ => !IsExportingReleaseOr2D);

        OpenRelease2DBinderCommand = new RelayCommand<DesignReleaseItemViewModel>(relItem =>
        {
            var item = relItem ?? ActiveReleaseHistory.FirstOrDefault();
            if (item is null)
            {
                StatusMessage = "当前项目尚无已归档研究交付包。";
                return;
            }

            if (!item.CanOpen2DBinder)
            {
                StatusMessage = $"定型包 {item.ReleaseTag} 尚未生成 2D 合订本 PDF，请先点击「补打2D图纸」。";
                return;
            }

            OpenExternalPathSafe(item.BinderPdfFullPath, $"已打开 {item.ReleaseTag} 全套 2D 生产图合订本 PDF：{Path.GetFileName(item.BinderPdfFullPath)}");
        });

        OpenReleaseWordReportCommand = new RelayCommand<DesignReleaseItemViewModel>(relItem =>
        {
            var item = relItem ?? ActiveReleaseHistory.FirstOrDefault();
            if (item is null || string.IsNullOrWhiteSpace(item.WordReportFullPath) || !File.Exists(item.WordReportFullPath))
            {
                StatusMessage = "未找到对应的研究归档版 Word 计算说明书文件。";
                return;
            }

            OpenExternalPathSafe(item.WordReportFullPath, $"已打开定型计算说明书：{Path.GetFileName(item.WordReportFullPath)}");
        });

        OpenReleaseFolderCommand = new RelayCommand<DesignReleaseItemViewModel>(relItem =>
        {
            var item = relItem ?? ActiveReleaseHistory.FirstOrDefault();
            if (item is null || !Directory.Exists(item.ReleaseDirectoryFullPath))
            {
                StatusMessage = "未找到对应的研究交付包文件夹。";
                return;
            }

            OpenExternalPathSafe(item.ReleaseDirectoryFullPath, $"已打开研究交付包目录：{item.Record.ReleaseFolderName}");
        });
    }

    private string ResolveReportsRootDirectory() =>
        string.IsNullOrWhiteSpace(ReleaseOutputDirectoryOverride)
            ? AppPaths.ReportsDirectory
            : ReleaseOutputDirectoryOverride!;

    private void SyncReleaseDraftFromActiveProject()
    {
        _suppressReleaseDraftSave = true;
        try
        {
            if (ActiveProject is { } proj)
            {
                _releaseOwnerNameDraft = proj.ReleaseOwnerName ?? string.Empty;
                _releaseCompanyNameDraft = ResearchScope.NeutralText(proj.ReleaseCompanyName ?? string.Empty);
                _releaseBridgeNameDraft = ResearchScope.NeutralText(proj.ReleaseBridgeProjectName ?? string.Empty);
                _releaseDrawingPrefixDraft = string.IsNullOrWhiteSpace(proj.ReleaseDrawingDocPrefix) ? "JC4.2" : proj.ReleaseDrawingDocPrefix;
            }
            else
            {
                _releaseOwnerNameDraft = string.Empty;
                _releaseCompanyNameDraft = string.Empty;
                _releaseBridgeNameDraft = string.Empty;
                _releaseDrawingPrefixDraft = "JC4.2";
            }

            OnPropertyChanged(nameof(ReleaseOwnerNameDraft));
            OnPropertyChanged(nameof(ReleaseCompanyNameDraft));
            OnPropertyChanged(nameof(ReleaseBridgeNameDraft));
            OnPropertyChanged(nameof(ReleaseDrawingPrefixDraft));
            OnPropertyChanged(nameof(AutoExport2DDrawingsOnRelease));
            OnPropertyChanged(nameof(ReleasePrimaryActionButtonText));
        }
        finally
        {
            _suppressReleaseDraftSave = false;
        }
    }

    private void RebuildActiveReleaseHistoryItems()
    {
        ActiveReleaseHistory.Clear();
        if (ActiveProject?.ReleaseHistory is { Count: > 0 } history)
        {
            var reportsRoot = ResolveReportsRootDirectory();
            for (var i = history.Count - 1; i >= 0; i--)
            {
                ActiveReleaseHistory.Add(new DesignReleaseItemViewModel
                {
                    Record = history[i],
                    ReportsRootDirectory = reportsRoot
                });
            }
        }

        OnPropertyChanged(nameof(HasReleaseHistory));
        OnPropertyChanged(nameof(ShowEmptyReleaseHistoryHint));
    }

    private void NotifyReleaseReadinessChanged()
    {
        OnPropertyChanged(nameof(IsCurrentProjectReleaseReady));
        OnPropertyChanged(nameof(CurrentReleaseReadinessHeadline));
        OnPropertyChanged(nameof(CurrentReleaseReadinessDetail));
        OnPropertyChanged(nameof(CanTriggerReleaseOrSupplement));
    }

    private void RefreshReleaseDeliveryHud()
    {
        SyncReleaseDraftFromActiveProject();
        RebuildActiveReleaseHistoryItems();
        NotifyReleaseReadinessChanged();
    }

    private void OpenExternalPathSafe(string targetPath, string successStatus)
    {
        try
        {
            if (ExternalFileOpenerOverride is not null)
            {
                ExternalFileOpenerOverride(targetPath);
            }
            else
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = targetPath,
                    UseShellExecute = true
                });
            }

            StatusMessage = successStatus;
            AppendLog($"[Release] Opened: {targetPath}");
        }
        catch (Exception ex)
        {
            StatusMessage = $"打开文件或目录失败：{ex.Message}";
            AppendLog($"[Release] Open failed: {targetPath} -> {ex.Message}", ex);
        }
    }

    private static IReadOnlyList<ChatSuggestedAction> BuildPostReleaseSuggestedActions(DesignReleaseRecord? record)
    {
        var actions = new List<ChatSuggestedAction>();
        if (record is not null)
        {
            if (record.IsCad2DExported)
            {
                actions.Add(new ChatSuggestedAction("📄 打开 14 页研究版 2D 图纸合订本 PDF", "打开最新2D生产图合订本PDF", "Cad"));
            }
            else
            {
                actions.Add(new ChatSuggestedAction("🖨️ 独立补打 14 张研究版 2D 图纸", $"为 {record.ReleaseTag} 补打 2D 生产图", "Cad"));
            }

            actions.Add(new ChatSuggestedAction("📂 打开研究交付包目录", "打开最新研究交付包目录", "Explore"));
        }

        actions.Add(new ChatSuggestedAction("🧪 查看或切换分部位材料预设", "查看分部位材料库与一键预设", "Explore"));
        return actions;
    }

    private async Task ExecuteFreezeAndReleaseFromUiAsync(DesignProjectRecord targetProject)
    {
        if (IsExportingReleaseOr2D)
        {
            return;
        }

        var ownedTask = TryGetActiveTaskForCurrentView() is null
            ? BeginConversationTask(
                targetProject.AutoExport2DDrawingsOnRelease
                    ? "🔒 正在校验四维同源闸门并异步生成研究交付包与 14 张 2D 生产图..."
                    : "🔒 正在校验四维同源闸门并生成研究交付包...")
            : null;

        try
        {
            var (reply, actions, _) = await ExecuteFreezeAndReleaseCoreAsync(
                targetProject,
                explicitExport2DOverride: null,
                task: ownedTask);

            AddAssistantMessage(reply, suggestedActions: actions.Count > 0 ? actions : null);
            PersistActiveConversationSnapshot();
        }
        finally
        {
            EndConversationTask(ownedTask);
        }
    }

    private async Task ExecuteSupplement2DDrawingsFromUiAsync(DesignProjectRecord targetProject, string? targetReleaseTag)
    {
        if (IsExportingReleaseOr2D)
        {
            return;
        }

        var label = string.IsNullOrWhiteSpace(targetReleaseTag) ? "最新定型包" : targetReleaseTag;
        var ownedTask = TryGetActiveTaskForCurrentView() is null
            ? BeginConversationTask($"🖨️ 正在按 {label} 冻结快照后台生成全套 14 张 2D 生产图纸与矢量合订本...")
            : null;

        try
        {
            var (reply, actions, _) = await ExecuteSupplement2DDrawingsCoreAsync(targetProject, targetReleaseTag, ownedTask);
            AddAssistantMessage(reply, suggestedActions: actions.Count > 0 ? actions : null);
            PersistActiveConversationSnapshot();
        }
        finally
        {
            EndConversationTask(ownedTask);
        }
    }

    private async Task<(string ReplyMarkdown, IReadOnlyList<ChatSuggestedAction> SuggestedActions, DesignReleaseExecutionResult Result)>
        ExecuteFreezeAndReleaseCoreAsync(
            DesignProjectRecord project,
            bool? explicitExport2DOverride,
            ActiveConversationTask? task)
    {
        var reportsDir = ResolveReportsRootDirectory();
        var ct = task?.Cancellation.Token ?? CancellationToken.None;
        IsExportingReleaseOr2D = true;
        try
        {
            void ReportProgress(string msg)
            {
                var cleanStage = msg.StartsWith("[Progress]", StringComparison.OrdinalIgnoreCase)
                    ? msg["[Progress]".Length..].Trim()
                    : msg.Trim();
                ExecuteOnUiThread(() => ReleaseLiveStageStatus = cleanStage);
                if (task is not null)
                {
                    AppendLogForTask(task, msg);
                }
                else
                {
                    ExecuteOnUiThread(() =>
                    {
                        AppendLog(msg);
                        if (msg.StartsWith("[Progress]", StringComparison.OrdinalIgnoreCase))
                        {
                            StatusMessage = cleanStage;
                        }
                    });
                }
            }

            var result = await _projectStore.ExecuteProjectFreezeAndReleaseAsync(
                project.Id,
                reportsDir,
                export2DDrawingsOverride: explicitExport2DOverride,
                companyNameOverride: string.IsNullOrWhiteSpace(_releaseCompanyNameDraft) ? null : _releaseCompanyNameDraft,
                bridgeProjectNameOverride: string.IsNullOrWhiteSpace(_releaseBridgeNameDraft) ? null : _releaseBridgeNameDraft,
                drawingDocPrefixOverride: string.IsNullOrWhiteSpace(_releaseDrawingPrefixDraft) ? null : _releaseDrawingPrefixDraft,
                cad2DOptionsOverride: Cad2DExportOptionsOverride,
                cad2DRunnerOverride: Cad2DDrawingExportRunnerOverride,
                onProgress: ReportProgress,
                ct: ct);

            IReadOnlyList<ChatSuggestedAction> actions;
            if (result.Succeeded)
            {
                try
                {
                    var relRec = result.ReleaseRecord;
                    var db = Services.Database.EngineeringDatabaseService.Default;
                    var state = project.FiveDomainState;
                    var corr = (state?.CorrosionLevel ?? string.Empty).Contains("强", StringComparison.Ordinal)
                        ? Services.Design.CorrosionEnvironmentLevel.Severe
                        : Services.Design.CorrosionEnvironmentLevel.Moderate;
                    long? linkedSampleId = null;
                    if (state is not null)
                    {
                        var matched = db.TryFindCachedSample(state.ToParameterTarget(), corr);
                        linkedSampleId = matched?.Id;
                    }

                    db.UpsertDesignCase(new Services.Database.DesignCaseRecord
                    {
                        CaseCode = $"REL_{project.Id}_{relRec?.ReleaseTag ?? project.FrozenVersionTag}",
                        Title = $"{project.Name}（{relRec?.ReleaseTag ?? project.FrozenVersionTag} 研究归档版）",
                        SceneTags = state is not null
                            ? $"{state.TrussMaterialCode},{state.EffectivePlateMaterialCode},{state.RatedLiveLoadKg:0}kg,{state.WindPressurePa:0}Pa,研究归档"
                            : "研究归档",
                        ProjectId = project.Id,
                        ReleaseTag = relRec?.ReleaseTag ?? project.FrozenVersionTag ?? string.Empty,
                        FeaSampleId = linkedSampleId,
                        GatesPassedCount = 5,
                        WordReportPath = relRec?.WordReportFileName ?? string.Empty,
                        DwgBinderPath = relRec?.Cad2DBinderPdfRelativePath ?? string.Empty,
                        Notes = $"五道定型闸门全通；2D图纸状态={relRec?.Cad2DStatus ?? "N/A"}。"
                    });
                }
                catch { }

                ExecuteOnUiThread(() =>
                {
                    RefreshProjectHudProperties();
                    RebuildProjectSidebarItems();
                    var cadNote = result.ReleaseRecord?.IsCad2DExported == true
                        ? "（含 14 张 2D 生产图与合订本）"
                        : (result.ReleaseRecord?.Cad2DStatus == "DegradedNoAutoCad"
                            ? "（未检测到 AutoCAD，仅保存离线脚本）"
                            : string.Empty);
                    StatusMessage = $"项目《{project.Name}》已归档研究版本（{project.FrozenVersionTag}）{cadNote}。";
                    AppendLog($"[Release] Frozen {project.Name} ({project.FrozenVersionTag}) Cad2D={result.ReleaseRecord?.Cad2DStatus} -> {result.ReleaseDirectory}");
                });
                actions = BuildPostReleaseSuggestedActions(result.ReleaseRecord);
            }
            else
            {
                ExecuteOnUiThread(() =>
                {
                    StatusMessage = "研究归档被一致性检查拦截：请先补跑与当前模型同源的 ANSYS 四维实算。";
                    AppendLog($"[Release] Blocked for {project.Name}: mismatches={string.Join(",", result.Readiness.ParameterMismatches)}");
                });
                actions =
                [
                    new ChatSuggestedAction("🔬 立即补跑四维全套实算（打通定型闸门）", "用本地 ANSYS 对当前模型做强度刚度、前12阶预应力模态与 E4 疲劳全套实算", "Sim"),
                    new ChatSuggestedAction("🧪 查看当前分部位材料配置", "查看分部位材料库与一键预设", "Explore")
                ];
            }

            return (result.Message, actions, result);
        }
        finally
        {
            ExecuteOnUiThread(() =>
            {
                IsExportingReleaseOr2D = false;
                ReleaseLiveStageStatus = string.Empty;
            });
        }
    }

    private async Task<(string ReplyMarkdown, IReadOnlyList<ChatSuggestedAction> SuggestedActions, DesignRelease2DSupplementResult Result)>
        ExecuteSupplement2DDrawingsCoreAsync(
            DesignProjectRecord project,
            string? targetReleaseTag,
            ActiveConversationTask? task)
    {
        var reportsDir = ResolveReportsRootDirectory();
        var ct = task?.Cancellation.Token ?? CancellationToken.None;
        IsExportingReleaseOr2D = true;
        try
        {
            void ReportProgress(string msg)
            {
                var cleanStage = msg.StartsWith("[Progress]", StringComparison.OrdinalIgnoreCase)
                    ? msg["[Progress]".Length..].Trim()
                    : msg.Trim();
                ExecuteOnUiThread(() => ReleaseLiveStageStatus = cleanStage);
                if (task is not null)
                {
                    AppendLogForTask(task, msg);
                }
                else
                {
                    ExecuteOnUiThread(() =>
                    {
                        AppendLog(msg);
                        if (msg.StartsWith("[Progress]", StringComparison.OrdinalIgnoreCase))
                        {
                            StatusMessage = cleanStage;
                        }
                    });
                }
            }

            var result = await _projectStore.SupplementProjectRelease2DDrawingsAsync(
                project.Id,
                reportsDir,
                targetReleaseTag: targetReleaseTag,
                companyNameOverride: string.IsNullOrWhiteSpace(_releaseCompanyNameDraft) ? null : _releaseCompanyNameDraft,
                bridgeProjectNameOverride: string.IsNullOrWhiteSpace(_releaseBridgeNameDraft) ? null : _releaseBridgeNameDraft,
                drawingDocPrefixOverride: string.IsNullOrWhiteSpace(_releaseDrawingPrefixDraft) ? null : _releaseDrawingPrefixDraft,
                cad2DOptionsOverride: Cad2DExportOptionsOverride,
                cad2DRunnerOverride: Cad2DDrawingExportRunnerOverride,
                onProgress: ReportProgress,
                ct: ct);

            ExecuteOnUiThread(() =>
            {
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
                if (result.Succeeded && result.ReleaseRecord is { } rec)
                {
                    StatusMessage = $"已完成研究归档包 {rec.VersionTag}-{rec.ReleaseTag} 全套 {rec.Cad2DSheetPdfCount} 张 2D 生产图纸与合订本导出。";
                }
                else if (result.IsEnvironmentDegraded)
                {
                    StatusMessage = "当前环境未检测到本机 AutoCAD，已自动降级更新离线 AutoLISP 脚本与质量表（不报错）。";
                }
                else
                {
                    StatusMessage = "2D 生产图纸补打未完成，详见对话说明。";
                }
                AppendLog($"[Release2D] Supplement Tag={result.ReleaseRecord?.ReleaseTag} Succeeded={result.Succeeded} Degraded={result.IsEnvironmentDegraded}");
            });

            var actions = BuildPostReleaseSuggestedActions(result.ReleaseRecord);
            return (result.Message, actions, result);
        }
        finally
        {
            ExecuteOnUiThread(() =>
            {
                IsExportingReleaseOr2D = false;
                ReleaseLiveStageStatus = string.Empty;
            });
        }
    }
}
