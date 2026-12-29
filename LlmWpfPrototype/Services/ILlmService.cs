using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services;

public sealed record LlmConnectionTestResult(
    bool Succeeded,
    string ApiBaseUrl,
    string ModelName,
    bool ApiKeyExists,
    int? StatusCode,
    long? ElapsedMilliseconds,
    string? ResponseId,
    string? ResponseObject,
    string? ResponseModel,
    int? UsagePromptTokens,
    int? UsageCompletionTokens,
    int? UsageTotalTokens,
    string? FinishReason,
    string RawAssistantContentPreview,
    string RawResponsePreview,
    string? ErrorResponsePreview,
    string? ExceptionType,
    string? ExceptionMessage,
    string? InnerExceptionMessage);

public sealed class LlmResponseParseException : InvalidOperationException
{
    public LlmResponseParseException(string message, string rawResponsePreview, Exception? innerException = null)
        : base(message, innerException)
    {
        RawResponsePreview = rawResponsePreview;
    }

    public string RawResponsePreview { get; }
}

public sealed record LlmChatRequestOptions(
    bool ReplyOnlyMode = false,
    string? IntentLabel = null,
    bool AllowApdlLauncherAction = false,
    string? RuntimeContextSummary = null,
    IReadOnlyList<LlmImagePayload>? UserImages = null,
    Action<string>? OnStreamingDelta = null)
{
    internal string? ModelId { get; init; }
    public IReadOnlyList<Knowledge.WebKnowledgeHit> WebSources { get; init; } = [];
}

public interface ILlmService
{
    event Action<string>? DiagnosticLogEmitted;

    bool IsLiveLlmAvailable { get; }

    Task<string> ParseDesignRequirementAsync(
        string userInput,
        IReadOnlyList<ConversationMessage>? conversationHistory = null,
        LlmChatRequestOptions? requestOptions = null,
        CancellationToken cancellationToken = default);

    Task<string> CompleteAgentPromptAsync(
        string systemPrompt,
        string userPrompt,
        IReadOnlyList<LlmImagePayload>? images = null,
        Action<string>? onStreamingDelta = null,
        CancellationToken cancellationToken = default);

    // Audit wrappers predating streaming implement only this overload.
    Task<string> AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken);

    async Task<string> AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken = default,
        Action<string>? onStreamingDelta = null)
    {
        var answer = await AnswerFromLocalKnowledgeAsync(evidencePrompt, cancellationToken);
        onStreamingDelta?.Invoke(answer);
        return answer;
    }

    Task<LlmConnectionTestResult> TestConnectionAsync(string userInput, CancellationToken cancellationToken = default);
}
