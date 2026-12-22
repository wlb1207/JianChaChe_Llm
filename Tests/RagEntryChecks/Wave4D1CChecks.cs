using System.IO;
using System.Net.Http;
using System.Net;
using System.Text.Json;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Knowledge;
using LlmWpfPrototype.Services.Project;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;
using LlmWpfPrototype.ViewModels;

internal static class Wave4D1CChecks
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException("Wave 4D-1C: " + message);
    }

    private static MethodInfo PrivateStatic(Type type, string name) =>
        type.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic)!;

    public static async Task RunAsync()
    {
        var greeting = PrivateStatic(typeof(MainViewModel), "IsGreetingIntent");
        bool IsGreeting(string input) => (bool)greeting.Invoke(null, [input])!;
        foreach (var word in new[] { "你好", "你好好", "你好呀", "你好啊", "您好", "您好呀", "HI", "Hello", "hey",
                                      "在吗", "在不在", "哈喽", "早上好", "下午好", "晚上好" })
            Check(IsGreeting("  " + word + "！？  "), "missing greeting " + word);
        Check(!IsGreeting("你好，计算应力") && !IsGreeting("hello 打开 APDL") && !IsGreeting("在吗，修改上弦杆"),
            "a greeting swallowed an action or an engineering question");

        var fake = new FakeLlm
        {
            AgentPromptHandler = (_, _, _, _) => throw new InvalidOperationException("Unexpected agent call"),
            KnowledgeAnswer = "应力描述材料内部单位面积上的内力。"
        };
        var chat = new AutomaticKnowledgeChatService(_ => new("ok", "", [], false), fake);
        foreach (var text in new[] { "什么是应力？", "什么是挠度？", "静力学是什么？" })
        {
            var deltas = new List<string>();
            var stages = new List<string>();
            var reply = await chat.AnswerAsync(text, [], onStreamingDelta: deltas.Add, onProgress: stages.Add);
            Check(reply.ModelInvoked && reply.Sources.Count == 0 && reply.CitationStatus.Length == 0 &&
                  !reply.Answer.Contains("本地未命中可引用的条文") && reply.Answer == fake.KnowledgeAnswer &&
                  deltas.Count == 2 && string.Concat(deltas) == reply.Answer &&
                  stages.Count == 2 && stages[0].StartsWith("①") && stages[1].StartsWith("②"), text);
        }
        var limit = await chat.AnswerAsync("本项目应力限值是多少，是否符合规范？", []);
        Check(limit.CitationStatus.Length > 0 && limit.Answer.Contains("本地未命中可引用的条文"), "missing compliance caveat");
        fake.KnowledgeAnswer = "不受支持的结论 [E77]。";
        var invalid = await chat.AnswerAsync("什么是应力？", []);
        Check(invalid.InvalidIds.Count > 0 && !invalid.Answer.Contains("E77") && !invalid.Answer.Contains("不受支持的结论"),
            "unsupported citations should replace the draft");

        fake.AgentPromptHandler = null;
        var offline = await chat.AnswerAsync("什么是应力？", []);
        Check(!offline.ModelInvoked && offline.CitationStatus.Length == 0 &&
              !offline.Answer.Contains("本地未命中可引用的条文"), "offline concept added a citation footer");

        var preview = PrivateStatic(typeof(MainViewModel), "StreamingPreviewText");
        foreach (var json in new[] { "\uFEFF  {", "```", "```js", " ```JSON\n{\"reply\":" })
            Check((string)preview.Invoke(null, [json])! == "", "stream leaked structured actions");
        Check((string)preview.Invoke(null, ["按上文，先比较刚度。"])! == "按上文，先比较刚度。", "missing follow-up preview");
        var reader = typeof(LlmService).GetMethod("ReadStreamingChatCompletionAsync", BindingFlags.NonPublic | BindingFlags.Instance)!;
        var service = new LlmService(new LlmOptions { Mode = "Mock" },
            new ParameterDictionaryService(new TrussChordSectionConfigService()));
        var chunks = new List<string>();
        using var response = new HttpResponseMessage
        {
            Content = new StringContent("data: {\"choices\":[{\"delta\":{\"content\":\"应\"}}]}\n\n" +
                "data: {\"choices\":[{\"delta\":{\"content\":\"力\"}}]}\n\ndata: [DONE]\n\n", Encoding.UTF8, "text/event-stream")
        };
        await (Task)reader.Invoke(service, [response, CancellationToken.None, (Action<string>)chunks.Add])!;
        Check(chunks.SequenceEqual(new[] { "应", "力" }), "SSE did not deliver separate deltas");
        Console.WriteLine("PASS Wave 4D-1C greetings, clean concepts, missing-clause guard, SSE deltas and split JSON suppression");

        var hint = PrivateStatic(typeof(SolidWorksService), "FlexNetTroubleshootingHint");
        string Hint(string state, string config) => (string)hint.Invoke(null, [state, config])!;
        Check(Hint("STATE : 1 STOPPED", "").Contains("(A100,72)") &&
              Hint("", "START_TYPE : 4 DISABLED").Contains("services.msc") &&
              Hint("STATE : 4 RUNNING", "START_TYPE : 3 DEMAND_START") == "" && Hint("", "") == "",
            "licensing diagnostic must require a positive read-only service state");
        Check(FiveDomainApdlVerificationService.TryParseVerificationRequest("实算并打开APDL界面", null, null, out var demo) &&
              demo is { AutoOpenAnsysGuiAfterSolve: true, ForceRecompute: true } &&
              !FiveDomainApdlVerificationService.RequestsGuiAfterSolve("如何实算并打开APDL界面？") &&
              !FiveDomainApdlVerificationService.RequestsGuiAfterSolve("不要实算并打开APDL界面"), "one-run GUI intent");
        foreach (var question in new[] { "如何实算并打开APDL界面？", "实算并打开 APDL 界面吗", "不要实算并打开APDL界面" })
            Check(!FiveDomainApdlVerificationService.TryParseVerificationRequest(question, null, null, out _),
                "solver started on a question or negation");
        var isDemo = PrivateStatic(typeof(FiveDomainApdlVerificationService), "IsSimpleSolveAndOpenCommand");
        Check((bool)isDemo.Invoke(null, ["实算并打开 APDL 界面"])! &&
              !(bool)isDemo.Invoke(null, ["提载至2吨，实算并打开APDL界面"])!, "demo bypassed a custom goal");
        VerifyDesignWarnings();
        VerifyRuntimeDeck();
        await VerifyConversationAsync();
        Console.WriteLine("PASS Wave 4D-1C read-only licensing hints, GUI intent, sealed deck, runtime stamps, 1:1 mesh, plot readback and tamper rejection");
    }

    private sealed class PublicFeed(Func<Uri, string> response) : HttpMessageHandler
    {
        public List<Uri> Requests { get; } = [];
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            Check(request.Headers.Authorization is null && !request.Headers.Contains("Cookie") &&
                  request.Method == HttpMethod.Get, "public transport leaked credentials");
            Requests.Add(request.RequestUri!);
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
                { Content = new StringContent(response(request.RequestUri!)) });
        }
    }

    private const string Rss = """
        <rss version="2.0"><channel>
          <item><title>航运 &amp; 港口</title><link>https://www.bing.com/news/apiclick.aspx?ref=1&amp;url=https%3A%2F%2Fnews.example.org%2Fports%3Fa%3D1%26b%3D2&amp;other=2</link>
            <description><![CDATA[<b>航运</b>动态 &amp; 资料]]></description><pubDate>Tue, 22 Dec 2026 07:00:00 GMT</pubDate></item>
          <item><title>重复</title><link>https://news.example.org/ports?a=1&amp;b=2</link><description>已收录</description></item>
          <item><title>应忽略</title><link>http://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2F127.0.0.1%2F</link><description>本机</description></item>
          <item><title>应忽略</title><link>file:///D:/test</link><description>本地文件</description></item>
        </channel></rss>
        """;

    private static async Task VerifyConversationAsync()
    {
        const string identity = "你好，你是什么模型";
        const string connectivity = "晚上好，你不联网可以操作吗";
        const string answer = "可以使用本地工具查询护栏的规范、校核和悬臂静挠度，查询护栏高度和踢脚板要求；云端 ChatGPT 和资讯检索需要网络。";
        foreach (var question in new[] { connectivity, "你好", "早上好", "下午好", "晚上好", "你可以操作吗", "今日新闻",
            "护栏的新闻", "你能联网吗", "离线时能查规范吗", "我想听个笑话", "有什么规范可以校核？", identity,
            "api也有对应的模型版本吧？", "请解释人工智能", "" })
            Check(ContextualDiagramAdvisorService.SelectRelevantFigures(question, answer).Count == 0,
                "stray reply-only diagram: " + question);
        var figures = ContextualDiagramAdvisorService.SelectRelevantFigures("GB/T 3811 护栏高度和水平载荷如何校核？", answer);
        Check(figures.Count == 1 && figures[0].RelativeAssetPath.EndsWith("fig_9_3_4_guardrail_load.png"),
            "guardrail diagram missing or unrelated deflection injected");
        Check(ContextualDiagramAdvisorService.SelectRelevantFigures("给我看护栏示意图", "见下图。").Single()
            .RelativeAssetPath.EndsWith("fig_9_3_4_guardrail_load.png"), "explicit guardrail figure request");
        foreach (var question in new[] { identity, "api也有对应的模型版本吧？", "你用的什么模型", "底层模型", "API 模型", "你是哪个大语言模型",
            "模型版本", "你的模型版本是多少？", connectivity, "你能联网搜索吗？", "你能联网查一下吗？", "离线时能查规范吗？",
            "断网还能查询本地知识库吗", "不联网查新闻可以吗？" })
            Check(ChatTurnRouter.ClassifyContext(question) == ChatContextTier.MetaQuestion, "meta routing " + question);
        foreach (var question in new[] { "当前模型尺寸", "打开模型", "三维模型", "SolidWorks模型", "SolidWorks模型版本",
            "当前模型打开了吗？", "打开ANSYS查最新动态", "帮我搜资料然后按方案改模", "帮我搜本地规范", "联网查 GB/T 3811 护栏条文",
            "只查本地知识库的最新规范", "帮我搜本机资料", "离线查 GB/T 3811 护栏高度条文", "上弦杆减重", "本车尺寸和材料", "设计方案怎么优化", "实算并打开APDL界面", "把刚才那两个轻量部位按建议调一下" })
            Check(ChatTurnRouter.ClassifyContext(question) == ChatContextTier.Engineering, "engineering routing " + question);
        foreach (var question in new[] { "今日新闻", "今天新闻", "最新新闻", "热点新闻", "最新动态", "最新价格", "市场行情",
            "联网查", "联网搜", "上网查", "帮我搜", "查一下最近", "今天发生", "港口动态", "国内港口 航运 动态",
            "Q355B 钢材价格 行情", "桥梁检查车 最新动态", "帮我搜一下港口最新新闻" })
            Check(ChatTurnRouter.ClassifyContext(question) == ChatContextTier.WebSearch, "public routing " + question);
        foreach (var question in new[] { "不得联网查最新新闻", "只读本机资料", "请搜索本地文档", "offline latest news" })
            Check(ChatTurnRouter.RequiresLocalSources(question) &&
                ChatTurnRouter.ClassifyContext(question) != ChatContextTier.WebSearch, "local search boundary " + question);
        Check(ChatTurnRouter.ClassifyContext("给我讲一个笑话") == ChatContextTier.GeneralChat, "general routing");

        const string topic = "国内港口 航运 动态";
        var privateQuery = topic + @"，项目ID=private99，project name: Delta Bridge；项目名称：内部乙；E:\Internal Folder\图纸.sldasm；" +
            @"\\share\doc；token=omit-me；API_KEY=" + new string('x', 28) + "，proj-1234567-123456-abc，检查车设计方案 2";
        foreach (var query in new[] { topic, "Q355B 钢材价格 行情", "桥梁检查车 最新动态", "bridge inspection vehicle" })
            Check(WebKnowledgeFallbackService.SanitizeGeneralWebQuery(query) == query, "general search terms " + query);
        foreach (var separator in new[] { "；", "，", ";", ",", "。", "\n" })
            Check(WebKnowledgeFallbackService.SanitizeGeneralWebQuery(
                topic + separator + "内部文件.sldprt" + separator + "邮箱=team@example.org") == topic,
                "a private field swallowed a public keyword or left a label");
        Check(WebKnowledgeFallbackService.SanitizeGeneralWebQuery(privateQuery) == topic &&
              WebKnowledgeFallbackService.SanitizeGeneralWebQuery("今日新闻") == "中国 热点 经济 科技 交通 新闻" &&
              WebKnowledgeFallbackService.SanitizeGeneralWebQuery("今天有什么新闻？") == "中国 热点 经济 科技 交通 新闻" &&
              WebKnowledgeFallbackService.SanitizeGeneralWebQuery("帮我搜一下今日新闻") == "中国 热点 经济 科技 交通 新闻" &&
              WebKnowledgeFallbackService.SanitizeGeneralWebQuery("project_id=hidden; project_name=hidden") == "" &&
              WebKnowledgeFallbackService.SanitizeGeneralWebQuery("项目编号内部乙；项目IDHidden；项目名绝密；令牌私有；" +
                  "E%3A%5CInternal%20Folder%5Csecret；/home/private folder/sample；" + topic) == topic &&
              WebKnowledgeFallbackService.SanitizeGeneralWebQuery(null) == "", "public redaction or daily digest");
        Console.WriteLine("PASS Wave 4D-1D user-topic figure gating, guardrail precision, meta/CAD/news routing and public query redaction");

        var old = Environment.GetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK");
        try
        {
            using var feed = new PublicFeed(_ => Rss);
            var service = new WebKnowledgeFallbackService(feed);
            Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", "1");
            Check(!(await service.SearchGeneralAsync("今日新闻")).Success &&
                  !(await service.SearchAsync("气凝胶")).Success && feed.Requests.Count == 0 &&
                  !(bool)PrivateStatic(typeof(MainViewModel), "CanUseDesktopWebSearch").Invoke(null, null)!,
                  "disabled provider should not emit a request");
            Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", null);
            Check(!(bool)PrivateStatic(typeof(MainViewModel), "CanUseDesktopWebSearch").Invoke(null, null)!,
                "test hosts must never enable desktop web search");
            var found = await service.SearchGeneralAsync(privateQuery);
            Check(found.Success && found.Provider == "Bing News" && found.Query == topic &&
                  feed.Requests.Count == 1 && Uri.UnescapeDataString(feed.Requests[0].AbsoluteUri) ==
                  "https://www.bing.com/news/search?q=" + topic + "&format=rss" &&
                  found.Hits.Single() is { Title: "航运 & 港口", Url: "https://news.example.org/ports?a=1&b=2",
                      Snippet: "航运 动态 & 资料", Domain: "news.example.org", Published: "2026-12-22" },
                  "Bing RSS parsing, link unwrapping, date or privacy");
            string DatedFeed(DateTime date) => Rss.Replace("Tue, 22 Dec 2026 07:00:00 GMT", date.ToUniversalTime().ToString("R"));
            var localNoon = DateTime.Today.AddHours(12);
            using var daily = new PublicFeed(_ => DatedFeed(localNoon));
            var headlines = await new WebKnowledgeFallbackService(daily).SearchGeneralAsync("今日新闻");
            Check(headlines.Success && headlines.Hits.Single().Published == localNoon.ToString("yyyy-MM-dd") &&
                daily.Requests.All(uri => uri.Host == "www.bing.com" && !uri.Query.Contains("mkt=")), "daily news coverage");
            using var oldNews = new PublicFeed(_ => DatedFeed(localNoon.AddDays(-1)));
            Check(!(await new WebKnowledgeFallbackService(oldNews).SearchGeneralAsync("今天新闻")).Success &&
                oldNews.Requests.All(uri => uri.Host == "www.bing.com"), "stale results presented as today's news");
            using var academic = new PublicFeed(uri => uri.Host == "www.bing.com" ? "<rss><channel/></rss>" :
                """{"results":[{"title":"Steel fatigue","publication_year":2025,"doi":"https://doi.org/10.1000/test","primary_location":{"source":{"display_name":"Bridge Journal"}}},{"title":"Bridge loads","primary_location":{"landing_page_url":"https://example.org/paper"}}]}""");
            var paper = await new WebKnowledgeFallbackService(academic).SearchAsync("气凝胶隔热规范");
            Check(paper.Success && paper.Provider == "OpenAlex" && paper.Hits.Count == 2 &&
                paper.Hits[0].Published == "2025" && paper.Hits[0].Snippet.Contains("Bridge Journal") &&
                paper.Hits[1].Url == "https://example.org/paper" &&
                academic.Requests.Select(r => r.Host).SequenceEqual(["www.bing.com", "api.openalex.org"]), "OpenAlex fallback");
            using var bad = new PublicFeed(_ => "<!DOCTYPE rss [<!ENTITY x 'bad'>]><rss><item><title>&x;</title></item></rss>");
            Check(!(await new WebKnowledgeFallbackService(bad).SearchGeneralAsync(topic)).Success, "unsafe XML accepted");
            using var cancelled = new CancellationTokenSource();
            cancelled.Cancel();
            try { await service.SearchGeneralAsync(topic, cancelled.Token); Check(false, "ignored web cancellation"); }
            catch (OperationCanceledException) { }
            Check(feed.Requests.Count == 1, "cancelled request reached the network");
            Console.WriteLine("PASS Wave 4D-1D Bing RSS, OpenAlex, sanitized HTTPS sources, cancellation and JC_DISABLE_WEB_FALLBACK=1 requests=0");
            await VerifyChatPayloadsAsync(service);
        }
        finally { Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", old); }
    }

    private static MainViewModel TestDesktop(FakeLlm fake, string root, LlmOptions options, out FakeCad cad)
    {
        var workspace = new SolidWorksWorkspaceOptions
        {
            ModelRootPath = root, AssemblyFileName = "test.SLDASM",
            InitialModelFolder = Directory.CreateDirectory(Path.Combine(root, "initial")).FullName,
            WorkingModelFolder = Path.Combine(root, "working")
        };
        var service = DispatchProxy.Create<ISolidWorksService, FakeCad>();
        cad = (FakeCad)(object)service;
        cad.CustomDiagnostics = new(SolidWorksSessionState.ProcessRunningComUnavailable, false, 1, false,
            "", "", false, false, "", "", unchecked((int)0x800401E3), "HRESULT=0x800401E3");
        var manager = new ModelWorkspaceManager(workspace, service);
        var config = new TrussChordSectionConfigService();
        var members = new EditableTrussMemberCatalogService();
        var scans = new DimensionScanCatalogService();
        var parser = new TrussMemberCommandParser(members);
        var dispatcher = new CommandDispatcher(service, manager, members, parser, scans,
            new TrussParameterMappingRecommendationService(scans), new TrussParameterSetupStateService(service, scans, members));
        return new MainViewModel(fake, new ParameterDictionaryService(config), new ApdlReplacementService(),
            service, dispatcher, manager, options, config, members, scans, new TrussParameterMappingRecommendationService(scans),
            parser, new SimulationOptions(), _ => throw new InvalidOperationException("Unexpected launch"),
            new DesignProjectStoreService(Path.Combine(root, "projects"), workspace));
    }

    private static async Task VerifyChatPayloadsAsync(WebKnowledgeFallbackService search)
    {
        var dir = Directory.CreateTempSubdirectory("Wave4D1D_");
        try
        {
            var options = new LlmOptions { Mode = "Cloud", Provider = "OpenAI", Model = "gpt-6.1-sol" };
            var fake = new FakeLlm
            {
                AgentPromptHandler = (_, _, _, _) => throw new InvalidOperationException("Unexpected agent call"),
                CustomDesignReply = """{"reply":"模型尺寸需要结合当前项目核对。"}"""
            };
            var vm = TestDesktop(fake, dir.FullName, options, out var cad);
            var service = new LlmService(options, new ParameterDictionaryService(new TrussChordSectionConfigService()));
            var payload = typeof(LlmService).GetMethod("BuildPayloadJsonForTest", BindingFlags.Instance | BindingFlags.NonPublic)!;
            var streaming = typeof(LlmService).GetMethod("ShouldStreamConversation", BindingFlags.Instance | BindingFlags.NonPublic)!;
            JsonElement Payload()
            {
                var last = fake.DesignRequests.Last();
                var stream = (bool)streaming.Invoke(service, ["/v1/chat/completions", fake.LastOptions])!;
                var json = (string)payload.Invoke(service, [last.Input, last.History, fake.LastOptions, stream])!;
                using var doc = JsonDocument.Parse(json);
                Check(doc.RootElement.GetProperty("model").GetString() == options.Model &&
                    (options.Model != "gpt-6.1-sol" || (stream && doc.RootElement.GetProperty("stream").GetBoolean())), "model or SSE envelope");
                return doc.RootElement.GetProperty("messages").Clone();
            }
            async Task<ChatMessage> Send(string text)
            {
                vm.UserInput = text;
                await vm.PrimaryActionCommand.ExecuteAsync().WaitAsync(TimeSpan.FromSeconds(15));
                return vm.ChatMessages.Last();
            }
            await Send("当前模型尺寸是多少？");
            var engineering = Payload()[0].GetProperty("content").GetString()!;
            Check(engineering.Contains("HRESULT=0x800401E3") && engineering.Contains("当前项目结构截面尺寸状态") &&
                engineering.Contains("四步") && engineering.Contains("ANSYS"), "rich engineering context was lost");
            const string modelReply = "我是 ChatGPT，当前模型版本为 gpt-6.1-sol。";
            foreach (var (input, expected, label) in new[]
            {
                ("为什么天空是蓝色的？", "空气分子对短波长可见光的散射更强。", "GeneralChat"),
                ("你好，你是什么模型", modelReply, "MetaQuestion"),
                ("api也有对应的模型版本吧？", modelReply, "MetaQuestion"),
                ("晚上好，你不联网可以操作吗", "可以离线查护栏规范与校核要求，云端 ChatGPT 和实时检索需要网络。", "MetaQuestion"),
                ("讲一个笑话", "什么东西越洗越脏？水。", "GeneralChat")
            })
            {
                fake.CustomDesignReply = JsonSerializer.Serialize(new { reply = expected });
                var reply = await Send(input);
                var messages = Payload();
                var system = messages[0].GetProperty("content").GetString()!;
                Check(messages.GetArrayLength() == 2 && fake.LastOptions is { ReplyOnlyMode: true } &&
                    (ChatTurnRouter.IsModelIdentityQuestion(input) ? fake.LastOptions.OnStreamingDelta is null :
                        fake.LastOptions.OnStreamingDelta is not null) &&
                    system.Contains("你当前由云端 ChatGPT（模型版本：gpt-6.1-sol）驱动") &&
                    !new[] { "检查车设计方案", "70×70×5", "HRESULT", "四步", "SolidWorks", "当前项目结构截面尺寸状态" }
                        .Any(s => system.Contains(s) || (fake.LastOptions.RuntimeContextSummary ?? "").Contains(s)) &&
                    fake.LastOptions.IntentLabel == label && reply.ContextualFigures.Count == 0 &&
                    reply.SourceKind == "Llm" && reply.Text == expected, "lightweight envelope " + input);
            }
            fake.CustomDesignReply = """{"reply":"请查看原始 JSON 请求头。当前项目是检查车设计方案1。"}""";
            var corrected = await Send("你用的什么模型？");
            Check(corrected.SourceKind == "LocalEngine" && corrected.Text.Contains("gpt-6.1-sol") &&
                !corrected.Text.Contains("JSON") && !corrected.Text.Contains("设计方案"), "identity fallback");
            fake.AsyncDesignWithOptionsHandler = (_, _, _) => throw new HttpRequestException("test provider unavailable");
            var offlineModel = await Send("底层模型版本是什么？");
            Check(offlineModel.SourceBadgeText == "本机模型配置" && offlineModel.SourceKind == "LocalEngine" &&
                offlineModel.Text.Contains("gpt-6.1-sol") && offlineModel.Text.Contains("ChatGPT"), "unavailable provider identity");
            fake.AsyncDesignWithOptionsHandler = null;
            options.Model = "gpt-test-different";
            Check(Payload()[0].GetProperty("content").GetString()!.Contains(options.Model), "model ID was hard-coded");
            options.Model = "gpt-6.1-sol";
            var previous = fake.DesignRequests.Count;
            var noWeb = await Send("今日新闻");
            Check(noWeb.SourceKind == "LocalEngine" && noWeb.WebSources.Count == 0 && previous == fake.DesignRequests.Count,
                "offline host fabricated a search");
            var flags = BindingFlags.Instance | BindingFlags.NonPublic;
            var active = typeof(MainViewModel).GetMethod("BeginConversationTask", flags)!.Invoke(vm, ["test", false, false]);
            var stages = new List<string>();
            vm.PropertyChanged += (_, e) => { if (e.PropertyName == "BusyBannerText") stages.Add(vm.BusyBannerText); };
            try
            {
                fake.AsyncDesignWithOptionsHandler = (_, o, _) =>
                {
                    o!.OnStreamingDelta!("公开");
                    o.OnStreamingDelta!("资料");
                    return Task.FromResult("""{"reply":"公开资料见原文。https://invented.invalid/"}""");
                };
                var request = typeof(MainViewModel).GetMethod("SendConversationalReplyAsync", flags)!;
                await (Task)request.Invoke(vm, ["帮我搜国内港口 航运 动态，项目编号=hidden", ChatContextTier.WebSearch,
                    active, new StringBuilder(), search])!;
                var messages = Payload();
                options.Provider = "OpenAICompatible";
                Check((bool)streaming.Invoke(service, ["/v1/chat/completions", fake.LastOptions])!, "web SSE on a compatible endpoint");
                options.Provider = "OpenAI";
                var user = messages[1].GetProperty("content").GetString()!;
                var result = vm.ChatMessages.Last();
                var persisted = JsonSerializer.Serialize(PersistedChatMessage.FromRuntimeChatMessage(result));
                var restored = JsonSerializer.Deserialize<PersistedChatMessage>(persisted)!.ToRuntimeChatMessage();
                Check(messages.GetArrayLength() == 2 && user.Contains("WebSources") && user.Contains("news.example.org") &&
                    user.Contains("2026-12-22") && !user.Contains("hidden") && !user.Contains("bing.com") &&
                    !messages[0].GetProperty("content").GetString()!.Contains("HRESULT") &&
                    fake.LastOptions is { ReplyOnlyMode: true, IntentLabel: "WebSearch", OnStreamingDelta: not null } &&
                    stages.Any(s => s.Contains("正在实时联网检索")) && stages.Any(s => s.Contains("已获取 1 条实时结果")) &&
                    restored.SourceBadgeText == "🌐 ChatGPT + 实时联网" && restored.SourceKind == "Llm" &&
                    restored.WebSources.Single().Domain == "news.example.org" && !result.Text.Contains("invented") &&
                    !restored.IsLocalKnowledgeReply && restored.ContextualFigures.Count == 0 && cad.MutatingCalls == 0,
                    "web synthesis, progress, provenance or persistence");
            }
            finally { typeof(MainViewModel).GetMethod("EndConversationTask", flags)!.Invoke(vm, [active]); }
            Console.WriteLine("PASS Wave 4D-1D gpt-6.1-sol identity, clean contexts, engineering preservation, web SSE payload, progress and persisted source links");
        }
        finally { dir.Delete(true); }
    }

    private static void VerifyDesignWarnings()
    {
        var fresh = IntelligentDesignPlannerService.GeneratePlan("请给出检查车减重建议").ToPromptBlock();
        Check(!fresh.Contains("311 MPa") && !fresh.Contains("60×60×4") && !fresh.Contains("历史实算中"),
            "fresh project injected unrelated calibration history");
        foreach (var input in new[] { "走道板承受 3.5 kN 集中荷载", "走道板3.5 kN", "走道板承载3吨", "改用3mm铝板",
                     "走道板改为 3 mm 铝板", "4mm钢板", "不要采用3mm钢板", "钢板不要减到3mm" })
            Check(!IntelligentDesignPlannerService.ParseDemand(input, null).ProbesThinSteelWalkwayPlate,
                "unrequested thin steel warning for " + input);
        var review = IntelligentDesignPlannerService.GeneratePlan("改用 3.8 mm 钢板");
        Check(review.GuardrailAlerts.Any(x => x.Code == "LOCAL_PLATE_BENDING_REVIEW") &&
              !review.GuardrailAlerts.Any(x => x.Code == "LOCAL_PLATE_BENDING_BLOCK"), "3.8 mm plate review");
        static bool ChordWarning(string input) =>
            BridgeCarDesignKnowledgeService.BuildContextualEngineeringGuidance(input, null).Contains("弦杆截面参数预检");
        Check(ChordWarning("下弦杆改成60×60×4合适吗") && !ChordWarning("不要把下弦杆改成60×60×4") &&
              !ChordWarning("上弦杆保持不变，腹杆改成60×60×4") && !ChordWarning("下弦杆改成80×80×5"),
              "chord review should apply only to a smaller chord proposal");
        Console.WriteLine("PASS Wave 4D-1C fresh design, plate units, materials, negation, chord proposals and GUI routing");
    }

    private static void VerifyRuntimeDeck()
    {
        var path = FiveDomainApdlVerificationService.ResolveReviewedTemplatePath();
        var source = File.ReadAllBytes(path);
        var sha = Convert.ToHexString(SHA256.HashData(source));
        Check(sha == FiveDomainApdlVerificationService.ReviewedTemplateSha256, "sealed hash");
        var bindings = FiveDomainStateRecord.CreateBaseline().ToParameterTarget().ToApdlNumericBindings(
            includeModal: true, renderContours: true, renderShellContours: true);
        var model = (string)PrivateStatic(typeof(ApdlBatchRunner), "MaterializeInput").Invoke(null,
            [Encoding.Latin1.GetString(source), sha, bindings])!;
        Check(model.Contains("/PLOPTS,DATE,1") && model.Contains("/PLOPTS,DATE,2") &&
              !model.Contains("/PLOPTS,DATE,0") && model.Contains("/ESHAPE,1") && !model.Contains("/ESHAPE,2.2") &&
              model.Contains("/GLINE,1,0") && !model.Contains("/GLINE,1,-1") &&
              model.Contains("*GET,PLOT_LC2_USUM_MAX,PLNSOL,0,MAX") &&
              model.Contains("*GET,PLOT_LC2_SEQV_MAX,PLNSOL,0,MAX") &&
              model.Contains("*GET,PLOT_FATIGUE_SEQV_MAX,PLNSOL,0,MAX") &&
              model.Contains("*CFOPEN,plot_legend_summary,txt,,APPEND") &&
              Enumerable.Range(1, 7).All(i => model.Contains($"/COM,JC_STAGE_LC{i}")), "runtime deck");
        var dir = Directory.CreateTempSubdirectory("Wave4D1C_");
        try
        {
            var file = Path.Combine(dir.FullName, "model.dat");
            File.WriteAllText(file, model, Encoding.Latin1);
            Check(FiveDomainApdlVerificationService.TryVerifyCaseDirectoryMatchesReviewedTemplate(dir.FullName, out var recovered)
                  && recovered == sha, "approved runtime skeleton");
            File.WriteAllText(file, model.Replace("/ESHAPE,1", "/ESHAPE,9"), Encoding.Latin1);
            Check(!FiveDomainApdlVerificationService.TryVerifyCaseDirectoryMatchesReviewedTemplate(dir.FullName, out _),
                  "unapproved runtime command was accepted");
        }
        finally { dir.Delete(true); }
        Check(source.SequenceEqual(File.ReadAllBytes(path)), "materialization altered the template");
    }
}
