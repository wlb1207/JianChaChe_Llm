using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Design;

public sealed record GuardrailValidationResult(
    bool Passed,
    IReadOnlyList<string> Violations,
    string FeedbackText);

public sealed record LlmCustomTargetSynthesisResult(
    bool Succeeded,
    FiveDomainParameterTarget? TargetParameters,
    string SchemeLabel,
    string Thought,
    bool SelfCorrected,
    IReadOnlyList<string> GuardrailNotes,
    string ErrorMessage = "");

public sealed record LlmReflectionTurnResult(
    bool Succeeded,
    PostSolveDiagnosisResult? Diagnosis,
    string ContourObservation,
    bool Converged,
    string ErrorMessage = "");

public sealed record LlmAutonomousOptimizationResult(
    bool Succeeded,
    bool Converged,
    string UserGoal,
    string ReceiptMarkdown,
    FiveDomainVerificationReport? FinalReport,
    LlmOptimizationTrajectoryRecord Trajectory)
{
    public string? ClosedLoopStatus { get; init; }
    public ClosedLoopBudgetState? BudgetState { get; init; }
}

/// <summary>
/// Genuine LLM-Driven ReAct / Tool-Use Closed-Loop Structural Design Agent.
/// - The LLM owns engineering reasoning, multi-objective trade-offs, arbitrary 8-domain parameter synthesis,
///   multimodal 3D contour diagnosis, self-correction after physical violations, and convergence decisions.
/// - Deterministic C# modules serve strictly as Physics Grounding Tools (local ANSYS 18.0 solver,
///   SolidWorks 8-domain transactional actuator) and Hard Safety / Zero-Interference Guardrails.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "大模型 ReAct 自主闭环寻优",
    "智能体寻优",
    "结合多模态三维云图反思、历史经验检索与 PI-GP 超域不确定性门控，在物理红线护栏下自主多轮迭代调整结构尺寸与材质并调用实算收敛。",
    Order = 40)]
public static class LlmDesignAgentService
{
    private const double BaselineMassKg = 5587.65;
    private const int MaxInnerSelfCorrectionRetries = 2;

    /// <summary>Strict 3B entry point shared by autonomous and review-revise calls.</summary>
    public static ClosedLoopEntryValidationResult ValidateClosedLoopEntry(
        ClosedLoopBudget budget,
        IReadOnlyDictionary<string, object?> proposal,
        IReadOnlyDictionary<string, object?> hardLocks,
        CleanPiGpGateInput oodInput)
    {
        var budgetResult = Wave3BClosedLoopGovernance.ValidateBudgets(budget);
        var locks = Wave3BClosedLoopGovernance.ValidateHardLocks(proposal, hardLocks);
        var finite = double.IsFinite(oodInput.MaxArdDistance) && oodInput.MaxArdDistance >= 0
            && oodInput.MaxKernelCorrelation is >= 0 and <= 1
            && double.IsFinite(oodInput.RelativePredictionUncertainty) && oodInput.RelativePredictionUncertainty >= 0;
        var ood = CleanPiGpGateService.Evaluate(oodInput with { InDesignDomain = finite && oodInput.InDesignDomain });
        var error = !budgetResult.IsValid ? budgetResult.ErrorCode
            : !locks.IsValid ? locks.ErrorCode
            : budget.DecisionBudget == 0 || budget.EvaluationBudget == 0
                ? Wave3BClosedLoopGovernance.BudgetExhausted : string.Empty;
        return new ClosedLoopEntryValidationResult(
            string.IsNullOrEmpty(error), error, budget, locks, ood,
            string.IsNullOrEmpty(error) && ood.AllowSurrogateDecision, ood.RequiresDirectAnsys);
    }

    private static readonly string[] NegativePrefixes =
    [
        "不要", "别", "取消", "不用", "不需要", "暂不", "不想"
    ];

    private static readonly string[] QuestionIndicators =
    [
        "?", "？", "怎么实现", "原理是什么", "是什么意思", "为什么", "吗"
    ];

    private static readonly Regex MaxRoundsRegex = new(
        @"(?:最多|跑|迭代|寻优)?\s*(?<n>[1-3])\s*轮",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    /// <summary>
    /// Detects when the user asks the LLM Agent to autonomously iterate over real ANSYS 18.0 solves (ReAct closed-loop).
    /// </summary>
    public static bool IsAutonomousOptimizationCommand(string? userInput, out int requestedMaxRounds)
    {
        requestedMaxRounds = 3;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (NegativePrefixes.Any(p => text.StartsWith(p, StringComparison.OrdinalIgnoreCase)) ||
            QuestionIndicators.Any(q => text.Contains(q, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        var hasAutonomousLoopCue =
            (text.Contains("自主", StringComparison.Ordinal) &&
             (text.Contains("寻优", StringComparison.Ordinal) ||
              text.Contains("优化", StringComparison.Ordinal) ||
              text.Contains("迭代", StringComparison.Ordinal) ||
              text.Contains("实算", StringComparison.Ordinal) ||
              text.Contains("设计", StringComparison.Ordinal))) ||
            (text.Contains("多轮", StringComparison.Ordinal) &&
             (text.Contains("寻优", StringComparison.Ordinal) ||
              text.Contains("优化", StringComparison.Ordinal) ||
              text.Contains("迭代", StringComparison.Ordinal) ||
              text.Contains("实算", StringComparison.Ordinal))) ||
            (text.Contains("闭环", StringComparison.Ordinal) &&
             (text.Contains("寻优", StringComparison.Ordinal) ||
              text.Contains("优化", StringComparison.Ordinal) ||
              text.Contains("迭代", StringComparison.Ordinal))) ||
            text.Contains("自动寻优", StringComparison.Ordinal) ||
            text.Contains("自动优化", StringComparison.Ordinal) ||
            text.Contains("自动调参", StringComparison.Ordinal) ||
            text.Contains("迭代优化", StringComparison.Ordinal) ||
            text.Contains("逐步优化", StringComparison.Ordinal) ||
            text.Contains("优化出最优", StringComparison.Ordinal) ||
            text.Contains("算出最优", StringComparison.Ordinal) ||
            text.Contains("跑出最优", StringComparison.Ordinal) ||
            text.Contains("找最优", StringComparison.Ordinal) ||
            text.Contains("大模型寻优", StringComparison.Ordinal) ||
            text.Contains("大模型自主", StringComparison.Ordinal) ||
            text.Contains("大模型设计最优", StringComparison.Ordinal) ||
            text.Contains("AI自主优化", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("ReAct", StringComparison.OrdinalIgnoreCase);

        if (!hasAutonomousLoopCue)
        {
            var hasDesignGoal =
                text.Contains("减重", StringComparison.Ordinal) ||
                text.Contains("轻量化", StringComparison.Ordinal) ||
                text.Contains("提载", StringComparison.Ordinal) ||
                text.Contains("提刚", StringComparison.Ordinal) ||
                text.Contains("抗风", StringComparison.Ordinal);
            var hasSolveAndOptimizeCue =
                (text.Contains("最优方案", StringComparison.Ordinal) || text.Contains("最优解", StringComparison.Ordinal)) &&
                (text.Contains("实算", StringComparison.Ordinal) ||
                 text.Contains("仿真", StringComparison.Ordinal) ||
                 text.Contains("ANSYS", StringComparison.OrdinalIgnoreCase) ||
                 text.Contains("算完", StringComparison.Ordinal) ||
                 text.Contains("验证", StringComparison.Ordinal));
            hasAutonomousLoopCue = hasDesignGoal && hasSolveAndOptimizeCue;
        }

        if (!hasAutonomousLoopCue)
        {
            return false;
        }

        var roundMatch = MaxRoundsRegex.Match(text);
        if (roundMatch.Success && int.TryParse(roundMatch.Groups["n"].Value, out var n) && n is >= 1 and <= 3)
        {
            requestedMaxRounds = n;
        }

        return true;
    }

    public static CorrosionEnvironmentLevel InferCorrosionLevel(string? text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return CorrosionEnvironmentLevel.Moderate;
        }

        if (text.Contains("强腐蚀", StringComparison.Ordinal) ||
            text.Contains("严重腐蚀", StringComparison.Ordinal) ||
            text.Contains("沿海高湿", StringComparison.Ordinal) ||
            text.Contains("盐雾", StringComparison.Ordinal) ||
            text.Contains("跨海", StringComparison.Ordinal))
        {
            return CorrosionEnvironmentLevel.Severe;
        }

        if (text.Contains("轻腐蚀", StringComparison.Ordinal) ||
            text.Contains("干燥室内", StringComparison.Ordinal))
        {
            return CorrosionEnvironmentLevel.Mild;
        }

        return CorrosionEnvironmentLevel.Moderate;
    }

    public static string FormatCorrosionLabel(CorrosionEnvironmentLevel level) => level switch
    {
        CorrosionEnvironmentLevel.Severe => "强腐蚀（GB/T 3811 闭口管壁厚 ≥ 6.0 mm）",
        CorrosionEnvironmentLevel.Mild => "轻腐蚀（焊接防烧穿下限 ≥ 3.5 mm）",
        _ => "中腐蚀（GB/T 3811 室外桥梁常态，闭口管壁厚 ≥ 4.0 mm）"
    };

    /// <summary>
    /// Deterministic Physics &amp; Zero-Interference Guardrail Validator.
    /// Never silently mutates the LLM's proposal; instead returns exact engineering violations
    /// so the LLM itself reflects and self-corrects in the ReAct loop.
    /// </summary>
    public static GuardrailValidationResult ValidateParametersAgainstGuardrails(
        FiveDomainParameterTarget target,
        CorrosionEnvironmentLevel corrosion,
        bool enforceStandardCatalog = false)
    {
        var violations = new List<string>();
        var effectivePlateCode = target.EffectivePlateMaterialCode;
        var matCheck = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            target.TrussMaterialCode,
            target.PortalMaterialCode,
            string.IsNullOrWhiteSpace(target.GuardrailMaterialCode) ? target.TrussMaterialCode : target.GuardrailMaterialCode,
            effectivePlateCode);
        if (!matCheck.IsValid)
        {
            violations.AddRange(matCheck.Errors);
        }

        var trussMat = VehicleMaterialCatalogService.GetMaterial(target.TrussMaterialCode, "Q355B");
        var plateMat = VehicleMaterialCatalogService.GetMaterial(
            effectivePlateCode,
            target.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");

        if (target.UpperB < 60m || target.UpperB > 100m || target.UpperH < 60m || target.UpperH > 100m)
        {
            violations.Add($"G1 上弦杆外廓 {target.UpperB:0.#}×{target.UpperH:0.#} mm 超出零干涉红管补偿允许范围 [60, 100] mm。");
        }
        if (target.LowerB < 60m || target.LowerB > 100m || target.LowerH < 60m || target.LowerH > 100m)
        {
            violations.Add($"G2 下弦杆外廓 {target.LowerB:0.#}×{target.LowerH:0.#} mm 超出零干涉联动允许范围 [60, 100] mm。");
        }

        decimal minWall;
        string corrDesc;
        if (trussMat.IsAluminum)
        {
            minWall = corrosion switch
            {
                CorrosionEnvironmentLevel.Severe => Math.Max(5.0m, trussMat.MinWallSevereMm),
                CorrosionEnvironmentLevel.Mild => Math.Max(3.5m, trussMat.MinWallMildMm),
                _ => Math.Max(4.0m, trussMat.MinWallModerateMm)
            };
            corrDesc = $"{trussMat.Code} 铝合金结构最小壁厚要求（GB 50429 / JT/T 1430 强制 ≥ {minWall:0.#} mm）";
        }
        else
        {
            minWall = corrosion switch
            {
                CorrosionEnvironmentLevel.Severe => 6.0m,
                CorrosionEnvironmentLevel.Mild => 3.5m,
                _ => 4.0m
            };
            corrDesc = corrosion switch
            {
                CorrosionEnvironmentLevel.Severe => "强腐蚀环境（GB/T 3811 表 34 强制 ≥ 6.0 mm）",
                CorrosionEnvironmentLevel.Mild => "轻腐蚀焊接防烧穿下限（≥ 3.5 mm）",
                _ => "中腐蚀室外桥梁常态（GB/T 3811 表 34 强制 ≥ 4.0 mm）"
            };
        }

        void CheckTubeWall(string label, decimal wall, decimal minOuter)
        {
            if (wall < minWall)
            {
                violations.Add($"{label} 壁厚 {wall:0.#} mm 违反{corrDesc}。");
            }
            if (wall > 8.0m)
            {
                violations.Add($"{label} 壁厚 {wall:0.#} mm 超过 Tier 1 闭口管白名单上限 8.0 mm。");
            }
            if (wall > minOuter / 4m)
            {
                violations.Add($"{label} 壁厚 {wall:0.#} mm 超过截面最小外廓 {minOuter:0.#} mm 的 1/4 几何合理上限。");
            }
        }

        CheckTubeWall("G1 上弦杆", target.UpperT, Math.Min(target.UpperB, target.UpperH));
        CheckTubeWall("G2 下弦杆", target.LowerT, Math.Min(target.LowerB, target.LowerH));
        CheckTubeWall("G2C 70系端柱", target.Col70T, 70m);
        CheckTubeWall("G3 主桁架50系腹杆", target.WebT, 50m);
        CheckTubeWall("G4 端部塔架与爬梯", target.TowerT, 50m);

        var isAluminumPlate = plateMat.IsAluminum || target.PlateMatRatio < 0.6;
        if (!isAluminumPlate)
        {
            var steelPlateMin = Math.Max(3.5m, plateMat.MinWalkwayPlateMm);
            if (target.PlateMidT < steelPlateMin || target.PlateIncT < steelPlateMin)
            {
                violations.Add($"G6 {plateMat.Code} 钢走道花纹板厚度({target.PlateMidT:0.#}/{target.PlateIncT:0.#} mm)低于 {steelPlateMin:0.#} mm。" +
                    WalkwayPlateMechanicsService.DescribeBendingPrecheck(plateMat.Code, target.PlateMidT, target.PlateIncT, target.StandingLoadN));
            }
            if (target.PlateMidT > 8.0m || target.PlateIncT > 8.0m)
            {
                violations.Add($"G6 {plateMat.Code} 钢走道板厚度({target.PlateMidT:0.#}/{target.PlateIncT:0.#} mm)超出上限 8.0 mm。");
            }
        }
        else
        {
            var alPlateMin = Math.Max(5.0m, plateMat.MinWalkwayPlateMm);
            if (target.PlateMidT < alPlateMin || target.PlateIncT < alPlateMin)
            {
                violations.Add($"G6 {plateMat.Code} 铝花纹走道板厚度({target.PlateMidT:0.#}/{target.PlateIncT:0.#} mm)低于局部防塌安全下限 {alPlateMin:0.#} mm。");
            }
            if (target.PlateMidT > 8.0m || target.PlateIncT > 8.0m)
            {
                violations.Add($"G6 {plateMat.Code} 铝走道板厚度超出上限 8.0 mm。");
            }
        }

        if (target.EffectivePlateKickT < 2.0m || target.EffectivePlateKickT > 6.0m)
        {
            violations.Add($"G6 防坠踢脚板厚度 {target.EffectivePlateKickT:0.#} mm 超出零干涉工艺范围 [2.0, 6.0] mm。");
        }

        if (target.PortalTw > 10.0m)
        {
            violations.Add($"G5 上部 H150 门架腹板厚度 tw={target.PortalTw:0.#} mm > 10.0 mm：实测会挤压横连 9 号槽钢引发 6 处刚性穿模干涉。");
        }
        if (target.PortalTw < 7.0m)
        {
            violations.Add($"G5 上部 H150 门架腹板厚度 tw={target.PortalTw:0.#} mm 低于最小抗剪安全下限 7.0 mm。");
        }
        if (target.PortalTf < 5.5m || target.PortalTf > 8.5m)
        {
            violations.Add($"G5 上部 H150 门架翼缘厚度 tf={target.PortalTf:0.#} mm 超出零干涉联动修切允许范围 [5.5, 8.5] mm。");
        }

        if (target.GuardrailB < 30.0m || target.GuardrailB > 40.0m)
        {
            violations.Add($"G7 安全护栏外廓边长 {target.GuardrailB:0.#} mm 超出端距防穿模补偿允许范围 [30, 40] mm。");
        }
        if (target.GuardrailT < 2.5m || target.GuardrailT > 4.5m)
        {
            violations.Add($"G7 {target.GuardrailB:0.#}×{target.GuardrailB:0.#} 安全护栏壁厚 {target.GuardrailT:0.#} mm 超出零干涉允许范围 [2.5, 4.5] mm。");
        }

        if (target.FlangeT < 16.0m || target.FlangeT > 24.0m)
        {
            violations.Add($"G8 分段对接法兰板厚度 {target.FlangeT:0.#} mm 超出零干涉允许范围 [16.0, 24.0] mm。");
        }

        if (target.RatedLiveLoadKg < 800.0 || target.RatedLiveLoadKg > 4000.0)
        {
            violations.Add($"额定活载 {target.RatedLiveLoadKg:0} kg 超出本车结构校核允许范围 [800, 4000] kg。");
        }

        if (target.WindPressurePa < 80.0 || target.WindPressurePa > 350.0)
        {
            violations.Add($"工作风压 {target.WindPressurePa:0} Pa 超出本车抗风校核允许范围 [80, 350] Pa。");
        }

        if (enforceStandardCatalog)
        {
            var dfm = GbT6728SectionCatalogService.EvaluateTargetManufacturability(target, corrosion);
            if (!dfm.AllStandardStock)
            {
                foreach (var item in dfm.NonStandardItems)
                {
                    violations.Add($"【可制造性/国标现货约束】{item}");
                }
            }
        }

        if (violations.Count == 0)
        {
            return new GuardrailValidationResult(true, [], "全部通过物理规范与 SolidWorks 总装零干涉硬护栏。");
        }

        var feedback = "【确定性物理与零干涉护栏拦截（请修正以下违约项后重新输出 JSON）】\n" +
                       string.Join("\n", violations.Select((v, i) => $"{i + 1}. {v}"));
        return new GuardrailValidationResult(false, violations, feedback);
    }

    /// <summary>
    /// Lets the LLM synthesize an arbitrary custom 8-domain parameter target for any natural-language simulation goal,
    /// with deterministic guardrail self-correction if the LLM violates any physical/interference redline.
    /// </summary>
    public static async Task<LlmCustomTargetSynthesisResult> SynthesizeCustomVerificationTargetAsync(
        ILlmService llmService,
        string userRequest,
        DesignProjectRecord? activeProject,
        CorrosionEnvironmentLevel corrosion,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(llmService);
        var current = activeProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var baseTarget = current.ToParameterTarget();
        var systemPrompt = BuildParameterSynthesisSystemPrompt(corrosion, current);
        var guardrailNotes = new List<string>();
        var selfCorrected = false;

        var promptBuilder = new StringBuilder();
        promptBuilder.AppendLine(BuildEightDomainSpaceContext(current, corrosion));
        promptBuilder.AppendLine();
        promptBuilder.AppendLine($"【用户本轮设计/实算需求】：{userRequest}");
        promptBuilder.AppendLine("请自主推理并输出一组最贴合用户需求的整车 8 域自定义参数组合（严格按 JSON 格式返回，不得受限于固定预设）。");

        for (var attempt = 0; attempt <= MaxInnerSelfCorrectionRetries; attempt++)
        {
            var raw = await llmService.CompleteAgentPromptAsync(
                systemPrompt,
                promptBuilder.ToString(),
                images: null,
                onStreamingDelta: null,
                cancellationToken: cancellationToken);

            if (!TryParseProposalJson(raw, baseTarget, out var thought, out var schemeLabel, out var target, out _))
            {
                if (attempt < MaxInnerSelfCorrectionRetries)
                {
                    promptBuilder.AppendLine("\n【系统格式反馈】：上一次回复未包含合法 JSON 参数块，请严格仅输出指定 JSON 对象。");
                    continue;
                }

                return new LlmCustomTargetSynthesisResult(false, null, string.Empty, string.Empty, selfCorrected, guardrailNotes, "大模型返回的参数方案 JSON 解析失败。");
            }

            var validation = ValidateParametersAgainstGuardrails(target, corrosion);
            if (validation.Passed)
            {
                return new LlmCustomTargetSynthesisResult(
                    true,
                    target,
                    string.IsNullOrWhiteSpace(schemeLabel) ? "大模型自主定制整车8域方案" : schemeLabel,
                    thought,
                    selfCorrected,
                    guardrailNotes);
            }

            selfCorrected = true;
            guardrailNotes.AddRange(validation.Violations);
            if (attempt < MaxInnerSelfCorrectionRetries)
            {
                promptBuilder.AppendLine($"\n【第 {attempt + 1} 次拟定方案被物理护栏驳回】：");
                promptBuilder.AppendLine(validation.FeedbackText);
                promptBuilder.AppendLine("请严格修正违约参数并重新输出合法 JSON。");
            }
            else
            {
                return new LlmCustomTargetSynthesisResult(
                    false,
                    null,
                    schemeLabel,
                    thought,
                    selfCorrected,
                    guardrailNotes,
                    "大模型经多次自修正仍存在物理护栏违约：" + string.Join("；", validation.Violations));
            }
        }

        return new LlmCustomTargetSynthesisResult(false, null, string.Empty, string.Empty, selfCorrected, guardrailNotes, "未能生成有效参数方案。");
    }

    /// <summary>
    /// Genuine Multimodal Simulation-in-the-Loop LLM Reflection:
    /// Feeds real ANSYS 18.0 metrics (LC1~LC5, per-domain stresses, portal stress, modal f1..f6, mass)
    /// AND the rendered 3D Displacement + Von Mises Stress PNG contours directly to the LLM so the LLM itself
    /// writes the engineering diagnosis, interprets contour hotspots, and proposes custom next-round parameters.
    /// </summary>
    public static async Task<LlmReflectionTurnResult> ReflectOnSimulationAsync(
        ILlmService llmService,
        FiveDomainVerificationReport report,
        string? userGoal = null,
        IReadOnlyList<ChatImageAttachment>? contourAttachments = null,
        CancellationToken cancellationToken = default,
        Action<string>? onProgress = null)
    {
        ArgumentNullException.ThrowIfNull(llmService);
        ArgumentNullException.ThrowIfNull(report);

        if (!report.Succeeded)
        {
            return new LlmReflectionTurnResult(false, null, string.Empty, false, "ANSYS 实算未成功，跳过大模型反思。");
        }

        var state = FiveDomainStateRecord.FromParameterTarget(report.TargetParameters, report.SchemeLabel);
        var contourPayloads = LoadContourImagesForLlm(report, contourAttachments);
        var usedMultimodal = contourPayloads.Count > 0;
        var degradedFromMultimodalTimeout = false;
        var systemPrompt = BuildReflectionSystemPrompt(report.CorrosionLevel, usedMultimodal, state);
        var userPrompt = BuildReflectionObservationPrompt(report, userGoal, contourPayloads);

        try
        {
            string raw;
            try
            {
                raw = await llmService.CompleteAgentPromptAsync(
                    systemPrompt,
                    userPrompt,
                    images: usedMultimodal ? contourPayloads : null,
                    onStreamingDelta: null,
                    cancellationToken: cancellationToken);
            }
            catch (Exception ex) when (usedMultimodal && ex is not OperationCanceledException && !cancellationToken.IsCancellationRequested)
            {
                // Multimodal contour reflection timed out or hit transient gateway stall -> retry as fast text-only numeric reflection.
                degradedFromMultimodalTimeout = true;
                usedMultimodal = false;
                onProgress?.Invoke("⚠️ 3D 云图多模态反思超时，正在自动降级为纯数值快速反思...");
                var numericSystemPrompt = BuildReflectionSystemPrompt(report.CorrosionLevel, hasImages: false, state);
                var numericUserPrompt = BuildReflectionObservationPrompt(report, userGoal, attachedImages: null);
                try
                {
                    raw = await llmService.CompleteAgentPromptAsync(
                        numericSystemPrompt,
                        numericUserPrompt,
                        images: null,
                        onStreamingDelta: null,
                        cancellationToken: cancellationToken);
                }
                catch (Exception retryEx) when (IsTransientGatewayError(retryEx) && !cancellationToken.IsCancellationRequested)
                {
                    onProgress?.Invoke("⚠️ 云端网关瞬时波动（5xx），2 秒后自动重试纯数值反思...");
                    await Task.Delay(TimeSpan.FromSeconds(2), cancellationToken);
                    raw = await llmService.CompleteAgentPromptAsync(
                        numericSystemPrompt,
                        numericUserPrompt,
                        images: null,
                        onStreamingDelta: null,
                        cancellationToken: cancellationToken);
                }
            }

            var diagSource = usedMultimodal
                ? "大模型多模态云图实算反思"
                : degradedFromMultimodalTimeout
                    ? "大模型纯数值降级反思（云图超时自动重试）"
                    : "大模型实算数值反思";
            if (!TryParseReflectionJson(raw, report.TargetParameters, out var contourObs, out var diagMarkdown, out var converged, out var nextTarget, out var nextLabel, out var nextActionLabel, out var rationale))
            {
                // Graceful prose fallback (still 100% genuine LLM output!)
                var cleanProse = SanitizeNoPaths(raw);
                return new LlmReflectionTurnResult(
                    true,
                    new PostSolveDiagnosisResult(cleanProse, null, null, null, diagSource),
                    string.Empty,
                    report.CompliancePassed);
            }

            FiveDomainParameterTarget? validatedNext = null;
            string? validatedNextLabel = null;
            string? validatedActionLabel = null;
            var guardrailWarning = string.Empty;

            if (nextTarget is not null && nextTarget != report.TargetParameters)
            {
                var check = ValidateParametersAgainstGuardrails(nextTarget, report.CorrosionLevel);
                if (check.Passed)
                {
                    validatedNext = nextTarget;
                    validatedNextLabel = string.IsNullOrWhiteSpace(nextLabel)
                        ? (report.CompliancePassed ? "大模型反思推荐的下一轮优化方案" : "大模型反思推荐的合规修正方案")
                        : nextLabel;
                    validatedActionLabel = string.IsNullOrWhiteSpace(nextActionLabel)
                        ? (report.CompliancePassed ? "🤖 一键实算大模型推荐的下一轮参数" : "🛠️ 一键实算大模型合规修正方案")
                        : nextActionLabel;
                }
                else
                {
                    guardrailWarning = $"\n  - *（物理护栏提示：大模型初步拟定的下一轮参数触及硬约束，已暂不生成一键执行按钮：{string.Join("；", check.Violations)}）*";
                }
            }

            var sb = new StringBuilder();
            if (!string.IsNullOrWhiteSpace(contourObs))
            {
                sb.AppendLine($"**3D 云图判读**：{SanitizeNoPaths(contourObs)}");
                sb.Append("  - **综合诊断与调参思路**：");
            }
            sb.Append(SanitizeNoPaths(diagMarkdown));
            if (!string.IsNullOrWhiteSpace(rationale) && !diagMarkdown.Contains(rationale, StringComparison.Ordinal))
            {
                sb.Append($"（调参依据：{SanitizeNoPaths(rationale)}）");
            }
            if (validatedNext is not null)
            {
                var nextState = FiveDomainStateRecord.FromParameterTarget(validatedNext, "LLM反思推荐");
                sb.Append($"\n  - **大模型拟定下一轮 8 域目标**：{nextState.CompactSummary} · 活载 {validatedNext.RatedLiveLoadKg:0} kg。");
            }
            else if (converged && report.CompliancePassed)
            {
                sb.Append("\n  - **收敛判定**：大模型判定当前方案已达到目标与裕度的良好平衡，可直接预演同步改模到 SolidWorks。");
            }
            if (!string.IsNullOrWhiteSpace(guardrailWarning))
            {
                sb.Append(guardrailWarning);
            }

            var diagnosis = new PostSolveDiagnosisResult(
                SummaryMarkdown: sb.ToString().Trim(),
                SuggestedNextTarget: validatedNext,
                SuggestedNextLabel: validatedNextLabel,
                SuggestedNextActionLabel: validatedActionLabel,
                DiagnosisSource: diagSource);

            return new LlmReflectionTurnResult(true, diagnosis, contourObs, converged);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            return new LlmReflectionTurnResult(false, null, string.Empty, false, ex.Message);
        }
    }

    /// <summary>
    /// Genuine Multi-Round LLM-Driven ReAct Closed-Loop Optimization (up to 3 ANSYS 18.0 rounds):
    /// Round k: LLM Think &amp; Propose custom 8-domain JSON -&gt; Deterministic Guardrail Check (with LLM self-correction on violation)
    ///          -&gt; Real ANSYS 18.0 Batch Solve &amp; 3D Contour Render -&gt; LLM Multimodal Reflection &amp; Convergence Decision.
    /// </summary>
    public static async Task<LlmAutonomousOptimizationResult> RunAutonomousOptimizationLoopAsync(
        ILlmService llmService,
        string userGoal,
        DesignProjectRecord? activeProject,
        CorrosionEnvironmentLevel corrosion,
        int maxRounds,
        Func<FiveDomainVerificationRequest, CancellationToken, Task<FiveDomainVerificationReport>> solveRunner,
        Action<string>? onProgress = null,
        CancellationToken cancellationToken = default,
        EngineeringDatabaseService? experienceDb = null,
        bool enforceStandardCatalog = false,
        bool enableSurrogatePreFlightGate = false,
        ClosedLoopAgentPolicy? closedLoop = null)
    {
        ArgumentNullException.ThrowIfNull(llmService);
        ArgumentNullException.ThrowIfNull(solveRunner);

        var loopStopwatch = System.Diagnostics.Stopwatch.StartNew();
        var clampedMaxRounds = Math.Clamp(maxRounds, 1, 3);
        var currentState = activeProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var currentTarget = currentState.ToParameterTarget();
        var trajectory = new LlmOptimizationTrajectoryRecord
        {
            ExecutedAt = DateTime.Now,
            UserGoal = userGoal.Trim(),
            CorrosionLevel = FormatCorrosionLabel(corrosion),
            MaxRounds = clampedMaxRounds
        };

        // Loop 4: Cross-project positive & negative experience memory from SQLite DB
        // The historical GP has no layout inputs. Section-design snapshots use the joint FE path.
        bool fixedTemplateGp = activeProject?.CrossSectionDesign is null && closedLoop is null;
        int decisions = 0, evaluations = 0, revisions = 0;
        string? stopCode = null;
        if (closedLoop is { IsValid: false })
            stopCode = Wave3BClosedLoopGovernance.InputIncomplete;

        bool CanContinue(bool deciding)
        {
            if (closedLoop is null) return true;
            if (stopCode != null) return false;
            var limits = closedLoop.Budget;
            if ((deciding && decisions >= limits.DecisionBudget) || evaluations >= limits.EvaluationBudget
                || (evaluations > 0 && revisions >= limits.RevisionBudget))
            {
                stopCode = Wave3BClosedLoopGovernance.BudgetExhausted;
                return false;
            }
            return true;
        }
        var activeDb = experienceDb ?? EngineeringDatabaseService.AmbientOverrideForTests;
        if (activeDb is null)
        {
            try
            {
                if (File.Exists(EngineeringDatabaseService.ResolveDefaultDatabasePath()))
                {
                    activeDb = EngineeringDatabaseService.Default;
                }
            }
            catch
            {
                activeDb = null;
            }
        }

        ReActExperienceMemoryResult? expMemory = null;
        if (activeDb is not null)
        {
            try
            {
                expMemory = activeDb.BuildReActExperienceMemory(userGoal, currentState, corrosion);
            }
            catch
            {
                expMemory = null;
            }
        }

        FiveDomainVerificationReport? lastReport = null;
        FiveDomainVerificationReport? bestCompliantReport = null;
        var lastRoundReflectionFailed = false;
        var historyNotes = new List<string>();
        var systemPrompt = BuildParameterSynthesisSystemPrompt(corrosion, currentState);
        FiveDomainParameterTarget? carryNextTargetFromReflection = null;
        string? carryNextThoughtFromReflection = null;

        for (var round = 1; round <= clampedMaxRounds && CanContinue(true); round++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            onProgress?.Invoke($"🤖 第 {round}/{clampedMaxRounds} 轮 ReAct 闭环：大模型正在推理并拟定整车 8 域自定义参数...");

            var roundRecord = new LlmOptimizationRoundRecord { RoundNumber = round };
            FiveDomainParameterTarget? acceptedTarget = null;
            string schemeLabel = $"LLM 第 {round} 轮自主寻优方案";
            string thought = string.Empty;

            if (round > 1 && carryNextTargetFromReflection is not null)
            {
                var preCheck = ValidateParametersAgainstGuardrails(carryNextTargetFromReflection, corrosion, enforceStandardCatalog);
                if (preCheck.Passed)
                {
                    acceptedTarget = carryNextTargetFromReflection;
                    thought = carryNextThoughtFromReflection ?? $"基于第 {round - 1} 轮 ANSYS 实算与云图反思自主调整参数。";
                    carryNextTargetFromReflection = null;
                    carryNextThoughtFromReflection = null;
                }
            }

            if (acceptedTarget is null)
            {
                var warmStartBlock = round == 1
                    ? CombineWarmStartAndExperienceMemory(
                        fixedTemplateGp ? FiveDomainSurrogateModelService.BuildSurrogateWarmStartBlock(userGoal, activeProject, corrosion, activeDb)
                                        : "跨断面设计不采用固定模板代理预测。请以联合求解和对应有限元实算为准。",
                        expMemory?.PromptBlock)
                    : string.Empty;
                var proposePrompt = BuildAutonomousRoundPrompt(userGoal, currentState, corrosion, round, clampedMaxRounds, historyNotes, warmStartBlock);
                var prevImages = lastReport is not null ? LoadContourImagesForLlm(lastReport, null) : [];

                for (var attempt = 0; attempt <= MaxInnerSelfCorrectionRetries; attempt++)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    if (!CanContinue(true)) break;
                    decisions++;
                    var raw = await llmService.CompleteAgentPromptAsync(
                        systemPrompt,
                        proposePrompt,
                        images: attempt == 0 && prevImages.Count > 0 ? prevImages : null,
                        onStreamingDelta: null,
                        cancellationToken: cancellationToken);

                    if (!TryParseProposalJson(raw, currentTarget, out var parsedThought, out var parsedLabel, out var proposedTarget, out _))
                    {
                        if (attempt < MaxInnerSelfCorrectionRetries)
                        {
                            proposePrompt += "\n【格式纠偏】：请严格仅返回一个包含 thought、scheme_label、parameters 的 JSON 对象。";
                            continue;
                        }
                        break;
                    }

                    thought = parsedThought;
                    if (!string.IsNullOrWhiteSpace(parsedLabel))
                    {
                        schemeLabel = parsedLabel;
                    }

                    var check = ValidateParametersAgainstGuardrails(proposedTarget, corrosion, enforceStandardCatalog);
                    if (check.Passed)
                    {
                        // Optional PI-GP 95% chance-constrained pre-flight gate (before spending ~60s on real ANSYS):
                        // only intercepts once on attempt == 0 when PI-GP is >95% certain proposal violates redlines.
                        if (fixedTemplateGp && enableSurrogatePreFlightGate && attempt == 0 && activeDb is not null)
                        {
                            var preGate = FiveDomainSurrogateModelService.Predict(
                                proposedTarget, corrosion, historicalRecords: null, experienceDb: activeDb, useExperienceDb: true);
                            if (preGate.SurrogateBackend.Contains("PI-GP", StringComparison.OrdinalIgnoreCase) &&
                                !preGate.AllCompliant &&
                                preGate.ChanceConstrainedPassProbPct < 5.0)
                            {
                                roundRecord.GuardrailPassedInitially = false;
                                var uqWarn = $"PI-GP 95% 机会约束预筛高危预警（达标概率 {preGate.ChanceConstrainedPassProbPct:0.0}% < 5%）：LC2 预估 {preGate.Lc2StressMpa:0.0} MPa（UCB95={preGate.Lc2StressUcb95Mpa:0.0}）/ 挠度 {preGate.Lc2DeflectionMm:0.00} mm（UCB95={preGate.Lc2DeflUcb95Mm:0.00}），{preGate.NonComplianceSummary}";
                                roundRecord.GuardrailFeedbackNotes.Add(uqWarn);
                                roundRecord.SelfCorrectedByLlm = true;
                                onProgress?.Invoke($"🛡️ 第 {round}/{clampedMaxRounds} 轮：PI-GP 机会约束预筛拦截高危超限初稿（P_safe={preGate.ChanceConstrainedPassProbPct:0.0}%），引导大模型先纠偏再送 ANSYS...");
                                proposePrompt += $"\n\n【第 {attempt + 1} 次提议触发 PI-GP 95% 机会约束预筛拦截（避免无效耗时的 ANSYS 求解）】：\n- {uqWarn}\n请立即调大主桁架截面或调整板厚后再输出修正后的 8 域 JSON 参数。";
                                continue;
                            }
                        }

                        acceptedTarget = proposedTarget;
                        break;
                    }

                    roundRecord.GuardrailPassedInitially = false;
                    roundRecord.GuardrailFeedbackNotes.AddRange(check.Violations);
                    if (attempt < MaxInnerSelfCorrectionRetries)
                    {
                        roundRecord.SelfCorrectedByLlm = true;
                        onProgress?.Invoke($"🛡️ 第 {round}/{clampedMaxRounds} 轮：物理护栏拦截越界参数，正在反馈约束由大模型自主修正...");
                        proposePrompt += $"\n\n【第 {attempt + 1} 次提议被确定性物理/零干涉护栏拦截】：\n{check.FeedbackText}\n请你自己反思上述工程违约项，重新生成完全合规的 8 域 JSON 参数。";
                    }
                }
            }

            if (acceptedTarget is null)
            {
                roundRecord.Thought = string.IsNullOrWhiteSpace(thought) ? "本轮未能获得通过物理护栏的有效 JSON 参数。" : thought;
                roundRecord.AnsysSucceeded = false;
                trajectory.Rounds.Add(roundRecord);
                break;
            }

            Dictionary<string, object?>? guardedValues = null;
            if (closedLoop is not null)
            {
                if (!CanContinue(false)) break;
                guardedValues = new Dictionary<string, object?>(closedLoop.ProjectValues(acceptedTarget))
                {
                    ["chord_h_mm"] = Math.Max(acceptedTarget.UpperH, acceptedTarget.LowerH),
                    ["truss_material"] = acceptedTarget.TrussMaterialCode,
                    ["plate_material"] = acceptedTarget.EffectivePlateMaterialCode
                };
                var entry = ValidateClosedLoopEntry(closedLoop.Budget, guardedValues, closedLoop.HardLocks,
                    closedLoop.GateForCandidate(acceptedTarget));
                if (!entry.Allowed)
                {
                    stopCode = entry.ErrorCode;
                    roundRecord.GuardrailFeedbackNotes.Add(stopCode);
                    trajectory.Rounds.Add(roundRecord);
                    break;
                }
                onProgress?.Invoke(entry.DirectAnsysRequired
                    ? $"{entry.OodGate.OodStatus}，跳过代理预筛，进入实算。"
                    : "Clean PI-GP 仅供候选排序，最终仍需实算。");
            }
            roundRecord.Thought = thought;
            roundRecord.ProposedParameters = FiveDomainStateRecord.FromParameterTarget(acceptedTarget, $"LLM第{round}轮拟定");

            FiveDomainSurrogatePrediction? roundPreUq = null;
            try
            {
                roundPreUq = !fixedTemplateGp ? null : FiveDomainSurrogateModelService.Predict(
                    acceptedTarget, corrosion, historicalRecords: null, experienceDb: activeDb, useExperienceDb: activeDb is not null);
            }
            catch
            {
                roundPreUq = null;
            }

            if (roundPreUq is not null && roundPreUq.SurrogateBackend.Contains("PI-GP", StringComparison.OrdinalIgnoreCase))
            {
                onProgress?.Invoke($"🔬 第 {round}/{clampedMaxRounds} 轮：已通过护栏，PI-GP 预筛 LC2≈{roundPreUq.Lc2StressMpa:0.0} MPa（UCB95={roundPreUq.Lc2StressUcb95Mpa:0.0}）/ {roundPreUq.Lc2DeflectionMm:0.00} mm（UCB95={roundPreUq.Lc2DeflUcb95Mm:0.00}，达标概率 {roundPreUq.ChanceConstrainedPassProbPct:0.0}%），正在调用本机 ANSYS 18.0 实算...");
            }
            else
            {
                onProgress?.Invoke($"🔬 第 {round}/{clampedMaxRounds} 轮：已通过物理护栏，正在调用本机 ANSYS 18.0 实算并渲染 3D 云图...");
            }
            var verifyReq = new FiveDomainVerificationRequest(
                CaseLabel: $"llm_react_r{round}",
                SchemeLabel: $"{schemeLabel}（第 {round} 轮）",
                ScenarioTag: $"LLM_REACT_R{round}",
                TargetParameters: acceptedTarget,
                CorrosionLevel: corrosion,
                ResolutionSource: $"llm_react_round_{round}",
                IncludeModal: true,
                RenderContours: true,
                IncludeShellContours: true);

            if (evaluations > 0) revisions++;
            evaluations++;
            var report = await solveRunner(verifyReq, cancellationToken);
            lastReport = report;
            roundRecord.AnsysSucceeded = report.Succeeded;
            roundRecord.AnsysElapsedMs = report.ElapsedMs;

            if (!report.Succeeded)
            {
                roundRecord.LlmReflection = $"本机 ANSYS 求解异常：{SanitizeNoPaths(report.ErrorMessage)}";
                trajectory.Rounds.Add(roundRecord);
                break;
            }

            roundRecord.MassTotalKg = report.MassTotalKg;
            roundRecord.DeltaMassKg = report.DeltaMassKg;
            roundRecord.Lc1StressMpa = report.Lc1StressMpa;
            roundRecord.Lc1DeflectionMm = report.Lc1DeflectionMm;
            roundRecord.Lc2StressMpa = report.Lc2StressMpa;
            roundRecord.Lc2DeflectionMm = report.Lc2DeflectionMm;
            roundRecord.Lc2WindSwayMm = report.Lc2WindSwayMm;
            roundRecord.Lc4StressMpa = report.Lc4StressMpa;
            roundRecord.Lc5LiveDeflectionMm = report.Lc5LiveDeflectionMm;
            roundRecord.CompliancePassed = report.CompliancePassed;
            if (closedLoop is not null && guardedValues is not null)
            {
                // A preflight estimate can never override a larger verified mass.
                guardedValues["mass_kg"] = report.MassTotalKg;
                var actual = Wave3BClosedLoopGovernance.ValidateHardLocks(guardedValues, closedLoop.HardLocks);
                if (!actual.IsValid)
                {
                    stopCode = actual.ErrorCode;
                    roundRecord.CompliancePassed = false;
                    roundRecord.GuardrailFeedbackNotes.Add(stopCode);
                    trajectory.Rounds.Add(roundRecord);
                    break;
                }
            }
            if (report.CompliancePassed &&
                (bestCompliantReport is null || IsBetterCompliantSolution(report, bestCompliantReport, userGoal)))
            {
                bestCompliantReport = report;
            }

            onProgress?.Invoke($"🧠 第 {round}/{clampedMaxRounds} 轮：ANSYS 实算完成（{report.MassTotalKg:0.0} kg，LC2 {report.Lc2StressMpa:0.0} MPa / {report.Lc2DeflectionMm:0.00} mm），大模型正在结合 3D 云图反思...");
            if (closedLoop is not null && (decisions >= closedLoop.Budget.DecisionBudget
                || bestCompliantReport is null && (evaluations >= closedLoop.Budget.EvaluationBudget
                                                   || revisions >= closedLoop.Budget.RevisionBudget)))
            {
                trajectory.Rounds.Add(roundRecord);
                if (bestCompliantReport is null) stopCode = Wave3BClosedLoopGovernance.BudgetExhausted;
                break;
            }
            decisions++;
            var reflection = await ReflectOnSimulationAsync(
                llmService,
                report,
                userGoal,
                contourAttachments: null,
                cancellationToken: cancellationToken,
                onProgress: onProgress);

            var reflectionFailedThisRound = false;
            if (reflection.Succeeded && reflection.Diagnosis is not null)
            {
                report = report with { AutoDiagnosis = reflection.Diagnosis };
                lastReport = report;
                roundRecord.ContourObservation = reflection.ContourObservation;
                roundRecord.LlmReflection = reflection.Diagnosis.SummaryMarkdown;
                roundRecord.LlmConverged = reflection.Converged && report.CompliancePassed;

                if (report.CompliancePassed &&
                    (bestCompliantReport is null ||
                     ReferenceEquals(bestCompliantReport.TargetParameters, report.TargetParameters) ||
                     IsBetterCompliantSolution(report, bestCompliantReport, userGoal)))
                {
                    bestCompliantReport = report;
                }

                if (!roundRecord.LlmConverged && reflection.Diagnosis.SuggestedNextTarget is not null)
                {
                    carryNextTargetFromReflection = reflection.Diagnosis.SuggestedNextTarget;
                    carryNextThoughtFromReflection = $"承接第 {round} 轮大模型实算反思：{reflection.Diagnosis.SuggestedNextLabel}";
                }
            }
            else
            {
                reflectionFailedThisRound = true;
                roundRecord.LlmReflection =
                    $"大模型反思超时/降级（{SanitizeNoPaths(reflection.ErrorMessage)}）：本轮 ANSYS 18.0 实算已完成（悬挂总重 {report.MassTotalKg:0.0} kg，LC2 {report.Lc2StressMpa:0.0} MPa / {report.Lc2DeflectionMm:0.00} mm，{(report.CompliancePassed ? "各项规范指标均合规" : "存在超限告警")}），但未由大模型签发最终收敛判定。";
                roundRecord.LlmConverged = false;
            }
            lastRoundReflectionFailed = reflectionFailedThisRound;

            trajectory.Rounds.Add(roundRecord);
            var uqNoteHist = roundPreUq is not null && roundPreUq.SurrogateBackend.Contains("PI-GP", StringComparison.OrdinalIgnoreCase)
                ? $" | PI-GP预筛: LC2={roundPreUq.Lc2StressMpa:0.0}(UCB95={roundPreUq.Lc2StressUcb95Mpa:0.0})MPa/{roundPreUq.Lc2DeflectionMm:0.00}(UCB95={roundPreUq.Lc2DeflUcb95Mm:0.00})mm, P_safe={roundPreUq.ChanceConstrainedPassProbPct:0.0}%"
                : string.Empty;
            historyNotes.Add(
                $"第 {round} 轮 | 参数={roundRecord.ProposedParameters.CompactSummary} (活载{acceptedTarget.RatedLiveLoadKg:0}kg){uqNoteHist} | " +
                $"实算: 总重={report.MassTotalKg:0.0}kg ({report.DeltaMassKg:+0.0;-0.0}kg), LC1={report.Lc1StressMpa:0.0}MPa/{report.Lc1DeflectionMm:0.00}mm, " +
                $"LC2={report.Lc2StressMpa:0.0}MPa/{report.Lc2DeflectionMm:0.00}mm/风摆{report.Lc2WindSwayMm:0.00}mm, 合规={(report.CompliancePassed ? "通过" : "不通过")} | " +
                $"反思={Truncate(roundRecord.LlmReflection, 160)}");

            if (roundRecord.LlmConverged)
            {
                trajectory.Converged = true;
                break;
            }

            if (reflectionFailedThisRound && report.CompliancePassed)
            {
                // Cloud LLM reflection timed out even after text-only fallback; stop cleanly with honest non-converged verdict instead of stalling another round.
                break;
            }
        }

        var chosenFinal = bestCompliantReport ?? lastReport;
        if (chosenFinal is not null)
        {
            trajectory.FinalParameters = FiveDomainStateRecord.FromParameterTarget(chosenFinal.TargetParameters, "LLM闭环收敛方案");
            trajectory.FinalVerdict = trajectory.Converged && chosenFinal.CompliancePassed
                ? $"历经 {trajectory.Rounds.Count} 轮 ReAct 实算由大模型判定收敛（总重 {chosenFinal.MassTotalKg:0.0} kg，LC2 {chosenFinal.Lc2StressMpa:0.0} MPa / {chosenFinal.Lc2DeflectionMm:0.00} mm，全部合规）"
                : chosenFinal.CompliancePassed
                    ? (lastRoundReflectionFailed
                        ? $"完成 {trajectory.Rounds.Count} 轮 ReAct 实算且最佳方案已全部合规（总重 {chosenFinal.MassTotalKg:0.0} kg，LC2 {chosenFinal.Lc2StressMpa:0.0} MPa / {chosenFinal.Lc2DeflectionMm:0.00} mm；末轮反思超时降级未签发收敛，可直接采纳或继续寻优）"
                        : $"完成 {trajectory.Rounds.Count} 轮 ReAct 实算并筛选出更优合规方案（总重 {chosenFinal.MassTotalKg:0.0} kg，LC2 {chosenFinal.Lc2StressMpa:0.0} MPa / {chosenFinal.Lc2DeflectionMm:0.00} mm；已达轮次上限，可直接采纳或继续寻优）")
                    : $"完成 {trajectory.Rounds.Count} 轮实算探索，末轮仍存红线告警，建议继续迭代。";
        }
        else
        {
            trajectory.FinalVerdict = "本轮大模型闭环寻优未能完成有效 ANSYS 求解。";
        }

        if (closedLoop is not null && bestCompliantReport is null && stopCode is null
            && (evaluations >= closedLoop.Budget.EvaluationBudget || decisions >= closedLoop.Budget.DecisionBudget
                || evaluations > 0 && revisions >= closedLoop.Budget.RevisionBudget))
            stopCode = Wave3BClosedLoopGovernance.BudgetExhausted;
        if (stopCode == Wave3BClosedLoopGovernance.BudgetExhausted && bestCompliantReport is not null)
            stopCode = null;
        if (closedLoop is not null && bestCompliantReport is null && stopCode is null)
            stopCode = Wave3BClosedLoopGovernance.MappingReviewRequired;
        if (stopCode is not null)
            trajectory.FinalVerdict = $"{stopCode}，已实算 {evaluations} 个候选。";
        loopStopwatch.Stop();
        if (activeDb is not null)
        {
            try
            {
                long? finalSampleId = null;
                if (chosenFinal is { Succeeded: true })
                {
                    var fp = EngineeringDatabaseService.ComputeParameterFingerprint(
                        chosenFinal.TargetParameters,
                        chosenFinal.CorrosionLevel,
                        FiveDomainApdlVerificationService.ReviewedTemplateSha256);
                    var hit = activeDb.TryFindCachedSample(chosenFinal.TargetParameters, chosenFinal.CorrosionLevel);
                    if (hit is not null)
                    {
                        finalSampleId = hit.Id;
                    }
                    else
                    {
                        finalSampleId = activeDb.RecordVerificationReport(
                            chosenFinal,
                            sourceKind: "ansys_live",
                            projectId: activeProject?.Id ?? string.Empty);
                    }
                }

                activeDb.RecordOptimizationTrajectory(
                    projectId: activeProject?.Id ?? string.Empty,
                    trajectory: trajectory,
                    usedExperienceMemory: !string.IsNullOrWhiteSpace(expMemory?.PromptBlock),
                    finalSampleId: finalSampleId,
                    totalElapsedMs: loopStopwatch.ElapsedMilliseconds);
            }
            catch
            {
                // Non-fatal: never interrupt ReAct completion due to auxiliary experience DB logging
            }
        }

        var receiptMarkdown = FormatAutonomousLoopMarkdown(trajectory, chosenFinal);
        return new LlmAutonomousOptimizationResult(
            Succeeded: stopCode is null && chosenFinal is { Succeeded: true },
            Converged: trajectory.Converged,
            UserGoal: userGoal,
            ReceiptMarkdown: receiptMarkdown,
            FinalReport: chosenFinal,
            Trajectory: trajectory)
        {
            ClosedLoopStatus = stopCode,
            BudgetState = closedLoop is null ? null : new ClosedLoopBudgetState(
                closedLoop.Budget.DecisionBudget, closedLoop.Budget.EvaluationBudget, closedLoop.Budget.RevisionBudget,
                decisions, evaluations, revisions, carryNextTargetFromReflection is null ? 0 : 1,
                chosenFinal is null ? null : JsonSerializer.SerializeToElement(new
                {
                    chosenFinal.MassTotalKg, chosenFinal.CompliancePassed, chosenFinal.ScenarioTag
                }))
        };
    }

    private static string CombineWarmStartAndExperienceMemory(string? surrogateWarmStart, string? experienceBlock)
    {
        var hasSurrogate = !string.IsNullOrWhiteSpace(surrogateWarmStart);
        var hasExp = !string.IsNullOrWhiteSpace(experienceBlock);
        if (hasSurrogate && hasExp)
        {
            return surrogateWarmStart + "\n\n" + experienceBlock;
        }
        return hasExp ? experienceBlock! : (surrogateWarmStart ?? string.Empty);
    }

    private static string BuildParameterSynthesisSystemPrompt(CorrosionEnvironmentLevel corrosion, FiveDomainStateRecord current)
    {
        var materialSummary = VehicleMaterialCatalogService.FormatMaterialProfileCompact(current);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(current.EffectivePlateMaterialCode, current.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        return
            $"你是桥梁检查车（JC-GD-NG，7.348 m 双侧大悬臂；当前已选材料配置：{materialSummary}）的智能结构设计大模型 Agent（ReAct 决策大脑）。" +
            "你的职责是根据用户自然语言工程目标、当前整车 8 域参数与实时选材配置以及历史 ANSYS 18.0 真实仿真反馈，自主推理并生成任意合法的 8 域自定义数值参数组合（不要机械照搬固定预设，要针对当前材料特性及用户的活载、刚度、风载、减重或防腐需求做工程权衡）。" +
            $"当前腐蚀环境约束：{FormatCorrosionLabel(corrosion)}。" +
            "注意：默认继承项目当前材料卡，若用户明确要求换材（如改用 6061-T6/6082-T6 铝桁架或 Q390B/5083-H116 等已入库牌号）可通过 truss_material/portal_material/guardrail_material/plate_material 同步调整；支持正方管或矩形强轴截面 upper_b/upper_h∈[60,100]，护栏外廓 guardrail_b∈[30,40]。" +
            "你必须严格仅输出一个合法 JSON 对象（可用 ```json 包裹，不要在 JSON 外输出多余散文），字段如下：\n" +
            "{\n" +
            "  \"thought\": \"简明工程推理过程（说明各域受力权衡、为什么要这样定制参数）\",\n" +
            "  \"scheme_label\": \"为本轮自定义方案起一个清晰的中文短名称\",\n" +
            "  \"parameters\": {\n" +
            $"    \"upper_b\": {current.UpperB:0.#}, \"upper_h\": {current.UpperH:0.#}, \"upper_t\": {current.UpperT:0.#},\n" +
            $"    \"lower_b\": {current.LowerB:0.#}, \"lower_h\": {current.LowerH:0.#}, \"lower_t\": {current.LowerT:0.#},\n" +
            $"    \"col70_t\": {current.Col70T:0.#}, \"web_t\": {current.WebT:0.#}, \"tower_t\": {current.TowerT:0.#},\n" +
            $"    \"plate_mid_t\": {current.PlateMidT:0.#}, \"plate_inc_t\": {current.PlateIncT:0.#}, \"plate_kick_t\": {current.EffectivePlateKickT:0.#}, \"plate_material\": \"{plateMat.Code}\",\n" +
            $"    \"truss_material\": \"{current.TrussMaterialCode}\", \"portal_material\": \"{current.PortalMaterialCode}\", \"guardrail_material\": \"{(string.IsNullOrWhiteSpace(current.GuardrailMaterialCode) ? current.TrussMaterialCode : current.GuardrailMaterialCode)}\",\n" +
            $"    \"rated_live_load_kg\": {current.RatedLiveLoadKg:0}, \"wind_pressure_pa\": {(current.WindPressurePa > 10.0 ? current.WindPressurePa : 125.0):0},\n" +
            $"    \"portal_tf\": {current.PortalTf:0.#}, \"portal_tw\": {current.PortalTw:0.#},\n" +
            $"    \"guardrail_b\": {current.GuardrailB:0.#}, \"guardrail_t\": {current.GuardrailT:0.#}, \"flange_t\": {current.FlangeT:0.#}\n" +
            "  }\n" +
            "}\n" +
            $"其中 truss_material 支持已入库可焊结构材（Q355B/Q390B/Q420B/Q235B/6061-T6/6082-T6 等，未要求换材时保持当前 {current.TrussMaterialCode}）；portal_material 须为结构钢（如 Q355B/Q390B）；plate_material 支持精确牌号（Q355B/5052-H32/5083-H116/3003/304/316L）或 \"steel\" / \"aluminum\"（钢板 ≥3.5 mm、铝板 ≥5.0 mm，3003 ≥6.0 mm）；plate_kick_t 为非踩踏防坠踢脚板厚度（SolidWorks 5件实体 273.7 kg；APDL 简化质点 95.4 kg，允许独立减薄至 2.0~6.0 mm）。所有尺寸单位均为 mm，活载单位 kg，风压单位 Pa。";
    }

    private static string BuildReflectionSystemPrompt(CorrosionEnvironmentLevel corrosion, bool hasImages, FiveDomainStateRecord state)
    {
        var materialSummary = VehicleMaterialCatalogService.FormatMaterialProfileCompact(state);
        return
            $"你是桥梁检查车（JC-GD-NG；当前材料配置：{materialSummary}）有限元后处理与结构优化大模型 Agent。" +
            "你将收到本机 ANSYS 18.0 真实求解的多工况力学数据" +
            (hasImages ? "以及同步渲染的真实 LC2 全彩 3D 位移云图和等效应力云图图像" : string.Empty) +
            "。请直接基于真实物理数据" +
            (hasImages ? "和图像中可见的变形/应力热点分布" : string.Empty) +
            "完成深度工程反思，判断当前方案是否已收敛到理想平衡点；若存在超限红线或明显减重/增刚潜力，请由你自主拟定下一轮整车 8 域自定义参数。" +
            $"当前腐蚀环境约束：{FormatCorrosionLabel(corrosion)}。" +
            "硬约束提醒：上/下弦方管或矩形强轴管 B,H∈[60,100]；闭口管壁厚中腐蚀≥4.0/强腐蚀≥6.0(铝≥5.0)/上限8.0；钢走道板≥3.5、铝走道板≥5.0（3003铝板满足LC7 3.5kN踩踏建议≥6.0、Q235B/304≥4.5）、防坠踢脚板 plate_kick_t∈[2.0,6.0]；门架 H150 tf∈[5.5,8.5], tw∈[7.0,10.0]；护栏外廓∈[30,40]、壁厚∈[2.5,4.5]；法兰∈[16,24]。" +
            "请严格输出一个合法 JSON 对象：\n" +
            "{\n" +
            "  \"contour_observation\": \"结合3D位移/应力/走道板LC7云图热点分布的简要工程观察（无图时可留空字符串）\",\n" +
            "  \"diagnosis\": \"基于真实 ANSYS 指标（含LC7踩踏壳单元真解、抗倾覆/屈曲安全审计与造价）的工程受力诊断（瓶颈域、冗余域、挠度/应力安全裕度）\",\n" +
            "  \"converged\": true或false,\n" +
            "  \"suggested_next_label\": \"若未收敛，给下一轮自定义方案命名；已收敛填 null\",\n" +
            "  \"suggested_next_action_label\": \"若未收敛，给按钮起简短名称如 '🤖 一键实算大模型推荐的下一轮参数'；已收敛填 null\",\n" +
            "  \"rationale\": \"若给出下一轮参数，简述调整机理\",\n" +
            "  \"suggested_next_parameters\": null 或完整8域参数对象（字段同 upper_b/upper_h/upper_t/lower_b/lower_h/lower_t/col70_t/web_t/tower_t/plate_mid_t/plate_inc_t/plate_kick_t/plate_material/truss_material/portal_material/guardrail_material/rated_live_load_kg/wind_pressure_pa/portal_tf/portal_tw/guardrail_b/guardrail_t/flange_t）\n" +
            "}";
    }

    private static string BuildEightDomainSpaceContext(FiveDomainStateRecord current, CorrosionEnvironmentLevel corrosion)
    {
        var trussMat = VehicleMaterialCatalogService.GetMaterial(current.TrussMaterialCode, "Q355B");
        var plateMat = VehicleMaterialCatalogService.GetMaterial(current.EffectivePlateMaterialCode, current.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            current.TrussMaterialCode, current.PortalMaterialCode, current.GuardrailMaterialCode, current.EffectivePlateMaterialCode);
        var sb = new StringBuilder();
        sb.AppendLine("【JC-GD-NG 桥梁检查车完整 8 域可调参数空间与物理约束】");
        sb.AppendLine($"- 当前分部位材料配置：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(current)}（主桁架 E={trussMat.ElasticModulusMpa:0} MPa, ρ={trussMat.DensityKgPerM3:0} kg/m³；走道板当前牌号={plateMat.Code}）");
        sb.AppendLine("- 平台全钢 Q355B 母型参考锚点（70×70×5，1600 kg 活载，ANSYS 18.0 BC3 + 29板 SHELL181 实算）：悬挂总重 5587.7 kg，LC1 满载 85.4 MPa / 挠度 10.42 mm，LC2 偏载+6级风 111.5 MPa / 挠度 15.20 mm / 侧摆 14.44 mm，LC5 纯活载 2.34 mm，一阶预应力自振频率 1.271 Hz。" +
                      (!string.Equals(trussMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase)
                          ? $"（注：当前项目主桁架已切换为 {trussMat.Code}，上述数据仅为平台全钢对照锚点，请严格按下方 {trussMat.Code} 限值与本轮实算数据决策！）"
                          : string.Empty));
        sb.AppendLine($"- 当前材质许用限值（{trussMat.Code}）：LC1 ≤ {trussMat.AllowableComboAMpa:0.0} MPa、LC2 ≤ {trussMat.AllowableComboBMpa:0.0} MPa、LC4(1.5×静载) ≤ {trussMat.AllowableComboCMpa:0.0} MPa；悬臂总挠度 ≤ {matVal.CantileverTotalDeflectionLimitMm:0.00} mm，纯活载挠度 LC5 ≤ {matVal.CantileverLiveDeflectionLimitMm:0.00} mm（JT/T 1430 {(trussMat.IsAluminum ? "L'/250" : "L'/400")}）。");
        sb.AppendLine("- 8 域零干涉参数范围（SolidWorks 714 实例总装实测白名单，可在合法区间内自由组合）：");
        sb.AppendLine("  1. G1 主桁架上弦杆 (upper_b, upper_h, upper_t)：仅推荐 GB/T 6728-2025 现货方矩管（方管 60/70/75/80/90/100，强轴矩管 60×80 / 60×100 / 80×100，严禁拟定 90×100 等市场无现货断面；常规壁厚 4.0/4.5/5.0/6.0/8.0 mm）；提升外高 H 降挠度效率比最高。");
        sb.AppendLine("  2. G2 主桁架下弦杆 (lower_b, lower_h, lower_t)：同 GB/T 6728-2025 现货方矩管（60~100 mm，常规壁厚 4.0/4.5/5.0/6.0/8.0 mm）。");
        sb.AppendLine("  3. G2C 70系端柱 (col70_t)：外廓锁定 70×70，现货壁厚 4.0/4.5/5.0/6.0 mm。");
        sb.AppendLine("  4. G3 主桁架50系腹杆 (web_t)：外廓锁定 50×50（扩外廓穿模），现货壁厚 4.0/4.5/5.0/6.0 mm（无 7mm 现货管；LC2 峰值应力常见部位）。");
        sb.AppendLine("  5. G4 悬臂端部塔架与爬梯 (tower_t)：外廓锁定 50×50，现货壁厚 4.0/4.5/5.0/6.0 mm（受力极低 η<10%，悬臂端减重能同步改善悬臂挠度！）。");
        sb.AppendLine("  6. G5 上部固定/活动门架 H150 (portal_tf, portal_tw)：外廓锁定 150×150，翼缘 tf∈[5.5, 8.5] mm、腹板 tw∈[7.0, 10.0] mm（自动联动修切 24 件内焊加劲肋，严禁 tw>10）。");
        sb.AppendLine($"  7. G6 走道花纹板三分区 (plate_mid_t, plate_inc_t, plate_kick_t, plate_material)：支持中跨平铺板、斜段踏步板、5件防坠踢脚板(SolidWorks实体 273.7 kg / APDL质点 95.4 kg)独立分调；踩踏区钢板(\"steel\") 3.5~8.0 mm（Q235B/304 建议≥4.5），铝合金板(\"aluminum\"，当前牌号 {plateMat.Code}) 5.0~8.0 mm（3003 铝板 LC7 建议≥6.0）；踢脚板不受 3.5 kN 踩踏可安全减薄至 2.0~4.0 mm。");
        sb.AppendLine("  8. G7 安全护栏 (guardrail_b, guardrail_t)：外廓边长 30~40 mm（自动端距防穿模补偿），壁厚 2.5~4.5 mm（原厂 30×30×3.0 mm）。");
        sb.AppendLine("  9. G8 分段对接法兰板 (flange_t)：板厚 16.0~24.0 mm（基线 20 mm）。");
        sb.AppendLine($"  10. 工况边界：额定活载 (rated_live_load_kg) 800~4000 kg（当前 {current.RatedLiveLoadKg:0} kg）；当前工作风压 {current.WindPressurePa:0} Pa。");
        sb.AppendLine($"- 当前项目活动参数：{current.CompactSummary} · 活载 {current.RatedLiveLoadKg:0} kg · 工作风压 {current.WindPressurePa:0} Pa。");
        sb.AppendLine($"- 当前腐蚀约束：{FormatCorrosionLabel(corrosion)}。");
        return sb.ToString().TrimEnd();
    }

    private static string BuildAutonomousRoundPrompt(
        string userGoal,
        FiveDomainStateRecord currentState,
        CorrosionEnvironmentLevel corrosion,
        int round,
        int maxRounds,
        IReadOnlyList<string> historyNotes,
        string? warmStartBlock = null)
    {
        var sb = new StringBuilder();
        sb.AppendLine(BuildEightDomainSpaceContext(currentState, corrosion));
        if (!string.IsNullOrWhiteSpace(warmStartBlock))
        {
            sb.AppendLine();
            sb.AppendLine(warmStartBlock);
        }
        sb.AppendLine();
        sb.AppendLine($"【用户多目标设计任务】：{userGoal}");
        sb.AppendLine($"【当前闭环进度】：第 {round} / {maxRounds} 轮真实 ANSYS 18.0 求解前参数决策。");
        if (historyNotes.Count > 0)
        {
            sb.AppendLine("【前序轮次真实 ANSYS 实算与反思轨迹】：");
            foreach (var h in historyNotes)
            {
                sb.AppendLine($"- {h}");
            }
            sb.AppendLine("请严格吸收上一轮实算受力、挠度、减重效果与云图反思，提出更有针对性的新一组 8 域自定义参数（避免重复已算过的参数）。");
        }
        else
        {
            sb.AppendLine("这是第 1 轮探索：请结合用户目标与力学机理，自主拟定一组高潜力的 8 域初始自定义参数提交给本机 ANSYS 18.0 实算。");
        }
        return sb.ToString().TrimEnd();
    }

    private static string BuildReflectionObservationPrompt(
        FiveDomainVerificationReport report,
        string? userGoal,
        IReadOnlyList<LlmImagePayload>? attachedImages)
    {
        var state = FiveDomainStateRecord.FromParameterTarget(report.TargetParameters, report.SchemeLabel);
        var trussMat = VehicleMaterialCatalogService.GetMaterial(state.TrussMaterialCode, "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            state.TrussMaterialCode, state.PortalMaterialCode, state.GuardrailMaterialCode, state.EffectivePlateMaterialCode);
        var sb = new StringBuilder();
        if (!string.IsNullOrWhiteSpace(userGoal))
        {
            sb.AppendLine($"【用户设计目标】：{userGoal}");
        }
        sb.AppendLine($"【本轮 ANSYS 18.0 实算方案】：{report.SchemeLabel}（算例 {report.CaseLabel}）");
        sb.AppendLine($"【本轮分部位材料】：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(state)}");
        sb.AppendLine($"【本轮 8 域输入参数】：{state.CompactSummary} · 额定活载 {report.TargetParameters.RatedLiveLoadKg:0} kg");
        sb.AppendLine($"【腐蚀环境要求】：{FormatCorrosionLabel(report.CorrosionLevel)}");
        sb.AppendLine($"【实算质量统计（APDL 精确恒等式：悬挂总重 = 主桁架及护栏管件 + 走道板；整车结构总重 = 悬挂总重 + 上部 H150 门架 + 法兰差量；护栏已包含在主桁架及护栏管件分项内，请勿重复相加）】：悬挂总重 {report.MassTotalKg:0.0} kg（= 主桁架及护栏管件 {report.MassSteelKg:0.0} kg [其中护栏占 {report.MassGuardrailKg:0.0} kg] + 走道板 {report.MassPlateKg:0.0} kg；较全钢母型基准 {BaselineMassKg:0.0} kg 变化 {report.DeltaMassKg:+0.0;-0.0} kg / {report.DeltaMassPct:+0.00;-0.00}%）；" +
                      (report.MassVehicleKg > 0.1 ? $"整车结构总重 = {report.MassVehicleKg:0.0} kg（其中上部 H150 门架 {report.MassPortalKg:0.0} kg）。" : string.Empty));
        sb.AppendLine("【实算五工况力学指标】：");
        sb.AppendLine($"- LC1 额定满载：主结构最大应力 {report.Lc1StressMpa:0.0} MPa（{trussMat.Code} 许用 {trussMat.AllowableComboAMpa:0.0}，η={report.Lc1EtaPct:0.0}%），悬臂挠度 {report.Lc1DeflectionMm:0.00} mm（限值 {matVal.CantileverTotalDeflectionLimitMm:0.00} mm）");
        sb.AppendLine($"- {FormatWindLc2Tag(report.TargetParameters.WindPressurePa)}：主结构最大应力 {report.Lc2StressMpa:0.0} MPa（许用 {trussMat.AllowableComboBMpa:0.0}，η={report.Lc2EtaPct:0.0}%），悬臂挠度 {report.Lc2DeflectionMm:0.00} mm，侧摆 {report.Lc2WindSwayMm:0.00} mm");
        sb.AppendLine($"- LC3 1.25×动载：{report.Lc3StressMpa:0.0} MPa / {report.Lc3DeflectionMm:0.00} mm");
        sb.AppendLine($"- LC4 1.50×静载：{report.Lc4StressMpa:0.0} MPa（许用 {trussMat.AllowableComboCMpa:0.0}，η={report.Lc4EtaPct:0.0}%）/ {report.Lc4DeflectionMm:0.00} mm");
        sb.AppendLine($"- LC5 纯活载挠度：{report.Lc5LiveDeflectionMm:0.00} mm（限值 {matVal.CantileverLiveDeflectionLimitMm:0.00} mm，{(trussMat.IsAluminum ? "L'/250" : "L'/400")}）");
        sb.AppendLine($"【各域峰值应力（LC1 / LC2 MPa）】：G1上弦 {report.Lc1G1StressMpa:0.0}/{report.Lc2G1StressMpa:0.0}，G2下弦 {report.Lc1G2StressMpa:0.0}/{report.Lc2G2StressMpa:0.0}，G2C端柱 {report.Lc1G2CStressMpa:0.0}/{report.Lc2G2CStressMpa:0.0}，G3腹杆 {report.Lc1G3StressMpa:0.0}/{report.Lc2G3StressMpa:0.0}，G4端塔 {report.Lc1G4StressMpa:0.0}/{report.Lc2G4StressMpa:0.0}；上部H150门架 LC1/LC2/LC4 = {report.PortalStressLc1Mpa:0.0}/{report.PortalStressLc2Mpa:0.0}/{report.PortalStressLc4Mpa:0.0} MPa。");
        if (report.ModalFrequenciesHz is { Count: > 0 })
        {
            sb.AppendLine($"【模态动力学（{(report.ModalPrestressed ? "满载预应力模态" : "空载约束模态")}，前 {report.ModalFrequenciesHz.Count} 阶）】：{string.Join(", ", report.ModalFrequenciesHz.Select((f, i) => $"f{i + 1}={f:0.000} Hz"))}。");
            if (!string.IsNullOrWhiteSpace(report.ModalResonanceSummary))
            {
                sb.AppendLine($"  - 防共振判定：{report.ModalResonanceSummary}");
            }
            if (!string.IsNullOrWhiteSpace(report.ModalEffMassSummary))
            {
                sb.AppendLine($"  - 有效质量参与比：{report.ModalEffMassSummary}");
            }
        }
        if (report.FatigueReport is { } fat)
        {
            sb.AppendLine($"【双国标疲劳校核（GB/T 3811 {fat.WorkClass} 级 + GB 50017，LC6空载⇄LC1满载）】：控制部位={fat.ControllingDomain.DomainName}（Δσ={fat.ControllingDomain.DeltaSigmaMpa:0.0} MPa，r={fat.ControllingDomain.StressRatioR:0.00}），K3打磨焊缝最小安全系数 nf={fat.MinSafetyFactorK3:0.00}，K4普通角焊缝最小安全系数 nf={fat.MinSafetyFactorK4:0.00}；结论：{fat.VerdictSummary}。");
        }
        if (report.ShellElementCount > 0)
        {
            var plateMatObs = VehicleMaterialCatalogService.GetMaterial(state.EffectivePlateMaterialCode, "Q355B");
            sb.AppendLine($"【LC7 走道板 29 块显式 SHELL181 3.5 kN 局部踩踏真解（{report.ShellElementCount} 壳单元，{report.ShellMassKg:0.0} kg，材质 {plateMatObs.Code} 许用 {report.ShellAllowableMpa:0.0} MPa）】：中跨35#板 {report.ShellLc7P35StressMpa:0.0} MPa（相对局部挠度 w_rel={report.ShellLc7P35WrelMm:0.00} mm），斜段17#踏步 {report.ShellLc7P17StressMpa:0.0} MPa（w_rel={report.ShellLc7P17WrelMm:0.00} mm），11#顶平台 {report.ShellLc7P11StressMpa:0.0} / 18#过渡板 {report.ShellLc7P18StressMpa:0.0} / 16#塔顶板 {report.ShellLc7P16StressMpa:0.0} MPa；判定：{(report.ShellLc7Passed ? "通过" : "不通过（须增厚对应承力板区）")}。");
        }
        if (report.SafetyAudit is { } saf)
        {
            sb.AppendLine($"【整车安全审计（倾覆/抗掀起/抗滑移/压杆整体屈曲 φ）】：抗倾覆 K1={saf.KOverturningCase1:0.00} / K2={saf.KOverturningCase2:0.00}（>1.0），轻载侧最小轮压 R_min={saf.LightRailReactionKn:0.0} kN（>0.5 kN），抗风防滑={(saf.AntiSlipPassed ? "满足" : "需复核")}，下弦 G2 屈曲利用率={saf.LowerChordBucklingEtaPct:0.0}%（φ={saf.LowerChordPhi:0.000}），腹杆 G3 屈曲利用率={saf.WebBucklingEtaPct:0.0}%（φ={saf.WebPhi:0.000}）；判定：{saf.CompactSummary}。");
        }
        if (report.EstimatedVehicleCostRmb > 100.0)
        {
            sb.AppendLine($"【估算整车结构造价】：含加工涂装综合造价约 ¥{report.EstimatedVehicleCostRmb / 10000.0:0.00}万。");
        }
        sb.AppendLine($"【规范合规初检】：{(report.CompliancePassed ? "全部通过" : "存在超限告警")}（{report.ComplianceVerdict}）");
        foreach (var note in report.ComplianceNotes)
        {
            sb.AppendLine($"  * {note}");
        }
        if (attachedImages is { Count: > 0 })
        {
            var imgList = string.Join("、", attachedImages.Select((p, idx) => $"图{idx + 1}({p.DisplayName})"));
            sb.AppendLine($"【附图说明】：已随本消息附上 {attachedImages.Count} 张本轮 ANSYS 18.0 真实渲染的 3D 云图（依次为：{imgList}），请在 contour_observation 中结合对应图例与热点部位做工程判读。");
        }
        sb.AppendLine("请严格返回 JSON 格式反思结论与下一轮自定义参数建议。");
        return sb.ToString().TrimEnd();
    }

    private static List<LlmImagePayload> LoadContourImagesForLlm(
        FiveDomainVerificationReport report,
        IReadOnlyList<ChatImageAttachment>? contourAttachments)
    {
        var payloads = new List<LlmImagePayload>();
        var candidatePaths = new List<(string Path, string Name)>();

        if (!string.IsNullOrWhiteSpace(report.ContourDisplacementSourcePath) && File.Exists(report.ContourDisplacementSourcePath))
        {
            candidatePaths.Add((report.ContourDisplacementSourcePath, "LC2_3D_Displacement.png"));
        }
        if (!string.IsNullOrWhiteSpace(report.ContourStressSourcePath) && File.Exists(report.ContourStressSourcePath))
        {
            candidatePaths.Add((report.ContourStressSourcePath, "LC2_3D_VonMisesStress.png"));
        }
        if (!string.IsNullOrWhiteSpace(report.ContourWalkwayLc7SourcePath) && File.Exists(report.ContourWalkwayLc7SourcePath))
        {
            candidatePaths.Add((report.ContourWalkwayLc7SourcePath, "LC7_WalkwayPlate_3500N_Stress.png"));
        }
        if (!string.IsNullOrWhiteSpace(report.ContourFatigueSourcePath) && File.Exists(report.ContourFatigueSourcePath))
        {
            candidatePaths.Add((report.ContourFatigueSourcePath, "Fatigue_3D_DeltaSigma.png"));
        }
        else if (!string.IsNullOrWhiteSpace(report.ContourModalSourcePath) && File.Exists(report.ContourModalSourcePath))
        {
            candidatePaths.Add((report.ContourModalSourcePath, "Mode1_3D_Shape.png"));
        }

        if (candidatePaths.Count == 0 && contourAttachments is { Count: > 0 })
        {
            foreach (var att in contourAttachments.Take(4))
            {
                var fullPath = ChatImageAttachmentService.TryResolveSafeAttachmentPath(att.RelativePath);
                if (!string.IsNullOrWhiteSpace(fullPath) && File.Exists(fullPath))
                {
                    candidatePaths.Add((fullPath, att.FileName));
                }
            }
        }

        foreach (var (path, name) in candidatePaths.Take(4))
        {
            try
            {
                var info = new FileInfo(path);
                if (info.Length is <= 0 or > 4_500_000)
                {
                    continue;
                }
                var (encodedBytes, mimeType) = LoadAndOptimizeContourImageForLlm(path);
                payloads.Add(new LlmImagePayload(
                    MimeType: mimeType,
                    Base64Data: Convert.ToBase64String(encodedBytes),
                    DisplayName: name));
            }
            catch
            {
            }
        }

        return payloads;
    }

    /// <summary>
    /// Downscales large 1600×1200 ANSYS contour PNGs to max 1024px JPEG (Q=82) in memory before uploading to cloud LLMs,
    /// slashing base64 payload size ~70% to cut multimodal latency and avoid gateway timeouts while keeping legends legible.
    /// Small/fixture PNGs (&lt;= 1024px and &lt;= 120 KB) are passed through unchanged.
    /// </summary>
    private static (byte[] Bytes, string MimeType) LoadAndOptimizeContourImageForLlm(string path)
    {
        var rawBytes = File.ReadAllBytes(path);
        const int maxLongEdge = 1024;
        const int passThroughByteLimit = 120_000;

        try
        {
            using var ms = new MemoryStream(rawBytes, writable: false);
            var decoder = BitmapDecoder.Create(ms, BitmapCreateOptions.PreservePixelFormat, BitmapCacheOption.OnLoad);
            if (decoder.Frames.Count == 0)
            {
                return (rawBytes, "image/png");
            }

            BitmapSource frame = decoder.Frames[0];
            var longEdge = Math.Max(frame.PixelWidth, frame.PixelHeight);
            if (longEdge <= maxLongEdge && rawBytes.Length <= passThroughByteLimit)
            {
                return (rawBytes, "image/png");
            }

            if (longEdge > maxLongEdge)
            {
                var scale = (double)maxLongEdge / longEdge;
                frame = new TransformedBitmap(frame, new ScaleTransform(scale, scale));
            }

            var encoder = new JpegBitmapEncoder { QualityLevel = 82 };
            encoder.Frames.Add(BitmapFrame.Create(frame));
            using var outMs = new MemoryStream();
            encoder.Save(outMs);
            var compressed = outMs.ToArray();
            if (compressed.Length > 0 && compressed.Length < rawBytes.Length)
            {
                return (compressed, "image/jpeg");
            }
        }
        catch
        {
        }

        return (rawBytes, "image/png");
    }

    private static bool IsTransientGatewayError(Exception ex)
    {
        var msg = ex.Message ?? string.Empty;
        return msg.Contains("HTTP 502", StringComparison.OrdinalIgnoreCase) ||
               msg.Contains("HTTP 503", StringComparison.OrdinalIgnoreCase) ||
               msg.Contains("HTTP 504", StringComparison.OrdinalIgnoreCase) ||
               msg.Contains("502 Bad Gateway", StringComparison.OrdinalIgnoreCase);
    }

    private static string FormatWindLc2Tag(double windPressurePa) => windPressurePa switch
    {
        >= 240.0 => $"LC2 偏载+8级风（{windPressurePa:0} Pa）",
        >= 180.0 => $"LC2 偏载+7级风（{windPressurePa:0} Pa）",
        _ => "LC2 偏载+6级风"
    };

    /// <summary>
    /// Goal-aware Pareto dominance &amp; scalarized preference comparator for selecting the best compliant
    /// ReAct design across rounds (prevents heavier/worse non-dominated rounds from overwriting earlier winners).
    /// </summary>
    public static bool IsBetterCompliantSolution(
        FiveDomainVerificationReport candidate,
        FiveDomainVerificationReport incumbent,
        string? userGoal = null)
    {
        ArgumentNullException.ThrowIfNull(candidate);
        ArgumentNullException.ThrowIfNull(incumbent);

        // Tier 1: Hard 4D sub-checks (LC7 shell standing + whole-vehicle overturning/buckling)
        if (candidate.ShellLc7Passed != incumbent.ShellLc7Passed) return candidate.ShellLc7Passed;
        var candSafe = candidate.SafetyAudit?.OverallHardPassed ?? true;
        var incSafe = incumbent.SafetyAudit?.OverallHardPassed ?? true;
        if (candSafe != incSafe) return candSafe;

        // Tier 2: Strict Pareto dominance check across (Mass, LC2 Stress, LC2 Deflection)
        var candNoWorse = candidate.MassTotalKg <= incumbent.MassTotalKg + 0.5 &&
                          candidate.Lc2StressMpa <= incumbent.Lc2StressMpa + 0.2 &&
                          candidate.Lc2DeflectionMm <= incumbent.Lc2DeflectionMm + 0.05;
        var candStrictlyBetter = candidate.MassTotalKg < incumbent.MassTotalKg - 0.5 ||
                                 candidate.Lc2StressMpa < incumbent.Lc2StressMpa - 0.2 ||
                                 candidate.Lc2DeflectionMm < incumbent.Lc2DeflectionMm - 0.05;
        if (candNoWorse && candStrictlyBetter) return true;

        var incNoWorse = incumbent.MassTotalKg <= candidate.MassTotalKg + 0.5 &&
                         incumbent.Lc2StressMpa <= candidate.Lc2StressMpa + 0.2 &&
                         incumbent.Lc2DeflectionMm <= candidate.Lc2DeflectionMm + 0.05;
        var incStrictlyBetter = incumbent.MassTotalKg < candidate.MassTotalKg - 0.5 ||
                                incumbent.Lc2StressMpa < candidate.Lc2StressMpa - 0.2 ||
                                incumbent.Lc2DeflectionMm < candidate.Lc2DeflectionMm - 0.05;
        if (incNoWorse && incStrictlyBetter) return false;

        // Tier 3: Non-dominated trade-off resolved strictly by inferred user objective
        var goal = userGoal ?? string.Empty;
        var wantsLight = goal.Contains("减重", StringComparison.Ordinal) ||
                         goal.Contains("轻量", StringComparison.Ordinal) ||
                         goal.Contains("最轻", StringComparison.Ordinal);
        var wantsStiff = goal.Contains("提刚", StringComparison.Ordinal) ||
                         goal.Contains("刚度", StringComparison.Ordinal) ||
                         goal.Contains("抗风", StringComparison.Ordinal) ||
                         goal.Contains("挠度", StringComparison.Ordinal) ||
                         goal.Contains("侧摆", StringComparison.Ordinal);
        var wantsCost = goal.Contains("成本", StringComparison.Ordinal) ||
                        goal.Contains("造价", StringComparison.Ordinal) ||
                        goal.Contains("便宜", StringComparison.Ordinal) ||
                        goal.Contains("性价比", StringComparison.Ordinal);

        if (wantsCost && !wantsLight && candidate.EstimatedVehicleCostRmb > 100.0 && incumbent.EstimatedVehicleCostRmb > 100.0)
        {
            if (Math.Abs(candidate.EstimatedVehicleCostRmb - incumbent.EstimatedVehicleCostRmb) > 500.0)
            {
                return candidate.EstimatedVehicleCostRmb < incumbent.EstimatedVehicleCostRmb;
            }
        }

        if (wantsStiff && !wantsLight)
        {
            if (Math.Abs(candidate.Lc2DeflectionMm - incumbent.Lc2DeflectionMm) > 0.15)
            {
                return candidate.Lc2DeflectionMm < incumbent.Lc2DeflectionMm;
            }
            return candidate.MassTotalKg < incumbent.MassTotalKg - 1.0;
        }

        if (wantsStiff && wantsLight)
        {
            // Balanced trade-off: normalized mass + material-aware regulatory deflection utilization composite score
            var candDeflLim = VehicleMaterialCatalogService.ValidateAndResolveLimits(
                candidate.TargetParameters.TrussMaterialCode,
                candidate.TargetParameters.PortalMaterialCode,
                candidate.TargetParameters.GuardrailMaterialCode,
                candidate.TargetParameters.EffectivePlateMaterialCode).CantileverTotalDeflectionLimitMm;
            var incDeflLim = VehicleMaterialCatalogService.ValidateAndResolveLimits(
                incumbent.TargetParameters.TrussMaterialCode,
                incumbent.TargetParameters.PortalMaterialCode,
                incumbent.TargetParameters.GuardrailMaterialCode,
                incumbent.TargetParameters.EffectivePlateMaterialCode).CantileverTotalDeflectionLimitMm;
            var scoreCand = candidate.MassTotalKg / BaselineMassKg + 0.65 * (candidate.Lc2DeflectionMm / Math.Max(1.0, candDeflLim));
            var scoreInc = incumbent.MassTotalKg / BaselineMassKg + 0.65 * (incumbent.Lc2DeflectionMm / Math.Max(1.0, incDeflLim));
            return scoreCand < scoreInc - 1e-4;
        }

        // Default / lightweighting objective: strictly prefer lighter compliant design (15 kg tie-band broken by stiffness/stress)
        if (Math.Abs(candidate.MassTotalKg - incumbent.MassTotalKg) > 15.0)
        {
            return candidate.MassTotalKg < incumbent.MassTotalKg;
        }

        return (candidate.Lc2DeflectionMm + 0.05 * candidate.Lc2EtaPct) <
               (incumbent.Lc2DeflectionMm + 0.05 * incumbent.Lc2EtaPct);
    }

    private static string FormatWindGradeShort(double windPressurePa) => windPressurePa switch
    {
        >= 240.0 => $"8级大风（{windPressurePa:0} Pa）",
        >= 180.0 => $"7级大风（{windPressurePa:0} Pa）",
        _ => "6级大风"
    };

    private static bool TryParseProposalJson(
        string raw,
        FiveDomainParameterTarget fallbackBase,
        out string thought,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out bool converged)
    {
        thought = string.Empty;
        schemeLabel = string.Empty;
        target = fallbackBase;
        converged = false;

        var jsonText = ExtractFirstJsonObject(raw);
        if (string.IsNullOrWhiteSpace(jsonText))
        {
            return false;
        }

        try
        {
            using var doc = JsonDocument.Parse(jsonText);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
            {
                return false;
            }

            thought = ReadString(root, "thought") ?? ReadString(root, "rationale") ?? string.Empty;
            schemeLabel = ReadString(root, "scheme_label") ?? ReadString(root, "schemeLabel") ?? string.Empty;
            converged = ReadBool(root, "converged") ?? false;

            if (root.TryGetProperty("parameters", out var paramEl) && paramEl.ValueKind == JsonValueKind.Object)
            {
                target = ParseTargetFromJson(paramEl, fallbackBase);
                return true;
            }

            if (root.TryGetProperty("suggested_next_parameters", out var altEl) && altEl.ValueKind == JsonValueKind.Object)
            {
                target = ParseTargetFromJson(altEl, fallbackBase);
                return true;
            }

            // Flat object with parameter keys directly at root
            if (root.TryGetProperty("upper_b", out _) || root.TryGetProperty("tower_t", out _) || root.TryGetProperty("plate_mid_t", out _))
            {
                target = ParseTargetFromJson(root, fallbackBase);
                return true;
            }

            return false;
        }
        catch
        {
            return false;
        }
    }

    private static bool TryParseReflectionJson(
        string raw,
        FiveDomainParameterTarget currentTarget,
        out string contourObservation,
        out string diagnosisMarkdown,
        out bool converged,
        out FiveDomainParameterTarget? suggestedNextTarget,
        out string? suggestedNextLabel,
        out string? suggestedNextActionLabel,
        out string rationale)
    {
        contourObservation = string.Empty;
        diagnosisMarkdown = string.Empty;
        converged = false;
        suggestedNextTarget = null;
        suggestedNextLabel = null;
        suggestedNextActionLabel = null;
        rationale = string.Empty;

        var jsonText = ExtractFirstJsonObject(raw);
        if (string.IsNullOrWhiteSpace(jsonText))
        {
            return false;
        }

        try
        {
            using var doc = JsonDocument.Parse(jsonText);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
            {
                return false;
            }

            contourObservation = ReadString(root, "contour_observation") ?? ReadString(root, "contourObservation") ?? string.Empty;
            diagnosisMarkdown = ReadString(root, "diagnosis") ?? ReadString(root, "diagnosis_markdown") ?? ReadString(root, "summary") ?? string.Empty;
            converged = ReadBool(root, "converged") ?? false;
            suggestedNextLabel = ReadString(root, "suggested_next_label") ?? ReadString(root, "suggestedNextLabel");
            suggestedNextActionLabel = ReadString(root, "suggested_next_action_label") ?? ReadString(root, "suggestedNextActionLabel");
            rationale = ReadString(root, "rationale") ?? string.Empty;

            if (root.TryGetProperty("suggested_next_parameters", out var nextEl) && nextEl.ValueKind == JsonValueKind.Object)
            {
                suggestedNextTarget = ParseTargetFromJson(nextEl, currentTarget);
            }
            else if (root.TryGetProperty("suggestedNextParameters", out var nextAlt) && nextAlt.ValueKind == JsonValueKind.Object)
            {
                suggestedNextTarget = ParseTargetFromJson(nextAlt, currentTarget);
            }

            return !string.IsNullOrWhiteSpace(diagnosisMarkdown) || !string.IsNullOrWhiteSpace(contourObservation);
        }
        catch
        {
            return false;
        }
    }

    private static FiveDomainParameterTarget ParseTargetFromJson(JsonElement el, FiveDomainParameterTarget fallback)
    {
        var upperB = ReadDecimal(el, "upper_b", "upperB") ?? fallback.UpperB;
        var upperH = ReadDecimal(el, "upper_h", "upperH") ?? upperB;
        var upperT = ReadDecimal(el, "upper_t", "upperT") ?? fallback.UpperT;
        var lowerB = ReadDecimal(el, "lower_b", "lowerB") ?? fallback.LowerB;
        var lowerH = ReadDecimal(el, "lower_h", "lowerH") ?? lowerB;
        var lowerT = ReadDecimal(el, "lower_t", "lowerT") ?? fallback.LowerT;
        var col70T = ReadDecimal(el, "col70_t", "col70T") ?? fallback.Col70T;
        var webT = ReadDecimal(el, "web_t", "webT") ?? fallback.WebT;
        var towerT = ReadDecimal(el, "tower_t", "towerT") ?? fallback.TowerT;
        var plateMidT = ReadDecimal(el, "plate_mid_t", "plateMidT") ?? fallback.PlateMidT;
        var plateIncT = ReadDecimal(el, "plate_inc_t", "plateIncT") ?? plateMidT;
        var plateKickT = ReadDecimal(el, "plate_kick_t", "plateKickT") ?? fallback.EffectivePlateKickT;

        var matRatio = fallback.PlateMatRatio;
        var plateMaterialCode = fallback.PlateMaterialCode;
        var fallbackPlateSpec = VehicleMaterialCatalogService.GetMaterial(
            fallback.EffectivePlateMaterialCode,
            fallback.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");

        var matText = ReadString(el, "plate_material") ?? ReadString(el, "plateMaterial");
        if (!string.IsNullOrWhiteSpace(matText))
        {
            var trimmedMat = matText.Trim();
            if (VehicleMaterialCatalogService.TryGetMaterial(trimmedMat, out var exactPlate) && exactPlate is not null)
            {
                plateMaterialCode = exactPlate.Code;
                matRatio = exactPlate.DensityRatioVsSteel;
            }
            else if (string.Equals(trimmedMat, "aluminum", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(trimmedMat, "aluminium", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(trimmedMat, "al", StringComparison.OrdinalIgnoreCase) ||
                     trimmedMat.Contains("铝", StringComparison.Ordinal))
            {
                var alSpec = fallbackPlateSpec.IsAluminum ? fallbackPlateSpec : VehicleMaterialCatalogService.GetMaterial("5052-H32");
                plateMaterialCode = alSpec.Code;
                matRatio = alSpec.DensityRatioVsSteel;
            }
            else if (string.Equals(trimmedMat, "steel", StringComparison.OrdinalIgnoreCase) ||
                     trimmedMat.Contains("钢", StringComparison.Ordinal))
            {
                var stSpec = !fallbackPlateSpec.IsAluminum ? fallbackPlateSpec : VehicleMaterialCatalogService.GetMaterial("Q355B");
                plateMaterialCode = stSpec.Code;
                matRatio = stSpec.DensityRatioVsSteel;
            }
            else
            {
                // Preserve unrecognized material token verbatim so deterministic guardrail rejects it (no silent fallback!)
                plateMaterialCode = trimmedMat;
            }
        }
        else if (ReadDouble(el, "plate_mat_ratio", "plateMatRatio") is double explicitRatio)
        {
            if (explicitRatio < 0.6)
            {
                plateMaterialCode = fallbackPlateSpec.IsAluminum ? fallbackPlateSpec.Code : "5052-H32";
                matRatio = fallbackPlateSpec.IsAluminum ? fallbackPlateSpec.DensityRatioVsSteel : VehicleMaterialCatalogService.GetMaterial("5052-H32").DensityRatioVsSteel;
            }
            else
            {
                plateMaterialCode = !fallbackPlateSpec.IsAluminum ? fallbackPlateSpec.Code : "Q355B";
                matRatio = !fallbackPlateSpec.IsAluminum ? fallbackPlateSpec.DensityRatioVsSteel : 1.0;
            }
        }

        static string ResolveExplicitZoneMaterial(string? rawCode, string fallbackCode)
        {
            if (string.IsNullOrWhiteSpace(rawCode)) return fallbackCode;
            var trimmed = rawCode.Trim();
            return VehicleMaterialCatalogService.TryGetMaterial(trimmed, out var hit) && hit is not null
                ? hit.Code
                : trimmed; // Pass unregistered grade verbatim to guardrail validator!
        }

        var rawTrussMat = ReadString(el, "truss_material") ?? ReadString(el, "trussMaterial");
        var rawPortalMat = ReadString(el, "portal_material") ?? ReadString(el, "portalMaterial");
        var rawGuardMat = ReadString(el, "guardrail_material") ?? ReadString(el, "guardrailMaterial");
        var trussMaterialCode = ResolveExplicitZoneMaterial(rawTrussMat, fallback.TrussMaterialCode);
        var portalMaterialCode = ResolveExplicitZoneMaterial(rawPortalMat, fallback.PortalMaterialCode);
        var guardrailMaterialCode = ResolveExplicitZoneMaterial(rawGuardMat, fallback.GuardrailMaterialCode);

        // If LLM explicitly switched truss steel<->aluminum without specifying guardrail_material, keep guardrail weld-compatible
        if (!string.IsNullOrWhiteSpace(rawTrussMat) && string.IsNullOrWhiteSpace(rawGuardMat) &&
            VehicleMaterialCatalogService.TryGetMaterial(trussMaterialCode, out var newTrussSpec) && newTrussSpec is not null &&
            VehicleMaterialCatalogService.TryGetMaterial(guardrailMaterialCode, out var oldGuardSpec) && oldGuardSpec is not null &&
            newTrussSpec.IsAluminum != oldGuardSpec.IsAluminum)
        {
            guardrailMaterialCode = newTrussSpec.Code;
        }

        var liveLoadKg = ReadDouble(el, "rated_live_load_kg", "ratedLiveLoadKg") ?? fallback.RatedLiveLoadKg;
        var portalTf = ReadDecimal(el, "portal_tf", "portalTf") ?? fallback.PortalTf;
        var portalTw = ReadDecimal(el, "portal_tw", "portalTw") ?? fallback.PortalTw;
        var guardB = ReadDecimal(el, "guardrail_b", "guardrailB") ?? fallback.GuardrailB;
        var guardT = ReadDecimal(el, "guardrail_t", "guardrailT") ?? fallback.GuardrailT;
        var flangeT = ReadDecimal(el, "flange_t", "flangeT") ?? fallback.FlangeT;
        var windPressurePa = ReadDouble(el, "wind_pressure_pa", "windPressurePa")
            ?? (fallback.WindPressurePa > 0.0 ? fallback.WindPressurePa : 125.0);

        return new FiveDomainParameterTarget(
            UpperB: RoundHalf(upperB),
            UpperH: RoundHalf(upperH),
            UpperT: RoundHalf(upperT),
            LowerB: RoundHalf(lowerB),
            LowerH: RoundHalf(lowerH),
            LowerT: RoundHalf(lowerT),
            Col70T: RoundHalf(col70T),
            WebT: RoundHalf(webT),
            TowerT: RoundHalf(towerT),
            PlateMidT: RoundHalf(plateMidT),
            PlateIncT: RoundHalf(plateIncT),
            PlateMatRatio: matRatio,
            RatedLiveLoadKg: Math.Round(liveLoadKg, 0),
            PortalTf: RoundHalf(portalTf),
            PortalTw: RoundHalf(portalTw),
            GuardrailT: RoundHalf(guardT),
            FlangeT: RoundHalf(flangeT),
            TrussMaterialCode: trussMaterialCode,
            PortalMaterialCode: portalMaterialCode,
            GuardrailMaterialCode: guardrailMaterialCode,
            PlateMaterialCode: plateMaterialCode,
            GuardrailB: RoundHalf(guardB),
            WindPressurePa: windPressurePa,
            PlateKickT: RoundHalf(plateKickT),
            StandingLoadN: fallback.StandingLoadN);
    }

    private static decimal RoundHalf(decimal v) => Math.Round(v * 2m, MidpointRounding.AwayFromZero) / 2m;

    private static string? ExtractFirstJsonObject(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw))
        {
            return null;
        }

        var trimmed = raw.Trim();
        var fenceMatch = Regex.Match(trimmed, @"```(?:json)?\s*(?<json>\{[\s\S]*?\})\s*```", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        if (fenceMatch.Success)
        {
            return fenceMatch.Groups["json"].Value;
        }

        var start = trimmed.IndexOf('{');
        if (start < 0)
        {
            return null;
        }

        var depth = 0;
        var inString = false;
        var escape = false;
        for (var i = start; i < trimmed.Length; i++)
        {
            var ch = trimmed[i];
            if (escape)
            {
                escape = false;
                continue;
            }
            if (ch == '\\' && inString)
            {
                escape = true;
                continue;
            }
            if (ch == '"')
            {
                inString = !inString;
                continue;
            }
            if (inString)
            {
                continue;
            }

            if (ch == '{') depth++;
            else if (ch == '}')
            {
                depth--;
                if (depth == 0)
                {
                    return trimmed.Substring(start, i - start + 1);
                }
            }
        }

        return null;
    }

    private static string? ReadString(JsonElement el, string name)
    {
        if (el.TryGetProperty(name, out var prop) && prop.ValueKind == JsonValueKind.String)
        {
            return prop.GetString()?.Trim();
        }
        return null;
    }

    private static bool? ReadBool(JsonElement el, string name)
    {
        if (el.TryGetProperty(name, out var prop))
        {
            if (prop.ValueKind == JsonValueKind.True) return true;
            if (prop.ValueKind == JsonValueKind.False) return false;
            if (prop.ValueKind == JsonValueKind.String && bool.TryParse(prop.GetString(), out var parsed)) return parsed;
        }
        return null;
    }

    private static decimal? ReadDecimal(JsonElement el, string name1, string name2)
    {
        if (TryReadNumber(el, name1, out var d) || TryReadNumber(el, name2, out d))
        {
            return (decimal)d;
        }
        return null;
    }

    private static double? ReadDouble(JsonElement el, string name1, string name2)
    {
        if (TryReadNumber(el, name1, out var d) || TryReadNumber(el, name2, out d))
        {
            return d;
        }
        return null;
    }

    private static bool TryReadNumber(JsonElement el, string name, out double value)
    {
        value = 0;
        if (!el.TryGetProperty(name, out var prop))
        {
            return false;
        }

        if (prop.ValueKind == JsonValueKind.Number && prop.TryGetDouble(out value))
        {
            return true;
        }

        if (prop.ValueKind == JsonValueKind.String &&
            double.TryParse(prop.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out value))
        {
            return true;
        }

        return false;
    }

    private static string FormatAutonomousLoopMarkdown(
        LlmOptimizationTrajectoryRecord trajectory,
        FiveDomainVerificationReport? finalReport)
    {
        var sb = new StringBuilder();
        var icon = trajectory.Converged ? "✅" : finalReport is { Succeeded: true, CompliancePassed: true } ? "🤖" : "⚠️";
        sb.AppendLine($"### {icon} AI 多轮仿真自动寻优报告（大模型 ReAct 闭环 · 共 {trajectory.Rounds.Count} 轮真实 ANSYS 18.0 求解）");
        sb.AppendLine();
        sb.AppendLine($"- **用户设计目标**：{trajectory.UserGoal}");
        sb.AppendLine($"- **环境与规范边界**：{trajectory.CorrosionLevel}");
        sb.AppendLine($"- **闭环最终结论**：**{trajectory.FinalVerdict}**");
        var windGradeShort = FormatWindGradeShort(finalReport?.TargetParameters.WindPressurePa
            ?? trajectory.Rounds.LastOrDefault()?.ProposedParameters.WindPressurePa
            ?? 125.0);
        if (finalReport is { Succeeded: true })
        {
            var fTrussMat = VehicleMaterialCatalogService.GetMaterial(finalReport.TargetParameters.TrussMaterialCode, "Q355B");
            var fMatVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
                finalReport.TargetParameters.TrussMaterialCode,
                finalReport.TargetParameters.PortalMaterialCode,
                finalReport.TargetParameters.GuardrailMaterialCode,
                finalReport.TargetParameters.EffectivePlateMaterialCode);
            var stressMarginPct = Math.Max(0.0, 100.0 - finalReport.Lc2StressMpa / Math.Max(1.0, fTrussMat.AllowableComboBMpa) * 100.0);
            var deflMarginPct = Math.Max(0.0, (fMatVal.CantileverTotalDeflectionLimitMm - finalReport.Lc2DeflectionMm) / Math.Max(1.0, fMatVal.CantileverTotalDeflectionLimitMm) * 100.0);
            var wtWord = finalReport.DeltaMassKg < -0.5
                ? $"较平台钢制母型净减重 **{Math.Abs(finalReport.DeltaMassKg):0.0} kg**（{Math.Abs(finalReport.DeltaMassPct):0.0}%）"
                : finalReport.DeltaMassKg > 0.5
                    ? $"较平台钢制母型增重 **{finalReport.DeltaMassKg:0.0} kg**（+{finalReport.DeltaMassPct:0.0}%）"
                    : "与平台钢制母型重量持平";
            sb.AppendLine($"- 📌 **白话决策速读**：最优方案下挂总重 **{finalReport.MassTotalKg:0.0} kg**（{wtWord}）；在最严酷的「偏载+{windGradeShort}」考验下，主结构还剩 **{stressMarginPct:0}% 强度安全余量** 与 **{deflMarginPct:0}% 抗下垂刚度余量**。");
        }
        sb.AppendLine();

        sb.AppendLine($"#### 一、多轮自主寻优演进对比（对照平台钢制基准 {BaselineMassKg:0.0} kg）");
        sb.AppendLine();
        sb.AppendLine($"| 寻优轮次 | 规范红线与防干涉预审 | 悬挂车体重（较平台钢制基准增减） | 常规满载作业（LC1·组合A） | 偏载+{windGradeShort}（LC2·组合B） | 安全余量与合规判定 | 求解耗时 |");
        sb.AppendLine("| :---: | :---: | :---: | :---: | :---: | :---: | :---: |");
        foreach (var r in trajectory.Rounds)
        {
            var guardTag = r.GuardrailPassedInitially
                ? "✅ 一次通过"
                : r.SelfCorrectedByLlm ? "🛡️ 自动纠偏通过" : "❌ 红线拦截";
            if (!r.AnsysSucceeded)
            {
                sb.AppendLine($"| **第 {r.RoundNumber} 轮** | {guardTag} | — | — | — | 未完成求解 | — |");
                continue;
            }
            var rTrussMat = VehicleMaterialCatalogService.GetMaterial(r.ProposedParameters.TrussMaterialCode, "Q355B");
            var rMatVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
                r.ProposedParameters.TrussMaterialCode,
                r.ProposedParameters.PortalMaterialCode,
                r.ProposedParameters.GuardrailMaterialCode,
                r.ProposedParameters.EffectivePlateMaterialCode);
            var rDeflMargin = (rMatVal.CantileverTotalDeflectionLimitMm - r.Lc2DeflectionMm) / Math.Max(1.0, rMatVal.CantileverTotalDeflectionLimitMm) * 100.0;
            var deltaLabel = r.DeltaMassKg < -0.5
                ? $"减重 {Math.Abs(r.DeltaMassKg):0.0} kg"
                : r.DeltaMassKg > 0.5
                    ? $"增重 {r.DeltaMassKg:0.0} kg"
                    : "持平 0.0 kg";
            var verdictCell = r.CompliancePassed
                ? $"✅ 合规（刚度余量 {Math.Max(0.0, rDeflMargin):0}%）"
                : $"⚠️ 超限（峰值 {r.Lc2StressMpa:0}/{rTrussMat.AllowableComboBMpa:0} MPa）";
            sb.AppendLine($"| **第 {r.RoundNumber} 轮** | {guardTag} | **{r.MassTotalKg:0.0} kg**（{deltaLabel}） | 应力 {r.Lc1StressMpa:0.0} MPa / 下垂 {r.Lc1DeflectionMm:0.00} mm | 应力 {r.Lc2StressMpa:0.0} MPa / 下垂 {r.Lc2DeflectionMm:0.00} mm / 风摆 {r.Lc2WindSwayMm:0.00} mm | {verdictCell} | {r.AnsysElapsedMs / 1000.0:0.0} s |");
        }

        sb.AppendLine();
        sb.AppendLine(":::expert 展开查看逐轮 AI 工程推理、规范预审纠偏与 3D 云图反思轨迹");
        sb.AppendLine("#### 二、逐轮大模型推理、规范红线自修正与云图反思轨迹");
        foreach (var r in trajectory.Rounds)
        {
            var roundStatusLabel = r.LlmConverged
                ? "判定已达最优收敛"
                : (r.RoundNumber == trajectory.Rounds.Count && !trajectory.Converged
                    ? (r.CompliancePassed
                        ? (r.LlmReflection.Contains("反思超时/降级", StringComparison.Ordinal)
                            ? "实算合规 · 反思降级未签发收敛"
                            : "实算合规 · 已达轮次上限")
                        : "末轮探索结束（待继续优化）")
                    : "继续寻优迭代");
            sb.AppendLine();
            sb.AppendLine($"- **第 {r.RoundNumber} 轮（{roundStatusLabel}）**：");
            if (!string.IsNullOrWhiteSpace(r.Thought))
            {
                sb.AppendLine($"  - **工程权衡推理**：{SanitizeNoPaths(r.Thought)}");
            }
            if (!r.GuardrailPassedInitially && r.GuardrailFeedbackNotes.Count > 0)
            {
                sb.AppendLine($"  - **🛡️ 规范红线与防穿模预审自动纠偏**：初稿触碰 {r.GuardrailFeedbackNotes.Count} 项硬边界（{string.Join("；", r.GuardrailFeedbackNotes)}），系统已自动引导修正为合规参数。");
            }
            sb.AppendLine($"  - **本轮 8 域截面配置**：{r.ProposedParameters.CompactSummary} · 额定活载 **{r.ProposedParameters.RatedLiveLoadKg:0} kg**");
            if (!string.IsNullOrWhiteSpace(r.LlmReflection))
            {
                sb.AppendLine($"  - **🧠 有限元实算与云图诊断**：{SanitizeNoPaths(r.LlmReflection)}");
            }
        }
        sb.AppendLine(":::");

        if (finalReport is { Succeeded: true })
        {
            var applySchemePhrase = trajectory.Converged ? "收敛方案" : "当前合规最佳方案";
            sb.AppendLine();
            sb.Append($"以上多轮推理轨迹已自动存档至当前设计项目，导出 Word 设计计算书时将完整生成「大模型 ReAct 闭环推理与自主寻优轨迹」章节；您可以点击下方按钮直接将{applySchemePhrase}同步预演写入 SolidWorks 或在 ANSYS GUI 中旋转查看 3D 云图。");
        }

        return sb.ToString().TrimEnd();
    }

    private static string SanitizeNoPaths(string text)
    {
        if (string.IsNullOrWhiteSpace(text)) return string.Empty;
        return Regex.Replace(text, @"[A-Za-z]:\\[^\s；;。，,]+", "[本地算例目录]", RegexOptions.CultureInvariant).Trim();
    }

    private static string Truncate(string text, int maxLen) =>
        string.IsNullOrWhiteSpace(text) || text.Length <= maxLen ? text : text[..maxLen] + "...";
}
