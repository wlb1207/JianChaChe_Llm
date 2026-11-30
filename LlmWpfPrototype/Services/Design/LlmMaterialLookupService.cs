using System.Globalization;
using System.Text;
using System.Text.Json;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

public sealed record CustomMaterialLookupDraft(
    bool Succeeded,
    string RequestedGrade,
    string TargetZone,
    EngineeringMaterialSpec? Material,
    bool CanApplyToRequestedZone,
    string BlockReason,
    string ConfirmationMarkdown,
    string ErrorMessage = "");

/// <summary>
/// Out-of-catalog material research agent:
/// Queries the configured Cloud LLM for standard mechanical/physical properties of an unknown material grade,
/// then applies DETERMINISTIC engineering formula verification (GB/T 3811 Table 22 / Eq. 28 or GB 50429 HAZ)
/// and strict physical / weldability safety guardrails before presenting an engineer confirmation card.
/// </summary>
public static class LlmMaterialLookupService
{
    private static readonly string[] KnownNonWeldableTokens = ["7075", "2024", "7050", "7068", "2014"];

    private const string LookupSystemPrompt =
        "你是桥梁检查车结构材料与国标金属材料数据库专家。\n" +
        "用户请求查询一个本机内置材料库之外的金属/结构材料牌号，以便后续经工程师复核后写入 ANSYS APDL 仿真与设计计算书。\n" +
        "请严格依据现行国标（GB/T）、欧标（EN）或美标（ASTM）给出该牌号的真实物理力学参数，并严格评估其是否可熔焊及焊接热影响区（HAZ）强度折减。\n" +
        "禁止胡编数值！若该牌号属于不可焊航空铝（如 7075-T6 / 2024-T3），必须将 is_weldable 设为 false 并在 process_note 中明确警告。\n" +
        "你必须仅返回一个合法 JSON 对象，不要包含 Markdown 代码块或任何多余文字：\n" +
        "{\n" +
        "  \"found\": true或false,\n" +
        "  \"code\": \"规范标准牌号，如 S355J2 / Q295NH / 7075-T6\",\n" +
        "  \"display_name\": \"牌号 + 简明中文材质名，如 S355J2 欧标低温低合金结构钢\",\n" +
        "  \"family\": \"Steel 或 Aluminum 或 StainlessSteel 或 Other\",\n" +
        "  \"standard_ref\": \"执行标准编号，如 EN 10025-2 / GB/T 4171-2008 / GB/T 3190\",\n" +
        "  \"elastic_modulus_mpa\": 206000,\n" +
        "  \"poisson_ratio\": 0.28,\n" +
        "  \"density_kg_per_m3\": 7850,\n" +
        "  \"yield_strength_mpa\": 355,\n" +
        "  \"tensile_strength_mpa\": 470,\n" +
        "  \"is_weldable\": true或false,\n" +
        "  \"welded_haz_factor\": 1.0(钢材取1.0；可焊6xxx/5xxx铝合金取0.48~0.65；不可焊填0),\n" +
        "  \"recommended_zones\": [\"Truss\", \"Portal\", \"Guardrail\", \"WalkwayPlate\", \"Flange\"],\n" +
        "  \"process_note\": \"简明焊接/防腐/低温工艺与工程注意事项\",\n" +
        "  \"source_basis\": \"主要参考标准与手册依据说明\"\n" +
        "}";

    public static async Task<CustomMaterialLookupDraft> LookupAndVerifyAsync(
        ILlmService llmService,
        string requestedGrade,
        string targetZone,
        FiveDomainStateRecord currentState,
        CancellationToken cancellationToken = default)
    {
        if (string.IsNullOrWhiteSpace(requestedGrade))
        {
            return new CustomMaterialLookupDraft(false, string.Empty, targetZone, null, false, string.Empty, string.Empty, "未指定要查询的材料牌号。");
        }

        if (!llmService.IsLiveLlmAvailable)
        {
            return new CustomMaterialLookupDraft(
                Succeeded: false,
                RequestedGrade: requestedGrade,
                TargetZone: targetZone,
                Material: null,
                CanApplyToRequestedZone: false,
                BlockReason: "当前未连接云端大模型",
                ConfirmationMarkdown: $"本地内置国标材料库（16 种）中未收录牌号 **`{requestedGrade}`**，且当前处于离线/模拟模式，无法调用大模型自动检索新材料参数。\n\n请先连接云端大模型，或点击上方 **「🧪 选材」** 按钮从 16 种已核验国标材料中选择。",
                ErrorMessage: "云端大模型未在线");
        }

        var userPrompt =
            $"请检索并结构化返回工程材料牌号【{requestedGrade}】的真实标准物理力学参数。\n" +
            $"用户计划将该材料用于桥梁检查车（JC-GD-NG）的【{TranslateZoneName(targetZone)}】部位。\n" +
            $"当前项目已有材料配置：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(currentState)}。\n" +
            "请严格返回 JSON。";

        try
        {
            var rawJson = await llmService.CompleteAgentPromptAsync(LookupSystemPrompt, userPrompt, cancellationToken: cancellationToken);
            if (string.IsNullOrWhiteSpace(rawJson))
            {
                return new CustomMaterialLookupDraft(false, requestedGrade, targetZone, null, false, string.Empty,
                    $"大模型未能返回关于 **`{requestedGrade}`** 的有效参数，请检查牌号拼写后重试。", "empty_llm_response");
            }

            var json = ExtractJsonObject(rawJson);
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;

            if (root.TryGetProperty("found", out var foundEl) && foundEl.ValueKind == JsonValueKind.False)
            {
                return new CustomMaterialLookupDraft(false, requestedGrade, targetZone, null, false, string.Empty,
                    $"未在标准金属材料体系中识别到牌号 **`{requestedGrade}`**，请确认标准牌号名称（例如 `S355J2`、`Q295NH`、`6082-T6`、`5083-H116`、`304`、`316L`）后重试。",
                    "material_not_found");
            }

            var code = ReadString(root, "code", requestedGrade.Trim().ToUpperInvariant());
            var displayName = ReadString(root, "display_name", $"{code}（AI检索材料）");
            var family = NormalizeFamily(ReadString(root, "family", "Steel"));
            var standardRef = ReadString(root, "standard_ref", "AI检索标准待复核");
            var eMpa = ReadDouble(root, "elastic_modulus_mpa", 0);
            var nu = ReadDouble(root, "poisson_ratio", 0);
            var rho = ReadDouble(root, "density_kg_per_m3", 0);
            var fy = ReadDouble(root, "yield_strength_mpa", 0);
            var fu = ReadDouble(root, "tensile_strength_mpa", 0);
            var isWeldable = ReadBool(root, "is_weldable", true);
            var hazFactor = ReadDouble(root, "welded_haz_factor", family == "Aluminum" ? 0.50 : 1.0);
            var processNote = ReadString(root, "process_note", "由大模型检索生成，正式送审前请对照材质质保书人工复核。");
            var sourceBasis = ReadString(root, "source_basis", standardRef);

            // Deterministic physical sanity verification (reject hallucinated or corrupted numbers)
            var sanityErrors = new List<string>();
            if (eMpa is < 20000 or > 500000) sanityErrors.Add($"弹性模量 E={eMpa:0} MPa 超出常见结构金属物理区间");
            if (nu is < 0.15 or > 0.45) sanityErrors.Add($"泊松比 ν={nu:0.00} 超出金属物理区间");
            if (rho is < 1000 or > 20000) sanityErrors.Add($"密度 ρ={rho:0} kg/m³ 超出金属物理区间");
            if (fy is < 30 or > 2000) sanityErrors.Add($"屈服强度 {fy:0} MPa 超出工程金属物理区间");
            if (fu < fy || fu > 2600) sanityErrors.Add($"抗拉强度 {fu:0} MPa 小于屈服强度或异常");

            if (sanityErrors.Count > 0)
            {
                return new CustomMaterialLookupDraft(false, requestedGrade, targetZone, null, false, string.Empty,
                    $"### ⚠️ 新材料 `{requestedGrade}` 物理一致性校验未通过\n\n大模型返回的参数存在物理异常，系统已自动拒收（不会写入仿真或材料库）：\n- " +
                    string.Join("\n- ", sanityErrors),
                    "physics_sanity_failed");
            }

            // Hard safety guardrail for well-known non-weldable aerospace alloys even if LLM omitted is_weldable=false
            if (KnownNonWeldableTokens.Any(tok => code.Contains(tok, StringComparison.OrdinalIgnoreCase) || requestedGrade.Contains(tok, StringComparison.OrdinalIgnoreCase)))
            {
                isWeldable = false;
                hazFactor = 0.0;
                if (!processNote.Contains("不可焊", StringComparison.Ordinal) && !processNote.Contains("严禁", StringComparison.Ordinal))
                {
                    processNote = "⚠️ 属不可熔焊高强航空铝合金（焊接极易热裂），严禁用于焊接主桁架与焊接护栏，仅可作纯机械螺栓连接件。" + processNote;
                }
            }

            // Deterministic allowable stress calculation (NEVER trust LLM mental arithmetic!)
            double allowA, allowB, allowC, consA, consB, consC, hazStrength;
            string fatigueFamily;
            if (string.Equals(family, "Aluminum", StringComparison.OrdinalIgnoreCase))
            {
                var safeHaz = isWeldable ? Math.Clamp(hazFactor <= 0 ? 0.50 : hazFactor, 0.35, 0.85) : 0.0;
                hazStrength = isWeldable ? Math.Round(fy * safeHaz, 1) : Math.Round(fy * 0.50, 1);
                allowA = Math.Round(hazStrength / 1.48, 1);
                allowB = Math.Round(hazStrength / 1.34, 1);
                allowC = Math.Round(hazStrength / 1.22, 1);
                consA = allowA;
                consB = allowB;
                consC = allowC;
                fatigueFamily = "Aluminum6061";
            }
            else
            {
                hazStrength = fy;
                allowA = Math.Round(fy / 1.48, 1);
                allowB = Math.Round(fy / 1.34, 1);
                allowC = Math.Round(fy / 1.22, 1);
                var yieldRatio = fy / Math.Max(1.0, fu);
                if (yieldRatio >= 0.70)
                {
                    // GB/T 3811-2008 Eq. (28) conservative high-strength steel adjustment
                    var effS = 0.5 * fy + 0.35 * fu;
                    consA = Math.Round(effS / 1.48, 1);
                    consB = Math.Round(effS / 1.34, 1);
                    consC = Math.Round(effS / 1.22, 1);
                }
                else
                {
                    consA = allowA;
                    consB = allowB;
                    consC = allowC;
                }
                fatigueFamily = fy >= 300.0 ? "SteelQ355" : "SteelQ235";
            }

            var zones = ParseAllowedZones(root, family, isWeldable);
            var spec = new EngineeringMaterialSpec
            {
                Code = code,
                DisplayName = displayName.Contains(code, StringComparison.OrdinalIgnoreCase) ? displayName : $"{code} {displayName}",
                Family = family,
                StandardRef = standardRef,
                ElasticModulusMpa = Math.Round(eMpa, 0),
                PoissonRatio = Math.Round(nu, 3),
                DensityKgPerM3 = Math.Round(rho, 0),
                YieldStrengthMpa = Math.Round(fy, 1),
                TensileStrengthMpa = Math.Round(fu, 1),
                WeldedHazStrengthMpa = hazStrength,
                AllowableComboAMpa = allowA,
                AllowableComboBMpa = allowB,
                AllowableComboCMpa = allowC,
                ConservativeComboAMpa = consA,
                ConservativeComboBMpa = consB,
                ConservativeComboCMpa = consC,
                MinWallMildMm = family == "Aluminum" ? 4.0m : 2.5m,
                MinWallModerateMm = family == "Aluminum" ? 4.0m : 4.0m,
                MinWallSevereMm = family == "Aluminum" ? 5.0m : 6.0m,
                MinWalkwayPlateMm = family == "Aluminum" ? 5.0m : 3.5m,
                FatigueCurveFamily = fatigueFamily,
                SolidWorksMaterialName = code,
                IsWeldable = isWeldable,
                IsCustomAiRetrieved = true,
                SourceCitation = sourceBasis,
                AllowedZones = zones,
                ProcessNote = $"[AI检索待复核] {processNote}"
            };

            // Check whether this candidate can legally be applied to the requested zone
            var (canApply, blockReason) = EvaluateTargetZoneLegality(spec, targetZone, currentState);

            var sb = new StringBuilder();
            sb.AppendLine($"### 🔍 AI 检索新材料参数确认卡（待工程师复核） · `{spec.Code}`");
            sb.AppendLine();
            sb.AppendLine($"> **来源与核验机制**：基本物理参数由大模型依据 `{spec.StandardRef}` 检索生成；组合 A/B/C 许用应力、屈强比修正与可焊性红线已由**本机确定性工程公式**自动复算把关。确认入库后将永久保存至本机自定义材料库并同步出现在下拉菜单中。");
            sb.AppendLine();
            sb.AppendLine("| 属性项 | 检索与确定性复算取值 | 工程口径说明 |");
            sb.AppendLine("| :--- | :---: | :--- |");
            sb.AppendLine($"| **材料牌号与分类** | `{spec.Code}`（{TranslateFamily(spec.Family)}） | {spec.DisplayName} |");
            sb.AppendLine($"| **执行标准依据** | {spec.StandardRef} | {spec.SourceCitation} |");
            sb.AppendLine($"| **弹性模量 E / 泊松比 ν** | **{spec.ElasticModulusMpa:0} MPa** / {spec.PoissonRatio:0.00} | 直接写入 ANSYS `MP,EX/PRXY` |");
            sb.AppendLine($"| **密度 ρ** | **{spec.DensityKgPerM3:0} kg/m³** | 相对钢密度比 `{spec.DensityRatioVsSteel:0.000}` |");
            sb.AppendLine($"| **屈服 / 抗拉强度** | {spec.YieldStrengthMpa:0.0} / {spec.TensileStrengthMpa:0.0} MPa | {(spec.IsAluminum ? $"焊态 HAZ 有效强度 ≈ {spec.WeldedHazStrengthMpa:0.0} MPa" : $"屈强比 σs/σb = {spec.YieldStrengthMpa / Math.Max(1.0, spec.TensileStrengthMpa):0.000}")} |");
            sb.AppendLine($"| **本机复算许用应力 (A/B/C)** | **{spec.AllowableComboAMpa:0.0} / {spec.AllowableComboBMpa:0.0} / {spec.AllowableComboCMpa:0.0} MPa** | {(Math.Abs(spec.AllowableComboAMpa - spec.ConservativeComboAMpa) > 0.2 ? $"GB/T 3811 式(28)保守值：{spec.ConservativeComboAMpa:0.0} / {spec.ConservativeComboBMpa:0.0} / {spec.ConservativeComboCMpa:0.0} MPa" : (spec.IsAluminum ? "按 GB 50429 焊态 HAZ / (1.48, 1.34, 1.22)" : "按 GB/T 3811 表 22 屈服比值"))} |");
            sb.AppendLine($"| **可熔焊性判定** | {(spec.IsWeldable ? "✅ 可熔焊" : "❌ 严禁熔焊")} | 允许适用部位：{string.Join(" / ", spec.AllowedZones.Select(TranslateZoneName))} |");
            sb.AppendLine();
            sb.AppendLine($"- **工艺与复核提示**：{spec.ProcessNote}");

            if (!canApply)
            {
                sb.AppendLine();
                sb.AppendLine($"- **🛑 目标部位红线拦截（{TranslateZoneName(targetZone)}）**：{blockReason}");
                sb.Append("因触发上述强制工程红线，系统**禁止**将该材料应用到当前指定部位；请改选合规牌号或调整适用部位。");
            }
            else
            {
                sb.AppendLine();
                sb.Append($"如以上参数经您复核无误，请点击下方 **「✅ 确认入库并应用到{TranslateZoneName(targetZone)}」**（或直接回复 `确认保存并应用新材料`），系统将永久保存 `{spec.Code}` 至本机材料库并立即生效。");
            }

            return new CustomMaterialLookupDraft(
                Succeeded: true,
                RequestedGrade: requestedGrade,
                TargetZone: targetZone,
                Material: spec,
                CanApplyToRequestedZone: canApply,
                BlockReason: blockReason,
                ConfirmationMarkdown: sb.ToString());
        }
        catch (Exception ex)
        {
            return new CustomMaterialLookupDraft(false, requestedGrade, targetZone, null, false, string.Empty,
                $"检索新材料 `{requestedGrade}` 时解析失败（{ex.Message}），请稍后重试或直接从内置 16 种国标材料中选择。",
                ex.Message);
        }
    }

    private static (bool CanApply, string BlockReason) EvaluateTargetZoneLegality(
        EngineeringMaterialSpec spec,
        string targetZone,
        FiveDomainStateRecord currentState)
    {
        if (string.Equals(targetZone, "Portal", StringComparison.OrdinalIgnoreCase) &&
            !string.Equals(spec.Family, "Steel", StringComparison.OrdinalIgnoreCase))
        {
            return (false, $"上部固定/活动门架 H150 按 JT/T 1430—2022 5.3.1.2 必须采用结构钢材，不允许选用 {spec.Code}（{TranslateFamily(spec.Family)}）。");
        }

        if ((string.Equals(targetZone, "Truss", StringComparison.OrdinalIgnoreCase) ||
             string.Equals(targetZone, "Guardrail", StringComparison.OrdinalIgnoreCase)) &&
            !spec.IsWeldable)
        {
            return (false, $"{spec.Code} 属于不可熔焊材料（存在严重焊接热裂风险），严禁用于焊接主桁架或焊接安全护栏。");
        }

        if (string.Equals(targetZone, "Guardrail", StringComparison.OrdinalIgnoreCase))
        {
            var curTruss = VehicleMaterialCatalogService.GetMaterial(currentState.TrussMaterialCode, "Q355B");
            if (curTruss.IsAluminum != spec.IsAluminum)
            {
                return (false, $"安全护栏（{spec.Code}）与当前主桁架（{curTruss.Code}）属钢/铝异种金属，无法直接熔焊。");
            }
        }

        if (!spec.AllowedZones.Contains(targetZone, StringComparer.OrdinalIgnoreCase) &&
            !string.Equals(targetZone, "CatalogOnly", StringComparison.OrdinalIgnoreCase))
        {
            return (false, $"经评估 {spec.Code} 不推荐用于【{TranslateZoneName(targetZone)}】部位。");
        }

        return (true, string.Empty);
    }

    private static List<string> ParseAllowedZones(JsonElement root, string family, bool isWeldable)
    {
        var result = new List<string>();
        if (root.TryGetProperty("recommended_zones", out var zonesEl) && zonesEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in zonesEl.EnumerateArray())
            {
                var z = item.GetString()?.Trim();
                if (z is "Truss" or "Portal" or "Guardrail" or "WalkwayPlate" or "Flange")
                {
                    result.Add(z);
                }
            }
        }

        if (result.Count == 0)
        {
            result = family switch
            {
                "Steel" => ["Truss", "Portal", "Guardrail", "WalkwayPlate", "Flange"],
                "Aluminum" => isWeldable ? ["Truss", "Guardrail", "WalkwayPlate", "Flange"] : ["WalkwayPlate"],
                "StainlessSteel" => ["Guardrail", "WalkwayPlate", "Flange"],
                _ => ["WalkwayPlate"]
            };
        }

        // Enforce hard JT/T 1430 & weldability zone boundaries
        if (!string.Equals(family, "Steel", StringComparison.OrdinalIgnoreCase))
        {
            result.RemoveAll(z => string.Equals(z, "Portal", StringComparison.OrdinalIgnoreCase));
        }
        if (!isWeldable)
        {
            result.RemoveAll(z => string.Equals(z, "Truss", StringComparison.OrdinalIgnoreCase) ||
                                  string.Equals(z, "Guardrail", StringComparison.OrdinalIgnoreCase));
        }

        return result.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    }

    private static string ExtractJsonObject(string raw)
    {
        var start = raw.IndexOf('{');
        var end = raw.LastIndexOf('}');
        if (start >= 0 && end > start)
        {
            return raw[start..(end + 1)];
        }
        return raw.Trim();
    }

    private static string NormalizeFamily(string raw)
    {
        if (raw.Contains("Stainless", StringComparison.OrdinalIgnoreCase) || raw.Contains("不锈", StringComparison.Ordinal))
            return "StainlessSteel";
        if (raw.Contains("Alum", StringComparison.OrdinalIgnoreCase) || raw.Contains("铝", StringComparison.Ordinal))
            return "Aluminum";
        if (raw.Contains("Steel", StringComparison.OrdinalIgnoreCase) || raw.Contains("钢", StringComparison.Ordinal))
            return "Steel";
        return "Other";
    }

    private static string ReadString(JsonElement root, string prop, string fallback) =>
        root.TryGetProperty(prop, out var el) && el.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(el.GetString())
            ? el.GetString()!.Trim()
            : fallback;

    private static double ReadDouble(JsonElement root, string prop, double fallback)
    {
        if (!root.TryGetProperty(prop, out var el)) return fallback;
        if (el.ValueKind == JsonValueKind.Number && el.TryGetDouble(out var d)) return d;
        if (el.ValueKind == JsonValueKind.String && double.TryParse(el.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed)) return parsed;
        return fallback;
    }

    private static bool ReadBool(JsonElement root, string prop, bool fallback) =>
        root.TryGetProperty(prop, out var el) && (el.ValueKind == JsonValueKind.True || el.ValueKind == JsonValueKind.False)
            ? el.GetBoolean()
            : fallback;

    private static string TranslateFamily(string family) => family switch
    {
        "Steel" => "结构钢",
        "Aluminum" => "铝合金",
        "StainlessSteel" => "不锈钢",
        _ => "特种金属材料"
    };

    public static string TranslateZoneName(string zone) => zone switch
    {
        "Truss" => "主桁架/端塔/法兰",
        "Portal" => "上部 H150 门架",
        "Guardrail" => "30×30 安全护栏",
        "WalkwayPlate" => "走道花纹板",
        "Flange" => "对接法兰",
        "CatalogOnly" => "本机自定义材料库",
        _ => zone
    };
}
