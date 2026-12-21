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
        ChatStatus = "正在理解问题、按需检索并请求模型回答；问答不会执行工程操作。";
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
            var service = new AutomaticKnowledgeChatService(search.Search, _llmService, unified);
            var result = await service.AnswerAsync(question, history, cancellation.Token, topicBefore);
            cancellation.Token.ThrowIfCancellationRequested();
            if (IsTaskActiveOnUi(task))
            {
                _chatRetrievalTopic = AutomaticKnowledgeChatService.Plan(question, history, topicBefore).Topic ?? _chatRetrievalTopic;
            }
            var answer = unified is null ? result.Answer : result.Answer.TrimEnd() + Environment.NewLine + Environment.NewLine +
                         BuildUnifiedEngineeringSourceSummary(unified);
            AddAssistantMessageForTask(
                task,
                answer,
                isLocalKnowledge: true,
                localSources: result.Sources,
                localCitationStatus: result.CitationStatus,
                sourceBadgeText: _llmService.IsLiveLlmAvailable ? "🧠 大模型 + 多规范证据" : "⚙️ 本地规范知识库",
                sourceKind: _llmService.IsLiveLlmAvailable ? "Llm" : "LocalEngine");
            RecordConversationTurnForTask(
                task,
                question,
                result.Answer,
                isKnowledgeTurn: true,
                userProvenance: result.UserProvenance,
                answerProvenance: result.AnswerProvenance);
            if (result.CitedIds.Count > 0 && result.InvalidIds.Count == 0)
            {
                SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");
                ChatStatus = "回答完成，可展开本轮引用的资料片段。";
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
            AddAssistantMessageForTask(task, ChatStatus, roleDisplay: "系统");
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
