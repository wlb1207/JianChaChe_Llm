using System.IO;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.Services.Rag;

public sealed record AutomaticChatPlan(bool NeedsEvidence, string RetrievalQuery,
    IReadOnlyList<ConversationMessage> Context, string? Topic);
public sealed record AutomaticChatPreparation(AutomaticChatPlan Plan,
    LocalChatEvidenceRequest Request, string EvidenceStatus)
{
    public int LocalHitCount { get; init; }
}

// A single text-generation path for normal conversation, including automatic evidence.
// No command dispatcher, business parser, COM, APDL or filesystem-writing service is available here.
public sealed class AutomaticKnowledgeChatService
{
    private static readonly string[] EngineeringTerms =
        ["工程", "设计", "规范", "标准", "校核", "计算", "许用", "应力", "安全系数", "强度", "刚度", "挠度", "疲劳", "静力", "静力学", "约束",
         "主梁", "桁架", "弦杆", "截面", "载荷", "荷载", "材料", "边界", "参数", "尺寸", "壁厚", "反力架", "桥梁", "屈服", "稳定性",
         "宽厚比", "长细比", "焊缝", "焊脚", "螺栓", "法兰", "节点", "护栏", "踢脚板", "抗风", "防腐蚀", "残余变形", "检查车",
         "轮压", "车轮", "打滑", "黏着", "试验", "静载", "动载", "最小壁厚", "最小厚度", "脆性", "防脆断", "质量组别", "冲击功", "预拱", "预翘", "限界", "净距",
         "冷弯", "方管", "矩管", "方矩管", "圆弧半径", "圆角", "壁厚偏差", "惯性矩", "截面模数", "回转半径", "惯性半径", "理论重量", "扭转度",
         "Q355", "Q390", "Q420", "碳当量", "CEV", "抗拉强度", "伸长率", "交货状态", "夏比", "镀锌",
         "坡口", "全焊透", "部分焊透", "计算厚度", "两面角", "咬边", "未焊满", "外观质量", "超声波", "焊接检验", "搭接",
         "焊接", "规范图", "附图", "插图", "示意图", "构造图", "节点图", "断面图", "详图", "图集",
         "斜梯", "踏步", "踏板", "扶手", "倾角", "4053", "制图", "图幅", "剖视图", "尺寸链",
         "仿真", "支承", "偏心", "腹杆", "P16", "PI-GP", "网格", "门架", "防滑", "走道板", "净空",
         "铝合金", "铝桁架", "铝花纹板", "热影响区", "HAZ", "折减系数", "电偶腐蚀", "6061", "6082", "5052", "5083", "3003", "50429", "压杆稳定", "整体屈曲", "屈曲", "踩踏", "L'/250"];
    private static readonly string[] FollowupTerms = ["这个", "那个", "该", "它", "这些", "那么", "为什么", "依据呢", "参数呢", "继续", "呢", "how about", "what about"];
    private static readonly string[] FocusTerms = ["斜梯", "踏步", "踏板", "扶手", "倾角", "4053", "制图", "图幅", "剖视图", "尺寸链", "许用应力", "安全系数", "强度", "刚度", "挠度", "疲劳", "稳定性", "载荷", "荷载", "材料", "壁厚", "截面", "宽厚比", "长细比", "焊缝", "节点", "抗风", "护栏", "轮压", "试验", "防脆断", "净距", "预拱", "方管", "矩管", "截面特性", "惯性矩", "圆角", "壁厚偏差", "碳当量", "冲击功", "屈服强度", "镀锌", "坡口", "焊脚", "计算厚度", "外观质量", "焊接检验", "规范图", "附图", "插图", "示意图", "构造图", "断面图", "铝合金", "热影响区", "HAZ", "折减系数", "电偶腐蚀", "压杆稳定", "屈曲", "踩踏"];
    private readonly Func<string, LocalKnowledgeSearchResponse> _search;
    private readonly ILlmService _model;
    private static readonly JsonSerializerOptions Json = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    private readonly UnifiedEngineeringKnowledgePackage? _engineeringIndex;
    private readonly IWebKnowledgeFallbackService? _webFallback;
    private readonly bool _enableWebFallback;

    public AutomaticKnowledgeChatService(Func<string, LocalKnowledgeSearchResponse> search, ILlmService model,
        UnifiedEngineeringKnowledgePackage? engineeringIndex = null,
        IWebKnowledgeFallbackService? webFallback = null, bool enableWebFallback = false)
    {
        _search = search;
        _model = model;
        _engineeringIndex = engineeringIndex;
        _webFallback = webFallback;
        _enableWebFallback = enableWebFallback;
    }

    public static AutomaticChatPlan Plan(string question, IReadOnlyList<ConversationMessage> history, string? previousTopic = null)
    {
        var context = new List<ConversationMessage>();
        var remaining = 2000;
        foreach (var item in history.Reverse())
        {
            if (context.Count == 4 || remaining <= 0) break;
            if (item.Role is not ("user" or "assistant") || string.IsNullOrWhiteSpace(item.Content)) continue;
            var content = item.Content[..Math.Min(Math.Min(item.Content.Length, 700), remaining)];
            context.Insert(0, new ConversationMessage { Role = item.Role, Content = content, KnowledgeProvenance = item.KnowledgeProvenance });
            remaining -= content.Length;
        }
        var anchor = previousTopic
            ?? context.LastOrDefault(x => x.Role == "user" && IsEngineering(x.Content)
                && !FollowupTerms.Any(term => x.Content.Contains(term, StringComparison.OrdinalIgnoreCase)))?.Content
            ?? context.LastOrDefault(x => x.Role == "user" && IsEngineering(x.Content))?.Content;
        var followup = FollowupTerms.Any(x => question.Contains(x, StringComparison.OrdinalIgnoreCase));
        var hasFocus = FocusTerms.Any(x => question.Contains(x, StringComparison.OrdinalIgnoreCase));
        var needs = IsEngineering(question) || (followup && anchor is not null);
        var query = followup && !hasFocus && anchor is not null ? question + "\n上文问题：" + anchor : question;
        query = query[..Math.Min(query.Length, LocalKnowledgeChatService.MaxQuestionCharacters)];
        var topic = IsEngineering(question) && (!followup || hasFocus) ? question : anchor;
        return new(needs, query, followup ? context : [], needs ? topic : null);
    }

    private static bool IsEngineering(string question) => EngineeringTerms.Any(x => question.Contains(x, StringComparison.OrdinalIgnoreCase))
        || Regex.IsMatch(question, @"(?:GB|JT|JTG|JB|NB|YB)\s*[/／]?\s*T?\s*[A-Z]?\d|\d\s*(MPa|kN|mm)", RegexOptions.IgnoreCase);

    public async Task<AutomaticChatPreparation> PrepareAsync(string question,
        IReadOnlyList<ConversationMessage> history, CancellationToken cancellationToken = default, string? previousTopic = null)
    {
        if (string.IsNullOrWhiteSpace(question) || question.Length > LocalKnowledgeChatService.MaxQuestionCharacters)
            throw new ArgumentException("请输入 1 至 2000 字符的问题。");
        var plan = Plan(question, history, previousTopic);
        IReadOnlyList<LocalKnowledgeHit> hits = [];
        if (plan.NeedsEvidence)
        {
            var search = await Task.Run(() => _search(plan.RetrievalQuery), cancellationToken);
            if (search.HasError) throw new InvalidOperationException("本地资料检索失败；本轮未请求模型，不使用旧资料或模板冒充回答。");
            hits = search.Hits;
        }
        cancellationToken.ThrowIfCancellationRequested();
        var selected = LocalKnowledgeChatService.BuildRequest(question, hits, plan.RetrievalQuery, 10400);
        foreach (var source in selected.Sources)
        {
            if (Path.IsPathRooted(source.Source.SourceDocument)
                || source.Source.SourceDocument.Split('/', '\\').Contains("..")
                || Regex.IsMatch(source.SentText, @"[A-Za-z]:[\\/]|\\\\[^\s\\]+\\|(?i)(api[_ -]?key|authorization|bearer|password|token)\s*[:=]\s*\S+|sk-[A-Za-z0-9]{12,}"))
                throw new InvalidOperationException("选中资料含本机路径或疑似凭据；已停止，未发送。");
        }
        var status = !plan.NeedsEvidence ? "not_requested: 普通闲聊，无需工程资料"
            : selected.Sources.Count == 0 ? "not_found: 当前本地资料未找到可引用的相关依据"
            : "available: 仅本轮选中片段；适用性及版本优先级未确认；存在冲突须指出并追问";
        using var evidence = JsonDocument.Parse(selected.Prompt);
        var payload = JsonSerializer.SerializeToNode(new {
            question, conversation_context = plan.Context.Select(x => new { role = x.Role, content = x.Content }),
            retrieval_topic = plan.Topic,
            evidence_status = status, evidence = evidence.RootElement.GetProperty("evidence")
        }, Json)!;
        // Only known store IDs and bounded hit counts may leave this process. Documents
        // still require the existing approval list, provenance, and citation checks.
        var prompt = payload.ToJsonString(Json);
        if (_engineeringIndex is not null)
        {
            payload["engineering_index_for_context_only"] = JsonSerializer.SerializeToNode(
                UnifiedEngineeringKnowledgeService.StoreIds.ToDictionary(id => id,
                    id => Math.Clamp(_engineeringIndex.StoreCounts.GetValueOrDefault(id), 0, 20)));
            var expanded = payload.ToJsonString(Json);
            if (expanded.Length <= LocalKnowledgeChatService.MaxPromptCharacters) prompt = expanded;
        }
        if (prompt.Length > LocalKnowledgeChatService.MaxPromptCharacters)
            throw new InvalidOperationException("本轮上下文超过长度预算；未发送。");
        KnowledgeDisclosureGuard.Register(prompt, selected.Sources, plan.Context);
        return new(plan, new(prompt, selected.Sources), status) { LocalHitCount = hits.Count };
    }

    public async Task<LocalKnowledgeChatResult> AnswerAsync(string question,
        IReadOnlyList<ConversationMessage> history, CancellationToken cancellationToken = default, string? previousTopic = null,
        Action<string>? onStreamingDelta = null, Action<string>? onProgress = null)
    {
        onProgress?.Invoke("① 正在检索本地多规范知识库...");
        var prepared = await PrepareAsync(question, history, cancellationToken, previousTopic);
        cancellationToken.ThrowIfCancellationRequested();
        if (LocalKnowledgeChatService.LocalOnlyExtracts(prepared.Request) is { } extracts)
            return extracts with { Answer = KnowledgeDisclosureGuard.SanitizeUserFacingText(extracts.Answer) };

        KnowledgeDisclosureGuard.Validate(prepared.Request.Prompt);
        Task<string> GenerateAsync()
        {
            onProgress?.Invoke(prepared.Request.Sources.Count is > 0
                ? $"② 已命中 {prepared.Request.Sources.Count} 条规范依据，ChatGPT 正在流式生成回答..."
                : "② 正在由 ChatGPT 实时生成工程解答...");
            return _model.AnswerFromLocalKnowledgeAsync(prepared.Request.Prompt, cancellationToken, onStreamingDelta);
        }
        if (prepared.Plan.NeedsEvidence && prepared.Request.Sources.Count == 0)
        {
            var concept = LocalKnowledgeEvidenceSelector.ExpandEngineeringQuery(question) != question;
            const string standardCode = @"(?:GB|JTG?|JGJ?|JB|NB|YB|DB|ISO|ASTM|EN)\s*(?:[/／]\s*T)?\s*[A-Z]?\s*\d";
            var specifiesStandard = Regex.IsMatch(prepared.Plan.RetrievalQuery, standardCode, RegexOptions.IgnoreCase);
            var needsClause = specifiesStandard || Regex.IsMatch(prepared.Plan.RetrievalQuery,
                @"规范|标准|条文|条款|依据|限值|上限|下限|允许值|许用值|不得|不超过|不能超过|最大允许|最小允许|校核|验算|合规|合格|达标|超限|满足|符合|能否通过|具体的?约束|安全[吗么]|是否安全|能否使用|应取|取多少|限多少|能承受|够不够");
            if (_model.IsLiveLlmAvailable && !specifiesStandard)
            {
                var generalAnswer = await GenerateAsync();
                cancellationToken.ThrowIfCancellationRequested();
                var checkedAnswer = LocalKnowledgeChatService.CompleteAnswer(prepared.Request, generalAnswer);
                var invalid = checkedAnswer.InvalidIds.Count > 0 ||
                    Regex.IsMatch(generalAnswer, standardCode + @"|https?://|第\s*\d+(?:\.\d+)*\s*条", RegexOptions.IgnoreCase);
                var visible = invalid ? "本轮没有可核对的条文，无法确认这项规范要求。"
                    : KnowledgeDisclosureGuard.SanitizeUserFacingText(generalAnswer);
                if (needsClause && !invalid && !visible.Contains("本地未命中可引用的条文", StringComparison.Ordinal))
                    visible += "\n\n本地未命中可引用的条文。具体限值还需结合材料、荷载组合和适用标准核对。";
                var general = checkedAnswer with
                {
                    Answer = visible,
                    ModelInvoked = true,
                    CitationStatus = needsClause ? "本轮未命中可引用的规范条文。" : string.Empty,
                    UserProvenance = KnowledgeDisclosureGuard.HistoryFor(prepared.Request.Prompt, question),
                    AnswerProvenance = KnowledgeDisclosureGuard.HistoryFor(prepared.Request.Prompt, visible)
                };
                return general;
            }
            var index = _engineeringIndex;
            var canSearch = _enableWebFallback && _webFallback is not null &&
                !WebKnowledgeFallbackService.IsDisabled && prepared.LocalHitCount == 0;
            if (canSearch && index is null)
                index = await Task.Run(() => new UnifiedEngineeringKnowledgeService()
                    .Query(prepared.Plan.RetrievalQuery, topK: 1), cancellationToken);
            if (!concept && index is { HitCount: > 0 })
            {
                var facts = index.Hits.Where(h => h.StoreId != "standards")
                    .OrderByDescending(h => h.StoreId is "functional_modules" or "simulation_knowledge")
                    .DistinctBy(h => h.StoreId).Take(3)
                    .Select(h => $"**{KnowledgeDisclosureGuard.UserFacingStoreLabel(h.StoreId, h.Title)}**\n" +
                        $"{KnowledgeDisclosureGuard.SanitizeUserFacingText(h.Snippet)}").ToArray();
                if (facts.Length > 0)
                    return new LocalKnowledgeChatResult(KnowledgeDisclosureGuard.SanitizeUserFacingText(string.Join("\n\n", facts)),
                        "本地工程记录仅适用于所列条件，尚无可直接引用的规范结论。", [], [], [])
                    { KnowledgeSourceKind = KnowledgeOrigin.Local, KnowledgeSourceBadge = KnowledgeOrigin.LocalBadge };
            }
            // A retrieval error, a disabled store, and a candidate filtered by the
            // evidence budget are not proof that every local source missed.
            if (canSearch && index is { HitCount: 0, UnavailableStores.Count: 0 } &&
                UnifiedEngineeringKnowledgeService.StoreIds.All(id => index.Stores.Contains(id) &&
                    index.StoreCounts.TryGetValue(id, out var count) && count == 0))
            {
                var web = await TryWebAnswerAsync(question, cancellationToken);
                if (web is not null) return web;
            }
            cancellationToken.ThrowIfCancellationRequested();
            if (!needsClause && !_model.IsLiveLlmAvailable && Regex.IsMatch(question, "什么是|是什么|什么意思|怎么理解|基本概念"))
                return new LocalKnowledgeChatResult("当前未连接 ChatGPT，暂时无法生成概念解答。", "", [], [], []);
            const string insufficiencyAnswer = "现有资料不足，暂不能给出可靠的设计判断或推荐数值。请先说明要设计或校核的构件，以及已知的使用工况；不需要先知道规范编号。";
            return new LocalKnowledgeChatResult(insufficiencyAnswer,
                "未找到可引用的本地依据，本轮未调用模型。", [], [], [])
            {
                KnowledgeSourceKind = index?.HitCount > 0 ? KnowledgeOrigin.Local : "",
                KnowledgeSourceBadge = index?.HitCount > 0 ? KnowledgeOrigin.LocalBadge : "",
                UserProvenance = KnowledgeDisclosureGuard.HistoryFor(prepared.Request.Prompt, question),
                AnswerProvenance = KnowledgeDisclosureGuard.HistoryFor(prepared.Request.Prompt, insufficiencyAnswer)
            };
        }

        var answer = await GenerateAsync();
        cancellationToken.ThrowIfCancellationRequested();
        var local = prepared.Request.Sources.Count > 0 && prepared.Request.Sources.All(s => s.Source.FromVerifiedMarkdown);
        var mapped = LocalKnowledgeChatService.CompleteAnswer(prepared.Request, answer) with
        {
            Answer = KnowledgeDisclosureGuard.SanitizeUserFacingText(answer),
            ModelInvoked = true,
            KnowledgeSourceKind = local ? KnowledgeOrigin.Local : "",
            KnowledgeSourceBadge = local ? KnowledgeOrigin.LocalBadge : ""
        };
        if (mapped.InvalidIds.Count > 0 || (prepared.Plan.NeedsEvidence && mapped.CitedIds.Count == 0))
            return mapped with
            {
                Answer = "本轮模型回答未提供可核对的引用，暂不展示工程结论。可展开下方资料核对原文。"
            };
        if (mapped.Sources.Count == 0 && mapped.InvalidIds.Count == 0)
            mapped = mapped with { CitationStatus = string.Empty };
        return mapped with {
            UserProvenance = KnowledgeDisclosureGuard.HistoryFor(prepared.Request.Prompt, question),
            AnswerProvenance = KnowledgeDisclosureGuard.HistoryFor(prepared.Request.Prompt, mapped.Answer)
        };
    }

    private async Task<LocalKnowledgeChatResult?> TryWebAnswerAsync(string question, CancellationToken cancellationToken)
    {
        // Only the current public terms may travel. Never send the plan, prompt, history or hits.
        var query = WebKnowledgeFallbackService.SanitizeQuery(question);
        if (query.Length == 0 || WebKnowledgeFallbackService.IsDisabled) return null;
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        deadline.CancelAfter(TimeSpan.FromSeconds(8));
        try
        {
            var found = await _webFallback!.SearchAsync(query, deadline.Token).WaitAsync(deadline.Token);
            cancellationToken.ThrowIfCancellationRequested();
            if (!found.Success || deadline.IsCancellationRequested || WebKnowledgeFallbackService.IsDisabled) return null;
            var sources = WebKnowledgeFallbackService.FilterHits(found.Hits);
            if (sources.Count == 0) return null;
            var references = sources.Select((h, i) => $"**{i + 1}. {h.Title}**（{h.Domain}）\n{h.Snippet}\n{h.Url}");
            var answer = $"本地知识库未收录可引用的依据。以下是“{query}”的公开资料摘要，请核对原文的版本和适用工况。\n\n" +
                string.Join("\n\n", references) + "\n\n" + KnowledgeOrigin.WebNotice;
            return new LocalKnowledgeChatResult(answer, "未调用模型，公开资料待工程师复核。", [], [], [])
            {
                KnowledgeSourceKind = KnowledgeOrigin.Web, KnowledgeSourceBadge = KnowledgeOrigin.WebBadge,
                WebSources = sources
            };
        }
        catch (Exception ex) when (ex is not OutOfMemoryException && !cancellationToken.IsCancellationRequested)
        {
            // Provider failures are not evidence. Avoid propagating provider text to UI or model history.
            return null;
        }
    }
}
