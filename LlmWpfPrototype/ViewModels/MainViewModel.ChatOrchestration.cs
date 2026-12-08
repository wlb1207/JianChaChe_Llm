using System.Globalization;
using System.IO;
using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private AssistantRuntimeContextSnapshot BuildRuntimeContextSnapshot(
        string? currentUserInput = null,
        bool isConversationalGuideTurn = false)
    {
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
        _pendingTurnSuggestedActions = [];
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
            // Keep pure Greeting / CapabilityQuestion / NextStepQuery turns lean & focused:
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

    private string BuildDynamicGreetingReply()
    {
        var snapshot = BuildRuntimeContextSnapshot();
        var active = ActiveProject;

        var statusHints = new List<string>();
        if (!string.IsNullOrWhiteSpace(snapshot.PendingCadEditSummary))
        {
            statusHints.Add($"当前有一项待确认改模计划（{snapshot.PendingCadEditSummary}），可直接回复“确认修改”或“取消修改”");
        }
        if (active is { CurrentVersionNumber: > 0 })
        {
            statusHints.Add($"已定位到 **{active.Name} · {active.VersionTag}**");
        }
        if (!snapshot.IsSolidWorksModelOpened)
        {
            statusHints.Add("SolidWorks 工作模型当前未连接，发送“打开当前模型”即可加载");
        }
        if (snapshot.IsFiveDomainApdlVerificationReady)
        {
            statusHints.Add("本机 ANSYS 多工况实算复核已就绪");
        }

        var runtimeNoteLine = statusHints.Count > 0
            ? $"\n\n**当前运行态**：{string.Join("；", statusHints)}。"
            : string.Empty;

        return $"""
您好！欢迎使用**桥梁检查车智能设计平台**，当前已为您载入**不可伸缩单层桥梁检查车（JC-GD-NG）**的三维模型与结构校核上下文。我可以协助您完成以下工作：

- **多目标整车方案设计与 PI-GP 快速预演**：直接说出提载升级（如 1.6→2.4 吨）、提刚抗风、轻量化减重、严寒/沿海防腐蚀或钢铝分部位选材等需求，结合本地经验库与 PI-GP 代理模型评估 95% 机会约束通过率、生成 **3 套梯度方案横向对比**，也可发起 **大模型 ReAct 自主多轮闭环寻优**；
- **SolidWorks 参数化改模与材质同源**：在隔离工作副本中，经您确认后一次性安全联动修改主桁架、端部塔架与爬梯、上部固定/活动门架、走道板、安全护栏及对接法兰尺寸，并支持一键回写全车国标材质库、BOM 属性及总重质心实测；
- **ANSYS APDL 仿真协同与经验沉淀**：直接调用本机 ANSYS 执行满载、偏载抗风、动静载、显式走道壳板踩踏、12 阶预应力模态与双国标疲劳全套实算，结果自动沉淀至工程经验数据库并支持同参数 0 秒缓存复用，也可随时启动本地 APDL 界面；
- **工程规范与附图查证**：随时检索桥梁检查车、起重机、钢结构、铝合金及焊接相关国家及行业标准的核心条文、计算公式与节点构造图；
- **工程识图与定型交付**：支持上传工程图纸、仿真云图或报错截图辅助诊断，支持多方案项目派生、5 重定型闸门校验、一键生成企业送审级 Word 计算说明书与配套 AutoCAD 2D DWG/PDF 工程图合订本。{runtimeNoteLine}

您可以直接告诉我您想解决的工程问题，或点击上方「展开设计简报」与右侧工作区抽屉开始体验。
""".Trim();
    }

    private static IReadOnlyList<ChatSuggestedAction> BuildStarterSuggestedActions(bool isModelOpened)
    {
        return
        [
            new ChatSuggestedAction(
                Label: "🤖 大模型 ReAct 自主多轮寻优（最多3轮）",
                Prompt: "请针对中腐蚀环境下兼顾减重与7.35m悬臂抗风刚度，让大模型自主多轮实算寻优（最多3轮）",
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
