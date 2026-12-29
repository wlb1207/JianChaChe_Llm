using System.Globalization;
using System.IO;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed record SectionExample(string Label, string Prompt);
public sealed record SectionDimension(string Key, string Symbol, string Name, string Value, string Unit,
    bool Missing, bool Reference, string Example, bool Estimated = false, bool ExpertMode = false)
{
    public string State => Missing ? "待补充" : Estimated ? "常规暂估参考" : Reference ? "默认参考" : "对话提取";
    public string Text => $"{(ExpertMode ? Symbol : Name)}  {(Missing ? "待补充" : Value + Unit)}";
    public string Foreground => Missing ? "#DC2626" : Reference ? "#52647D" : "#06765E";
    public string Background => Missing ? "#FEF2F2" : Reference ? "#EFF3F8" : "#E7F8F1";
}

public sealed partial class MainViewModel
{
    private const string MissingExample = "有一座 16 米宽的箱梁桥，桥底既有 4.2 米老轨道不能改，额定载重 2 吨，帮我设计检查车";
    public IReadOnlyList<SectionExample> SectionExamples { get; } =
    [
        new("15m 普通箱梁", "普通箱梁桥，桥面总宽 15 米，底板宽 6.8 米，腹板顶宽 9 米，梁高 2.6 米，翼缘根厚 400 毫米，端厚 220 毫米，既有轨距 4.2 米，踏板净高 2 米，载重 15 kN，全断面检修。"),
        new("17.6m 固定轨", "宽幅箱梁桥，桥面总宽 17.6 米，底板宽 7.4 米，腹板顶宽 11 米，梁高 3.4 米，翼缘根厚 450 毫米，端厚 250 毫米，既有轨距 4.2 米不能改，踏板净高 2 米，额定载重 15 kN，全断面检修。"),
        new("25kN 重载", "新建箱梁桥，桥面总宽 17.6 米，底板宽 7.4 米，腹板顶宽 11 米，梁高 3.4 米，翼缘根厚 450 毫米，端厚 250 毫米，自由布轨，踏板净高 2 米，载重 25 kN，全断面检修。"),
        new("28m 扁平风嘴", "扁平流线型钢箱梁，桥面总宽 28 米，平底宽 18 米，梁高 3 米，风嘴外尖距梁底高 2.4 米，既有轨距 4.2 米，踏板净高 2 米，载重 15 kN，全断面检修。"),
        new("缺参引导示例", MissingExample)
    ];

    private static readonly HashSet<string> FormProperties =
    [
        nameof(CsBottomWidthText), nameof(CsWebTopWidthText), nameof(CsDeckTotalWidthText), nameof(CsGirderHeightText),
        nameof(CsRailGaugeText), nameof(CsWalkwayClearanceText), nameof(CsRatedLoadKnText), nameof(CsNoseTipHeightText),
        nameof(CsWingRootText), nameof(CsWingTipText), nameof(CsIsFixedRail), nameof(CsIsFreeRail), nameof(CsIsStreamlinedBox),
        nameof(CsMinGapText), nameof(CsMaxReachText), nameof(CsInspectSoffit), nameof(CsInspectWeb), nameof(CsInspectWing)
    ];
    private string? _sectionDialogueKey;
    private string? _profileKind;
    private bool _scopeReference;
    private string? _focusedSectionKey;
    private JsonObject? _drawing;
    private JsonObject? _profileSolution;
    public JsonObject? CsProfileSolution => _profileSolution;
    public bool CsHasProfilePreview => _profileSolution?["selected"] is not null;
    public bool CsShowBoxEnvelope => !CsNeedsProfile;
    public string CsProfileSelection => CsHasProfilePreview && _profileSolution!["selected"] is JsonNode selected
        ? $"图纸断面初筛 · 中跨{selected["n1"]}节·斜臂{selected["n2"]}节    ·    轨距 {selected["rail_mm"]!.GetValue<double>():0.#} mm    ·    净距 {selected["clearance_mm"]!.GetValue<double>():0.0} mm"
        : "等待核实图纸尺寸与挂轨边";

    private void SetProfileSolution(JsonObject? detail)
    {
        _profileSolution = detail;
        OnPropertyChanged(nameof(CsProfileSolution));
        OnPropertyChanged(nameof(CsHasProfilePreview));
        OnPropertyChanged(nameof(CsSelectionSummary));
        OnPropertyChanged(nameof(CurrentSchemeSummary));
        OnPropertyChanged(nameof(CsSectionSpecLine));
    }
    private string _profileNote = "";
    private bool HasSectionHistory => _sectionDialogueKey is not null || _lastCrossSectionSolve is not null || _drawing is not null;
    private bool HasCurrentSectionConversation => _sectionDialogueKey == CurrentConversationTaskKey;
    public bool CsNeedsProfile => _profileKind is not null || _drawing is not null;
    public string CsBridgeKind => _profileKind ?? (CsIsStreamlinedBox ? "扁平流线风嘴箱梁" : "普通箱梁");
    public string CsProfileNote => _profileNote;
    public string? CsFocusedFieldKey
    {
        get => _focusedSectionKey;
        set => SetProperty(ref _focusedSectionKey, value);
    }
    public IReadOnlySet<string> CsMissingFieldKeys => CsDimensions.Where(d => d.Missing).Select(d => d.Key).ToHashSet();
    public string CsReviewHint => CsNeedsProfile ? CsProfileNote :
        CsEstimatedReference ? CsEstimatedWarning :
        CsMissingFieldKeys.Count > 0 ? $"还需补充 {CsMissingFieldKeys.Count} 项，请在主对话中继续说明。" :
        MissingSectionDimensions() is not null || _scopeReference ? "尺寸可供初筛。实算前请核实参考厚度和检修范围。" :
        "输入已就绪。调整尺寸后可重新执行断面初筛。";

    public IReadOnlyList<SectionDimension> CsDimensions
    {
        get
        {
            var items = new List<SectionDimension>();
            void Add(string key, string symbol, string name, string text, string example, string unit = " mm",
                string? fallback = null, bool specified = false)
            {
                var number = ReadDimension(text);
                var missing = number is null && fallback is null;
                var estimated = _csFieldStates.GetValueOrDefault(key) == CrossSectionFieldState.EstimatedReference;
                var reference = estimated || !specified && (!_csFieldStates.TryGetValue(key, out var state) ||
                    state is CrossSectionFieldState.DefaultPreset or CrossSectionFieldState.UserAdjustable);
                var value = number?.ToString("0.###", CultureInfo.InvariantCulture) ?? fallback ?? "";
                items.Add(new(key, symbol, name, value, unit, missing, reference, example,
                    estimated,
                    IsExpertReviewMode));
            }
            Add("deck_total_width_mm", "Wt", "桥面总宽", CsDeckTotalWidthText, "桥面总宽 17.6 米");
            if (!CsNeedsProfile)
            {
                Add("bottom_width_mm", "Wb", "底板宽", CsBottomWidthText, "底板宽 7.4 米");
                if (!CsIsStreamlinedBox) Add("web_top_width_mm", "W_web", "腹板顶宽", CsWebTopWidthText, "腹板顶宽 11 米");
            }
            Add("girder_height_mm", "Hg", "梁高", CsGirderHeightText, "梁高 3.4 米");
            if (CsIsFreeRail) items.Add(new("rail_mode", "G", "轨道模式", "自由布轨", "", false, IsEstimated("rail_mode"), "", IsEstimated("rail_mode"), IsExpertReviewMode));
            else if (CsIsFixedRail) Add("rail_gauge_mm", "G", "既有轨距", CsRailGaugeText, "既有轨距 4.2 米");
            else items.Add(new("rail_mode", "G", "固定轨距或自由布轨", "", "", true, false, "既有轨距 4.2 米"));
            Add("walkway_to_soffit_mm", "h", "踏板净高", CsWalkwayClearanceText, "踏板净高 2 米");
            if (CsIsStreamlinedBox) Add("nose_tip_height_mm", "H_nose", "风嘴高", CsNoseTipHeightText, "风嘴高 2.4 米");
            else if (!CsNeedsProfile)
            {
                var high = ReadDimension(CsGirderHeightText) >= 3200;
                Add("wing_root_thick_mm", "t_root", "翼缘根厚", CsWingRootText, "翼缘根厚 450 毫米",
                    fallback: CsWingRootText.Length == 0 ? high ? "450" : "400" : null, specified: CsWingRootText.Length > 0 && HasCurrentSectionConversation);
                Add("wing_tip_thick_mm", "t_tip", "翼缘端厚", CsWingTipText, "翼缘端厚 250 毫米",
                    fallback: CsWingTipText.Length == 0 ? high ? "250" : "220" : null, specified: CsWingTipText.Length > 0 && HasCurrentSectionConversation);
            }
            Add("rated_load_kn", "载重", "额定载重", CsRatedLoadKnText, "额定载重 15 kN", " kN");
            Add("min_clearance_mm", "净距下限", "最小净距", CsMinGapText, "最小防撞净距 150 毫米");
            Add("max_reach_mm", "覆盖上限", "最大检修距离", CsMaxReachText, "最大检修距离 3.3 米");
            var targets = new[] { CsInspectSoffit ? "梁底" : "", CsInspectWeb ? "腹板" : "", CsInspectWing ? "翼缘" : "" };
            var selected = string.Join("、", targets.Where(t => t.Length > 0));
            items.Add(new("inspection_targets", "检修", "检修区域", selected, "", selected.Length == 0,
                _scopeReference || !HasCurrentSectionConversation || IsEstimated("inspection_targets"), "全断面检修", IsEstimated("inspection_targets"), IsExpertReviewMode));
            return items;
        }
    }

    public string CsConciseDefinitionSummary
    {
        get
        {
            string Value(string value, string unit = " mm") =>
                ReadDimension(value) is double d ? d.ToString("0.###", CultureInfo.InvariantCulture) + unit : "待补充";
            var label = HasCurrentSectionConversation ? "当前断面" :
                ReadDimension(CsDeckTotalWidthText) is null ? "等待新桥条件" : "示例参考断面（输入新桥条件后自动替换）";
            var rail = CsIsFreeRail ? "自由布轨" : Value(CsRailGaugeText);
            var targets = string.Join("、", new[] { CsInspectSoffit ? "梁底" : "", CsInspectWeb ? "腹板" : "", CsInspectWing ? "翼缘" : "" }.Where(x => x.Length > 0));
            if (targets.Length == 0) targets = "待补充";
            return $"{label}\n桥面总宽 {Value(CsDeckTotalWidthText)}　底板宽 {Value(CsBottomWidthText)}　梁高 {Value(CsGirderHeightText)}\n" +
                $"轨距 {rail}　额定载重 {Value(CsRatedLoadKnText, " kN")}　检修范围 {targets}";
        }
    }

    public string CsConciseDefinitionHint =>
        "直接在左侧用自然语言描述或调整，无需手填表格。切换右上角「专家」可展开 12 项精细参数微调。";

    private void NotifySectionDrawing()
    {
        OnPropertyChanged(nameof(CsBridgeKind));
        OnPropertyChanged(nameof(CsNeedsProfile));
        OnPropertyChanged(nameof(CsShowBoxEnvelope));
        OnPropertyChanged(nameof(CsProfileNote));
        OnPropertyChanged(nameof(CsDimensions));
        OnPropertyChanged(nameof(CsMissingFieldKeys));
        OnPropertyChanged(nameof(CsReviewHint));
        OnPropertyChanged(nameof(CsEstimatedReference));
        OnPropertyChanged(nameof(CsEstimatedWarning));
        OnPropertyChanged(nameof(CsCanUseNativeTemplate));
        OnPropertyChanged(nameof(CsCanRunCrossLayerRepair));
        OnPropertyChanged(nameof(CsCanRunCadRebuild));
        OnPropertyChanged(nameof(CsCanRunSectionAnalysis));
        OnPropertyChanged(nameof(CsStep3ActionHint));
        OnPropertyChanged(nameof(CsConciseDefinitionSummary));
        OnPropertyChanged(nameof(CsConciseDefinitionHint));
    }

    private void ResetSectionDialogue()
    {
        CsUse3D = true;
        CsAngleMode = CsAngleModes[0];
        CsBraceTopology = "standard";
        ForgetSectionActions();
        ApplyCleanGateReadback(null);
        if (_sectionPlateDraft is not null)
            SelectedPlateMaterialCode = ActiveProject?.FiveDomainState?.EffectivePlateMaterialCode ?? "Q355B";
        if (_sectionTrussDraft is not null)
            SelectedTrussMaterialCode = ActiveProject?.FiveDomainState?.TrussMaterialCode ?? "Q355B";
        _sectionTrussDraft = null;
        _sectionPlateDraft = null;
        _sectionPlateOverride = null;
        _sectionWindOverride = null;
        _draftPrepared = false;
        CsDraftMessage = "";
        OnPropertyChanged(nameof(CsWalkwayThickness));
        _sectionDialogueKey = null;
        _profileKind = null;
        _drawing = null;
        SetProfileSolution(null);
        _scopeReference = false;
        _sectionConcerns = "";
        // The old dimensions are still on screen until the replacement is
        // parsed. Cancelling it must never turn estimated inputs into readings.
        _profileNote = "";
        CsFocusedFieldKey = null;
        NotifySectionDrawing();
    }

    private static string? ComplexProfile(string input) =>
        Regex.IsMatch(input, @"双(?:幅)?箱梁|分离双箱") ? "分离双箱梁" :
        Regex.IsMatch(input, @"[TＴt]\s*[形型]?\s*梁|五肋梁") ? "五肋 T 梁" : null;

    private static bool IsAngleTopologyOnlyTurn(string input)
    {
        // Consume at most one of each. Other dimensions, questions and commands keep their own route.
        var rest = BraceRequest.Replace(ArmAngleRequest.Replace(input, "", 1), "", 1);
        return rest.Length < input.Length && Regex.IsMatch(rest,
            @"\A(?:[\s，,、。！!；;？?]|请|麻烦|帮我|我想|我|把|将|一下|吧|呢|啊|呀|吗|看看|看下|看一眼|试试|试一下|试一试|预览|预览一下|效果|如何|怎么样|行不行|好不好|改用|换成|切换到|采用|用|和|并|同时|再|改|腹杆|拓扑|概念|变|" +
            LayoutVerb + @")*\z", RegexOptions.NonBacktracking);
    }

    private string ApplySectionLayoutTurn(string input)
    {
        if (!ApplySectionLayoutIntent(input)) return AngleRangeHint;
        ShowDesignStep(2);
        var reply = $"斜臂倾角已设为 {CsArmAngleDeg:0.##}° · {CsBraceShortName}。";
        if (CsPreviewGeometry is not { } g)
            return reply + "请补齐断面条件后查看示意净距和平台高差 ΔH。";

        reply += $"\n示意净距 {g.Clearance.SignedMm:+0.0;-0.0;0.0} mm · 平台高差 ΔH {g.DeltaHMm:+0.0;-0.0;0.0} mm。";
        var limit = Math.Max(CrossSectionEnvelopeService.DefaultMinCollisionClearanceMm, ReadDimension(CsMinGapText) ?? 0);
        if (g.Interferes)
            return reply + $"最大干涉 {Math.Abs(g.Clearance.SignedMm):0.0} mm，请调小倾角或增加节数。";
        return g.Clearance.SignedMm < limit
            ? reply + $"净距低于 {limit:0.##} mm，请调小倾角或增加节数。" : reply;
    }

    private async Task<bool> TryHandleSectionConversationAsync(string input, ActiveConversationTask task)
    {
        // Keep a written acknowledgement (including pasted dimensions or N2=...)
        // out of the requirement parser. Only the original proposal button can resume.
        if (HasCurrentSectionConversation && SectionButtonIntent(input) &&
            await TryHandleWave4D1SectionConversationAsync(input, task)) return true;
        if (!CsNeedsProfile && (HasCurrentSectionConversation || _sectionDialogueKey is null) &&
            (_lastSelectedCandidate is not null || _lastCrossSectionSolve is null) && IsAngleTopologyOnlyTurn(input))
        {
            var reply = IsCrossSectionBusy ? "当前断面正在处理，请稍后再调整。" : ApplySectionLayoutTurn(input);
            AddAssistantMessageForTask(task, reply, roleDisplay: "智能设计助手", sourceUserInput: input,
                sourceBadgeText: "断面交互", sourceKind: "LocalEngine");
            RecordConversationTurnForTask(task, input, reply);
            PersistActiveConversationSnapshot();
            return true;
        }
        var section = Regex.IsMatch(input, @"箱梁|[TＴt]\s*[型形]?\s*梁|桥梁?断面|桥梁?横截面|桥面(?:带风嘴)?(?:总)?宽|桥宽|腹板顶宽|风嘴|底板宽|既有轨距|踏板净高|W_web|Wb|Wt|H_nose|^宽\s*\d+(?:\.\d+)?\s*(?:米|m)");
        var dimensions = Regex.Matches(input, @"\d+(?:\.\d+)?\s*(?:毫米|厘米|米|mm|cm|m|吨|kN|kg|千牛)", RegexOptions.IgnoreCase);
        var dimension = dimensions.Count != 0;
        // A hypothetical load or dimension is an engineering question. The user
        // must explicitly change the brief before it can become solver input.
        if (HasCurrentSectionConversation && _lastSelectedCandidate is not null && dimension &&
            !Regex.IsMatch(input, @"另(?:一座|一条|一个)|新(?:建)?断面|换(?:一座|桥)|有一座|重新设计|新项目|新任务|确认修改|确定改为") &&
            (Regex.IsMatch(input, @"如果|假如|假设|假定|若是|要是|是否可|会怎样|会如何|能否承受|能承受|相比|差多少|为什么") ||
                SectionContextQuestion(input) && (!section || dimensions.Count == 1)) &&
            await TryHandleWave4D1SectionConversationAsync(input, task, hypothetical: true)) return true;
        var start = section && (dimension || Regex.IsMatch(input, @"设计检查车|断面选型|设计一?辆|帮我设计|布置检查车"));
        var continuation = HasCurrentSectionConversation &&
            (Regex.IsMatch(input, @"(?:底宽|梁高|腹板|翼缘|轨道|轨距|布轨|净高|风嘴|额定|载重|载荷|净距|检修距离|Wb|Wt|W_web|Hg|H_nose|t_root|t_tip|(?<![A-Za-z_])[Gh])") && dimension ||
             Regex.IsMatch(input, @"(?:换成|改为|改成)(?:普通箱梁|扁平流线|分离双箱|五肋)|自由布轨|全断面检修|(?:仅|只|也要|还要|取消).*检修|检修(?:梁底|腹板|翼缘)|(?:载重|风嘴高|额定载荷).{0,4}待定"));
        bool updateLocks = HasCurrentSectionConversation &&
            Regex.IsMatch(input, @"(?:锁定|解除|固定|不变|不能改|仅允许).{0,6}(?:板材|板厚|布置|弦杆|斜臂|中跨)|(?:板材|板厚|布置|弦杆|斜臂|中跨).{0,6}(?:锁定|固定|不变|不能改)|\bN[12]\s*[=:：]\s*\d", RegexOptions.IgnoreCase)
            && !Regex.IsMatch(input, "为什么|[？?]|是否|假如|如果");
        continuation |= updateLocks;
        if (!start && !continuation && await TryHandleWave4D1SectionConversationAsync(input, task)) return true;
        // A new bridge contract owns the turn even when it also asks about
        // optimization, wind or weight. Pure knowledge questions remain in RAG.
        var pureKnowledgeOrLegacy = Regex.IsMatch(input,
            @"(?:别|不要|不用|禁止)(?:再)?(?:打开|展开|切换|修改|调整|更改|解析)|规范|标准条文|公式|为什么|如何|怎么|什么意思|提载|抗风|减重|寻优|优化|比较|对比|优缺点|承载能力|安全性|能否|是否|可以吗|ANSYS|SolidWorks",
            RegexOptions.IgnoreCase);
        if (pureKnowledgeOrLegacy && !(section && dimension) && !continuation)
            return false;
        if (!start && !continuation) return false;
        if (IsCrossSectionBusy)
        {
            AddAssistantMessageForTask(task, "当前断面正在处理，请稍后再补充。", roleDisplay: "系统",
                sourceKind: "LocalEngine", sourceBadgeText: "断面工作台");
            return true;
        }
        var fresh = !HasCurrentSectionConversation || SectionExamples.Any(e => e.Prompt == input) ||
            Regex.IsMatch(input, @"另(?:一座|一条|一个)|新(?:建)?断面|换(?:一座|桥)|有(?:一座|个|一个).{0,24}(?:箱梁|桥)|重新设计|新项目|新任务");
        if (fresh) ResetSectionDialogue();
        CsPromptText = input;
        UpdateTaskProgress(task, "正在提取桥梁尺寸并检查断面条件…");
        await ParseCrossSectionNlAsync(!fresh, task);
        return true;
    }

    private CrossSectionNlParseOutcome PrepareSectionTurn(CrossSectionNlParseOutcome outcome, string input, bool update)
    {
        _sectionDialogueKey = CurrentConversationTaskKey;
        _pendingEstimate = null;
        _sectionConcerns = SectionConcerns(_sectionConcerns + " " + input);
        var kind = ComplexProfile(input);
        if (kind != null && kind != _profileKind ||
            kind == null && Regex.IsMatch(input, @"(?:换成|改为|改成)(?:普通箱梁|扁平流线|常规箱梁)"))
        {
            _drawing = null;
            _profileNote = "";
            _profileKind = kind;
        }
        if (_profileKind is not null && _drawing is null)
            _profileNote = "需补充各实体的完整轮廓和挂轨边。请上传 DXF 或 CSV，不按单箱梁近似。";
        var b = outcome.ParsedInput;
        if (CrossSectionClosedLoopBridgeService.ParseInspectionTargets(input, null).Count != 0)
            _scopeReference = false;
        else if (!update && b.InspectionTargets is not { Count: > 0 })
        {
            _scopeReference = true;
            b = b with { InspectionTargets = ["soffit", "web", "wing_soffit"] };
        }
        return outcome with { ParsedInput = b };
    }

    private async Task ReplyToSectionTurnAsync(ActiveConversationTask task, string input, CrossSectionNlParseOutcome outcome)
    {
        NotifySectionDrawing();
        var fields = CsDimensions;
        var missing = fields.Where(d => d.Missing).ToArray();
        var recognized = fields.Where(d => !d.Missing && !d.Reference).Select(d => $"{d.Name} {d.Value}{d.Unit}");
        var summary = string.Join("，", recognized);
        if (summary.Length == 0) summary = "请补充实测尺寸";
        string reply;
        IReadOnlyList<ChatSuggestedAction>? replyActions = null;
        if (CsNeedsProfile)
        {
            reply = await ReviewDrawingAsync();
            if (!IsTaskActiveOnUi(task) || task.Cancellation.IsCancellationRequested) return;
            ShowDesignStep(CsHasProfilePreview ? 2 : 1);
        }
        else if (missing.Length > 0)
        {
            ShowDesignStep(1);
            CsDefinitionFeedback = $"还需补充 {missing.Length} 项关键参数，红色标记表示尚未确认。";
            OnPropertyChanged(nameof(HasCsDefinitionFeedback));
            var names = string.Join("、", missing.Select(d => d.Name == d.Symbol ? d.Name : $"{d.Name} {d.Symbol}"));
            var sample = string.Join("，", missing.Select(d => d.Example));
            if (_scopeReference) sample += "，全断面检修";
            var intentNote = _sectionConcerns.Length == 0 ? "" : "\n\n" + _sectionConcerns;
            if (CanEstimateSection && (!CsIsFixedRail || ReadDimension(CsRailGaugeText) is not null))
            {
                var estimateAction = new ChatSuggestedAction("按常规箱梁暂估并预览方案", "按常规箱梁暂估并预览方案", "SectionEstimate");
                replyActions = [estimateAction];
                _pendingEstimate = (estimateAction, SectionSnapshot());
            }
            reply = $"**✅ 已识别参数**\n{CsBridgeKind}，{summary}。{intentNote}\n\n" +
                $"**❓ 还需补充的关键参数**\n{names}。可对照右侧红色高亮示意图查看位置。\n\n" +
                $"**💬 一句话补充示范**\n“{sample}。”\n\n" +
                "也可以上传 DXF 断面图或 CSV 折线测点表。" + (replyActions is not null
                    ? "暂时没有腹板顶宽或翼缘厚度等细部图纸时，回复“按常规估算”或点击下方按钮，就能先看初步方案和 3D 预览。暂估项会单独标出。"
                    : CsIsStreamlinedBox ? "风嘴外形需按实测图纸核对。" :
                        CsIsFixedRail && ReadDimension(CsRailGaugeText) is null ? "请先提供锁定轨距。" : "请先补充桥面总宽，或提供底板宽和梁高。");
        }
        else if (_lastCrossSectionSolve is { Status: CrossSectionSolveStatus.InputIncomplete } incomplete)
        {
            ShowDesignStep(1);
            reply = "请核对断面条件\n" + string.Join("\n", incomplete.MissingFields.Select(m => m.Prompt));
        }
        else
        {
            CsUse3D = true;
            ShowDesignStep(2);
            CsDefinitionFeedback = "断面条件已齐备，正在进入构型与选材。";
            OnPropertyChanged(nameof(HasCsDefinitionFeedback));
            var c = _lastSelectedCandidate;
            if (c?.IsFeasible == true && DesignScopeIssue(false) is null && !CsClarificationText.StartsWith("倾角须在", StringComparison.Ordinal))
            {
                await ReplyWithAdvisorAsync(task, input, initial: true);
                return;
            }
            reply = c?.IsFeasible == true && DesignScopeIssue(false) is string issue &&
                (_csDecisionMemory.LayoutAmbiguous || _csDecisionMemory.LockedN1 is int locked1 && c.N1 != locked1 ||
                    _csDecisionMemory.LockedN2 is int locked2 && c.N2 != locked2 || _csDecisionMemory.PortalMinimum.HasValue)
                ? $"**断面候选待确认**\n{issue} 保留锁定条件，暂不推荐或采用候选。"
                : c?.IsFeasible == true
                ? $"**✅ 断面初筛推荐 · 中跨{c.N1}节·斜臂{c.N2}节**\n{CsBridgeKind} · 桥面总宽 {CsDeckTotalWidthText} mm · 额定载重 {CsRatedLoadKnText} kN。\n\n" +
                  $"在 {_lastCrossSectionSolve?.EvaluatedTotal} 组布置中，{_lastCrossSectionSolve?.FeasibleCount} 组满足母型几何条件。32° 母型轨距 {c.RailGaugeMm:0.#} mm，最小防撞净距 {c.MinClearanceMm:0.0} mm，最远检修距离 {c.WorstReachMm:0} mm。\n\n" +
                  "可以在右侧比较候选构型、调整材料和规格。当前仅完成几何初筛，尚未验证强度、刚度与登临条件。"
                : $"当前断面未找到通过预筛的组合。\n{CsVerdictDetail}\n请核实净距和检修范围。固定轨道条件仍保留。";
            if (MissingSectionDimensions() is not null || _scopeReference) reply += "\n\n" + CsReviewHint;
            if (CanEstimateSection && (MissingSectionDimensions() is not null || _scopeReference))
            {
                var action = new ChatSuggestedAction("按常规箱梁暂估并预览方案", "按常规箱梁暂估并预览方案", "SectionEstimate");
                _pendingEstimate = (action, SectionSnapshot());
                replyActions = [action];
                reply += "\n暂时缺少细部图纸时，可回复“按常规估算”或点击按钮，先用参考值比较初步方案。";
            }
            if (!CsFrozenLayout.IsMotherTemplate) reply += $"\n\n{CsArmAngleDeg:0.###}° · {CsBraceShortName} · {CsPreviewMetrics} · {CsFaultLayerBadge}。{CsEvidenceScope}";
        }
        if (CsClarificationText.StartsWith("倾角须在", StringComparison.Ordinal)) reply += "\n\n" + CsClarificationText;
        reply = KnowledgeDisclosureGuard.SanitizeUserFacingText(reply);
        AddAssistantMessageForTask(task, reply, roleDisplay: "智能设计助手", sourceUserInput: input,
            suggestedActions: replyActions,
            sourceBadgeText: outcome.UsedLiveLlm ? "大模型提取 · 本地初筛" : "本地解析 · 断面初筛",
            sourceKind: outcome.UsedLiveLlm ? "Llm" : "LocalEngine");
        RecordConversationTurnForTask(task, input, reply);
        PersistActiveConversationSnapshot();
    }

    public IReadOnlyList<System.Windows.Point[]> ImportedContours
    {
        get
        {
            var outline = _drawing?["outline"];
            static double V(JsonNode? n) => n!.GetValue<double>();
            if (outline?["contours"] is JsonArray loops)
                return loops.Select(t => t!["vertices_mm"]!.AsArray().Select(n =>
                    new System.Windows.Point(V(n![0]), V(n[1]))).ToArray()).ToArray();
            if (outline?["left"] is JsonArray left && outline["right"] is JsonArray right)
            {
                var a = left.Select(n => new System.Windows.Point(-V(n![0]), V(n[1]))).Reverse();
                var b = right.Select(n => new System.Windows.Point(V(n![0]), V(n[1])));
                return [a.Concat(b).Append(new(V(right.Last()![0]), V(outline["deck_edges_mm"]![1])))
                    .Append(new(-V(left.Last()![0]), V(outline["deck_edges_mm"]![0]))).ToArray()];
            }
            return [];
        }
    }

    public async Task ImportSectionDrawingAsync(string contents, string format)
    {
        if (IsCrossSectionBusy || IsAssistantBusy) return;
        await EnsureActiveProjectForIncomingMessageAsync();
        var task = BeginConversationTask("正在本地校验轮廓和挂轨坐标…");
        IsCrossSectionBusy = true;
        try
        {
            var data = await CrossSectionEnvelopeService.ImportProfileAsync(contents, format);
            if (!IsTaskActiveOnUi(task) || task.Cancellation.IsCancellationRequested) return;
            var kind = data["outline"]?["kind"]?.GetValue<string>();
            // A drawing owns its geometry. Retain only working conditions
            // explicitly supplied in this conversation, never the previous Hg.
            var keepConditions = HasCurrentSectionConversation;
            var working = keepConditions ? BuildBridgeInputFromFields() : new BridgeCrossSectionInput("Drawing");
            if (!keepConditions)
            {
                _csDecisionMemory = new DesignRequirementMemory();
                _csHardLocks = [];
                _scopeReference = true;
            }
            ApplyBridgeInputToFields(working with
            {
                BottomWidthMm = null, WebTopWidthMm = null, GirderHeightMm = null, DeckTotalWidthMm = null,
                IsStreamlinedBox = false, NoseTipHeightMm = null
            });
            CsWingRootText = CsWingTipText = "";
            var sources = keepConditions
                ? _csFieldStates.Where(kv => kv.Key is "rail_gauge_mm" or "rail_mode" or "walkway_to_soffit_mm"
                    or "rated_load_kn" or "inspection_targets").ToDictionary(x => x.Key, x => x.Value)
                : new Dictionary<string, CrossSectionFieldState>();
            sources["deck_total_width_mm"] = CrossSectionFieldState.UserSpecified;
            if (data["girder_height_mm"] is not null) sources["girder_height_mm"] = CrossSectionFieldState.UserSpecified;
            _csFieldStates = sources;
            NotifyCrossSectionProvenanceChanged();
            _sectionDialogueKey = CurrentConversationTaskKey;
            _drawing = data;
            _profileKind = kind switch
            {
                "double_box" => "分离双箱梁", "t_girder" => "五肋 T 梁",
                "streamlined" => "扁平流线风嘴箱梁", _ => "实测折线断面"
            };
            CsIsStreamlinedBox = false;
            CsGirderHeightText = data["girder_height_mm"]?.ToString() ?? "";
            CsDeckTotalWidthText = data["deck_total_width_mm"]?.ToString() ??
                (ImportedContours.SelectMany(a => a).Max(q => q.X) - ImportedContours.SelectMany(a => a).Min(q => q.X))
                    .ToString("0.###", CultureInfo.InvariantCulture);
            _profileNote = data["message"]?.ToString() ?? "轮廓已导入，请核对挂轨坐标。";
            ClearProfileCandidates();
            ShowDesignStep(1);
            NotifySectionDrawing();
            var input = $"导入 {format.TrimStart('.').ToUpperInvariant()} 桥梁断面图";
            AddUserMessage(input);
            var reply = await ReviewDrawingAsync();
            if (!IsTaskActiveOnUi(task) || task.Cancellation.IsCancellationRequested) return;
            if (CsHasProfilePreview) ShowDesignStep(2);
            AddAssistantMessageForTask(task, reply, roleDisplay: "智能设计助手", sourceKind: "LocalEngine",
                sourceUserInput: input, sourceBadgeText: "本地断面校验");
            RecordConversationTurnForTask(task, input, reply);
            if (IsTaskActiveOnUi(task)) PersistActiveConversationSnapshot();
        }
        catch (Exception ex) when (ex is InvalidDataException or IOException or System.Text.Json.JsonException or InvalidOperationException)
        {
            AddAssistantMessageForTask(task, $"未能完成断面校验。{ex.Message}", roleDisplay: "系统",
                sourceKind: "LocalEngine", sourceBadgeText: "本地断面校验");
        }
        finally
        {
            IsCrossSectionBusy = false;
            EndConversationTask(task);
        }
    }

    private async Task<string> ReviewDrawingAsync()
    {
        if (_drawing is null) return $"已识别{CsBridgeKind}。{CsProfileNote}";
        var missing = CsDimensions.Where(d => d.Missing).Select(d => $"{d.Name} {d.Symbol}").ToList();
        if (_scopeReference && CsDimensions.All(d => d.Key != "inspection_targets" || !d.Missing)) missing.Add("检修范围");
        if (missing.Count > 0) return $"{CsBridgeKind} · {CsProfileNote}\n\n还需补充{string.Join("、", missing)}。请在主对话中说明，或核对图纸坐标。";
        if (_drawing["pending"]?.GetValue<int>() > 0) return CsProfileNote + "请补全未标注的检修段并重新导入。";
        var b = BuildBridgeInputFromFields();
        var bridge = new JsonObject
        {
            ["name"] = "DesktopDrawing", ["rail_mode"] = b.RailMode, ["rail_gauge_mm"] = b.RailGaugeMm,
            ["walkway_to_soffit_mm"] = b.WalkwayToSoffitMm, ["rated_load_kn"] = b.RatedLoadKn,
            ["inspection_targets"] = System.Text.Json.JsonSerializer.SerializeToNode(b.InspectionTargets),
            ["min_clearance_mm"] = b.MinClearanceMm, ["max_reach_mm"] = b.MaxReachMm,
            ["girder_height_mm"] = b.GirderHeightMm, ["deck_total_width_mm"] = b.DeckTotalWidthMm
        };
        try
        {
            var key = CurrentConversationTaskKey;
            var source = _drawing;
            var result = await CrossSectionEnvelopeService.SolveProfileAsync(new JsonObject
            {
                ["bridge"] = bridge, ["outline"] = _drawing["outline"]!.DeepClone(),
                ["options"] = new JsonObject
                {
                    ["chord_mm"] = new JsonArray(CsChordB, CsChordH, CsChordT),
                    ["web_mm"] = CsWebT, ["col70_mm"] = CsCol70T
                }
            });
            if (key != CurrentConversationTaskKey || !ReferenceEquals(source, _drawing)) return "图纸或项目已切换。";
            if (result.Design is { } d && result.Status == "GEOMETRY_CANDIDATE")
            {
                SetProfileSolution(result.Details);
                CsFaultLayerBadge = "独立轮廓 · 仅几何初筛";
                CsCanvasCaption = $"图纸轮廓 · 每侧臂长调整 {result.Details["selected"]!["arm_mm"]} mm";
                CsVerdictDetail = result.Details["message"]?.ToString() ?? "请核实挂轨与净距。";
                return $"**独立轮廓初筛获得候选 ({d["n1"]},{d["n2"]})**\n{CsProfileSelection}。请核对左右挂轨和障碍物。该图纸不自动转为单箱母型。";
            }
            return $"轮廓校验结果为 {result.Status}，请复核挂轨边和检修区。未启动仿真或原生建模。";
        }
        catch (InvalidDataException ex) { return $"轮廓仍需复核。{ex.Message}"; }
    }

    private void ClearProfileCandidates()
    {
        SetProfileSolution(null);
        CrossSectionCandidates.Clear();
        CsFaultLayerBadge = "独立轮廓 · 待核实";
        CsFaultLayerBgHex = "#FFF1F5F9";
        CsFaultLayerFgHex = "#FF334155";
        _lastSelectedCandidate = null;
        _lastCrossSectionSolve = null;
        RefreshCrossSectionCanvas([], null);
        InvalidateCrossSectionVerification("多实体或折线断面");
        CsVerdictTitle = "图纸断面 · 独立审查";
        CsVerdictDetail = CsClarificationText = CsProfileNote;
        OnPropertyChanged(nameof(CsSectionSpecLine));
        UpdateUnifiedEngineeringStatus();
    }
}
