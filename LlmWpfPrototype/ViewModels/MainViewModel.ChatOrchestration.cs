using System.Globalization;
using System.IO;
using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Knowledge;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private AssistantRuntimeContextSnapshot BuildRuntimeContextSnapshot(
        string? currentUserInput = null,
        bool isConversationalGuideTurn = false,
        ChatContextTier? tier = null)
    {
        _pendingTurnSuggestedActions = [];
        tier ??= currentUserInput is null ? ChatContextTier.Engineering : ChatTurnRouter.ClassifyContext(currentUserInput);
        if (tier != ChatContextTier.Engineering)
        {
            if (tier == ChatContextTier.GeneralChat && currentUserInput is not null &&
                (IsGreetingIntent(currentUserInput) || IsCapabilityQuestionIntent(currentUserInput)))
            {
                var launcher = IsConfiguredAnsysLauncherAvailable() ? "已配置且本机可用" : "本机未检测到可用启动器";
                return AssistantRuntimeContextSnapshot.ForConversation($"本地 ANSYS APDL 启动器：{launcher}");
            }

            var summary = tier == ChatContextTier.MetaQuestion && !ChatTurnRouter.IsModelIdentityQuestion(currentUserInput ?? "")
                ? $"当前桌面公开检索入口{(CanUseDesktopWebSearch() ? "已启用" : "未启用")}。云端 ChatGPT 和实时检索需要网络。本地资料检索和已安装的本机工具可按各自配置离线使用。"
                : string.Empty;
            return AssistantRuntimeContextSnapshot.ForConversation(summary);
        }

        var swDiag = _solidWorksService.GetSessionDiagnostics();
        var isModelOpened = swDiag.IsWorkingModelReady;
        var activeDocumentName = !string.IsNullOrWhiteSpace(swDiag.ActiveDocumentName)
            ? swDiag.ActiveDocumentName
            : (string.IsNullOrWhiteSpace(swDiag.OpenWorkingAssemblyPath)
                ? string.Empty
                : Path.GetFileName(swDiag.OpenWorkingAssemblyPath));
        var solidWorksStatusDetail = swDiag.State switch
        {
            SolidWorksSessionState.ConnectedWorkingAssembly =>
                $"已打开并连接当前项目工作总装配（文档：{activeDocumentName}）",
            SolidWorksSessionState.ConnectedDifferentDocument when swDiag.HasOpenWorkingAssemblyInSession =>
                $"已连接 SolidWorks（当前激活：{swDiag.ActiveDocumentName}，本项目工作总装配已在后台打开，改模时会自动切回）",
            SolidWorksSessionState.ConnectedDifferentDocument =>
                $"已连接 SolidWorks，但当前打开的是“{swDiag.ActiveDocumentName}”，不属于当前项目工作副本目录（需发送“打开当前模型”切换至本项目工作副本）",
            SolidWorksSessionState.ProcessRunningComUnavailable =>
                $"检测到本机有 {swDiag.RunningProcessCount} 个 SolidWorks 进程正在运行，但无法附着其 COM 会话（HRESULT=0x{(swDiag.LastAttachHResult != 0 ? swDiag.LastAttachHResult : unchecked((int)0x800401E3)):X8}，常见于跨重启旧会话未注册 ROT 或管理员权限不一致；需关闭旧 SolidWorks 窗口后发送“打开当前模型”）",
            SolidWorksSessionState.ConnectedNoActiveDocument =>
                "SolidWorks 已运行并连接，但尚未打开任何模型文档",
            _ => "尚未打开（未检测到运行中的 SolidWorks 进程）"
        };

        var editableMembers = BuildEditableParameterLines();
        var isApdlLauncherConfigured = !string.IsNullOrWhiteSpace(_simulationOptions.LauncherPath);
        var isApdlLauncherAvailable = IsConfiguredAnsysLauncherAvailable();
        var isApdlSolverConfigured = !string.IsNullOrWhiteSpace(_simulationOptions.SolverPath);
        var isApdlSolverAvailable = IsConfiguredAnsysSolverAvailable();
        var isLightweightStudyConfigured = IsConfiguredLightweightStudyAvailable();
        var kbSearchService = LocalKnowledgeSearchService.CreateForApplication();
        var kbCatalogSummary = kbSearchService.BuildKnowledgeBaseCatalogSummary();
        var isLocalKnowledgeAvailable = !kbCatalogSummary.StartsWith("未检测到", StringComparison.Ordinal);

        var pendingCadSummary = !HasAnyPendingCadPlan
            ? null
            : BuildPendingBusinessPlanSummary();
        var pendingSlotSummary = _pendingModificationContext?.IsActive == true
            ? BuildPendingSlotSummary(_pendingModificationContext)
            : null;

        var activeProj = _projectStore?.ActiveProject;
        if (!string.IsNullOrWhiteSpace(currentUserInput))
        {
            var probedPlan = IntelligentDesignPlannerService.GeneratePlan(currentUserInput, activeProj);
            if (probedPlan.Demand.IsDemandDrivenDesignIntent && probedPlan.RecommendedOptions.Count > 0)
            {
                _lastRecommendedFiveDomainOption = probedPlan.RecommendedOptions[0];
                _lastPresentedFiveDomainOptions = probedPlan.RecommendedOptions;
                _pendingTurnSuggestedActions = probedPlan.BuildSuggestedActions(isModelOpened);
                if (activeProj is not null)
                {
                    activeProj.LastRecommendedScenarioTag = probedPlan.RecommendedOptions[0].ScenarioTag;
                }
            }
        }

        var projectContextBlock = BuildProjectLongTermMemoryPromptBlock();
        string? liveDimensionsBlock;
        string? engineeringKnowledgeBlock;
        if (isConversationalGuideTurn)
        {
            // Keep CapabilityQuestion / NextStepQuery turns lean & focused:
            // avoid flooding ~7k chars of Pareto tables or unsolicited chord dimensions into simple onboarding prompts.
            var state = activeProj?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            liveDimensionsBlock = $"【当前默认整车状态概览】主桁架材质 {state.TrussMaterialCode}，走道板 {state.EffectivePlateMaterialCode}，额定活载 {state.RatedLiveLoadKg:0} kg（详细截面尺寸见顶部设计简报或规格工作台）。";
            engineeringKnowledgeBlock = null;
        }
        else
        {
            liveDimensionsBlock = BuildLiveStructureDimensionsPromptBlock();
            engineeringKnowledgeBlock = BridgeCarDesignKnowledgeService.BuildContextualEngineeringGuidance(
                currentUserInput,
                activeProj);
        }
        if (activeProj?.FiveDomainSimulations is { Count: > 0 } sims)
        {
            var latestSim = sims[^1];
            var simSummary = $"【最近一次本机 ANSYS 18.0 五域四工况实算复核记录（{latestSim.ExecutedAt:HH:mm}，{latestSim.SchemeLabel}）】\n" +
                             $"- 5域参数：{latestSim.Parameters.CompactSummary}；额定活载 {latestSim.Parameters.RatedLiveLoadKg:0} kg；总重 {latestSim.MassTotalKg:0.0} kg（{latestSim.DeltaMassKg:+0.0;-0.0} kg）。\n" +
                             $"- 实算结果：LC1={latestSim.Lc1StressMpa:0.0} MPa / {latestSim.Lc1DeflectionMm:0.00} mm；LC2={latestSim.Lc2StressMpa:0.0} MPa / {latestSim.Lc2DeflectionMm:0.00} mm / 侧摆 {latestSim.Lc2WindSwayMm:0.00} mm；LC4={latestSim.Lc4StressMpa:0.0} MPa；LC5纯活载={latestSim.Lc5LiveDeflectionMm:0.00} mm；合规判定：{latestSim.ComplianceVerdict}。";
            engineeringKnowledgeBlock = string.IsNullOrWhiteSpace(engineeringKnowledgeBlock)
                ? simSummary
                : $"{engineeringKnowledgeBlock}\n\n{simSummary}";
        }

        return new AssistantRuntimeContextSnapshot(
            IsSolidWorksModelOpened: isModelOpened,
            ActiveDocumentName: activeDocumentName,
            IsWorkspaceInitialized: _workspaceManager.IsWorkspaceInitialized,
            EditableMemberSummaries: editableMembers,
            IsApdlLauncherConfigured: isApdlLauncherConfigured,
            IsApdlLauncherAvailable: isApdlLauncherAvailable,
            IsApdlSolverConfigured: isApdlSolverConfigured,
            IsApdlSolverAvailable: isApdlSolverAvailable,
            IsLightweightStudyConfigured: isLightweightStudyConfigured,
            IsLocalKnowledgeBaseAvailable: isLocalKnowledgeAvailable,
            PendingCadEditSummary: pendingCadSummary,
            PendingResetConfirmation: _pendingResetWorkspaceConfirmation,
            PendingSlotSummary: pendingSlotSummary,
            LastModifiedParameterSummary: string.IsNullOrWhiteSpace(_lastModifiedParameterSummary) ? null : _lastModifiedParameterSummary,
            ApdlLauncherStartCount: _memoryStore.ApdlLauncherStartCount,
            LastApdlLauncherStartedAt: _memoryStore.LastApdlLauncherStartedAt,
            RecentActions: _memoryStore.GetRecentActions(),
            ProjectContextBlock: projectContextBlock,
            LiveStructureDimensionsBlock: liveDimensionsBlock,
            EngineeringKnowledgeGuidanceBlock: engineeringKnowledgeBlock,
            LocalKnowledgeBaseCatalogSummary: isLocalKnowledgeAvailable ? kbCatalogSummary : null,
            SolidWorksStatusDetail: solidWorksStatusDetail,
            IsFiveDomainApdlVerificationReady: isApdlSolverAvailable && File.Exists(FiveDomainApdlVerificationService.ResolveReviewedTemplatePath()),
            DynamicCapabilityManifestBlock: Services.Chat.SystemCapabilityIntrospectionService.BuildLiveCapabilityPromptBlock(
                ActiveEngineeringDatabase,
                isLocalKnowledgeAvailable ? kbCatalogSummary : null));
    }

    private const string WebChatBadge = "🌐 ChatGPT + 实时联网";

    private bool IsEngineeringFollowUp(string input)
    {
        // Preserve elliptical follow-ups without carrying CAD state into e.g. “为什么天空是蓝色的？”.
        if (!Regex.IsMatch(input.Trim(), @"^(?:刚才|上面|前面|之前|按你说的|照你说的|继续分析|再详细|" +
            @"(?:那|这|它|哪个|前者|后者|第一|第二|第三)(?:么|个|种|样|一|两|三|个方案)?(?:呢|行不行|怎么样|更好|更合适|比较好|可以吗|能否|如何|为什么|怎么|改|是不是)|" +
            @"(?:为什么|继续|怎么改|还有呢|具体呢|哪个|哪一个|再说说|展开说说|给个建议|给个例子)[。？?！!\s]*$)"))
            return false;
        var last = _memoryStore.GetMainChatHistory().LastOrDefault(m => m.Role == "user");
        return last is not null && ChatTurnRouter.ClassifyContext(last.Content) == ChatContextTier.Engineering;
    }

    // No executable actions, CAD bindings or engineering provenance may be inferred from web text.
    private async Task SendConversationalReplyAsync(string input, ChatContextTier tier,
        ActiveConversationTask task, StringBuilder stream, WebKnowledgeFallbackService? search = null)
    {
        var token = task.Cancellation.Token;
        var web = tier == ChatContextTier.WebSearch;
        var identity = tier == ChatContextTier.MetaQuestion && ChatTurnRouter.IsModelIdentityQuestion(input);
        var summary = BuildRuntimeContextSnapshot(input, tier: tier).ToPromptBlock();
        var prompt = input;
        IReadOnlyList<WebKnowledgeHit> sources = [];
        var live = (!web || search is not null) && _llmService.IsLiveLlmAvailable;
        var (badge, kind) = live ? ("ChatGPT", "Llm") : ("⚙️ 离线模拟回复", "LocalEngine");
        void LocalNotice(string text)
        {
            AddAssistantMessageForTask(task, text, roleDisplay: "系统", sourceBadgeText: "本机提示", sourceKind: "LocalEngine");
            if (IsTaskActiveOnUi(task)) PersistActiveConversationSnapshot();
        }

        if (web)
        {
            if (search is null || !live || WebKnowledgeFallbackService.IsDisabled)
            {
                LocalNotice("本轮未联网。实时检索需要在桌面端启用联网并连接 ChatGPT，当前无法核实最新资讯。");
                return;
            }
            foreach (var value in new[] { ActiveProject?.Id, ActiveProject?.Name })
                if (!string.IsNullOrWhiteSpace(value))
                    prompt = prompt.Replace(value, " ", StringComparison.OrdinalIgnoreCase);
            UpdateTaskProgress(task, "🌐 正在实时联网检索公开资讯...");
            var found = await search.SearchGeneralAsync(prompt, token);
            token.ThrowIfCancellationRequested();
            if (task.SuppressCancelNotice) return;
            if (!found.Success || WebKnowledgeFallbackService.IsDisabled)
            {
                LocalNotice(found.ErrorMessage ?? "本轮没有可核对的实时检索结果。");
                return;
            }
            sources = found.Hits;
            prompt = found.Query == WebKnowledgeFallbackService.NewsDigest ? "请概括今日新闻。" : found.Query;
            badge = WebChatBadge;
            UpdateTaskProgress(task, $"🌐 已获取 {sources.Count} 条实时结果，ChatGPT 正在流式整合回答...");
        }
        else UpdateTaskProgress(task, "ChatGPT 正在准备回复...");

        IReadOnlyList<ConversationMessage> history = tier == ChatContextTier.GeneralChat
            ? _memoryStore.GetMainChatHistory().Reverse()
                .TakeWhile(m => ChatTurnRouter.ClassifyContext(m.Content) == ChatContextTier.GeneralChat)
                .Take(8).Reverse().SkipWhile(m => m.Role != "user").ToArray()
            : [];
        var options = new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: tier.ToString(),
            // Validate a model identity answer before displaying any part of it.
            RuntimeContextSummary: summary, OnStreamingDelta: identity ? null : CreateStreamingCallback(task, stream, web))
            { WebSources = sources };
        string answer;
        try
        {
            var json = await _llmService.ParseDesignRequirementAsync(prompt, history, options, token);
            token.ThrowIfCancellationRequested();
            if (task.SuppressCancelNotice) return;
            var parsed = DeserializeParseResult(json);
            answer = KnowledgeDisclosureGuard.SanitizeUserFacingText(
                LlmService.SanitizeExternalWebCitations(ResolveAssistantReply(parsed, json))).Trim();
            if (answer.Length == 0 || (parsed?.Actions?.Count ?? 0) > 0 || (parsed?.Commands?.Count ?? 0) > 0)
                throw new LlmResponseParseException("未收到可显示的对话正文。", "");
            if (live) SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");
        }
        catch (Exception ex) when (ex is not OperationCanceledException && ex is not OutOfMemoryException)
        {
            token.ThrowIfCancellationRequested();
            SetLlmRuntimeStatus("异常", "ChatGPT 回答未完成，点击可重新检测");
            if (identity && !string.IsNullOrWhiteSpace(_options.Model))
            {
                // The configured version is still knowable when the cloud is unavailable.
                answer = string.Empty;
            }
            else if (web)
            {
                // Keep retrieved article links available if synthesis failed.
                answer = "已检索到下列公开资料。ChatGPT 暂未完成整合，可点击标题查看原文。";
                (badge, kind) = ("🌐 公开资料检索", "LocalEngine");
            }
            else
            {
                LocalNotice("ChatGPT 暂时无法回答，请稍后重试。");
                return;
            }
        }
        finally { ClearStreamingPreview(task); }

        // Display the configured ID transparently when the provider omits it or suggests inspecting headers.
        if (identity && !string.IsNullOrWhiteSpace(_options.Model) &&
            (!live || !answer.Contains(_options.Model, StringComparison.Ordinal) ||
             !answer.Contains("ChatGPT", StringComparison.OrdinalIgnoreCase) ||
             Regex.IsMatch(answer, @"请求头|原始请求|JSON|检查车设计方案|弦杆|HRESULT|SolidWorks", RegexOptions.IgnoreCase)))
        {
            answer = $"本应用配置的助手是 ChatGPT，模型版本为 {_options.Model}。";
            (badge, kind) = ("本机模型配置", "LocalEngine");
        }

        var knowledge = web ? new LocalKnowledgeChatResult(answer, "", [], [], [])
        {
            KnowledgeSourceKind = KnowledgeOrigin.Web, WebSources = sources, ModelInvoked = kind == "Llm"
        } : null;
        AddAssistantMessageForTask(task, answer, roleDisplay: "智能设计助手", sourceUserInput: input,
            sourceBadgeText: badge, sourceKind: kind, knowledge: knowledge);
        // Persist links for this conversation, but never replay web content as trusted design history.
        if (!web) RecordConversationTurnForTask(task, input, answer);
        else if (IsTaskActiveOnUi(task)) PersistActiveConversationSnapshot();
        if (IsTaskActiveOnUi(task)) StatusMessage = "回答完成。";
    }

    private string BuildWelcomeMessage()
    {
        var profile = DesignBoundaryProfileLoader.Load();
        var v = profile.Vehicle;

        if (_projectStore is not null && ActiveProject is { } active)
        {
            var matCode = VehicleMaterialCatalogService.GetMaterial(active.FiveDomainState?.TrussMaterialCode, v.MaterialGrade).Code;
            if (active.CurrentVersionNumber > 0)
            {
                return $"已进入【{active.Name}（{active.VersionTag}）】· 车型：{v.VehicleName}（JT/T 1430 分类 {v.StandardModelCode}，主桁架 {matCode}），当前上弦杆 `{active.UpperChord.SpecText} mm`、下弦杆 `{active.LowerChord.SpecText} mm`。";
            }

            return $"已进入【{active.Name}（{active.VersionTag}）】· 车型：{v.VehicleName}（JT/T 1430 分类 {v.StandardModelCode}，主桁架 {matCode}，上/下弦杆 `{active.UpperChord.SpecText} mm`），已挂载多标准工程规范知识库。";
        }

        return $"车型：{v.VehicleName}（JT/T 1430 分类 {v.StandardModelCode}，{v.MaterialGrade}，母型 `{v.BaselineWidthMm:0.#}×{v.BaselineHeightMm:0.#}×{v.BaselineThicknessMm:0.#} mm`），已挂载多标准工程规范知识库。";
    }

    private string BuildDynamicGreetingReply() =>
        "您好，欢迎使用**桥梁检查车智能设计平台**！可以从多目标整车方案设计聊起，也可以具体到上部固定/活动门架。"
        + "需要工程规范与附图查证、SolidWorks 参数化改模、ANSYS APDL 仿真协同或工程识图与研究资料归档时，直接告诉我就好。";

    private static IReadOnlyList<ChatSuggestedAction> BuildStarterSuggestedActions(bool isModelOpened)
    {
        return
        [
            new ChatSuggestedAction(
                Label: "🤖 大模型 ReAct 自主多轮寻优（最多3轮）",
                Prompt: "请针对中腐蚀环境下兼顾减重与7.348m悬臂抗风刚度，让大模型自主多轮实算寻优（最多3轮）",
                Kind: "Sim"),
            new ChatSuggestedAction(
                Label: "🔬 四维全套实算（强度+刚度+12阶模态+疲劳）",
                Prompt: "用本地 ANSYS 对当前模型做强度刚度、前12阶预应力模态与 E4 疲劳全套实算",
                Kind: "Sim"),
            new ChatSuggestedAction(
                Label: "🧪 分部位材料库与一键预设",
                Prompt: "查看分部位材料库与一键预设",
                Kind: "Explore"),
            new ChatSuggestedAction(
                Label: "⚖️ 整车轻量化且刚度不降",
                Prompt: "我想给这台检查车做轻量化减重，但中腐蚀环境下不能影响安全，悬臂刚度也尽量别变差，该怎么改最划算？",
                Kind: "Explore"),
            new ChatSuggestedAction(
                Label: "🏋️ 提载 1.6→2.4 吨 + 沿海抗风",
                Prompt: "现在想把额定载重从 1.6 吨提到 2.4 吨，同时沿海风大不想让它太晃，结构怎么配合调整比较合理？",
                Kind: "Explore"),
            new ChatSuggestedAction(
                Label: "🛡️ 门架/护栏/走道板边界试探",
                Prompt: "我打算把走道花纹板减薄到 3mm，顺便把腹杆扩大到 60x60，再把上部门架 H150 改一下，这样行不行？或者走道板换铝花纹板怎么样？",
                Kind: "Explore"),
            new ChatSuggestedAction(
                Label: "📐 规范查证：JT/T 1430 vs GB/T 3811",
                Prompt: "对比 JT/T 1430-2022 与 GB/T 3811-2008 对桥梁检查车悬臂静挠度、桁架弦杆长细比及 Q355B 许用应力的规定",
                Kind: "Sim"),
            isModelOpened
                ? new ChatSuggestedAction(
                    Label: "📋 查看整车可编辑构件",
                    Prompt: "查询可编辑参数",
                    Kind: "Cad")
                : new ChatSuggestedAction(
                    Label: "🔧 打开当前 SolidWorks 模型",
                    Prompt: "打开当前模型",
                    Kind: "Cad")
        ];
    }

    private static string BuildPendingSlotSummary(PendingModificationContext context)
    {
        if (string.Equals(context.MissingSlot, "size", StringComparison.OrdinalIgnoreCase))
        {
            return $"已指定构件“{context.TargetMemberDisplayName}”，等待补充目标截面尺寸或壁厚";
        }

        if (string.Equals(context.MissingSlot, "member", StringComparison.OrdinalIgnoreCase))
        {
            var valueText = context.SectionWidth.HasValue && context.SectionHeight.HasValue
                ? FormatSectionSpec(context.SectionWidth.Value, context.SectionHeight.Value, context.WallThickness)
                : context.WallThickness.HasValue
                    ? $"壁厚 {context.WallThickness.Value.ToString(CultureInfo.InvariantCulture)} mm"
                    : "目标尺寸";
            return $"已指定数值“{valueText}”，等待确认应用于上弦杆、下弦杆还是下桁架";
        }

        return "有一项未补全的参数修改意图";
    }

    private static bool IsNegativeActionIntent(string text)
    {
        if (IsNegativeOrCancelModificationText(text))
        {
            return true;
        }

        var normalized = NormalizeIntentText(text);
        return normalized.Contains("不要打开", StringComparison.Ordinal) ||
               normalized.Contains("别打开", StringComparison.Ordinal) ||
               normalized.Contains("不打开", StringComparison.Ordinal) ||
               normalized.Contains("不用打开", StringComparison.Ordinal) ||
               normalized.Contains("不需要打开", StringComparison.Ordinal) ||
               normalized.Contains("不要启动", StringComparison.Ordinal) ||
               normalized.Contains("别启动", StringComparison.Ordinal) ||
               normalized.Contains("不启动", StringComparison.Ordinal) ||
               normalized.Contains("不用启动", StringComparison.Ordinal) ||
               normalized.Contains("不需要启动", StringComparison.Ordinal) ||
               normalized.Contains("不要运行", StringComparison.Ordinal) ||
               normalized.Contains("别运行", StringComparison.Ordinal) ||
               normalized.Contains("不要重置", StringComparison.Ordinal) ||
               normalized.Contains("别重置", StringComparison.Ordinal) ||
               normalized.Contains("先别", StringComparison.Ordinal) ||
               normalized.Contains("暂不", StringComparison.Ordinal);
    }

    private ReplyOnlyIntentContext? BuildReplyOnlyIntentIfNeeded(
        string input,
        string normalizedInput,
        bool isNegativeOrCancel,
        bool isQuestionOnlyInput,
        bool apdlLaunchCandidate,
        bool hasExplicitModificationCommand,
        UserIntentKind classifiedIntent)
    {
        if (isNegativeOrCancel)
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "CancelOrNegation",
                "明白，本轮不会执行模型修改、打开或软件启动操作。");
        }

        if (IsModificationStatusQueryText(input))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "ModificationStatusQuery",
                BuildModificationStatusReply());
        }

        if (IsModelStatusQuestion(input))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "ModelStatusQuestion",
                BuildModelStatusReply());
        }

        if (IsResetCapabilityQuestion(input))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "ResetCapabilityQuestion",
                BuildResetCapabilityReply());
        }

        if (TryBuildParameterSupplementConsultationReply(input, normalizedInput, out var consultationReply))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "ParameterSupplementConsultation",
                consultationReply);
        }

        if (!apdlLaunchCandidate &&
            classifiedIntent is UserIntentKind.Greeting or UserIntentKind.CapabilityQuestion or UserIntentKind.NextStepQuery)
        {
            var fallback = classifiedIntent == UserIntentKind.Greeting
                ? BuildDynamicGreetingReply()
                : BuildLocalIntentReply(classifiedIntent, input);
            return new ReplyOnlyIntentContext(
                classifiedIntent,
                classifiedIntent.ToString(),
                fallback);
        }

        if (IsOpenModelCapabilityQuestion(input, normalizedInput))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.CapabilityQuestion,
                "OpenModelCapabilityQuestion",
                BuildQuestionOnlySafetyReply(input));
        }

        if (isQuestionOnlyInput && ChatTurnRouter.IsCurrentStructureDimensionQuestion(input, normalizedInput))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "CurrentStructureDimensionQuestion",
                $"当前杆件截面尺寸（外宽×外高×壁厚）：{CurrentUpperChordHud}；{CurrentLowerChordHud}。");
        }

        // Allow polite editable-parameter queries, explicit/polite model-open requests, live parameter queries,
        // and APDL launcher candidates to stay action-capable instead of blanket-blocking every '?' / '吗'.
        if (isQuestionOnlyInput &&
            !apdlLaunchCandidate &&
            !hasExplicitModificationCommand &&
            !IsLiveParameterQuery(input) &&
            !ChatTurnRouter.IsPoliteEditableParameterQuery(input, normalizedInput) &&
            !IsExplicitOpenModelCommand(input, normalizedInput) &&
            !IsPoliteOpenModelExecutionRequest(input, normalizedInput))
        {
            return new ReplyOnlyIntentContext(
                UserIntentKind.Unknown,
                "PureQuestion",
                BuildQuestionOnlySafetyReply(input));
        }

        return null;
    }

    private async Task<bool> TryHandleSimulationActionFromLlmAsync(LlmParseResult parseResult, string userInput)
    {
        var actions = (parseResult.Actions ?? [])
            .Concat(parseResult.Commands ?? [])
            .Where(action => !string.IsNullOrWhiteSpace(action))
            .Select(action => action.Trim())
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();

        if (actions.Any(action => string.Equals(action, "read_lightweight_baseline", StringComparison.OrdinalIgnoreCase)))
        {
            if (IsNegativeActionIntent(userInput))
            {
                const string reply = "明白，本轮不会读取轻量化基线。";
                AddAssistantMessage(reply);
                AppendConversationHistory(userInput, reply);
                return true;
            }

            await HandleSimulationChatAsync(userInput, explicitCommand: SimulationCommand.ReadBaseline);
            return true;
        }

        if (actions.Any(action => string.Equals(action, "run_lightweight_study", StringComparison.OrdinalIgnoreCase)))
        {
            if (IsNegativeActionIntent(userInput) || IsQuestionOnlyInput(userInput))
            {
                const string reply = "当前未执行轻量化仿真。如需运行，请直接发送“运行轻量化仿真”。";
                AddAssistantMessage(reply);
                AppendConversationHistory(userInput, reply);
                return true;
            }

            await HandleSimulationChatAsync(userInput, explicitCommand: SimulationCommand.RunStudy);
            return true;
        }

        return false;
    }

    private static string BuildDispatchActionAuditName(LlmParseResult? parseResult)
    {
        var actions = (parseResult?.Actions ?? [])
            .Where(action => !string.IsNullOrWhiteSpace(action))
            .Select(action => action.Trim())
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
        return actions.Length == 0 ? "dispatch_command" : string.Join("+", actions);
    }

    private string BuildDispatchActionAuditSummary(LlmParseResult? parseResult, CommandDispatchResult dispatchResult)
    {
        var actions = parseResult?.Actions ?? [];
        if (actions.Any(action => string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase)))
        {
            var modSummary = BuildModificationSummary(parseResult, dispatchResult);
            return dispatchResult.Succeeded ? $"修改尺寸：{modSummary}" : $"尝试修改尺寸失败（{modSummary}）";
        }

        if (actions.Any(action => string.Equals(action, "open_working_model", StringComparison.OrdinalIgnoreCase)))
        {
            return dispatchResult.Succeeded ? "打开 SolidWorks 工作模型" : "打开 SolidWorks 工作模型失败";
        }

        if (actions.Any(action => string.Equals(action, "reset_model_workspace", StringComparison.OrdinalIgnoreCase)))
        {
            return dispatchResult.Succeeded ? "重置模型工作区为初始模型" : "重置模型工作区失败";
        }

        if (actions.Any(action => string.Equals(action, "query_editable_parameters", StringComparison.OrdinalIgnoreCase)))
        {
            return "查询当前可编辑杆件参数";
        }

        return dispatchResult.Succeeded ? "执行业务命令完成" : "执行业务命令失败";
    }
}
