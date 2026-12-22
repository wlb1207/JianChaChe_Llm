using System.Diagnostics.Tracing;
using Microsoft.Data.Sqlite;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Knowledge;
using LlmWpfPrototype.Services.Rag;

internal static class Wave4BKnowledgeChecks
{
    private static void Require(bool ok, string id)
    {
        if (!ok) throw new InvalidOperationException("Wave 4B KB " + id);
    }

    private sealed class Meter : EventListener
    {
        public int Requests;
        public int HeadersSent;
        public int Connections;
        protected override void OnEventSourceCreated(EventSource source)
        {
            if (source.Name is "System.Net.Http" or "System.Net.Sockets" or "System.Net.NameResolution")
                EnableEvents(source, EventLevel.Informational);
        }
        protected override void OnEventWritten(EventWrittenEventArgs e)
        {
            if (e.EventName == "RequestStart") Interlocked.Increment(ref Requests);
            if (e.EventName == "RequestHeadersStart") Interlocked.Increment(ref HeadersSent);
            if (e.EventName is "ConnectStart" or "ResolutionStart" or "ConnectionEstablished")
                Interlocked.Increment(ref Connections);
        }
    }

    private sealed class FakeWeb : IWebKnowledgeFallbackService
    {
        public List<string> Queries { get; } = [];
        public Func<string, WebKnowledgeSearchResult> Reply { get; set; } = q =>
            new(true, q, "memory", [
                new("公开说明", "https://example.org/info", "仅供参考", "forged.invalid"),
                new("丢弃", "http://example.org/", "明文", "example.org"),
                new("丢弃", "https://127.0.0.1/", "本机", "127.0.0.1"),
                new("丢弃", "https://a@private.example/", "用户信息", "private.example")], null);
        public Task<WebKnowledgeSearchResult> SearchAsync(string query, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Queries.Add(query);
            return Task.FromResult(Reply(query));
        }
    }

    private sealed class MemoryHandler(Func<HttpRequestMessage, HttpResponseMessage> reply) : HttpMessageHandler
    {
        public List<Uri> Requests { get; } = [];
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            Require(request.Method == HttpMethod.Get && request.Headers.Authorization is null &&
                !request.Headers.Contains("Cookie") && request.RequestUri?.Scheme == "https", "4b.web.transport");
            Requests.Add(request.RequestUri!);
            return Task.FromResult(reply(request));
        }
    }

    private sealed class StalledHandler : HttpMessageHandler
    {
        public int Requests;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Interlocked.Increment(ref Requests);
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
            throw new InvalidOperationException("Unreachable");
        }
    }

    private static HttpResponseMessage Json(string body) => new(HttpStatusCode.OK) { Content = new StringContent(body) };
    private static LocalKnowledgeSearchResponse Miss(string _) => new("", "", [], false);

    private static void CheckCachedEvidence()
    {
        // Populate only the loader's private memory index. Never change a deployed index.
        var loader = (KnowledgeBaseLoader)Activator.CreateInstance(typeof(KnowledgeBaseLoader),
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance, null,
            [AppContext.BaseDirectory], null)!;
        var search = new LocalKnowledgeSearchService(loader);
        const string query = "GB 4053.2 钢斜梯扶手集中载荷";
        var hit = search.Search(query).Hits.First(h => h.ChunkId == "gb_4053_2_2009-rule-0003");
        var cache = loader.LoadIndexOrEmpty();
        cache.Chunks.Single(ch => ch.Id == hit.ChunkId).Text += " altered in memory";
        loader.SaveIndex(cache);
        var result = search.Search(query);
        Require(result.HasError && result.Hits.Count == 0, "4b.cache.modified-text");
    }

    private static void CheckCaseIsolation()
    {
        var path = Path.GetTempFileName();
        try
        {
            using (var db = new SqliteConnection(new SqliteConnectionStringBuilder
                { DataSource = path, Pooling = false }.ToString()))
            {
                db.Open();
                using var command = db.CreateCommand();
                command.CommandText = """
                    CREATE TABLE design_cases (id INTEGER PRIMARY KEY, case_code TEXT, gates_passed_count INT,
                        title TEXT, scene_tags TEXT, release_tag TEXT, notes TEXT, is_official_release INT);
                    INSERT INTO design_cases VALUES
                    (1, 'KB_ALLOWED_4B', 6, '', '', '', '', 1),
                    (2, ' bi_asym_a1_V1 ', 6, '', '', '', '', 1),
                    (3, 'KB_ISOLATED_4B', 6, '', '', '', 'Quarantined', 1),
                    (4, 'KB_DRAFT_4B', 6, '', '', '', '', 0);
                    """;
                command.ExecuteNonQuery();
            }
            var service = new UnifiedEngineeringKnowledgeService(databasePath: path);
            var hits = service.Query("KB_ALLOWED_4B BI_Asym_A1_v1 KB_ISOLATED_4B KB_DRAFT_4B", ["cases"]).Hits;
            Require(hits.Count == 1 && hits[0].SourceId == "design_cases#KB_ALLOWED_4B", "4b.sqlite.quarantine");
        }
        finally { File.Delete(path); }
    }

    public static async Task RunAsync()
    {
        using var meter = new Meter();
        var search = LocalKnowledgeSearchService.CreateForApplication();
        var engine = new UnifiedEngineeringKnowledgeService(includeUserData: false);
        var inventory = engine.Inventory();
        Require(inventory.Keys.SequenceEqual(UnifiedEngineeringKnowledgeService.StoreIds) &&
            inventory["standards"].Length == 54 && inventory["functional_modules"].Length >= 12 &&
            inventory["simulation_knowledge"].Length >= 12 && inventory["cases"].All(h =>
                !h.SourceId.Contains("legacy") && !h.Snippet.Contains("QUARANTINED")), "4b.inventory.six");
        CheckCaseIsolation();
        CheckCachedEvidence();
        foreach (var (query, expected, marker) in new[]
        {
            ("GB 4053.2-2009 钢斜梯倾角与踏步宽", "gb_4053_2_2009-rule-0001", "550 ≤ g + 2r ≤ 700"),
            ("踏板防滑突缘与防踩空重叠", "gb_4053_2_2009-rule-0002", "10–35 mm"),
            ("GB 4053.2 钢斜梯扶手高度与集中载荷", "gb_4053_2_2009-rule-0003", "890 N"),
            ("工程制图图幅和线型", "gb_t_drawing_spec-rule-0001", "A1"),
            ("剖视图 A-A B-B 组合断面", "gb_t_drawing_spec-rule-0002", "A-A"),
            ("S01 功能基准和尺寸链", "gb_t_drawing_spec-rule-0003", "S01")
        })
        {
            var reply = search.Search(query);
            Require(!reply.HasError && reply.Hits.Any(h => h.ChunkId == expected && h.FullText.Contains(marker)),
                "4b.search." + expected + " " + reply.Status);
            Require(AutomaticKnowledgeChatService.Plan(query, []).NeedsEvidence, "4b.engineering." + expected);
        }

        const string question = "GB/T 999999-2099 的火星磁流体规范如何定义？";
        var miss = engine.Query(question);
        Require(miss.HitCount == 0 && miss.UnavailableStores.Count == 0, "4b.miss.unified");
        var model = new FakeLlm();
        var web = new FakeWeb();
        var prior = Environment.GetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK");
        try
        {
            // Within this scope every service has either no provider or a pure memory transport.
            Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", null);
            var original = await new AutomaticKnowledgeChatService(Miss, model).AnswerAsync(question, []);
            var disabled = await new AutomaticKnowledgeChatService(Miss, model, miss, web).AnswerAsync(question, []);
            Require(original.Answer.Contains("构件") && original.Answer.Contains("使用工况") &&
                original.Answer == disabled.Answer && original.CitationStatus == disabled.CitationStatus &&
                web.Queries.Count == 0 && !disabled.ModelInvoked, "4b.web.default-off");
            var local = await new AutomaticKnowledgeChatService(search.Search, model, webFallback: web, enableWebFallback: true)
                .AnswerAsync("GB 4053.2-2009 钢斜梯扶手集中载荷和挠度", []);
            Require(local.Sources.Any(s => s.Source.ChunkId.EndsWith("0003")) && local.Answer.Contains("890 N") &&
                local.KnowledgeSourceKind == "LocalVerified" && local.KnowledgeSourceBadge == "本地已校验知识库" &&
                local.WebSources.Count == 0 && !local.ModelInvoked && web.Queries.Count == 0, "4b.web.local-standard");
            var direct = await new LocalKnowledgeChatService(search, model).AnswerAsync("GB 4053.2 踏板防滑突缘与重叠");
            Require(direct.KnowledgeSourceKind == KnowledgeOrigin.Local && direct.Answer.Contains("10–35 mm") &&
                !direct.ModelInvoked && direct.CitedIds.Count > 0, "4b.local.direct-ladder");
            var modules = engine.Query("门架 H150 支座");
            var matched = await new AutomaticKnowledgeChatService(Miss, model, modules, web, true)
                .AnswerAsync("门架 H150 支座", []);
            Require(matched.KnowledgeSourceKind == KnowledgeOrigin.Local && matched.Answer.Contains("H150") &&
                web.Queries.Count == 0, "4b.web.local-module");
            var noSelected = new LocalKnowledgeHit(1, "无片段", "verified/test.md", "", "raw", 1, "正文", "");
            var unselected = await new AutomaticKnowledgeChatService(_ => new("", "", [noSelected], false), model, miss, web, true)
                .AnswerAsync(question, []);
            Require(unselected.Sources.Count == 0 && web.Queries.Count == 0, "4b.web.filtered-hit");
            await new AutomaticKnowledgeChatService(Miss, model, miss with { UnavailableStores = ["standards"] }, web, true)
                .AnswerAsync(question, []);
            Require(web.Queries.Count == 0, "4b.web.unavailable");
            var chat = new AutomaticKnowledgeChatService(Miss, model, miss, web, true);
            Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", "1");
            await chat.AnswerAsync(question, []);
            using var off = new MemoryHandler(_ => throw new InvalidOperationException("disabled transport invoked"));
            var offResult = await new WebKnowledgeFallbackService(off).SearchAsync(question);
            Require(!offResult.Success && web.Queries.Count == 0 && off.Requests.Count == 0, "4b.web.kill-switch");
            Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", null);
            // Exercise the same BM25 and six-store lookups as the interactive desktop, with a memory-only provider.
            var realSearch = new AutomaticKnowledgeChatService(search.Search, model, miss, web, true);
            var publicAnswer = await realSearch.AnswerAsync(question, []);
            Require(publicAnswer.KnowledgeSourceKind == KnowledgeOrigin.Web && !publicAnswer.ModelInvoked &&
                web.Queries.SequenceEqual(["GB/T 999999-2099 磁流体"]), "4b.web.desktop-miss " +
                string.Join(",", search.Search(question).Hits.Select(h => h.MatchedKeywords)));
            web.Queries.Clear();
            var privateQuery = question + @" E:\Private\三六重工v2\工单.sldasm \\server\lab\private.docx " +
                @"JC-GD-NG LlmWpfPrototype 项目名=内部甲 API_KEY=" + new string('z', 24) + " sk-" + new string('x', 24);
            var answer = await chat.AnswerAsync(privateQuery, []);
            Require(web.Queries.SequenceEqual(["GB/T 999999-2099 磁流体"]) &&
                answer.KnowledgeSourceKind == "WebFallbackUnverified" &&
                answer.KnowledgeSourceBadge == "联网检索补充 · 待工程师复核" &&
                answer.WebSources.Count == 1 && answer.WebSources[0].Domain == "example.org" &&
                answer.Answer.Contains("https://example.org/info") && answer.Answer.Contains(KnowledgeOrigin.WebNotice) &&
                answer.Sources.Count == 0 && !answer.ModelInvoked && answer.AnswerProvenance is null, "4b.web.clean-and-label");
            var message = new ChatMessage { RoleDisplay = "AI", SourceKind = "LocalEngine", Text = answer.Answer,
                KnowledgeSourceKind = answer.KnowledgeSourceKind, KnowledgeSourceBadge = answer.KnowledgeSourceBadge,
                WebSources = answer.WebSources };
            var persisted = JsonSerializer.Serialize(PersistedChatMessage.FromRuntimeChatMessage(message));
            var restored = JsonSerializer.Deserialize<PersistedChatMessage>(persisted)!.ToRuntimeChatMessage();
            Require(restored.HasKnowledgeSourceBadge && restored.KnowledgeSourceBadge == answer.KnowledgeSourceBadge &&
                restored.WebSources.SequenceEqual(answer.WebSources) && restored.SourceKind == "LocalEngine" &&
                !JsonSerializer.Deserialize<PersistedChatMessage>("{}")!.ToRuntimeChatMessage().HasKnowledgeSourceBadge,
                "4b.web.persist");
            foreach (var failure in new Func<string, WebKnowledgeSearchResult>[] {
                q => new(false, q, "memory", [], "provider-internal-error"),
                q => new(true, q, "memory", [], null),
                q => new(true, q, "memory", [new("a", "http://unsafe.example", "b", "c")], null),
                _ => throw new HttpRequestException(), _ => throw new TimeoutException(), _ => throw new TaskCanceledException() })
            {
                web.Reply = failure;
                var failed = await chat.AnswerAsync(question, []);
                Require(failed.Answer == original.Answer && failed.WebSources.Count == 0 &&
                    failed.KnowledgeSourceBadge == "" && !failed.ModelInvoked, "4b.web.conservative");
            }
            using var cts = new CancellationTokenSource();
            cts.Cancel();
            try { await chat.AnswerAsync(question, [], cts.Token); throw new InvalidOperationException("ignored cancellation"); }
            catch (OperationCanceledException) { }
            Require(model.KnowledgeRequests.Count == 0 && model.DesignRequests.Count == 0, "4b.web.no-model");

            using var memory = new MemoryHandler(r => r.RequestUri!.Host == "api.duckduckgo.com"
                ? Json("""{"Heading":"不可信","AbstractText":"不可信","AbstractURL":"http://bad.example"}""")
                : Json("""{"query":{"search":[{"title":"磁流体","snippet":"<span>公开</span>资料 &amp; 来源"}]}}"""));
            var result = await new WebKnowledgeFallbackService(memory).SearchAsync(privateQuery);
            Require(result.Success && memory.Requests.Select(u => u.Host).SequenceEqual(
                    ["www.bing.com", "api.openalex.org", "api.duckduckgo.com", "zh.wikipedia.org"]) &&
                memory.Requests.All(u => u.Query.TrimStart('?').Split('&')
                    .Any(p => Uri.UnescapeDataString(p).Split('=', 2) is ["q" or "search" or "srsearch", "GB/T 999999-2099 磁流体"])) &&
                result.Hits.Single() is { Domain: "zh.wikipedia.org", Snippet: "公开 资料 & 来源" }, "4b.web.wiki");
            using var duck = new MemoryHandler(_ => Json("""
                {"Heading":"公开资料","AbstractText":"来源摘要","AbstractURL":"https://example.org/a",
                 "RelatedTopics":[{"Text":"主题 - 第二项","FirstURL":"https://example.org/b"}]}
                """));
            var provider = new WebKnowledgeFallbackService(duck);
            var first = await provider.SearchAsync("气凝胶隔热规范");
            var withheld = await provider.SearchAsync(@"E:\私有\焊接.docx API_KEY=hidden 代号=测试");
            Require(first.Success && first.Provider == "DuckDuckGo" && first.Hits.Count == 2 &&
                duck.Requests.Select(u => u.Host).SequenceEqual(["www.bing.com", "api.openalex.org", "api.duckduckgo.com"]) &&
                !withheld.Success &&
                withheld.Query == "", "4b.web.duck-and-private-only");
            foreach (var input in new[] {
                @"气凝胶，项目名称：桥梁 GB 12345 高强钢",
                @"气凝胶；E:\Internal Folder\GB 12345-2020 焊缝秘密.docx",
                @"气凝胶，\\files\Drawings\涡振 ISO 9999.pdf",
                "气凝胶，访问密钥 = GB 12345 传热",
                "气凝胶，file:///D:/断裂项目/GB 1234-2023",
                "气凝胶，https://example.org/钢板/焊接/GB 1234",
                "气凝胶；project name = 桥梁液压"
            })
                Require(WebKnowledgeFallbackService.SanitizeQuery(input) == "气凝胶", "4b.web.private-field");
            using var invalid = new MemoryHandler(_ => Json(new string('x', 256 * 1024 + 1)));
            Require(!(await new WebKnowledgeFallbackService(invalid).SearchAsync(question)).Success,
                "4b.web.body-limit");
            using var stalled = new StalledHandler();
            var timer = System.Diagnostics.Stopwatch.StartNew();
            var timeout = await new WebKnowledgeFallbackService(stalled).SearchAsync(question);
            timer.Stop();
            Require(!timeout.Success && timeout.Hits.Count == 0 && stalled.Requests == 2 &&
                timer.Elapsed.TotalSeconds is >= 7.5 and < 9, "4b.web.shared-deadline");
            // HttpMessageInvoker raises RequestStart even for a custom in-process handler.
            // Every envelope must be accounted for; no DNS, connection or wire headers.
            var captured = memory.Requests.Count + duck.Requests.Count + invalid.Requests.Count + stalled.Requests;
            Require(meter.Requests == captured && meter.Connections == 0 && meter.HeadersSent == 0,
                $"4b.web.http-zero envelopes={meter.Requests}/{captured} connections={meter.Connections} wire={meter.HeadersSent}");
        }
        finally { Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", prior); }

        Console.WriteLine($"PASS 4B-KB 9 packs / 54 rules, six stores, provenance, privacy, local-before-web, memory handlers={meter.Requests}, connections={meter.Connections}, http={meter.HeadersSent}");
    }
}
