using System.Collections.ObjectModel;
using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private string _pendingQuotedText = string.Empty;
    private bool _isSideChatPanelExpanded;
    private string _sideChatQuotedContext = string.Empty;
    private string _sideChatInput = string.Empty;
    private bool _isSideChatBusy;
    private string _sideChatStatusText = string.Empty;
    private bool _isExpertReviewMode;
    private CancellationTokenSource? _sideChatCts;

    public RelayCommand SetConciseDecisionModeCommand { get; private set; } = null!;
    public RelayCommand SetExpertReviewModeCommand { get; private set; } = null!;
    public RelayCommand ToggleExpertReviewModeCommand { get; private set; } = null!;

    /// <summary>
    /// Dual-audience view switch:
    /// false = 👁️ 简明决策模式 (collapses deep FEA coordinate/modal detail blocks behind 1-click expanders for beginners/managers);
    /// true  = 📐 专家审图模式 (auto-expands all multi-domain stress, modal, and fatigue coordinate tables for structural engineers).
    /// </summary>
    public bool IsExpertReviewMode
    {
        get => _isExpertReviewMode;
        set
        {
            if (SetProperty(ref _isExpertReviewMode, value))
            {
                OnPropertyChanged(nameof(IsConciseDecisionMode));
                OnPropertyChanged(nameof(CurrentViewModeSummaryText));
                StatusMessage = value
                    ? "已切换至「📐 专家审图模式」：所有分域峰值应力、高阶模态与疲劳控制点坐标明细已自动展开。"
                    : "已切换至「👁️ 简明决策模式」：优先突出白话结论与安全余量，底层硬核数据已收纳至折叠栏（可随时点击展开）。";
            }
        }
    }

    public bool IsConciseDecisionMode => !_isExpertReviewMode;

    public string CurrentViewModeSummaryText => _isExpertReviewMode ? "专家审图" : "简明决策";

    public event Action? FocusSideChatInputRequested;
    public event Action? SideChatScrollToBottomRequested;

    public ObservableCollection<ChatMessage> SideChatMessages { get; } = [];

    public RelayCommand<string> QuoteTextToMainInputCommand { get; private set; } = null!;
    public RelayCommand<ChatMessage> QuoteMessageToMainInputCommand { get; private set; } = null!;
    public RelayCommand ClearPendingQuoteCommand { get; private set; } = null!;

    public RelayCommand ToggleSideChatPanelCommand { get; private set; } = null!;
    public RelayCommand<string> OpenSideChatWithQuoteCommand { get; private set; } = null!;
    public RelayCommand<ChatMessage> OpenSideChatWithMessageCommand { get; private set; } = null!;
    public RelayCommand ClearSideChatQuoteCommand { get; private set; } = null!;
    public RelayCommand ClearSideChatMessagesCommand { get; private set; } = null!;
    public AsyncRelayCommand SendSideChatCommand { get; private set; } = null!;
    public AsyncRelayCommand<string> SendSideChatQuickPromptCommand { get; private set; } = null!;
    public RelayCommand CancelSideChatCommand { get; private set; } = null!;
    public RelayCommand<ChatMessage> QuoteSideChatReplyToMainCommand { get; private set; } = null!;

    public string PendingQuotedText
    {
        get => _pendingQuotedText;
        private set
        {
            var normalized = NormalizeQuotedSnippet(value);
            if (SetProperty(ref _pendingQuotedText, normalized))
            {
                OnPropertyChanged(nameof(HasPendingQuote));
                OnPropertyChanged(nameof(PendingQuotePreview));
                _primaryActionCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public bool HasPendingQuote => !string.IsNullOrWhiteSpace(_pendingQuotedText);

    public string PendingQuotePreview => BuildCompactQuotePreview(_pendingQuotedText, 130);

    public bool IsSideChatPanelExpanded
    {
        get => _isSideChatPanelExpanded;
        set
        {
            if (SetProperty(ref _isSideChatPanelExpanded, value) && value)
            {
                if (IsMaterialConfigPanelExpanded)
                {
                    IsMaterialConfigPanelExpanded = false;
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

                FocusSideChatInputRequested?.Invoke();
            }
        }
    }

    public string SideChatQuotedContext
    {
        get => _sideChatQuotedContext;
        private set
        {
            var normalized = NormalizeQuotedSnippet(value);
            if (SetProperty(ref _sideChatQuotedContext, normalized))
            {
                OnPropertyChanged(nameof(HasSideChatQuotedContext));
                OnPropertyChanged(nameof(SideChatQuotedPreview));
                SendSideChatCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public bool HasSideChatQuotedContext => !string.IsNullOrWhiteSpace(_sideChatQuotedContext);

    public string SideChatQuotedPreview => BuildCompactQuotePreview(_sideChatQuotedContext, 180);

    public string SideChatInput
    {
        get => _sideChatInput;
        set
        {
            if (SetProperty(ref _sideChatInput, value ?? string.Empty))
            {
                SendSideChatCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public bool IsSideChatBusy
    {
        get => _isSideChatBusy;
        private set
        {
            if (SetProperty(ref _isSideChatBusy, value))
            {
                SendSideChatCommand?.RaiseCanExecuteChanged();
                SendSideChatQuickPromptCommand?.RaiseCanExecuteChanged();
                CancelSideChatCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public string SideChatStatusText
    {
        get => _sideChatStatusText;
        private set => SetProperty(ref _sideChatStatusText, value ?? string.Empty);
    }

    public bool HasSideChatMessages => SideChatMessages.Count > 0;

    public bool ShowSideChatEmptyState => SideChatMessages.Count == 0;

    private void InitializeQuoteAndSideChatCommands()
    {
        SideChatMessages.CollectionChanged += (_, _) =>
        {
            OnPropertyChanged(nameof(HasSideChatMessages));
            OnPropertyChanged(nameof(ShowSideChatEmptyState));
        };

        SetConciseDecisionModeCommand = new RelayCommand(() => IsExpertReviewMode = false);
        SetExpertReviewModeCommand = new RelayCommand(() => IsExpertReviewMode = true);
        ToggleExpertReviewModeCommand = new RelayCommand(() => IsExpertReviewMode = !IsExpertReviewMode);

        Presentation.RagFormattedText.RequestSideChatTermExplanation = (termTitle, askPrompt) =>
        {
            ExecuteOnUiThread(() =>
            {
                SideChatQuotedContext = termTitle;
                SideChatInput = askPrompt;
                IsSideChatPanelExpanded = true;
                StatusMessage = $"已选中专业术语「{termTitle}」，点击侧边栏发送按钮即可获取通俗+规范双解。";
            });
        };

        QuoteTextToMainInputCommand = new RelayCommand<string>(selectedText =>
        {
            var cleaned = NormalizeQuotedSnippet(selectedText);
            if (string.IsNullOrWhiteSpace(cleaned))
            {
                return;
            }

            PendingQuotedText = cleaned;
            StatusMessage = "已引用选中片段到主输入框，请输入追问（或直接按 Enter 请助手解释）。";
            FocusUserInputRequested?.Invoke();
        });

        QuoteMessageToMainInputCommand = new RelayCommand<ChatMessage>(msg =>
        {
            if (msg is null || string.IsNullOrWhiteSpace(msg.Text))
            {
                return;
            }

            PendingQuotedText = msg.Text;
            StatusMessage = "已引用该条回复到主输入框，请输入您想追问的问题。";
            FocusUserInputRequested?.Invoke();
        });

        ClearPendingQuoteCommand = new RelayCommand(() =>
        {
            PendingQuotedText = string.Empty;
        });

        ToggleSideChatPanelCommand = new RelayCommand(() =>
        {
            IsSideChatPanelExpanded = !IsSideChatPanelExpanded;
        });

        OpenSideChatWithQuoteCommand = new RelayCommand<string>(selectedText =>
        {
            var cleaned = NormalizeQuotedSnippet(selectedText);
            if (!string.IsNullOrWhiteSpace(cleaned))
            {
                SideChatQuotedContext = cleaned;
            }

            IsSideChatPanelExpanded = true;
            FocusSideChatInputRequested?.Invoke();
        });

        OpenSideChatWithMessageCommand = new RelayCommand<ChatMessage>(msg =>
        {
            if (msg is not null && !string.IsNullOrWhiteSpace(msg.Text))
            {
                SideChatQuotedContext = msg.Text;
            }

            IsSideChatPanelExpanded = true;
            FocusSideChatInputRequested?.Invoke();
        });

        ClearSideChatQuoteCommand = new RelayCommand(() =>
        {
            SideChatQuotedContext = string.Empty;
        });

        ClearSideChatMessagesCommand = new RelayCommand(() =>
        {
            CancelSideChatInternal();
            SideChatMessages.Clear();
            SideChatQuotedContext = string.Empty;
            SideChatInput = string.Empty;
            SideChatStatusText = string.Empty;
        });

        SendSideChatCommand = new AsyncRelayCommand(
            () => SendSideChatCoreAsync(null),
            () => !IsSideChatBusy && (!string.IsNullOrWhiteSpace(SideChatInput) || HasSideChatQuotedContext));

        SendSideChatQuickPromptCommand = new AsyncRelayCommand<string>(
            prompt => SendSideChatCoreAsync(prompt),
            _ => !IsSideChatBusy);

        CancelSideChatCommand = new RelayCommand(
            CancelSideChatInternal,
            () => IsSideChatBusy);

        QuoteSideChatReplyToMainCommand = new RelayCommand<ChatMessage>(msg =>
        {
            if (msg is null || string.IsNullOrWhiteSpace(msg.Text))
            {
                return;
            }

            PendingQuotedText = msg.Text;
            StatusMessage = "已将侧边答疑结论引用回主输入框。";
            FocusUserInputRequested?.Invoke();
        });
    }

    private static void RunOnSideChatUiThread(Action action)
    {
        var dispatcher = System.Windows.Application.Current?.Dispatcher;
        if (dispatcher is null || dispatcher.CheckAccess())
        {
            action();
            return;
        }

        dispatcher.BeginInvoke(action);
    }

    /// <summary>
    /// Composes a user's main-chat message with any pending quoted snippet (Ctrl+L) and clears the quote chip.
    /// </summary>
    internal bool TryConsumePendingQuoteIntoInput(
        string rawTypedInput,
        out string composedText,
        out string autoTitleSeed)
    {
        if (!HasPendingQuote)
        {
            composedText = rawTypedInput;
            autoTitleSeed = rawTypedInput;
            return false;
        }

        var quote = PendingQuotedText;
        PendingQuotedText = string.Empty;

        var question = string.IsNullOrWhiteSpace(rawTypedInput)
            ? "请用通俗易懂的工程语言详细解释一下我引用的这段内容，并说明它对本车当前方案的实际含义。"
            : rawTypedInput.Trim();

        var singleLineQuote = quote.Replace("\r\n", "\n").Replace('\r', '\n');
        var formattedQuoteLines = string.Join(
            "\n",
            singleLineQuote.Split('\n', StringSplitOptions.RemoveEmptyEntries).Select(line => $"> {line.Trim()}"));

        composedText = $"> **引用内容**\n{formattedQuoteLines}\n\n{question}";
        autoTitleSeed = string.IsNullOrWhiteSpace(rawTypedInput)
            ? $"追问：{BuildCompactQuotePreview(quote, 26)}"
            : rawTypedInput.Trim();
        return true;
    }

    private void CancelSideChatInternal()
    {
        try
        {
            _sideChatCts?.Cancel();
        }
        catch (ObjectDisposedException)
        {
        }
    }

    private async Task SendSideChatCoreAsync(string? overridePrompt)
    {
        if (IsSideChatBusy)
        {
            return;
        }

        var rawQuestion = (overridePrompt ?? SideChatInput ?? string.Empty).Trim();
        var activeQuote = SideChatQuotedContext;
        if (string.IsNullOrWhiteSpace(rawQuestion))
        {
            if (string.IsNullOrWhiteSpace(activeQuote))
            {
                return;
            }

            rawQuestion = "请用通俗易懂的方式详细解释这段内容是什么意思，涉及的工程概念和判断依据有哪些？";
        }

        if (overridePrompt is null)
        {
            SideChatInput = string.Empty;
        }

        var displayUserText = !string.IsNullOrWhiteSpace(activeQuote) && SideChatMessages.Count == 0
            ? $"> 引用：{BuildCompactQuotePreview(activeQuote, 120)}\n\n{rawQuestion}"
            : rawQuestion;

        SideChatMessages.Add(new ChatMessage
        {
            IsUser = true,
            RoleDisplay = "您",
            Text = displayUserText
        });
        SideChatScrollToBottomRequested?.Invoke();

        var streamingReply = new ChatMessage
        {
            IsUser = false,
            RoleDisplay = "侧边答疑助手",
            Text = string.Empty
        };
        SideChatMessages.Add(streamingReply);

        var cts = new CancellationTokenSource();
        _sideChatCts?.Dispose();
        _sideChatCts = cts;
        IsSideChatBusy = true;
        SideChatStatusText = "正在为您梳理通俗解释...";

        var streamBuf = new StringBuilder();
        try
        {
            var systemPrompt = BuildSideChatSystemPrompt(activeQuote);
            var userPrompt = BuildSideChatUserPrompt(rawQuestion, activeQuote);

            var answer = await _llmService.CompleteAgentPromptAsync(
                systemPrompt,
                userPrompt,
                images: null,
                onStreamingDelta: delta =>
                {
                    if (string.IsNullOrEmpty(delta)) return;
                    streamBuf.Append(delta);
                    var snapshot = streamBuf.ToString();
                    RunOnSideChatUiThread(() =>
                    {
                        streamingReply.Text = snapshot;
                        SideChatScrollToBottomRequested?.Invoke();
                    });
                },
                cancellationToken: cts.Token);

            var finalReply = !string.IsNullOrWhiteSpace(answer)
                ? answer.Trim()
                : streamBuf.ToString().Trim();

            if (string.IsNullOrWhiteSpace(finalReply))
            {
                finalReply = "未能获取回复，请检查大模型连通状态后重试。";
            }

            var contextualFigures = ContextualDiagramAdvisorService.SelectRelevantFigures(
                $"{activeQuote}\n{rawQuestion}",
                finalReply,
                maxFigures: 1);

            streamingReply.Text = finalReply;
            streamingReply.ContextualFigures = contextualFigures;
            SideChatStatusText = string.Empty;
            SideChatScrollToBottomRequested?.Invoke();
        }
        catch (OperationCanceledException)
        {
            var partial = streamBuf.ToString().Trim();
            streamingReply.Text = string.IsNullOrWhiteSpace(partial)
                ? "已停止本次侧边答疑。"
                : $"{partial}\n\n> *（已手动停止生成）*";
            streamingReply.IsFailureOrCancelled = true;
            SideChatStatusText = "已停止";
        }
        catch (Exception ex)
        {
            streamingReply.Text = $"侧边答疑暂不可用：{ex.Message}\n\n提示：请检查右上角大模型在线状态与 API Key 配置，或将疑问引用回主对话。";
            streamingReply.IsFailureOrCancelled = true;
            SideChatStatusText = "调用失败";
        }
        finally
        {
            IsSideChatBusy = false;
            if (ReferenceEquals(_sideChatCts, cts))
            {
                _sideChatCts = null;
            }
            cts.Dispose();
            SideChatScrollToBottomRequested?.Invoke();
        }
    }

    private string BuildSideChatSystemPrompt(string pinnedQuote)
    {
        var dash = WelcomeDashboard;
        var five = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var sb = new StringBuilder();
        sb.AppendLine("你是「桥梁检查车智能设计平台」的独立侧边答疑助手。");
        sb.AppendLine("你的职责：当工程师或使用者看不懂主对话里的专业术语、计算公式、国标/行标红线、材料牌号、有限元云图含义或结构优化建议时，提供清晰、通俗、有工程依据的一对一解释。");
        sb.AppendLine("严格约束：");
        sb.AppendLine("1. 你是纯答疑解释角色，绝不执行 SolidWorks 改模或 ANSYS 求解，也不要输出 JSON 工具指令；用自然、有条理的中文 Markdown 作答。");
        sb.AppendLine("2. 先用一两句大白话讲清本质含义，再结合本车当前真实参数给出工程解释与注意事项，避免堆砌晦涩行话。");
        sb.AppendLine("3. 不编造未提供的实测数值或标准条款号。");
        sb.AppendLine();
        sb.AppendLine("【当前检查车实时上下文】");
        sb.AppendLine($"- 方案：{dash.ProjectName}（{dash.VersionTag}），车型 JC-GD-NG（U型32°斜桁架，总跨 18.90 m，两侧 7.35 m 悬臂，门架轨距 4.20 m）");
        sb.AppendLine($"- 额定载重：{five.RatedLiveLoadKg:0} kg（中部 50% + 左右悬臂端各 25%）");
        sb.AppendLine($"- 四部位用材：主桁架 {five.TrussMaterialCode} · 门架 {five.PortalMaterialCode} · 护栏 {five.GuardrailMaterialCode} · 走道板 {five.EffectivePlateMaterialCode}");
        sb.AppendLine($"- 主弦截面：上弦杆 {dash.UpperChord.SpecText}，下弦杆 {dash.LowerChord.SpecText}");
        if (!string.IsNullOrWhiteSpace(pinnedQuote))
        {
            sb.AppendLine();
            sb.AppendLine("【用户当前划词引用并看不懂的片段】");
            sb.AppendLine(pinnedQuote);
        }

        return sb.ToString();
    }

    private string BuildSideChatUserPrompt(string currentQuestion, string pinnedQuote)
    {
        var sb = new StringBuilder();
        // Include up to 6 prior completed messages from SideChatMessages (excluding the just-added user + empty assistant bubbles)
        var history = SideChatMessages
            .Take(Math.Max(0, SideChatMessages.Count - 2))
            .Where(m => !string.IsNullOrWhiteSpace(m.Text) && !m.IsFailureReply)
            .TakeLast(6)
            .ToList();

        if (history.Count > 0)
        {
            sb.AppendLine("【本轮侧边追问前文】");
            foreach (var h in history)
            {
                var role = h.IsUser ? "用户" : "助手";
                var text = h.Text.Length > 450 ? h.Text[..450] + "…" : h.Text;
                sb.AppendLine($"{role}：{text}");
            }
            sb.AppendLine();
        }

        if (!string.IsNullOrWhiteSpace(pinnedQuote) && history.Count == 0)
        {
            sb.AppendLine($"针对上述引用片段，用户追问：{currentQuestion}");
        }
        else
        {
            sb.AppendLine(currentQuestion);
        }

        return sb.ToString();
    }

    internal static string NormalizeQuotedSnippet(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw))
        {
            return string.Empty;
        }

        var normalized = raw.Replace("\r\n", "\n").Replace('\r', '\n').Trim();
        var lines = normalized
            .Split('\n')
            .Select(l => l.Trim())
            .Where(l => !string.IsNullOrWhiteSpace(l))
            .ToList();

        var joined = string.Join("\n", lines);
        const int maxLen = 600;
        return joined.Length <= maxLen ? joined : joined[..maxLen].TrimEnd() + "…";
    }

    private static string BuildCompactQuotePreview(string text, int maxChars)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return string.Empty;
        }

        var singleLine = string.Join(" ", text
            .Replace("\r\n", "\n")
            .Replace('\r', '\n')
            .Split('\n', StringSplitOptions.RemoveEmptyEntries)
            .Select(l => l.Trim()));
        return singleLine.Length <= maxChars ? singleLine : singleLine[..maxChars].TrimEnd() + "…";
    }
}
