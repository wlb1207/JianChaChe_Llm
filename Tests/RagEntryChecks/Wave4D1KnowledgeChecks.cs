using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Knowledge;
using LlmWpfPrototype.Services.Rag;

internal static class Wave4D1KnowledgeChecks
{
    public static async Task RunAsync()
    {
        int count = 0;
        void Require(bool ok, string id)
        {
            if (!ok) throw new InvalidOperationException("Wave 4D-1 KB " + id);
            count++;
        }
        var service = new UnifiedEngineeringKnowledgeService(includeUserData: false);
        Require(service.Inventory().Values.Sum(items => items.Length) == 272, "inventory");
        foreach (var (aliases, expected) in new (string, string)[]
        {
            ("发软 下垂 太晃", "刚度|挠度"), ("生锈 海边 耐蚀", "腐蚀|Q355NH|铝合金"),
            ("脚踩板 踩踏板", "走道板|踏板|P11|P16|P18"), ("减重 太重 轻一点", "轻量化|质量|铝合金"),
            ("防撞 卡住 碰梁", "净距|防撞|包络")
        })
        foreach (var word in aliases.Split(' '))
        {
            var result = service.Query(word, topK: 2);
            Require(result.Stores.Count == 6 && result.StoreCounts.Values.All(n => n <= 2) &&
                result.Hits.Any(h => Regex.IsMatch(h.Title + " " + h.Snippet, expected, RegexOptions.IgnoreCase)), word);
        }
        var rare = service.Query("结构 设计 材料 Q355NH 海边", topK: 2);
        Require(rare.Hits.Any(h => (h.Title + h.Snippet).Contains("Q355NH")), "rare grade");
        Require(service.Query("无命中xyz00000000000000", []).Hits.Count == 0, "empty ablation");
        var system = (string)typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt",
            BindingFlags.NonPublic | BindingFlags.Static)!.Invoke(null, [null])!;
        Require(new[] { "272 条", "WebSources", "联网材料为补充", "UCB95", "跨断面智能设计", "概念变倾角", "跨层闭环寻优",
            "PROPOSE_TOPOLOGY", "RELAX_CONSTRAINT", "update_solidworks_dimensions" }.All(system.Contains), "prompt boundaries");

        var terms = LocalKnowledgeEvidenceSelector.QueryTerms("静力学 应力 强度 约束",
            new[] { "许用应力", "强度校核", "静载", "设计约束" });
        Require(terms.Contains("许用应力") && terms.Contains("强度校核") &&
            terms.Contains("静载") && terms.Contains("设计约束"), "4dB.selector.static-strength-constraint-synonyms");
        var sanitized = KnowledgeDisclosureGuard.SanitizeUserFacingText(
            "依据 FatigueAndModalEvaluationService.cs、docs/wave3_3a_pigp_recalibration.md [sim.modal] MODAL_NOT_RUN RELAX_CONSTRAINT");
        Require(!Regex.IsMatch(sanitized, @"\.cs|\.py|\.json|\.md|docs/|LlmWpfPrototype/|\[sim\.|\[mother\.|MODAL_NOT_RUN|RELAX_CONSTRAINT"),
            "4dB.disclosure.user-facing-sanitization");
        var liveModel = new FakeLlm
        {
            AgentPromptHandler = (_, _, _, _) => Task.FromResult("{}"),
            KnowledgeAnswer = "静力学是研究结构在静载作用下平衡与内力、应力关系的基础概念。"
        };
        var liveGeneral = await new AutomaticKnowledgeChatService(_ => new("", "", [], false), liveModel)
            .AnswerAsync("静力学是什么？应力这里有什么具体的约束吗", []);
        Require(liveGeneral.ModelInvoked && liveModel.KnowledgeRequests.Count == 1 &&
            liveGeneral.Answer.Contains("静力学") && !Regex.IsMatch(liveGeneral.Answer,
                @"\.cs|\.py|\.json|\.md|docs/|LlmWpfPrototype/|\[sim\.|\[mother\.|MODAL_NOT_RUN|RELAX_CONSTRAINT"),
            "4dB.rag.live-basic-concept-no-unrelated-fallback");
        var loader = (KnowledgeBaseLoader)Activator.CreateInstance(typeof(KnowledgeBaseLoader),
            BindingFlags.NonPublic | BindingFlags.Instance, null, [AppContext.BaseDirectory], null)!;
        var realSearch = new LocalKnowledgeSearchService(loader);
        const string statics = "静力学是什么？应力这里有什么具体的约束吗";
        liveModel.KnowledgeAnswer = "静力学研究平衡条件。应力需按适用荷载组合与材料强度核对 [E1]。";
        var liveStatic = await new AutomaticKnowledgeChatService(realSearch.Search, liveModel).AnswerAsync(statics, []);
        var selected = string.Join(", ", liveStatic.Sources.Select(e => e.StandardLabel + " " + e.Source.Title));
        Require(liveStatic.ModelInvoked && liveStatic.CitedIds.Count == 1 && liveModel.KnowledgeRequests.Count == 2 &&
            selected.Contains("3811") && selected.Contains("50017") && liveStatic.Sources.Any(e => e.SentText.Contains("许用应力")),
            "4dB.selector.approved-stress-clauses " + selected);

        foreach (var keyword in new[] { "静力", "静力学", "应力", "约束", "强度" })
        {
            var evidence = await new AutomaticKnowledgeChatService(realSearch.Search, liveModel).PrepareAsync(keyword, []);
            Require(evidence.Request.Sources.Any(s => s.StandardLabel.Contains("3811")) &&
                evidence.Request.Sources.Any(s => s.StandardLabel.Contains("50017")), "4dB.selector.single-topic." + keyword);
        }
        var layoutModel = new FakeLlm
        {
            AgentPromptHandler = (_, _, _, _) => Task.FromResult(
                """{"rail_mode":"free","rail_gauge_mm":null,"deck_total_width_mm":null,"clarification_questions":["轨距多少？","桥宽多少？"]}""")
        };
        foreach (var width in new[] { "16米宽的箱梁桥", "16m宽箱梁", "宽16米" })
        {
            var outcome = await CrossSectionClosedLoopBridgeService.ParseNaturalLanguageAsync(layoutModel,
                width + "、底板宽7.4米、梁高3.4米、轨距4200 mm，载重2吨，全断面检修。");
            Require(outcome.UsedLiveLlm && outcome.ParsedInput.DeckTotalWidthMm == 16000 &&
                outcome.ParsedInput.BottomWidthMm == 7400 && outcome.ParsedInput.GirderHeightMm == 3400 &&
                outcome.ParsedInput.RatedLoadKn is > 19.61 and < 19.62 && outcome.ParsedInput.InspectionTargets?.Count == 3 &&
                outcome.ParsedInput.RailMode == "fixed" && outcome.ParsedInput.RailGaugeMm == 4200 &&
                outcome.HardLocks.Contains("rail_gauge") && !outcome.ClarificationQuestions.Any(x => x.Contains("轨距")),
                "4dB.live-parser.postprocessed." + width);
        }
        var railMissing = await CrossSectionClosedLoopBridgeService.ParseNaturalLanguageAsync(layoutModel,
            "桥面总宽16米，已有轨道不能改，轨距还不知道。");
        Require(railMissing.UsedLiveLlm && railMissing.ParsedInput.RailMode == "fixed" &&
            railMissing.ParsedInput.RailGaugeMm is null && railMissing.HardLocks.Contains("rail_gauge"),
            "4dB.live-parser.fixed-rail-without-gauge-needs-clarification");
        var noRail = await CrossSectionClosedLoopBridgeService.ParseNaturalLanguageAsync(layoutModel, "桥面总宽16米，弦杆不能改。");
        Require(noRail.UsedLiveLlm && noRail.ParsedInput.RailMode is null && !noRail.HardLocks.Contains("rail_gauge"),
            "4dB.live-parser.no-invented-rail-mode-from-model");
        var calls = new List<string>();
        var fake = new FakeLlm
        {
            AgentPromptHandler = (_, text, _, _) =>
            {
                calls.Add(text);
                return Task.FromResult("invalid-json"); // Exercise the fallback on both actual model entry points.
            }
        };
        const string text = "检查车有点发软，请核对竖向挠度限值，已有轨距 4.2 米，额定载重 20 kN。";
        var parsed = await CrossSectionClosedLoopBridgeService.ParseNaturalLanguageAsync(fake, text);
        Require(calls.Count == 1 && calls[0].Contains("来源编号") && calls[0].Contains("[standards]") &&
            calls[0].Contains("挠度") && calls[0].Contains("客户需求原文"), "parser injection");
        Require(!parsed.UsedLiveLlm && parsed.ParsedInput.RatedLoadKn == 20, "parser fallback");
        var bridge = CrossSectionEnvelopeService.GetBenchmarkPresets().Single(x => x.Key == "Test-1B").Input;
        var row = CrossSectionEnvelopeService.EvaluateSingleCandidate(bridge, 4, 6);
        var suggestion = await CrossSectionClosedLoopBridgeService.ProposeCrossLayerRepairAsync(fake, text,
            bridge, row, null, 70m, 70m, 5m, 5m, 5m);
        Require(calls.Count == 2 && !suggestion.UsedLiveLlm, "repair fallback");
        using var doc = JsonDocument.Parse(calls[1][calls[1].IndexOf('{')..]);
        var snippet = doc.RootElement.GetProperty("knowledge_excerpt").GetString()!;
        Require(snippet.Contains("来源编号") && snippet.Contains("[standards]") && snippet.Contains("挠度") &&
            snippet.Contains("[parameter_constraints]") && doc.RootElement.GetProperty("customer_text").GetString() == text, "repair injection");
        var lab = Path.GetDirectoryName(CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!;
        Require(File.Exists(Path.Combine(lab, "wave4d_screening.py")), "application script path");
        Console.WriteLine($"PASS Wave 4D-1 KB checks={count} prompts={calls.Count} fake ILlmService, offline");
    }
}
