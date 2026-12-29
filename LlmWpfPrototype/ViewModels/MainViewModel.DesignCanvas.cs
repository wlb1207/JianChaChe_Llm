using System.Globalization;
using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Presentation;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Knowledge;
using LlmWpfPrototype.Services.Rag;

namespace LlmWpfPrototype.ViewModels;

public sealed record CanvasKnowledgeRow(string Label, int Stock, int Hits, string Title, string Evidence)
{
    public bool HasEvidence => Hits > 0 && !string.IsNullOrWhiteSpace(Evidence);
    public string Excerpt => Evidence.Split('\n')[0];
    public string Provenance => string.Join("\n", Evidence.Split('\n').Skip(1));
}

public sealed partial class MainViewModel
{
    private int _designCanvasStep = 1;
    private string? _canvasConversation;
    private (decimal Mid, decimal Inclined, decimal Kick)? _sectionPlateOverride;
    private double? _sectionWindOverride;
    private bool _resetSectionWhenIdle;
    private bool _draftPrepared;
    private string _draftMessage = "";
    public string CsDraftMessage { get => _draftMessage; private set => SetProperty(ref _draftMessage, value); }
    public bool CsCanUseNativeTemplate => !CsEstimatedReference && !CsNeedsProfile && CsFrozenLayout.IsMotherTemplate;
    public string CsReportScope => CsFrozenLayout.CustomAngleMode
        ? "概念静力方案未写入母型项目。仅可查看已存项目记录，不能将其作为当前构型的验收依据。"
        : CsRoutesToL4 ? "请在 L4 中导出当前方案。独立校核结果未写入母型项目。"
        : "报告记录已保存的项目状态。当前草稿须单独核验，导出不代表整车验证或工程放行。";
    private string _lastSectionMaterial = "";
    private IReadOnlyList<CanvasKnowledgeRow> _csKnowledgeRows = [];
    private static readonly Lazy<(int Packs, int Rules, int Total, int Clean, Dictionary<string, int> Stores)> Stock = new(() =>
    {
        try
        {
            var rows = new UnifiedEngineeringKnowledgeService(includeUserData: false).Inventory();
            var rules = rows["standards"];
            var clean = rows["cases"].Count(h => h.Provenance.StartsWith("CLEAN_0A_3A / ARCHIVED", StringComparison.Ordinal));
            var root = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!,
                "..", "..", "LlmWpfPrototype"));
            if (new KnowledgeBaseLoader(root).TryLoadAllKnowledgeDocuments(out _, out var packs, out _, out _))
                return (packs.Count, rules.Length, rows.Values.Sum(a => a.Length), clean, rows.ToDictionary(x => x.Key, x => x.Value.Length));
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException or System.Text.Json.JsonException) { }
        return (0, 0, 0, 0, []);
    });

    public string CsKnowledgeReady => Stock.Value.Total > 0
        ? $"{Stock.Value.Packs} 本规范 / {Stock.Value.Total} 条知识已就绪" : "知识库待核对";
    public string CsKnowledgeStock => $"{Stock.Value.Packs} 本规范  /  {Stock.Value.Rules} 条规则  /  {Stock.Value.Total} 条知识";
    public string CsCleanCaseCount => $"{Stock.Value.Clean} 条已校验实算案例";
    public string CsWebStatus => WebKnowledgeFallbackService.IsDisabled ? "本次离线 · 联网已禁用" : "未命中时自动联网";
    public IReadOnlyList<CanvasKnowledgeRow> CsKnowledgeRows => _csKnowledgeRows;

    private string CurrentSectionQuery()
    {
        if (!HasCurrentSectionConversation)
            return string.IsNullOrWhiteSpace(CsPromptText) ? "桥梁断面 拓扑 倾角" : CsPromptText;
        // A dimension such as 11 m must not match an unrelated "Table 11".
        // Query against the current bridge and recognized constraints as well
        // as this turn, including after a short follow-up.
        var terms = System.Text.RegularExpressions.Regex.Replace(CsPromptText,
            @"(?<![a-zA-Z0-9])\d+(?:\.\d+)?\s*(?:毫米|厘米|米|mm|cm|m|吨|kN|kg|千牛|度|°)(?![a-zA-Z])", " ",
            System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        var names = string.Join(" ", CsDimensions.Where(d => !d.Reference && !d.Missing).Select(d => d.Name));
        var rail = CsIsFixedRail ? "固定轨距" : CsIsFreeRail ? "自由布轨" : "";
        return $"{CsBridgeKind} 桥梁断面 检查车 {rail} {names} {terms} {CsBraceTopology} 斜臂倾角";
    }

    private void ShowKnowledgeHits(UnifiedEngineeringKnowledgePackage package)
    {
        _csKnowledgeRows = UnifiedEngineeringKnowledgeService.StoreIds.Select(id =>
        {
            var hit = package.Hits.FirstOrDefault(x => x.StoreId == id);
            return new CanvasKnowledgeRow(KnowledgeLabels[id], Stock.Value.Stores.GetValueOrDefault(id),
                package.StoreCounts.GetValueOrDefault(id), hit?.Title ?? (package.UnavailableStores.Contains(id) ? "来源不可用" : "本轮未命中"),
                hit is null ? "" : $"{hit.Snippet}\n{hit.SourceId}\n{hit.Provenance}");
        }).ToArray();
        OnPropertyChanged(nameof(CsKnowledgeRows));
    }

    public bool IsDesignCanvasOpen => IsCrossSectionPanelExpanded || IsParameterWorkbenchExpanded ||
        IsReleasePanelExpanded || IsDatabaseCenterPanelExpanded || IsMaterialConfigPanelExpanded;
    public string DesignCanvasToggleText => IsDesignCanvasOpen ? "收起 ◂" : "智能设计画布 ▸";
    public int DesignCanvasStep
    {
        get => _designCanvasStep;
        private set
        {
            if (!SetProperty(ref _designCanvasStep, value)) return;
            OnPropertyChanged(nameof(IsCanvasDefinition));
            OnPropertyChanged(nameof(IsCanvasLayout));
            OnPropertyChanged(nameof(IsCanvasSimulation));
            OnPropertyChanged(nameof(IsCanvasDelivery));
        }
    }
    public bool IsCanvasDefinition => DesignCanvasStep == 1;
    public bool IsCanvasLayout => DesignCanvasStep == 2;
    public bool IsCanvasSimulation => DesignCanvasStep == 3;
    public bool IsCanvasDelivery => DesignCanvasStep == 4;
    public string CurrentSchemeSummary
    {
        get
        {
            if (!HasSectionHistory && _lastSelectedCandidate is null && !CsHasProfilePreview)
                return "默认母型就绪 · 请输入桥梁条件";
            var material = IsSteelTrussAlDeckPresetActive ? "钢桁架 · 铝板" :
                IsAlTrussSteelPortalPresetActive ? "铝桁架 · 钢门架" :
                IsAllSteelPresetActive || ActiveProject is null ? "全钢Q355B" : ActiveProjectMaterialShortBadge;
            if (_sectionPlateDraft is not null || _sectionTrussDraft is not null)
            {
                var draft = SectionMaterials();
                material = CsSteelPreset ? "全钢 Q355B" : $"{draft.TrussMaterialCode} 桁架 · {draft.EffectivePlateMaterialCode} 板";
            }
            if (CsHasProfilePreview && _profileSolution!["selected"] is { } profile)
                return $"图纸断面初筛 · 中跨{profile["n1"]}节·斜臂{profile["n2"]}节";
            if (CsNeedsProfile || _lastCrossSectionSolve is not null && _lastSelectedCandidate is null)
                return "等待断面选型";
            return $"中跨{CsSelectedN1}节·斜臂{CsSelectedN2}节 · 主弦{CsChordB:0.#}×{CsChordH:0.#}×{CsChordT:0.#} · {material} · 倾角{CsArmAngleDeg:0.##}°";
        }
    }
    private bool _csUse3D = true;
    public bool CsUse3D
    {
        get => _csUse3D;
        set
        {
            if (!SetProperty(ref _csUse3D, value)) return;
            OnPropertyChanged(nameof(CsUse2D));
            OnPropertyChanged(nameof(CsShowPreview3D));
            OnPropertyChanged(nameof(CsShowEnvelope2D));
        }
    }
    public bool CsUse2D { get => !CsUse3D; set => CsUse3D = !value; }
    public VehiclePreviewGeometry? CsPreviewGeometry { get; private set; }
    public bool CsCanShowVehicle => CsShowBoxEnvelope && !CsHasProfilePreview && CsPreviewGeometry != null;
    public bool CsShowPreview3D => CsCanShowVehicle && CsUse3D;
    public bool CsShowEnvelope2D => CsShowBoxEnvelope && !CsHasProfilePreview && (CsUse2D || CsPreviewGeometry == null);
    public string CsMaterialSummary => $"桁架 {SelectedTrussMaterialCode} · 走道板 {SelectedPlateMaterialCode} · 中跨板厚 {CsWalkwayThickness:0.#} mm";
    public VehiclePreviewMaterials CsPreviewMaterials => new(SelectedTrussMaterialCode, SelectedPortalMaterialCode,
        SelectedGuardrailMaterialCode, SelectedPlateMaterialCode);
    public string CsPreview3DBadge => CsFrozenLayout.NeedsL4
        ? $"腹杆示意 · {CsBraceShortName} · 按 L4 生成的装配清单核验"
        : ShowsConceptGeometry
        ? $"概念三维简模 · {CsArmAngleDeg:0.##}° · {CsBraceShortName}（仅方案预览与概念静力复核）"
        : "初始三维简模（方案预览）· 正式装配见 Step ③";
    public string CsPreviewParameters => CsPreviewGeometry is { } g
        ? $"中跨 {g.Car.N1} 节 · 斜臂 {g.Car.N2} 节    /    {g.ArmAngleDeg:0.##}° · {CsBraceShortName}    /    轨距 {g.Car.RailGaugeMm:0.#} mm    /    主弦 {CsChordB:0.#} × {CsChordH:0.#} mm"
        : string.Empty;
    public string CsPreviewMetrics => CsPreviewGeometry is { } g
        ? $"{(g.IsSchematic ? "示意" : "")}净距 {g.Clearance.SignedMm:+0.0;-0.0;0.0} mm · ΔH {g.DeltaHMm:+0.0;-0.0;0.0} mm"
        : string.Empty;
    public string CsPreviewHint
    {
        get
        {
            var state = SectionMaterials();
            if (CsPreviewMaterials != new VehiclePreviewMaterials(state.TrussMaterialCode,
                state.PortalMaterialCode, state.GuardrailMaterialCode, state.EffectivePlateMaterialCode))
                return "材料草稿预览 · 点击“应用四部位”后生效";
            if (CsPreviewGeometry is { IsSchematic: true } g &&
                g.Clearance.SignedMm < (ReadDimension(CsMinGapText) ?? CrossSectionEnvelopeService.DefaultMinCollisionClearanceMm))
                return g.Interferes ? "车桥包络干涉 · 切到 2D 查看红点" : $"低于 {CsMinGapText} mm 净距要求 · 请调整构型";
            return "按住左键旋转  ·  滚轮缩放";
        }
    }
    public string CsSelectionSummary => CsNeedsProfile ? CsProfileSelection : _lastSelectedCandidate is { } c
        ? ShowsConceptGeometry
            ? $"中跨{c.N1}节·斜臂{c.N2}节 · 轨距 {c.RailGaugeMm:0.#} mm · {CsPreviewMetrics}"
            : $"{(c.IsFeasible ? "当前构型" : "待修正")}  中跨{c.N1}节·斜臂{c.N2}节    ·    轨距 {c.RailGaugeMm:0.#} mm    ·    净距 {c.MinClearanceMm:0.0} mm"
        : "等待断面初筛";

    private void NotifyVehiclePreview()
    {
        OnPropertyChanged(nameof(CsPreviewGeometry));
        OnPropertyChanged(nameof(CsCanShowVehicle));
        OnPropertyChanged(nameof(CsShowPreview3D));
        OnPropertyChanged(nameof(CsShowEnvelope2D));
        OnPropertyChanged(nameof(CsPreview3DBadge));
        OnPropertyChanged(nameof(CsPreviewParameters));
        OnPropertyChanged(nameof(CsPreviewMetrics));
        OnPropertyChanged(nameof(CsPreviewHint));
        OnPropertyChanged(nameof(CsSelectionSummary));
        OnPropertyChanged(nameof(CsFaultLayerBadge));
        OnPropertyChanged(nameof(CsFaultLayerBgHex));
        OnPropertyChanged(nameof(CsFaultLayerFgHex));
    }

    public string CsEvidenceScope => CsRoutesToL4 ? "L4 独立断面校核 · " + CsL4SupportText : CsFrozenLayout.CustomAngleMode
        ? "概念静力方案 · 示意净距仅供初筛，暂未进入原生三维复核域。"
        : "标准母型包络初筛 · 实际登临、结构强度与装配仍须独立核验。";
    private static string SectionStatusForDisplay(string status) => status switch
    {
        CrossSectionLayout.CadBlock => "连续自定义倾角仅支持概念静力复核。请恢复锁定倾角后核验当前腹杆。",
        Wave3BClosedLoopGovernance.ApdlConceptVerifiedPendingCad => "有限元计算已完成，待三维装配回读。",
        Wave3BClosedLoopGovernance.CadReadbackMappedAnsysVerified => "三维装配已回读，映射后已完成有限元复核。",
        _ => status.Replace("APDL_CONCEPT", "概念静力方案", StringComparison.Ordinal)
                   .Replace("cad_verified_domain", "原生三维复核域", StringComparison.Ordinal)
    };
    public string CsApdlStatusDisplay => !IsExpertReviewMode && !IsCrossSectionBusy && _lastCrossSectionApdl is { Succeeded: true } r
        ? (SectionApdlRunner is null ? "" : "离线演示 · ") + (CsFrozenLayout.CustomAngleMode ? "概念静力 · " : "") +
            (r.OverallPass ? "通过本轮初筛，仍需工程复核" : "初筛未通过，详见对话中的诊断") + $" · 悬挂质量 {r.MassTotKg:0.#} kg"
        : SectionStatusForDisplay(CsApdlStatusText);
    public string CsCadStatusDisplay => SectionStatusForDisplay(CsCadStatusText);
    public string CsRepairStatusDisplay => SectionStatusForDisplay(CsRepairStatusText);
    public string CsAcceptanceDisplay => SectionStatusForDisplay(CsAcceptanceTier);

    public string CsLoadCaseSummary => !IsExpertReviewMode
        ? _lastCrossSectionApdl is { Succeeded: true } result
            ? $"主应力 {result.Lc2SmainMpa:0.#} MPa  ·  悬臂挠度 {Math.Abs(result.Lc5UyTipMm):0.##} mm（限值 {result.LimCantMm:0.##} mm）"
            : CsFrozenLayout.CustomAngleMode ? "仅核对概念静力包络" : "待核对强度、挠度、模态与疲劳"
        : _lastCrossSectionApdl is { Succeeded: true } r
        ? $"满载强度 (LC2) {r.Lc2SmainMpa:0.0} MPa  ·  极限偏载挠度 (LC5) {r.Lc5UyTipMm:0.00} / {r.LimCantMm:0.00} mm\n" +
            (CsFrozenLayout.CustomAngleMode ? "仅静力包络，模态与疲劳寿命系数 (nf_K4) 未计算" : $"一阶频率 {r.FMode1Hz:0.00} Hz  ·  疲劳寿命系数 (nf_K4) {r.NfK4:0.00}")
        : "满载强度 (LC2)、极限偏载挠度 (LC5)、模态与疲劳寿命系数 (nf_K4) 均待核验";
    public AsyncRelayCommand ToggleDesignCanvasCommand { get; private set; } = null!;
    public AsyncRelayCommand<string> ShowDesignStepCommand { get; private set; } = null!;
    public AsyncRelayCommand ReviewSectionCommand { get; private set; } = null!;
    public RelayCommand ApplySectionDraftCommand { get; private set; } = null!;
    public RelayCommand SnapSectionToStockCommand { get; private set; } = null!;

    private void CloseDesignCanvas()
    {
        IsCrossSectionPanelExpanded = IsParameterWorkbenchExpanded = IsMaterialConfigPanelExpanded =
            IsReleasePanelExpanded = IsDatabaseCenterPanelExpanded = false;
    }

    private void ShowDesignStep(int step)
    {
        if (step is < 1 or > 4) return;
        IsCrossSectionPanelExpanded = true;
        DesignCanvasStep = step;
    }

    private byte[] CurrentGateRequest() => CrossSectionClosedLoopBridgeService.DesktopRequest(
        BuildBridgeInputFromFields(), CsSelectedN1, CsSelectedN2, CsChordB, CsChordH, CsChordT,
        CsWebT, CsCol70T, SectionMaterials(), CsFrozenLayout);

    private async Task RefreshCleanGateAsync()
    {
        if (IsCrossSectionBusy) return;
        if (CsNeedsProfile || _lastSelectedCandidate?.IsFeasible != true || CsMissingFieldKeys.Count != 0 ||
            DesignScopeIssue(false) is not null)
        {
            ApplyCleanGateReadback(null);
            CsOodGateStatus = "请先确认断面、参考尺寸、检修区域与可行构型。";
            return;
        }
        var key = CurrentConversationTaskKey;
        var request = CurrentGateRequest();
        if (_csCleanGate is not null && request.AsSpan().SequenceEqual(_screenedDesign))
        {
            CsOodGateStatus = _csCleanGate.StatusText;
            return;
        }
        ApplyCleanGateReadback(null);
        int revision = _gateRevision;
        CsOodGateStatus = "正在用当前构型、材料与载荷核对 Clean 样本域…";
        string status;
        CleanPiGpGateReadback? structured = null;
        try
        {
            structured = await CrossSectionClosedLoopBridgeService.ReadCleanGateResultAsync(request);
            status = structured.StatusText;
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or TimeoutException or System.Text.Json.JsonException
            or InvalidOperationException or KeyNotFoundException or System.ComponentModel.Win32Exception or FormatException)
        {
            status = "本地预筛不可用 · 代理拒判，须独立实算";
        }
        if (revision == _gateRevision && key == CurrentConversationTaskKey && !IsCrossSectionBusy && !CsNeedsProfile &&
            request.AsSpan().SequenceEqual(CurrentGateRequest()))
        {
            if (structured is not null) ApplyCleanGateReadback(structured);
            CsOodGateStatus = status;
            OnPropertyChanged(nameof(CsPiGpStatusText));
        }
    }

    private void InitializeDesignCanvas()
    {
        SectionChatActionCommand = new AsyncRelayCommand<ChatSuggestedAction>(HandleSectionActionAsync);
        _canvasConversation = CurrentConversationTaskKey;
        _lastSectionMaterial = ActiveProjectMaterialSummary;
        ToggleDesignCanvasCommand = new AsyncRelayCommand(async () =>
        {
            if (IsDesignCanvasOpen) { CloseDesignCanvas(); return; }
            await EnsureActiveProjectForIncomingMessageAsync();
            ShowDesignStep(DesignCanvasStep);
            if (DesignCanvasStep is 2 or 3) await RefreshCleanGateAsync();
        });
        ShowDesignStepCommand = new AsyncRelayCommand<string>(async key =>
        {
            if (!int.TryParse(key, out var step) || step is < 1 or > 4) return;
            await EnsureActiveProjectForIncomingMessageAsync();
            ShowDesignStep(step);
            if (step is 2 or 3) await RefreshCleanGateAsync();
        });
        ReviewSectionCommand = new AsyncRelayCommand(async () =>
        {
            if (IsCrossSectionBusy) return;
            SolveCrossSectionCommand.Execute(null);
            if (CsNeedsProfile)
            {
                IsCrossSectionBusy = true;
                try
                {
                    _profileNote = await ReviewDrawingAsync();
                    NotifySectionDrawing();
                    ShowDesignStep(CsHasProfilePreview ? 2 : 1);
                }
                finally { IsCrossSectionBusy = false; }
            }
            else if (CsMissingFieldKeys.Count > 0 || DesignScopeIssue(true) is not null)
            {
                CsDefinitionFeedback = CsMissingFieldKeys.Count > 0
                    ? $"还缺少 {CsMissingFieldKeys.Count} 项关键条件，请补齐左侧红色项目后再开始智能选型。"
                    : DesignScopeIssue(true)!;
                OnPropertyChanged(nameof(HasCsDefinitionFeedback));
                ShowDesignStep(1);
            }
            else
            {
                await AdaptCrossSectionAsync(false);
                if (_lastSelectedCandidate?.IsFeasible == true)
                {
                    CsDefinitionFeedback = "已完成断面选型，已切换到第 ② 步构型与选材。";
                    OnPropertyChanged(nameof(HasCsDefinitionFeedback));
                    ShowDesignStep(2);
                    _sectionDialogueKey = CurrentConversationTaskKey;
                    await ReplyWithAdvisorAsync(null, "请比较当前断面的可行方案。", initial: true);
                }
            }
        });
        SnapSectionToStockCommand = new RelayCommand(SnapSectionToStock);
        ApplySectionDraftCommand = new RelayCommand(ApplySectionDraft);
        PropertyChanged += (_, e) =>
        {
            var name = e.PropertyName;
            if (name == nameof(IsExpertReviewMode))
            {
                OnPropertyChanged(nameof(CsShowPiGpExpertDetails));
                OnPropertyChanged(nameof(CsLoadCaseSummary));
                OnPropertyChanged(nameof(CsApdlStatusDisplay));
                OnPropertyChanged(nameof(CsDimensions));
                OnPropertyChanged(nameof(CsConciseDefinitionSummary));
            }
            if (name is nameof(CsFieldStateSummary) or nameof(CsDimensions) or nameof(CsSectionSpecLine) or nameof(CsWalkwayThickness)
                or nameof(CsSelectedN1) or nameof(CsSelectedN2) or nameof(ActiveProjectMaterialSummary) or nameof(CsPreviewMaterials))
            {
                OnPropertyChanged(nameof(CsGuardDetails));
                OnPropertyChanged(nameof(CsSteelPreset));
                OnPropertyChanged(nameof(CsMixedPreset));
                OnPropertyChanged(nameof(CsAluminiumTrussPreset));
                OnPropertyChanged(nameof(CurrentSchemeSummary));
            }
            if (name is nameof(CsPreviewMaterials) or nameof(CsWalkwayThickness)) OnPropertyChanged(nameof(CsMaterialSummary));
            if (name is nameof(IsCrossSectionPanelExpanded) or nameof(IsParameterWorkbenchExpanded) or
                nameof(IsMaterialConfigPanelExpanded) or nameof(IsReleasePanelExpanded) or nameof(IsDatabaseCenterPanelExpanded))
            {
                // SetProperty notifies before legacy setters clear the other drawers.
                // Only the property that just opened may choose the active page.
                DesignCanvasStep = name switch
                {
                    nameof(IsCrossSectionPanelExpanded) when IsCrossSectionPanelExpanded => 1,
                    nameof(IsMaterialConfigPanelExpanded) when IsMaterialConfigPanelExpanded => 2,
                    nameof(IsParameterWorkbenchExpanded) when IsParameterWorkbenchExpanded => 2,
                    nameof(IsReleasePanelExpanded) when IsReleasePanelExpanded => 4,
                    nameof(IsDatabaseCenterPanelExpanded) when IsDatabaseCenterPanelExpanded => 4,
                    _ => DesignCanvasStep
                };
                OnPropertyChanged(nameof(IsDesignCanvasOpen));
                OnPropertyChanged(nameof(DesignCanvasToggleText));
            }
            if (name == nameof(ActiveProject) && _canvasConversation != CurrentConversationTaskKey)
            {
                _canvasConversation = CurrentConversationTaskKey;
                CloseDesignCanvas();
                DesignCanvasStep = 1;
                if (IsCrossSectionBusy)
                    _resetSectionWhenIdle = true;
                else if (HasSectionHistory)
                    NewCrossSectionCommand.Execute(null);
                else
                    ResetSectionDialogue();
            }
            if (name == nameof(IsCrossSectionBusy) && !IsCrossSectionBusy && _resetSectionWhenIdle)
            {
                _resetSectionWhenIdle = false;
                NewCrossSectionCommand.Execute(null);
            }
            if (name is nameof(CsNeedsProfile) or nameof(CsHasProfilePreview))
                NotifyVehiclePreview();
            if (name is nameof(SelectedTrussMaterialCode) or nameof(SelectedPortalMaterialCode) or
                nameof(SelectedGuardrailMaterialCode) or nameof(SelectedPlateMaterialCode) or nameof(ActiveProjectMaterialSummary))
            {
                OnPropertyChanged(nameof(CsPreviewMaterials));
                OnPropertyChanged(nameof(CsPreviewHint));
            }
            if (name is nameof(CsChordB) or nameof(CsChordH)) OnPropertyChanged(nameof(CsPreviewParameters));
            if (name == nameof(CsMinGapText)) OnPropertyChanged(nameof(CsPreviewHint));
            if (name is nameof(CsFrozenLayout) or nameof(CsNeedsProfile) or nameof(ActiveProjectMaterialSummary)
                or nameof(CsMaterialSummary) or nameof(CsEstimatedReference))
                _ = RefreshSectionSupportAsync();
            if (name is nameof(CsFrozenLayout) or nameof(CsNeedsProfile))
            {
                OnPropertyChanged(nameof(CsConceptPreviewBadgeText));
                OnPropertyChanged(nameof(CsCanUseNativeTemplate));
                OnPropertyChanged(nameof(CsReportScope));
                OnPropertyChanged(nameof(CsCanRunCrossLayerRepair));
                OnPropertyChanged(nameof(CsCanRunCadRebuild));
                OnPropertyChanged(nameof(CsStep3ActionHint));
            }
            if (CsHasProfilePreview && name != null &&
                (FormProperties.Contains(name) || name is nameof(CsChordB) or nameof(CsChordH) or nameof(CsChordT)
                    or nameof(CsWebT) or nameof(CsCol70T)))
                ClearProfileCandidates();
            if (name is nameof(CsArmAngleDeg) or nameof(CsAngleMode) or nameof(CsBraceTopology))
            {
                OnPropertyChanged(nameof(CsFrozenLayout));
                OnPropertyChanged(nameof(CsEvidenceScope));
                OnPropertyChanged(nameof(CsCanRunCrossLayerRepair));
                OnPropertyChanged(nameof(CsCanRunCadRebuild));
                OnPropertyChanged(nameof(CsStep3ActionHint));
                if (_lastCrossSectionSolve is { BridgeHalfPolygon.Count: > 0 } && _lastSelectedCandidate is { } selected)
                    RefreshCrossSectionCanvas(_lastCrossSectionSolve.BridgeHalfPolygon, selected);
            }
            if (name is nameof(CsArmAngleDeg) or nameof(CsSelectedN1) or nameof(CsSelectedN2) or
                nameof(CsSectionSpecLine) or nameof(ActiveProjectMaterialSummary) or nameof(CsVerdictTitle))
            {
                OnPropertyChanged(nameof(CurrentSchemeSummary));
                OnPropertyChanged(nameof(CsSelectionSummary));
            }
            if (name == nameof(CsApdlStatusText))
            {
                OnPropertyChanged(nameof(CsLoadCaseSummary));
                OnPropertyChanged(nameof(CsApdlStatusDisplay));
            }
            if (name == nameof(CsCadStatusText)) OnPropertyChanged(nameof(CsCadStatusDisplay));
            if (name == nameof(CsRepairStatusText)) OnPropertyChanged(nameof(CsRepairStatusDisplay));
            if (name == nameof(CsAcceptanceTier)) OnPropertyChanged(nameof(CsAcceptanceDisplay));
            if (name == nameof(ActiveProjectMaterialSummary) && _lastSectionMaterial != ActiveProjectMaterialSummary)
            {
                _draftPrepared = false;
                _lastSectionMaterial = ActiveProjectMaterialSummary;
                _sectionTrussDraft = null;
                _sectionPlateDraft = null;
                InvalidateCrossSectionVerification("材料已变更");
            }
            if ((name is nameof(CsChordB) or nameof(CsChordH) or nameof(CsChordT) or nameof(CsWebT) or
                nameof(CsCol70T) or nameof(CsWalkwayThickness)) && !_suppressCsChordRefresh && !IsCrossSectionBusy)
            {
                _draftPrepared = false;
                InvalidateCrossSectionVerification("规格已变更");
            }
            if (name is not null && FormProperties.Contains(name))
            {
                if (name == nameof(CsRatedLoadKnText)) _draftPrepared = false;
                if (!IsCrossSectionBusy && (_lastCrossSectionApdl is not null || _lastCrossSectionCad is not null ||
                    _lastCrossSectionSolve is not null))
                    InvalidateCrossSectionVerification("断面输入已变更");
                if (!IsCrossSectionBusy && name is (nameof(CsInspectSoffit) or nameof(CsInspectWeb) or nameof(CsInspectWing)))
                    _scopeReference = false;
                NotifySectionDrawing();
            }
        };
    }

    // One design draft drives the chips, APDL freeze and CAD request. Never
    // mutate an accepted project or mark a draft as measured CAD geometry.
    public decimal CsWalkwayThickness
    {
        get => _sectionPlateOverride?.Mid ?? ActiveProject?.FiveDomainState?.PlateMidT ?? 4m;
        set
        {
            if (value is < 2 or > 8 || value == CsWalkwayThickness || _csHardLocks.Contains("plate_thickness")) return;
            var kick = SectionMaterials().EffectivePlateKickT;
            _sectionPlateOverride = (value, value, kick);
            OnPropertyChanged(nameof(CsWalkwayThickness));
        }
    }

    private FiveDomainStateRecord SectionMaterials()
    {
        var state = ActiveProject?.FiveDomainState?.Clone() ?? FiveDomainStateRecord.CreateBaseline();
        state.CrossSectionPlatformT = ActiveProject?.FiveDomainState?.CrossSectionPlatformT;
        if (_sectionTrussDraft is not null) state.TrussMaterialCode = _sectionTrussDraft;
        if (_sectionPlateDraft is { } draft)
        {
            state.PlateMaterialCode = draft.Code;
            state.PlateMatRatio = draft.Ratio;
            state.CrossSectionPlatformT = draft.Platform;
        }
        if (_sectionPlateOverride is { } plate)
            (state.PlateMidT, state.PlateIncT, state.PlateKickT) = plate;
        if (_sectionWindOverride.HasValue) state.WindPressurePa = _sectionWindOverride.Value;
        return state;
    }

    public bool CsSteelPreset => _sectionPlateDraft is null && _sectionTrussDraft is null ? IsAllSteelPresetActive :
        SectionMaterials() is { TrussMaterialCode: "Q355B", PortalMaterialCode: "Q355B", GuardrailMaterialCode: "Q355B", EffectivePlateMaterialCode: "Q355B" };
    public bool CsMixedPreset => _sectionPlateDraft is null && _sectionTrussDraft is null ? IsSteelTrussAlDeckPresetActive :
        SectionMaterials() is { IsAluminumDeck: true, TrussMaterialCode: "Q355B" };
    public bool CsAluminiumTrussPreset => _sectionPlateDraft is null && _sectionTrussDraft is null ? IsAlTrussSteelPortalPresetActive :
        VehicleMaterialCatalogService.GetMaterial(SectionMaterials().TrussMaterialCode).IsAluminum;
    public string CsGuardDetails
    {
        get
        {
            var memory = _csDecisionMemory;
            var geometry = CsIsFixedRail ? $"轨距 {CsRailGaugeText} mm" : "自由布轨";
            var values = new List<string> { geometry, $"防撞净距 ≥ {CsMinGapText} mm", $"检修距离 ≤ {CsMaxReachText} mm" };
            if (memory.LockedN1 is int mid) values.Add($"中跨固定 {mid} 节");
            if (memory.LockedN2 is int arm) values.Add($"斜臂固定 {arm} 节");
            if (memory.PortalMinimum is double gap) values.Add($"安装余量 ≥ {gap:0.##} mm");
            if (_csHardLocks.Contains("chord_section")) values.Add($"弦杆 {CsChordB}×{CsChordH}×{CsChordT} mm");
            if (_csHardLocks.Contains("plate_material") || _csHardLocks.Contains("plate_thickness")) values.Add(SectionMaterials().PlateSpecText);
            if (_csSoftMassCapKg is double cap) values.Add($"质量目标 {cap:0.##} kg（{_csMassCapMode} / {_csMassCapScope ?? "口径待定"}）");
            return string.Join(" · ", values);
        }
    }

    private void SnapSectionToStock()
    {
        if (_csHardLocks.Contains("chord_section") || _csHardLocks.Contains("plate_thickness"))
        {
            CsRepairStatusText = "规格已锁定，未执行圆整。请先在对话中确认允许变更的部位。";
            return;
        }
        PrepareSectionDraft(force: true);
        SnapDraftToGbT6728Command.Execute(null);
        ApplySectionDraft();
    }

    internal void PrepareSectionDraft(bool force = false)
    {
        if (!force && _draftPrepared) return;
        CsDraftMessage = "";
        var state = SectionMaterials();
        state.UpperB = state.LowerB = CsChordB;
        state.UpperH = state.LowerH = CsChordH;
        state.UpperT = state.LowerT = CsChordT;
        state.WebT = CsWebT;
        state.Col70T = CsCol70T;
        if (ReadDimension(CsRatedLoadKnText) is double load)
            state.RatedLiveLoadKg = Math.Round(load * 1000 / 9.80665);
        LoadDraftFromState(state);
        _draftPrepared = true;
    }

    private void ApplySectionDraft()
    {
        var target = BuildDraftParameterTarget();
        var layers = (target.PlateMidT, target.PlateIncT, target.EffectivePlateKickT);
        var state = SectionMaterials();
        var section = (target.UpperB, target.UpperH, target.UpperT, target.WebT, target.Col70T);
        if (section != (target.LowerB, target.LowerH, target.LowerT, target.WebT, target.Col70T))
        {
            CsDraftMessage = "变节数设计采用同规格上下弦。请先统一上下弦，再应用到断面。";
            return;
        }
        if (_csHardLocks.Contains("chord_section") && section != (CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T) ||
            _csHardLocks.Contains("plate_thickness") && layers != (state.PlateMidT, state.PlateIncT, state.EffectivePlateKickT))
        {
            CsDraftMessage = "截面或板厚已锁定，未应用草稿。请先核实允许修改的部位。";
            return;
        }
        if (target.UpperB <= 2 * target.UpperT || target.UpperH <= 2 * target.UpperT ||
            target.UpperT <= 0 || target.WebT <= 0 || target.Col70T <= 0 ||
            target.PlateMidT is < 2 or > 8 || target.PlateIncT is < 2 or > 8 ||
            target.EffectivePlateKickT is < 2 or > 6 || !double.IsFinite(target.WindPressurePa) || target.WindPressurePa <= 0)
        {
            CsDraftMessage = "请核对主弦内腔、腹杆、端柱、板厚及风压。草稿未应用。";
            return;
        }
        _sectionPlateOverride = layers;
        _sectionWindOverride = target.WindPressurePa;
        CsChordB = target.UpperB;
        CsChordT = target.UpperT;
        CsWebT = target.WebT;
        CsCol70T = target.Col70T;
        CsChordH = target.UpperH;
        OnPropertyChanged(nameof(CsWalkwayThickness));
        _draftPrepared = true;
        CsDraftMessage = $"已同步主弦、腹杆、端柱、三分区板厚和风压 {target.WindPressurePa:0.##} Pa。载重仍按断面需求，其他整车参数保留在草稿中。";
    }
}
