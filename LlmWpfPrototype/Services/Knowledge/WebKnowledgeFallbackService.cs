using System.IO;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace LlmWpfPrototype.Services.Knowledge;

/// <summary>Search two public JSON endpoints. No generated conclusions, arbitrary URLs or credentials.</summary>
public sealed class WebKnowledgeFallbackService : IWebKnowledgeFallbackService
{
    private const int BodyLimit = 256 * 1024;
    private static readonly TimeSpan Deadline = TimeSpan.FromSeconds(8);
    private static readonly HttpMessageInvoker PublicTransport = new(new SocketsHttpHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        UseProxy = false,
        ActivityHeadersPropagator = null,
        ConnectTimeout = TimeSpan.FromSeconds(3),
        PooledConnectionLifetime = TimeSpan.FromMinutes(5)
    });
    private readonly HttpMessageInvoker _transport;

    // A supplied handler is owned by the caller. The production transport pools connections.
    public WebKnowledgeFallbackService(HttpMessageHandler? handler = null) =>
        _transport = handler is null ? PublicTransport : new HttpMessageInvoker(handler, disposeHandler: false);

    public static bool IsDisabled => Environment.GetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK") == "1";

    // Never send the redacted sentence itself. Reconstruct a small public search vocabulary.
    // A path or private field can contain spaces, including ordinary engineering
    // words and apparent standard numbers. Drop the whole field before tokenizing.
    private static readonly Regex PrivateField = new(
        @"(?i)(?:[a-z]:[\\/]|file:|\\\\|https?://|(?:项目(?:名称|名|编号)?|工程名(?:称)?|文件名?|路径|代号|客户|" +
        @"project(?:\s*name)?|api[\s_-]*key|authorization|bearer|token|secret|password|pwd|access[\s_-]*key|密钥|口令|密码)" +
        @"\s*(?:[:=]|是|为|\s))[^\r\n,，;；。！？!?]*",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    private static readonly Regex Sensitive = new(
        @"(?i)(?:\b(?:api[\s_-]*key|authorization|bearer|token|secret|password|pwd|access[\s_-]*key)|密钥|口令|密码)\s*[:=]?\s*(?:bearer\s+)?\S+" +
        @"|(?:sk-|gh[pousr]_|AKIA|eyJ)[a-z0-9._/-]+|(?:https?://|file:|[a-z]:|[\\/]|~[\\/]|\.\.?[\\/])\S*" +
        @"|[^\s，。；]+(?:\\|@)[^\s，。；]+|[^\s，。；]+\.[a-z][a-z0-9]{1,9}\b" +
        @"|(?:项目名?|工程名|文件名?|路径|代号|客户)\s*[:=]\s*\S+",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    private static readonly Regex Standard = new(
        @"(?<![a-z0-9_])(?<prefix>GB|JTG?|JGJ|JB|NB|YB|DB|ISO|EN|DIN|ASTM|AASHTO|IEC|ASME)\s*(?<type>T)?\s*" +
        @"(?<code>[A-Z]?[0-9]{2,6}(?:\.[0-9]{1,3})?(?:-(?:19|20)[0-9]{2})?)(?![a-z0-9_.-])",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static readonly Regex PublicTopics = new(
        "磁流体|气凝胶|超材料|复合材料|形状记忆合金|耐候钢|不锈钢|铝合金|钛合金|镁合金|高强钢|钢结构|混凝土|陶瓷|碳纤维|玄武岩纤维|玻璃纤维|" +
        "风洞试验|风致振动|涡激振动|涡振|风工程|气动弹性|颤振|浮力|动载|活载|荷载|载荷|抗震|隔震|减震|地震|阻尼|减振|振动|共振|模态|" +
        "桥梁|箱梁|悬索桥|斜拉桥|钢桥|铁路桥|拱桥|桥墩|支座|索鞍|吊索|钢丝绳|轴承|齿轮|液压|制动|滑移|螺栓|铆接|胶接|焊接|焊缝|钢管|" +
        "斜梯|踏步|扶手|护栏|制图|图幅|尺寸链|剖视图|钢板|桁架|应力|应变|挠度|强度|刚度|韧性|稳定性|屈曲|断裂|疲劳|蠕变|磨损|失稳|裂纹|" +
        "耐火|耐热|隔热|保温|热膨胀|热传导|传热|阻燃|防火|冻融|低温|高温|海洋|盐雾|腐蚀|防腐|涂层|防护等级|无损检测|超声波|检测方法|传感器|有限元|安全系数",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    public static string SanitizeQuery(string? question)
    {
        if (string.IsNullOrWhiteSpace(question) || question.Length > 2000) return "";
        string clean;
        try
        {
            var normalized = Regex.Replace(question.Normalize(NormalizationForm.FormKC),
                @"\b(GB|JT|JTG|JGJ|JB|NB|YB|DB)\s*/\s*T(?=\s*\d)", "$1T", RegexOptions.IgnoreCase);
            clean = Sensitive.Replace(PrivateField.Replace(normalized, " "), " ");
        }
        catch (ArgumentException) { return ""; }

        var codes = Standard.Matches(clean).Select(m => m.Groups["prefix"].Value.ToUpperInvariant() +
            (m.Groups["type"].Success ? "/T " : " ") + m.Groups["code"].Value.ToUpperInvariant());
        var topics = PublicTopics.Matches(clean).Select(m => m.Value);
        return string.Join(" ", codes.Distinct().Take(2).Concat(topics.Distinct().Take(6)));
    }

    public async Task<WebKnowledgeSearchResult> SearchAsync(string query, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (IsDisabled) return new(false, "", "", [], "联网检索已禁用。");
        var terms = SanitizeQuery(query);
        if (terms.Length == 0) return new(false, "", "", [], "缺少可公开检索的工程关键词。");

        using var budget = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        budget.CancelAfter(Deadline);
        var encoded = Uri.EscapeDataString(terms);
        var providers = new[]
        {
            ("DuckDuckGo", "https://api.duckduckgo.com/?format=json&no_html=1&no_redirect=1&skip_disambig=1&q=" + encoded),
            ("中文维基百科", "https://zh.wikipedia.org/w/api.php?action=query&format=json&list=search&srlimit=5&srprop=snippet&srsearch=" + encoded)
        };
        foreach (var (name, url) in providers)
        {
            if (IsDisabled || budget.IsCancellationRequested) break;
            using var attempt = CancellationTokenSource.CreateLinkedTokenSource(budget.Token);
            if (name == "DuckDuckGo") attempt.CancelAfter(TimeSpan.FromSeconds(4));
            try
            {
                var hits = await FetchAsync(name, url, attempt.Token).WaitAsync(attempt.Token).ConfigureAwait(false);
                cancellationToken.ThrowIfCancellationRequested();
                if (!budget.IsCancellationRequested && !IsDisabled && hits.Count > 0)
                    return new(true, terms, name, hits, null);
            }
            catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested) { }
            catch (Exception ex) when (ex is HttpRequestException or IOException or JsonException or
                InvalidOperationException or ArgumentException or TimeoutException or RegexMatchTimeoutException)
            {
                // Never echo transport exceptions, URLs or malformed response bodies.
            }
        }
        cancellationToken.ThrowIfCancellationRequested();
        return new(false, terms, "", [], "联网检索超时、不可用或未找到可核对的公开来源。");
    }

    private async Task<IReadOnlyList<WebKnowledgeHit>> FetchAsync(string provider, string url, CancellationToken token)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, url);
        request.Headers.UserAgent.ParseAdd("EngineeringKnowledgeLookup/1.0");
        request.Headers.Accept.ParseAdd("application/json");
        using var response = await _transport.SendAsync(request, token).ConfigureAwait(false);
        if (!response.IsSuccessStatusCode || response.Content.Headers.ContentLength > BodyLimit) return [];
        await using var stream = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
        var buffer = new byte[BodyLimit + 1];
        var size = 0;
        while (size < buffer.Length)
        {
            var read = await stream.ReadAsync(buffer.AsMemory(size), token).ConfigureAwait(false);
            if (read == 0) break;
            size += read;
        }
        if (size == 0 || size > BodyLimit) return [];
        using var document = JsonDocument.Parse(buffer.AsMemory(0, size), new() { MaxDepth = 16 });
        var root = document.RootElement;
        return FilterHits(provider == "DuckDuckGo" ? DuckDuckGo(root) : Wikipedia(root));
    }

    private static string Field(JsonElement element, string name) =>
        element.TryGetProperty(name, out var field) && field.ValueKind == JsonValueKind.String ? field.GetString()! : "";

    private static IEnumerable<WebKnowledgeHit> DuckDuckGo(JsonElement root)
    {
        var heading = Field(root, "Heading");
        var summary = Field(root, "AbstractText");
        yield return new(heading, Field(root, "AbstractURL"), summary.Length > 0 ? summary : Field(root, "Abstract"), "");
        foreach (var group in new[] { "Results", "RelatedTopics", "Topics" })
        {
            if (!root.TryGetProperty(group, out var items) || items.ValueKind != JsonValueKind.Array) continue;
            foreach (var item in items.EnumerateArray().Take(12))
            {
                if (item.TryGetProperty("Topics", out _))
                {
                    foreach (var hit in DuckDuckGo(item)) yield return hit;
                }
                else
                {
                    var text = Field(item, "Text");
                    yield return new(text.Split(" - ", 2)[0], Field(item, "FirstURL"), text, "");
                }
            }
        }
    }

    private static IEnumerable<WebKnowledgeHit> Wikipedia(JsonElement root)
    {
        if (!root.TryGetProperty("query", out var query) || !query.TryGetProperty("search", out var items)) yield break;
        foreach (var item in items.EnumerateArray().Take(5))
        {
            var title = Field(item, "title");
            if (title.Length is 0 or > 160) continue;
            var url = "https://zh.wikipedia.org/wiki/" + Uri.EscapeDataString(title.Replace(' ', '_'));
            yield return new(title, url, Field(item, "snippet"), "");
        }
    }

    // Apply the same trust boundary to an injected service as to either JSON provider.
    internal static IReadOnlyList<WebKnowledgeHit> FilterHits(IEnumerable<WebKnowledgeHit> candidates)
    {
        var hits = new List<WebKnowledgeHit>();
        foreach (var hit in candidates.Take(48))
        {
            if (hit is null || string.IsNullOrEmpty(hit.Url) || hit.Url.Length > 1024 ||
                !hit.Url.StartsWith("https://", StringComparison.OrdinalIgnoreCase) ||
                hit.Url.Any(c => char.IsControl(c) || char.IsWhiteSpace(c) || c is '\\' or '@' or '<' or '>' or '"' or '\u202e') ||
                !Uri.TryCreate(hit.Url, UriKind.Absolute, out var uri) || uri.Scheme != Uri.UriSchemeHttps ||
                !uri.IsDefaultPort || uri.UserInfo.Length != 0 || uri.IsLoopback || uri.HostNameType != UriHostNameType.Dns ||
                !uri.IdnHost.Contains('.') || Regex.IsMatch(uri.IdnHost, @"(?:\.local|\.lan|\.internal|\.localhost|\.)$", RegexOptions.IgnoreCase) ||
                hits.Any(h => h.Url == uri.AbsoluteUri)) continue;
            var title = PlainText(hit.Title, 120);
            var snippet = PlainText(hit.Snippet, 300);
            if (title.Length == 0 || snippet.Length == 0) continue;
            hits.Add(new(title, uri.AbsoluteUri, snippet, uri.IdnHost));
            if (hits.Count == 3) break;
        }
        return hits;
    }

    private static string PlainText(string? value, int limit)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length > 8192) return "";
        var text = Regex.Replace(WebUtility.HtmlDecode(value), @"<[^>]*>|https?://\S+|[\p{C}\[\]<>]", " ",
            RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);
        text = Regex.Replace(text, @"\s+", " ").Trim();
        return text.Length <= limit ? text : text[..limit] + "…";
    }
}
