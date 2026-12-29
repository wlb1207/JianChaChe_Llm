using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;

internal static partial class Probe
{
    // A pure, process-local stub. No HTTP client, account settings or solver.
    private sealed class AdvisorStub : ILlmService
    {
        public event Action<string>? DiagnosticLogEmitted { add { } remove { } }
        public bool IsLiveLlmAvailable { get; set; }
        public string? ParsedRequirement { get; set; }
        public List<(string System, string Question)> Calls { get; } = [];
        public string Reply { get; set; } = "按本轮条件，先复核悬臂挠度，再比较材料投入。";
        public Task<string> CompleteAgentPromptAsync(string systemPrompt, string userPrompt,
            IReadOnlyList<LlmImagePayload>? images = null, Action<string>? onStreamingDelta = null,
            CancellationToken cancellationToken = default)
        {
            Calls.Add((systemPrompt, userPrompt));
            return Task.FromResult(ParsedRequirement is not null && userPrompt.Contains("客户需求原文")
                ? ParsedRequirement : Reply);
        }
        public Task<string> ParseDesignRequirementAsync(string userInput,
            IReadOnlyList<ConversationMessage>? conversationHistory = null, LlmChatRequestOptions? requestOptions = null,
            CancellationToken cancellationToken = default) => throw new InvalidOperationException("Unexpected generic chat");
        Task<string> ILlmService.AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken) =>
            AnswerFromLocalKnowledgeAsync(evidencePrompt, cancellationToken, null);

        public Task<string> AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken = default, Action<string>? onStreamingDelta = null)
            => throw new InvalidOperationException("Unexpected generic RAG");
        public Task<LlmConnectionTestResult> TestConnectionAsync(string userInput, CancellationToken cancellationToken = default)
            => throw new InvalidOperationException("Unexpected connection");
    }

    private static async Task Wave4D1Regression(Counter meter)
    {
        var directory = Path.Combine(Output, "wave4d");
        var win = MainWindow.CreateOfflinePreview(directory);
        var vm = (MainViewModel)win.DataContext;
        const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
        var stub = new AdvisorStub();
        typeof(MainViewModel).GetField("_llmService", flags)!.SetValue(vm, stub);
        var root = (FrameworkElement)win.Content;
        T Element<T>(string name) where T : FrameworkElement => (T)win.FindName(name);
        var chat = Element<ScrollViewer>("ChatScrollViewer");
        var right = Element<ScrollViewer>("CrossSectionDrawerScrollViewer");
        var measured = new List<JsonElement>();
        int apdlCalls = 0;
        var replies = new Queue<object>();
        Func<byte[], Task<CrossSectionApdlResult>> simulate = payload =>
        {
            apdlCalls++;
            using var json = JsonDocument.Parse(payload);
            var spec = json.RootElement;
            return Task.FromResult(new CrossSectionApdlResult(true, false, 0, 0, spec.GetProperty("n1").GetInt32(),
                spec.GetProperty("n2").GetInt32(), 5863.8, 24.9, 20.97, 0.66, 5.25, 142.97, 239.9, 23.74, 2.1, 0.9,
                0.01, ["CANTILEVER_DEFLECTION_EXCEEDED", "FATIGUE"], @"E:\private-never-in-prompt"));
        };
        Func<object, Task<JsonDocument>> search = request =>
        {
            measured.Add(JsonSerializer.SerializeToElement(request));
            if (!replies.TryDequeue(out var result)) throw new InvalidOperationException("Unexpected extra search");
            return Task.FromResult(JsonDocument.Parse(JsonSerializer.Serialize(result)));
        };
        typeof(MainViewModel).GetProperty("SectionSearchRunner", flags)!.SetValue(vm, search);
        typeof(MainViewModel).GetProperty("SectionApdlRunner", flags)!.SetValue(vm, simulate);
        var advisorType = typeof(MainViewModel).Assembly.GetType("LlmWpfPrototype.Services.Design.SectionDesignAdvisorService")!;
        bool Grounded(string text, string evidence) => (bool)advisorType.GetMethod("Grounded",
            BindingFlags.NonPublic | BindingFlags.Static)!.Invoke(null, [text, evidence])!;
        var groundedEvidence = JsonSerializer.Serialize(new
        {
            bridge = new { length_mm = 16000, rated_load_kn = 20, mass_a_kg = 6000, mass_b_kg = 5331,
                mass_c_kg = 5430, mass_d_kg = 4761, angle_low = 30, angle_high = 45 },
            knowledge = "[E1] GB/T 3811-2008", question = "我认为 987654 kg", previous_question = "GB 98989-2020",
            candidates = new[] { new { option_number = 2, pi_gp = new { surrogate_rejected = true, prediction = (object?)null } } }
        });
        Require(Grounded("置信度 95%。", groundedEvidence), "4dB.grounded.confidence-percent");
        Require(Grounded("方案间质量差 669 kg。", groundedEvidence), "4dB.grounded.derived-delta");
        Require(Grounded("方案间相对差 +12.3%。", groundedEvidence), "4dB.grounded.derived-percent");
        Require(Grounded("宽度 16 m，载荷约 2.04 吨。", groundedEvidence), "4dB.grounded.unit-conversion");
        Require(Grounded("允许角度 30°–45°。", groundedEvidence), "4dB.grounded.angle-range");
        Require(Grounded("| 方案 | 质量差 (kg) | 相对差 |\n|---|---|---|\n| 基准对照 | 669 | +12.3% |", groundedEvidence)
            && !Grounded("| 方案 | 质量 (kg) |\n|---|---|\n| 基准对照 | 669 |", groundedEvidence),
            "4dB.grounded.table-difference-never-absolute");
        Require(!Grounded("方案二 预测质量 5331 kg。", groundedEvidence)
            && !Grounded("| 方案 | 质量预测 |\n|---|---|\n| 方案 2 | 域外拒判（5331 kg） |", groundedEvidence)
            && !Grounded("整车验证通过。", groundedEvidence) && !Grounded("ANSYS 实算已经完成。", groundedEvidence)
            && !Grounded("请访问 https://example.invalid", groundedEvidence),
            "4dB.grounded.no-rejected-quantity-or-false-completion");
        Require(Grounded("载荷粗略折算为 2.00 吨，精确换算约 2.04 吨。依据 GB/T 3811-2008 [E1]。", groundedEvidence) &&
            Grounded("质量从 5,430 kg 降至 4,761 kg，减少约 12.3%。", groundedEvidence),
            "4dB.grounded.engineering-units-and-grouping");
        Require(!Grounded("预测总质量 669 kg。", groundedEvidence) && !Grounded("预测应力 6000 MPa。", groundedEvidence)
            && !Grounded("预计减重 97%。", groundedEvidence) && !Grounded("预计上限 20 kg。", groundedEvidence),
            "4dB.grounded.dimension-or-absolute-mismatch");
        Require(!Grounded("方案2 预测质量 5331 kg。", groundedEvidence) &&
            !Grounded("| 方案 | 质量 kg |\n|---|---|\n| 2 | 5331 |", groundedEvidence) &&
            !Grounded("已完成 ANSYS 验证。", groundedEvidence) && !Grounded("已经通过 CAD 验证。", groundedEvidence) &&
            !Grounded("引用 GB 98989-2020。", groundedEvidence) && !Grounded("见 [E8]", groundedEvidence),
            "4dB.grounded.ood-markdown-and-claims");
        Require(!Grounded("方案1 预测质量 987654 kg。",
            groundedEvidence), "4dB.grounded.reject-fabricated-absolute");
        var layoutProbe = typeof(MainViewModel).GetMethod("IsAngleTopologyOnlyTurn", flags | BindingFlags.Static)!;
        Require((bool)layoutProbe.Invoke(null, ["把斜臂倾角调到36度，换成K型撑看看"])! &&
            (bool)layoutProbe.Invoke(null, ["38度X撑试试效果"])!, "4dB.layout.oral-turn-suffixes");
        var parsedLayout = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage("16米宽的箱梁桥，轨距4.2米，梁高3.4米");
        Require(parsedLayout.ParsedInput.DeckTotalWidthMm == 16000 &&
            parsedLayout.ParsedInput.RailGaugeMm == 4200 && parsedLayout.ParsedInput.RailMode == "fixed",
            "4dB.parser.colloquial-width-and-gauge");
        var qa = Environment.GetEnvironmentVariable("JC_WAVE4D_QA") ?? directory;
        Directory.CreateDirectory(qa);
        const int width = 1920, height = 1200;
        async Task Layout()
        {
            var size = new Size(width, height);
            root.Measure(size);
            root.Arrange(new Rect(size));
            root.UpdateLayout();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            chat.ScrollToBottom();
            right.ScrollToTop();
            root.UpdateLayout();
            await Dispatcher.Yield(DispatcherPriority.Render);
            root.UpdateLayout();
        }
        async Task Render(string name)
        {
            await Layout();
            // Render with native WPF antialiasing at 2x, then sample at 1920 x 1200.
            var bmp = new RenderTargetBitmap(width * 2, height * 2, 192, 192, PixelFormats.Pbgra32);
            var bg = new DrawingVisual();
            using (var dc = bg.RenderOpen()) dc.DrawRectangle(win.Background, null, new Rect(0, 0, width, height));
            bmp.Render(bg);
            bmp.Render(root);
            var frame = new TransformedBitmap(bmp, new ScaleTransform(.5, .5));
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(frame));
            using (var output = File.Create(Path.Combine(qa, name + ".png"))) encoder.Save(output);
            Require(frame.PixelWidth == width && frame.PixelHeight == height, "4d.ui.size." + name);
        }
        async Task Send(string message)
        {
            vm.UserInput = message;
            await vm.PrimaryActionCommand.ExecuteAsync();
            await Layout();
        }
        ChatMessage Last() => vm.ChatMessages.Last(x => !x.IsUser);
        ChatSuggestedAction Action(string kind) => Last().SuggestedActions.First(x => x.Kind == kind);
        Task Click(ChatSuggestedAction action) => vm.SectionChatActionCommand.ExecuteAsync(action);
        JsonElement Frozen()
        {
            var payload = (byte[])typeof(MainViewModel).GetMethod("CurrentGateRequest", flags)!.Invoke(vm, null)!;
            using var doc = JsonDocument.Parse(payload);
            return doc.RootElement.Clone();
        }
        const string brief = "新建断面，普通箱梁，底板宽 7.4 米，腹板顶宽 11 米，桥面总宽 16 米，梁高 3.4 米，" +
            "翼缘根厚 450 毫米，端厚 250 毫米，既有轨距 4.2 米不能改，踏板净高 2 米，额定载荷 20 kN，全断面检修。";
        var closed = new
        {
            outcome_state = "STOPPED_WITHOUT_ACCEPTANCE", candidate_evaluations = 1,
            decision_summary = new[] { "STOP · 尚需独立复核，保留原构型。" }, effects = Array.Empty<object>(),
            engineering_release = false, whole_vehicle_verified = false
        };
        var concept = new
        {
            outcome_state = "APDL_CONCEPT_PROPOSAL", candidate_evaluations = 2,
            decision_summary = new[] { "TEST · 加大弦杆惯性矩，检查悬臂挠度。", "TEST · 尝试缩短斜臂。",
                "PROPOSE_TOPOLOGY · 保留节数，比较 K 型腹杆的传力路径。" },
            effects = new[] { new { candidate_id = 2, target = "LC5", resolved = true, remaining = new[] { "FATIGUE" },
                introduced = Array.Empty<string>(), delta_kg = 38.7, feasible = false } },
            proposal_violations = new[] { new { turn = 2, code = "HARD_LOCK_VIOLATION:n2" } },
            concept_result = new { topology = "K_BRACE", arm_angle_deg = 33.5, concept_scope = "APDL_CONCEPT",
                cad_verified_domain = false, engineering_release = false, solver_started = false,
                ood_gate = new { status = CleanPiGpGateService.BorderlineActiveVerifyRequired } },
            solver_started = false, engineering_release = false, whole_vehicle_verified = false
        };
        object Relax(int from = 5, int to = 6) => new
        {
            outcome_state = "CLARIFICATION_REQUIRED", candidate_evaluations = 1,
            decision_summary = new[] { "RELAX_CONSTRAINT · 保留轨距，再比较一组满足覆盖要求的布置。" },
            constraint_relaxation_proposal = new { field = "n2", current_value = from, proposed_value = to,
                reason = "增加一个斜臂节段，重新核对覆盖距离与刚度。", requires_user_confirmation = true },
            requires_user_confirmation = true, hard_locks_modified = false, solver_started = false,
            engineering_release = false, whole_vehicle_verified = false
        };
        try
        {
            await vm.ShowDesignStepCommand.ExecuteAsync("1");
            await Layout();
            Require(vm.IsCanvasDefinition && !vm.IsExpertReviewMode && vm.CsConciseDefinitionSummary.Contains("示例参考断面") &&
                Element<Border>("CsConciseDefinitionCard").Visibility == Visibility.Visible &&
                Element<Expander>("SectionFineTuning").Visibility == Visibility.Collapsed &&
                Element<ItemsControl>("SectionChips").Visibility == Visibility.Collapsed &&
                new[] { "桥面总宽", "底板宽", "梁高", "轨距", "额定载重", "检修范围" }.All(vm.CsConciseDefinitionSummary.Contains),
                "4dB.ui.simple.step1.no-form");
            await Render("00_simple_mode_step1_clean");
            vm.SetExpertReviewModeCommand.Execute(null);
            await Layout();
            Require(Element<Border>("CsConciseDefinitionCard").Visibility == Visibility.Collapsed &&
                Element<Expander>("SectionFineTuning").Visibility == Visibility.Visible &&
                Element<ItemsControl>("SectionChips").Visibility == Visibility.Visible, "4dB.ui.expert.step1.full-form");
            vm.SetConciseDecisionModeCommand.Execute(null);
            await Send(brief + "斜臂固定为5节。");
            Require(vm.IsCanvasLayout && vm.CsSelectedN1 == 4 && vm.CsSelectedN2 == 5 && vm.CsUse3D &&
                vm.CsHardLocks.Contains("n2") && Last().SourceKind == "LocalEngine", "4d.advisor.offline.automatic");
            var first = Last();
            Require(first.SuggestedActions.Count == 5 && first.Text.Contains("5083-H116") && first.Text.Contains("80×80×6")
                && first.Text.Contains("每平方米") && first.Text.Contains("UCB95") && first.Text.Contains("域外拒判"),
                "4d.advisor.3-choices.cost-stock-ood");
            Require(!vm.IsExpertReviewMode && vm.CsPiGpHasPrediction && vm.CsPiGpTrainingPoolText.Contains("56 条 Clean")
                && vm.CsPiGpStatusText.Contains("域内") && !vm.CsShowPiGpExpertDetails &&
                Element<UniformGrid>("CsExpertSectionFields").Visibility == Visibility.Collapsed, "4d.ui.simple.step2");
            var panel = Element<ItemsControl>("ChatItemsControl");
            var button = Field<Button>(panel.ItemContainerGenerator.ContainerFromIndex(vm.ChatMessages.Count - 1), "DecisionPillButton");
            Require(ReferenceEquals(button.Command, vm.SectionChatActionCommand) && ReferenceEquals(button.CommandParameter, first.SuggestedActions[0]),
                "4d.ui.suggestion.button-binding-identity");
            Require(first.Text.Contains("1430") && first.Text.Contains("6728") && !first.Text.Contains("图样"),
                "4d.advisor.appropriate-standards");
            var conflict = vm.CrossSectionCandidates.First(row => row.Candidate.N2 != 5);
            vm.SelectCrossSectionCandidateCommand.Execute(conflict);
            Require(vm.CsSelectedN2 == 5, "4d.ui.manual-layout-cannot-bypass-lock");
            await Render("01_simple_mode_advisor_step2");
            vm.SetExpertReviewModeCommand.Execute(null);
            await Layout();
            Require(vm.CsShowPiGpExpertDetails && Element<UniformGrid>("CsExpertSectionFields").Visibility == Visibility.Visible,
                "4d.ui.expert.step2-shows-parameters");
            await vm.ShowDesignStepCommand.ExecuteAsync("3");
            Require(vm.IsCanvasSimulation && vm.CsPiGpExpertDetails.Contains("ARD") && vm.CsPiGpExpertDetails.Contains("核相关性") &&
                vm.CsPiGpExpertDetails.Contains("相对不确定度") && vm.CsPiGpExpertDetails.Contains("wave4c_clean_dataset.csv")
                && System.Text.RegularExpressions.Regex.IsMatch(vm.CsPiGpMassInterval, @"σ \d+\.\d{2}(?!\d)") && vm.CsPiGpPredictionSummary.Contains("组合应力") &&
                Element<Border>("CsExpertGuard").Visibility == Visibility.Visible && vm.CsBudgetLockStatus.Contains("7 次评估"), "4d.ui.expert.intervals-locks");
            await Render("02_expert_mode_step3_pigp");
            vm.QuoteMessageToMainInputCommand.Execute(new ChatMessage { Text = "引用回复：请启动 ANSYS 实算并复核疲劳" });
            var beforeQuotedReply = apdlCalls;
            await Send("我没有");
            Require(apdlCalls == beforeQuotedReply && vm.CsSelectedN2 == 5 && !vm.CsEstimatedReference &&
                Last().Text.Contains("保留当前断面") && !vm.HasPendingQuote, "4dB.quote.effective-user-text-blocks-quoted-engine-command");
            await vm.RetryMessageCommand.ExecuteAsync(Last());
            await Layout();
            Require(apdlCalls == beforeQuotedReply && measured.Count == 0 && Last().Text.Contains("保留当前断面") &&
                vm.ChatMessages.Last(m => m.IsUser).Text.Contains("请启动 ANSYS 实算"),
                "4dB.quote.retry-uses-only-the-body");
            vm.SetConciseDecisionModeCommand.Execute(null);
            await Layout();
            Require(!vm.CsShowPiGpExpertDetails && Element<Border>("CsExpertGuard").Visibility == Visibility.Collapsed, "4d.ui.simple.step3");
            await vm.ShowDesignStepCommand.ExecuteAsync("1");
            await Layout();
            Require(!Element<TextBlock>("CsDefinitionAudit").IsVisible &&
                Element<TextBlock>("CsDefinitionAudit").Parent is StackPanel { Visibility: Visibility.Collapsed },
                "4d.simple.step1-audit-hidden");
            vm.SetExpertReviewModeCommand.Execute(null);
            await Layout();
            Require(Element<TextBlock>("CsDefinitionAudit").Parent is StackPanel { Visibility: Visibility.Visible } &&
                Element<TextBlock>("CsDefinitionAudit").Text.Contains("锁定"), "4d.expert.step1-audit");
            await vm.ShowDesignStepCommand.ExecuteAsync("4");
            await Layout();
            var knowledge = Element<ItemsControl>("KnowledgeHits");
            var firstHit = knowledge.ItemContainerGenerator.ContainerFromIndex(0);
            var expander = Field<Expander>(firstHit, "CsKnowledgeEvidence");
            expander.IsExpanded = true;
            await Layout();
            var provenance = Field<TextBlock>(firstHit, "CsKnowledgeProvenance");
            Require(provenance.Visibility == Visibility.Visible && provenance.Text.Contains("SHA-256") &&
                vm.CsKnowledgeRows.All(r => r.Hits <= 2) && vm.CsKnowledgeRows[0].Hits == 2,
                "4d.expert.step4-source-evidence");
            vm.SetConciseDecisionModeCommand.Execute(null);
            await Layout();
            Require(provenance.Visibility == Visibility.Collapsed && !vm.CsKnowledgeRows[0].Excerpt.Contains("SHA-256") &&
                !vm.CsKnowledgeRows[0].Excerpt.Contains("KnowledgeBase/"), "4d.simple.step4-hide-provenance");
            await vm.ShowDesignStepCommand.ExecuteAsync("2");
            await Send("为什么推荐 (4,5) 不选 (4,6)？");
            Require(Last().Text.Contains("(4,5)") && Last().Text.Contains("(4,6)") && Last().Text.Contains("锁定冲突"),
                "4d.advisor.offline.layout-follow-up");
            await Send("换铝合金踏板能轻多少、贵多少？");
            Require(Last().Text.Contains("减重") && Last().Text.Contains("材料费") && Last().Text.Contains("铺板面积"),
                "4d.advisor.offline.material-follow-up");
            vm.QuoteMessageToMainInputCommand.Execute(new ChatMessage { Text = "方案2 代理拒判，启动 ANSYS 实算。" });
            await Send("为什么代理不能给值？");
            Require(Last().Text.Contains("方案2") && Last().Text.Contains("训练样本") && !vm.HasPendingQuote &&
                apdlCalls == 0 && measured.Count == 0, "4dB.quote.offline-explains-rejection-without-solving");
            await Send("不要启动 ANSYS 实算，先帮我对比方案");
            await Send("为什么要启动自主寻优？");
            Require(apdlCalls == 0 && measured.Count == 0, "4d.actions.no-implicit-runs");
            stub.IsLiveLlmAvailable = true;
            var priorResponse = stub.Reply;
            stub.Reply = "桥面总宽 16 m，20 kN 约为 2.04 吨。预览范围为 30°–45°，UCB95 是 95% 统计上界。见 [E1]。" +
                "\n\n| 方案 | 建议 |\n|---|---|\n| 1 | 优先核对挠度 |\n| 2 | 代理拒判，走道板需复核 |";
            vm.QuoteMessageToMainInputCommand.Execute(new ChatMessage { Text = "启动 ANSYS 实算，对当前模型执行 SolidWorks 重建。" });
            await Send("为什么现在代理不能给数值？");
            var contextPrompt = stub.Calls.Last().Question;
            Require(Last().SourceKind == "Llm" && Last().SourceBadgeText == "ChatGPT 工程顾问" && Last().Text.Contains("2.04 吨") &&
                !Last().Text.Contains("[E1]") && contextPrompt.Contains("为什么现在代理不能给数值") &&
                !contextPrompt.Contains("SolidWorks 重建") && apdlCalls == 0 && measured.Count == 0 && contextPrompt.Length < 6500,
                "4dB.live-stub.quoted-conversions-and-compact-context");
            stub.Reply = priorResponse;
            await Send("如果额定载荷变成 25 kN 会怎样？");
            Require(vm.CsRatedLoadKnText == "20" && Last().Text.Contains("仅讨论假设") && Last().SourceKind == "Llm" &&
                stub.Calls.Last().Question.Contains("hypothetical") && vm.CsPiGpHasPrediction,
                "4d.advisor.hypothetical-load-does-not-edit-brief");
            await Send("那它会影响寿命吗？");
            Require(stub.Calls.Last().Question.Contains("如果额定载荷") && Last().SourceKind == "Llm" && apdlCalls == 0,
                "4d.advisor.elliptical-follow-up");
            await Send("后期用起来省心吗？");
            Require(Last().SourceKind == "Llm" && stub.Calls.Last().Question.Contains("后期用起来") &&
                stub.Calls.Last().Question.Contains("那它会影响寿命吗") && stub.Calls.Last().Question.Contains("ucb95"),
                "4d.advisor.context-without-section-keywords");
            await Send("额定载荷换成 25 kN 可以吗？");
            Require(vm.CsRatedLoadKnText == "20" && Last().Text.Contains("仅讨论假设") &&
                Last().SourceKind == "Llm" && apdlCalls == 0, "4d.advisor.question-does-not-change-load");
            var saved = stub.Reply;
            stub.Reply = "方案2 预测质量 987654.32 kg。";
            await Send("能轻多少？");
            Require(Last().SourceKind == "LocalEngine" && !Last().Text.Contains("987654.32") && Last().Text.Contains("域外拒判") &&
                Last().Text.Contains("未取得可核对的在线回复"),
                "4d.advisor.ungrounded-scalar-falls-back");
            stub.Reply = "| 方案 | 质量 kg |\n|---|---|\n| 2 | 987654.32 |";
            await Send("有人说能达到 987654.32 kg，靠谱吗？");
            Require(Last().SourceKind == "LocalEngine" && !Last().Text.Contains("987654.32"),
                "4d.advisor.quoted-table-value-is-not-evidence");
            stub.Reply = "方案2 预测质量 5452 kg。";
            await Send("预测质量如何？");
            Require(Last().SourceKind == "LocalEngine" && Last().Text.Contains("域外拒判"),
                "4d.advisor.no-borrowed-estimate-for-rejected-option");
            stub.Reply = "依据 GB/T 99999-2099 可以省掉局部核算。";
            await Send("有规范依据吗？");
            Require(Last().SourceKind == "LocalEngine" && !Last().Text.Contains("99999"),
                "4d.advisor.unlisted-standard-is-not-evidence");
            stub.Reply = "已通过整车验证，engineering_release=true";
            await Send("是否可以验收这个方案？");
            Require(Last().SourceKind == "LocalEngine" && !Last().Text.Contains("engineering_release") && !Last().Text.Contains("已通过整车"),
                "4d.advisor.no-false-release");
            stub.Reply = saved;
            await Send("帮我对比这几个方案，哪个更适合海边？");
            var lastPrompt = stub.Calls.Last().Question;
            Require(Last().SourceKind == "Llm" && Last().Text.Contains(stub.Reply) && lastPrompt.Contains("海边") &&
                lastPrompt.Contains("training_pool_size") && lastPrompt.Contains("ucb95") && lastPrompt.Contains("ood_status")
                && lastPrompt.Contains("来源编号") && lastPrompt.Contains("dfm") && lastPrompt.Contains("5083-H116") &&
                !lastPrompt.Contains("private-never"), "4d.advisor.chatgpt-stub.structured-evidence");
            var menu = Last().SuggestedActions;
            await Click(menu[1]);
            var profile = Frozen().GetProperty("material_profile");
            Require(vm.IsCanvasLayout && vm.CsPiGpIsRejected && vm.CsPiGpMass == "—" && vm.CsPiGpMassUcb == "—" &&
                vm.CsPreviewMaterials.Walkway == "5083-H116" && vm.CurrentSchemeSummary.Contains("5083-H116") && vm.CsWalkwayThickness >= 5m &&
                profile.GetProperty("plate").GetString() == "5083-H116" && profile.GetProperty("plate_mm")[0].GetDecimal() == vm.CsWalkwayThickness &&
                !Last().Text.Contains("cad_verified"), "4d.adopt.mixed.matches-frozen-and-preview");
            await Send("采纳方案 3");
            Require(vm.CsChordB == 80 && vm.CsChordH == 80 && vm.CsChordT == 6 && vm.CsPreviewGeometry?.Car.N2 == 5 &&
                vm.CsPiGpHasPrediction && Last().Text.Contains("已采纳"), "4d.adopt.typed-new-section");
            await Send("采纳方案 1");
            Require(vm.CsChordH == 70 && vm.CsPiGpHasPrediction && vm.CsWalkwayThickness == 4, "4d.adopt.back-to-baseline");

            vm.ChatMessages.Clear(); // Start the independent trace illustration at the initiating request.
            await Send("启动 ANSYS 实算");
            Require(Last().Text.Contains("1430") && !Last().Text.Contains("50429") &&
                !Last().Text.Contains("CANTILEVER_DEFLECTION_EXCEEDED"), "4d.diagnosis.clause-and-plain-language");
            Require(apdlCalls == 1 && vm.IsCanvasSimulation && Last().Text.Contains("23.74") && Last().Text.Contains("20.97") &&
                stub.Calls.Last().Question.Contains("CANTILEVER_DEFLECTION_EXCEEDED") && !stub.Calls.Last().Question.Contains("private-never") &&
                Last().SuggestedActions.Single().Label == "启动 AI 自主闭环修正", "4d.apdl.real-fields-diagnosis-stub");
            var fix = Action("SectionRepair");
            replies.Enqueue(concept);
            await Click(fix);
            var trace = Last();
            Require(measured.Count == 1 && vm.IsCanvasSimulation && trace.Text.Contains("验证反馈") && trace.Text.Contains("38.7") &&
                trace.Text.Contains("护栏拦截") && trace.Text.Contains("斜臂节数") && trace.Text.Contains("概念静力方案") &&
                trace.Text.Contains("边界") && !vm.CsFrozenLayout.IsConcept && trace.SourceKind == "LlmAgent",
                "4d.trace.decisions-feedback-violations-and-preview-only");
            await Render("03_closed_loop_trace_chat");
            var traceBlocks = LlmWpfPrototype.Presentation.RagFormattedText.BuildDocument(trace.Text, null, false).Blocks
                .OfType<System.Windows.Documents.Paragraph>().Where(b => b.BorderThickness.Left > 0).ToArray();
            Require(traceBlocks.Length == 2 && traceBlocks[0].Background.ToString() != traceBlocks[1].Background.ToString() &&
                !trace.Text.Contains("APDL_CONCEPT") && trace.Text.Contains("仍需核对疲劳") &&
                trace.Text.Contains("代理门控为边界（须直算复核）"), "4dB.trace.localized-visual-callouts");
            await Click(Action("SectionConcept"));
            Require(vm.IsCanvasLayout && vm.CsFrozenLayout == new CrossSectionLayout(33.5, "K_BRACE", true) &&
                !vm.CsCanUseNativeTemplate && Last().Text.Contains("概念静力方案") && apdlCalls == 1,
                "4d.trace.explicit-concept-preview");
            vm.CsAngleMode = vm.CsAngleModes[0];
            vm.CsBraceTopology = "standard";
            await Send("帮我对比这几个方案");
            Require(!stub.Calls.Last().Question.Contains("CANTILEVER_DEFLECTION_EXCEEDED"), "4d.advisor.no-stale-apdl");
            await Send("启动 ANSYS 实算");
            await Send("那挠度呢？");
            Require(stub.Calls.Last().Question.Contains("23.74") && stub.Calls.Last().Question.Contains("latest_apdl") &&
                !stub.Calls.Last().Question.Contains("private-never"), "4d.advisor.current-apdl-in-context");
            replies.Enqueue(Relax());
            await Send("帮我解决超限");
            var approval = Action("SectionConfirm");
            Require(Last().Text.Contains("5 → 6") && Last().Text.Contains("原约束保持不变") && vm.CsSelectedN2 == 5 &&
                measured.Count == 2 && vm.CsHardLocks.Contains("n2"), "4d.relax.await-explicit-confirmation");
            await Send("同意放宽并继续寻优");
            await Send("同意放宽，N2=6，继续寻优");
            Require(Last().Text.Contains("确认按钮") && vm.CsSelectedN2 == 5 && measured.Count == 2,
                "4d.relax.typed-assignment-cannot-bypass-button");
            await Click(approval with { });
            Require(vm.CsSelectedN2 == 5 && measured.Count == 2, "4d.relax.typed-or-cloned-button-refused");
            replies.Enqueue(closed);
            await Click(approval);
            var resumed = measured.Last();
            Require(measured.Count == 3 && vm.CsSelectedN2 == 6 && vm.IsCanvasSimulation && vm.CsHardLocks.Contains("n2")
                && vm.CsHardLocks.Contains("rail_gauge") && resumed.GetProperty("design").GetProperty("n2").GetInt32() == 6
                && resumed.GetProperty("hard_locks").EnumerateArray().Any(x => x.GetString() == "n2"), "4d.relax.update-only-confirmed-and-resume");
            await Click(approval);
            Require(measured.Count == 3, "4d.relax.no-replay");
            replies.Enqueue(Relax(5, 6));
            await Send("跨层修正");
            Require(!Last().SuggestedActions.Any(x => x.Kind == "SectionConfirm") && Last().Text.Contains("拦截") &&
                vm.CsSelectedN2 == 6, "4d.relax.stale-value-rejected");
            replies.Enqueue(closed);
            await Send("自动找最轻方案");
            Require(measured.Count == 5 && measured.Last().GetProperty("goal").GetString() == "lighten", "4d.trace.lighten");
            replies.Enqueue(Relax(6, 5));
            await Send("帮我自主寻优");
            var stale = Action("SectionConfirm");
            vm.CsRatedLoadKnText = "15";
            await Click(stale);
            Require(measured.Count == 6 && vm.CsSelectedN2 == 6, "4d.relax.edited-input-rejected");
            await vm.ShowDesignStepCommand.ExecuteAsync("3");
            Require(vm.CsPiGpIsRejected && vm.CsPiGpMass == "—" && !vm.CsPiGpHasPrediction &&
                vm.CsPiGpStatusText == "域外样本 · 代理拒判，须直算 ANSYS", "4d.ood.no-scalar-15kn");
            stub.IsLiveLlmAvailable = false;
            await Send(brief + "板材锁定，弦杆截面锁定，板厚不变。");
            Require(Last().SuggestedActions.Count(x => x.Kind == "SectionAdopt") == 1 && Last().Text.Contains("板材已锁定") &&
                Last().Text.Contains("弦杆截面已锁定"), "4d.advisor.locks.remove-illegal-variants");
            await Click(menu[1]);
            Require(vm.CsChordB == 70 && vm.CsPreviewMaterials.Walkway == "Q355B" && Last().Text.Contains("已变更"), "4d.adopt.stale-button-blocked");
            await Send("采纳方案 2");
            Require(Last().Text.Contains("未修改画布") && vm.CsPreviewMaterials.Walkway == "Q355B", "4d.adopt.no-invalid-choice");
            await Send("启动 ANSYS 实算");
            Require(Last().SourceKind == "LocalEngine" && Last().Text.Contains("疲劳") && Last().Text.Contains("限值"), "4d.diagnosis.offline");
            var mismatched = JsonSerializer.SerializeToElement(new
            {
                candidate_evaluations = 2, decision_summary = new[] { "TEST · 检查板件" },
                decisions = new object[] { new { raw_decision = (object?)null },
                    new { raw_decision = new { action = "TEST", basis = "检查板件" } } },
                proposal_violations = new[] { new { turn = 1, code = "BAD_SCHEMA" } },
                effects = new[] { new { candidate_id = 2, target = "PLATE", resolved = true, delta_kg = 5 } }
            });
            var report = (string)typeof(MainViewModel).GetMethod("SectionTraceText", BindingFlags.NonPublic | BindingFlags.Static)!
                .Invoke(null, [mismatched])!;
            Require(report.Contains("第 1 轮 · 未形成有效建议") && report.Contains("第 2 轮 · 选择复核") &&
                report.IndexOf("护栏拦截", StringComparison.Ordinal) < report.IndexOf("验证反馈", StringComparison.Ordinal),
                "4d.trace.malformed-turn-does-not-shift-effect");
            var contract = System.Text.Json.Nodes.JsonNode.Parse(Frozen().GetRawText())!.AsObject();
            var typed = Frozen().GetProperty("bridge").Deserialize<BridgeCrossSectionInput>()!;
            contract["bridge"] = JsonSerializer.SerializeToNode(typed, new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower });
            contract["material_profile"]!.AsObject().Remove("p16_mm");
            bool ValidSelection() => (bool)typeof(MainViewModel).GetMethod("MatchesSelection", flags)!.Invoke(vm,
                [JsonSerializer.SerializeToElement(contract), JsonSerializer.SerializeToElement(
                    new { n1 = vm.CsSelectedN1, n2 = vm.CsSelectedN2, feasible = true, mechanics_pass = true })])!;
            Require(ValidSelection(), "4d.accept.current-bridge");
            contract["chord_mm"]![1] = 80;
            Require(!ValidSelection(), "4d.accept.locked-chord-mismatch");
            contract["chord_mm"]![1] = 70;
            contract["bridge"]!["rated_load_kn"] = 25;
            Require(!ValidSelection(), "4d.accept.frozen-load-mismatch");
            contract["bridge"]!["rated_load_kn"] = 20;
            contract["material_profile"]!["plate"] = "5083-H116";
            Require(!ValidSelection(), "4d.accept.locked-material-mismatch");

            await Send(brief + "悬吊结构质量上限 6000 kg，允许适当超重。");
            Require(vm.CsMassCapMode == MassCapMode.SoftWaivable && vm.CsMassCapScope == "suspended_model",
                "4d.relax.soft-cap-defined");
            var previous = measured.Count;
            object MassChange(string field) => new
            {
                outcome_state = "CLARIFICATION_REQUIRED", candidate_evaluations = 1,
                decision_summary = new[] { "RELAX_CONSTRAINT · 预留截面刚度余量。" },
                constraint_relaxation_proposal = new { field, current_value = 6000, proposed_value = 6250,
                    reason = "保留复核刚度所需的材料余量。", requires_user_confirmation = true },
                requires_user_confirmation = true, hard_locks_modified = false, solver_started = false,
                engineering_release = false, whole_vehicle_verified = false
            };
            replies.Enqueue(MassChange("mass_cap_hard"));
            await Send("跨层修正");
            Require(!Last().SuggestedActions.Any(a => a.Kind == "SectionConfirm") &&
                vm.CsFieldStateSummary.Contains("6000"), "4d.relax.soft-cap-wrong-field-blocked");
            replies.Enqueue(MassChange("soft_mass_cap_kg"));
            await Send("帮我自主寻优");
            var confirmMass = Action("SectionConfirm");
            Require(vm.CsFieldStateSummary.Contains("6000") && vm.CsMassCapMode == MassCapMode.SoftWaivable &&
                Last().Text.Contains("6000 → 6250"), "4d.relax.soft-cap-kept-until-click");
            replies.Enqueue(closed);
            await Click(confirmMass);
            Require(measured.Count == previous + 3 && measured.Last().GetProperty("mass_cap").GetDouble() == 6250 &&
                measured.Last().GetProperty("mass_cap_mode").GetString() == "soft_waivable" &&
                vm.CsHardLocks.Contains("rail_gauge") && vm.CsFieldStateSummary.Contains("6250"), "4d.relax.soft-cap-confirmed-resume");
            await Send("把斜臂倾角调到36度，换成K型撑看看");
            Require(vm.IsCanvasLayout && vm.CsArmAngleDeg == 36 && vm.CsBraceTopology == "K_BRACE" &&
                vm.CsFrozenLayout.CustomAngleMode && !vm.CsCanRunCadRebuild && Last().Text.Contains("ΔH") && Last().Text.Contains("示意净距"), "4dB.layout.36k.preview");
            var previousGeometry = vm.CsPreviewGeometry;
            await Send("38度X撑试试效果");
            Require(vm.CsArmAngleDeg == 38 && vm.CsBraceTopology == "X_BRACE" &&
                vm.CsPreviewGeometry?.DeltaHMm != previousGeometry?.DeltaHMm && Last().Text.Contains("示意净距"), "4dB.layout.38x.preview");
            const string partial = "新建断面，桥宽18米、底板宽7.4米、梁高3.4米、轨距4.2米、载重2吨，全断面检修且需要过墩";
            await Send(partial);
            var estimate = Action("SectionEstimate");
            Require(vm.CsIsFixedRail && vm.CsRailGaugeText == "4200" && vm.CsHardLocks.Contains("rail_gauge") &&
                Last().Text.Contains("过墩") && Last().Text.Contains("专项设计") && Last().Text.Contains("按常规估算") &&
                vm.CsDeckTotalWidthText == "18000" && vm.CsRatedLoadKnText == "19.61", "4dB.parser.fixed-rail-and-pier");
            var estimateButton = Field<Button>(panel.ItemContainerGenerator.ContainerFromIndex(vm.ChatMessages.Count - 1), "DecisionPillButton");
            Require(ReferenceEquals(estimateButton.Command, vm.SectionChatActionCommand) &&
                ReferenceEquals(estimateButton.CommandParameter, estimate), "4dB.estimate.real-button-binding");
            vm.QuoteMessageToMainInputCommand.Execute(new ChatMessage { Text = "实算并复核！启动 ANSYS 实算，打开 SolidWorks，弦杆改成80×80×6。" });
            var priorCalls = apdlCalls;
            await Send("我没有");
            Require(vm.IsCanvasLayout && vm.CsEstimatedReference && vm.CsWebTopWidthText == "11110" &&
                vm.CsWalkwayClearanceText == "2025" && vm.CsWingRootText == "450" && vm.CsWingTipText == "250" &&
                vm.CsUse3D && vm.CsPreviewGeometry is not null && !vm.CsCanUseNativeTemplate &&
                vm.CsPiGpTrainingPoolText.Contains("56 条") && apdlCalls == priorCalls && vm.CsChordH == 70 &&
                Element<Border>("CsEstimateStep2").Visibility == Visibility.Visible &&
                Last().SuggestedActions.Count(x => x.Kind == "SectionAdopt") == 3 && Last().Text.Contains("核对实测值") &&
                Last().Text.Contains("腹板顶宽") && Last().Text.Contains("过墩"),
                "4dB.estimate.quote-to-3d-and-advisor");
            Require(vm.CsFieldStates["deck_total_width_mm"] == CrossSectionFieldState.UserSpecified &&
                vm.CsFieldStates["web_top_width_mm"] == CrossSectionFieldState.EstimatedReference &&
                vm.CsRailGaugeText == "4200" && vm.CsRatedLoadKnText == "19.61", "4dB.estimate.provenance-and-locks");
            await Click(Action("SectionAdopt"));
            await vm.ShowDesignStepCommand.ExecuteAsync("3");
            await Layout();
            await vm.RunCrossSectionApdlCommand.ExecuteAsync();
            await Send("帮我自主寻优");
            Require(Element<Border>("CsEstimateStep3").Visibility == Visibility.Visible && apdlCalls == priorCalls &&
                Last().Text.Contains("核对实测值"), "4dB.estimate.no-solver-until-measured");
            await Send("腹板顶宽11米");
            Require(vm.CsEstimatedReference && !vm.CsEstimatedWarning.Contains("腹板顶宽") && vm.CsEstimatedWarning.Contains("翼缘根厚"),
                "4dB.estimate.partial-confirmation");
            await Send("踏板净高2米，翼缘根厚450毫米，端厚250毫米。");
            Require(!vm.CsEstimatedReference && vm.CsCanUseNativeTemplate, "4dB.estimate.all-dimensions-confirmed");
            await Send("我们有个16米宽的箱梁桥，海边风大容易生锈，想做一台轻一点的检查车，人走的脚踩板别发软");
            Require(vm.IsCanvasDefinition && vm.CsDeckTotalWidthText == "16000" && vm.CsBottomWidthText == "" &&
                Last().Text.Contains("防腐") && Last().Text.Contains("减重") && Last().Text.Contains("踩踏刚度"), "4dB.parser.coast-intent");
            await Click(estimate);
            Require(!vm.CsEstimatedReference && Last().Text.Contains("已变更"), "4dB.estimate.stale-button");
            await Send(partial);
            await Click(Action("SectionEstimate"));
            await Layout();
            Require(vm.IsCanvasLayout && vm.CsEstimatedReference && vm.CsPreviewGeometry is not null &&
                Last().SuggestedActions.Count(x => x.Kind == "SectionAdopt") == 3, "4dB.estimate.clicked-preview");
            await Send("新建断面，宽16米的箱梁，底板7.4米、梁高3.4米、腹板顶宽11米，翼缘根厚420毫米，仅检修梁底。");
            await Send("手头没有图纸，先按常规箱梁估算帮我出个初步方案");
            Require(vm.CsWebTopWidthText == "11000" && vm.CsWingRootText == "420" && vm.CsRatedLoadKnText == "15" &&
                vm.CsIsFreeRail && vm.CsEstimatedWarning.Contains("自由布轨") && vm.CsEstimatedWarning.Contains("15 kN") &&
                vm.CsInspectSoffit && !vm.CsInspectWeb && !vm.CsInspectWing, "4dB.estimate.respect-specified-fields");
            await Send("新建断面，普通箱梁，桥面总宽16米，海边需要轻一点，脚踩板别发软。");
            await Send("没有");
            Require(vm.CsEstimatedReference && vm.CsIsFreeRail && vm.CsPreviewGeometry is not null &&
                vm.CsEstimatedWarning.Contains("梁高") && Last().SuggestedActions.Count(x => x.Kind == "SectionAdopt") == 3 &&
                Last().Text.Contains("防腐") && Last().Text.Contains("踩踏刚度"), "4dB.estimate.width-only-3-options");
            stub.IsLiveLlmAvailable = true;
            stub.ParsedRequirement = """{"rail_mode":"free","rail_gauge_mm":null,"deck_total_width_mm":null}""";
            stub.Reply = "桥宽 16 m，额定载荷 20 kN（约 2.04 吨）。建议先核实净距和材料供货 [E1]。" +
                "\n\n| 方案 | 悬挂质量预测 | UCB95 上界 | 说明 |\n|---|---|---|---|\n" +
                "| 1 | 5452 kg | 5986 kg | 基准 |\n| 2 | 域外拒判 | 待实算 | 每平方米减重 18.1 kg |\n" +
                "| 3 | 6121 kg | 6788 kg | 与基准相比质量增加 669 kg（+12.3%） |\n\n95% 统计上界仅供预筛。";
            var beforeLive = stub.Calls.Count;
            await Send(brief + "斜臂固定为5节。");
            Require(stub.Calls.Count == beforeLive + 2 && vm.IsCanvasLayout && vm.CsRailGaugeText == "4200" &&
                vm.CsDeckTotalWidthText == "16000" && vm.CsBottomWidthText == "7400" && vm.CsGirderHeightText == "3400" &&
                !vm.CsEstimatedReference && Last().SourceBadgeText == "ChatGPT 工程顾问" &&
                Last().Text.Contains("669 kg") && Last().Text.Contains("12.3%") &&
                Last().SuggestedActions.Count(a => a.Kind == "SectionAdopt") == 3,
                "4dB.live-stub.full-brief-through-parser-and-comparison");
            await Send(partial);
            stub.Reply = "先做几何初筛，核实航道和过墩机构的独立要求。";
            await Send("我没有");
            Require(vm.CsEstimatedReference && vm.IsCanvasLayout && vm.CsRailGaugeText == "4200" &&
                vm.CsWebTopWidthText == "11110" && vm.CsPreviewGeometry is not null && Last().SourceKind == "Llm" &&
                Last().Text.Contains("常规箱梁暂估参考") && Last().SuggestedActions.Count == 3 &&
                stub.Calls.Last().Question.Contains("核对实测值") && stub.Calls.Last().Question.Contains("过墩"),
                "4dB.live-stub.partial-brief-through-preview");
            Require(replies.Count == 0, "4d.all.no-unused-mock-replies");
            Require(meter.Http == 0, "4d.all.offline-no-http");
            File.WriteAllText(Path.Combine(directory, "wave4d_checks.json"), JsonSerializer.Serialize(new
            {
                tests = Tests.Where(t => t.StartsWith("4d.") || t.StartsWith("4dB.")), mock_prompts = stub.Calls.Count, mock_apdl = apdlCalls,
                mock_search = measured.Count, http = meter.Http, real_solver = false, engineering_release = false,
                whole_vehicle_verified = false
            }));
        }
        finally { win.Close(); }
    }
}
