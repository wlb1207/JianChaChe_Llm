using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private SectionDesignAdvisorResult? _sectionAdvisorResult;
    private string? _advisorSnapshot;
    private string? _lastAdvisorQuestion;
    private (string Code, double Ratio, decimal? Platform)? _sectionPlateDraft;
    private string _repairGoalText = "";
    private string _sectionConcerns = "";
    private (ChatSuggestedAction Button, string Snapshot)? _pendingEstimate;
    public AsyncRelayCommand<ChatSuggestedAction> SectionChatActionCommand { get; private set; } = null!;
    private bool IsEstimated(string key) => _csFieldStates.GetValueOrDefault(key) == CrossSectionFieldState.EstimatedReference;
    public bool CsEstimatedReference => _csFieldStates.Values.Contains(CrossSectionFieldState.EstimatedReference);
    private bool CanEstimateSection => !CsNeedsProfile && !CsIsStreamlinedBox &&
        (ReadDimension(CsDeckTotalWidthText) is not null ||
            ReadDimension(CsBottomWidthText) is not null && ReadDimension(CsGirderHeightText) is not null);
    public string CsEstimatedWarning => CsEstimatedReference
        ? "常规箱梁暂估参考 · " + string.Join("、", CsDimensions.Where(d => d.Estimated)
            .Select(d => $"{d.Name} {d.Value}{d.Unit}")) + "。正式 ANSYS/CAD 实算前请核对实测值，并在对话中补充确认。"
        : string.Empty;

    private string SectionSnapshot() => JsonSerializer.Serialize(new
    {
        task = CurrentConversationTaskKey, project = ActiveProject?.Id, CsPromptText, CsFrozenLayout,
        request = AdaptiveRequest(), _csDecisionMemory.PermittedPlates, _csSoftMassWaivable, _csRequiresLocalZoneCheck,
        _scopeReference, CsNeedsProfile, CsEstimatedWarning
    });

    private SectionAdvisorContext AdvisorContext() => new(BuildBridgeInputFromFields(), CsSelectedN1, CsSelectedN2,
        CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T, SectionMaterials(), CsFrozenLayout, _csHardLocks,
        _csDecisionMemory.LockedN1, _csDecisionMemory.LockedN2, _csDecisionMemory.PortalMinimum,
        _csDecisionMemory.PermittedPlates, _csSoftMassCapKg, _csMassCapMode, _lastCrossSectionApdl, _csMassCapScope);

    private void ForgetSectionActions()
    {
        _sectionAdvisorResult = null;
        _advisorSnapshot = null;
        _lastAdvisorQuestion = null;
        _pendingConcept = null;
        _pendingRelaxation = null;
        _pendingEstimate = null;
        _diagnosticAction = null;
        _repairGoalText = "";
    }

    // A serialized conversation is a transcript. Only actions issued by the current
    // window for the same frozen input can perform a side effect.
    private async Task HandleSectionActionAsync(ChatSuggestedAction? action)
    {
        if (action is null || IsAssistantBusy || IsCrossSectionBusy) return;
        if (HasCurrentSectionConversation)
        {
            var snapshot = SectionSnapshot();
            if (_pendingEstimate is { } estimate && ReferenceEquals(estimate.Button, action) && estimate.Snapshot == snapshot)
            {
                _pendingEstimate = null;
                await ApplyConventionalEstimateAsync();
                return;
            }
            if (_pendingRelaxation is { } p && ReferenceEquals(p.Button, action) && p.Snapshot == snapshot)
            {
                _pendingRelaxation = null;
                await ConfirmRelaxationAsync(p);
                return;
            }
            if (_pendingConcept is { } concept && ReferenceEquals(concept.Button, action) && concept.Snapshot == snapshot)
            {
                _pendingConcept = null;
                await PreviewConceptAsync(concept);
                return;
            }
            if ((_advisorSnapshot == snapshot && _sectionAdvisorResult?.SuggestedActions.Any(a => ReferenceEquals(a, action)) == true) ||
                (_diagnosticAction is { } d && ReferenceEquals(d.Button, action) && d.Snapshot == snapshot))
            {
                await SendQuickPromptCommand.ExecuteAsync(action.Prompt);
                return;
            }
        }
        PostSectionMessage("这条建议对应的断面或条件已变更，请重新比较当前方案。");
    }

    private void PostSectionMessage(string text, IReadOnlyList<ChatSuggestedAction>? actions = null,
        string badge = "断面工作台", string kind = "LocalEngine")
    {
        AddAssistantMessageForTask(null, KnowledgeDisclosureGuard.SanitizeUserFacingText(text), roleDisplay: "智能设计助手", suggestedActions: actions,
            sourceBadgeText: badge, sourceKind: kind);
        PersistActiveConversationSnapshot();
    }

    private bool SectionButtonIntent(string input) =>
        input.Contains("同意放宽") || input.Contains("预览该概念构型") ||
        _pendingRelaxation is not null && Regex.IsMatch(input, @"(?:同意|确认|批准|接受).{0,6}(?:放宽|提议|提案|解锁|继续寻优)");

    // Once an advisor has offered choices, a short question can refer to them
    // without repeating the name of any part. Leave independent tools and
    // explicit changes of subject in their own conversational workflows.
    private bool SectionContextQuestion(string text) =>
        _sectionAdvisorResult is not null &&
        (IsQuestionOnlyInput(text) || Regex.IsMatch(text, @"(?:多少|划算|呢|区别|解释一下|说具体点|详细说说)[。！! ]*$")) &&
        !Regex.IsMatch(text, @"新话题|换个话题|另外问|无关|不谈(?:这个|断面)|你是谁|天气|几点|系统设置|API.?Key|软件版本|会话管理|打开模型|SolidWorks|导出|生成(?:报告|计算书)|(?:检索|查询|查一下)(?:知识库|规范|标准)", RegexOptions.IgnoreCase);

    private async Task<bool> TryHandleWave4D1SectionConversationAsync(string input, ActiveConversationTask task, bool hypothetical = false)
    {
        if (!HasCurrentSectionConversation || CsNeedsProfile || string.IsNullOrWhiteSpace(input)) return false;
        var text = input.Trim();
        // A standalone definition still needs approved standard excerpts even
        // while the user has a design open. Keep design-specific comparisons here.
        if (Regex.IsMatch(text, @"(?:什么是(?:静力学?|应力|强度)|(?:静力学?|应力|强度)(?:是什么|是什么意思))") &&
            !Regex.IsMatch(text, @"当前|本桥|这个桥|断面|方案|[0-9]号|如何选|对比|比较|预筛|实算")) return false;
        // Commands must be affirmative and complete. Questions, conditions and
        // negative imperatives must never start an expensive solve.
        var cmd = Regex.Replace(text, @"[\s，,。！!]", "");
        cmd = Regex.Replace(cmd, @"^(?:麻烦|请|帮我|请你|替我|现在|直接|先|我要|对当前方案|为当前方案|给我)+", "");
        cmd = Regex.Replace(cmd, @"(?:一下|吧|谢谢)$", "");
        var adopt = Regex.Match(cmd, @"^(?:采纳|选用|选择|采用)(?:第)?方案([0-9一二三])$");
        bool repair = Regex.IsMatch(cmd, @"^(?:启动|开始|执行|进行)?(?:AI)?(?:自主寻优|自主闭环修正|解决超限|自动找最轻(?:的)?方案|跨层修正|跨层寻优|闭环修正|闭环寻优|自动寻优|自主优化|自动优化)(?:当前方案)?$", RegexOptions.IgnoreCase);
        bool solve = Regex.IsMatch(cmd,
            @"^(?:(?:启动|执行|开始|运行|进行|用|调用)?(?:ANSYS|有限元|APDL)(?:对|复核|计算|验证)?(?:当前方案|这个新桥|新桥方案)?(?:算一下|算|实算|独立实算|复核|计算|验证)?|(?:当前方案|这个新桥|新桥方案)(?:用)?(?:ANSYS|有限元|APDL)(?:算|实算|复核|计算)|(?:启动|开始|执行|独立)实算)$",
            RegexOptions.IgnoreCase) && !Regex.IsMatch(cmd, "^(ANSYS|APDL|有限元)$", RegexOptions.IgnoreCase);
        bool protectedAction = SectionButtonIntent(text);
        bool noDrawing = Regex.IsMatch(cmd, @"^(?:我|手头|我手头|目前|暂时|现在)*(?:没有|没图纸|没有图纸|不知道|不清楚|没有这些尺寸|没有细部图纸|没有详细图纸)(?:了|啊|呢)?$");
        bool wantsPreview = noDrawing || Regex.IsMatch(cmd, @"按常规(?:箱梁)?(?:估算|暂估)|先(?:按常规)?(?:估算|暂估)|(?:先|帮我)出个?初步方案|暂估并预览") &&
            !Regex.IsMatch(cmd, @"不要|先别|不能|禁止|不用|取消|能否|是否|为什么|[？?]");
        bool estimate = wantsPreview && !CsIsStreamlinedBox && (CsMissingFieldKeys.Count > 0 || MissingSectionDimensions() is not null || _scopeReference);
        bool referringBack = _sectionAdvisorResult is not null && Regex.IsMatch(text,
            @"^(?:那|这|它|前者|后者|刚才|上述|第[一二三123]个|再解释|再说说|继续分析|能详细|展开说|还有别的|值不值|能省|有多|贵在哪|便宜点|安全么|划算吗|理由呢)");
        bool followUp = _lastSelectedCandidate != null && (hypothetical || referringBack || SectionContextQuestion(text) || Regex.IsMatch(text,
            @"方案|对比|比较|权衡|为什么|推荐|刚度|下垂|太晃|发软|防撞|碰梁|钢材|铝合金|铝板|板材|踏板|走道板|换材|轻多少|贵多少|成本|报价|现货|挠度|应力|模态|疲劳|超限|预筛|上界|预测|寻优|闭环|净距|可达|布置|弦杆|N[12]|PI.?GP|UCB|ANSYS|实算|能轻|再轻|哪个|这几种|有何区别|这么选|依据呢|那它|还有呢|风险|怎么改|可行吗|能否通过|太重|腐蚀|生锈|海边|耐蚀|太贵|价格|工期|性价比|造价|维护|寿命|刚性|振动|抗风|载荷|提载|余量|减重|轻量|规范依据|限值|承载|可达|焊接|变形|支座|受力|斜臂|中跨|截面|安全系数|净空|包络", RegexOptions.IgnoreCase));
        if (!adopt.Success && !repair && !solve && !followUp && !protectedAction && !estimate && !noDrawing &&
            !Regex.IsMatch(text, "为什么.*代理|引用内容|代理.*给.*值")) return false;

        void Reply(string value, IReadOnlyList<ChatSuggestedAction>? actions = null)
        {
            AddAssistantMessageForTask(task, value, roleDisplay: "智能设计助手", sourceUserInput: input,
                suggestedActions: actions, sourceBadgeText: "断面工作台", sourceKind: "LocalEngine");
            RecordConversationTurnForTask(task, input, value);
            PersistActiveConversationSnapshot();
        }
        if (IsCrossSectionBusy) Reply("当前断面仍在校核，完成后可继续。");
        else if (protectedAction) Reply("请点击当前提案下方的确认按钮。文字回复不会改锁或切换概念构型。");
        else if (estimate)
        {
            await ApplyConventionalEstimateAsync(task, text);
        }
        else if (noDrawing) Reply("已保留当前断面与锁定条件。没有新图纸时，可以继续比较现有方案。");
        else if (CsEstimatedReference && (solve || repair)) Reply(CsEstimatedWarning);
        else if (DesignScopeIssue(repair) is string blocked || CsMissingFieldKeys.Count != 0)
            Reply(DesignScopeIssue(repair) ?? CsReviewHint);
        else if (adopt.Success)
        {
            int option = adopt.Groups[1].Value switch { "一" => 1, "二" => 2, "三" => 3, var n => int.Parse(n) };
            var row = _sectionAdvisorResult?.Candidates.FirstOrDefault(a => a.OptionNumber == option);
            if (row is null || _advisorSnapshot != SectionSnapshot() || !SectionDesignAdvisorService.IsLegal(AdvisorContext(), row))
                Reply($"方案{option}不在当前有效候选中，或与锁定条件冲突。未修改画布，请重新比较方案。");
            else
            {
                ApplyAdvisorCandidate(row);
                _advisorSnapshot = SectionSnapshot();
                Reply($"已采纳{row.Summary}。右侧三维与二维预览已同步。{CsPiGpStatusText}，尚未完成当前构型的 ANSYS 与 CAD 验证。" +
                    (CsEstimatedReference ? "\n" + CsEstimatedWarning : ""),
                    _sectionAdvisorResult!.SuggestedActions.Where(x => x.Kind is "SectionSolve" or "SectionRepair").ToArray());
            }
        }
        else if (solve || repair)
        {
            ShowDesignStep(3);
            if (repair)
            {
                _repairGoalText = text;
                await RunCrossLayerRepairAsync();
            }
            else await RunCrossSectionApdlAsync();
        }
        else await ReplyWithAdvisorAsync(task, text, initial: false, hypothetical);
        return true;
    }

    private async Task ReplyWithAdvisorAsync(ActiveConversationTask? task, string input, bool initial, bool hypothetical = false)
    {
        var snapshot = SectionSnapshot();
        var project = ActiveProject;
        var ct = task?.Cancellation.Token ?? CancellationToken.None;
        UpdateTaskProgress(task, "① 正在解析桥型与荷载条件...");
        var menu = !initial && snapshot == _advisorSnapshot ? _sectionAdvisorResult : null;
        var c = AdvisorContext() with { PreviousQuestion = menu is null ? null : _lastAdvisorQuestion, Hypothetical = hypothetical,
            EstimatedFields = CsEstimatedWarning, Concerns = _sectionConcerns };
        var result = await new SectionDesignAdvisorService().BuildAsync(_llmService, c, input, menu, ct,
            message => UpdateTaskProgress(task, message));
        if (!ReferenceEquals(project, ActiveProject) || !IsTaskActiveOnUi(task) || ct.IsCancellationRequested) return;
        if (snapshot != SectionSnapshot())
        {
            PostSectionMessage("分析期间条件已变化，已舍弃旧方案。请按当前断面重新比较。");
            return;
        }
        _sectionAdvisorResult = result;
        if (CsEstimatedReference)
            _sectionAdvisorResult = result = result with { SuggestedActions = result.SuggestedActions.Where(a => a.Kind == "SectionAdopt").ToArray() };
        ShowKnowledgeHits(result.Knowledge);
        _lastAdvisorQuestion = initial ? null : ShortLine(input);
        _advisorSnapshot = snapshot;
        var matched = result.Candidates.FirstOrDefault(a => a.Request(c).AsSpan().SequenceEqual(CurrentGateRequest()));
        if (matched?.Gate is { } gate) ApplyCleanGateReadback(gate);
        var heading = initial && _lastSelectedCandidate is { IsFeasible: true } candidate
            ? $"**断面初筛推荐 · 中跨{candidate.N1}节 · 斜臂{candidate.N2}节**\n" +
              $"额定载荷 {c.Bridge.RatedLoadKn:0.##} kN，{_lastCrossSectionSolve?.FeasibleCount} 组满足母型几何条件。{CsPreviewMetrics}。\n\n"
            : "";
        var text = KnowledgeDisclosureGuard.SanitizeUserFacingText(heading +
            (initial && _sectionConcerns.Length > 0 ? _sectionConcerns + "\n\n" : "") +
            (CsEstimatedReference ? "**" + CsEstimatedWarning + "**\n\n" : "") + result.Markdown);
        AddAssistantMessageForTask(task, text, roleDisplay: "智能设计助手", suggestedActions: result.SuggestedActions,
            sourceUserInput: input, sourceBadgeText: result.UsedLiveLlm ? "ChatGPT 工程顾问" : "本地工程顾问 · 离线比较",
            sourceKind: result.UsedLiveLlm ? "Llm" : "LocalEngine");
        if (task is not null) RecordConversationTurnForTask(task, input, text);
        PersistActiveConversationSnapshot();
    }

    private static string SectionConcerns(string input)
    {
        var notes = new List<string>();
        if (Regex.IsMatch(input, @"(?<!不需要)(?<!无需)(?<!不用)过墩"))
            notes.Add("先筛选单层不可伸缩标准段。过墩机构超出当前模板范围，需专项设计。");
        var checks = new List<string>();
        if (Regex.IsMatch(input, "海边|盐雾|防腐|生锈|耐蚀")) checks.Add("海边防腐与钢铝接触隔离");
        if (Regex.IsMatch(input, "风大|风压|抗风")) checks.Add("抗风工况");
        if (Regex.IsMatch(input, "轻一点|减重|轻量化|太重")) checks.Add("铝踏板的减重与材料费");
        if (Regex.IsMatch(input, @"(?:脚踩板|踩踏板|走道板|踏板).{0,6}(?:软|晃|刚)|踩踏刚度")) checks.Add("走道板的局部踩踏刚度");
        if (checks.Count > 0) notes.Add("比较方案时，重点核对" + string.Join("、", checks) + "。");
        return string.Join("", notes);
    }

    // A later model summary cannot promote an estimate into a measured input.
    // Only an explicit field in the new user turn can clear its reference flag.
    private void MergeSectionFieldStates(CrossSectionNlParseOutcome outcome, string input, bool update)
    {
        var states = outcome.FieldStates?.ToDictionary(kv => kv.Key, kv => kv.Value) ?? new();
        var flange = CrossSectionClosedLoopBridgeService.ReadWingThickness(input);
        if (flange.Root.HasValue) states["wing_root_thick_mm"] = CrossSectionFieldState.UserSpecified;
        if (flange.Tip.HasValue) states["wing_tip_thick_mm"] = CrossSectionFieldState.UserSpecified;
        if (update && CsEstimatedReference)
        {
            var explicitFields = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(input).FieldStates!;
            foreach (var old in _csFieldStates.Where(p => p.Value == CrossSectionFieldState.EstimatedReference))
            {
                var supplied = old.Key switch
                {
                    "wing_root_thick_mm" => flange.Root.HasValue,
                    "wing_tip_thick_mm" => flange.Tip.HasValue,
                    "inspection_targets" => CrossSectionClosedLoopBridgeService.ParseInspectionTargets(input, null).Count > 0,
                    _ => explicitFields.TryGetValue(old.Key, out var kind) && kind == CrossSectionFieldState.UserSpecified
                };
                states[old.Key] = supplied ? CrossSectionFieldState.UserSpecified : CrossSectionFieldState.EstimatedReference;
            }
        }
        _csFieldStates = states;
    }

    private async Task ApplyConventionalEstimateAsync(ActiveConversationTask? task = null, string input = "按常规箱梁暂估并预览方案")
    {
        if (!CanEstimateSection || CsIsFixedRail && ReadDimension(CsRailGaugeText) is null)
        {
            PostSectionMessage(CsIsFixedRail && ReadDimension(CsRailGaugeText) is null
                ? "已有固定轨道，不能擅自改为自由布轨。请先提供实测轨距。"
                : "普通箱梁暂估至少需要桥面总宽，或底板宽和梁高。请先补充这些尺寸。");
            return;
        }
        var wt = ReadDimension(CsDeckTotalWidthText) ?? Math.Round(ReadDimension(CsBottomWidthText)!.Value / 0.45);
        var wb = ReadDimension(CsBottomWidthText) ?? Math.Round(wt * 0.45);
        if (wt - wb < 2 || wb <= 0 || ReadDimension(CsWebTopWidthText) is double explicitWeb && (explicitWeb <= wb || explicitWeb >= wt))
        {
            PostSectionMessage("请核实桥面总宽、腹板顶宽和底板宽，应从大到小排列。未改动已给出的尺寸。");
            return;
        }
        _pendingEstimate = null;
        IsCrossSectionBusy = true;
        try
        {
            var states = _csFieldStates.ToDictionary(x => x.Key, x => x.Value, StringComparer.Ordinal);
            void Supply(string key, string original, double value, Action<string> setter)
            {
                if (!string.IsNullOrWhiteSpace(original)) return;
                setter(value.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture));
                states[key] = CrossSectionFieldState.EstimatedReference;
            }
            Supply("deck_total_width_mm", CsDeckTotalWidthText, wt, v => CsDeckTotalWidthText = v);
            Supply("bottom_width_mm", CsBottomWidthText, wb, v => CsBottomWidthText = v);
            Supply("girder_height_mm", CsGirderHeightText, Math.Round(wt * 0.18), v => CsGirderHeightText = v);
            Supply("web_top_width_mm", CsWebTopWidthText, Math.Clamp(Math.Round(wb + 0.35 * (wt - wb)), wb + 1, wt - 1), v => CsWebTopWidthText = v);
            Supply("wing_root_thick_mm", CsWingRootText, 450, v => CsWingRootText = v);
            Supply("wing_tip_thick_mm", CsWingTipText, 250, v => CsWingTipText = v);
            Supply("walkway_to_soffit_mm", CsWalkwayClearanceText, 2000, v => CsWalkwayClearanceText = v);
            Supply("rated_load_kn", CsRatedLoadKnText, 15, v => CsRatedLoadKnText = v);
            if (!CsIsFixedRail && !CsIsFreeRail)
            {
                CsIsFreeRail = true;
                states["rail_mode"] = CrossSectionFieldState.EstimatedReference;
            }
            if (_scopeReference || !CsInspectSoffit && !CsInspectWeb && !CsInspectWing)
            {
                CsInspectSoffit = CsInspectWeb = CsInspectWing = true;
                states["inspection_targets"] = CrossSectionFieldState.EstimatedReference;
                _scopeReference = false;
            }
            if (states.GetValueOrDefault("walkway_to_soffit_mm") == CrossSectionFieldState.EstimatedReference)
                ChooseReferenceWalkwayClearance();
            _csFieldStates = states;
            NotifyCrossSectionProvenanceChanged();
            NotifySectionDrawing();
            SolveCrossSectionCore();
            SelectLockedSectionCandidate();
            CsDefinitionFeedback = CsEstimatedWarning;
            CsUse3D = true;
            ShowDesignStep(2);
            if (_lastSelectedCandidate?.IsFeasible != true || DesignScopeIssue(false) is not null)
            {
                PostSectionMessage(CsEstimatedWarning + "\n" + (DesignScopeIssue(false) ?? CsVerdictDetail) +
                    "\n未找到符合当前约束的组合，请核对图纸尺寸和检修范围。");
                return;
            }
            await ReplyWithAdvisorAsync(task, input, initial: true);
        }
        finally { IsCrossSectionBusy = false; }
    }

    // Only an unmeasured walkway height is adjustable. Keep the closest
    // geometrically feasible 25 mm step to 2 m without changing any limit.
    private void ChooseReferenceWalkwayClearance()
    {
        var input = BuildBridgeInputFromFields();
        foreach (var height in Enumerable.Range(0, 17).Select(i => 1800 + 25 * i).OrderBy(h => Math.Abs(h - 2000)))
        {
            if (height < CrossSectionEnvelopeService.Jt1430WalkwayClearanceMinMm ||
                height > CrossSectionEnvelopeService.Jt1430WalkwayClearanceMaxMm) continue;
            var result = CrossSectionEnvelopeService.Solve(input with { WalkwayToSoffitMm = height }, (double)CsChordH);
            if (!result.Candidates.Any(row => row.IsFeasible &&
                (_csDecisionMemory.LockedN1 is null || _csDecisionMemory.LockedN1 == row.N1) &&
                (_csDecisionMemory.LockedN2 is null || _csDecisionMemory.LockedN2 == row.N2))) continue;
            CsWalkwayClearanceText = height.ToString(System.Globalization.CultureInfo.InvariantCulture);
            if (height != 2000)
                _sectionConcerns += $" 原暂估净高 2000 mm 未通过几何筛选，按 25 mm 步长试取最近的可行净高 {height} mm。";
            break;
        }
    }
    private void ApplyAdvisorCandidate(SectionDesignAdvisorCandidate row)
    {
        _pendingConcept = null;
        _pendingRelaxation = null;
        _diagnosticAction = null;
        InvalidateCrossSectionVerification("已切换方案");
        ClearAdaptiveVerdict();
        _suppressCsChordRefresh = true;
        try
        {
            CsChordB = row.ChordB;
            CsChordH = row.ChordH;
            CsChordT = row.ChordT;
            CsWebT = row.WebT;
            CsCol70T = row.Col70T;
            var state = row.State;
            _sectionPlateDraft = (row.Plate, state.PlateMatRatio, state.CrossSectionPlatformT);
            _sectionPlateOverride = (state.PlateMidT, state.PlateIncT, state.EffectivePlateKickT);
            SelectedTrussMaterialCode = state.TrussMaterialCode;
            SelectedPortalMaterialCode = state.PortalMaterialCode;
            SelectedGuardrailMaterialCode = state.GuardrailMaterialCode;
            SelectedPlateMaterialCode = row.Plate;
            _draftPrepared = false;
            OnPropertyChanged(nameof(CsWalkwayThickness));
            OnPropertyChanged(nameof(CsPreviewMaterials));
            OnPropertyChanged(nameof(CsPreviewHint));
        }
        finally { _suppressCsChordRefresh = false; }
        SolveCrossSectionCore();
        SelectSectionPair(row.N1, row.N2);
        CsUse3D = true;
        ShowDesignStep(2);
        if (row.Gate is { } gate) ApplyCleanGateReadback(gate);
        else _ = QueueSectionScreeningAsync();
        CsRepairStatusText = $"已采纳{row.Summary} · 仅更新断面设计草稿";
        SyncCrossSectionSnapshotToActiveProject();
    }

    private void SelectSectionPair(int n1, int n2)
    {
        if (_lastCrossSectionSolve?.Candidates.FirstOrDefault(c => c.N1 == n1 && c.N2 == n2 && c.IsFeasible) is not { } exact) return;
        var row = CrossSectionCandidates.FirstOrDefault(x => x.Candidate.N1 == n1 && x.Candidate.N2 == n2);
        if (row is null)
        {
            row = new CrossSectionCandidateRowViewModel { Candidate = exact };
            CrossSectionCandidates.Add(row);
        }
        SelectCrossSectionCandidateCommand.Execute(row);
    }
}
