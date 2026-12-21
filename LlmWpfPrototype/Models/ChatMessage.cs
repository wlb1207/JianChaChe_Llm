using System.ComponentModel;
using System.Runtime.CompilerServices;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.Models;

public sealed record ChatSuggestedAction(string Label, string Prompt, string Kind = "Sim");

public sealed class ChatMessage : INotifyPropertyChanged
{
    private string _text = string.Empty;
    private string _sourceBadgeText = string.Empty;
    private string _sourceKind = string.Empty;
    private bool _isFailureOrCancelled;
    private IReadOnlyList<ChatSuggestedAction> _suggestedActions = [];
    private IReadOnlyList<ChatImageAttachment> _attachedImages = [];
    private IReadOnlyList<LocalKnowledgeFigureItem> _contextualFigures = [];

    public event PropertyChangedEventHandler? PropertyChanged;

    private void OnPropertyChanged([CallerMemberName] string? propertyName = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    public bool IsUser { get; set; }

    public string RoleDisplay { get; set; } = string.Empty;

    public string SourceBadgeText
    {
        get => _sourceBadgeText;
        set
        {
            var next = value ?? string.Empty;
            if (string.Equals(_sourceBadgeText, next, StringComparison.Ordinal))
            {
                return;
            }

            _sourceBadgeText = next;
            OnPropertyChanged();
            OnPropertyChanged(nameof(HasSourceBadge));
        }
    }

    public string SourceKind
    {
        get => _sourceKind;
        set
        {
            var next = value ?? string.Empty;
            if (string.Equals(_sourceKind, next, StringComparison.Ordinal))
            {
                return;
            }

            _sourceKind = next;
            OnPropertyChanged();
        }
    }

    public string KnowledgeSourceKind { get; init; } = string.Empty;
    public string KnowledgeSourceBadge { get; init; } = string.Empty;
    public IReadOnlyList<WebKnowledgeHit> WebSources { get; init; } = [];
    public bool HasKnowledgeSourceBadge => !IsUser && !IsSystemWelcomeAnchor &&
        KnowledgeSourceKind is KnowledgeOrigin.Local or KnowledgeOrigin.Web &&
        !string.IsNullOrWhiteSpace(KnowledgeSourceBadge);

    public bool HasSourceBadge => !IsUser && !IsSystemWelcomeAnchor && !string.IsNullOrWhiteSpace(SourceBadgeText);

    public string Text
    {
        get => _text;
        set
        {
            var next = value ?? string.Empty;
            if (string.Equals(_text, next, StringComparison.Ordinal))
            {
                return;
            }

            _text = next;
            OnPropertyChanged();
            OnPropertyChanged(nameof(HasVisibleText));
            OnPropertyChanged(nameof(IsFailureReply));
        }
    }

    public bool IsLocalKnowledgeReply { get; set; }

    public bool IsSystemWelcomeAnchor { get; set; }

    public bool IsFailureOrCancelled
    {
        get => _isFailureOrCancelled;
        set
        {
            if (_isFailureOrCancelled == value)
            {
                return;
            }

            _isFailureOrCancelled = value;
            OnPropertyChanged();
            OnPropertyChanged(nameof(IsFailureReply));
        }
    }

    public bool IsFailureReply =>
        !IsUser && !IsSystemWelcomeAnchor && (IsFailureOrCancelled || IsRecognizedFailureText(Text));

    public bool CanShowBubbleActions => !IsSystemWelcomeAnchor;

    private static bool IsRecognizedFailureText(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return false;
        return text.Contains("智能理解结果解析失败", StringComparison.Ordinal) ||
               text.Contains("智能理解服务调用失败", StringComparison.Ordinal) ||
               text.Contains("已取消等待", StringComparison.Ordinal) ||
               text.Contains("已手动停止生成", StringComparison.Ordinal) ||
               text.Contains("调用失败", StringComparison.Ordinal) ||
               text.Contains("模型修改失败", StringComparison.Ordinal) ||
               text.Contains("5 域改模未完成", StringComparison.Ordinal) ||
               text.Contains("整车联动改模未完成", StringComparison.Ordinal) ||
               text.Contains("实算复核未完成", StringComparison.Ordinal) ||
               text.Contains("操作未完成", StringComparison.Ordinal);
    }

    public IReadOnlyList<LocalChatEvidence> LocalSources { get; set; } = [];

    public IReadOnlyList<ChatImageAttachment> AttachedImages
    {
        get => _attachedImages;
        set
        {
            _attachedImages = value ?? [];
            OnPropertyChanged();
            OnPropertyChanged(nameof(HasAttachedImages));
        }
    }

    public IReadOnlyList<ChatSuggestedAction> SuggestedActions
    {
        get => _suggestedActions;
        set
        {
            _suggestedActions = value ?? [];
            OnPropertyChanged();
            OnPropertyChanged(nameof(HasSuggestedActions));
        }
    }

    public bool HasAttachedImages => AttachedImages.Count > 0;

    public bool HasSuggestedActions => !IsUser && !IsSystemWelcomeAnchor && SuggestedActions.Count > 0;

    public bool HasVisibleText => !string.IsNullOrWhiteSpace(Text);

    public string LocalCitationStatus { get; set; } = string.Empty;

    public DateTime Timestamp { get; set; } = DateTime.Now;

    public string TimeDisplay => Timestamp.ToString("HH:mm");

    public IReadOnlyList<LocalKnowledgeFigureItem> ContextualFigures
    {
        get => _contextualFigures;
        set
        {
            _contextualFigures = value ?? [];
            OnPropertyChanged();
            OnPropertyChanged(nameof(DirectReplyFigures));
            OnPropertyChanged(nameof(HasDirectReplyFigures));
            OnPropertyChanged(nameof(ShowRegularContextualFigures));
            OnPropertyChanged(nameof(DirectReplyFiguresHeader));
        }
    }

    /// <summary>
    /// High-resolution vector engineering figures extracted from this turn's retrieved local sources
    /// and/or context-aware diagram advisor for ChatGPT replies, deduplicated against any figures
    /// already embedded inline inside <see cref="Text"/>.
    /// </summary>
    public IReadOnlyList<LocalKnowledgeFigureItem> DirectReplyFigures
    {
        get
        {
            if (LocalSources.Count == 0 && ContextualFigures.Count == 0)
            {
                return [];
            }

            var inlinePaths = LocalChatEvidence.ExtractFigures(Text, string.Empty, string.Empty)
                .Select(f => f.RelativeAssetPath)
                .ToHashSet(StringComparer.OrdinalIgnoreCase);

            var results = new List<LocalKnowledgeFigureItem>();
            var seen = new HashSet<string>(inlinePaths, StringComparer.OrdinalIgnoreCase);
            foreach (var fig in ContextualFigures)
            {
                if (!string.IsNullOrWhiteSpace(fig.RelativeAssetPath) && seen.Add(fig.RelativeAssetPath))
                {
                    results.Add(fig);
                }
            }

            foreach (var source in LocalSources)
            {
                foreach (var fig in source.Figures)
                {
                    if (seen.Add(fig.RelativeAssetPath))
                    {
                        results.Add(fig);
                    }
                }
            }

            return results;
        }
    }

    public bool HasDirectReplyFigures => DirectReplyFigures.Count > 0;

    /// <summary>
    /// True only for normal (non-RAG, non-user, non-error) AI replies that carry auto-matched engineering figures,
    /// preventing duplicate rendering with <see cref="Presentation.RagReplyView"/>.
    /// </summary>
    public bool ShowRegularContextualFigures =>
        !IsUser && !IsLocalKnowledgeReply && !IsSystemWelcomeAnchor && !IsFailureReply && DirectReplyFigures.Count > 0;

    public string DirectReplyFiguresHeader => DirectReplyFigures.Count > 0
        ? (IsLocalKnowledgeReply
            ? $"本轮关联高清规范附图（共 {DirectReplyFigures.Count} 张 · 点击图片可放大缩放）"
            : $"本轮配图辅助说明（共 {DirectReplyFigures.Count} 张 · 点击图片可放大缩放）")
        : string.Empty;
}
