using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Chat;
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
    LlmOptimizationTrajectoryRecord Trajectory);

/// <summary>
/// Genuine LLM-Driven ReAct / Tool-Use Closed-Loop Structural Design Agent.
/// - The LLM owns engineering reasoning, multi-objective trade-offs, arbitrary 8-domain parameter synthesis,
///   multimodal 3D contour diagnosis, self-correction after physical violations, and convergence decisions.
/// - Deterministic C# modules serve strictly as Physics Grounding Tools (local ANSYS 18.0 solver,
///   SolidWorks 8-domain transactional actuator) and Hard Safety / Zero-Interference Guardrails.
/// </summary>
public static class LlmDesignAgentService
{
    private const double BaselineMassKg = 5587.63;
    private const int MaxInnerSelfCorrectionRetries = 2;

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
              text.Contains("实算", StringComparison.Ordinal))) ||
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
            text.Contains("大模型寻优", StringComparison.Ordinal) ||
            text.Contains("大模型自主", StringComparison.Ordinal) ||
            text.Contains("AI自主优化", StringComparison.OrdinalIgnoreCase);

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
        CorrosionEnvironmentLevel corrosion)
    {
        var violations = new List<string>();

        if (target.UpperB != target.UpperH)
        {
            violations.Add($"G1 上弦杆外宽({target.UpperB:0.#})与外高({target.UpperH:0.#})须保持等边方管，避免跨零件节点失配。");
        }
        if (target.LowerB != target.LowerH)
        {
            violations.Add($"G2 下弦杆外宽({target.LowerB:0.#})与外高({target.LowerH:0.#})须保持等边方管。");
        }
        if (target.UpperB < 60m || target.UpperB > 100m)
        {
            violations.Add($"G1 上弦杆外廓 {target.UpperB:0.#} mm 超出零干涉红管补偿允许范围 [60, 100] mm。");
        }
        if (target.LowerB < 60m || target.LowerB > 100m)
        {
            violations.Add($"G2 下弦杆外廓 {target.LowerB:0.#} mm 超出零干涉联动允许范围 [60, 100] mm。");
        }

        var minWall = corrosion switch
        {
            CorrosionEnvironmentLevel.Severe => 6.0m,
            CorrosionEnvironmentLevel.Mild => 3.5m,
            _ => 4.0m
        };
        var corrDesc = corrosion switch
        {
            CorrosionEnvironmentLevel.Severe => "强腐蚀环境（GB/T 3811 表 34 强制 ≥ 6.0 mm）",
            CorrosionEnvironmentLevel.Mild => "轻腐蚀焊接防烧穿下限（≥ 3.5 mm）",
            _ => "中腐蚀室外桥梁常态（GB/T 3811 表 34 强制 ≥ 4.0 mm）"
        };

        void CheckTubeWall(string label, decimal wall, decimal outer)
        {
            if (wall < minWall)
            {
                violations.Add($"{label} 壁厚 {wall:0.#} mm 违反{corrDesc}。");
            }
            if (wall > 8.0m)
            {
                violations.Add($"{label} 壁厚 {wall:0.#} mm 超过 Tier 1 冷弯方管白名单上限 8.0 mm。");
            }
            if (wall > outer / 4m)
            {
                violations.Add($"{label} 壁厚 {wall:0.#} mm 超过外廓 {outer:0.#} mm 的 1/4 几何合理上限。");
            }
        }

        CheckTubeWall("G1 上弦杆", target.UpperT, target.UpperB);
        CheckTubeWall("G2 下弦杆", target.LowerT, target.LowerB);
        CheckTubeWall("G2C 70系端柱", target.Col70T, 70m);
        CheckTubeWall("G3 主桁架50系腹杆", target.WebT, 50m);
        CheckTubeWall("G4 端部塔架与爬梯", target.TowerT, 50m);

        var isAluminum = target.PlateMatRatio < 0.6;
        if (!isAluminum)
        {
            if (target.PlateMidT < 3.5m || target.PlateIncT < 3.5m)
            {
                violations.Add($"G6 Q355B 钢走道花纹板厚度({target.PlateMidT:0.#}/{target.PlateIncT:0.#} mm)低于 3.5 mm：在 JT/T 1430 3.5 kN 局部踩踏集中荷载下会超许用应力（3.0 mm 钢板局部弯曲应力达 214~311 MPa > 239.9 MPa）。");
            }
            if (target.PlateMidT > 8.0m || target.PlateIncT > 8.0m)
            {
                violations.Add($"G6 钢走道板厚度({target.PlateMidT:0.#}/{target.PlateIncT:0.#} mm)超出上限 8.0 mm。");
            }
        }
        else
        {
            if (target.PlateMidT < 5.0m || target.PlateIncT < 5.0m)
            {
                violations.Add($"G6 5052 铝花纹走道板厚度({target.PlateMidT:0.#}/{target.PlateIncT:0.#} mm)低于局部防塌安全下限 5.0 mm。");
            }
            if (target.PlateMidT > 8.0m || target.PlateIncT > 8.0m)
            {
                violations.Add($"G6 5052 铝走道板厚度超出上限 8.0 mm。");
            }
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

        if (target.GuardrailT < 2.5m || target.GuardrailT > 4.5m)
        {
            violations.Add($"G7 30×30 安全护栏壁厚 {target.GuardrailT:0.#} mm 超出外廓锁定零干涉允许范围 [2.5, 4.5] mm。");
        }

        if (target.FlangeT < 16.0m || target.FlangeT > 24.0m)
        {
            violations.Add($"G8 分段对接法兰板厚度 {target.FlangeT:0.#} mm 超出零干涉允许范围 [16.0, 24.0] mm。");
        }

        if (target.RatedLiveLoadKg < 800.0 || target.RatedLiveLoadKg > 4000.0)
        {
            violations.Add($"额定活载 {target.RatedLiveLoadKg:0} kg 超出本车结构校核允许范围 [800, 4000] kg。");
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
        var systemPrompt = BuildParameterSynthesisSystemPrompt(corrosion);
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
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(llmService);
        ArgumentNullException.ThrowIfNull(report);

        if (!report.Succeeded)
        {
            return new LlmReflectionTurnResult(false, null, string.Empty, false, "ANSYS 实算未成功，跳过大模型反思。");
        }

        var contourPayloads = LoadContourImagesForLlm(report, contourAttachments);
        var systemPrompt = BuildReflectionSystemPrompt(report.CorrosionLevel, contourPayloads.Count > 0);
        var userPrompt = BuildReflectionObservationPrompt(report, userGoal, contourPayloads.Count);

        try
        {
            var raw = await llmService.CompleteAgentPromptAsync(
                systemPrompt,
                userPrompt,
                images: contourPayloads.Count > 0 ? contourPayloads : null,
                onStreamingDelta: null,
                cancellationToken: cancellationToken);

            var diagSource = contourPayloads.Count > 0 ? "大模型多模态云图实算反思" : "大模型实算数值反思";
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
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(llmService);
        ArgumentNullException.ThrowIfNull(solveRunner);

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

        FiveDomainVerificationReport? lastReport = null;
        FiveDomainVerificationReport? bestCompliantReport = null;
        var historyNotes = new List<string>();
        var systemPrompt = BuildParameterSynthesisSystemPrompt(corrosion);
        FiveDomainParameterTarget? carryNextTargetFromReflection = null;
        string? carryNextThoughtFromReflection = null;

        for (var round = 1; round <= clampedMaxRounds; round++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            onProgress?.Invoke($"🤖 第 {round}/{clampedMaxRounds} 轮 ReAct 闭环：大模型正在推理并拟定整车 8 域自定义参数...");

            var roundRecord = new LlmOptimizationRoundRecord { RoundNumber = round };
            FiveDomainParameterTarget? acceptedTarget = null;
            string schemeLabel = $"LLM 第 {round} 轮自主寻优方案";
            string thought = string.Empty;

            if (round > 1 && carryNextTargetFromReflection is not null)
            {
                var preCheck = ValidateParametersAgainstGuardrails(carryNextTargetFromReflection, corrosion);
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
                var proposePrompt = BuildAutonomousRoundPrompt(userGoal, currentState, corrosion, round, clampedMaxRounds, historyNotes);
                var prevImages = lastReport is not null ? LoadContourImagesForLlm(lastReport, null) : [];

                for (var attempt = 0; attempt <= MaxInnerSelfCorrectionRetries; attempt++)
                {
                    cancellationToken.ThrowIfCancellationRequested();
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

                    var check = ValidateParametersAgainstGuardrails(proposedTarget, corrosion);
                    if (check.Passed)
                    {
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

            roundRecord.Thought = thought;
            roundRecord.ProposedParameters = FiveDomainStateRecord.FromParameterTarget(acceptedTarget, $"LLM第{round}轮拟定");

            onProgress?.Invoke($"🔬 第 {round}/{clampedMaxRounds} 轮：已通过物理护栏，正在调用本机 ANSYS 18.0 实算并渲染 3D 云图...");
            var verifyReq = new FiveDomainVerificationRequest(
                CaseLabel: $"llm_react_r{round}",
                SchemeLabel: $"{schemeLabel}（第 {round} 轮）",
                ScenarioTag: $"LLM_REACT_R{round}",
                TargetParameters: acceptedTarget,
                CorrosionLevel: corrosion,
                ResolutionSource: $"llm_react_round_{round}",
                IncludeModal: round == clampedMaxRounds,
                RenderContours: true);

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
            if (report.CompliancePassed)
            {
                bestCompliantReport = report;
            }

            onProgress?.Invoke($"🧠 第 {round}/{clampedMaxRounds} 轮：ANSYS 实算完成（{report.MassTotalKg:0.0} kg，LC2 {report.Lc2StressMpa:0.0} MPa / {report.Lc2DeflectionMm:0.00} mm），大模型正在结合 3D 云图反思...");
            var reflection = await ReflectOnSimulationAsync(
                llmService,
                report,
                userGoal,
                contourAttachments: null,
                cancellationToken: cancellationToken);

            if (reflection.Succeeded && reflection.Diagnosis is not null)
            {
                report = report with { AutoDiagnosis = reflection.Diagnosis };
                lastReport = report;
                if (report.CompliancePassed)
                {
                    bestCompliantReport = report;
                }

                roundRecord.ContourObservation = reflection.ContourObservation;
                roundRecord.LlmReflection = reflection.Diagnosis.SummaryMarkdown;
                roundRecord.LlmConverged = reflection.Converged && report.CompliancePassed;

                if (!roundRecord.LlmConverged && reflection.Diagnosis.SuggestedNextTarget is not null)
                {
                    carryNextTargetFromReflection = reflection.Diagnosis.SuggestedNextTarget;
                    carryNextThoughtFromReflection = $"承接第 {round} 轮大模型实算反思：{reflection.Diagnosis.SuggestedNextLabel}";
                }
            }
            else
            {
                roundRecord.LlmReflection = $"大模型反思未返回结构化结果（{reflection.ErrorMessage}）。";
                roundRecord.LlmConverged = report.CompliancePassed;
            }

            trajectory.Rounds.Add(roundRecord);
            historyNotes.Add(
                $"第 {round} 轮 | 参数={roundRecord.ProposedParameters.CompactSummary} (活载{acceptedTarget.RatedLiveLoadKg:0}kg) | " +
                $"实算: 总重={report.MassTotalKg:0.0}kg ({report.DeltaMassKg:+0.0;-0.0}kg), LC1={report.Lc1StressMpa:0.0}MPa/{report.Lc1DeflectionMm:0.00}mm, " +
                $"LC2={report.Lc2StressMpa:0.0}MPa/{report.Lc2DeflectionMm:0.00}mm/风摆{report.Lc2WindSwayMm:0.00}mm, 合规={(report.CompliancePassed ? "通过" : "不通过")} | " +
                $"反思={Truncate(roundRecord.LlmReflection, 160)}");

            if (roundRecord.LlmConverged)
            {
                trajectory.Converged = true;
                break;
            }
        }

        var chosenFinal = bestCompliantReport ?? lastReport;
        if (chosenFinal is not null)
        {
            trajectory.FinalParameters = FiveDomainStateRecord.FromParameterTarget(chosenFinal.TargetParameters, "LLM闭环收敛方案");
            trajectory.FinalVerdict = chosenFinal.CompliancePassed
                ? $"历经 {trajectory.Rounds.Count} 轮 ReAct 实算收敛（总重 {chosenFinal.MassTotalKg:0.0} kg，LC2 {chosenFinal.Lc2StressMpa:0.0} MPa / {chosenFinal.Lc2DeflectionMm:0.00} mm，全部合规）"
                : $"完成 {trajectory.Rounds.Count} 轮实算探索，末轮仍存红线告警，建议继续迭代。";
        }
        else
        {
            trajectory.FinalVerdict = "本轮大模型闭环寻优未能完成有效 ANSYS 求解。";
        }

        var receiptMarkdown = FormatAutonomousLoopMarkdown(trajectory, chosenFinal);
        return new LlmAutonomousOptimizationResult(
            Succeeded: chosenFinal is { Succeeded: true },
            Converged: trajectory.Converged,
            UserGoal: userGoal,
            ReceiptMarkdown: receiptMarkdown,
            FinalReport: chosenFinal,
            Trajectory: trajectory);
    }

    private static string BuildParameterSynthesisSystemPrompt(CorrosionEnvironmentLevel corrosion) =>
        "你是桥梁检查车（JC-GD-NG，Q355B，7.35 m 双侧大悬臂）的智能结构设计大模型 Agent（ReAct 决策大脑）。" +
        "你的职责是根据用户自然语言工程目标、当前整车 8 域参数状态以及历史 ANSYS 18.0 真实仿真反馈，自主推理并生成任意合法的 8 域自定义数值参数组合（不要机械照搬固定预设，要针对用户的具体活载、刚度、风载、减重或防腐需求做连续/离散工程权衡）。" +
        $"当前腐蚀环境约束：{FormatCorrosionLabel(corrosion)}。" +
        "你必须严格仅输出一个合法 JSON 对象（可用 ```json 包裹，不要在 JSON 外输出多余散文），字段如下：\n" +
        "{\n" +
        "  \"thought\": \"简明工程推理过程（说明各域受力权衡、为什么要这样定制参数）\",\n" +
        "  \"scheme_label\": \"为本轮自定义方案起一个清晰的中文短名称\",\n" +
        "  \"parameters\": {\n" +
        "    \"upper_b\": 70, \"upper_h\": 70, \"upper_t\": 5.0,\n" +
        "    \"lower_b\": 70, \"lower_h\": 70, \"lower_t\": 5.0,\n" +
        "    \"col70_t\": 5.0, \"web_t\": 5.0, \"tower_t\": 5.0,\n" +
        "    \"plate_mid_t\": 4.0, \"plate_inc_t\": 4.0, \"plate_material\": \"steel\",\n" +
        "    \"rated_live_load_kg\": 1600,\n" +
        "    \"portal_tf\": 7.0, \"portal_tw\": 10.0,\n" +
        "    \"guardrail_t\": 3.0, \"flange_t\": 20.0\n" +
        "  }\n" +
        "}\n" +
        "其中 plate_material 仅允许 \"steel\"（Q355B 钢，厚 3.5~8.0 mm）或 \"aluminum\"（5052 铝合金，厚 5.0~8.0 mm）。所有尺寸单位均为 mm，活载单位 kg。";

    private static string BuildReflectionSystemPrompt(CorrosionEnvironmentLevel corrosion, bool hasImages) =>
        "你是桥梁检查车（JC-GD-NG，Q355B）有限元后处理与结构优化大模型 Agent。" +
        "你将收到本机 ANSYS 18.0 真实求解的多工况力学数据" +
        (hasImages ? "以及同步渲染的真实 LC2 全彩 3D 位移云图和等效应力云图图像" : string.Empty) +
        "。请直接基于真实物理数据" +
        (hasImages ? "和图像中可见的变形/应力热点分布" : string.Empty) +
        "完成深度工程反思，判断当前方案是否已收敛到理想平衡点；若存在超限红线或明显减重/增刚潜力，请由你自主拟定下一轮整车 8 域自定义参数。" +
        $"当前腐蚀环境约束：{FormatCorrosionLabel(corrosion)}。" +
        "硬约束提醒：上/下弦等边方管 [60,100]；闭口管壁厚中腐蚀≥4.0/强腐蚀≥6.0/上限8.0；钢走道板≥3.5、铝走道板≥5.0；门架 H150 tf∈[5.5,8.5], tw∈[7.0,10.0]；护栏∈[2.5,4.5]；法兰∈[16,24]。" +
        "请严格输出一个合法 JSON 对象：\n" +
        "{\n" +
        "  \"contour_observation\": \"结合3D位移/应力云图热点分布的简要工程观察（无图时可留空字符串）\",\n" +
        "  \"diagnosis\": \"基于真实 ANSYS 指标的工程受力诊断（瓶颈域、冗余域、挠度/应力安全裕度）\",\n" +
        "  \"converged\": true或false,\n" +
        "  \"suggested_next_label\": \"若未收敛，给下一轮自定义方案命名；已收敛填 null\",\n" +
        "  \"suggested_next_action_label\": \"若未收敛，给按钮起简短名称如 '🤖 一键实算大模型推荐的下一轮参数'；已收敛填 null\",\n" +
        "  \"rationale\": \"若给出下一轮参数，简述调整机理\",\n" +
        "  \"suggested_next_parameters\": null 或完整8域参数对象（字段同 upper_b/upper_h/upper_t/lower_b/lower_h/lower_t/col70_t/web_t/tower_t/plate_mid_t/plate_inc_t/plate_material/rated_live_load_kg/portal_tf/portal_tw/guardrail_t/flange_t）\n" +
        "}";

    private static string BuildEightDomainSpaceContext(FiveDomainStateRecord current, CorrosionEnvironmentLevel corrosion)
    {
        var trussMat = VehicleMaterialCatalogService.GetMaterial(current.TrussMaterialCode, "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            current.TrussMaterialCode, current.PortalMaterialCode, current.GuardrailMaterialCode, current.EffectivePlateMaterialCode);
        var sb = new StringBuilder();
        sb.AppendLine("【JC-GD-NG 桥梁检查车完整 8 域可调参数空间与物理约束】");
        sb.AppendLine($"- 当前分部位材料配置：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(current)}");
        sb.AppendLine("- 整车母型参考锚点（70×70×5，Q355B，1600 kg 活载，ANSYS 18.0 BC3 实算）：悬挂总重 5587.6 kg，LC1 满载 83.1 MPa / 挠度 11.45 mm，LC2 偏载+6级风 107.6 MPa / 挠度 16.92 mm / 侧摆 15.96 mm，一阶自振频率 2.037 Hz。");
        sb.AppendLine($"- 当前材质许用限值（{trussMat.Code}）：LC1 ≤ {trussMat.AllowableComboAMpa:0.0} MPa、LC2 ≤ {trussMat.AllowableComboBMpa:0.0} MPa、LC4(1.5×静载) ≤ {trussMat.AllowableComboCMpa:0.0} MPa；悬臂总挠度 ≤ {matVal.CantileverTotalDeflectionLimitMm:0.0} mm，纯活载挠度 LC5 ≤ {matVal.CantileverLiveDeflectionLimitMm:0.00} mm（JT/T 1430 {(trussMat.IsAluminum ? "L'/250" : "L'/400")}）。");
        sb.AppendLine("- 8 域零干涉参数范围（SolidWorks 714 实例总装实测白名单，可在合法区间内自由组合）：");
        sb.AppendLine("  1. G1 主桁架上弦杆 (upper_b, upper_h, upper_t)：等边方管 B=H∈[60, 100] mm（扩/缩外廓自动触发横向红管补偿），壁厚 T∈[下限, 8.0] mm；提升 B/H 降挠度效率比最高。");
        sb.AppendLine("  2. G2 主桁架下弦杆 (lower_b, lower_h, lower_t)：等边方管 B=H∈[60, 100] mm，壁厚 T∈[下限, 8.0] mm。");
        sb.AppendLine("  3. G2C 70系端柱 (col70_t)：外廓锁定 70×70，仅调壁厚 T∈[下限, 8.0] mm。");
        sb.AppendLine("  4. G3 主桁架50系腹杆 (web_t)：外廓锁定 50×50（扩外廓穿模），壁厚 T∈[下限, 8.0] mm（LC2 峰值应力常见部位）。");
        sb.AppendLine("  5. G4 悬臂端部塔架与爬梯 (tower_t)：外廓锁定 50×50，壁厚 T∈[下限, 8.0] mm（受力极低 η<10%，悬臂端减重能同步改善悬臂挠度！）。");
        sb.AppendLine("  6. G5 上部固定/活动门架 H150 (portal_tf, portal_tw)：外廓锁定 150×150，翼缘 tf∈[5.5, 8.5] mm、腹板 tw∈[7.0, 10.0] mm（自动联动修切 24 件内焊加劲肋，严禁 tw>10）。");
        sb.AppendLine("  7. G6 走道花纹板 (plate_mid_t, plate_inc_t, plate_material)：钢板(\"steel\") 3.5~8.0 mm（<3.5 mm 不满足 3.5 kN 踩踏），或 5052 铝板(\"aluminum\") 5.0~8.0 mm（跨材减重幅度最大）。");
        sb.AppendLine("  8. G7 安全护栏 (guardrail_t)：30×30 外廓锁定，壁厚 2.5~4.5 mm（原厂 3.0 mm）。");
        sb.AppendLine("  9. G8 分段对接法兰板 (flange_t)：板厚 16.0~24.0 mm（基线 20 mm）。");
        sb.AppendLine("  10. 额定活载 (rated_live_load_kg)：800~4000 kg（默认 1600 kg，按用户要求设定）。");
        sb.AppendLine($"- 当前项目活动参数：{current.CompactSummary} · 活载 {current.RatedLiveLoadKg:0} kg。");
        sb.AppendLine($"- 当前腐蚀约束：{FormatCorrosionLabel(corrosion)}。");
        return sb.ToString().TrimEnd();
    }

    private static string BuildAutonomousRoundPrompt(
        string userGoal,
        FiveDomainStateRecord currentState,
        CorrosionEnvironmentLevel corrosion,
        int round,
        int maxRounds,
        IReadOnlyList<string> historyNotes)
    {
        var sb = new StringBuilder();
        sb.AppendLine(BuildEightDomainSpaceContext(currentState, corrosion));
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
        int attachedImageCount)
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
        sb.AppendLine($"【实算质量统计】：悬挂总重 {report.MassTotalKg:0.0} kg（主桁架 {report.MassSteelKg:0.0} kg + 走道板 {report.MassPlateKg:0.0} kg，较基准 {BaselineMassKg:0.0} kg 变化 {report.DeltaMassKg:+0.0;-0.0} kg / {report.DeltaMassPct:+0.00;-0.00}%）；" +
                      (report.MassVehicleKg > 0.1 ? $"整车含门架护栏总重 {report.MassVehicleKg:0.0} kg（门架 {report.MassPortalKg:0.0} kg，护栏 {report.MassGuardrailKg:0.0} kg）。" : string.Empty));
        sb.AppendLine("【实算五工况力学指标】：");
        sb.AppendLine($"- LC1 额定满载：主结构最大应力 {report.Lc1StressMpa:0.0} MPa（{trussMat.Code} 许用 {trussMat.AllowableComboAMpa:0.0}，η={report.Lc1EtaPct:0.0}%），悬臂挠度 {report.Lc1DeflectionMm:0.00} mm（限值 {matVal.CantileverTotalDeflectionLimitMm:0.0} mm）");
        sb.AppendLine($"- LC2 偏载+6级风：主结构最大应力 {report.Lc2StressMpa:0.0} MPa（许用 {trussMat.AllowableComboBMpa:0.0}，η={report.Lc2EtaPct:0.0}%），悬臂挠度 {report.Lc2DeflectionMm:0.00} mm，侧摆 {report.Lc2WindSwayMm:0.00} mm");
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
        sb.AppendLine($"【规范合规初检】：{(report.CompliancePassed ? "全部通过" : "存在超限告警")}（{report.ComplianceVerdict}）");
        foreach (var note in report.ComplianceNotes)
        {
            sb.AppendLine($"  * {note}");
        }
        if (attachedImageCount > 0)
        {
            sb.AppendLine($"【附图说明】：已随本消息附上 {attachedImageCount} 张本轮 ANSYS 18.0 真实渲染的 LC2 3D 位移与等效应力云图，请在 contour_observation 中结合云图颜色分布与热点部位做工程判读。");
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
            foreach (var att in contourAttachments.Take(3))
            {
                var fullPath = ChatImageAttachmentService.TryResolveSafeAttachmentPath(att.RelativePath);
                if (!string.IsNullOrWhiteSpace(fullPath) && File.Exists(fullPath))
                {
                    candidatePaths.Add((fullPath, att.FileName));
                }
            }
        }

        foreach (var (path, name) in candidatePaths.Take(3))
        {
            try
            {
                var info = new FileInfo(path);
                if (info.Length is <= 0 or > 4_500_000)
                {
                    continue;
                }
                var bytes = File.ReadAllBytes(path);
                payloads.Add(new LlmImagePayload(
                    MimeType: "image/png",
                    Base64Data: Convert.ToBase64String(bytes),
                    DisplayName: name));
            }
            catch
            {
            }
        }

        return payloads;
    }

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

        var matRatio = fallback.PlateMatRatio;
        var matText = ReadString(el, "plate_material") ?? ReadString(el, "plateMaterial");
        if (!string.IsNullOrWhiteSpace(matText))
        {
            matRatio = matText.Contains("al", StringComparison.OrdinalIgnoreCase) || matText.Contains("铝", StringComparison.Ordinal)
                ? 0.34395
                : 1.0;
        }
        else if (ReadDouble(el, "plate_mat_ratio", "plateMatRatio") is double explicitRatio)
        {
            matRatio = explicitRatio < 0.6 ? 0.34395 : 1.0;
        }

        var liveLoadKg = ReadDouble(el, "rated_live_load_kg", "ratedLiveLoadKg") ?? fallback.RatedLiveLoadKg;
        var portalTf = ReadDecimal(el, "portal_tf", "portalTf") ?? fallback.PortalTf;
        var portalTw = ReadDecimal(el, "portal_tw", "portalTw") ?? fallback.PortalTw;
        var guardT = ReadDecimal(el, "guardrail_t", "guardrailT") ?? fallback.GuardrailT;
        var flangeT = ReadDecimal(el, "flange_t", "flangeT") ?? fallback.FlangeT;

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
            FlangeT: RoundHalf(flangeT));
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
        sb.AppendLine($"### {icon} 大模型 ReAct 闭环自主多轮实算寻优报告（共 {trajectory.Rounds.Count} 轮真实 ANSYS 18.0 求解）");
        sb.AppendLine();
        sb.AppendLine($"- **用户设计目标**：{trajectory.UserGoal}");
        sb.AppendLine($"- **环境与规范边界**：{trajectory.CorrosionLevel}");
        sb.AppendLine($"- **闭环最终结论**：**{trajectory.FinalVerdict}**");
        sb.AppendLine();

        sb.AppendLine("#### 一、多轮自主寻优演进对比（vs 基准 5587.6 kg）");
        sb.AppendLine();
        sb.AppendLine("| 轮次 | 护栏审查 | 悬挂总重 / Δ (kg) | LC1 应力 / 挠度 | LC2 偏载+6级风 / 侧摆 | 合规判定 | 耗时 |");
        sb.AppendLine("| :---: | :---: | :---: | :---: | :---: | :---: | :---: |");
        foreach (var r in trajectory.Rounds)
        {
            var guardTag = r.GuardrailPassedInitially
                ? "首次通过"
                : r.SelfCorrectedByLlm ? "拦截→LLM自修正" : "拦截未通过";
            if (!r.AnsysSucceeded)
            {
                sb.AppendLine($"| **第 {r.RoundNumber} 轮** | {guardTag} | — | — | — | 未完成 | — |");
                continue;
            }
            var dmSign = r.DeltaMassKg >= 0 ? "+" : string.Empty;
            sb.AppendLine($"| **第 {r.RoundNumber} 轮** | {guardTag} | **{r.MassTotalKg:0.0}** ({dmSign}{r.DeltaMassKg:0.0}) | {r.Lc1StressMpa:0.0} MPa / {r.Lc1DeflectionMm:0.00} mm | {r.Lc2StressMpa:0.0} MPa / {r.Lc2DeflectionMm:0.00} mm / 摆 {r.Lc2WindSwayMm:0.00} | {(r.CompliancePassed ? "✅ 合规" : "⚠️ 超限")} | {r.AnsysElapsedMs / 1000.0:0.0} s |");
        }

        sb.AppendLine();
        sb.AppendLine("#### 二、逐轮大模型推理、护栏自修正与云图反思轨迹");
        foreach (var r in trajectory.Rounds)
        {
            sb.AppendLine();
            sb.AppendLine($"- **第 {r.RoundNumber} 轮（{(r.LlmConverged ? "大模型判定收敛" : "继续迭代")}）**：");
            if (!string.IsNullOrWhiteSpace(r.Thought))
            {
                sb.AppendLine($"  - **大模型推理决策**：{SanitizeNoPaths(r.Thought)}");
            }
            if (!r.GuardrailPassedInitially && r.GuardrailFeedbackNotes.Count > 0)
            {
                sb.AppendLine($"  - **🛡️ 物理/零干涉护栏反馈与 LLM 自修正**：初稿触发 {r.GuardrailFeedbackNotes.Count} 项硬约束（{string.Join("；", r.GuardrailFeedbackNotes)}），已由大模型自主修正为合规参数。");
            }
            sb.AppendLine($"  - **自主拟定 8 域参数**：{r.ProposedParameters.CompactSummary} · 活载 **{r.ProposedParameters.RatedLiveLoadKg:0} kg**");
            if (!string.IsNullOrWhiteSpace(r.LlmReflection))
            {
                sb.AppendLine($"  - **🧠 大模型实算反思**：{SanitizeNoPaths(r.LlmReflection)}");
            }
        }

        if (finalReport is { Succeeded: true })
        {
            sb.AppendLine();
            sb.Append("以上多轮推理轨迹已自动存档至当前设计项目，导出 Word 设计计算书时将完整生成「大模型 ReAct 闭环推理与自主寻优轨迹」章节；您可以点击下方按钮直接将收敛方案同步预演写入 SolidWorks 或在 ANSYS GUI 中旋转查看 3D 云图。");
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
