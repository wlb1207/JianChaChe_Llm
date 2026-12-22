using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace LlmWpfPrototype.Services.Knowledge;

/// <summary>Only query fixed public endpoints. Article URLs are never fetched by the search service.</summary>
public sealed class WebKnowledgeFallbackService : IWebKnowledgeFallbackService
{
    private const int BodyLimit = 256 * 1024;
    internal const string NewsDigest = "中国 热点 经济 科技 交通 新闻";
    private const string BingNewsEndpoint = "https://www.bing.com/news/search?q=";
    private static readonly TimeSpan Deadline = TimeSpan.FromSeconds(8);
    private static readonly HttpMessageInvoker PublicTransport = new(new SocketsHttpHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        UseProxy = true,
        Proxy = WebRequest.DefaultWebProxy,
        AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate,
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

    // Public topics can be arbitrary text. Drop entire private fields, including spaces,
    // before splitting terms. Normalize full-width punctuation and remove invisible separators first.
    private static readonly Regex GeneralPrivateField = new(
        @"(?i)(?:项目(?:名称|名字|编号|标识|编码|代号|名|ID|号)?|工程(?:编号|代号|名称|名|ID)|客户|工单|文件名?|路径|邮箱|电子邮件|手机(?:号)?|电话|" +
        @"project(?:[\s_-]*(?:name|id|number|code))?|client|customer|e-?mail|phone|file[\s_-]*name|path|" +
        @"api[\s_-]*key|authorization|bearer|(?:access|refresh|auth|id)?[\s_-]*token|secret|password|pwd|access[\s_-]*key|密钥|口令|令牌|密码)" +
        @"[ ""'“”]*(?:[:=是为#]|\s)+[^\r\n,，;；。！？!?]*",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    private static readonly Regex PrivateIdentifier = new(
        @"(?i)(?:项目(?:名称|名字|编号|标识|编码|代号|名|ID|号)|工程(?:编号|代号|名称|名|ID)|密钥|口令|令牌|密码)[^\r\n,，;；。！？!?]*|" +
        @"检查车设计方案\s*[\d一二三四五六七八九十]+|(?:proj(?:ect)?|JC-GD-NG)[_-][a-z0-9_-]+|JC-GD-NG|LlmWpfPrototype|" +
        @"(?:[a-z]:[\\/]|[\\/]{2}|file:|https?://|(?:^|[\s,，;；。！？!?""'“(])(?:\.{1,2}|~)?[\\/])[^\r\n,，;；。！？!?]*|" +
        @"[\w.+-]+@[\w.-]+|[a-z0-9_-]{20,}|\+?\d[\d -]{9,}\d|[a-z0-9_-]+\s*[:=]\s*\S+",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    public static string SanitizeGeneralWebQuery(string? question)
    {
        if (string.IsNullOrWhiteSpace(question) || question.Length > 2000) return "";
        try
        {
            var normalized = Uri.UnescapeDataString(question).Normalize(NormalizationForm.FormKC);
            var clean = Regex.Replace(normalized, @"\p{Cf}", "");
            clean = GeneralPrivateField.Replace(clean, " ");
            clean = PrivateIdentifier.Replace(clean, " ");
            // NFKC folds field delimiters. Preserve their boundaries for the existing filename filter.
            clean = clean.Replace(',', '，').Replace(';', '；');
            clean = Sensitive.Replace(PrivateField.Replace(clean, " "), " ");
            clean = Regex.Replace(clean, @"[^\p{IsCJKUnifiedIdeographs}A-Za-z0-9+#%-]+", " ").Trim();
            clean = Regex.Replace(clean,
                @"^(?:(?:麻烦|请你?|帮我|给我|能否|能不能|可以|联网|上网|在线|在网上|搜(?:索|一下)?|查(?:询|一下)?|检索|找一下|看一下|看看|一下)\s*)+", "",
                RegexOptions.NonBacktracking);
            clean = Regex.Replace(clean, @"(?:有哪些呢|有哪些|有什么|是什么|吗|呢|吧|谢谢)$", "").Trim();
            if (Regex.IsMatch(clean, @"^(?:今天|今日)(?:都)?发生(?:了?什么(?:大事)?|了?哪些大事)?$")) return NewsDigest;
            if (Regex.IsMatch(clean,
                @"^(?:(?:今日|今天|本日|最新|最近|当前|实时|国内|中国|热点|热门|头条|发生了什么|的|都有|有|哪些|什么|新闻|资讯|要闻)\s*)+$") &&
                Regex.IsMatch(clean, "新闻|资讯|头条|要闻|热点|发生了什么"))
                return NewsDigest;
            return clean.Length > 128 ? clean[..128].TrimEnd() : clean;
        }
        catch (ArgumentException) { return ""; }
    }

    public Task<WebKnowledgeSearchResult> SearchAsync(string query, CancellationToken cancellationToken = default) =>
        SearchCoreAsync(query, general: false, cancellationToken);

    public Task<WebKnowledgeSearchResult> SearchGeneralAsync(string query, CancellationToken cancellationToken = default) =>
        SearchCoreAsync(query, general: true, cancellationToken);

    private async Task<WebKnowledgeSearchResult> SearchCoreAsync(string query, bool general, CancellationToken cancellationToken)
    {
        if (IsDisabled) return new(false, "", "", [], "联网检索已禁用。");
        cancellationToken.ThrowIfCancellationRequested();
        var terms = general ? SanitizeGeneralWebQuery(query) : SanitizeQuery(query);
        if (terms.Length == 0) return new(false, "", "", [], general
            ? "缺少可公开检索的关键词。" : "缺少可公开检索的工程关键词。");

        using var budget = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        budget.CancelAfter(Deadline);
        // Bing sometimes returns a single old item for the combined query. For a daily
        // digest, retry narrower public topics within the same deadline. A paper or an
        // undated encyclopedia entry cannot stand in for today's news.
        if (general && terms == NewsDigest)
        {
            var today = DateTime.Now.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
            var headlines = new List<WebKnowledgeHit>();
            foreach (var topic in new[] { terms, "中国 经济 科技 新闻", "中国 交通 新闻", "中国 新闻" })
            {
                if (IsDisabled || budget.IsCancellationRequested) break;
                var items = await TryFetchAsync("Bing News", BingNewsUrl(topic), budget.Token).ConfigureAwait(false);
                cancellationToken.ThrowIfCancellationRequested();
                headlines.AddRange(items.Where(h => h.Published == today));
                if (headlines.DistinctBy(h => h.Url).Count() >= 5) break;
            }
            cancellationToken.ThrowIfCancellationRequested();
            var hits = FilterHits(headlines);
            if (!IsDisabled && hits.Count > 0) return new(true, terms, "Bing News", hits, null);
            return new(false, terms, "", [], "未找到可核对发布日期的当日新闻。");
        }

        var encoded = Uri.EscapeDataString(terms);
        var providers = new[]
        {
            ("Bing News", BingNewsUrl(terms)),
            ("OpenAlex", "https://api.openalex.org/works?search=" + encoded + "&per-page=5&select=title,publication_year,doi,primary_location"),
            ("DuckDuckGo", "https://api.duckduckgo.com/?format=json&no_html=1&no_redirect=1&skip_disambig=1&q=" + encoded),
            ("中文维基百科", "https://zh.wikipedia.org/w/api.php?action=query&format=json&list=search&srlimit=5&srprop=snippet&srsearch=" + encoded)
        };
        foreach (var (name, url) in providers)
        {
            if (IsDisabled || budget.IsCancellationRequested) break;
            var hits = await TryFetchAsync(name, url, budget.Token).ConfigureAwait(false);
            cancellationToken.ThrowIfCancellationRequested();
            if (!budget.IsCancellationRequested && !IsDisabled && hits.Count > 0)
                return new(true, terms, name, general ? hits : hits.Take(3).ToArray(), null);
        }
        cancellationToken.ThrowIfCancellationRequested();
        return new(false, terms, "", [], "联网检索超时、不可用或未找到可核对的公开来源。");
    }

    private static string BingNewsUrl(string terms) => BingNewsEndpoint + Uri.EscapeDataString(terms) + "&format=rss";

    private async Task<IReadOnlyList<WebKnowledgeHit>> TryFetchAsync(string name, string url, CancellationToken budget)
    {
        if (IsDisabled || budget.IsCancellationRequested) return [];
        using var attempt = CancellationTokenSource.CreateLinkedTokenSource(budget);
        if (name is "Bing News" or "OpenAlex") attempt.CancelAfter(TimeSpan.FromSeconds(4));
        else if (name == "DuckDuckGo") attempt.CancelAfter(TimeSpan.FromSeconds(2));
        try
        {
            return await FetchAsync(name, url, attempt.Token).WaitAsync(attempt.Token).ConfigureAwait(false);
        }
        catch (Exception ex) when (ex is OperationCanceledException or HttpRequestException or IOException or
            JsonException or XmlException or InvalidOperationException or ArgumentException or FormatException or TimeoutException)
        {
            // The caller checks its own cancellation token. Never echo provider errors or bodies.
            return [];
        }
    }

    private async Task<IReadOnlyList<WebKnowledgeHit>> FetchAsync(string provider, string url, CancellationToken token)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, url);
        request.Headers.UserAgent.ParseAdd("EngineeringKnowledgeLookup/1.0");
        request.Headers.Accept.ParseAdd(provider == "Bing News" ? "application/rss+xml, application/xml" : "application/json");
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
        if (provider == "Bing News") return FilterHits(BingNews(buffer, size)
            .OrderByDescending(hit => hit.Published, StringComparer.Ordinal));
        using var document = JsonDocument.Parse(buffer.AsMemory(0, size), new() { MaxDepth = 16 });
        var root = document.RootElement;
        return FilterHits(provider switch
        {
            "OpenAlex" => OpenAlex(root),
            "DuckDuckGo" => DuckDuckGo(root),
            _ => Wikipedia(root)
        });
    }

    private static IEnumerable<WebKnowledgeHit> BingNews(byte[] buffer, int size)
    {
        using var stream = new MemoryStream(buffer, 0, size, writable: false);
        using var reader = XmlReader.Create(stream, new XmlReaderSettings
        {
            DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null, MaxCharactersInDocument = BodyLimit
        });
        var feed = XDocument.Load(reader, LoadOptions.None);
        foreach (var item in feed.Descendants().Where(e => e.Name.LocalName == "item").Take(48))
        {
            string Value(string key) => item.Elements().FirstOrDefault(e => e.Name.LocalName == key)?.Value.Trim() ?? "";
            var link = Value("link");
            if (Uri.TryCreate(link, UriKind.Absolute, out var uri) &&
                (uri.IdnHost.Equals("bing.com", StringComparison.OrdinalIgnoreCase) ||
                 uri.IdnHost.EndsWith(".bing.com", StringComparison.OrdinalIgnoreCase)))
            {
                var target = uri.Query.TrimStart('?').Split('&')
                    .FirstOrDefault(x => x.StartsWith("url=", StringComparison.OrdinalIgnoreCase));
                if (target is null) continue;
                link = WebUtility.UrlDecode(target[4..]);
            }
            var published = DateTimeOffset.TryParse(Value("pubDate"), CultureInfo.InvariantCulture,
                DateTimeStyles.AllowWhiteSpaces | DateTimeStyles.AssumeUniversal, out var date)
                ? date.ToLocalTime().ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) : "";
            yield return new(Value("title"), link, Value("description"), "") { Published = published };
        }
    }

    private static IEnumerable<WebKnowledgeHit> OpenAlex(JsonElement root)
    {
        if (!root.TryGetProperty("results", out var works) || works.ValueKind != JsonValueKind.Array) yield break;
        foreach (var work in works.EnumerateArray().Take(5))
        {
            if (work.ValueKind != JsonValueKind.Object) continue;
            var year = work.TryGetProperty("publication_year", out var y) && y.ValueKind == JsonValueKind.Number &&
                y.TryGetInt32(out var n) && n is >= 1000 and <= 9999 ? n.ToString(CultureInfo.InvariantCulture) : "";
            var url = Field(work, "doi");
            var journal = "";
            if (work.TryGetProperty("primary_location", out var location) && location.ValueKind == JsonValueKind.Object)
            {
                if (url.Length == 0) url = Field(location, "landing_page_url");
                if (location.TryGetProperty("source", out var source) && source.ValueKind == JsonValueKind.Object)
                    journal = Field(source, "display_name");
            }
            if (url.StartsWith("10.", StringComparison.Ordinal)) url = "https://doi.org/" + url;
            yield return new(Field(work, "title"), url,
                journal.Length == 0 ? "学术文献题录" : "学术文献题录 · " + journal, "") { Published = year };
        }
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

    // Apply the same trust boundary to an injected service as to all public providers.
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
                Regex.IsMatch(Uri.UnescapeDataString(uri.Query), @"[?&](?:api[_-]?key|token|access[_-]?token|authorization|password|secret)=",
                    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant) ||
                hits.Any(h => h.Url == uri.AbsoluteUri)) continue;
            var title = PlainText(hit.Title, 120);
            var snippet = PlainText(hit.Snippet, 300);
            if (title.Length == 0 || snippet.Length == 0) continue;
            var published = hit.Published is { Length: 4 or 10 } date &&
                DateTime.TryParseExact(date, ["yyyy-MM-dd", "yyyy"], CultureInfo.InvariantCulture,
                    DateTimeStyles.None, out _) ? date : "";
            hits.Add(new(title, uri.AbsoluteUri, snippet, uri.IdnHost) { Published = published });
            if (hits.Count == 5) break;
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
