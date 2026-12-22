using System.Collections.ObjectModel;
using System.Globalization;
using System.IO;
using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Project;

namespace LlmWpfPrototype.ViewModels;

public sealed class DesignConversationItemViewModel : ObservableObject
{
    private bool _isSelected;
    private string _title = string.Empty;
    private DateTime _updatedAt;

    public required string Id { get; init; }

    public required string ProjectId { get; init; }

    public string Title
    {
        get => _title;
        set => SetProperty(ref _title, value);
    }

    public DateTime UpdatedAt
    {
        get => _updatedAt;
        set
        {
            if (SetProperty(ref _updatedAt, value))
            {
                OnPropertyChanged(nameof(UpdatedTimeShort));
            }
        }
    }

    public bool IsSelected
    {
        get => _isSelected;
        set => SetProperty(ref _isSelected, value);
    }

    public string UpdatedTimeShort =>
        UpdatedAt.Date == DateTime.Today ? UpdatedAt.ToString("HH:mm") : UpdatedAt.ToString("MM-dd");
}

public sealed class DesignProjectItemViewModel : ObservableObject
{
    private bool _isActive;
    private bool _isExpanded = true;

    public required DesignProjectRecord Record { get; init; }

    public string Id => Record.Id;

    public string Name => (Record.IsPinned ? "📌 " : "") + Record.Name;

    public string RawName => Record.Name;

    public string VersionBadgeText => Record.VersionBadgeText;

    public string StageBadgeText => Record.StageBadgeText;

    public bool IsFrozen => Record.IsFrozen;

    public string WorkspaceBadgeText => Record.IsWorkspaceMaterialized ? "独立副本" : "按需生成";

    public string ArchiveActionText => Record.IsArchived ? "取消归档" : "归档项目";

    public string PinActionText => Record.IsPinned ? "取消置顶" : "置顶项目";

    public bool IsActive
    {
        get => _isActive;
        set => SetProperty(ref _isActive, value);
    }

    public bool IsExpanded
    {
        get => _isExpanded;
        set
        {
            if (SetProperty(ref _isExpanded, value))
            {
                OnPropertyChanged(nameof(ExpandChevronText));
            }
        }
    }

    public string ExpandChevronText => IsExpanded ? "▾" : "▸";

    public ObservableCollection<DesignConversationItemViewModel> Conversations { get; } = [];

    public void RefreshMetadata()
    {
        OnPropertyChanged(nameof(Name));
        OnPropertyChanged(nameof(RawName));
        OnPropertyChanged(nameof(VersionBadgeText));
        OnPropertyChanged(nameof(StageBadgeText));
        OnPropertyChanged(nameof(IsFrozen));
        OnPropertyChanged(nameof(WorkspaceBadgeText));
        OnPropertyChanged(nameof(ArchiveActionText));
        OnPropertyChanged(nameof(PinActionText));
    }
}

public sealed partial class MainViewModel
{
    private DesignProjectStoreService _projectStore = null!;
    private DesignConversationRecord? _activeConversation;
    private bool _isProjectSidebarVisible = true;
    private bool _isProjectFilterExpanded;
    private bool _isVersionPanelExpanded;
    private bool _isEditingProjectMeta;
    private bool _isMaterialConfigPanelExpanded;
    private bool _isAdvancedZoneMaterialExpanded;
    private string _selectedTrussMaterialCode = "Q355B";
    private string _selectedPortalMaterialCode = "Q355B";
    private string _selectedGuardrailMaterialCode = "Q355B";
    private string _selectedPlateMaterialCode = "Q355B";
    private string _customMaterialSearchText = string.Empty;
    private string _selectedLookupTargetZone = "Truss";
    private string _projectSearchKeyword = string.Empty;
    private string _projectFilterMode = "Active"; // All | Active | Archived
    private string _editingProjectName = string.Empty;
    private string _editingProjectGoal = string.Empty;
    private bool _suppressDraftPersistence;
    private readonly HashSet<string> _collapsedProjectIds = new(StringComparer.OrdinalIgnoreCase);
    private bool _isProbingLlmConnection;
    private string _llmStatusTooltip = "点击检测或重新连接 ChatGPT 服务";
    private int _llmStatusGeneration;

    public ObservableCollection<DesignProjectItemViewModel> FilteredProjects { get; } = [];

    public ObservableCollection<DesignVersionCheckpoint> ActiveVersionHistory { get; } = [];

    public IReadOnlyList<string> QuickPrompts { get; } =
    [
        "把额定载重从 1.6 吨升级到 2.4 吨，结构需要怎么加强最稳妥？",
        "想降低 7.348 m 悬臂挠度和 6 级风摆幅，截面和材料怎么优化最划算？",
        "中腐蚀环境下如何稳妥减重且不牺牲悬臂刚度？",
        "用本地 ANSYS 对当前方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算"
    ];

    public RelayCommand ToggleSidebarCommand { get; private set; } = null!;

    public RelayCommand<DesignProjectItemViewModel> ToggleProjectExpandedCommand { get; private set; } = null!;

    public RelayCommand CancelPendingBusinessCommand { get; private set; } = null!;

    public AsyncRelayCommand<string> SendQuickPromptCommand { get; private set; } = null!;

    public AsyncRelayCommand ReconnectLlmCommand { get; private set; } = null!;

    public RelayCommand ToggleProjectFilterCommand { get; private set; } = null!;

    public RelayCommand<string> SetProjectFilterModeCommand { get; private set; } = null!;

    public AsyncRelayCommand CreateProjectCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignProjectItemViewModel> ForkProjectCommand { get; private set; } = null!;

    public AsyncRelayCommand CreateNewConversationCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignProjectItemViewModel> CreateConversationInProjectCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignProjectItemViewModel> SelectProjectCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignConversationItemViewModel> SelectConversationCommand { get; private set; } = null!;

    public RelayCommand<DesignProjectItemViewModel> BeginEditProjectMetaCommand { get; private set; } = null!;

    public RelayCommand SaveProjectMetaCommand { get; private set; } = null!;

    public RelayCommand CancelEditProjectMetaCommand { get; private set; } = null!;

    public RelayCommand<DesignProjectItemViewModel> TogglePinProjectCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignProjectItemViewModel> ToggleArchiveProjectCommand { get; private set; } = null!;

    public RelayCommand ShowArchivedProjectsCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignProjectItemViewModel> DeleteProjectCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignConversationItemViewModel> DeleteConversationCommand { get; private set; } = null!;

    public RelayCommand<DesignProjectItemViewModel> ExportProjectReportCommand { get; private set; } = null!;
    public RelayCommand<DesignProjectItemViewModel> ExportProjectWordReportCommand { get; private set; } = null!;
    public AsyncRelayCommand<DesignProjectItemViewModel> FreezeAndReleaseProjectCommand { get; private set; } = null!;
    public RelayCommand<string> ApplyMaterialPresetCommand { get; private set; } = null!;
    public RelayCommand<string> SelectWelcomeMaterialPresetCommand { get; private set; } = null!;
    public RelayCommand ToggleMaterialConfigPanelCommand { get; private set; } = null!;
    public RelayCommand OpenMaterialConfigPanelCommand { get; private set; } = null!;
    public RelayCommand ToggleAdvancedZoneMaterialCommand { get; private set; } = null!;
    public RelayCommand OpenAdvancedZoneMaterialPanelCommand { get; private set; } = null!;
    public RelayCommand ApplyCustomZoneMaterialsCommand { get; private set; } = null!;
    public AsyncRelayCommand SearchCustomMaterialWithAiCommand { get; private set; } = null!;
    public AsyncRelayCommand SyncSolidWorksMaterialsCommand { get; private set; } = null!;

    public bool IsSolidWorksMaterialSynced
    {
        get
        {
            var proj = ActiveProject;
            if (proj?.LastSolidWorksMaterialSync is not { } sync || sync.UpdatedPartCount <= 0)
            {
                return false;
            }
            return sync.MatchesState(proj.FiveDomainState);
        }
    }

    public string SolidWorksMaterialSyncStatusText
    {
        get
        {
            var proj = ActiveProject;
            if (proj is null) return "未选择项目";
            var sync = proj.LastSolidWorksMaterialSync;
            if (sync is null || sync.UpdatedPartCount <= 0)
            {
                return "三维模型尚未写入当前材质（点击下方一键回写）";
            }
            if (!sync.MatchesState(proj.FiveDomainState))
            {
                return $"三维材质落后（模型仍为 {sync.TrussMaterialCode}/{sync.PlateMaterialCode}），建议重新回写";
            }
            return $"已同源写入 {sync.UpdatedPartCount} 件 · 实测总重 {sync.AssemblyMassKg:0.0} kg";
        }
    }

    public string SolidWorksMaterialSyncTooltip
    {
        get
        {
            var sync = ActiveProject?.LastSolidWorksMaterialSync;
            if (sync is null || sync.UpdatedPartCount <= 0)
            {
                return "点击后将自动生成本机国标材料库 (.sldmat)，批量写入总装全部活动零件并从 SolidWorks 回读实测总重与质心坐标（绝不修改初始母版模型）。";
            }

            var sb = new StringBuilder();
            sb.AppendLine($"最近同步时间：{sync.SyncedAt:yyyy-MM-dd HH:mm:ss}");
            sb.AppendLine($"同步范围：{sync.UpdatedPartCount}/{sync.TotalUniqueParts} 种独立零件 / {sync.TotalActiveInstances} 个装配实例");
            sb.AppendLine($"SolidWorks 总装实测质量：{sync.AssemblyMassKg:0.0} kg（体积 {sync.AssemblyVolumeM3:0.0000} m³）");
            sb.AppendLine($"三维质心坐标：{sync.CenterOfMassText}");
            if (sync.ZoneBreakdown.Count > 0)
            {
                sb.AppendLine("分部位质量：");
                foreach (var z in sync.ZoneBreakdown)
                {
                    sb.AppendLine($"  • {z.ZoneDisplayName}（{z.MaterialCode}）：{z.TotalMassKg:0.0} kg（{z.UniquePartCount} 种 / {z.InstanceCount} 件）");
                }
            }
            return sb.ToString().TrimEnd();
        }
    }

    public bool IsAdvancedZoneMaterialExpanded
    {
        get => _isAdvancedZoneMaterialExpanded;
        set => SetProperty(ref _isAdvancedZoneMaterialExpanded, value);
    }

    public string ActiveMaterialPresetId
    {
        get
        {
            var s = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            return VehicleMaterialCatalogService.InferPresetId(
                s.TrussMaterialCode, s.PortalMaterialCode, s.GuardrailMaterialCode, s.EffectivePlateMaterialCode);
        }
    }

    public bool IsAllSteelPresetActive =>
        string.Equals(ActiveMaterialPresetId, "ALL_STEEL_Q355B", StringComparison.OrdinalIgnoreCase);

    public bool IsSteelTrussAlDeckPresetActive =>
        string.Equals(ActiveMaterialPresetId, "STEEL_TRUSS_AL_DECK", StringComparison.OrdinalIgnoreCase);

    public bool IsAlTrussSteelPortalPresetActive =>
        string.Equals(ActiveMaterialPresetId, "AL_TRUSS_STEEL_PORTAL", StringComparison.OrdinalIgnoreCase);

    public IReadOnlyList<EngineeringMaterialSpec> TrussMaterialOptions =>
        VehicleMaterialCatalogService.GetMaterialsForZone("Truss");

    public IReadOnlyList<EngineeringMaterialSpec> PortalMaterialOptions =>
        VehicleMaterialCatalogService.GetMaterialsForZone("Portal");

    public IReadOnlyList<EngineeringMaterialSpec> GuardrailMaterialOptions =>
        VehicleMaterialCatalogService.GetMaterialsForZone("Guardrail");

    public IReadOnlyList<EngineeringMaterialSpec> PlateMaterialOptions =>
        VehicleMaterialCatalogService.GetMaterialsForZone("WalkwayPlate");

    public string CustomMaterialSearchText
    {
        get => _customMaterialSearchText;
        set => SetProperty(ref _customMaterialSearchText, value);
    }

    public string SelectedLookupTargetZone
    {
        get => _selectedLookupTargetZone;
        set => SetProperty(ref _selectedLookupTargetZone, value);
    }

    private void RefreshMaterialOptionLists()
    {
        OnPropertyChanged(nameof(TrussMaterialOptions));
        OnPropertyChanged(nameof(PortalMaterialOptions));
        OnPropertyChanged(nameof(GuardrailMaterialOptions));
        OnPropertyChanged(nameof(PlateMaterialOptions));
        SyncMaterialDraftFromActiveProject();
    }

    public bool IsMaterialConfigPanelExpanded
    {
        get => _isMaterialConfigPanelExpanded;
        set
        {
            if (SetProperty(ref _isMaterialConfigPanelExpanded, value) && value)
            {
                if (IsSideChatPanelExpanded)
                {
                    IsSideChatPanelExpanded = false;
                }
                if (IsReleasePanelExpanded)
                {
                    IsReleasePanelExpanded = false;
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
                SyncMaterialDraftFromActiveProject();
            }
        }
    }

    public string SelectedTrussMaterialCode
    {
        get => _selectedTrussMaterialCode;
        set
        {
            if (string.IsNullOrWhiteSpace(value)) return;
            var prevIsAl = VehicleMaterialCatalogService.GetMaterial(_selectedTrussMaterialCode, "Q355B").IsAluminum;
            if (SetProperty(ref _selectedTrussMaterialCode, value))
            {
                var nextIsAl = VehicleMaterialCatalogService.GetMaterial(value, "Q355B").IsAluminum;
                if (prevIsAl != nextIsAl)
                {
                    // Auto-sync welded guardrail family with truss to avoid accidental dissimilar-metal lock
                    _selectedGuardrailMaterialCode = value;
                    OnPropertyChanged(nameof(SelectedGuardrailMaterialCode));
                }
                NotifyMaterialDraftPreviewChanged();
            }
        }
    }

    public string SelectedPortalMaterialCode
    {
        get => _selectedPortalMaterialCode;
        set
        {
            if (!string.IsNullOrWhiteSpace(value) && SetProperty(ref _selectedPortalMaterialCode, value))
            {
                NotifyMaterialDraftPreviewChanged();
            }
        }
    }

    public string SelectedGuardrailMaterialCode
    {
        get => _selectedGuardrailMaterialCode;
        set
        {
            if (!string.IsNullOrWhiteSpace(value) && SetProperty(ref _selectedGuardrailMaterialCode, value))
            {
                NotifyMaterialDraftPreviewChanged();
            }
        }
    }

    public string SelectedPlateMaterialCode
    {
        get => _selectedPlateMaterialCode;
        set
        {
            if (!string.IsNullOrWhiteSpace(value) && SetProperty(ref _selectedPlateMaterialCode, value))
            {
                NotifyMaterialDraftPreviewChanged();
            }
        }
    }

    public bool MaterialDraftHasError =>
        !VehicleMaterialCatalogService.ValidateAndResolveLimits(
            SelectedTrussMaterialCode, SelectedPortalMaterialCode, SelectedGuardrailMaterialCode, SelectedPlateMaterialCode).IsValid;

    public string MaterialDraftPreviewSummary
    {
        get
        {
            var val = VehicleMaterialCatalogService.ValidateAndResolveLimits(
                SelectedTrussMaterialCode, SelectedPortalMaterialCode, SelectedGuardrailMaterialCode, SelectedPlateMaterialCode);
            if (!val.IsValid)
            {
                return "选材冲突：" + string.Join("；", val.Errors);
            }

            var truss = VehicleMaterialCatalogService.GetMaterial(SelectedTrussMaterialCode, "Q355B");
            var deflRule = truss.IsAluminum
                ? $"铝结构 L'/250（≤ {val.CantileverLiveDeflectionLimitMm:0.00} mm）"
                : $"钢结构 L'/400（≤ {val.CantileverLiveDeflectionLimitMm:0.00} mm）";
            var strengthDesc = truss.IsAluminum
                ? $"{truss.Code} 焊态有效强度 {truss.WeldedHazStrengthMpa:0} MPa（GB 50429）"
                : $"{truss.Code} 屈服强度 {truss.YieldStrengthMpa:0} MPa（国标许用上限将在仿真校核时自动套用）";
            var galvHint = val.RequiresGalvanicIsolation ? " · 钢/铝接触面须加绝缘垫片" : string.Empty;
            return $"选材合规 · 悬臂挠度按{deflRule}控制 · 主桁架采用 {strengthDesc}{galvHint}";
        }
    }

    public string MaterialDraftPreviewTooltip
    {
        get
        {
            var truss = VehicleMaterialCatalogService.GetMaterial(SelectedTrussMaterialCode, "Q355B");
            if (truss.IsAluminum)
            {
                return $"规范依据（非仿真结果）：JT/T 1430—2022 表3 铝结构悬臂限值 L'/250 = 29.39 mm；GB 50429—2007 焊态热影响区（HAZ）有效强度 {truss.WeldedHazStrengthMpa:0} MPa ÷ 安全系数 n（组合A 1.48 / 组合B 1.34 / 组合C 1.22）得许用上限 {truss.AllowableComboAMpa:0.0} / {truss.AllowableComboBMpa:0.0} / {truss.AllowableComboCMpa:0.0} MPa。";
            }

            return $"规范依据（非仿真结果）：JT/T 1430—2022 表3 钢结构悬臂限值 L'/400 = 18.37 mm；GB/T 3811—2008 表22 按屈服强度 {truss.YieldStrengthMpa:0} MPa ÷ 安全系数 n（组合A 1.48 / 组合B 1.34 / 组合C 1.22）得表22许用 {truss.AllowableComboAMpa:0.0} / {truss.AllowableComboBMpa:0.0} / {truss.AllowableComboCMpa:0.0} MPa（式28高强钢保守值 {truss.ConservativeComboAMpa:0.0} / {truss.ConservativeComboBMpa:0.0} / {truss.ConservativeComboCMpa:0.0} MPa）。";
        }
    }

    private void NotifyMaterialDraftPreviewChanged()
    {
        OnPropertyChanged(nameof(MaterialDraftHasError));
        OnPropertyChanged(nameof(MaterialDraftPreviewSummary));
        OnPropertyChanged(nameof(MaterialDraftPreviewTooltip));
    }

    private void SyncMaterialDraftFromActiveProject()
    {
        var state = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        _selectedTrussMaterialCode = VehicleMaterialCatalogService.GetMaterial(state.TrussMaterialCode, "Q355B").Code;
        _selectedPortalMaterialCode = VehicleMaterialCatalogService.GetMaterial(state.PortalMaterialCode, "Q355B").Code;
        _selectedGuardrailMaterialCode = VehicleMaterialCatalogService.GetMaterial(state.GuardrailMaterialCode, _selectedTrussMaterialCode).Code;
        _selectedPlateMaterialCode = VehicleMaterialCatalogService.GetMaterial(state.EffectivePlateMaterialCode, "Q355B").Code;
        OnPropertyChanged(nameof(SelectedTrussMaterialCode));
        OnPropertyChanged(nameof(SelectedPortalMaterialCode));
        OnPropertyChanged(nameof(SelectedGuardrailMaterialCode));
        OnPropertyChanged(nameof(SelectedPlateMaterialCode));
        NotifyMaterialDraftPreviewChanged();
    }

    public AsyncRelayCommand OpenCurrentProjectModelCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignProjectItemViewModel> OpenProjectModelCommand { get; private set; } = null!;

    public AsyncRelayCommand SyncLiveDimensionsCommand { get; private set; } = null!;

    public RelayCommand ToggleVersionPanelCommand { get; private set; } = null!;

    public AsyncRelayCommand<DesignVersionCheckpoint> RollbackToVersionCommand { get; private set; } = null!;

    public DesignProjectRecord? ActiveProject => _projectStore?.ActiveProject;

    public bool HasActiveProject => ActiveProject is not null;

    public bool HasNoActiveProject => !HasActiveProject;

    public int ArchivedProjectCount => _projectStore?.Projects.Count(p => p.IsArchived) ?? 0;

    public bool HasArchivedProjectsOnly => !HasActiveProject && ArchivedProjectCount > 0;

    public string EmptyWorkspaceHeadline => HasArchivedProjectsOnly
        ? "当前无进行中的设计项目"
        : "开始一个新的结构设计项目";

    public string EmptyWorkspaceSubtitle => HasArchivedProjectsOnly
        ? $"您有 {ArchivedProjectCount} 个已归档的设计项目，可点击下方按钮查看已归档项目，或新建一个设计项目继续开展设计。"
        : "当前暂无活动项目。新建项目后即可开展多轮持续对话、参数化改型、截面力学评估与仿真协同。";

    public string ActiveProjectDisplayName => ActiveProject?.Name ?? string.Empty;

    public string ActiveProjectStageBadge => ActiveProject?.StageBadgeText ?? string.Empty;

    public bool ActiveProjectIsFrozen => ActiveProject?.IsFrozen ?? false;

    public string ActiveProjectMaterialSummary => ActiveProject is null
        ? string.Empty
        : VehicleMaterialCatalogService.FormatMaterialProfileCompact(ActiveProject.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline());

    public string ActiveProjectMaterialShortBadge => ActiveProject is null
        ? string.Empty
        : VehicleMaterialCatalogService.FormatMaterialShortButtonLabel(ActiveProject.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline());

    public bool HasZeroProjects => (_projectStore?.Projects.Count ?? 0) == 0;

    public bool ShowEmptyProjectsState => FilteredProjects.Count == 0;

    public string EmptyProjectsHintText => HasZeroProjects
        ? "暂无设计项目\n点击右上角或右侧按钮新建"
        : (IsFilterActive && string.IsNullOrWhiteSpace(_projectSearchKeyword) && ArchivedProjectCount > 0)
            ? $"当前无进行中项目\n（另有 {ArchivedProjectCount} 个已归档项目，点顶部筛选查看）"
            : "没有匹配的设计项目";

    public bool IsProjectSidebarVisible
    {
        get => _isProjectSidebarVisible;
        set
        {
            if (SetProperty(ref _isProjectSidebarVisible, value))
            {
                OnPropertyChanged(nameof(ToggleSidebarTooltip));
            }
        }
    }

    public string ToggleSidebarTooltip => IsProjectSidebarVisible ? "收起项目管理侧边栏" : "展开项目管理侧边栏";

    public bool IsProjectFilterExpanded
    {
        get => _isProjectFilterExpanded;
        set => SetProperty(ref _isProjectFilterExpanded, value);
    }

    public bool IsVersionPanelExpanded
    {
        get => _isVersionPanelExpanded;
        set
        {
            if (SetProperty(ref _isVersionPanelExpanded, value))
            {
                OnPropertyChanged(nameof(VersionPanelButtonText));
            }
        }
    }

    public string VersionPanelButtonText => IsVersionPanelExpanded ? "收起版本与目标 ▴" : "版本与设计目标 ▾";

    public bool IsEditingProjectMeta
    {
        get => _isEditingProjectMeta;
        set => SetProperty(ref _isEditingProjectMeta, value);
    }

    public string EditingProjectName
    {
        get => _editingProjectName;
        set => SetProperty(ref _editingProjectName, value);
    }

    public string EditingProjectGoal
    {
        get => _editingProjectGoal;
        set => SetProperty(ref _editingProjectGoal, value);
    }

    public string ProjectSearchKeyword
    {
        get => _projectSearchKeyword;
        set
        {
            if (SetProperty(ref _projectSearchKeyword, value))
            {
                RebuildProjectSidebarItems();
            }
        }
    }

    public bool IsFilterAll => string.Equals(_projectFilterMode, "All", StringComparison.OrdinalIgnoreCase);

    public bool IsFilterActive => string.Equals(_projectFilterMode, "Active", StringComparison.OrdinalIgnoreCase);

    public bool IsFilterArchived => string.Equals(_projectFilterMode, "Archived", StringComparison.OrdinalIgnoreCase);

    public string CurrentProjectHeaderBadge => ActiveProject is { } active
        ? $"{active.Name}  ·  {_activeConversation?.Title ?? "新对话"}  ({active.VersionTag})"
        : "未选择项目";

    public string CurrentProjectGoalText => ActiveProject?.DesignGoalSummary ??
        "以 70×70×5 mm 为母型基准，面向减重优化、提刚抗风、提载升级与复杂服役环境开展多目标智能设计。";

    public string CurrentVersionTag => ActiveProject?.VersionTag ?? "V0";

    public string CurrentUpperChordHud => $"上弦杆：{(ActiveProject?.UpperChord ?? MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆")).HudDisplayText}";

    public string CurrentLowerChordHud => $"下弦杆：{(ActiveProject?.LowerChord ?? MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆")).HudDisplayText}";

    public string CurrentLowerTrussHud => $"下桁架：{(ActiveProject?.LowerTruss ?? MemberSectionSpecRecord.CreateBaseline("lower_truss", "下桁架")).HudDisplayText}";

    public bool HasPendingCadConfirmation => HasAnyPendingCadPlan && !IsAssistantBusy;

    public string PendingCadConfirmationSummary => !HasAnyPendingCadPlan
        ? string.Empty
        : BuildPendingBusinessPlanSummary();

    public bool ShowWelcomeQuickPrompts =>
        HasActiveProject && ChatMessages.Count <= 1 && !IsAssistantBusy && !HasPendingCadConfirmation;

    public bool IsLlmStatusOnline => string.Equals(_llmRuntimeStatus, "在线", StringComparison.Ordinal);

    public bool IsLlmStatusConnecting => string.Equals(_llmRuntimeStatus, "连接中...", StringComparison.Ordinal);

    public bool IsLlmStatusError => string.Equals(_llmRuntimeStatus, "异常", StringComparison.Ordinal);

    public bool IsLlmStatusMock => string.Equals(_llmRuntimeStatus, "离线模拟", StringComparison.Ordinal);

    public string LlmStatusTooltip => _llmStatusTooltip;

    public string ConfiguredApiKeyEnvName =>
        string.IsNullOrWhiteSpace(_options.ApiKeyEnvName) ? "OPENAI_API_KEY" : _options.ApiKeyEnvName.Trim();

    public string ConfiguredModelName =>
        string.IsNullOrWhiteSpace(_options.Model) ? "未配置模型" : _options.Model.Trim();

    private void SetLlmRuntimeStatus(string status, string? tooltip = null)
    {
        _llmStatusGeneration++;
        _llmRuntimeStatus = status;
        if (!string.IsNullOrWhiteSpace(tooltip))
        {
            _llmStatusTooltip = tooltip;
        }

        OnPropertyChanged(nameof(LlmConfigSummary));
        OnPropertyChanged(nameof(GptStatusSummary));
        OnPropertyChanged(nameof(LlmStatusTooltip));
        OnPropertyChanged(nameof(IsLlmStatusOnline));
        OnPropertyChanged(nameof(IsLlmStatusConnecting));
        OnPropertyChanged(nameof(IsLlmStatusError));
        OnPropertyChanged(nameof(IsLlmStatusMock));
    }

    public async Task ProbeLlmConnectionAsync(bool isStartupProbe = false)
    {
        if (_isProbingLlmConnection)
        {
            return;
        }

        if (string.Equals(_options.Mode, "Mock", StringComparison.OrdinalIgnoreCase))
        {
            SetLlmRuntimeStatus("离线模拟", "当前为本地模拟模式（不访问云端模型）");
            return;
        }

        _isProbingLlmConnection = true;
        ReconnectLlmCommand?.RaiseCanExecuteChanged();
        SetLlmRuntimeStatus("连接中...", isStartupProbe ? "启动自检：正在连接 ChatGPT 服务..." : "正在重新连接 ChatGPT 服务...");
        var probeStartGeneration = _llmStatusGeneration;

        try
        {
            var result = _llmService is LlmService concreteLlm
                ? await concreteLlm.ProbeConnectivityAsync()
                : await _llmService.TestConnectionAsync("pong");

            // If a real user turn already succeeded while the probe was in flight, do not overwrite it with an older result.
            if (_llmStatusGeneration != probeStartGeneration && IsLlmStatusOnline)
            {
                return;
            }

            if (result.Succeeded)
            {
                var latency = result.ElapsedMilliseconds.HasValue ? $"延迟 {result.ElapsedMilliseconds.Value} ms" : "已就绪";
                SetLlmRuntimeStatus("在线", $"ChatGPT 服务已连接（{latency}），点击可重新检测");
                if (isStartupProbe)
                {
                    AppendGlobalDiagnosticLogOnly($"[LLM Probe] 启动探测成功：{latency}");
                }
                else
                {
                    AppendLog($"[LLM Probe] 重连探测成功：{latency}");
                    SaveActiveConversationLogsSnapshot();
                }
            }
            else
            {
                var err = string.IsNullOrWhiteSpace(result.ExceptionMessage) ? "网络或代理异常" : result.ExceptionMessage;
                SetLlmRuntimeStatus("异常", $"连接异常：{err}（点击胶囊立即重试）");
                if (isStartupProbe)
                {
                    AppendGlobalDiagnosticLogOnly($"[LLM Probe] 启动探测失败：{err}");
                }
                else
                {
                    AppendLog($"[LLM Probe] 连接探测失败：{err}");
                    SaveActiveConversationLogsSnapshot();
                }
            }
        }
        catch (Exception ex)
        {
            if (_llmStatusGeneration == probeStartGeneration || !IsLlmStatusOnline)
            {
                SetLlmRuntimeStatus("异常", $"连接异常：{ex.Message}（点击胶囊立即重试）");
                if (isStartupProbe)
                {
                    AppendGlobalDiagnosticLogOnly($"[LLM Probe] 启动探测异常：{ex.Message}");
                }
                else
                {
                    AppendLog($"[LLM Probe] 连接探测异常：{ex.Message}");
                    SaveActiveConversationLogsSnapshot();
                }
            }
        }
        finally
        {
            _isProbingLlmConnection = false;
            ReconnectLlmCommand?.RaiseCanExecuteChanged();
        }
    }

    private void NotifyUiBusyAndConfirmationChanged()
    {
        OnPropertyChanged(nameof(IsAssistantBusy));
        OnPropertyChanged(nameof(IsCurrentConversationBusy));
        OnPropertyChanged(nameof(IsCadExclusiveOperationRunning));
        OnPropertyChanged(nameof(IsChatBusy));
        OnPropertyChanged(nameof(CanCancelActiveTask));
        OnPropertyChanged(nameof(CanSwitchProjectOrConversation));
        OnPropertyChanged(nameof(BusyBannerText));
        OnPropertyChanged(nameof(HasPendingCadConfirmation));
        OnPropertyChanged(nameof(PendingCadConfirmationSummary));
        OnPropertyChanged(nameof(CanConfirmBusiness));
        OnPropertyChanged(nameof(ShowWelcomeDashboard));
        OnPropertyChanged(nameof(ShowChatMessageStream));
        OnPropertyChanged(nameof(ShowWelcomeQuickPrompts));
        OnPropertyChanged(nameof(IsLlmStatusOnline));
        OnPropertyChanged(nameof(IsLlmStatusConnecting));
        OnPropertyChanged(nameof(IsLlmStatusError));
        OnPropertyChanged(nameof(IsLlmStatusMock));
        OnPropertyChanged(nameof(LlmStatusTooltip));
        _confirmBusinessCommand?.RaiseCanExecuteChanged();
        _cancelChatCommand?.RaiseCanExecuteChanged();
        CancelPendingBusinessCommand?.RaiseCanExecuteChanged();
        SendQuickPromptCommand?.RaiseCanExecuteChanged();
        RetryMessageCommand?.RaiseCanExecuteChanged();
        WithdrawMessageCommand?.RaiseCanExecuteChanged();
        PickImagesCommand?.RaiseCanExecuteChanged();
        ClearPendingImagesCommand?.RaiseCanExecuteChanged();
        SendImagePresetCommand?.RaiseCanExecuteChanged();
        ReconnectLlmCommand?.RaiseCanExecuteChanged();
        CreateProjectCommand?.RaiseCanExecuteChanged();
        CreateNewConversationCommand?.RaiseCanExecuteChanged();
        CreateConversationInProjectCommand?.RaiseCanExecuteChanged();
        SelectProjectCommand?.RaiseCanExecuteChanged();
        SelectConversationCommand?.RaiseCanExecuteChanged();
        DeleteProjectCommand?.RaiseCanExecuteChanged();
        DeleteConversationCommand?.RaiseCanExecuteChanged();
        ForkProjectCommand?.RaiseCanExecuteChanged();
        OpenCurrentProjectModelCommand?.RaiseCanExecuteChanged();
        OpenProjectModelCommand?.RaiseCanExecuteChanged();
        SyncLiveDimensionsCommand?.RaiseCanExecuteChanged();
        RollbackToVersionCommand?.RaiseCanExecuteChanged();
    }

    public string CurrentProjectWorkspaceSummary
    {
        get
        {
            if (ActiveProject is null)
            {
                return "⚪ 暂无活动项目";
            }

            var isModelOpen = _solidWorksService.TryGetActiveDocumentInfoWithoutStartingSolidWorks(out var activeDocPath);
            if (isModelOpen && IsActiveDocumentInCurrentProjectWorkspace(activeDocPath))
            {
                return "🟢 SolidWorks 已挂载本项目";
            }

            if (isModelOpen)
            {
                return "🟡 SW 已打开其他目录模型";
            }

            return ActiveProject.IsWorkspaceMaterialized
                ? "⚪ 模型副本就绪 · SW 未打开"
                : "⚪ 概念推演态 · 按需生成副本";
        }
    }

    public void FlushActiveSessionOnExit()
    {
        if (_projectStore is null || _activeConversation is null)
        {
            return;
        }

        _activeConversation.DraftInput = _userInput ?? string.Empty;
        PersistActiveConversationSnapshot();
    }

    private void InitializeProjectManagement(DesignProjectStoreService? injectedStore)
    {
        var wsOptions = new SolidWorksWorkspaceOptions
        {
            ModelRootPath = _workspaceManager.ModelRootPath,
            InitialModelFolder = _workspaceManager.InitialModelFolder,
            WorkingModelFolder = _workspaceManager.DefaultWorkingModelFolder,
            AssemblyFileName = _workspaceManager.AssemblyFileName
        };

        _projectStore = injectedStore ?? new DesignProjectStoreService(
            Path.Combine(Path.GetTempPath(), "SanliuSessionProjects", Guid.NewGuid().ToString("N")),
            wsOptions);

        ToggleSidebarCommand = new RelayCommand(() => IsProjectSidebarVisible = !IsProjectSidebarVisible);
        ToggleProjectExpandedCommand = new RelayCommand<DesignProjectItemViewModel>(item =>
        {
            if (item is null) return;
            item.IsExpanded = !item.IsExpanded;
            if (item.IsExpanded)
            {
                _collapsedProjectIds.Remove(item.Id);
            }
            else
            {
                _collapsedProjectIds.Add(item.Id);
            }
        });
        CancelPendingBusinessCommand = new RelayCommand(() =>
        {
            if (!HasAnyPendingCadPlan) return;
            ClearPendingBusinessPlan();
            AppendLog("[Confirmation] DimensionPlanCancelledByUser; Dispatched=False");
            const string cancellationReply = "已取消这项待确认的尺寸修改，未执行 CAD 写入。";
            AddAssistantMessage(cancellationReply);
            AppendConversationHistory("取消修改", cancellationReply);
        }, () => HasAnyPendingCadPlan && !IsAssistantBusy);
        SendQuickPromptCommand = new AsyncRelayCommand<string>(async prompt =>
        {
            if (string.IsNullOrWhiteSpace(prompt) || IsAssistantBusy) return;
            IsChatBriefingExpanded = false;
            UserInput = prompt;
            await PrimaryActionCommand.ExecuteAsync();
        }, _ => !IsAssistantBusy);
        ReconnectLlmCommand = new AsyncRelayCommand(() => ProbeLlmConnectionAsync(isStartupProbe: false), () => !_isProbingLlmConnection);
        ToggleProjectFilterCommand = new RelayCommand(() => IsProjectFilterExpanded = !IsProjectFilterExpanded);
        SetProjectFilterModeCommand = new RelayCommand<string>(mode =>
        {
            _projectFilterMode = string.IsNullOrWhiteSpace(mode) ? "Active" : mode;
            OnPropertyChanged(nameof(IsFilterAll));
            OnPropertyChanged(nameof(IsFilterActive));
            OnPropertyChanged(nameof(IsFilterArchived));

            // If user switches back to "Active" view while an archived project is currently open, never leave a ghost archived workspace on screen
            if (IsFilterActive && ActiveProject is { IsArchived: true } && CanSwitchProjectOrConversation)
            {
                var nextActive = _projectStore.Projects.FirstOrDefault(p => !p.IsArchived);
                if (nextActive is not null)
                {
                    _ = ActivateProjectAndConversationCoreAsync(nextActive, nextActive.ActiveConversationId, persistCurrentFirst: true);
                    return;
                }

                _projectStore.ClearActiveProject();
                _ = ActivateEmptyWorkspaceAsync();
                return;
            }

            RebuildProjectSidebarItems();
        });

        ShowArchivedProjectsCommand = new RelayCommand(() =>
        {
            IsProjectSidebarVisible = true;
            IsProjectFilterExpanded = true;
            SetProjectFilterModeCommand.Execute("Archived");
        });

        CreateProjectCommand = new AsyncRelayCommand(CreateAndSwitchProjectAsync, () => CanSwitchProjectOrConversation);
        ForkProjectCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(ForkAndSwitchProjectAsync, _ => CanSwitchProjectOrConversation);
        CreateNewConversationCommand = new AsyncRelayCommand(() => CreateAndSwitchConversationAsync(ActiveProject?.Id), () => CanSwitchProjectOrConversation);
        CreateConversationInProjectCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(
            item => CreateAndSwitchConversationAsync(item?.Id ?? ActiveProject?.Id),
            _ => CanSwitchProjectOrConversation);
        SelectProjectCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(
            item => item is null ? Task.CompletedTask : SwitchToProjectAsync(item.Id),
            _ => CanSwitchProjectOrConversation);
        SelectConversationCommand = new AsyncRelayCommand<DesignConversationItemViewModel>(
            item => item is null ? Task.CompletedTask : SwitchToConversationAsync(item.ProjectId, item.Id),
            _ => CanSwitchProjectOrConversation);

        BeginEditProjectMetaCommand = new RelayCommand<DesignProjectItemViewModel>(item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            if (!string.Equals(target.Id, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase))
            {
                _ = SwitchToProjectAsync(target.Id);
            }
            EditingProjectName = target.Name;
            EditingProjectGoal = target.DesignGoalSummary;
            IsProjectSidebarVisible = true;
            IsEditingProjectMeta = true;
        });

        SaveProjectMetaCommand = new RelayCommand(() =>
        {
            if (ActiveProject is not { } active)
            {
                IsEditingProjectMeta = false;
                return;
            }
            if (!string.IsNullOrWhiteSpace(EditingProjectName))
            {
                _projectStore.RenameProject(active.Id, EditingProjectName);
            }
            active.DesignGoalSummary = string.IsNullOrWhiteSpace(EditingProjectGoal)
                ? "以 70×70×5 mm 为母型基准，面向减重优化、提刚抗风、提载升级与复杂服役环境，开展分部位选材、三维联动改模与四维有限元校核。"
                : EditingProjectGoal.Trim();
            _projectStore.SaveProject(active);
            IsEditingProjectMeta = false;
            RefreshProjectHudProperties();
            RebuildProjectSidebarItems();
            StatusMessage = $"已保存项目“{active.Name}”名称与设计目标。";
        });

        CancelEditProjectMetaCommand = new RelayCommand(() => IsEditingProjectMeta = false);

        TogglePinProjectCommand = new RelayCommand<DesignProjectItemViewModel>(item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            _projectStore.TogglePinProject(target.Id);
            RebuildProjectSidebarItems();
        });

        ToggleArchiveProjectCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(async item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            var wasActive = string.Equals(target.Id, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase);
            var hadNoActive = ActiveProject is null;
            if (wasActive && !target.IsArchived)
            {
                PersistActiveConversationSnapshot();
            }

            _projectStore.ToggleArchiveProject(target.Id);

            if (target.IsArchived && wasActive)
            {
                if (_projectStore.ActiveProject is { } nextActive)
                {
                    await ActivateProjectAndConversationCoreAsync(nextActive, nextActive.ActiveConversationId, persistCurrentFirst: false);
                }
                else
                {
                    await ActivateEmptyWorkspaceAsync();
                }
                StatusMessage = $"已归档项目：{target.Name}";
            }
            else if (!target.IsArchived && hadNoActive)
            {
                await ActivateProjectAndConversationCoreAsync(target, target.ActiveConversationId, persistCurrentFirst: false);
                StatusMessage = $"已恢复进行中项目：{target.Name}";
            }
            else
            {
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
                StatusMessage = target.IsArchived ? $"已归档项目：{target.Name}" : $"已取消归档：{target.Name}";
            }
        }, _ => CanSwitchProjectOrConversation);

        DeleteProjectCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(async item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            var deletingActive = string.Equals(target.Id, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase);
            if (_projectStore.DeleteProject(target.Id))
            {
                _collapsedProjectIds.Remove(target.Id);
                if (deletingActive)
                {
                    if (_projectStore.ActiveProject is { } nextActive)
                    {
                        await ActivateProjectAndConversationCoreAsync(nextActive, null, persistCurrentFirst: false);
                    }
                    else
                    {
                        await ActivateEmptyWorkspaceAsync();
                    }
                }
                else
                {
                    RebuildProjectSidebarItems();
                }
                StatusMessage = $"已移除项目：{target.Name}";
            }
        }, _ => CanSwitchProjectOrConversation);

        DeleteConversationCommand = new AsyncRelayCommand<DesignConversationItemViewModel>(async item =>
        {
            if (item is null) return;
            var deletingCurrent = string.Equals(item.Id, _activeConversation?.Id, StringComparison.OrdinalIgnoreCase);
            _projectStore.DeleteConversation(item.ProjectId, item.Id);
            var proj = _projectStore.GetProjectById(item.ProjectId) ?? ActiveProject;
            if (proj is not null && deletingCurrent && string.Equals(proj.Id, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase))
            {
                await ActivateProjectAndConversationCoreAsync(proj, proj.ActiveConversationId, persistCurrentFirst: false);
            }
            else
            {
                RebuildProjectSidebarItems();
            }
        }, _ => CanSwitchProjectOrConversation);

        ExportProjectReportCommand = new RelayCommand<DesignProjectItemViewModel>(item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            var path = _projectStore.ExportProjectMarkdownReport(target.Id, AppPaths.ReportsDirectory);
            AppendLog($"[Project] 已导出项目设计报告：{path}");
            StatusMessage = $"已导出项目报告：{Path.GetFileName(path)}（位于 reports 目录）";
            AddAssistantMessage($"已导出项目《{target.Name}》完整设计演进与对话归档报告：`{Path.GetFileName(path)}`（保存在程序 `reports` 文件夹下，可直接用于论文实验与方案整理）。");
            PersistActiveConversationSnapshot();
        });

        ExportProjectWordReportCommand = new RelayCommand<DesignProjectItemViewModel>(item =>
        {
            var target = item?.Record ?? ActiveProject;
            if (target is null) return;
            var path = _projectStore.ExportProjectWordReport(target.Id, AppPaths.ReportsDirectory);
            AppendLog($"[Project] 已导出图文 Word 计算书：{path}");
            StatusMessage = $"已导出图文 Word 计算书：{Path.GetFileName(path)}（位于 reports 目录）";
            AddAssistantMessage($"已生成项目《{target.Name}》图文 Word 设计计算书：`{Path.GetFileName(path)}`（包含截面力学对比、工程规范边界核对清单、多方案对比矩阵、本机 ANSYS 实算留档、结构与有限元配图及版本演进时间线，保存在 `reports` 文件夹）。");
            PersistActiveConversationSnapshot();
        });

        InitializeReleaseDeliveryCommands();
        InitializeParameterWorkbenchCommands();

        ApplyMaterialPresetCommand = new RelayCommand<string>(presetId =>
        {
            var target = ActiveProject;
            if (target is null || string.IsNullOrWhiteSpace(presetId)) return;
            var preset = VehicleMaterialCatalogService.GetPreset(presetId);
            if (preset is null) return;
            var stayedOnWelcome = ShowWelcomeDashboard;
            var parsed = new ParsedMaterialSwitchCommand(
                IsQueryOnly: false,
                PresetId: preset.Id,
                TrussMaterialCode: preset.TrussMaterialCode,
                PortalMaterialCode: preset.PortalMaterialCode,
                GuardrailMaterialCode: preset.GuardrailMaterialCode,
                PlateMaterialCode: preset.PlateMaterialCode,
                SummaryDescription: $"切换为【{preset.Name}】预设");
            if (ApplyMaterialSwitchToProject(target, parsed, out var reply, out var actions))
            {
                SyncMaterialDraftFromActiveProject();
                if (IsMaterialConfigPanelExpanded) ShowDesignStep(2);
                if (stayedOnWelcome)
                {
                    StatusMessage = $"已更新整车用材方案：{preset.Name}（首页三维模型、指标与红线已同步更新）";
                    return;
                }
            }
            AddAssistantMessage(reply, suggestedActions: actions.Count > 0 ? actions : null, sourceBadgeText: "⚙️ 本机工程引擎", sourceKind: "LocalEngine");
            PersistActiveConversationSnapshot();
        });

        SelectWelcomeMaterialPresetCommand = new RelayCommand<string>(presetId =>
        {
            var target = ActiveProject;
            if (target is null || string.IsNullOrWhiteSpace(presetId)) return;
            var preset = VehicleMaterialCatalogService.GetPreset(presetId);
            if (preset is null) return;
            var parsed = new ParsedMaterialSwitchCommand(
                IsQueryOnly: false,
                PresetId: preset.Id,
                TrussMaterialCode: preset.TrussMaterialCode,
                PortalMaterialCode: preset.PortalMaterialCode,
                GuardrailMaterialCode: preset.GuardrailMaterialCode,
                PlateMaterialCode: preset.PlateMaterialCode,
                SummaryDescription: $"选用【{preset.Name}】");
            if (ApplyMaterialSwitchToProject(target, parsed, out _, out _))
            {
                SyncMaterialDraftFromActiveProject();
                StatusMessage = $"已选定整车用材方案：{preset.Name}（上方简报与红线已同步更新，可直接点击第二步开始设计）";
            }
        });

        ToggleMaterialConfigPanelCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            IsMaterialConfigPanelExpanded = !IsMaterialConfigPanelExpanded;
        });

        OpenMaterialConfigPanelCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            SyncMaterialDraftFromActiveProject();
            IsMaterialConfigPanelExpanded = true;
        });

        ToggleAdvancedZoneMaterialCommand = new RelayCommand(() =>
        {
            IsAdvancedZoneMaterialExpanded = !IsAdvancedZoneMaterialExpanded;
        });

        OpenAdvancedZoneMaterialPanelCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            SyncMaterialDraftFromActiveProject();
            IsAdvancedZoneMaterialExpanded = true;
            IsMaterialConfigPanelExpanded = true;
        });

        ApplyCustomZoneMaterialsCommand = new RelayCommand(() =>
        {
            var target = ActiveProject;
            if (target is null) return;
            var stayedOnWelcome = ShowWelcomeDashboard;
            var parsed = new ParsedMaterialSwitchCommand(
                IsQueryOnly: false,
                PresetId: null,
                TrussMaterialCode: SelectedTrussMaterialCode,
                PortalMaterialCode: SelectedPortalMaterialCode,
                GuardrailMaterialCode: SelectedGuardrailMaterialCode,
                PlateMaterialCode: SelectedPlateMaterialCode,
                SummaryDescription: $"主桁架 {SelectedTrussMaterialCode} · 门架 {SelectedPortalMaterialCode} · 护栏 {SelectedGuardrailMaterialCode} · 走道板 {SelectedPlateMaterialCode}");
            if (ApplyMaterialSwitchToProject(target, parsed, out var reply, out var actions))
            {
                SyncMaterialDraftFromActiveProject();
                if (IsMaterialConfigPanelExpanded) ShowDesignStep(2);
                if (stayedOnWelcome)
                {
                    StatusMessage = $"已应用分部位自定义材料：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(target.FiveDomainState)}（首页三维模型、指标与红线已同步更新）";
                    return;
                }
            }
            AddAssistantMessage(reply, suggestedActions: actions.Count > 0 ? actions : null, sourceBadgeText: "⚙️ 本机工程引擎", sourceKind: "LocalEngine");
            PersistActiveConversationSnapshot();
        });

        SearchCustomMaterialWithAiCommand = new AsyncRelayCommand(async () =>
        {
            var grade = (CustomMaterialSearchText ?? string.Empty).Trim();
            if (ActiveProject is null || string.IsNullOrWhiteSpace(grade))
            {
                StatusMessage = "请先在输入框填写要检索的库外材料牌号（如 S355J2、Q295NH、7075-T6）。";
                return;
            }
            var zone = string.IsNullOrWhiteSpace(SelectedLookupTargetZone) ? "Truss" : SelectedLookupTargetZone;
            var zoneLabel = LlmMaterialLookupService.TranslateZoneName(zone);
            IsMaterialConfigPanelExpanded = false;
            CustomMaterialSearchText = string.Empty;
            // Route through the unified chat task pipeline so user IMMEDIATELY sees their message bubble,
            // live "🔍 正在调用大模型检索..." progress bar, Stop button, and automatic scroll-to-bottom!
            var prompt = string.Equals(zone, "CatalogOnly", StringComparison.OrdinalIgnoreCase)
                ? $"检索新材料 {grade}（仅收录进材料库）"
                : $"检索新材料 {grade}（用于{zoneLabel}）";
            if (SendQuickPromptCommand.CanExecute(prompt))
            {
                await SendQuickPromptCommand.ExecuteAsync(prompt);
            }
            else
            {
                await ExecuteAiMaterialLookupCoreAsync(grade, zone, prompt, task: null);
            }
        });

        OpenCurrentProjectModelCommand = new AsyncRelayCommand(OpenCurrentProjectModelFromUiAsync, () => CanSwitchProjectOrConversation);
        OpenProjectModelCommand = new AsyncRelayCommand<DesignProjectItemViewModel>(async item =>
        {
            if (item is not null && !string.Equals(item.Id, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase))
            {
                await SwitchToProjectAsync(item.Id);
            }
            await OpenCurrentProjectModelFromUiAsync();
        }, _ => CanSwitchProjectOrConversation);
        SyncLiveDimensionsCommand = new AsyncRelayCommand(SyncLiveDimensionsFromUiAsync, () => CanSwitchProjectOrConversation);
        SyncSolidWorksMaterialsCommand = new AsyncRelayCommand(SyncSolidWorksMaterialsFromUiAsync, () => CanSwitchProjectOrConversation);
        ToggleVersionPanelCommand = new RelayCommand(() => IsVersionPanelExpanded = !IsVersionPanelExpanded);
        RollbackToVersionCommand = new AsyncRelayCommand<DesignVersionCheckpoint>(QueueVersionRollbackConfirmationAsync, _ => CanSwitchProjectOrConversation);

        // Activate initial or last-used project & conversation synchronously (or clean empty state if 0 projects)
        if (ActiveProject is { } initialProject)
        {
            ActivateProjectAndConversationCoreAsync(initialProject, initialProject.ActiveConversationId, persistCurrentFirst: false)
                .GetAwaiter().GetResult();
        }
        else
        {
            ActivateEmptyWorkspaceAsync().GetAwaiter().GetResult();
        }
    }

    private async Task ActivateEmptyWorkspaceAsync()
    {
        ClearPendingBusinessPlan();
        ClearPendingImageAttachments();
        ClearPendingModificationContext("empty_project_workspace");
        _pendingResetWorkspaceConfirmation = false;
        _chatRetrievalTopic = null;
        _activeConversation = null;
        IsEditingProjectMeta = false;
        IsVersionPanelExpanded = false;
        IsReleasePanelExpanded = false;
        IsParameterWorkbenchExpanded = false;
        IsMaterialConfigPanelExpanded = false;
        IsSideChatPanelExpanded = false;
        IsDatabaseCenterPanelExpanded = false;
        IsCrossSectionPanelExpanded = false;
        _lastModifiedParameterSummary = string.Empty;

        await _workspaceManager.SwitchProjectWorkspaceAsync(
            _workspaceManager.DefaultWorkingModelFolder,
            isDefaultProject: true,
            isMaterialized: false,
            message => AppendGlobalDiagnosticLogOnly(message));

        ChatMessages.Clear();
        _memoryStore.Clear();
        LoadConversationLogEntries([]);

        _suppressDraftPersistence = true;
        try
        {
            UserInput = string.Empty;
        }
        finally
        {
            _suppressDraftPersistence = false;
        }

        SyncVersionHistoryCollection();
        RefreshProjectHudProperties();
        RebuildProjectSidebarItems();
        NotifyUiBusyAndConfirmationChanged();
    }

    private async Task EnsureActiveProjectForIncomingMessageAsync()
    {
        if (_projectStore is null || ActiveProject is not null)
        {
            return;
        }

        var created = _projectStore.CreateProject();
        var conv = _projectStore.LoadOrCreateActiveConversation(created);
        _activeConversation = conv;
        created.ActiveConversationId = conv.Id;

        await _workspaceManager.SwitchProjectWorkspaceAsync(
            created.WorkspaceFolder,
            created.IsDefaultProject,
            created.IsWorkspaceMaterialized,
            message => AppendGlobalDiagnosticLogOnly(message));

        LoadConversationLogEntries(_projectStore.LoadConversationLogs(created.Id, conv.Id));

        SyncVersionHistoryCollection();
        RefreshProjectHudProperties();
        RebuildProjectSidebarItems();
        NotifyTaskIsolationStateChanged();
    }

    private async Task CreateAndSwitchProjectAsync()
    {
        PersistActiveConversationSnapshot();
        var created = _projectStore.CreateProject();
        await ActivateProjectAndConversationCoreAsync(created, created.ActiveConversationId, persistCurrentFirst: false);
        StatusMessage = $"已新建项目“{created.Name}”（概念推演态，按需自动生成独立模型副本）。";
    }

    private async Task ForkAndSwitchProjectAsync(DesignProjectItemViewModel? sourceItem)
    {
        PersistActiveConversationSnapshot();
        var sourceId = sourceItem?.Id ?? ActiveProject?.Id;
        var forked = _projectStore.ForkProject(sourceId);
        await ActivateProjectAndConversationCoreAsync(forked, forked.ActiveConversationId, persistCurrentFirst: false);
        StatusMessage = $"已基于原方案派生新项目“{forked.Name}”（继承 {forked.VersionTag} 截面状态）。";
    }

    private async Task CreateAndSwitchConversationAsync(string? projectId)
    {
        PersistActiveConversationSnapshot();
        if (string.IsNullOrWhiteSpace(projectId) && ActiveProject is null)
        {
            await CreateAndSwitchProjectAsync();
            return;
        }

        var targetProjectId = projectId ?? ActiveProject!.Id;
        if (!string.Equals(targetProjectId, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase))
        {
            _projectStore.SetActiveProject(targetProjectId);
        }

        var active = ActiveProject ?? _projectStore.CreateProject();

        // Prevent creating duplicate empty "新对话" tabs when the active conversation is already completely untouched
        if (string.Equals(active.Id, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase) &&
            ShowWelcomeDashboard &&
            ChatMessages.All(m => !m.IsUser) &&
            LogEntries.Count == 0 &&
            (_activeConversation is null || _activeConversation.Messages.All(m => m.IsSystemWelcomeAnchor)))
        {
            RefreshWelcomeDashboard();
            FocusUserInputRequested?.Invoke();
            StatusMessage = "当前已处于空白新对话，可直接输入设计问题开始。";
            return;
        }

        // Or reuse an existing untouched empty "新对话" in this project instead of piling up duplicates
        var existingEmpty = active.Conversations.FirstOrDefault(c =>
            c.MessageCount == 0 &&
            string.Equals(c.Title, "新对话", StringComparison.Ordinal) &&
            !string.Equals(c.Id, _activeConversation?.Id, StringComparison.OrdinalIgnoreCase));
        if (existingEmpty is not null)
        {
            await ActivateProjectAndConversationCoreAsync(active, existingEmpty.Id, persistCurrentFirst: false);
            FocusUserInputRequested?.Invoke();
            StatusMessage = $"已切回项目“{active.Name}”现有的空白新对话，可直接提问。";
            return;
        }

        var conv = _projectStore.CreateConversation(active.Id);
        await ActivateProjectAndConversationCoreAsync(active, conv.Id, persistCurrentFirst: false);
        StatusMessage = $"已在项目“{active.Name}”下开启新跟进对话（共享 {active.VersionTag} 结构快照）。";
    }

    private async Task SwitchToProjectAsync(string projectId)
    {
        if (string.Equals(projectId, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase))
        {
            return;
        }

        var target = _projectStore.GetProjectById(projectId);
        if (target is null)
        {
            return;
        }

        await ActivateProjectAndConversationCoreAsync(target, target.ActiveConversationId, persistCurrentFirst: true);
        StatusMessage = $"已切换至项目“{target.Name}”（{target.VersionTag}）。";
    }

    private async Task SwitchToConversationAsync(string projectId, string conversationId)
    {
        if (string.Equals(projectId, ActiveProject?.Id, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(conversationId, _activeConversation?.Id, StringComparison.OrdinalIgnoreCase))
        {
            return;
        }

        var targetProj = _projectStore.GetProjectById(projectId) ?? ActiveProject;
        if (targetProj is null)
        {
            return;
        }

        await ActivateProjectAndConversationCoreAsync(targetProj, conversationId, persistCurrentFirst: true);
        StatusMessage = $"已加载历史对话“{_activeConversation?.Title ?? "新对话"}”。";
    }

    private async Task ActivateProjectAndConversationCoreAsync(
        DesignProjectRecord project,
        string? conversationId,
        bool persistCurrentFirst)
    {
        if (persistCurrentFirst && _activeConversation is not null)
        {
            PersistActiveConversationSnapshot();
        }

        ClearPendingBusinessPlan();
        ClearPendingImageAttachments();
        ClearPendingModificationContext("project_or_conversation_switch");
        _pendingResetWorkspaceConfirmation = false;
        _chatRetrievalTopic = null;

        _projectStore.SetActiveProject(project.Id);

        await _workspaceManager.SwitchProjectWorkspaceAsync(
            project.WorkspaceFolder,
            project.IsDefaultProject,
            project.IsWorkspaceMaterialized,
            message => AppendGlobalDiagnosticLogOnly(message));

        var targetConv = (!string.IsNullOrWhiteSpace(conversationId)
            ? _projectStore.TryLoadConversation(project.Id, conversationId)
            : null) ?? _projectStore.LoadOrCreateActiveConversation(project);

        _activeConversation = targetConv;
        project.ActiveConversationId = targetConv.Id;

        LoadConversationLogEntries(_projectStore.LoadConversationLogs(project.Id, targetConv.Id));

        _lastModifiedParameterSummary = project.CurrentVersionNumber > 0
            ? (project.VersionHistory.LastOrDefault()?.Summary ?? project.VersionBadgeText)
            : string.Empty;

        IsChatBriefingExpanded = false;
        ChatMessages.Clear();
        _memoryStore.RestoreFromPersisted(targetConv.Turns, targetConv.Actions);

        if (targetConv.Messages.Count > 0)
        {
            foreach (var msg in targetConv.Messages)
            {
                ChatMessages.Add(msg.ToRuntimeChatMessage());
            }
        }
        else
        {
            AddWelcomeAnchorMessage(BuildWelcomeMessage());
            PersistActiveConversationSnapshot();
        }

        _suppressDraftPersistence = true;
        try
        {
            UserInput = targetConv.DraftInput ?? string.Empty;
        }
        finally
        {
            _suppressDraftPersistence = false;
        }

        SyncVersionHistoryCollection();
        RefreshProjectHudProperties();
        RebuildProjectSidebarItems();
        NotifyTaskIsolationStateChanged();
    }

    private void PersistActiveConversationSnapshot(string? latestUserInputForAutoTitle = null)
    {
        if (_projectStore is null || _activeConversation is null || ActiveProject is not { } active)
        {
            return;
        }

        if (!string.IsNullOrWhiteSpace(latestUserInputForAutoTitle))
        {
            active.Metrics.TotalUserTurns++;
            _projectStore.AutoUpdateConversationTitleIfDefault(active, _activeConversation, latestUserInputForAutoTitle);
        }

        _activeConversation.DraftInput = _userInput ?? string.Empty;
        // A stream is provisional until parsing and citation checks have completed.
        var preview = TryGetActiveTaskForCurrentView()?.StreamingPreview;
        _activeConversation.Messages = ChatMessages.Where(m => !ReferenceEquals(m, preview))
            .Select(PersistedChatMessage.FromRuntimeChatMessage).ToList();
        _activeConversation.Turns = _memoryStore.ExportPersistedTurns();
        _activeConversation.Actions = _memoryStore.ExportPersistedActions();

        _projectStore.SaveConversationState(active, _activeConversation);
        SaveActiveConversationLogsSnapshot();
        OnPropertyChanged(nameof(CurrentProjectHeaderBadge));
        OnPropertyChanged(nameof(CurrentLogScopeSummary));
        UpdateSidebarConversationItemInPlace();
    }

    private void SaveActiveConversationLogsSnapshot()
    {
        if (_projectStore is null || _activeConversation is null || ActiveProject is not { } active)
        {
            return;
        }

        _projectStore.SaveConversationLogs(active.Id, _activeConversation.Id, LogEntries);
    }

    private void SaveDraftInputIfReady()
    {
        if (_suppressDraftPersistence || _projectStore is null || _activeConversation is null)
        {
            return;
        }

        _activeConversation.DraftInput = _userInput ?? string.Empty;
    }

    private async Task OpenCurrentProjectModelFromUiAsync()
    {
        if (IsCadExclusiveOperationRunning)
        {
            return;
        }

        await EnsureActiveProjectForIncomingMessageAsync();
        var parse = new LlmParseResult
        {
            Actions = ["open_working_model"],
            Commands = ["open_working_model"]
        };
        _lastSubmittedInput = "打开当前项目工作模型";
        AddUserMessage("打开当前项目工作模型");
        PersistActiveConversationSnapshot("打开当前项目工作模型");
        var task = BeginConversationTask("正在准备工作区并打开 SolidWorks 工作模型（三维操作期间暂不可切换项目）...", isCadExclusive: true);
        try
        {
            await HandleParsedResultAsync(parse, string.Empty, "打开当前项目工作模型", isConfirmedCadPlan: true, task: task);
        }
        catch (OperationCanceledException)
        {
            const string cancelMsg = "已取消打开 SolidWorks 模型操作。";
            AppendLogForTask(task, "[SolidWorks] 用户取消打开工作模型。");
            AddAssistantMessageForTask(task, cancelMsg, roleDisplay: "系统");
            StatusMessage = cancelMsg;
            PersistActiveConversationSnapshot();
        }
        finally
        {
            EndConversationTask(task);
            RefreshProjectHudProperties();
            RebuildProjectSidebarItems();
        }
    }

    private async Task SyncLiveDimensionsFromUiAsync()
    {
        var synced = await RefreshLiveCadDimensionsSilentlyAsync(forceLog: true);
        if (synced)
        {
            var msg = $"已从当前打开的 SolidWorks 工作模型同步实测杆件截面尺寸（外宽×外高×壁厚）：\n" +
                      $"- {CurrentUpperChordHud}\n- {CurrentLowerChordHud}";
            StatusMessage = "已同步 SolidWorks 实时杆件截面尺寸。";
            AddAssistantMessage(msg);
            AppendConversationHistory("同步实测尺寸", msg);
        }
        else
        {
            StatusMessage = "当前未检测到已挂载的本项目 SolidWorks 总装配，展示已保存的截面尺寸。";
            AddAssistantMessage($"当前 SolidWorks 尚未打开本项目的总装配体，当前保存的杆件截面尺寸（外宽×外高×壁厚）为：\n" +
                                $"- {CurrentUpperChordHud}\n- {CurrentLowerChordHud}\n" +
                                "如需实测核对，可直接发消息“打开当前模型”。");
            PersistActiveConversationSnapshot();
        }
    }

    private async Task SyncSolidWorksMaterialsFromUiAsync()
    {
        if (IsCadExclusiveOperationRunning)
        {
            return;
        }

        await EnsureActiveProjectForIncomingMessageAsync();
        if (ActiveProject is not { } target)
        {
            return;
        }

        // If the right-side material panel has unapplied draft edits, validate & apply them first so 3D writeback always uses what user selected
        if (IsMaterialConfigPanelExpanded)
        {
            var cur = target.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var draftChanged =
                !string.Equals(SelectedTrussMaterialCode, cur.TrussMaterialCode, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(SelectedPortalMaterialCode, cur.PortalMaterialCode, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(SelectedGuardrailMaterialCode, cur.GuardrailMaterialCode, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(SelectedPlateMaterialCode, cur.EffectivePlateMaterialCode, StringComparison.OrdinalIgnoreCase);

            if (draftChanged)
            {
                if (MaterialDraftHasError)
                {
                    StatusMessage = "当前右侧选材草稿存在规范冲突，请先修正红色提示后再同步到 SolidWorks。";
                    return;
                }

                var parsed = new ParsedMaterialSwitchCommand(
                    IsQueryOnly: false,
                    PresetId: null,
                    TrussMaterialCode: SelectedTrussMaterialCode,
                    PortalMaterialCode: SelectedPortalMaterialCode,
                    GuardrailMaterialCode: SelectedGuardrailMaterialCode,
                    PlateMaterialCode: SelectedPlateMaterialCode,
                    SummaryDescription: $"主桁架 {SelectedTrussMaterialCode} · 门架 {SelectedPortalMaterialCode} · 护栏 {SelectedGuardrailMaterialCode} · 走道板 {SelectedPlateMaterialCode}");
                if (!ApplyMaterialSwitchToProject(target, parsed, out var errReply, out var errActions))
                {
                    AddAssistantMessage(errReply, suggestedActions: errActions.Count > 0 ? errActions : null);
                    PersistActiveConversationSnapshot();
                    return;
                }
                SyncMaterialDraftFromActiveProject();
            }

            IsMaterialConfigPanelExpanded = false;
        }

        const string prompt = "同步材料到 SolidWorks 三维模型";
        if (SendQuickPromptCommand.CanExecute(prompt))
        {
            await SendQuickPromptCommand.ExecuteAsync(prompt);
        }
        else
        {
            await ExecuteSolidWorksMaterialSyncCoreAsync(prompt, task: null);
        }
    }

    private async Task<bool> RefreshLiveCadDimensionsSilentlyAsync(bool forceLog = false)
    {
        if (ActiveProject is not { } active ||
            _solidWorksService is not SolidWorksService liveCad ||
            !IsActiveDocumentInCurrentProjectWorkspace())
        {
            return false;
        }

        var enabledMembers = _editableTrussMemberCatalogService.GetEnabledMembers().ToArray();
        var measured = await liveCad.TryReadLiveMemberSectionsAsync(
            enabledMembers,
            forceLog ? message => AppendLog(message) : null);

        if (measured.Count == 0)
        {
            return false;
        }

        _projectStore.UpdateLiveMeasuredSections(active, measured);
        RefreshProjectHudProperties();
        RebuildProjectSidebarItems();
        return true;
    }

    private async Task QueueVersionRollbackConfirmationAsync(DesignVersionCheckpoint? targetCheckpoint)
    {
        if (targetCheckpoint is null || ActiveProject is not { } active)
        {
            return;
        }

        var diffSegments = new List<string>();
        var rollbackSteps = new List<(string CommandText, List<LlmParsedParameter> Parameters, string Label)>();

        if (!SpecsEqual(active.UpperChord, targetCheckpoint.UpperChord))
        {
            var u = targetCheckpoint.UpperChord;
            var label = $"上弦杆 -> {u.SpecText}";
            diffSegments.Add(label);
            var upperParams = new List<LlmParsedParameter>
            {
                new() { Name = "truss_top_chord_section_width", DisplayName = "上弦杆截面宽度", Value = JsonSerializerHelperToElement(u.WidthMm), Unit = "mm", Target = ["solidworks"] },
                new() { Name = "truss_top_chord_section_height", DisplayName = "上弦杆截面高度", Value = JsonSerializerHelperToElement(u.HeightMm), Unit = "mm", Target = ["solidworks"] },
                new() { Name = "truss_top_chord_wall_thickness", DisplayName = "上弦杆壁厚", Value = JsonSerializerHelperToElement(u.ThicknessMm), Unit = "mm", Target = ["solidworks"] }
            };
            rollbackSteps.Add(($"把桁架上弦杆截面改成 {u.WidthMm:0.##}x{u.HeightMm:0.##}x{u.ThicknessMm:0.##}", upperParams, label));
        }

        var lowerChordChanged = !SpecsEqual(active.LowerChord, targetCheckpoint.LowerChord);
        if (lowerChordChanged)
        {
            var lc = targetCheckpoint.LowerChord;
            var label = $"下弦杆 -> {lc.SpecText}";
            diffSegments.Add(label);
            var lowerParams = new List<LlmParsedParameter>
            {
                new() { Name = "truss_bottom_chord_section_width", DisplayName = "下弦杆截面宽度", Value = JsonSerializerHelperToElement(lc.WidthMm), Unit = "mm", Target = ["solidworks"] },
                new() { Name = "truss_bottom_chord_section_height", DisplayName = "下弦杆截面高度", Value = JsonSerializerHelperToElement(lc.HeightMm), Unit = "mm", Target = ["solidworks"] },
                new() { Name = "truss_bottom_chord_wall_thickness", DisplayName = "下弦杆壁厚", Value = JsonSerializerHelperToElement(lc.ThicknessMm), Unit = "mm", Target = ["solidworks"] }
            };
            rollbackSteps.Add(($"把桁架下弦杆截面改成 {lc.WidthMm:0.##}x{lc.HeightMm:0.##}x{lc.ThicknessMm:0.##}", lowerParams, label));
        }
        else if (!SpecsEqual(active.LowerTruss, targetCheckpoint.LowerTruss))
        {
            var lt = targetCheckpoint.LowerTruss;
            var label = $"下桁架 -> {lt.SpecText}";
            diffSegments.Add(label);
            var ltParams = new List<LlmParsedParameter>
            {
                new() { Name = "lower_truss_section_width", DisplayName = "下桁架截面宽度", Value = JsonSerializerHelperToElement(lt.WidthMm), Unit = "mm", Target = ["solidworks"] },
                new() { Name = "lower_truss_section_height", DisplayName = "下桁架截面高度", Value = JsonSerializerHelperToElement(lt.HeightMm), Unit = "mm", Target = ["solidworks"] },
                new() { Name = "lower_truss_wall_thickness", DisplayName = "下桁架壁厚", Value = JsonSerializerHelperToElement(lt.ThicknessMm), Unit = "mm", Target = ["solidworks"] }
            };
            rollbackSteps.Add(($"把下桁架改成 {lt.WidthMm:0.##}x{lt.HeightMm:0.##}x{lt.ThicknessMm:0.##}", ltParams, label));
        }

        if (rollbackSteps.Count == 0)
        {
            StatusMessage = $"当前结构参数已与 {targetCheckpoint.VersionTag} 一致，无需回退。";
            return;
        }

        var builtPlans = new List<QueuedRollbackStep>();
        foreach (var step in rollbackSteps)
        {
            if (_trussMemberCommandParser.TryParse(step.CommandText, out _) &&
                TryBuildDeterministicRollbackPlan(step.CommandText, step.Parameters, out var stepPlan))
            {
                builtPlans.Add(new QueuedRollbackStep(step.CommandText, stepPlan, step.Label));
            }
        }

        if (builtPlans.Count == 0)
        {
            StatusMessage = $"未能为 {targetCheckpoint.VersionTag} 构建可执行的回退计划。";
            return;
        }

        AddUserMessage($"回退至 {targetCheckpoint.VersionTag}（{string.Join("，", diffSegments)}）");
        _pendingFollowUpRollbackSteps.Clear();
        for (var i = 1; i < builtPlans.Count; i++)
        {
            _pendingFollowUpRollbackSteps.Add(builtPlans[i]);
        }

        var primaryStep = builtPlans[0];
        _lastSubmittedInput = primaryStep.CommandText;
        BindParameters(primaryStep.Plan);
        QueueBusinessPlanForConfirmation(primaryStep.Plan, $"回退至 {targetCheckpoint.VersionTag}");

        await Task.CompletedTask;
    }

    private bool TryBuildDeterministicRollbackPlan(
        string commandText,
        List<LlmParsedParameter> fallbackParameters,
        out LlmParseResult plan)
    {
        if (TryBuildDeterministicLowerTrussParseResult(commandText, out plan) ||
            TryBuildDeterministicLowerChordParseResult(commandText, out plan) ||
            TryBuildDeterministicUpperChordParseResult(commandText, out plan, out _))
        {
            return true;
        }

        plan = new LlmParseResult
        {
            Actions = ["update_solidworks_dimensions"],
            Commands = ["update_solidworks_dimensions"],
            Parameters = fallbackParameters,
            NeedConfirmation = true
        };
        return true;
    }

    private static System.Text.Json.JsonElement JsonSerializerHelperToElement(decimal value)
    {
        using var doc = System.Text.Json.JsonDocument.Parse(value.ToString(CultureInfo.InvariantCulture));
        return doc.RootElement.Clone();
    }

    private static bool SpecsEqual(MemberSectionSpecRecord a, MemberSectionSpecRecord b) =>
        a.WidthMm == b.WidthMm && a.HeightMm == b.HeightMm && a.ThicknessMm == b.ThicknessMm;

    private bool IsActiveDocumentInCurrentProjectWorkspace(string? activeDocPath = null)
    {
        var path = activeDocPath;
        if (string.IsNullOrWhiteSpace(path) &&
            !_solidWorksService.TryGetActiveDocumentInfoWithoutStartingSolidWorks(out path))
        {
            return false;
        }

        if (string.IsNullOrWhiteSpace(path) || string.IsNullOrWhiteSpace(_workspaceManager.WorkingModelFolder))
        {
            return false;
        }

        var fullDoc = Path.GetFullPath(path);
        var fullWork = Path.TrimEndingDirectorySeparator(Path.GetFullPath(_workspaceManager.WorkingModelFolder)) + Path.DirectorySeparatorChar;
        return fullDoc.StartsWith(fullWork, StringComparison.OrdinalIgnoreCase);
    }

    private void RecordConfirmedModificationIntoProject(LlmParseResult? parseResult, string summary)
    {
        if (_projectStore is null)
        {
            return;
        }

        (decimal? W, decimal? H, decimal? T)? upper = null;
        (decimal? W, decimal? H, decimal? T)? lowerChord = null;
        (decimal? W, decimal? H, decimal? T)? lowerTruss = null;

        if (!string.IsNullOrWhiteSpace(_lastSubmittedInput) &&
            _trussMemberCommandParser.TryParse(_lastSubmittedInput, out var trussParsed))
        {
            if (trussParsed.TargetMemberIds.Any(id => string.Equals(id, "upper_chord", StringComparison.OrdinalIgnoreCase)))
            {
                upper = (trussParsed.Width, trussParsed.Height, trussParsed.Thickness);
            }

            if (trussParsed.TargetMemberIds.Any(id => id.StartsWith("lower_chord", StringComparison.OrdinalIgnoreCase)))
            {
                lowerChord = (trussParsed.Width, trussParsed.Height, trussParsed.Thickness);
                if (trussParsed.Width.HasValue && trussParsed.Height.HasValue)
                {
                    lowerTruss = (trussParsed.Width, trussParsed.Height, trussParsed.Thickness);
                }
            }

            if (trussParsed.TargetMemberIds.Any(id => string.Equals(id, "lower_truss", StringComparison.OrdinalIgnoreCase)))
            {
                lowerTruss = (trussParsed.Width, trussParsed.Height, trussParsed.Thickness);
                lowerChord ??= lowerTruss;
            }
        }
        else if (parseResult?.Parameters is { Count: > 0 })
        {
            decimal? uw = null, uh = null, ut = null, lw = null, lh = null, lt = null;
            foreach (var p in parseResult.Parameters)
            {
                var v = TryGetDecimalValue(p.Value);
                if (v is null) continue;
                var n = NormalizeIntentText($"{p.Name}{p.DisplayName}");
                if (n.Contains("上弦") && n.Contains("宽")) uw = v;
                else if (n.Contains("上弦") && n.Contains("高")) uh = v;
                else if (n.Contains("上弦") && n.Contains("厚")) ut = v;
                else if (n.Contains("下弦") && n.Contains("宽")) lw = v;
                else if (n.Contains("下弦") && n.Contains("高")) lh = v;
                else if (n.Contains("下弦") && n.Contains("厚")) lt = v;
            }
            if (uw.HasValue || uh.HasValue || ut.HasValue) upper = (uw, uh, ut);
            if (lw.HasValue || lh.HasValue || lt.HasValue) lowerChord = (lw, lh, lt);
        }

        if (ActiveProject is not { } active)
        {
            return;
        }

        _projectStore.RecordConfirmedModification(active, summary, upper, lowerChord, lowerTruss);
        active.FiveDomainState = LlmWpfPrototype.Services.Simulation.CadCaeApdlSyncService.BuildUnifiedState(active);
        TrySyncProjectToApdlAfterCadCommit(active, task: null);
        SyncVersionHistoryCollection();
        RefreshProjectHudProperties();
        RebuildProjectSidebarItems();
        NotifyTaskIsolationStateChanged();
    }

    private string BuildProjectLongTermMemoryPromptBlock()
    {
        if (_projectStore is null || ActiveProject is not { } p)
        {
            return string.Empty;
        }

        var sb = new StringBuilder();
        sb.AppendLine("【当前持续设计项目长期记忆（跨会话持久保持）】");
        sb.AppendLine($"- 当前项目名称：{p.Name}（当前版本：{p.VersionTag}，累计已确认改模 {p.Metrics.ConfirmedCadModifications} 次）");
        sb.AppendLine($"- 项目设计目标与约束备注：{p.DesignGoalSummary}");
        if (p.VersionHistory.Count > 1)
        {
            var recent = p.VersionHistory.TakeLast(4).Select(v => $"{v.VersionTag}({v.Summary})");
            sb.AppendLine($"- 项目版本演进轨迹：{string.Join(" -> ", recent)}");
        }

        return sb.ToString().TrimEnd();
    }

    private string BuildLiveStructureDimensionsPromptBlock()
    {
        if (_projectStore is null)
        {
            return string.Empty;
        }

        var upper = ActiveProject?.UpperChord ?? MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆");
        var lower = ActiveProject?.LowerChord ?? MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆");
        var sb = new StringBuilder();
        sb.AppendLine("【当前项目结构截面尺寸状态（回答“现在尺寸是多少”等问题时的直接权威依据；注：下弦杆与下桁架为同一组下部主弦杆，对外统一称“下弦杆”）】");
        foreach (var item in new[] { upper, lower })
        {
            sb.AppendLine(
                $"- {item.MemberName}截面尺寸：外宽 {item.WidthMm:0.##} mm × 外高 {item.HeightMm:0.##} mm × 壁厚 {item.ThicknessMm:0.##} mm（来源：{item.Source}）");
        }

        var upperM = upper.Mechanics;
        sb.AppendLine(
            $"- 当前关联几何状态：上弦横向联动红管长度 = {upperM.LinkedUpperRedTubeLengthMm:0.##} mm；中部水平通道有效通行净宽 = {upperM.EffectiveHorizontalWalkwayWidthMm:0.##} mm（名义 1270 mm）。");

        var fiveState = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var trussMat = VehicleMaterialCatalogService.GetMaterial(fiveState.TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(fiveState.PortalMaterialCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(fiveState.GuardrailMaterialCode, trussMat.Code);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(
            fiveState.EffectivePlateMaterialCode,
            fiveState.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            trussMat.Code, portalMat.Code, guardMat.Code, plateMat.Code);

        sb.AppendLine($"- 当前分部位实时选材（回答方案优化或分析当前材料时必须以本项为最高事实依据）：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(fiveState)}");
        sb.AppendLine($"  * 主桁架/法兰：{trussMat.Code}（{trussMat.DisplayName}，E={trussMat.ElasticModulusMpa:0} MPa，ρ={trussMat.DensityKgPerM3:0} kg/m³，组合 A/B/C 许用 {trussMat.AllowableComboAMpa:0.0}/{trussMat.AllowableComboBMpa:0.0}/{trussMat.AllowableComboCMpa:0.0} MPa）");
        sb.AppendLine($"  * 顶部轨道门架：{portalMat.Code}；安全防护栏杆：{guardMat.Code}；走道花纹板：{plateMat.Code}（3.5 kN 局部踩踏最小板厚 ≥ {plateMat.MinWalkwayPlateMm:0.#} mm）");
        sb.AppendLine($"  * 当前材质对应挠度红线（JT/T 1430 表 3）：悬臂纯活载 ≤ {matVal.CantileverLiveDeflectionLimitMm:0.00} mm（{(trussMat.IsAluminum ? "铝桁架 L'/250" : "钢桁架 L'/400")}），悬臂总挠度 ≤ {matVal.CantileverTotalDeflectionLimitMm:0.00} mm，跨中 ≤ {matVal.MidspanLiveDeflectionLimitMm:0.00} mm。");
        sb.AppendLine($"- 当前整车 8 域完整参数与 V5 工况边界：{fiveState.CompactSummary}；额定活载 {fiveState.RatedLiveLoadKg:0} kg；工作风压 {fiveState.WindPressurePa:0} Pa（{fiveState.WindLevelLabel}）；护栏外廓 {fiveState.GuardrailB:0.#}×{fiveState.GuardrailB:0.#}×{fiveState.GuardrailT:0.#} mm；疲劳级别 {fiveState.FatigueWorkClass}；腐蚀环境 {fiveState.CorrosionLevel}。");
        if (!string.Equals(trussMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(plateMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(portalMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(guardMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase))
        {
            sb.AppendLine($"- 【异材一致性硬约束】当前项目已切换为非全钢基线配置（主桁架 {trussMat.Code} / 门架 {portalMat.Code} / 护栏 {guardMat.Code} / 走道板 {plateMat.Code}）；下文若出现平台全钢 Q355B 或 5052 铝板实算参考表，仅作历史钢车对照，严禁直接套用为当前配置的实算结论，也不得将当前选定的走道板牌号 {plateMat.Code} 误称为其他牌号。");
        }
        return sb.ToString().TrimEnd();
    }

    private void SyncVersionHistoryCollection()
    {
        ActiveVersionHistory.Clear();
        if (_projectStore is null || ActiveProject is not { } active) return;
        foreach (var cp in active.VersionHistory.AsEnumerable().Reverse())
        {
            ActiveVersionHistory.Add(cp);
        }
    }

    private void RefreshProjectHudProperties()
    {
        OnPropertyChanged(nameof(ActiveProject));
        OnPropertyChanged(nameof(HasActiveProject));
        OnPropertyChanged(nameof(HasNoActiveProject));
        OnPropertyChanged(nameof(ArchivedProjectCount));
        OnPropertyChanged(nameof(HasArchivedProjectsOnly));
        OnPropertyChanged(nameof(EmptyWorkspaceHeadline));
        OnPropertyChanged(nameof(EmptyWorkspaceSubtitle));
        OnPropertyChanged(nameof(ActiveProjectDisplayName));
        OnPropertyChanged(nameof(ActiveProjectStageBadge));
        OnPropertyChanged(nameof(ActiveProjectIsFrozen));
        OnPropertyChanged(nameof(ActiveProjectMaterialSummary));
        OnPropertyChanged(nameof(ActiveProjectMaterialShortBadge));
        OnPropertyChanged(nameof(ActiveMaterialPresetId));
        OnPropertyChanged(nameof(IsAllSteelPresetActive));
        OnPropertyChanged(nameof(IsSteelTrussAlDeckPresetActive));
        OnPropertyChanged(nameof(IsAlTrussSteelPortalPresetActive));
        OnPropertyChanged(nameof(IsSolidWorksMaterialSynced));
        OnPropertyChanged(nameof(SolidWorksMaterialSyncStatusText));
        OnPropertyChanged(nameof(SolidWorksMaterialSyncTooltip));
        if (!IsMaterialConfigPanelExpanded)
        {
            SyncMaterialDraftFromActiveProject();
        }
        OnPropertyChanged(nameof(HasZeroProjects));
        OnPropertyChanged(nameof(ShowEmptyProjectsState));
        OnPropertyChanged(nameof(EmptyProjectsHintText));
        OnPropertyChanged(nameof(CurrentProjectHeaderBadge));
        OnPropertyChanged(nameof(CurrentProjectGoalText));
        OnPropertyChanged(nameof(CurrentVersionTag));
        OnPropertyChanged(nameof(CurrentUpperChordHud));
        OnPropertyChanged(nameof(CurrentLowerChordHud));
        OnPropertyChanged(nameof(CurrentLowerTrussHud));
        OnPropertyChanged(nameof(CurrentProjectWorkspaceSummary));
        OnPropertyChanged(nameof(CurrentLogScopeSummary));
        RefreshReleaseDeliveryHud();
        if (!IsParameterWorkbenchExpanded && !_draftPrepared)
        {
            SyncParameterDraftFromActiveProject();
        }
        OnPropertyChanged(nameof(ActiveParameterShortBadge));
        RefreshWelcomeDashboard();
    }

    private void RebuildProjectSidebarItems()
    {
        if (_projectStore is null) return;

        var keyword = (_projectSearchKeyword ?? string.Empty).Trim();
        var query = _projectStore.Projects.AsEnumerable();

        if (IsFilterActive)
        {
            query = query.Where(p => !p.IsArchived);
        }
        else if (IsFilterArchived)
        {
            query = query.Where(p => p.IsArchived);
        }

        if (!string.IsNullOrWhiteSpace(keyword))
        {
            query = query.Where(p =>
                p.Name.Contains(keyword, StringComparison.OrdinalIgnoreCase) ||
                p.VersionBadgeText.Contains(keyword, StringComparison.OrdinalIgnoreCase) ||
                p.Conversations.Any(c => c.Title.Contains(keyword, StringComparison.OrdinalIgnoreCase)));
        }

        var ordered = query
            .OrderByDescending(p => p.IsPinned)
            .ThenByDescending(p => p.UpdatedAt)
            .ToList();

        FilteredProjects.Clear();
        var activeId = ActiveProject?.Id;
        foreach (var proj in ordered)
        {
            var isProjActive = !string.IsNullOrWhiteSpace(activeId) &&
                               string.Equals(proj.Id, activeId, StringComparison.OrdinalIgnoreCase);
            var vm = new DesignProjectItemViewModel
            {
                Record = proj,
                IsActive = isProjActive,
                IsExpanded = !_collapsedProjectIds.Contains(proj.Id)
            };

            foreach (var conv in proj.Conversations.OrderByDescending(c => c.UpdatedAt))
            {
                vm.Conversations.Add(new DesignConversationItemViewModel
                {
                    Id = conv.Id,
                    ProjectId = proj.Id,
                    Title = conv.Title,
                    UpdatedAt = conv.UpdatedAt,
                    IsSelected = isProjActive && string.Equals(conv.Id, _activeConversation?.Id, StringComparison.OrdinalIgnoreCase)
                });
            }

            FilteredProjects.Add(vm);
        }

        OnPropertyChanged(nameof(HasActiveProject));
        OnPropertyChanged(nameof(HasNoActiveProject));
        OnPropertyChanged(nameof(HasZeroProjects));
        OnPropertyChanged(nameof(ArchivedProjectCount));
        OnPropertyChanged(nameof(HasArchivedProjectsOnly));
        OnPropertyChanged(nameof(EmptyWorkspaceHeadline));
        OnPropertyChanged(nameof(EmptyWorkspaceSubtitle));
        OnPropertyChanged(nameof(ShowEmptyProjectsState));
        OnPropertyChanged(nameof(EmptyProjectsHintText));
    }

    private void UpdateSidebarConversationItemInPlace()
    {
        if (ActiveProject is not { } active)
        {
            return;
        }

        var projVm = FilteredProjects.FirstOrDefault(p => string.Equals(p.Id, active.Id, StringComparison.OrdinalIgnoreCase));
        if (projVm is null)
        {
            RebuildProjectSidebarItems();
            return;
        }

        projVm.RefreshMetadata();
        var convVm = projVm.Conversations.FirstOrDefault(c => string.Equals(c.Id, _activeConversation?.Id, StringComparison.OrdinalIgnoreCase));
        if (convVm is not null && _activeConversation is not null)
        {
            convVm.Title = _activeConversation.Title;
            convVm.UpdatedAt = _activeConversation.UpdatedAt;
        }
    }
}
