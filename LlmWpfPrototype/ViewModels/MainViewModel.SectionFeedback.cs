using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    // Offline regression substitutes the controller and the physical evaluator,
    // never the verification logic or the conversation/action dispatch.
    internal Func<object, Task<JsonDocument>>? SectionSearchRunner { get; set; }
    internal Func<byte[], Task<CrossSectionApdlResult>>? SectionApdlRunner { get; set; }
    private sealed record PendingSectionProposal(ChatSuggestedAction Button, string Snapshot, JsonElement Data);
    private PendingSectionProposal? _pendingConcept, _pendingRelaxation;
    private (ChatSuggestedAction Button, string Snapshot)? _diagnosticAction;
    private string? _sectionTrussDraft;

    private static string DisplayIssue(string code) => code switch
    {
        "TEST" => "选择复核", "ACCEPT" => "建议接收", "STOP" => "停止", "ASK" => "需要确认",
        "RELAX_CONSTRAINT" => "建议放宽约束", "PROPOSE_TOPOLOGY" => "提出概念构型",
        "CANTILEVER_DEFLECTION_EXCEEDED" or "LC5" or "DEFLECTION" => "悬臂挠度",
        "MIDSPAN_DEFLECTION_EXCEEDED" => "跨中挠度超限",
        "FATIGUE_EXCEEDED" or "FATIGUE_NOT_OK" or "NF_K4" => "疲劳寿命系数",
        "MODAL_FREQUENCY_LOW" or "MODAL_EXCEEDED" => "一阶频率不足",
        "MAIN_STRESS_EXCEEDED" or "STRESS" => "主应力", "MASS" => "质量上限", "LIGHTEN" => "减重",
        "GLOBAL" => "整体力学", "GEOMETRY" => "几何净距", "FATIGUE" => "疲劳",
        "MODAL" => "模态", "DATA" => "缺少实算证据", "P16" => "P16 端塔盖板", "P11" => "P11 走道板",
        "P18" => "P18 踏板", "BUDGET_EXHAUSTED" => "评估预算用尽", "UNKNOWN_OPTION" => "方案不在候选集",
        "DUPLICATE_CANDIDATE" => "重复候选", "ACCEPT_WITHOUT_EVIDENCE" or "ACCEPT_WITHOUT_BEST_FEASIBLE_EVIDENCE" => "缺少合格实算证据",
        "PLATE" => "板件局部承载", "BAD_SCHEMA" or "BAD_ACCEPTANCE" => "动作格式不符合约定",
        "MISSING_BASIS" => "缺少工程依据", "UNSUPPORTED_DIAGNOSIS" => "与最新实算问题不符",
        "UNAVAILABLE_OPTION" => "候选编号无效或已评价", "ACTION_UNAVAILABLE_THIS_TURN" => "本轮不允许该操作",
        "INVALID_MASS_WAIVER" => "质量让步缺少授权", "NO_MASS_REDUCTION" => "未达到减重目标",
        "RELAXATION_STALE_OR_UNLOCKED_FIELD" => "约束已经变化或并未锁定",
        "RECHECK_CURRENT_BEST_AND_EXCLUSIONS" => "候选已发生变化，须重新检查可用方案",
        "NO_SOLUTION" => "建议判定无解", "INVALID_RESPONSE" => "未形成有效建议",
        "mass_cap_hard" or "mass_cap_kg" or "hard_mass_cap" or "soft_mass_cap_kg" => "悬挂质量上限 (kg)",
        "min_clearance_mm" => "防撞净距下限 (mm)", "rail_gauge" => "轨距 (mm)",
        "plate_material" => "走道板材料", "truss_material" => "桁架材料", "n1" => "中跨节数", "n2" => "斜臂节数",
        _ when code.StartsWith("HARD_LOCK_VIOLATION:", StringComparison.Ordinal) =>
            "违反硬锁 · " + DisplayIssue(code[(code.IndexOf(':') + 1)..]),
        _ => code
    };

    private static string Note(JsonElement elem, string key) =>
        elem.ValueKind == JsonValueKind.Object && elem.TryGetProperty(key, out var value) ? value.ToString() : "";

    private static IEnumerable<JsonElement> Items(JsonElement elem, string key) =>
        elem.TryGetProperty(key, out var list) && list.ValueKind == JsonValueKind.Array ? list.EnumerateArray() : [];

    private static string ShortLine(string s)
    {
        if (!SectionDesignAdvisorService.SafeNarrative(s)) return "依据缺失或含有未经核实的执行结论。";
        var line = Regex.Replace(s, @"\s+", " ").Trim();
        return line[..Math.Min(line.Length, 240)];
    }

    private static string Feedback(JsonElement effect)
    {
        string Issues(string key) => string.Join("、", Items(effect, key).Select(x => DisplayIssue(x.ToString())));
        var remaining = Issues("remaining");
        var added = Issues("introduced");
        var mass = effect.TryGetProperty("delta_kg", out var value) && value.ValueKind == JsonValueKind.Number &&
            value.TryGetDouble(out double delta) && double.IsFinite(delta) ? $"，质量 {delta:+0.##;-0.##;0} kg" : "";
        return $"候选 {Note(effect, "candidate_id")} · {DisplayIssue(Note(effect, "target"))}" +
            (Note(effect, "resolved") == "True" ? "已解决" : "待解决") + mass +
            (remaining.Length == 0 ? "，无剩余项" : $"，仍需核对{remaining}") + (added.Length == 0 ? "" : $"，新增 {added}");
    }

    internal static string SectionTraceText(JsonElement root)
    {
        var steps = Items(root, "decision_summary").ToArray();
        // The legacy summary skips malformed model replies. Restore their turn slots
        // so a rejected turn can never inherit the next candidate's tool feedback.
        var decisions = Items(root, "decisions").ToArray();
        if (decisions.Length > steps.Length)
            steps = decisions.Select(item =>
            {
                if (!item.TryGetProperty("raw_decision", out var raw) || raw.ValueKind != JsonValueKind.Object)
                    return JsonSerializer.SerializeToElement("INVALID_RESPONSE");
                var action = Note(raw, "action");
                if (action is not ("TEST" or "ACCEPT" or "ASK" or "STOP" or "RELAX_CONSTRAINT" or "PROPOSE_TOPOLOGY" or "NO_SOLUTION"))
                    return JsonSerializer.SerializeToElement("INVALID_RESPONSE");
                return JsonSerializer.SerializeToElement(action + " · " + ShortLine(Note(raw, "basis")));
            }).ToArray();
        var effects = new Queue<JsonElement>(Items(root, "effects"));
        var blocked = Items(root, "proposal_violations").ToLookup(x => Note(x, "turn"));
        var text = new StringBuilder();
        if (steps.Length > 0 || effects.Count > 0 || blocked.Count > 0)
            text.AppendLine($"**闭环复核 · {steps.Length} 轮决策 · {Note(root, "candidate_evaluations")} 次候选评价**");
        for (int i = 0; i < steps.Length; i++)
        {
            var line = steps[i].ValueKind == JsonValueKind.String ? steps[i].GetString()! : Note(steps[i], "basis");
            var parts = line.Split('·', 2, StringSplitOptions.TrimEntries);
            if (!SectionDesignAdvisorService.SafeNarrative(parts[0])) parts = ["INVALID_RESPONSE"];
            var turn = (i + 1).ToString(CultureInfo.InvariantCulture);
            text.AppendLine().AppendLine($"**第 {turn} 轮 · {DisplayIssue(parts[0])}**" +
                (parts.Length > 1 ? $"　{ShortLine(parts[1])}" : ""));
            if (blocked.Contains(turn))
            {
                foreach (var error in blocked[turn])
                    text.AppendLine($"> **护栏拦截**　{DisplayIssue(Note(error, "code"))}");
            }
            else if (parts[0] == "TEST" && effects.TryDequeue(out var effect))
                text.AppendLine("验证反馈 · " + Feedback(effect));
        }
        foreach (var effect in effects) text.AppendLine("验证反馈 · " + Feedback(effect));
        foreach (var group in blocked.Where(g => !int.TryParse(g.Key, out int i) || i < 1 || i > steps.Length))
            foreach (var error in group) text.AppendLine($"> **护栏拦截**　第 {group.Key} 轮 · {DisplayIssue(Note(error, "code"))}");
        return text.ToString().Trim();
    }

    private bool PublishSectionTrace(JsonElement root, string? outcome)
    {
        var text = SectionTraceText(root);
        var actions = new List<ChatSuggestedAction>();
        bool proposal = false;
        bool SafeFalse(JsonElement obj, string name) =>
            !obj.TryGetProperty(name, out var x) || x.ValueKind == JsonValueKind.False;
        if (!SafeFalse(root, "engineering_release") || !SafeFalse(root, "whole_vehicle_verified"))
            throw new InvalidDataException("控制器返回了未授权的整车或放行标记。");
        if (outcome == "APDL_CONCEPT_PROPOSAL" && root.TryGetProperty("concept_result", out var concept))
        {
            if (Note(concept, "concept_scope") != "APDL_CONCEPT" || !SafeFalse(concept, "cad_verified_domain") ||
                !SafeFalse(root, "cad_verified_domain") || !SafeFalse(concept, "engineering_release") ||
                !SafeFalse(concept, "whole_vehicle_verified") || !SafeFalse(concept, "cad_verified") ||
                !SafeFalse(root, "cad_verified") || !SafeFalse(concept, "solver_started") || !SafeFalse(root, "solver_started"))
                throw new InvalidDataException("概念标记不一致，未打开预览。");
            var layout = ProposedLayout(concept);
            var ood = concept.TryGetProperty("ood_gate", out var gate) ? Note(gate, "status") : "";
            var topology = layout.BraceTopology switch
            {
                "K_BRACE" => "K 型撑", "X_BRACE" => "交叉撑", "FRXFR" => "FRXFR 腹杆", _ => "标准斜腹杆"
            };
            var status = ood switch
            {
                CleanPiGpGateService.InDomainHighConfidence => "域内，仅供排序",
                CleanPiGpGateService.BorderlineActiveVerifyRequired => "边界，须主动复核",
                _ => "域外或证据不足，代理拒判，须直算 ANSYS"
            };
            var gateText = ood == CleanPiGpGateService.BorderlineActiveVerifyRequired
                ? "代理门控为边界（须直算复核）"
                : $"代理门控为{status}";
            CsRepairStatusText = $"概念静力方案 · 倾角 {layout.ArmAngleDeg:0.###}° · {topology}。{gateText}。未启动概念实算，未通过 CAD 验证。";
            text += "\n\n> **概念构型提案**\n> " + CsRepairStatusText;
            var button = new ChatSuggestedAction("预览该概念构型", "仅在第 ② 步打开概念预览", "SectionConcept");
            _pendingConcept = new(button, SectionSnapshot(), concept.Clone());
            actions.Add(button);
            proposal = true;
        }
        else if (outcome == "CLARIFICATION_REQUIRED" && root.TryGetProperty("constraint_relaxation_proposal", out var relax))
        {
            if (Note(relax, "requires_user_confirmation") != "True" || !SafeFalse(root, "hard_locks_modified") ||
                !SafeFalse(root, "solver_started") || Note(root, "requires_user_confirmation") == "False")
                throw new InvalidDataException("放宽提案缺少有效确认标识，未更改约束。");
            var field = Note(relax, "field");
            var reason = ShortLine(Note(relax, "reason"));
            CsRepairStatusText = $"{DisplayIssue(field)}　{Note(relax, "current_value")} → {Note(relax, "proposed_value")}\n{reason}";
            CsClarificationText = "等待你确认，原约束保持不变。";
            text += "\n\n> **建议放宽一项约束**\n> " + CsRepairStatusText.Replace("\n", "\n> ") + "\n> " + CsClarificationText;
            if (CanRelax(relax, out var why))
            {
                var button = new ChatSuggestedAction("同意放宽并继续寻优", "只更新上面这一项，保留其余硬锁并重新计算", "SectionConfirm");
                _pendingRelaxation = new(button, SectionSnapshot(), relax.Clone());
                actions.Add(button);
            }
            else text += "\n已拦截 · " + why;
            proposal = true;
        }
        if (!string.IsNullOrWhiteSpace(text))
            PostSectionMessage(text.Trim(), actions, SectionSearchRunner is null ? "ChatGPT 闭环决策 · 工具反馈" : "离线演示 · 模拟闭环反馈", "LlmAgent");
        return proposal;
    }

    private static CrossSectionLayout ProposedLayout(JsonElement concept)
    {
        var layout = new CrossSectionLayout(concept.GetProperty("arm_angle_deg").GetDouble(), Note(concept, "topology"), true);
        layout.Validate();
        return layout;
    }

    private async Task PreviewConceptAsync(PendingSectionProposal proposal)
    {
        var layout = ProposedLayout(proposal.Data);
        if (DesignScopeIssue(false) is not null || _csHardLocks.Any(x => x is "arm_angle_deg" or "brace_topology" or "arm_angle_range"))
        {
            PostSectionMessage("当前断面或倾角与拓扑锁定条件不允许该预览，未改动构型。");
            return;
        }
        // A topology proposal is not authorization to change any other member.
        // A controller may have explored another section during its search.
        ForgetSectionActions();
        InvalidateCrossSectionVerification("概念构型预览");
        CsAngleMode = CsAngleModes[1];
        CsArmAngleDeg = layout.ArmAngleDeg;
        CsBraceTopology = layout.BraceTopology;
        CsUse3D = true;
        ShowDesignStep(2);
        await RefreshCleanGateAsync();
        if (!HasCurrentSectionConversation || CsFrozenLayout != layout) return;
        PostSectionMessage($"**概念静力方案 · 预览**\n仅在当前布置上预览 {layout.ArmAngleDeg:0.###}° / {CsBraceShortName}，其余尺寸和材料未变。\n{CsPreviewMetrics}。{CsPiGpStatusText}，尚未完成静力或 CAD 验证。");
    }

    private bool CanRelax(JsonElement p, out string why)
    {
        why = "提案原值已过期、超出受控范围或与其他锁定条件冲突。";
        if (!p.TryGetProperty("current_value", out var old) || !p.TryGetProperty("proposed_value", out var next)
            || !SectionDesignAdvisorService.SafeNarrative(Note(p, "reason"))) return false;
        string key = Note(p, "field");
        var ctx = AdvisorContext();
        if (key is "plate_material" or "truss_material")
        {
            bool plate = key == "plate_material";
            if (!ctx.Locked(key) || old.ValueKind != JsonValueKind.String || next.ValueKind != JsonValueKind.String ||
                old.GetString() != (plate ? ctx.State.EffectivePlateMaterialCode : ctx.State.TrussMaterialCode) ||
                old.GetString() == next.GetString() ||
                !VehicleMaterialCatalogService.TryGetMaterial(next.GetString(), out var material) || material is null ||
                !VehicleMaterialCatalogService.ValidateAndResolveLimits(plate ? ctx.State.TrussMaterialCode : material.Code,
                    ctx.State.PortalMaterialCode, ctx.State.GuardrailMaterialCode,
                    plate ? material.Code : ctx.State.EffectivePlateMaterialCode).IsValid) return false;
            return !plate || (Math.Min(ctx.State.PlateMidT, Math.Min(ctx.State.PlateIncT, ctx.State.CrossSectionPlatformT ?? ctx.State.PlateIncT)) >= material.MinWalkwayPlateMm
                && (ctx.PermittedPlates is not { Count: > 0 } || ctx.PermittedPlates.Contains(material.Code)));
        }
        if (old.ValueKind != JsonValueKind.Number || next.ValueKind != JsonValueKind.Number ||
            !old.TryGetDouble(out double current) || !next.TryGetDouble(out double proposed) ||
            !double.IsFinite(current) || !double.IsFinite(proposed) || proposed <= 0 || proposed == current) return false;
        switch (key)
        {
            case "mass_cap_hard": case "hard_mass_cap": case "mass_cap_kg": case "soft_mass_cap_kg":
                return ctx.MassCapKg == current && proposed > current &&
                    (key == "soft_mass_cap_kg" ? ctx.CapMode == MassCapMode.SoftWaivable && _csSoftMassWaivable :
                        ctx.CapMode == MassCapMode.Hard);
            case "min_clearance_mm":
                return current == ctx.Bridge.MinClearanceMm && proposed < current &&
                    proposed >= CrossSectionEnvelopeService.DefaultMinCollisionClearanceMm;
            case "rail_gauge":
                return ctx.Bridge.RailMode == "fixed" && ctx.Bridge.RailGaugeMm == current && ctx.PortalMinimum is null &&
                    CrossSectionEnvelopeService.Solve(ctx.Bridge with { RailGaugeMm = proposed }, (double)ctx.H)
                        .Candidates.Any(a => a.IsFeasible && (ctx.LockedN1 is null || a.N1 == ctx.LockedN1)
                            && (ctx.LockedN2 is null || a.N2 == ctx.LockedN2));
            case "n1": case "n2":
                if (ctx.PortalMinimum is not null || proposed != Math.Truncate(proposed) || proposed > 7 ||
                    (key == "n1" ? ctx.LockedN1 : ctx.LockedN2) != current) return false;
                return CrossSectionEnvelopeService.Solve(ctx.Bridge, (double)ctx.H).Candidates.Any(a => a.IsFeasible &&
                    a.N1 == (key == "n1" ? proposed : ctx.N1) && a.N2 == (key == "n2" ? proposed : ctx.N2));
            default:
                why = "当前画布未登记该锁定字段，无法自动改写。";
                return false;
        }
    }

    private async Task ConfirmRelaxationAsync(PendingSectionProposal proposal)
    {
        if (!CanRelax(proposal.Data, out var why) || DesignScopeIssue(true) is not null)
        {
            PostSectionMessage("未更改约束。" + why);
            return;
        }
        var field = Note(proposal.Data, "field");
        var next = proposal.Data.GetProperty("proposed_value");
        int n1 = CsSelectedN1, n2 = CsSelectedN2;
        var goal = _repairGoalText;
        ForgetSectionActions();
        _repairGoalText = goal;
        switch (field)
        {
            case "mass_cap_hard": case "hard_mass_cap": case "mass_cap_kg": case "soft_mass_cap_kg":
                _csSoftMassCapKg = next.GetDouble();
                break;
            case "min_clearance_mm":
                CsMinGapText = next.GetDouble().ToString("R", CultureInfo.InvariantCulture);
                _csDecisionMemory.UseCurrentThresholds(next.GetDouble(), BuildBridgeInputFromFields().MaxReachMm);
                break;
            case "rail_gauge":
                CsRailGaugeText = next.GetDouble().ToString("R", CultureInfo.InvariantCulture);
                var chosen = CrossSectionEnvelopeService.Solve(BuildBridgeInputFromFields(), (double)CsChordH).Candidates
                    .First(a => a.IsFeasible && (_csDecisionMemory.LockedN1 is null || a.N1 == _csDecisionMemory.LockedN1)
                        && (_csDecisionMemory.LockedN2 is null || a.N2 == _csDecisionMemory.LockedN2));
                (n1, n2) = (chosen.N1, chosen.N2);
                break;
            case "n1": case "n2":
                if (field == "n1") n1 = (int)next.GetDouble();
                else n2 = (int)next.GetDouble();
                _csDecisionMemory.ConfirmLayoutChange(field, n1, n2);
                break;
            case "plate_material":
                var material = VehicleMaterialCatalogService.GetMaterial(next.GetString());
                var platform = SectionMaterials().CrossSectionPlatformT;
                _sectionPlateDraft = (material.Code, material.DensityRatioVsSteel, platform);
                _csDecisionMemory.ConfirmPlateChange();
                SelectedPlateMaterialCode = material.Code;
                break;
            case "truss_material":
                _sectionTrussDraft = next.GetString()!;
                SelectedTrussMaterialCode = _sectionTrussDraft;
                break;
            default: return;
        }
        CsClarificationText = "";
        NotifyCrossSectionProvenanceChanged();
        UpdateCrossSectionBudgetStatus();
        InvalidateCrossSectionVerification("已确认单项约束变更");
        SolveCrossSectionCore();
        SelectSectionPair(n1, n2);
        PostSectionMessage($"已确认调整{DisplayIssue(field)}，从 {Note(proposal.Data, "current_value")} 改为 {next}。其余约束保留，正在重新寻优。");
        ShowDesignStep(3);
        await RunCrossLayerRepairAsync();
    }

    // Both the plan the controller accepted and its independent check must still be
    // for this project. A model-supplied path, a stale lock or a concept cannot run.
    private static async Task<byte[]> ReadFrozenSelectionAsync(JsonElement contract)
    {
        var identity = Note(contract, "design_sha256");
        if (!Regex.IsMatch(identity, @"\A[0-9a-f]{64}\z"))
            throw new InvalidDataException("缺少冻结构型摘要。");
        var path = Path.Combine(CrossSectionClosedLoopBridgeService.DefaultApdlRunsRoot, "section_designs", identity + ".json");
        if (!string.Equals(path, Note(contract, "design_json_path"), StringComparison.OrdinalIgnoreCase) ||
            !File.Exists(path) || File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint))
            throw new InvalidDataException("冻结构型位置不符合运行目录约定。");
        var bytes = await File.ReadAllBytesAsync(path);
        if (!Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).Equals(identity, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("冻结构型摘要不匹配。");
        return bytes;
    }

    private bool MatchesSelection(JsonElement design, JsonElement best)
    {
        var c = AdvisorContext();
        var x = design.GetProperty("n1").GetInt32();
        var y = design.GetProperty("n2").GetInt32();
        if (best.GetProperty("n1").GetInt32() != x || best.GetProperty("n2").GetInt32() != y ||
            !best.GetProperty("feasible").GetBoolean() || !best.GetProperty("mechanics_pass").GetBoolean() ||
            (c.LockedN1 ?? x) != x || (c.LockedN2 ?? y) != y || c.Locked("layout") && (x != c.N1 || y != c.N2) ||
            !CrossSectionLayout.Read(design).IsMotherTemplate || !c.Layout.IsMotherTemplate) return false;

        var bridge = design.GetProperty("bridge");
        foreach (var expected in JsonSerializer.SerializeToElement(c.Bridge, SectionDesignAdvisorService.JsonOptions).EnumerateObject())
        {
            if (expected.Name == "name") continue;
            if (!bridge.TryGetProperty(expected.Name, out var field)) return false;
            if (expected.Name == "inspection_targets")
            {
                if (!field.EnumerateArray().Select(v => v.GetString()).ToHashSet()
                    .SetEquals(expected.Value.EnumerateArray().Select(v => v.GetString()))) return false;
            }
            else if (field.ValueKind != expected.Value.ValueKind ||
                (field.ValueKind == JsonValueKind.Number ? field.GetDouble() != expected.Value.GetDouble() :
                    field.ToString() != expected.Value.ToString())) return false;
        }
        if ((bridge.TryGetProperty("wind_q_pa", out var wind) ? wind.GetDouble() : 125d) != c.State.WindPressurePa) return false;
        var chord = design.GetProperty("chord_mm");
        if (chord.GetArrayLength() != 3 || c.Locked("chord_section") &&
            (chord[0].GetDecimal(), chord[1].GetDecimal(), chord[2].GetDecimal(),
             design.GetProperty("web_mm").GetDecimal(), design.GetProperty("col70_mm").GetDecimal()) != (c.B, c.H, c.T, c.Web, c.Column))
            return false;
        if (!CrossSectionEnvelopeService.EvaluateSingleCandidate(c.Bridge, x, y, chord[1].GetDouble()).IsFeasible) return false;

        var material = design.GetProperty("material_profile");
        var plate = Note(material, "plate");
        if (Note(material, "truss") != c.State.TrussMaterialCode || Note(material, "portal") != c.State.PortalMaterialCode ||
            Note(material, "guard") != c.State.GuardrailMaterialCode ||
            c.Locked("plate_material") && plate != c.State.EffectivePlateMaterialCode ||
            c.PermittedPlates is { Count: > 0 } && plate != c.State.EffectivePlateMaterialCode && !c.PermittedPlates.Contains(plate) ||
            !VehicleMaterialCatalogService.ValidateAndResolveLimits(c.State.TrussMaterialCode,
                c.State.PortalMaterialCode, c.State.GuardrailMaterialCode, plate).IsValid) return false;
        var sizes = material.GetProperty("plate_mm");
        if (sizes.GetArrayLength() != 3) return false;
        var platform = material.TryGetProperty("p16_mm", out var p16) ? p16.GetDecimal() : sizes[1].GetDecimal();
        return !c.Locked("plate_thickness") ||
            (sizes[0].GetDecimal(), sizes[1].GetDecimal(), sizes[2].GetDecimal(), platform) ==
            (c.State.PlateMidT, c.State.PlateIncT, c.State.EffectivePlateKickT, c.State.CrossSectionPlatformT ?? c.State.PlateIncT);
    }

    private async Task DiagnoseSectionAsync(CrossSectionApdlResult result, string snapshot)
    {
        var context = AdvisorContext();
        var issues = string.Join("、", result.Violations);
        var facts = new List<string>();
        if (result.LimCantMm > 0 && Math.Abs(result.Lc5UyTipMm) > result.LimCantMm)
            facts.Add($"LC5 悬臂挠度 {Math.Abs(result.Lc5UyTipMm):0.##} mm，限值 {result.LimCantMm:0.##} mm。优先复核悬臂长度、弦杆抗弯刚度与支承条件。");
        if (result.SAllowLc2Mpa > 0 && result.Lc2SmainMpa > result.SAllowLc2Mpa)
            facts.Add($"LC2 主应力 {result.Lc2SmainMpa:0.##} MPa，限值 {result.SAllowLc2Mpa:0.##} MPa。先定位峰值杆件，再比较截面模量与连接做法。");
        if (!context.Layout.CustomAngleMode && Regex.IsMatch(issues, "MODAL|FREQ|F1|模态", RegexOptions.IgnoreCase))
            facts.Add((result.FMode1Hz > 0 ? $"一阶频率 {result.FMode1Hz:0.##} Hz。" : "") + "检查低阶振型与激励频带，复核支承和质量分布。");
        if (!context.Layout.CustomAngleMode && Regex.IsMatch(issues, "FAT|K4|疲劳", RegexOptions.IgnoreCase))
            facts.Add((result.NfK4 > 0 ? $"疲劳系数 {result.NfK4:0.###}。" : "") + "核对工作级别、焊接细节与应力幅，再评估局部加强。");
        if (Regex.IsMatch(issues, "PLATE|P11|P16|P18|踩踏", RegexOptions.IgnoreCase))
            facts.Add("核对超限分区的板厚、无支承跨度和局部踩踏工况，不能用整体应力替代局部检查。");
        if (facts.Count == 0) facts.Add("请先核对报告中的缺项、载荷组合和边界条件，现有数值不足以归因。");
        var kb = await Task.Run(() => SectionDesignAdvisorService.SectionKnowledge(context, issues + " " + string.Join(" ", facts), diagnosis: true));
        if (snapshot != SectionSnapshot() || !ReferenceEquals(_lastCrossSectionApdl, result)) return;
        ShowKnowledgeHits(kb);
        var source = kb.Hits.FirstOrDefault(h => h.StoreId == "standards");
        var basis = source is null ? "本地规范未直接命中，判据待核。" :
            $"复核依据　{source.Title} · {CrossSectionClosedLoopBridgeService.Clause(source)}";
        var body = string.Join("\n", facts);
        bool live = false;
        if (_llmService.IsLiveLlmAvailable)
        {
            try
            {
                var prompt = JsonSerializer.Serialize(new { context.Bridge, context.Layout, context.Locks,
                    context.N1, context.N2, context.B, context.H, context.T, context.Web, context.Column,
                    context.State.TrussMaterialCode, context.State.PlateSpecText, context.State.WindPressurePa,
                    engineering_release = false, whole_vehicle_verified = false,
                    measured_apdl = SectionDesignAdvisorService.Observations(result), facts,
                    knowledge = CrossSectionClosedLoopBridgeService.FormatKnowledgeExcerpt(kb) }, SectionDesignAdvisorService.JsonOptions);
                var advice = await _llmService.CompleteAgentPromptAsync(
                    "作为结构工程师，根据真实超限和缺项诊断可能根因，提出下一轮可核验的措施。引用给定六库条文编号，" +
                    "不虚构实算数据、规范或已确认的原因。不能执行或暗示已执行改锁、求解或放行。", prompt);
                if (SectionDesignAdvisorService.Grounded(advice, prompt))
                {
                    body += "\n" + advice.Trim();
                    live = true;
                }
            }
            catch (Exception) { /* Keep the observed failure and deterministic advice. */ }
        }
        if (snapshot != SectionSnapshot() || !ReferenceEquals(_lastCrossSectionApdl, result)) return;
        var button = new ChatSuggestedAction("启动 AI 自主闭环修正", "AI 自主闭环修正", "SectionRepair");
        _diagnosticAction = (button, snapshot);
        var report = string.Join("、", result.Violations.Select(DisplayIssue).Distinct());
        var badge = SectionApdlRunner is not null ? "离线演示 · 模拟 ANSYS 报告" : live ? "ChatGPT · 超限诊断" : "本地工程诊断";
        PostSectionMessage($"**ANSYS 初筛未通过 · 原因排查**\n" + (issues.Length == 0 ? "" : $"报告项　{report}\n") +
            $"{body}\n{basis}\n以上为待验证原因，修改后必须重新实算。" +
            (context.Layout.CustomAngleMode ? "连续自定义倾角需先恢复锁定值才能启动联合修正。" : ""),
            context.Layout.CustomAngleMode ? [] : [button], badge, live ? "Llm" : "LocalEngine");
    }
}
