using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Design;

public sealed class FiveDomainCadWhitelistDocument
{
    [JsonPropertyName("version")]
    public string Version { get; set; } = string.Empty;

    [JsonPropertyName("domains")]
    public List<FiveDomainCadWhitelistDomain> Domains { get; set; } = [];
}

public sealed class FiveDomainCadWhitelistDomain
{
    [JsonPropertyName("domain_id")]
    public string DomainId { get; set; } = string.Empty;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("tier")]
    public string Tier { get; set; } = string.Empty;

    [JsonPropertyName("part_count")]
    public int PartCount { get; set; }

    [JsonPropertyName("instance_count")]
    public int InstanceCount { get; set; }

    [JsonPropertyName("mass_kg")]
    public double MassKg { get; set; }

    [JsonPropertyName("recommended_cad_mode")]
    public string RecommendedCadMode { get; set; } = string.Empty;

    [JsonPropertyName("parts")]
    public List<FiveDomainCadWhitelistPart> Parts { get; set; } = [];
}

public sealed class FiveDomainCadWhitelistPart
{
    [JsonPropertyName("rel_path")]
    public string RelPath { get; set; } = string.Empty;

    [JsonPropertyName("qty")]
    public int Qty { get; set; }

    [JsonPropertyName("mass_kg")]
    public double MassKg { get; set; }

    [JsonPropertyName("modeling")]
    public string Modeling { get; set; } = string.Empty;

    [JsonPropertyName("dims")]
    public FiveDomainCadWhitelistPartDims Dims { get; set; } = new();
}

public sealed class FiveDomainCadWhitelistPartDims
{
    [JsonPropertyName("width")]
    public string Width { get; set; } = string.Empty;

    [JsonPropertyName("height")]
    public string Height { get; set; } = string.Empty;

    [JsonPropertyName("thickness")]
    public string Thickness { get; set; } = string.Empty;

    [JsonPropertyName("thickness_dims")]
    public List<string> ThicknessDims { get; set; } = [];
}

public static class FiveDomainCadWhitelistLoader
{
    public const string FileName = "cad-tier1-five-domain-whitelist.json";

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true,
        ReadCommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true
    };

    private static readonly object SyncRoot = new();
    private static FiveDomainCadWhitelistDocument? _cached;
    private static DateTime _cachedWriteUtc;
    private static string _cachedPath = string.Empty;

    public static FiveDomainCadWhitelistDocument Load()
    {
        var path = ResolvePath();
        lock (SyncRoot)
        {
            if (File.Exists(path))
            {
                var writeUtc = File.GetLastWriteTimeUtc(path);
                if (_cached is not null &&
                    string.Equals(_cachedPath, path, StringComparison.OrdinalIgnoreCase) &&
                    _cachedWriteUtc == writeUtc)
                {
                    return _cached;
                }

                try
                {
                    var json = File.ReadAllText(path, Encoding.UTF8);
                    var parsed = JsonSerializer.Deserialize<FiveDomainCadWhitelistDocument>(json, JsonOptions);
                    if (parsed is not null && parsed.Domains.Count > 0)
                    {
                        _cached = parsed;
                        _cachedWriteUtc = writeUtc;
                        _cachedPath = path;
                        return parsed;
                    }
                }
                catch
                {
                }
            }

            return _cached ?? new FiveDomainCadWhitelistDocument();
        }
    }

    private static string ResolvePath()
    {
        var bundled = AppPaths.GetBundledConfigPath(FileName);
        if (File.Exists(bundled))
        {
            return bundled;
        }

        var asmDir = Path.GetDirectoryName(typeof(FiveDomainCadWhitelistLoader).Assembly.Location);
        if (!string.IsNullOrWhiteSpace(asmDir))
        {
            var asmCandidate = Path.Combine(asmDir, "Config", FileName);
            if (File.Exists(asmCandidate))
            {
                return asmCandidate;
            }
        }

        return Path.Combine(AppPaths.ProjectRoot, "Config", FileName);
    }
}

public sealed record FiveDomainCadDomainChangeSummary(
    string DomainId,
    string DomainName,
    string ChangeDescription,
    int PartCount,
    int InstanceCount,
    string CadTierNote);

public sealed record FiveDomainCadPlan(
    bool IsBlockedByGuardrail,
    string GuardrailBlockMessage,
    string SchemeLabel,
    string ScenarioTag,
    FiveDomainParameterTarget TargetParameters,
    bool ModifyG1Upper,
    bool ModifyG2Lower,
    bool ModifyG2CEndColumns,
    bool ModifyG3Webs,
    bool ModifyG4EndTower,
    bool ModifyG6Plates,
    bool IncludeRedTubeLinkage,
    decimal? RedTubeTargetLengthMm,
    bool RequiresAluminumMaterialChangeNote,
    IReadOnlyList<FiveDomainCadDomainChangeSummary> DomainChanges,
    IReadOnlyList<string> Advisories)
{
    public int TotalAffectedParts => DomainChanges.Sum(d => d.PartCount);
    public int TotalAffectedInstances => DomainChanges.Sum(d => d.InstanceCount);

    public string BuildConfirmationSummary()
    {
        var parts = DomainChanges.Select(d => $"{d.DomainName}：{d.ChangeDescription}（{d.PartCount}件/{d.InstanceCount}实例）");
        return $"{SchemeLabel} — " + string.Join("；", parts);
    }

    public string BuildConfirmationBubbleText()
    {
        var sb = new StringBuilder();
        sb.AppendLine($"待确认 5 域零干涉 SolidWorks 改模计划：**{SchemeLabel}**");
        sb.AppendLine();
        sb.AppendLine($"- **联动覆盖范围**：共 **{TotalAffectedParts} 个独立零件 / {TotalAffectedInstances} 个总装实例**（全部属于 Stage 1 实测 **Tier 1 零干涉白名单**，外廓锁定域仅改壁厚，不触发穿模干涉）。");
        foreach (var ch in DomainChanges)
        {
            sb.AppendLine($"  - **{ch.DomainId} {ch.DomainName}**：{ch.ChangeDescription}（{ch.PartCount} 件 / {ch.InstanceCount} 实例；{ch.CadTierNote}）");
        }

        if (IncludeRedTubeLinkage && RedTubeTargetLengthMm.HasValue)
        {
            var clearWidth = RedTubeTargetLengthMm.Value - 10m;
            sb.AppendLine($"  - **上弦横向红管自动联动**：同步补偿缩/扩至 **{RedTubeTargetLengthMm.Value:0.#} mm**（通道净宽约 **{clearWidth:0.#} mm** ≫ 800 mm，JT/T 1430 表 2）。");
        }

        if (RequiresAluminumMaterialChangeNote)
        {
            sb.AppendLine("  - ⚠️ **跨材工艺单提醒**：本方案走道花纹板将按 **5.0 mm 5052 铝花纹板** 同步几何厚度；SolidWorks 几何更新完成后，请同步将走道板材料属性切换为 5052 铝合金并在钢/铝贴合面增加绝缘防电偶腐蚀垫片。");
        }

        foreach (var adv in Advisories)
        {
            sb.AppendLine($"  - ℹ️ {adv}");
        }

        sb.AppendLine();
        sb.Append("确认后将通过单一事务校验、写入、强制重建、保存并回读核对（任一零件失败自动全量回滚，原厂初始模型只读隔离）。请点击下方**「确认执行改模」**或发送“**确认修改**” / “**取消修改**”。");
        return sb.ToString().TrimEnd();
    }
}

public sealed record FiveDomainCadExecutionReceipt(
    bool Succeeded,
    int TotalDimensionsUpdated,
    int TotalUniquePartsUpdated,
    long ElapsedMs,
    string ErrorMessage = "");

/// <summary>
/// Stage 3 Module C: 5-Domain Tier-1 Zero-Interference SolidWorks Parametric Actuator.
/// Maps high-level 5-domain design schemes (方案A~F / last verified ANSYS scheme) AND direct single-domain
/// Tier-1 commands (G2C end columns, G3 main webs, G4 end tower, G6 walkway plates) into transactional
/// SolidWorksDimensionUpdateRequest lists while enforcing all Stage 1 interference & Stage 2.5 local-bending
/// / corrosion hard guardrails.
/// </summary>
public static class FiveDomainSolidWorksPlanService
{
    private static readonly string[] NegativePhrases =
    [
        "不要", "别改", "不改", "取消", "不用", "不需要", "先别", "暂不", "不想", "别动"
    ];

    private static readonly string[] PureQuestionSuffixes =
    [
        "?", "？", "行不行", "可以吗", "能不能", "好不好", "怎么样", "多少", "为什么", "是否合适", "划算吗"
    ];

    private static readonly Regex SchemeLetterRegex = new(
        @"(?:方案\s*(?<letter>[A-Fa-f])(?![A-Za-z])|(?<![A-Za-z])(?<letter>[A-Fa-f])\s*方案)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex SchemeIndexRegex = new(
        @"(?:方案\s*(?<num>[1-3])(?![0-9])|第\s*(?<num>[1-3])\s*(?:套|个)?方案|(?<![0-9])(?<num>[1-3])\s*号方案)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex ScenarioCodeRegex = new(
        @"\b(?<code>S0[2-8])\b",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex OuterSectionRegex = new(
        @"(?<w>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})(?:\s*[xX×*]\s*(?<t>\d(?:\.\d+)?))?",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex ThicknessNumberRegex = new(
        @"(?:壁厚|板厚|厚度|改成|改为|调到|调成|减至|减薄至|减到|加厚至|加厚到|升至|改为|变成|设为|取)\s*(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly string[] CadApplyVerbs =
    [
        "应用", "写入", "同步", "修改", "改成", "改为", "改模", "执行", "落地", "采用", "更新模型", "改一下", "调成", "调到", "减薄", "加厚",
        "按照", "照着", "来做", "来改", "就按", "就用", "按", "实施", "推进"
    ];

    /// <summary>
    /// Parses either a full 5-domain scheme apply request OR a direct new Tier-1 domain command
    /// (G4 end tower / G3 webs / G2C end columns / G6 walkway plates / G5 portal guardrail).
    /// Leaves existing single-chord (upper_chord / lower_chord / lower_truss) commands untouched!
    /// </summary>
    public static bool TryBuildPlan(
        string? userInput,
        DesignProjectRecord? activeProject,
        FiveDomainDesignOption? lastRecommendedOption,
        FiveDomainVerificationReport? lastVerifiedReport,
        out FiveDomainCadPlan? plan,
        IReadOnlyList<FiveDomainDesignOption>? lastPresentedOptions = null)
    {
        plan = null;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (NegativePhrases.Any(p => text.Contains(p, StringComparison.OrdinalIgnoreCase)) ||
            PureQuestionSuffixes.Any(q => text.Contains(q, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        // Do not hijack APDL verification commands
        if (text.Contains("ansys", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("apdl", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("实算", StringComparison.Ordinal) ||
            text.Contains("仿真复核", StringComparison.Ordinal) ||
            text.Contains("四工况", StringComparison.Ordinal))
        {
            return false;
        }

        var hasApplyVerb = CadApplyVerbs.Any(v => text.Contains(v, StringComparison.OrdinalIgnoreCase));
        if (!hasApplyVerb)
        {
            return false;
        }

        var current = BuildCurrentState(activeProject);
        var whitelist = FiveDomainCadWhitelistLoader.Load();

        // 1. Fixed Portal H150 (G5) — Tier 2 Advisory Only (HARD BLOCK from auto-CAD mutation!)
        if ((text.Contains("门架", StringComparison.Ordinal) || text.Contains("H150", StringComparison.OrdinalIgnoreCase) || text.Contains("HW175", StringComparison.OrdinalIgnoreCase)) &&
            !SchemeLetterRegex.IsMatch(text) && !SchemeIndexRegex.IsMatch(text))
        {
            plan = CreateBlockedPlan(
                "固定门架 H150（G5）列为 Tier 2 工艺变更提示域，系统禁止自动修改三维模型。\n" +
                "- **总装实测依据**：原厂门架 H150 腹板内焊有固定尺寸加劲肋（且草图腹板 10 mm / 翼缘 7 mm 与国标 HW150 互换），向内加厚或缩外廓会引发 **+58~+96 处边缘干涉**，升级 HW175 仍有 **+2 处轻微干涉**。\n" +
                "- **工程建议**：如需调整固定门架型钢，请单独出加劲肋同步修切工艺变更单；本软件自动改模严格限定在 100% 零干涉的 Tier 1 五大主承力域（覆盖 65.49% 钢材）。");
            return true;
        }

        // 2. Full 5-domain scheme apply (方案1~3 / 方案A~F / S02~S08 / 刚复核方案 / 刚推荐方案)
        if (TryBuildFullSchemePlan(text, current, activeProject, lastRecommendedOption, lastVerifiedReport, lastPresentedOptions, whitelist, out plan))
        {
            return true;
        }

        // 3. Direct single-domain Tier-1 commands (G4 end tower / G3 webs / G2C end columns / G6 plates)
        if (TryBuildSingleDomainPlan(text, current, whitelist, out plan))
        {
            return true;
        }

        return false;
    }

    private static bool TryBuildFullSchemePlan(
        string text,
        FiveDomainStateRecord current,
        DesignProjectRecord? activeProject,
        FiveDomainDesignOption? lastRecommendedOption,
        FiveDomainVerificationReport? lastVerifiedReport,
        IReadOnlyList<FiveDomainDesignOption>? lastPresentedOptions,
        FiveDomainCadWhitelistDocument whitelist,
        out FiveDomainCadPlan? plan)
    {
        plan = null;
        var hasExplicitSchemeRef = SchemeLetterRegex.IsMatch(text) || SchemeIndexRegex.IsMatch(text) || ScenarioCodeRegex.IsMatch(text) ||
                                   text.Contains("保守方案", StringComparison.Ordinal) || text.Contains("均衡方案", StringComparison.Ordinal) || text.Contains("铝板方案", StringComparison.Ordinal);
        var hasCadTargetCue = text.Contains("模型", StringComparison.Ordinal) ||
                              text.Contains("solidworks", StringComparison.OrdinalIgnoreCase) ||
                              text.Contains("改模", StringComparison.Ordinal) ||
                              text.Contains("同步", StringComparison.Ordinal) ||
                              text.Contains("应用", StringComparison.Ordinal) ||
                              text.Contains("写入", StringComparison.Ordinal) ||
                              text.Contains("执行", StringComparison.Ordinal) ||
                              text.Contains("落地", StringComparison.Ordinal) ||
                              text.Contains("来做", StringComparison.Ordinal) ||
                              text.Contains("来改", StringComparison.Ordinal) ||
                              text.Contains("实施", StringComparison.Ordinal) ||
                              text.Contains("推进", StringComparison.Ordinal) ||
                              text.Contains("就按", StringComparison.Ordinal) ||
                              text.Contains("就用", StringComparison.Ordinal) ||
                              (hasExplicitSchemeRef && (text.Contains("按照", StringComparison.Ordinal) || text.Contains("照着", StringComparison.Ordinal) || text.Contains("采用", StringComparison.Ordinal) || text.Contains("做吧", StringComparison.Ordinal) || text.Contains("改吧", StringComparison.Ordinal)));
        if (!hasCadTargetCue)
        {
            return false;
        }

        string scenarioTag = string.Empty;
        string schemeLabel = string.Empty;
        FiveDomainParameterTarget? target = null;

        var indexMatch = SchemeIndexRegex.Match(text);
        if (indexMatch.Success && int.TryParse(indexMatch.Groups["num"].Value, out var optNum) && optNum is >= 1 and <= 3)
        {
            if (lastPresentedOptions is not null && optNum <= lastPresentedOptions.Count)
            {
                var chosen = lastPresentedOptions[optNum - 1];
                if (!chosen.IsFullyAutoCadExecutable)
                {
                    plan = CreateBlockedPlan($"方案{optNum}（{chosen.Title}）属于基准对照项，不涉及自动改模；请改选其他可执行方案。");
                    return true;
                }
                scenarioTag = chosen.ScenarioTag;
                schemeLabel = $"方案{optNum}（{chosen.Title}）";
                target = chosen.TargetParameters;
            }
            else
            {
                var fallbackLetter = optNum switch { 1 => "B", 2 => "A", _ => "C" };
                if (FiveDomainApdlVerificationService.TryResolvePresetByLetter(fallbackLetter, out var fbTag, out var fbLabel, out var fbTarget, out _))
                {
                    scenarioTag = fbTag;
                    schemeLabel = $"方案{optNum}（{fbLabel}）";
                    target = fbTarget;
                }
            }
        }
        else if (text.Contains("保守方案", StringComparison.Ordinal) &&
                 FiveDomainApdlVerificationService.TryResolvePresetByLetter("A", out var tagCons, out var labelCons, out var targetCons, out _))
        {
            scenarioTag = tagCons; schemeLabel = labelCons; target = targetCons;
        }
        else if (text.Contains("均衡方案", StringComparison.Ordinal) &&
                 FiveDomainApdlVerificationService.TryResolvePresetByLetter("B", out var tagBal, out var labelBal, out var targetBal, out _))
        {
            scenarioTag = tagBal; schemeLabel = labelBal; target = targetBal;
        }
        else if (text.Contains("铝板方案", StringComparison.Ordinal) &&
                 FiveDomainApdlVerificationService.TryResolvePresetByLetter("C", out var tagAl, out var labelAl, out var targetAl, out _))
        {
            scenarioTag = tagAl; schemeLabel = labelAl; target = targetAl;
        }
        else
        {
            var letterMatch = SchemeLetterRegex.Match(text);
            if (letterMatch.Success &&
                FiveDomainApdlVerificationService.TryResolvePresetByLetter(letterMatch.Groups["letter"].Value, out var tagL, out var labelL, out var targetL, out _))
            {
                scenarioTag = tagL;
                schemeLabel = labelL;
                target = targetL;
            }
        }

        if (target is null)
        {
            var codeMatch = ScenarioCodeRegex.Match(text);
            if (codeMatch.Success)
            {
                var fullTag = codeMatch.Groups["code"].Value.ToUpperInvariant() switch
                {
                    "S02" => "S02_OURS_TIP_G4T4_P35",
                    "S03" => "S03_OURS_MOD_LW_T4_P35",
                    "S04" => "S04_OURS_MOD_LW_AL5MM",
                    "S05" => "S05_OURS_STIFF_LIGHT",
                    "S07" => "S07_OURS_LOAD_2400KG_OPT",
                    "S08" => "S08_OURS_SEVERE_CORR_T6",
                    _ => string.Empty
                };
                if (!string.IsNullOrEmpty(fullTag) &&
                    FiveDomainApdlVerificationService.TryResolvePresetByTag(fullTag, out var labelC, out var targetC, out _))
                {
                    scenarioTag = fullTag;
                    schemeLabel = labelC;
                    target = targetC;
                }
            }
            else if ((text.Contains("复核", StringComparison.Ordinal) || text.Contains("验证通过", StringComparison.Ordinal) || text.Contains("刚才算", StringComparison.Ordinal)) &&
                     lastVerifiedReport is { Succeeded: true })
            {
                if (!lastVerifiedReport.CompliancePassed)
                {
                    plan = CreateBlockedPlan(
                        $"刚才复核的方案（{lastVerifiedReport.SchemeLabel}）未通过全部工程合规红线，已禁止自动写入三维模型：\n" +
                        string.Join("\n", lastVerifiedReport.ComplianceNotes.Where(n => n.Contains("[不通过]", StringComparison.Ordinal)).Select(n => $"- {n}")));
                    return true;
                }

                scenarioTag = lastVerifiedReport.ScenarioTag;
                schemeLabel = lastVerifiedReport.SchemeLabel;
                target = lastVerifiedReport.TargetParameters;
            }
            else if (text.Contains("推荐", StringComparison.Ordinal) || text.Contains("刚才的方案", StringComparison.Ordinal) || text.Contains("该方案", StringComparison.Ordinal) || text.Contains("这个方案", StringComparison.Ordinal))
            {
                if (lastVerifiedReport is { Succeeded: true, CompliancePassed: true })
                {
                    scenarioTag = lastVerifiedReport.ScenarioTag;
                    schemeLabel = lastVerifiedReport.SchemeLabel;
                    target = lastVerifiedReport.TargetParameters;
                }
                else if (lastRecommendedOption is not null)
                {
                    scenarioTag = lastRecommendedOption.ScenarioTag;
                    schemeLabel = lastRecommendedOption.Title;
                    target = lastRecommendedOption.TargetParameters;
                }
                else if (!string.IsNullOrWhiteSpace(activeProject?.LastRecommendedScenarioTag) &&
                         FiveDomainApdlVerificationService.TryResolvePresetByTag(activeProject.LastRecommendedScenarioTag, out var labelR, out var targetR, out _))
                {
                    scenarioTag = activeProject.LastRecommendedScenarioTag;
                    schemeLabel = labelR;
                    target = targetR;
                }
            }
        }

        if (target is null)
        {
            return false;
        }

        // Guardrail check on target
        if (!TryValidateTargetGuardrails(target, out var blockReason))
        {
            plan = CreateBlockedPlan(blockReason);
            return true;
        }

        plan = BuildPlanFromTarget(schemeLabel, scenarioTag, current, target, whitelist, forceIncludeChangedOnly: false);
        return true;
    }

    private static bool TryBuildSingleDomainPlan(
        string text,
        FiveDomainStateRecord current,
        FiveDomainCadWhitelistDocument whitelist,
        out FiveDomainCadPlan? plan)
    {
        plan = null;
        var mentionsTower = text.Contains("端塔", StringComparison.Ordinal) ||
                            text.Contains("端部塔架", StringComparison.Ordinal) ||
                            text.Contains("塔架", StringComparison.Ordinal) ||
                            text.Contains("桁架3", StringComparison.Ordinal);
        var mentionsWeb = text.Contains("腹杆", StringComparison.Ordinal) ||
                          text.Contains("斜撑", StringComparison.Ordinal) ||
                          text.Contains("50腹杆", StringComparison.Ordinal);
        var mentionsCol70 = text.Contains("端柱", StringComparison.Ordinal) ||
                            text.Contains("过渡柱", StringComparison.Ordinal) ||
                            text.Contains("端框", StringComparison.Ordinal);
        var mentionsPlate = text.Contains("走道板", StringComparison.Ordinal) ||
                            text.Contains("走道花纹板", StringComparison.Ordinal) ||
                            text.Contains("花纹板", StringComparison.Ordinal) ||
                            text.Contains("踏板", StringComparison.Ordinal) ||
                            text.Contains("铺板", StringComparison.Ordinal);

        if (!mentionsTower && !mentionsWeb && !mentionsCol70 && !mentionsPlate)
        {
            return false;
        }

        // Outer-section change check on outer-locked domains (G3 / G4 / G2C)
        var outerMatch = OuterSectionRegex.Match(text);
        if (outerMatch.Success && (mentionsWeb || mentionsTower || mentionsCol70))
        {
            if (decimal.TryParse(outerMatch.Groups["w"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var ow) &&
                decimal.TryParse(outerMatch.Groups["h"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var oh))
            {
                if ((mentionsWeb || mentionsTower) && (ow != 50m || oh != 50m))
                {
                    plan = CreateBlockedPlan(
                        $"已触发 **Tier 1 零干涉硬拦截**：主桁架 50 腹杆（G3）与端部塔架（G4）禁止修改 50×50 外廓尺寸（当前请求 `{ow:0.#}×{oh:0.#}`）。\n" +
                        "- **SolidWorks 总装 714 实例实测证据**：50 腹杆扩至 60×60 新增 **+139 处穿模干涉（+3,605.5 cm³）及 +2 处配合警告**；端塔缩至 45×45 新增 **+2 处干涉**。\n" +
                        "- **安全替代指令**：仅调整壁厚（例如 `把主桁架腹杆壁厚改成 4 mm` 或 `把端部塔架壁厚改成 4 mm`），实测 0 错误、0 警告、0 新增干涉。");
                    return true;
                }

                if (mentionsCol70 && (ow != 70m || oh != 70m))
                {
                    plan = CreateBlockedPlan(
                        $"已触发 **Tier 1 零干涉硬拦截**：70 系端框过渡柱（G2C）禁止修改外廓尺寸（当前请求 `{ow:0.#}×{oh:0.#}`，实测改外廓至 60×60 新增 **+8 处装配干涉**）。请改为仅调整壁厚（例如 `把端框过渡柱壁厚改成 4 mm`）。");
                    return true;
                }
            }
        }

        // Parse requested thickness value
        decimal? requestedT = null;
        if (outerMatch.Success && outerMatch.Groups["t"].Success &&
            decimal.TryParse(outerMatch.Groups["t"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var ot))
        {
            requestedT = ot;
        }
        else
        {
            var tm = ThicknessNumberRegex.Match(text);
            if (tm.Success && decimal.TryParse(tm.Groups["t"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var tv))
            {
                requestedT = tv;
            }
        }

        if (!requestedT.HasValue)
        {
            return false;
        }

        var tVal = requestedT.Value;
        var next = current.ToParameterTarget();

        if (mentionsPlate)
        {
            var isAl = text.Contains("铝", StringComparison.Ordinal);
            if (!isAl && tVal < 3.5m)
            {
                plan = CreateBlockedPlan(
                    $"已触发 **JT/T 1430 局部踩踏硬拦截**：禁止将中跨 Q355B 钢走道花纹板减薄至 **{tVal:0.#} mm**。\n" +
                    "- **实测校核证据**：中跨横肋间距 `358~558 mm`，在 JT/T 1430 `3.5 kN` 局部集中荷载下，`3.0 mm` 钢板弯曲应力达 **214~311 MPa**（超 Q355B 许用 `239.9 MPa`）、局部挠度 **5.5~11.3 mm**。\n" +
                    "- **安全替代指令**：纯钢方案请发送 `把走道花纹板厚度改成 3.5 mm`（局部应力 ≤ 229 MPa），或跨材方案发送 `把走道花纹板换成 5 mm 铝花纹板`（局部应力 77~112 MPa，减重 620 kg）。");
                return true;
            }

            if (isAl && tVal < 5.0m)
            {
                plan = CreateBlockedPlan(
                    $"5052 铝花纹走道板厚度 **{tVal:0.#} mm** 低于安全下限 `5.0 mm`，请发送 `把走道花纹板换成 5 mm 铝花纹板`。");
                return true;
            }

            if (tVal > 8.0m)
            {
                plan = CreateBlockedPlan($"走道花纹板目标厚度 `{tVal:0.#} mm` 超出安全上限 `8.0 mm`，已拦截。");
                return true;
            }

            var plateTarget = next with
            {
                PlateMidT = tVal,
                PlateIncT = tVal,
                PlateMatRatio = isAl ? 0.34395 : 1.0
            };
            var label = isAl ? $"走道花纹板跨材 5052 铝板 {tVal:0.#} mm" : $"走道花纹板纯钢厚度 {tVal:0.#} mm";
            plan = BuildSingleDomainPlanCore(label, "SINGLE_G6_PLATE", plateTarget, modG2C: false, modG3: false, modG4: false, modG6: true, whitelist);
            return true;
        }

        // Closed tube wall bounds check (G2C / G3 / G4)
        var minTubeWall = text.Contains("轻腐蚀", StringComparison.Ordinal) ? 3.5m : 4.0m;
        if (tVal < minTubeWall)
        {
            plan = CreateBlockedPlan(
                $"已触发 **GB/T 3811 表 34 腐蚀壁厚硬拦截**：室外桥梁常态（中腐蚀）闭口方管最小壁厚须 **≥ 4.0 mm**，禁止将壁厚减至 `{tVal:0.#} mm`。请改为 `4 mm` 或以上壁厚。");
            return true;
        }

        if (tVal > 8.0m)
        {
            plan = CreateBlockedPlan($"闭口管目标壁厚 `{tVal:0.#} mm` 超出 Tier 1 白名单安全上限 `8.0 mm`，已拦截。");
            return true;
        }

        var targetUpdated = next with
        {
            Col70T = mentionsCol70 ? tVal : next.Col70T,
            WebT = mentionsWeb ? tVal : next.WebT,
            TowerT = mentionsTower ? tVal : next.TowerT
        };

        var labelParts = new List<string>();
        if (mentionsTower) labelParts.Add($"端部塔架 G4 壁厚 {tVal:0.#} mm");
        if (mentionsWeb) labelParts.Add($"主桁架腹杆 G3 壁厚 {tVal:0.#} mm");
        if (mentionsCol70) labelParts.Add($"70系端框过渡柱 G2C 壁厚 {tVal:0.#} mm");

        plan = BuildSingleDomainPlanCore(
            string.Join(" + ", labelParts),
            "SINGLE_TIER1_TUBE",
            targetUpdated,
            modG2C: mentionsCol70,
            modG3: mentionsWeb,
            modG4: mentionsTower,
            modG6: false,
            whitelist);
        return true;
    }

    private static FiveDomainCadPlan BuildPlanFromTarget(
        string schemeLabel,
        string scenarioTag,
        FiveDomainStateRecord current,
        FiveDomainParameterTarget target,
        FiveDomainCadWhitelistDocument whitelist,
        bool forceIncludeChangedOnly)
    {
        var modG1 = !forceIncludeChangedOnly || target.UpperB != current.UpperB || target.UpperH != current.UpperH || target.UpperT != current.UpperT;
        var modG2 = !forceIncludeChangedOnly || target.LowerB != current.LowerB || target.LowerH != current.LowerH || target.LowerT != current.LowerT;
        var modG2C = target.Col70T != current.Col70T || !forceIncludeChangedOnly && target.Col70T != 5m;
        var modG3 = target.WebT != current.WebT || !forceIncludeChangedOnly && target.WebT != 5m;
        var modG4 = target.TowerT != current.TowerT || !forceIncludeChangedOnly && target.TowerT != 5m;
        var modG6 = target.PlateMidT != current.PlateMidT || target.PlateIncT != current.PlateIncT || Math.Abs(target.PlateMatRatio - current.PlateMatRatio) > 0.05 ||
                    !forceIncludeChangedOnly && (target.PlateMidT != 4.0m || target.PlateIncT != 4.0m || target.PlateMatRatio < 0.6);

        // If scheme leaves G1/G2 unchanged vs baseline & current (e.g. Scheme A S02 only touches G4 + G6), avoid unnecessary writes!
        if (target.UpperB == current.UpperB && target.UpperH == current.UpperH && target.UpperT == current.UpperT) modG1 = false;
        if (target.LowerB == current.LowerB && target.LowerH == current.LowerH && target.LowerT == current.LowerT) modG2 = false;

        // If everything already matches current state, include all non-baseline domains of the scheme so user can re-apply idempotently
        if (!modG1 && !modG2 && !modG2C && !modG3 && !modG4 && !modG6)
        {
            modG1 = target.UpperB != 70m || target.UpperT != 5m;
            modG2 = target.LowerB != 70m || target.LowerT != 5m;
            modG2C = target.Col70T != 5m;
            modG3 = target.WebT != 5m;
            modG4 = target.TowerT != 5m;
            modG6 = target.PlateMidT != 4.0m || target.PlateIncT != 4.0m || target.PlateMatRatio < 0.6;
        }

        // Still nothing different from baseline -> apply G4+G6 baseline restore
        if (!modG1 && !modG2 && !modG2C && !modG3 && !modG4 && !modG6)
        {
            modG1 = modG2 = modG2C = modG3 = modG4 = modG6 = true;
        }

        var changes = new List<FiveDomainCadDomainChangeSummary>();
        if (modG1)
        {
            changes.Add(new("G1", "主桁架上弦杆", $"{target.UpperB:0.#}×{target.UpperH:0.#}×{target.UpperT:0.#} mm", 4, 8,
                target.UpperB != 70m ? "扩外廓 + 自动红管联动" : "纯改壁厚，零干涉"));
        }

        if (modG2)
        {
            changes.Add(new("G2", "主桁架下弦杆（含下桁架联动）", $"{target.LowerB:0.#}×{target.LowerH:0.#}×{target.LowerT:0.#} mm", 4, 8,
                target.LowerB != 70m ? "扩外廓 + 联动补偿" : "纯改壁厚，零干涉"));
        }

        if (modG2C)
        {
            var d = FindDomain(whitelist, "G1G2_END_COLUMNS");
            changes.Add(new("G2C", "70系端框过渡柱", $"外廓锁定，壁厚 → {target.Col70T:0.#} mm", d?.PartCount ?? 2, d?.InstanceCount ?? 12, "Tier 1 零干涉"));
        }

        if (modG3)
        {
            var d = FindDomain(whitelist, "G3_MAIN_TRUSS_WEBS");
            changes.Add(new("G3", "主桁架 50 系腹杆/斜撑", $"外廓 50×50 锁定，壁厚 → {target.WebT:0.#} mm", d?.PartCount ?? 11, d?.InstanceCount ?? 98, "Tier 1 零干涉"));
        }

        if (modG4)
        {
            var d = FindDomain(whitelist, "G4_END_TOWER");
            changes.Add(new("G4", "悬臂端部塔架骨架（桁架3）", $"外廓 50×50 锁定，壁厚 → {target.TowerT:0.#} mm", d?.PartCount ?? 4, d?.InstanceCount ?? 84, "Tier 1 零干涉"));
        }

        if (modG6)
        {
            var d = FindDomain(whitelist, "G6_WALKWAY_PLATES");
            var plateText = target.PlateMatRatio < 0.6
                ? $"5052 铝花纹板 {target.PlateMidT:0.#} mm（含17号折弯板双壁厚联动）"
                : target.PlateMidT == target.PlateIncT
                    ? $"Q355B 钢花纹板 {target.PlateMidT:0.#} mm（含17号折弯板双壁厚联动）"
                    : $"中跨钢 {target.PlateMidT:0.#} mm / 斜段钢 {target.PlateIncT:0.#} mm";
            changes.Add(new("G6", "走道花纹板", plateText, d?.PartCount ?? 5, d?.InstanceCount ?? 33, "Tier 1 零干涉 + 3.5kN局部校核通过"));
        }

        var includeRedTube = modG1 && target.UpperB != 70m;
        decimal? redTubeLen = includeRedTube ? 1280m + (70m - target.UpperB) : null;
        var advisories = new List<string>();
        if (target.RatedLiveLoadKg > 1650.0)
        {
            advisories.Add($"本方案按额定载重 {target.RatedLiveLoadKg:0} kg（+50%）协同强化，同步改模后建议核对螺栓拼接法兰与主支管连接焊脚尺寸。");
        }

        return new FiveDomainCadPlan(
            IsBlockedByGuardrail: false,
            GuardrailBlockMessage: string.Empty,
            SchemeLabel: schemeLabel,
            ScenarioTag: scenarioTag,
            TargetParameters: target,
            ModifyG1Upper: modG1,
            ModifyG2Lower: modG2,
            ModifyG2CEndColumns: modG2C,
            ModifyG3Webs: modG3,
            ModifyG4EndTower: modG4,
            ModifyG6Plates: modG6,
            IncludeRedTubeLinkage: includeRedTube,
            RedTubeTargetLengthMm: redTubeLen,
            RequiresAluminumMaterialChangeNote: target.PlateMatRatio < 0.6,
            DomainChanges: changes,
            Advisories: advisories);
    }

    private static FiveDomainCadPlan BuildSingleDomainPlanCore(
        string schemeLabel,
        string scenarioTag,
        FiveDomainParameterTarget target,
        bool modG2C,
        bool modG3,
        bool modG4,
        bool modG6,
        FiveDomainCadWhitelistDocument whitelist)
    {
        var changes = new List<FiveDomainCadDomainChangeSummary>();
        if (modG2C)
        {
            var d = FindDomain(whitelist, "G1G2_END_COLUMNS");
            changes.Add(new("G2C", "70系端框过渡柱", $"外廓锁定，壁厚 → {target.Col70T:0.#} mm", d?.PartCount ?? 2, d?.InstanceCount ?? 12, "Tier 1 零干涉"));
        }

        if (modG3)
        {
            var d = FindDomain(whitelist, "G3_MAIN_TRUSS_WEBS");
            changes.Add(new("G3", "主桁架 50 系腹杆/斜撑", $"外廓 50×50 锁定，壁厚 → {target.WebT:0.#} mm", d?.PartCount ?? 11, d?.InstanceCount ?? 98, "Tier 1 零干涉"));
        }

        if (modG4)
        {
            var d = FindDomain(whitelist, "G4_END_TOWER");
            changes.Add(new("G4", "悬臂端部塔架骨架（桁架3）", $"外廓 50×50 锁定，壁厚 → {target.TowerT:0.#} mm", d?.PartCount ?? 4, d?.InstanceCount ?? 84, "Tier 1 零干涉"));
        }

        if (modG6)
        {
            var d = FindDomain(whitelist, "G6_WALKWAY_PLATES");
            var desc = target.PlateMatRatio < 0.6
                ? $"5052 铝花纹板 {target.PlateMidT:0.#} mm（含17号折弯板双壁厚联动）"
                : $"Q355B 钢花纹板 {target.PlateMidT:0.#} mm（含17号折弯板双壁厚联动）";
            changes.Add(new("G6", "走道花纹板", desc, d?.PartCount ?? 5, d?.InstanceCount ?? 33, "Tier 1 零干涉 + 3.5kN局部校核通过"));
        }

        return new FiveDomainCadPlan(
            IsBlockedByGuardrail: false,
            GuardrailBlockMessage: string.Empty,
            SchemeLabel: schemeLabel,
            ScenarioTag: scenarioTag,
            TargetParameters: target,
            ModifyG1Upper: false,
            ModifyG2Lower: false,
            ModifyG2CEndColumns: modG2C,
            ModifyG3Webs: modG3,
            ModifyG4EndTower: modG4,
            ModifyG6Plates: modG6,
            IncludeRedTubeLinkage: false,
            RedTubeTargetLengthMm: null,
            RequiresAluminumMaterialChangeNote: modG6 && target.PlateMatRatio < 0.6,
            DomainChanges: changes,
            Advisories: []);
    }

    /// <summary>
    /// Materializes a complete, deduplicated, working-folder-isolated list of SolidWorksDimensionUpdateRequest
    /// spanning all selected Tier-1 domains + upper red-tube / lower-chord linkages.
    /// </summary>
    public static async Task<List<SolidWorksDimensionUpdateRequest>> BuildDimensionUpdateRequestsAsync(
        FiveDomainCadPlan plan,
        string workingModelFolder,
        ISolidWorksService solidWorksService,
        Action<string> logWriter,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(plan);
        if (plan.IsBlockedByGuardrail)
        {
            throw new InvalidOperationException(plan.GuardrailBlockMessage);
        }

        var rootFull = Path.TrimEndingDirectorySeparator(Path.GetFullPath(workingModelFolder));
        var whitelist = FiveDomainCadWhitelistLoader.Load();
        var requests = new List<SolidWorksDimensionUpdateRequest>();
        var dedup = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var t = plan.TargetParameters;

        void AddReq(string paramName, string displayName, string relPartPath, string dimName, decimal valueMm)
        {
            var fullPath = ResolveSafeWorkingPartPath(rootFull, relPartPath);
            if (!File.Exists(fullPath))
            {
                throw new FileNotFoundException($"在当前工作副本目录中未找到目标零件：{relPartPath}", fullPath);
            }

            var partTitle = Path.GetFileNameWithoutExtension(fullPath);
            var fullDim = dimName.Contains('@') && dimName.EndsWith(".Part", StringComparison.OrdinalIgnoreCase)
                ? dimName
                : $"{dimName}@{partTitle}.Part";

            var key = $"{fullPath}|{fullDim}";
            if (!dedup.Add(key))
            {
                return;
            }

            requests.Add(new SolidWorksDimensionUpdateRequest
            {
                ParameterName = paramName,
                DisplayName = displayName,
                PartFilePath = fullPath,
                Configuration = string.Empty,
                DimensionName = fullDim,
                Value = valueMm.ToString("0.###", CultureInfo.InvariantCulture),
                Unit = "mm"
            });
        }

        // --- G1: Upper Chord (4 parts + 2 red tubes if outer changed) ---
        if (plan.ModifyG1Upper)
        {
            AddReq("g1.upper.4.width", "上弦杆4 外宽", @"桁架1\4-方管70×70×5-1603.SLDPRT", "D1@草图2", t.UpperB);
            AddReq("g1.upper.4.height", "上弦杆4 外高", @"桁架1\4-方管70×70×5-1603.SLDPRT", "D2@草图2", t.UpperH);
            AddReq("g1.upper.4.wall", "上弦杆4 壁厚", @"桁架1\4-方管70×70×5-1603.SLDPRT", "D5@拉伸-薄壁1", t.UpperT);

            AddReq("g1.upper.5.width", "上弦杆5 外宽", @"桁架2\5-方管70×70×5-6000.SLDPRT", "D1@草图1", t.UpperB);
            AddReq("g1.upper.5.height", "上弦杆5 外高", @"桁架2\5-方管70×70×5-6000.SLDPRT", "D2@草图1", t.UpperH);
            AddReq("g1.upper.5.wall", "上弦杆5 壁厚", @"桁架2\5-方管70×70×5-6000.SLDPRT", "D5@拉伸-薄壁1", t.UpperT);

            var innerW = t.UpperB - 2m * t.UpperT;
            var innerH = t.UpperH - 2m * t.UpperT;
            if (innerW <= 0 || innerH <= 0) throw new InvalidOperationException("上弦杆内腔尺寸无效。");
            AddReq("g1.upper.2_379.width", "上弦杆2-379 外宽", @"桁架1\2-方管70×70×5-379.SLDPRT", "D3@草图1", t.UpperB);
            AddReq("g1.upper.2_379.height", "上弦杆2-379 外高", @"桁架1\2-方管70×70×5-379.SLDPRT", "D1@凸台-拉伸1", t.UpperH);
            AddReq("g1.upper.2_379.inner_w", "上弦杆2-379 内宽", @"桁架1\2-方管70×70×5-379.SLDPRT", "D1@草图2", innerW);
            AddReq("g1.upper.2_379.inner_h", "上弦杆2-379 内高", @"桁架1\2-方管70×70×5-379.SLDPRT", "D2@草图2", innerH);

            AddReq("g1.upper.2_1202.width", "上弦杆2-1202 外宽", @"桁架2\2-方管70×70×5-1202.SLDPRT", "D1@草图1", t.UpperB);
            AddReq("g1.upper.2_1202.height", "上弦杆2-1202 外高", @"桁架2\2-方管70×70×5-1202.SLDPRT", "D2@草图1", t.UpperH);
            AddReq("g1.upper.2_1202.wall", "上弦杆2-1202 壁厚", @"桁架2\2-方管70×70×5-1202.SLDPRT", "D5@拉伸-薄壁1", t.UpperT);

            if (plan.IncludeRedTubeLinkage && plan.RedTubeTargetLengthMm.HasValue)
            {
                var redLen = plan.RedTubeTargetLengthMm.Value;
                foreach (var relRed in TrussLinkedParameterRules.UpperChordRedTubeLengthCompensation.TargetPartFileNames)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    var fullRed = ResolveSafeWorkingPartPath(rootFull, relRed);
                    if (!File.Exists(fullRed))
                    {
                        throw new FileNotFoundException($"缺少联动红管零件：{relRed}", fullRed);
                    }

                    string resolvedDim = "D1@拉伸-薄壁1";
                    foreach (var cand in TrussLinkedParameterRules.UpperChordRedTubeLengthCompensation.DimensionNameCandidates)
                    {
                        var fullCand = $"{cand}@{Path.GetFileNameWithoutExtension(fullRed)}.Part";
                        var probe = await solidWorksService.ReadOpenDimensionAsync(fullRed, fullCand, logWriter, cancellationToken);
                        if (probe.Found)
                        {
                            resolvedDim = cand;
                            break;
                        }
                    }

                    AddReq(TrussLinkedParameterRules.LinkedRedTubeLengthParameterName, "联动红管补偿长度", relRed, resolvedDim, redLen);
                }
            }
        }

        // --- G2: Lower Chord (3 parts + linked 1-方管70×70×5-1159) ---
        if (plan.ModifyG2Lower)
        {
            foreach (var (code, rel) in new[]
                     {
                         ("34", @"桁架1\34-方管70×70×5×6575.SLDPRT"),
                         ("33", @"桁架1\33-方管70×70×5×838.SLDPRT"),
                         ("10", @"桁架2\10-方管70×70×5-6375.SLDPRT")
                     })
            {
                AddReq($"g2.lower.{code}.width", $"下弦杆{code} 外宽", rel, "D1@草图1", t.LowerB);
                AddReq($"g2.lower.{code}.height", $"下弦杆{code} 外高", rel, "D2@草图1", t.LowerH);
                AddReq($"g2.lower.{code}.wall", $"下弦杆{code} 壁厚", rel, "D5@拉伸-薄壁1", t.LowerT);
            }

            var linked1159 = @"桁架2\1-方管70×70×5-1159.SLDPRT";
            if (File.Exists(ResolveSafeWorkingPartPath(rootFull, linked1159)))
            {
                var liW = t.LowerB - 2m * t.LowerT;
                var liH = t.LowerH - 2m * t.LowerT;
                if (liW <= 0 || liH <= 0) throw new InvalidOperationException("下弦联动方管内腔尺寸无效。");
                AddReq("g2.lower.1159.width", "下桁架联动1159 外宽", linked1159, "D3@草图2", t.LowerB);
                AddReq("g2.lower.1159.height", "下桁架联动1159 外高", linked1159, "D1@草图2", t.LowerH);
                AddReq("g2.lower.1159.inner_w", "下桁架联动1159 内宽", linked1159, "D4@草图2", liW);
                AddReq("g2.lower.1159.inner_h", "下桁架联动1159 内高", linked1159, "D2@草图2", liH);
            }
        }

        // --- G2C: 70-series End Frame Columns (wall thickness only, outer locked) ---
        if (plan.ModifyG2CEndColumns)
        {
            AppendWallOnlyWhitelistDomain(whitelist, "G1G2_END_COLUMNS", "g2c.col70", "70系端框过渡柱", t.Col70T, AddReq);
        }

        // --- G3: Main Truss Controllable 50 Webs (wall thickness only, outer 50x50 locked) ---
        if (plan.ModifyG3Webs)
        {
            AppendWallOnlyWhitelistDomain(whitelist, "G3_MAIN_TRUSS_WEBS", "g3.web50", "主桁架50腹杆", t.WebT, AddReq);
        }

        // --- G4: End Tower 50 Skeleton (wall thickness only, outer 50x50 locked) ---
        if (plan.ModifyG4EndTower)
        {
            AppendWallOnlyWhitelistDomain(whitelist, "G4_END_TOWER", "g4.tower50", "悬臂端部塔架", t.TowerT, AddReq);
        }

        // --- G6: Walkway Checker Plates (5 parts / 33 instances incl. 17-花纹板 dual thickness) ---
        if (plan.ModifyG6Plates)
        {
            var plateDomain = FindDomain(whitelist, "G6_WALKWAY_PLATES");
            if (plateDomain is not null)
            {
                var idx = 0;
                foreach (var part in plateDomain.Parts)
                {
                    idx++;
                    var isMid = part.RelPath.Contains("35-花纹板", StringComparison.Ordinal);
                    var isEndAl = part.RelPath.Contains("2-花纹铝板", StringComparison.Ordinal);
                    var targetThickness = isEndAl
                        ? (t.PlateMatRatio < 0.6 ? t.PlateMidT : 4.0m)
                        : (isMid ? t.PlateMidT : t.PlateIncT);

                    var dimIdx = 0;
                    foreach (var dimName in part.Dims.ThicknessDims)
                    {
                        dimIdx++;
                        AddReq($"g6.plate.{idx}.{dimIdx}", $"走道花纹板厚度({Path.GetFileNameWithoutExtension(part.RelPath)})",
                            part.RelPath, dimName, targetThickness);
                    }
                }
            }
        }

        logWriter($"[FiveDomainCAD] PlannedRequests={requests.Count}; UniqueParts={requests.Select(r => r.PartFilePath).Distinct(StringComparer.OrdinalIgnoreCase).Count()}; Scheme={plan.SchemeLabel}");
        return requests;
    }

    private static void AppendWallOnlyWhitelistDomain(
        FiveDomainCadWhitelistDocument whitelist,
        string domainId,
        string paramPrefix,
        string displayPrefix,
        decimal wallThicknessMm,
        Action<string, string, string, string, decimal> addReq)
    {
        var domain = FindDomain(whitelist, domainId);
        if (domain is null) return;

        var idx = 0;
        foreach (var part in domain.Parts)
        {
            idx++;
            var wallDim = string.IsNullOrWhiteSpace(part.Dims.Thickness) ? "D5@拉伸-薄壁1" : part.Dims.Thickness;
            addReq($"{paramPrefix}.{idx}.wall", $"{displayPrefix}壁厚({Path.GetFileNameWithoutExtension(part.RelPath)})",
                part.RelPath, wallDim, wallThicknessMm);
        }
    }

    private static bool TryValidateTargetGuardrails(FiveDomainParameterTarget t, out string blockMessage)
    {
        blockMessage = string.Empty;
        var isAl = t.PlateMatRatio < 0.6;
        if (!isAl && Math.Min(t.PlateMidT, t.PlateIncT) < 3.5m)
        {
            blockMessage = $"已拦截：中跨/斜段 Q355B 钢走道板厚度 {Math.Min(t.PlateMidT, t.PlateIncT):0.#} mm 低于 JT/T 1430 3.5 kN 局部踩踏下限（3.5 mm）。";
            return false;
        }

        var minTube = new[] { t.UpperT, t.LowerT, t.Col70T, t.WebT, t.TowerT }.Min();
        if (minTube < 3.5m)
        {
            blockMessage = $"已拦截：闭口方管最小壁厚 {minTube:0.#} mm 低于安全下限。";
            return false;
        }

        var redLen = 1280m + (70m - t.UpperB);
        if (redLen - 10m < 800m)
        {
            blockMessage = $"已拦截：上弦杆外宽 {t.UpperB:0.#} mm 将使通道净宽降至 {redLen - 10m:0.#} mm（< JT/T 1430 800 mm 下限）。";
            return false;
        }

        return true;
    }

    private static string ResolveSafeWorkingPartPath(string workingRootFull, string relativePath)
    {
        var normalizedRel = relativePath.Replace('/', Path.DirectorySeparatorChar).TrimStart(Path.DirectorySeparatorChar);
        var fullPath = Path.GetFullPath(Path.Combine(workingRootFull, normalizedRel));
        if (!fullPath.StartsWith(workingRootFull + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("已中止：检测到目标零件路径越出当前工作副本目录，防止误改原厂初始模型。");
        }

        return fullPath;
    }

    private static FiveDomainCadWhitelistDomain? FindDomain(FiveDomainCadWhitelistDocument doc, string domainId) =>
        doc.Domains.FirstOrDefault(d => string.Equals(d.DomainId, domainId, StringComparison.OrdinalIgnoreCase));

    private static FiveDomainStateRecord BuildCurrentState(DesignProjectRecord? project)
    {
        if (project is null) return FiveDomainStateRecord.CreateBaseline();
        var s = project.FiveDomainState?.Clone() ?? FiveDomainStateRecord.CreateBaseline();
        s.UpperB = project.UpperChord.WidthMm;
        s.UpperH = project.UpperChord.HeightMm;
        s.UpperT = project.UpperChord.ThicknessMm;
        s.LowerB = project.LowerChord.WidthMm;
        s.LowerH = project.LowerChord.HeightMm;
        s.LowerT = project.LowerChord.ThicknessMm;
        return s;
    }

    private static FiveDomainCadPlan CreateBlockedPlan(string reason) => new(
        IsBlockedByGuardrail: true,
        GuardrailBlockMessage: reason,
        SchemeLabel: string.Empty,
        ScenarioTag: "BLOCKED",
        TargetParameters: new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m),
        ModifyG1Upper: false, ModifyG2Lower: false, ModifyG2CEndColumns: false,
        ModifyG3Webs: false, ModifyG4EndTower: false, ModifyG6Plates: false,
        IncludeRedTubeLinkage: false, RedTubeTargetLengthMm: null,
        RequiresAluminumMaterialChangeNote: false, DomainChanges: [], Advisories: []);
}
