using System.Globalization;
using System.Text.Json;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private string _csWingRootText = "450";
    private string _csWingTipText = "250";
    private string _csAdaptiveText = string.Empty;
    private string _csDefinitionFeedback = string.Empty;
    private string _csAdaptiveState = string.Empty;
    private string _csAdaptiveTrace = string.Empty;
    private bool _csAdaptiveSelection;
    private double? _adaptiveHeightEstimateMm, _adaptiveApdlCantileverMm;
    private string _csComponentSummary = string.Empty;
    private string _csLastParsedText = string.Empty;
    public string CsComponentSummary
    {
        get => _csComponentSummary;
        private set { if (SetProperty(ref _csComponentSummary, value)) OnPropertyChanged(nameof(CsHasComponentSummary)); }
    }
    public bool CsHasComponentSummary => !string.IsNullOrWhiteSpace(CsComponentSummary);
    public RelayCommand NewCrossSectionCommand { get; private set; } = null!;
    private string? _csLockedSpec;

    public string CsWingRootText { get => _csWingRootText; set => SetProperty(ref _csWingRootText, value); }
    public string CsWingTipText { get => _csWingTipText; set => SetProperty(ref _csWingTipText, value); }
    private string _csMinGapText = CrossSectionEnvelopeService.DefaultMinCollisionClearanceMm.ToString("R", CultureInfo.InvariantCulture);
    private string _csMaxReachText = CrossSectionEnvelopeService.DefaultMaxReachDistMm.ToString("R", CultureInfo.InvariantCulture);
    public string CsMinGapText { get => _csMinGapText; set => SetProperty(ref _csMinGapText, value); }
    public string CsMaxReachText { get => _csMaxReachText; set => SetProperty(ref _csMaxReachText, value); }
    public bool CsUsesWings => !CsIsStreamlinedBox;
    public string CsAdaptiveText
    {
        get => _csAdaptiveText;
        private set { if (SetProperty(ref _csAdaptiveText, value)) OnPropertyChanged(nameof(CsHasAdaptiveText)); }
    }
    public bool CsHasAdaptiveText => !string.IsNullOrWhiteSpace(CsAdaptiveText) && CsAdaptiveText != CsVerdictDetail;
    public string CsAdaptiveState { get => _csAdaptiveState; private set => SetProperty(ref _csAdaptiveState, value); }
    public string CsAdaptiveTrace { get => _csAdaptiveTrace; private set => SetProperty(ref _csAdaptiveTrace, value); }
    public string CsDefinitionFeedback { get => _csDefinitionFeedback; private set => SetProperty(ref _csDefinitionFeedback, value); }
    public bool HasCsDefinitionFeedback => !string.IsNullOrWhiteSpace(CsDefinitionFeedback);
    public AsyncRelayCommand AdaptCrossSectionCommand { get; private set; } = null!;
    public AsyncRelayCommand AdaptAndBuildCrossSectionCommand { get; private set; } = null!;

    private void InitializeAdaptiveLayout()
    {
        NewCrossSectionCommand = new RelayCommand(() =>
        {
            if (IsCrossSectionBusy) return;
            ResetSectionDialogue();
            _csDecisionMemory = new DesignRequirementMemory();
            _csHardLocks = [];
            _csFieldStates = new Dictionary<string, CrossSectionFieldState>();
            _csSoftMassCapKg = null;
            _csSoftMassWaivable = false;
            _csMassCapMode = MassCapMode.None;
            _csMassCapScope = null;
            _csRequiresLocalZoneCheck = false;
            _csLockedSpec = null;
            CsPromptText = _csLastParsedText = "";
            ApplyBridgeInputToFields(new BridgeCrossSectionInput("New"));
            CsWingRootText = CsWingTipText = "";
            _suppressCsChordRefresh = true;
            try { CsChordB = CsChordH = 70m; CsChordT = CsWebT = CsCol70T = 5m; }
            finally { _suppressCsChordRefresh = false; }
            CsSelectedN1 = 4;
            CsSelectedN2 = 5;
            ClearAdaptiveVerdict();
            NotifyCrossSectionProvenanceChanged();
            CsRepairStatusText = "";
            CsDefinitionFeedback = "已清空为新断面，请在左侧对话描述桥梁条件。";
            OnPropertyChanged(nameof(HasCsDefinitionFeedback));
            SolveCrossSectionCore();
        });
        AdaptCrossSectionCommand = new AsyncRelayCommand(() => AdaptCrossSectionAsync(false));
        AdaptAndBuildCrossSectionCommand = new AsyncRelayCommand(() => AdaptCrossSectionAsync(true));
        PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(CsIsStreamlinedBox)) OnPropertyChanged(nameof(CsUsesWings));
            if (args.PropertyName is not (nameof(CsPromptText) or nameof(CsBottomWidthText) or nameof(CsWebTopWidthText)
                or nameof(CsDeckTotalWidthText) or nameof(CsGirderHeightText) or nameof(CsWalkwayClearanceText)
                or nameof(CsMinGapText) or nameof(CsMaxReachText)
                or nameof(CsWingRootText) or nameof(CsWingTipText) or nameof(CsRailGaugeText) or nameof(CsRatedLoadKnText)
                or nameof(CsIsFixedRail) or nameof(CsIsFreeRail) or nameof(CsIsStreamlinedBox) or nameof(CsNoseTipHeightText)
                or nameof(CsInspectSoffit) or nameof(CsInspectWeb) or nameof(CsInspectWing) or nameof(CsSelectedN1)
                or nameof(CsSelectedN2) or nameof(CsChordB) or nameof(CsChordH) or nameof(CsChordT) or nameof(CsWebT)
                or nameof(CsCol70T) or nameof(ActiveProject))) return;
            if (CsAdaptiveState.Length == 0) return;
            ClearAdaptiveVerdict();
            _lastCrossSectionApdl = null;
            _lastCrossSectionCad = null;
            CsApdlStatusText = "参数已变化，待重新计算。";
            CsCadStatusText = "参数已变化，待按新方案建模。";
            if (CsVerdictTitle.StartsWith("自适应", StringComparison.Ordinal))
            {
                CsVerdictTitle = "输入已更新，请重新选型";
                CsVerdictDetail = "下方为上一次预览。";
                CsVerdictBgHex = "#FFFEF9C3";
                CsVerdictFgHex = "#FF854D0E";
            }
        };
    }

    private void ClearAdaptiveVerdict()
    {
        CsAdaptiveState = CsAdaptiveTrace = CsAdaptiveText = CsComponentSummary = string.Empty;
        _csAdaptiveSelection = false;
        _adaptiveHeightEstimateMm = _adaptiveApdlCantileverMm = null;
        RefreshWorkbenchScopeNotices();
    }

    private static double? ReadDimension(string? text) =>
        double.TryParse(text?.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v)
            && double.IsFinite(v) && v > 0 ? v : null;

    private string? MissingSectionDimensions()
    {
        if (CsIsStreamlinedBox)
            return ReadDimension(CsNoseTipHeightText) is null ? "请补充风嘴外尖距梁底高度（mm）。" : null;
        var missing = new List<string>();
        if (ReadDimension(CsWingRootText) is null) missing.Add("翼缘根部厚度");
        if (ReadDimension(CsWingTipText) is null) missing.Add("翼缘端部厚度");
        return missing.Count == 0 ? null : "请补充" + string.Join("、", missing) + "（mm）。";
    }

    private string SectionLockKey() => FormattableString.Invariant($"{CsChordB:G29}/{CsChordH:G29}/{CsChordT:G29}/{CsWebT:G29}/{CsCol70T:G29}");

    private string? DesignScopeIssue(bool choosing)
    {
        if (CsNeedsProfile) return "须核对多实体或折线断面的图纸、挂轨边和坐标，已拦截单箱母型。";
        if (_scopeReference) return "请在主对话中确认检修范围，例如“全断面检修”。";
        if (_csDecisionMemory.SectionOutsideScope)
            return "目前仅支持单层不可伸缩式检查车的对称断面，不能将此任务自动换成对称模板。";
        if (_csDecisionMemory.LayoutAmbiguous)
            return "同一需求给出了互相冲突的节数，请明确中跨和斜臂各自的节数。";
        if (_csDecisionMemory.LastText is null && CsPromptText.Trim() != _csLastParsedText.Trim())
            return "自然语言内容已改变，请在主对话中重新说明断面需求。";
        if (ReadDimension(CsMinGapText) is null || ReadDimension(CsMaxReachText) is null)
            return "请用 mm 填写正数的净距下限与检修距离上限。";
        if (MissingSectionDimensions() is string missing)
        {
            var prompts = CrossSectionEnvelopeService.Solve(BuildBridgeInputFromFields(), (double)CsChordH)
                .MissingFields.Select(x => x.Prompt).Append(missing);
            return string.Join("\n", prompts);
        }
        if (_csDecisionMemory.LastText is not null &&
            (_csDecisionMemory.Project != ActiveProject?.Id || _csDecisionMemory.LastText != CsPromptText))
            return "项目或原文已切换，请在主对话中重新说明断面需求。";
        if (_csDecisionMemory.ConfirmLanding) return "请补充实际驻车落点、翻板开度与支承记录。";
        if (_csDecisionMemory.PendingPortal) return "请补充固定侧门架最小安装余量与单位。";
        if (_csLockedSpec is not null && SectionLockKey() != _csLockedSpec) return "截面已锁定，请恢复原规格或修改锁定条件。";
        if (_csDecisionMemory.OriginalPlateRequired &&
            (string.IsNullOrEmpty(_csDecisionMemory.InitialPlate) ||
             ActiveProject?.FiveDomainState?.EffectivePlateMaterialCode != _csDecisionMemory.InitialPlate))
            return "请核实并恢复锁定的原板材。";
        if (choosing) return null;
        if (_csDecisionMemory.LockedN1 is int a && a != CsSelectedN1 ||
            _csDecisionMemory.LockedN2 is int b && b != CsSelectedN2) return "当前组合与锁定节数不符。";
        if (_csDecisionMemory.PortalMinimum is double clearance &&
            (CsSelectedN1 != 4 || CsSelectedN2 != 5 || CsIsFixedRail && ReadDimension(CsRailGaugeText) != 4200 ||
             CsChordH is not (70m or 80m or 85m or 100m) || 85 - (double)CsChordH < clearance))
            return "当前方案无法确认满足已指定的固定侧门架安装余量。";
        return null;
    }

    private object AdaptiveRequest() => new
    {
        design = CrossSectionClosedLoopBridgeService.DesignPayload(BuildBridgeInputFromFields(),
            CsSelectedN1, CsSelectedN2, CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T, SectionMaterials()),
        hard_locks = _csHardLocks,
        locked_n1 = _csDecisionMemory.LockedN1, locked_n2 = _csDecisionMemory.LockedN2,
        objective = _csDecisionMemory.Objective, fixed_min_mm = _csDecisionMemory.PortalMinimum,
        pending_portal = _csDecisionMemory.PendingPortal, landing_required = _csDecisionMemory.ConfirmLanding,
        locked_original_plate = _csDecisionMemory.OriginalPlateRequired ? _csDecisionMemory.InitialPlate : null,
        mass_cap = _csSoftMassCapKg, mass_cap_scope = _csMassCapScope,
        mass_cap_mode = _csMassCapMode == MassCapMode.PendingClarification ? "pending" : _csMassCapMode.ToString()
    };

    private void AdaptiveStop(string state, string message)
    {
        _csAdaptiveSelection = false;
        _adaptiveHeightEstimateMm = _adaptiveApdlCantileverMm = null;
        RefreshWorkbenchScopeNotices();
        CsComponentSummary = "";
        CsAdaptiveState = state;
        CsAdaptiveText = message;
        CsVerdictTitle = state switch
        {
            "INPUT_INCOMPLETE" => "自适应选型 · 请补充输入",
            "OUT_OF_SCOPE" => "超出当前检查车构型范围",
            "CLARIFICATION_REQUIRED" => "设计条件待确认",
            "LOCK_CONFLICT" => "锁定条件与可选方案冲突",
            "INFEASIBLE_IN_TEMPLATE" or "GEOMETRY_INFEASIBLE_WITHIN_SCOPE" => "本次搜索范围内没有合格布局",
            "MAPPING_REVIEW_REQUIRED" => "构型映射待复核",
            "BUDGET_EXHAUSTED" => "本次搜索预算已用完",
            "GEOMETRY_MISMATCH" => "两次几何校核不一致",
            "STALE_INPUT" => "输入已变化",
            _ => "自适应选型暂停"
        };
        CsVerdictDetail = message;
        CsVerdictFgHex = "#FF854D0E";
        CsVerdictBgHex = "#FFFEF9C3";
        var noLayout = state is "INFEASIBLE_IN_TEMPLATE" or "GEOMETRY_INFEASIBLE_WITHIN_SCOPE";
        CsClarificationText = noLayout ? "" : message;
        _lastCrossSectionCad = null;
        _lastCrossSectionApdl = null;
        CsApdlStatusText = "当前输入尚未复核。";
        CsCadStatusText = "本次未生成三维副本。";
        CsFaultLayerBadge = noLayout ? "本次范围无解" : "需核对输入";
        CsFaultLayerBgHex = "#FFFEF3C7";
        CsFaultLayerFgHex = "#FF92400E";
        if (!noLayout)
        {
            CrossSectionCandidates.Clear();
            _lastSelectedCandidate = null;
            _lastCrossSectionSolve = null;
            RefreshCrossSectionCanvas([], null);
            OnPropertyChanged(nameof(CsSectionSpecLine));
        }
    }

    private async Task AdaptCrossSectionAsync(bool build)
    {
        if (IsCrossSectionBusy) return;
        if (build && CsEstimatedReference)
        {
            CsClarificationText = CsEstimatedWarning;
            PostSectionMessage(CsEstimatedWarning);
            return;
        }
        IsCrossSectionBusy = true;
        var generate = false;
        try
        {
            ClearAdaptiveVerdict();
            if (DesignScopeIssue(true) is string issue)
            {
                AdaptiveStop(_csDecisionMemory.SectionOutsideScope ? "OUT_OF_SCOPE" :
                    MissingSectionDimensions() is not null || ReadDimension(CsMinGapText) is null || ReadDimension(CsMaxReachText) is null
                        ? "INPUT_INCOMPLETE" : "CLARIFICATION_REQUIRED", issue);
                return;
            }
            var project = ActiveProject;
            var prompt = CsPromptText;
            var request = AdaptiveRequest();
            var inputBytes = JsonSerializer.SerializeToUtf8Bytes(request);
            CsAdaptiveText = "正在比较节数、轨距、弦杆高度和装配条件…";
            using var result = await CrossSectionSharedController.RunAsync("adaptive-layout", request);
            if (!ReferenceEquals(project, ActiveProject) || prompt != CsPromptText || DesignScopeIssue(true) is not null ||
                !inputBytes.SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(AdaptiveRequest())))
            {
                AdaptiveStop("STALE_INPUT", "输入已变化，未应用先前计算的方案，请重新选型。");
                return;
            }
            var root = result.RootElement;
            var status = root.GetProperty("status").GetString() ?? "UNKNOWN";
            var message = root.GetProperty("message").GetString() ?? string.Empty;
            CsAdaptiveTrace = root.GetProperty("trace_path").GetString() ?? string.Empty;
            if (status is not ("MODEL_CANDIDATE" or "ANALYSIS_ONLY"))
            {
                if (status == "INFEASIBLE_IN_TEMPLATE") SolveCrossSectionCore();
                AdaptiveStop(status, message);
                return;
            }
            var row = root.GetProperty("selected");
            var n1 = row.GetProperty("n1").GetInt32();
            var n2 = row.GetProperty("n2").GetInt32();
            var chord = row.GetProperty("chord_mm");
            var calc = CrossSectionEnvelopeService.EvaluateSingleCandidate(BuildBridgeInputFromFields(),
                n1, n2, chord[1].GetDouble());
            bool Agrees(double actual, string key) => Math.Abs(actual - row.GetProperty(key).GetDouble()) < 0.001;
            if (!calc.IsFeasible || !Agrees(calc.RailGaugeMm, "rail_gauge_mm") ||
                !Agrees(calc.MinClearanceMm, "min_clearance_mm") || !Agrees(calc.WorstReachMm, "worst_reach_mm") ||
                !Agrees(calc.TrueWidthMm, "true_width_mm") || !Agrees(calc.TrueHeightMm, "true_height_mm"))
            {
                AdaptiveStop("GEOMETRY_MISMATCH", "桌面和共享求解器的几何结果不一致，已停止建模。");
                return;
            }
            _suppressCsChordRefresh = true;
            try
            {
                CsChordB = chord[0].GetDecimal();
                CsChordH = chord[1].GetDecimal();
                CsChordT = chord[2].GetDecimal();
                CsWebT = row.GetProperty("web_mm").GetDecimal();
                CsCol70T = row.GetProperty("col70_mm").GetDecimal();
            }
            finally { _suppressCsChordRefresh = false; }
            SolveCrossSectionCore();
            var chosen = new CrossSectionCandidateRowViewModel { Candidate = calc, IsAdaptive = true };
            // Only alternatives for this exact member section and allowed assignment are clickable.
            var matching = root.GetProperty("candidates").EnumerateArray()
                .Where(c => c.GetProperty("spec_id").GetString() == row.GetProperty("spec_id").GetString() &&
                            c.GetProperty("can_generate_copy").GetBoolean() == row.GetProperty("can_generate_copy").GetBoolean())
                .Select(c => (c.GetProperty("n1").GetInt32(), c.GetProperty("n2").GetInt32())).ToHashSet();
            var other = CrossSectionCandidates
                .Where(c => (c.Candidate.N1,c.Candidate.N2) != (n1,n2) && matching.Contains((c.Candidate.N1,c.Candidate.N2)))
                .Select(c => new CrossSectionCandidateRowViewModel { Candidate = c.Candidate, IsAdaptive = true }).ToList();
            CrossSectionCandidates.Clear();
            CrossSectionCandidates.Add(chosen);
            foreach (var candidate in other) CrossSectionCandidates.Add(candidate);
            SelectCrossSectionCandidateCommand.Execute(chosen);
            CsDefinitionFeedback = "已完成断面选型，已切换到第 ② 步构型与选材。";
            OnPropertyChanged(nameof(HasCsDefinitionFeedback));
            ShowDesignStep(2);
            var count = root.GetProperty("geometry_pairs").GetInt32();
            var eligible = root.GetProperty("auto_pairs").GetInt32();
            var heights = root.GetProperty("by_height").GetArrayLength();
            _csAdaptiveSelection = true;
            CsAdaptiveState = status;
            CsAdaptiveText = $"比较 {heights} 种弦高 · {count} 个几何组合 · {eligible} 个可试建组合";
            CsVerdictTitle = status == "ANALYSIS_ONLY" ? "自适应初选 · 仅供分析" : "自适应初选 · 待独立复核";
            CsVerdictDetail = message + (_csSoftMassCapKg.HasValue ? " 限重待有限元验证。" : "");
            var plan = root.GetProperty("component_schedule");
            double Dim(string k) => plan.GetProperty(k).GetDouble();
            _adaptiveHeightEstimateMm = Dim("estimated_overall_height_mm");
            _adaptiveApdlCantileverMm = Dim("apdl_cantilever_mm");
            RefreshWorkbenchScopeNotices();
            var gpNote = plan.GetProperty("legacy_pi_gp_scope").GetString() == "REFERENCE_ONLY"
                ? "母型 PI-GP 仅作参考，须用当前参数复核。"
                : "超出母型 PI-GP 范围，须独立仿真。";
            CsComponentSummary = $"估算外宽 {Dim("width_mm"):0.0} mm · 总高 {Dim("estimated_overall_height_mm"):0.0} mm · 平台标高 {Dim("platform_y_reference_mm"):0.0} mm\n" +
                $"相对母型，中跨 {Dim("center_extension_mm"):+0;-0;0} mm · 每侧斜臂 {Dim("arm_extension_each_mm"):+0;-0;0} mm\n" +
                $"斜梯 {Dim("stair_intervals"):0} 个间距 · 节距 {Dim("stair_pitch_mm"):0.00} mm · 标高以中跨踏板为零\n" +
                $"APDL 计算悬长 {_adaptiveApdlCantileverMm:0.00} mm · {gpNote}";
            if (status == "ANALYSIS_ONLY") CsFaultLayerBadge = "仅供分析";
            if (row.GetProperty("boarding_review").GetProperty("radial_margin_mm").GetDouble() < 0)
                CsFaultLayerBadge = status == "ANALYSIS_ONLY" ? "仅供分析 · 登临待核" : "登临待核";
            if (status == "ANALYSIS_ONLY" || CsFaultLayerBadge.Contains("登临待核"))
            {
                CsFaultLayerBgHex = "#FFFEF3C7";
                CsFaultLayerFgHex = "#FF92400E";
            }
            var warning = status == "ANALYSIS_ONLY" ||
                row.GetProperty("boarding_review").GetProperty("radial_margin_mm").GetDouble() < 0 ||
                row.GetProperty("review_near_clearance_limit").GetBoolean();
            CsVerdictFgHex = warning ? "#FF854D0E" : "#FF164E63";
            CsVerdictBgHex = warning ? "#FFFEF9C3" : "#FFECFEFF";
            CsRepairStatusText = "本地几何初选，保留原桥尺寸和项目材料。" +
                (_csDecisionMemory.Objective switch
                {
                    "clearance" => "同等建模与登临条件下优先净距较大的方案。",
                    "edits" => "同等建模与登临条件下优先减少参数改动。",
                    _ => "同等建模与登临条件下优先主弦估算用量较小的方案。"
                }) + "实际质量待仿真核对。";
            AppendLog(CsAdaptiveText + " · " + message + " · " + CsAdaptiveTrace, source: "CrossSection");
            generate = build && status == "MODEL_CANDIDATE" && row.GetProperty("can_generate_copy").GetBoolean();
            if (build && !generate) CsCadStatusText = "已保留分析候选，没有启动普通母型生成器。";
        }
        catch (Exception ex) { AdaptiveStop("CONTROLLER_ERROR", "自适应选型未完成。" + ex.GetBaseException().Message); }
        finally { IsCrossSectionBusy = false; }
        if (generate) await RunCrossSectionCadRebuildAsync();
    }
}

