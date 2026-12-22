namespace LlmWpfPrototype.Services.Knowledge;

public sealed record WebKnowledgeHit(string Title, string Url, string Snippet, string Domain)
{
    // An RSS publication date or an academic publication year. Missing dates stay unknown.
    public string Published { get; init; } = "";
}

public sealed record WebKnowledgeSearchResult(bool Success, string Query, string Provider,
    IReadOnlyList<WebKnowledgeHit> Hits, string? ErrorMessage);

public interface IWebKnowledgeFallbackService
{
    Task<WebKnowledgeSearchResult> SearchAsync(string query, CancellationToken cancellationToken = default);
}

public static class KnowledgeOrigin
{
    public const string Local = "LocalVerified";
    public const string Web = "WebFallbackUnverified";
    public const string LocalBadge = "本地已校验知识库";
    public const string WebBadge = "联网检索补充 · 待工程师复核";
    public const string WebNotice = "以上内容来自公开联网检索补充，仅供答疑参考，不能直接替代本地已校验国标条文、硬约束门控或 ANSYS 实算。";
}
