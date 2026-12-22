using System.Collections.ObjectModel;
using System.Collections.Specialized;
using System.ComponentModel;
using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;

namespace LlmWpfPrototype.ViewModels;

public sealed class SideChatQuotedSnippetViewModel : ObservableObject
{
    private string _indexBadge = "#1";

    public string Id { get; init; } = Guid.NewGuid().ToString("N");
    public string FullText { get; init; } = string.Empty;
    public string PreviewText { get; init; } = string.Empty;

    public string IndexBadge
    {
        get => _indexBadge;
        set => SetProperty(ref _indexBadge, value);
    }
}

public sealed class SideChatThreadViewModel : ObservableObject
{
    private string _title = "追问 1";
    private bool _isActive;
    private bool _isBusy;
    private string _statusText = string.Empty;
    private string _inputDraft = string.Empty;

    public string Id { get; init; } = Guid.NewGuid().ToString("N");
    public int SequenceNumber { get; init; } = 1;
    public ObservableCollection<SideChatQuotedSnippetViewModel> PendingQuotes { get; } = [];
    public ObservableCollection<ChatMessage> Messages { get; } = [];
    internal CancellationTokenSource? ActiveCts { get; set; }

    public string Title
    {
        get => _title;
        set => SetProperty(ref _title, value);
    }

    public bool IsActive
    {
        get => _isActive;
        set => SetProperty(ref _isActive, value);
    }

    public bool IsBusy
    {
        get => _isBusy;
        set => SetProperty(ref _isBusy, value);
    }

    public string StatusText
    {
        get => _statusText;
        set => SetProperty(ref _statusText, value ?? string.Empty);
    }

    public string InputDraft
    {
        get => _inputDraft;
        set => SetProperty(ref _inputDraft, value ?? string.Empty);
    }

    public bool HasMessages => Messages.Count > 0;

    public bool HasPendingQuotes => PendingQuotes.Count > 0;
}

public sealed partial class MainViewModel
{
    private string _pendingQuotedText = string.Empty;
    private bool _isSideChatPanelExpanded;
    private bool _isExpertReviewMode;
    private int _sideChatThreadSeq;
    private SideChatThreadViewModel _activeSideChatThread = null!;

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

    public ObservableCollection<SideChatThreadViewModel> SideChatThreads { get; } = [];

    public SideChatThreadViewModel ActiveSideChatThread
    {
        get => _activeSideChatThread;
        private set
        {
            if (ReferenceEquals(_activeSideChatThread, value) || value is null)
            {
                return;
            }

            DetachActiveSideChatThreadEvents(_activeSideChatThread);
            if (_activeSideChatThread is not null)
            {
                _activeSideChatThread.IsActive = false;
            }

            _activeSideChatThread = value;
            _activeSideChatThread.IsActive = true;
            AttachActiveSideChatThreadEvents(_activeSideChatThread);
            NotifyAllActiveSideChatPropertiesChanged();
            SideChatScrollToBottomRequested?.Invoke();
        }
    }

    public ObservableCollection<ChatMessage> SideChatMessages => _activeSideChatThread.Messages;

    public ObservableCollection<SideChatQuotedSnippetViewModel> SideChatQuotedItems => _activeSideChatThread.PendingQuotes;

    public RelayCommand<string> QuoteTextToMainInputCommand { get; private set; } = null!;
    public RelayCommand<ChatMessage> QuoteMessageToMainInputCommand { get; private set; } = null!;
    public RelayCommand ClearPendingQuoteCommand { get; private set; } = null!;

    public RelayCommand ToggleSideChatPanelCommand { get; private set; } = null!;
    public RelayCommand<string> OpenSideChatWithQuoteCommand { get; private set; } = null!;
    public RelayCommand<ChatMessage> OpenSideChatWithMessageCommand { get; private set; } = null!;
    public RelayCommand ClearSideChatQuoteCommand { get; private set; } = null!;
    public RelayCommand<SideChatQuotedSnippetViewModel> RemoveSideChatQuoteItemCommand { get; private set; } = null!;
    public RelayCommand ClearSideChatMessagesCommand { get; private set; } = null!;
    public RelayCommand CreateNewSideChatThreadCommand { get; private set; } = null!;
    public RelayCommand<SideChatThreadViewModel> SelectSideChatThreadCommand { get; private set; } = null!;
    public RelayCommand<SideChatThreadViewModel> CloseSideChatThreadCommand { get; private set; } = null!;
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
                if (IsCrossSectionPanelExpanded)
                {
                    IsCrossSectionPanelExpanded = false;
                }

                FocusSideChatInputRequested?.Invoke();
            }
        }
    }

    public string SideChatQuotedContext =>
        _activeSideChatThread.PendingQuotes.Count == 0
            ? string.Empty
            : string.Join("\n---\n", _activeSideChatThread.PendingQuotes.Select(q => q.FullText));

    public bool HasSideChatQuotedContext => _activeSideChatThread.PendingQuotes.Count > 0;

    public string SideChatQuotedPreview => BuildCompactQuotePreview(SideChatQuotedContext, 180);

    public string SideChatQuotedHeaderText =>
        _activeSideChatThread.PendingQuotes.Count > 1
            ? $"❝ 已叠加 {_activeSideChatThread.PendingQuotes.Count} 段引用片段（将合并对比解答）"
            : "❝ 当前追问的引用片段";

    public string SideChatInput
    {
        get => _activeSideChatThread.InputDraft;
        set
        {
            var next = value ?? string.Empty;
            if (!string.Equals(_activeSideChatThread.InputDraft, next, StringComparison.Ordinal))
            {
                _activeSideChatThread.InputDraft = next;
                OnPropertyChanged();
                SendSideChatCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public bool IsSideChatBusy => _activeSideChatThread.IsBusy;

    public string SideChatStatusText => _activeSideChatThread.StatusText;

    public bool HasSideChatMessages => _activeSideChatThread.Messages.Count > 0;

    public bool ShowSideChatEmptyState => _activeSideChatThread.Messages.Count == 0;

    public string SideChatThreadCountBadge => $"共 {SideChatThreads.Count} 个追问";

    private void InitializeQuoteAndSideChatCommands()
    {
        SideChatThreads.CollectionChanged += (_, _) =>
        {
            OnPropertyChanged(nameof(SideChatThreadCountBadge));
        };

        var initialThread = CreateSideChatThreadCore();
        ActiveSideChatThread = initialThread;

        SetConciseDecisionModeCommand = new RelayCommand(() => IsExpertReviewMode = false);
        SetExpertReviewModeCommand = new RelayCommand(() => IsExpertReviewMode = true);
        ToggleExpertReviewModeCommand = new RelayCommand(() => IsExpertReviewMode = !IsExpertReviewMode);

        Presentation.RagFormattedText.RequestSideChatTermExplanation = (termTitle, askPrompt) =>
        {
            ExecuteOnUiThread(() =>
            {
                OpenOrStackSideChatWithQuote(termTitle, prefillPrompt: askPrompt, preferNewThreadWhenDirty: true);
                StatusMessage = $"已在侧边追问标签「{ActiveSideChatThread.Title}」中载入术语，点击追问即可获取通俗+规范双解。";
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
            OpenOrStackSideChatWithQuote(selectedText, prefillPrompt: null, preferNewThreadWhenDirty: false);
        });

        OpenSideChatWithMessageCommand = new RelayCommand<ChatMessage>(msg =>
        {
            OpenOrStackSideChatWithQuote(msg?.Text, prefillPrompt: null, preferNewThreadWhenDirty: false);
        });

        ClearSideChatQuoteCommand = new RelayCommand(() =>
        {
            _activeSideChatThread.PendingQuotes.Clear();
            ReindexSideChatQuotes(_activeSideChatThread);
        });

        RemoveSideChatQuoteItemCommand = new RelayCommand<SideChatQuotedSnippetViewModel>(item =>
        {
            if (item is null) return;
            _activeSideChatThread.PendingQuotes.Remove(item);
            ReindexSideChatQuotes(_activeSideChatThread);
        });

        ClearSideChatMessagesCommand = new RelayCommand(() =>
        {
            CancelSideChatThread(_activeSideChatThread);
            _activeSideChatThread.Messages.Clear();
            _activeSideChatThread.PendingQuotes.Clear();
            _activeSideChatThread.InputDraft = string.Empty;
            _activeSideChatThread.StatusText = string.Empty;
            _activeSideChatThread.Title = $"追问 {_activeSideChatThread.SequenceNumber}";
            NotifyAllActiveSideChatPropertiesChanged();
        });

        CreateNewSideChatThreadCommand = new RelayCommand(() =>
        {
            // Reuse existing empty tab if current one is completely empty & untouched
            if (_activeSideChatThread.Messages.Count == 0 &&
                _activeSideChatThread.PendingQuotes.Count == 0 &&
                string.IsNullOrWhiteSpace(_activeSideChatThread.InputDraft))
            {
                FocusSideChatInputRequested?.Invoke();
                return;
            }

            var created = CreateSideChatThreadCore();
            ActiveSideChatThread = created;
            FocusSideChatInputRequested?.Invoke();
        });

        SelectSideChatThreadCommand = new RelayCommand<SideChatThreadViewModel>(thread =>
        {
            if (thread is null || !SideChatThreads.Contains(thread))
            {
                return;
            }

            ActiveSideChatThread = thread;
            FocusSideChatInputRequested?.Invoke();
        });

        CloseSideChatThreadCommand = new RelayCommand<SideChatThreadViewModel>(thread =>
        {
            if (thread is null || !SideChatThreads.Contains(thread))
            {
                return;
            }

            CancelSideChatThread(thread);
            if (SideChatThreads.Count <= 1)
            {
                thread.Messages.Clear();
                thread.PendingQuotes.Clear();
                thread.InputDraft = string.Empty;
                thread.StatusText = string.Empty;
                thread.Title = $"追问 {thread.SequenceNumber}";
                NotifyAllActiveSideChatPropertiesChanged();
                return;
            }

            var idx = SideChatThreads.IndexOf(thread);
            var wasActive = ReferenceEquals(thread, _activeSideChatThread);
            SideChatThreads.Remove(thread);
            if (wasActive)
            {
                var nextIdx = Math.Clamp(idx - 1, 0, SideChatThreads.Count - 1);
                ActiveSideChatThread = SideChatThreads[nextIdx];
            }
        });

        SendSideChatCommand = new AsyncRelayCommand(
            () => SendSideChatCoreAsync(null),
            () => !IsSideChatBusy && (!string.IsNullOrWhiteSpace(SideChatInput) || HasSideChatQuotedContext));

        SendSideChatQuickPromptCommand = new AsyncRelayCommand<string>(
            prompt => SendSideChatCoreAsync(prompt),
            _ => !IsSideChatBusy);

        CancelSideChatCommand = new RelayCommand(
            () => CancelSideChatThread(_activeSideChatThread),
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

    private SideChatThreadViewModel CreateSideChatThreadCore()
    {
        var seq = ++_sideChatThreadSeq;
        var thread = new SideChatThreadViewModel
        {
            SequenceNumber = seq,
            Title = $"追问 {seq}"
        };
        SideChatThreads.Add(thread);
        return thread;
    }

    /// <summary>
    /// Smart stacking logic:
    /// - If the active side-chat thread already has answered messages, is currently streaming,
    ///   or holds an unsent draft from a different question, automatically stack a fresh tab
    ///   so the previous side-chat thread is never overwritten.
    /// - If the active side-chat thread is clean/empty (no messages & no conflicting draft),
    ///   stack multiple quote snippets onto the same thread so the user can compare several excerpts together.
    /// </summary>
    private void OpenOrStackSideChatWithQuote(string? rawQuote, string? prefillPrompt, bool preferNewThreadWhenDirty)
    {
        var cleaned = NormalizeQuotedSnippet(rawQuote);
        var current = _activeSideChatThread;

        var needsNewThread = current.Messages.Count > 0 ||
                             current.IsBusy ||
                             (current.PendingQuotes.Count > 0 && !string.IsNullOrWhiteSpace(current.InputDraft)) ||
                             (preferNewThreadWhenDirty && (current.PendingQuotes.Count > 0 || !string.IsNullOrWhiteSpace(current.InputDraft)));

        if (needsNewThread)
        {
            var nextThread = CreateSideChatThreadCore();
            ActiveSideChatThread = nextThread;
            current = nextThread;
        }

        if (!string.IsNullOrWhiteSpace(cleaned))
        {
            var alreadyExists = current.PendingQuotes.Any(q =>
                string.Equals(q.FullText, cleaned, StringComparison.Ordinal));
            if (!alreadyExists)
            {
                current.PendingQuotes.Add(new SideChatQuotedSnippetViewModel
                {
                    FullText = cleaned,
                    PreviewText = BuildCompactQuotePreview(cleaned, 125)
                });
                ReindexSideChatQuotes(current);
            }

            if (current.Title == $"追问 {current.SequenceNumber}")
            {
                current.Title = BuildSideChatThreadTitle(current.SequenceNumber, cleaned);
            }
        }

        if (!string.IsNullOrWhiteSpace(prefillPrompt))
        {
            current.InputDraft = prefillPrompt.Trim();
            OnPropertyChanged(nameof(SideChatInput));
            SendSideChatCommand?.RaiseCanExecuteChanged();
        }

        IsSideChatPanelExpanded = true;
        FocusSideChatInputRequested?.Invoke();
    }

    private static string BuildSideChatThreadTitle(int seq, string seedText)
    {
        var compact = BuildCompactQuotePreview(seedText, 12)
            .Replace("❝", string.Empty, StringComparison.Ordinal)
            .Replace("「", string.Empty, StringComparison.Ordinal)
            .Replace("」", string.Empty, StringComparison.Ordinal)
            .Trim();
        return string.IsNullOrWhiteSpace(compact) ? $"追问 {seq}" : $"{seq}·{compact}";
    }

    private static void ReindexSideChatQuotes(SideChatThreadViewModel thread)
    {
        for (int i = 0; i < thread.PendingQuotes.Count; i++)
        {
            thread.PendingQuotes[i].IndexBadge = $"#{i + 1}";
        }
    }

    private void AttachActiveSideChatThreadEvents(SideChatThreadViewModel? thread)
    {
        if (thread is null) return;
        thread.Messages.CollectionChanged += OnActiveSideChatMessagesChanged;
        thread.PendingQuotes.CollectionChanged += OnActiveSideChatQuotesChanged;
        thread.PropertyChanged += OnActiveSideChatThreadPropertyChanged;
    }

    private void DetachActiveSideChatThreadEvents(SideChatThreadViewModel? thread)
    {
        if (thread is null) return;
        thread.Messages.CollectionChanged -= OnActiveSideChatMessagesChanged;
        thread.PendingQuotes.CollectionChanged -= OnActiveSideChatQuotesChanged;
        thread.PropertyChanged -= OnActiveSideChatThreadPropertyChanged;
    }

    private void OnActiveSideChatMessagesChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        OnPropertyChanged(nameof(HasSideChatMessages));
        OnPropertyChanged(nameof(ShowSideChatEmptyState));
    }

    private void OnActiveSideChatQuotesChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        OnPropertyChanged(nameof(SideChatQuotedContext));
        OnPropertyChanged(nameof(HasSideChatQuotedContext));
        OnPropertyChanged(nameof(SideChatQuotedPreview));
        OnPropertyChanged(nameof(SideChatQuotedHeaderText));
        SendSideChatCommand?.RaiseCanExecuteChanged();
    }

    private void OnActiveSideChatThreadPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(SideChatThreadViewModel.IsBusy))
        {
            OnPropertyChanged(nameof(IsSideChatBusy));
            SendSideChatCommand?.RaiseCanExecuteChanged();
            SendSideChatQuickPromptCommand?.RaiseCanExecuteChanged();
            CancelSideChatCommand?.RaiseCanExecuteChanged();
        }
        else if (e.PropertyName == nameof(SideChatThreadViewModel.StatusText))
        {
            OnPropertyChanged(nameof(SideChatStatusText));
        }
        else if (e.PropertyName == nameof(SideChatThreadViewModel.InputDraft))
        {
            OnPropertyChanged(nameof(SideChatInput));
            SendSideChatCommand?.RaiseCanExecuteChanged();
        }
    }

    private void NotifyAllActiveSideChatPropertiesChanged()
    {
        OnPropertyChanged(nameof(ActiveSideChatThread));
        OnPropertyChanged(nameof(SideChatMessages));
        OnPropertyChanged(nameof(SideChatQuotedItems));
        OnPropertyChanged(nameof(SideChatQuotedContext));
        OnPropertyChanged(nameof(HasSideChatQuotedContext));
        OnPropertyChanged(nameof(SideChatQuotedPreview));
        OnPropertyChanged(nameof(SideChatQuotedHeaderText));
        OnPropertyChanged(nameof(SideChatInput));
        OnPropertyChanged(nameof(IsSideChatBusy));
        OnPropertyChanged(nameof(SideChatStatusText));
        OnPropertyChanged(nameof(HasSideChatMessages));
        OnPropertyChanged(nameof(ShowSideChatEmptyState));
        SendSideChatCommand?.RaiseCanExecuteChanged();
        SendSideChatQuickPromptCommand?.RaiseCanExecuteChanged();
        CancelSideChatCommand?.RaiseCanExecuteChanged();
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

    private static void CancelSideChatThread(SideChatThreadViewModel? thread)
    {
        if (thread is null) return;
        try
        {
            thread.ActiveCts?.Cancel();
        }
        catch (ObjectDisposedException)
        {
        }
    }

    private async Task SendSideChatCoreAsync(string? overridePrompt)
    {
        var thread = _activeSideChatThread;
        if (thread.IsBusy)
        {
            return;
        }

        var rawQuestion = (overridePrompt ?? thread.InputDraft ?? string.Empty).Trim();
        var activeQuotes = thread.PendingQuotes
            .Select(q => q.FullText)
            .Where(q => !string.IsNullOrWhiteSpace(q))
            .ToList();

        if (string.IsNullOrWhiteSpace(rawQuestion))
        {
            if (activeQuotes.Count == 0)
            {
                return;
            }

            rawQuestion = activeQuotes.Count > 1
                ? "请用通俗易懂的方式逐一解释我叠加引用的这几段内容，并对比它们之间的工程关联与判断依据。"
                : "请用通俗易懂的方式详细解释这段内容是什么意思，涉及的工程概念和判断依据有哪些？";
        }

        if (overridePrompt is null)
        {
            thread.InputDraft = string.Empty;
        }

        if (thread.Title == $"追问 {thread.SequenceNumber}")
        {
            thread.Title = BuildSideChatThreadTitle(
                thread.SequenceNumber,
                activeQuotes.Count > 0 ? activeQuotes[0] : rawQuestion);
        }

        string displayUserText;
        if (activeQuotes.Count == 1)
        {
            displayUserText = $"> 引用：{BuildCompactQuotePreview(activeQuotes[0], 120)}\n\n{rawQuestion}";
        }
        else if (activeQuotes.Count > 1)
        {
            var quoteLines = activeQuotes.Select((q, idx) => $"> 引用 #{idx + 1}：{BuildCompactQuotePreview(q, 110)}");
            displayUserText = $"{string.Join("\n", quoteLines)}\n\n{rawQuestion}";
        }
        else
        {
            displayUserText = rawQuestion;
        }

        // Consume pending quotes into this turn so subsequent turns in the same thread stay crisp & uncluttered
        thread.PendingQuotes.Clear();

        thread.Messages.Add(new ChatMessage
        {
            IsUser = true,
            RoleDisplay = "您",
            Text = displayUserText
        });
        if (ReferenceEquals(thread, _activeSideChatThread))
        {
            SideChatScrollToBottomRequested?.Invoke();
        }

        var streamingReply = new ChatMessage
        {
            IsUser = false,
            RoleDisplay = "侧边答疑助手",
            Text = string.Empty
        };
        thread.Messages.Add(streamingReply);

        var cts = new CancellationTokenSource();
        thread.ActiveCts?.Dispose();
        thread.ActiveCts = cts;
        thread.IsBusy = true;
        thread.StatusText = "正在为您梳理通俗解释...";

        var streamBuf = new StringBuilder();
        var combinedQuotes = string.Join("\n---\n", activeQuotes);
        try
        {
            var systemPrompt = BuildSideChatSystemPrompt(activeQuotes);
            var userPrompt = BuildSideChatUserPrompt(thread, rawQuestion, activeQuotes);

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
                        if (ReferenceEquals(thread, _activeSideChatThread))
                        {
                            SideChatScrollToBottomRequested?.Invoke();
                        }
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
                $"{combinedQuotes}\n{rawQuestion}",
                finalReply,
                maxFigures: 1);

            streamingReply.Text = finalReply;
            streamingReply.ContextualFigures = contextualFigures;
            thread.StatusText = string.Empty;
            if (ReferenceEquals(thread, _activeSideChatThread))
            {
                SideChatScrollToBottomRequested?.Invoke();
            }
        }
        catch (OperationCanceledException)
        {
            var partial = streamBuf.ToString().Trim();
            streamingReply.Text = string.IsNullOrWhiteSpace(partial)
                ? "已停止本次侧边答疑。"
                : $"{partial}\n\n> *（已手动停止生成）*";
            streamingReply.IsFailureOrCancelled = true;
            thread.StatusText = "已停止";
        }
        catch (Exception ex)
        {
            streamingReply.Text = $"侧边答疑暂不可用：{ex.Message}\n\n提示：请检查右上角大模型在线状态与 API Key 配置，或将疑问引用回主对话。";
            streamingReply.IsFailureOrCancelled = true;
            thread.StatusText = "调用失败";
        }
        finally
        {
            thread.IsBusy = false;
            if (ReferenceEquals(thread.ActiveCts, cts))
            {
                thread.ActiveCts = null;
            }
            cts.Dispose();
            if (ReferenceEquals(thread, _activeSideChatThread))
            {
                SideChatScrollToBottomRequested?.Invoke();
            }
        }
    }

    private string BuildSideChatSystemPrompt(IReadOnlyList<string> pinnedQuotes)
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
        sb.AppendLine($"- 方案：{dash.ProjectName}（{dash.VersionTag}），车型 JC-GD-NG（U型32°斜桁架，总跨 18.896 m，两侧 7.348 m 悬臂，门架轨距 4.20 m）");
        sb.AppendLine($"- 额定载重：{five.RatedLiveLoadKg:0} kg（中部 50% + 左右悬臂端各 25%）");
        sb.AppendLine($"- 四部位用材：主桁架 {five.TrussMaterialCode} · 门架 {five.PortalMaterialCode} · 护栏 {five.GuardrailMaterialCode} · 走道板 {five.EffectivePlateMaterialCode}");
        sb.AppendLine($"- 主弦截面：上弦杆 {dash.UpperChord.SpecText}，下弦杆 {dash.LowerChord.SpecText}");
        if (pinnedQuotes.Count == 1)
        {
            sb.AppendLine();
            sb.AppendLine("【用户当前划词引用并看不懂的片段】");
            sb.AppendLine(pinnedQuotes[0]);
        }
        else if (pinnedQuotes.Count > 1)
        {
            sb.AppendLine();
            sb.AppendLine($"【用户叠加引用的 {pinnedQuotes.Count} 段片段（请结合全部片段对照解答）】");
            for (int i = 0; i < pinnedQuotes.Count; i++)
            {
                sb.AppendLine($"[引用 #{i + 1}] {pinnedQuotes[i]}");
            }
        }

        return sb.ToString();
    }

    private static string BuildSideChatUserPrompt(
        SideChatThreadViewModel thread,
        string currentQuestion,
        IReadOnlyList<string> pinnedQuotes)
    {
        var sb = new StringBuilder();
        // Include up to 6 prior completed messages from this thread (excluding the just-added user + empty assistant bubbles)
        var history = thread.Messages
            .Take(Math.Max(0, thread.Messages.Count - 2))
            .Where(m => !string.IsNullOrWhiteSpace(m.Text) && !m.IsFailureReply)
            .TakeLast(6)
            .ToList();

        if (history.Count > 0)
        {
            sb.AppendLine("【本侧边追问标签的前文对话】");
            foreach (var h in history)
            {
                var role = h.IsUser ? "用户" : "助手";
                var text = h.Text.Length > 450 ? h.Text[..450] + "…" : h.Text;
                sb.AppendLine($"{role}：{text}");
            }
            sb.AppendLine();
        }

        if (pinnedQuotes.Count == 1)
        {
            sb.AppendLine($"针对上述引用片段，用户追问：{currentQuestion}");
        }
        else if (pinnedQuotes.Count > 1)
        {
            sb.AppendLine($"针对上述叠加引用的 {pinnedQuotes.Count} 段片段，用户追问：{currentQuestion}");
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
