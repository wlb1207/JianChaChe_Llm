using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Knowledge;
using System.Text.RegularExpressions;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private CancellationTokenSource? _chatCancellation;
    private string _chatStatus = "工程问题自动结合相关资料；云端生成会发送问题及本轮选中的资料片段。";
    private string? _chatRetrievalTopic;
    private AsyncRelayCommand? _cancelChatCommand;
    private AsyncRelayCommand? _confirmBusinessCommand;
    public string ChatStatus
    {
        get => _chatStatus;
        private set
        {
            if (SetProperty(ref _chatStatus, value))
            {
                OnPropertyChanged(nameof(BusyBannerText));
            }
        }
    }
    public bool IsChatBusy => CanCancelActiveTask;
    public bool CanConfirmBusiness => HasAnyPendingCadPlan && !IsCurrentConversationBusy && !IsCadExclusiveOperationRunning
        && DesignStatus == StatusPendingConfirmation && (_pendingFiveDomainCadPlan is not null || Parameters.Any());
    public AsyncRelayCommand CancelChatCommand => _cancelChatCommand ??= new AsyncRelayCommand(() => {
        CancelActiveTaskForCurrentView();
        return Task.CompletedTask;
    }, () => CanCancelActiveTask);
    public AsyncRelayCommand ConfirmBusinessCommand => _confirmBusinessCommand ??= new AsyncRelayCommand(
        ConfirmPendingBusinessAsync, () => CanConfirmBusiness);

    // Only current user input can select the existing business workflow.
    private static bool IsLiveParameterQuery(string input)
    {
        var text = NormalizeIntentText(input);
        if (IsNegativeActionIntent(input) ||
            System.Text.RegularExpressions.Regex.IsMatch(text, @"如何|怎样|怎么|为什么|建议|假如|例如|能否|可以")) return false;
        if (!System.Text.RegularExpressions.Regex.IsMatch(text, @"上弦杆|下弦杆|下桁架|可编辑参数")) return false;
        return System.Text.RegularExpressions.Regex.IsMatch(text, @"^(请|帮我|麻烦)*(查询|读取|查看|显示|获取).*(参数|尺寸|截面|壁厚)") ||
            System.Text.RegularExpressions.Regex.IsMatch(text, @"(当前|现在).*(截面|壁厚|尺寸|参数).*(多少|多大|当前值)");
    }

    private bool ShouldUseKnowledgeChat(
        string input,
        string normalized,
        bool isNegativeOrCancel,
        bool isAppCapabilityOrStatusQuestion,
        bool hasExplicitModificationCommand,
        bool isApdlLaunchCandidate)
    {
        return ChatTurnRouter.ShouldRouteToKnowledgeChat(
            input: input,
            normalizedInput: normalized,
            isNegativeOrCancel: isNegativeOrCancel,
            isLiveParameterQuery: IsLiveParameterQuery(input) || ChatTurnRouter.IsPoliteEditableParameterQuery(input, normalized),
            isManualTrussMappingIntent: IsExplicitManualTrussMappingIntent(input),
            isAppCapabilityOrStatusQuestion: isAppCapabilityOrStatusQuestion,
            isExplicitModificationCommand: hasExplicitModificationCommand,
            isApdlLaunchCandidate: isApdlLaunchCandidate,
            knowledgeHistory: _memoryStore.GetKnowledgeHistory(),
            previousRetrievalTopic: _chatRetrievalTopic);
    }

    // Only the foreground desktop host can enable public search. Renderers, probes
    // and ViewModels instantiated by tests remain offline even if WPF is initialized.
    private static bool CanUseDesktopWebSearch() =>
        !WebKnowledgeFallbackService.IsDisabled && Environment.UserInteractive &&
        System.Reflection.Assembly.GetEntryAssembly() == typeof(App).Assembly &&
        System.Windows.Application.Current?.MainWindow is MainWindow { IsVisible: true } &&
        !Environment.GetCommandLineArgs().Skip(1).Any(arg => arg.StartsWith("--", StringComparison.Ordinal));

    private async Task SendAutomaticChatMessageAsync(string question, ActiveConversationTask? existingTask = null)
    {
        if (IsCadExclusiveOperationRunning) return;
        if (question.Length == 0 || question.Length > LocalKnowledgeChatService.MaxQuestionCharacters)
        {
            ChatStatus = "请输入 1 至 2000 字符的问题；未发送请求。";
            AddAssistantMessageForTask(existingTask, ChatStatus);
            return;
        }

        var ownsTask = existingTask is null;
        var task = existingTask ?? BeginConversationTask("正在理解问题、按需检索多标准规范并生成回答...", isRag: true);
        task.IsRag = true;
        var cancellation = task.Cancellation;
        _chatCancellation = cancellation;
        var history = _memoryStore.GetKnowledgeHistory();
        var topicBefore = _chatRetrievalTopic;
        ChatStatus = "① 正在检索本地多规范知识库...";
        UpdateTaskProgress(task, ChatStatus);
        NotifyTaskIsolationStateChanged();
        try
        {
            var plan = AutomaticKnowledgeChatService.Plan(question, history, topicBefore);
            var unified = NeedsEngineeringKnowledge(question) || plan.NeedsEvidence
                ? await Task.Run(() => new UnifiedEngineeringKnowledgeService().Query(plan.RetrievalQuery, topK: 1),
                    cancellation.Token)
                : null;
            var search = LocalKnowledgeSearchService.CreateForApplication();
            var enableWeb = CanUseDesktopWebSearch() && !ChatTurnRouter.RequiresLocalSources(question);
            var service = new AutomaticKnowledgeChatService(search.Search, _llmService, unified,
                webFallback: enableWeb ? new WebKnowledgeFallbackService() : null, enableWebFallback: enableWeb);
            LocalKnowledgeChatResult result;
            try
            {
                result = await service.AnswerAsync(question, history, cancellation.Token, topicBefore,
                    onStreamingDelta: CreateStreamingCallback(task, new System.Text.StringBuilder()),
                    onProgress: message => UpdateTaskProgress(task, message));
            }
            finally
            {
                ClearStreamingPreview(task);
            }
            cancellation.Token.ThrowIfCancellationRequested();
            var fromWeb = result.KnowledgeSourceKind == KnowledgeOrigin.Web;
            if (IsTaskActiveOnUi(task))
            {
                // A later follow-up can include its topic in a model prompt.
                _chatRetrievalTopic = fromWeb ? null : plan.Topic ?? _chatRetrievalTopic;
            }
            var liveModel = result.ModelInvoked && _llmService.IsLiveLlmAvailable;
            var answer = result.Answer;
            if (!fromWeb && result.Sources.Count > 0 && result.CitedIds.Count > 0)
            {
                var cited = result.Sources.Where(s => result.CitedIds.Contains(s.Id))
                    .Select(s => KnowledgeDisclosureGuard.UserFacingStoreLabel("standards", s.StandardLabel) is var label &&
                        label != "规范条文" ? label : KnowledgeDisclosureGuard.SanitizeUserFacingText(s.StandardLabel))
                    .Distinct();
                answer += "\n\n本轮引用依据　" + string.Join("、", cited);
            }
            else if (!fromWeb && !result.ModelInvoked && unified is { HitCount: > 0 } &&
                     result.KnowledgeSourceKind == KnowledgeOrigin.Local && result.AnswerProvenance is null)
                answer += "\n\n" + BuildUnifiedEngineeringSourceSummary(unified);
            AddAssistantMessageForTask(
                task,
                answer,
                isLocalKnowledge: true,
                localSources: result.Sources,
                localCitationStatus: result.CitationStatus,
                sourceBadgeText: liveModel ? result.Sources.Count == 0 ? "ChatGPT 工程解答" : "🧠 大模型 + 多规范证据" : fromWeb ? "⚙️ 公开资料检索" : "⚙️ 本地规范知识库",
                sourceKind: liveModel ? "Llm" : "LocalEngine",
                knowledge: result);
            // UI messages are persisted separately. Do not feed web excerpts, user
            // paths or local-only engineering records back into either model history.
            if (!fromWeb && result.UserProvenance is not null && result.AnswerProvenance is not null)
            {
                RecordConversationTurnForTask(
                    task,
                    question,
                    result.Answer,
                    isKnowledgeTurn: true,
                    userProvenance: result.UserProvenance,
                    answerProvenance: result.AnswerProvenance);
            }
            if (liveModel && result.InvalidIds.Count == 0 && (result.CitedIds.Count > 0 || result.Sources.Count == 0))
            {
                SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");
                ChatStatus = result.CitedIds.Count > 0 ? "回答完成，可展开本轮引用的资料片段。" : "回答完成。";
            }
            else
            {
                ChatStatus = result.CitationStatus;
            }
        }
        catch (KnowledgeDisclosureException ex)
        {
            SetLlmRuntimeStatus("异常", $"资料披露校验异常：{ex.Message}");
            ChatStatus = ex.Message;
            AddAssistantMessageForTask(task, KnowledgeDisclosureGuard.SanitizeUserFacingText(ChatStatus), roleDisplay: "系统");
        }
        catch (OperationCanceledException)
        {
            ChatStatus = "已取消等待；未自动重试。不能据此证明远端已停止处理或计费。";
            AddAssistantMessageForTask(task, ChatStatus, roleDisplay: "系统");
        }
        catch (LocalKnowledgeCallException ex)
        {
            SetLlmRuntimeStatus("异常", $"规范问答调用异常：{ex.Message}，点击可重新检测");
            ChatStatus = ex.Message;
            AddAssistantMessageForTask(task, ChatStatus);
        }
        catch (InvalidOperationException ex) when (ex.Message.StartsWith("本地资料检索失败", StringComparison.Ordinal)
            || ex.Message.StartsWith("当前为离线 Mock", StringComparison.Ordinal)
            || ex.Message.StartsWith("选中资料含", StringComparison.Ordinal))
        {
            SetLlmRuntimeStatus("异常", ex.Message);
            ChatStatus = ex.Message;
            AddAssistantMessageForTask(task, ChatStatus, roleDisplay: "系统");
        }
        catch
        {
            SetLlmRuntimeStatus("异常", "ChatGPT 问答未完成，请检查网络或配置，点击可重新检测");
            ChatStatus = "模型问答未完成，请检查资料或模型服务配置；未自动重试、未回退模板、未执行工程操作。";
            AddAssistantMessageForTask(task, ChatStatus, roleDisplay: "系统");
        }
        finally
        {
            if (ReferenceEquals(_chatCancellation, cancellation))
            {
                _chatCancellation = null;
            }
            if (ownsTask)
            {
                EndConversationTask(task);
            }
            else
            {
                NotifyTaskIsolationStateChanged();
            }
        }
    }

    public void CancelPendingChat() => CancelActiveTaskForCurrentView();
}
