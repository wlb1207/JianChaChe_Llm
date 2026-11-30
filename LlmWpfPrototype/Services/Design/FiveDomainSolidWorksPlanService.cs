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
    IReadOnlyList<string> Advisories,
    bool ModifyG5Portal = false,
    bool ModifyG7Guardrails = false,
    bool ModifyG8Flanges = false,
    bool IncludePortalStiffenerLinkage = false,
    decimal? PortalStiffenerWidthMm = null,
    decimal? PortalStiffenerHeightMm = null)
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
        sb.AppendLine($"待确认整车多域零干涉 SolidWorks 改模计划：**{SchemeLabel}**");
        sb.AppendLine();
        sb.AppendLine($"- **联动覆盖范围**：共 **{TotalAffectedParts} 个独立零件 / {TotalAffectedInstances} 个总装实例**（全部属于总装实测零干涉白名单，外廓锁定构件仅调壁厚，不触发穿模干涉）。");
        foreach (var ch in DomainChanges)
        {
            sb.AppendLine($"  - **{ch.DomainId} {ch.DomainName}**：{ch.ChangeDescription}（{ch.PartCount} 件 / {ch.InstanceCount} 实例；{ch.CadTierNote}）");
        }

        if (IncludeRedTubeLinkage && RedTubeTargetLengthMm.HasValue)
        {
            var clearWidth = RedTubeTargetLengthMm.Value - 10m;
            sb.AppendLine($"  - **跨零件联动 1（上弦横向红管补偿）**：同步缩/扩至 **{RedTubeTargetLengthMm.Value:0.#} mm**（通道净宽约 **{clearWidth:0.#} mm** ≫ 800 mm，JT/T 1430 表 2）。");
        }

        if (IncludePortalStiffenerLinkage && PortalStiffenerWidthMm.HasValue && PortalStiffenerHeightMm.HasValue)
        {
            var cornerSize = Math.Min(70m, PortalStiffenerWidthMm.Value);
            sb.AppendLine($"  - **跨零件联动 2（上部门架内焊加劲肋修切）**：24 件腹板加劲肋同步修切至 **{PortalStiffenerWidthMm.Value:0.##}×{PortalStiffenerHeightMm.Value:0.##} mm**，8 件角部筋板限幅 **{cornerSize:0.##}×{cornerSize:0.##} mm**（自动避开吊板与型钢内腔，0 新增干涉）。");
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
        @"(?:壁厚|板厚|厚度|改成|改为|调到|调成|减至|减薄至|减到|加厚至|加厚到|升至|变成|设为|取)\s*(?<t>\d{1,2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PortalFlangeRegex = new(
        @"(?:翼缘(?:厚|厚度|壁厚)?|t_?f)\s*(?:改成|改为|调到|调成|减至|减薄至|加厚至|设为|=|:|：)?\s*(?<v>\d{1,2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PortalWebRegex = new(
        @"(?:腹板(?:厚|厚度|壁厚)?|t_?w)\s*(?:改成|改为|调到|调成|减至|减薄至|加厚至|设为|=|:|：)?\s*(?<v>\d{1,2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PortalOuterEnvelopeRegex = new(
        @"(?:HW\s*(?:175|125|200)|H\s*(?:175|125|200)|(?:175|125|200)\s*[xX×*]\s*(?:175|125|200))",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly string[] CadApplyVerbs =
    [
        "应用", "写入", "同步", "修改", "改成", "改为", "改模", "执行", "落地", "采用", "更新模型", "改一下", "调成", "调到", "减薄", "加厚",
        "按照", "照着", "来做", "来改", "就按", "就用", "按", "实施", "推进", "直接改", "改了吧", "改吧", "确认修改"
    ];

    /// <summary>
    /// Bridges GPT-parsed update_solidworks_dimensions parameters covering any non-chord domain
    /// (G2C end columns, G3 webs, G4 end tower, G5 portal H150, G6 walkway plates, G7 guardrails, G8 flanges)
    /// into a real transactional 8-domain SolidWorks confirmation plan so GPT-driven edits never hit legacy PendingMapping.
    /// </summary>
    public static bool TryBuildPlanFromLlmParameters(
        LlmParseResult? parseResult,
        DesignProjectRecord? activeProject,
        out FiveDomainCadPlan? plan)
    {
        plan = null;
        if (parseResult?.Parameters is null || parseResult.Parameters.Count == 0)
        {
            return false;
        }

        var current = BuildCurrentState(activeProject);
        var next = current.ToParameterTarget();
        var whitelist = FiveDomainCadWhitelistLoader.Load();
        var matchedNonChordDomain = false;
        var labels = new List<string>();
        var rawHints = new StringBuilder();

        foreach (var p in parseResult.Parameters)
        {
            if (p is null) continue;
            var valueText = p.Value is { } je
                ? (je.ValueKind == System.Text.Json.JsonValueKind.String ? je.GetString() ?? string.Empty : je.ToString())
                : string.Empty;
            var key = $"{p.Name} {p.DisplayName} {string.Join(' ', p.Target ?? [])}".Trim();
            rawHints.Append(key).Append(' ').Append(valueText).Append(' ');
            var numMatch = Regex.Match(valueText, @"(?<v>\d+(?:\.\d+)?)", RegexOptions.CultureInvariant);
            if (!numMatch.Success || !decimal.TryParse(numMatch.Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var val))
            {
                continue;
            }

            var isTower = key.Contains("端塔", StringComparison.Ordinal) || key.Contains("塔架", StringComparison.Ordinal) ||
                          key.Contains("爬梯", StringComparison.Ordinal) || key.Contains("G4", StringComparison.OrdinalIgnoreCase);
            var isPlate = key.Contains("走道", StringComparison.Ordinal) || key.Contains("花纹板", StringComparison.Ordinal) ||
                          key.Contains("踏板", StringComparison.Ordinal) || key.Contains("端平台", StringComparison.Ordinal) ||
                          key.Contains("板厚", StringComparison.Ordinal) || key.Contains("铝板", StringComparison.Ordinal) ||
                          key.Contains("G6", StringComparison.OrdinalIgnoreCase);
            var isWeb = key.Contains("腹杆", StringComparison.Ordinal) || key.Contains("斜撑", StringComparison.Ordinal) ||
                        key.Contains("G3", StringComparison.OrdinalIgnoreCase);
            var isCol70 = key.Contains("端柱", StringComparison.Ordinal) || key.Contains("过渡柱", StringComparison.Ordinal) ||
                          key.Contains("G2C", StringComparison.OrdinalIgnoreCase);
            var isPortal = key.Contains("门架", StringComparison.Ordinal) || key.Contains("H150", StringComparison.OrdinalIgnoreCase) ||
                           key.Contains("G5", StringComparison.OrdinalIgnoreCase);
            var isGuard = key.Contains("护栏", StringComparison.Ordinal) || key.Contains("栏杆", StringComparison.Ordinal) ||
                          key.Contains("扶手", StringComparison.Ordinal) || key.Contains("G7", StringComparison.OrdinalIgnoreCase);
            var isFlange = key.Contains("法兰", StringComparison.Ordinal) || key.Contains("G8", StringComparison.OrdinalIgnoreCase);

            if (isTower)
            {
                next = next with { TowerT = val };
                matchedNonChordDomain = true;
                labels.Add($"端部塔架壁厚 {val:0.#} mm");
            }
            else if (isPlate)
            {
                var isAl = key.Contains("铝", StringComparison.Ordinal) || valueText.Contains("铝", StringComparison.Ordinal);
                next = next with { PlateMidT = val, PlateIncT = val, PlateMatRatio = isAl ? 0.34395 : 1.0 };
                matchedNonChordDomain = true;
                labels.Add(isAl ? $"走道板 5052 铝 {val:0.#} mm" : $"走道花纹板 {val:0.#} mm");
            }
            else if (isWeb)
            {
                next = next with { WebT = val };
                matchedNonChordDomain = true;
                labels.Add($"主桁架腹杆壁厚 {val:0.#} mm");
            }
            else if (isCol70)
            {
                next = next with { Col70T = val };
                matchedNonChordDomain = true;
                labels.Add($"端框过渡柱壁厚 {val:0.#} mm");
            }
            else if (isPortal)
            {
                if (key.Contains("腹板", StringComparison.Ordinal) || key.Contains("tw", StringComparison.OrdinalIgnoreCase))
                {
                    next = next with { PortalTw = val };
                    matchedNonChordDomain = true;
                    labels.Add($"门架腹板 {val:0.#} mm");
                }
                else
                {
                    next = next with { PortalTf = val };
                    matchedNonChordDomain = true;
                    labels.Add($"门架翼缘 {val:0.#} mm");
                }
            }
            else if (isGuard)
            {
                next = next with { GuardrailT = val };
                matchedNonChordDomain = true;
                labels.Add($"安全护栏壁厚 {val:0.#} mm");
            }
            else if (isFlange)
            {
                next = next with { FlangeT = val };
                matchedNonChordDomain = true;
                labels.Add($"对接法兰板 {val:0.#} mm");
            }
            else if (key.Contains("上弦", StringComparison.Ordinal))
            {
                var spec = OuterSectionRegex.Match(valueText);
                if (spec.Success &&
                    decimal.TryParse(spec.Groups["w"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var w) &&
                    decimal.TryParse(spec.Groups["h"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var h))
                {
                    var t = spec.Groups["t"].Success && decimal.TryParse(spec.Groups["t"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var tv) ? tv : next.UpperT;
                    next = next with { UpperB = w, UpperH = h, UpperT = t };
                    labels.Add($"上弦杆 {w:0.#}×{h:0.#}×{t:0.#} mm");
                }
                else if (key.Contains("壁厚", StringComparison.Ordinal))
                {
                    next = next with { UpperT = val };
                    labels.Add($"上弦杆壁厚 {val:0.#} mm");
                }
            }
            else if (key.Contains("下弦", StringComparison.Ordinal) || key.Contains("下桁架", StringComparison.Ordinal))
            {
                var spec = OuterSectionRegex.Match(valueText);
                if (spec.Success &&
                    decimal.TryParse(spec.Groups["w"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var w) &&
                    decimal.TryParse(spec.Groups["h"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var h))
                {
                    var t = spec.Groups["t"].Success && decimal.TryParse(spec.Groups["t"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var tv) ? tv : next.LowerT;
                    next = next with { LowerB = w, LowerH = h, LowerT = t };
                    labels.Add($"下弦杆 {w:0.#}×{h:0.#}×{t:0.#} mm");
                }
                else if (key.Contains("壁厚", StringComparison.Ordinal))
                {
                    next = next with { LowerT = val };
                    labels.Add($"下弦杆壁厚 {val:0.#} mm");
                }
            }
        }

        if (!matchedNonChordDomain)
        {
            return false;
        }

        if (!TryValidateTargetGuardrails(next, out var blockReason))
        {
            plan = CreateBlockedPlan(blockReason);
            return true;
        }

        var schemeLabel = labels.Count > 0 ? $"大模型多域联动改模（{string.Join(" + ", labels)}）" : "大模型多域联动改模";
        plan = BuildPlanFromTarget(schemeLabel, "LLM_BRIDGED_MULTIDOMAIN", current, next, whitelist, forceIncludeChangedOnly: true);
        return true;
    }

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

        // 1. Upper Fixed/Movable Portal H150 (G5):
        //    - Outer envelope changes (HW175 / HW125 / generic portal swap without flange/web wall specs) -> HARD BLOCK (Tier 2 advisory!)
        //    - Locked 150x150 outer with explicit flange/web thickness -> Auto-executable Tier 1 WITH automatic stiffener linkage!
        if ((text.Contains("门架", StringComparison.Ordinal) || text.Contains("H150", StringComparison.OrdinalIgnoreCase) || text.Contains("HW175", StringComparison.OrdinalIgnoreCase) || text.Contains("HW125", StringComparison.OrdinalIgnoreCase)) &&
            !SchemeLetterRegex.IsMatch(text) && !SchemeIndexRegex.IsMatch(text))
        {
            var tfMatch = PortalFlangeRegex.Match(text);
            var twMatch = PortalWebRegex.Match(text);
            var hasExplicitPortalWall = tfMatch.Success || twMatch.Success;
            if (PortalOuterEnvelopeRegex.IsMatch(text) || !hasExplicitPortalWall)
            {
                plan = CreateBlockedPlan(
                    "固定/活动门架 H150（G5）外廓换型（如 HW175 / HW125）列为 Tier 2 工艺变更提示域，系统禁止自动修改 150×150 外廓尺寸。\n" +
                    "- **总装实测依据**：原厂门架 H150 腹板内焊有 24 件加劲肋与 8 件角部筋板，直接更换外廓或单改壁厚不修切加劲肋会引发 **+58~+96 处穿模干涉**，且改变 150×150 外廓会影响桥面轨距配合。\n" +
                    "- **零干涉自动联动替代指令**：若需优化门架用钢或承载，可在锁定 150×150 外廓前提下自动调节翼缘/腹板壁厚并联动修切内焊加劲肋（例如发送 `把门架 H150 翼缘改成 6 mm 腹板改成 8 mm` 或 `把门架翼缘加厚到 8 mm`），实测 0 错误、0 警告、0 新增干涉。");
                return true;
            }

            var targetTf = tfMatch.Success && decimal.TryParse(tfMatch.Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedTf)
                ? parsedTf : current.PortalTf;
            var targetTw = twMatch.Success && decimal.TryParse(twMatch.Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedTw)
                ? parsedTw : current.PortalTw;

            if (targetTw > 10.0m)
            {
                plan = CreateBlockedPlan(
                    $"已触发 **G5 门架零干涉硬拦截**：门架 H150 腹板厚度 `{targetTw:0.#} mm` 超过基线 `10.0 mm` 时，内侧腹板面会挤压横连 9 号槽钢引发 6 处干涉（6.15 cm³）。\n" +
                    "- **安全替代指令**：请保持腹板 `tw ∈ [7.0, 10.0] mm`，若需强化门架抗弯可优先加厚翼缘至 `8.0~8.5 mm`（例如 `把门架 H150 翼缘改成 8 mm 腹板保持 10 mm`）。");
                return true;
            }

            if (targetTf < 5.5m || targetTf > 8.5m || targetTw < 7.0m)
            {
                plan = CreateBlockedPlan(
                    $"已触发 **G5 门架安全壁厚拦截**：锁定 150×150 外廓的 H150 零干涉调节范围为翼缘 `tf ∈ [5.5, 8.5] mm`、腹板 `tw ∈ [7.0, 10.0] mm`（当前请求 `tf={targetTf:0.#} mm, tw={targetTw:0.#} mm`）。");
                return true;
            }

            var portalTarget = current.ToParameterTarget() with
            {
                PortalTf = targetTf,
                PortalTw = targetTw
            };
            plan = BuildSingleDomainPlanCore(
                $"上部固定/活动门架 H150（翼缘 {targetTf:0.#} mm / 腹板 {targetTw:0.#} mm + 加劲肋自动联动）",
                "SINGLE_G5_PORTAL",
                portalTarget,
                modG2C: false, modG3: false, modG4: false, modG6: false,
                whitelist,
                modG5: true);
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
                              text.Contains("直接改", StringComparison.Ordinal) ||
                              text.Contains("改了吧", StringComparison.Ordinal) ||
                              (text.Contains("确认修改", StringComparison.Ordinal) && (lastVerifiedReport is { Succeeded: true } || lastRecommendedOption is not null)) ||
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
            else if (text.Contains("推荐", StringComparison.Ordinal) || text.Contains("刚才的方案", StringComparison.Ordinal) ||
                     text.Contains("该方案", StringComparison.Ordinal) || text.Contains("这个方案", StringComparison.Ordinal) ||
                     text.Contains("直接改", StringComparison.Ordinal) || text.Contains("改了吧", StringComparison.Ordinal) ||
                     (text.Contains("确认修改", StringComparison.Ordinal) && (lastVerifiedReport is { Succeeded: true } || lastRecommendedOption is not null)))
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
        var mentionsGuardrail = text.Contains("护栏", StringComparison.Ordinal) ||
                                text.Contains("扶手", StringComparison.Ordinal) ||
                                text.Contains("栏杆", StringComparison.Ordinal);
        var mentionsFlange = text.Contains("法兰板", StringComparison.Ordinal) ||
                             text.Contains("拼接法兰", StringComparison.Ordinal) ||
                             text.Contains("对接法兰", StringComparison.Ordinal) ||
                             text.Contains("法兰", StringComparison.Ordinal);

        if (!mentionsTower && !mentionsWeb && !mentionsCol70 && !mentionsPlate && !mentionsGuardrail && !mentionsFlange)
        {
            return false;
        }

        // Outer-section change check on outer-locked domains (G3 / G4 / G2C / G7)
        var outerMatch = OuterSectionRegex.Match(text);
        if (outerMatch.Success && (mentionsWeb || mentionsTower || mentionsCol70 || mentionsGuardrail))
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

                if (mentionsGuardrail && (ow != 30m || oh != 30m))
                {
                    plan = CreateBlockedPlan(
                        $"已触发 **Tier 1 零干涉硬拦截**：全车安全护栏（G7）禁止修改 30×30 外廓尺寸（当前请求 `{ow:0.#}×{oh:0.#}`）。\n" +
                        "- **SolidWorks 总装实测证据**：30×30 护栏扩至 35×35 会撞穿主桁架立柱/腹杆新增 **+76 处穿模干涉（+274.8 cm³）**。\n" +
                        "- **安全替代指令**：仅调整护栏壁厚（例如 `把安全护栏壁厚改成 4 mm` 或 `把安全护栏壁厚改成 2.5 mm`），实测 0 错误、0 警告、0 新增干涉。");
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

        if (mentionsGuardrail)
        {
            if (tVal < 2.5m || tVal > 4.5m)
            {
                plan = CreateBlockedPlan(
                    $"已触发 **安全护栏壁厚护栏拦截**：全车 30×30 安全护栏（G7）实测零干涉壁厚范围为 `2.5~4.5 mm`（原厂模型实测壁厚为 `3.0 mm`，当前请求 `{tVal:0.#} mm`）。请改为 `2.5~4.5 mm`（沿海防锈建议 `4.0 mm`）。");
                return true;
            }

            var guardTarget = next with { GuardrailT = tVal };
            plan = BuildSingleDomainPlanCore(
                $"全车安全护栏 G7 壁厚 {tVal:0.#} mm",
                "SINGLE_G7_GUARDRAIL",
                guardTarget,
                modG2C: false, modG3: false, modG4: false, modG6: false,
                whitelist,
                modG7: true);
            return true;
        }

        if (mentionsFlange)
        {
            if (tVal < 16.0m || tVal > 24.0m)
            {
                plan = CreateBlockedPlan(
                    $"已触发 **对接法兰板厚度护栏拦截**：桁架分段对接法兰板（G8，基线 `20 mm`）安全调节范围为 `16.0~24.0 mm`（当前请求 `{tVal:0.#} mm`）。请改为 `16~24 mm`（已自动排除紧贴筋板的 29 号法兰板）。");
                return true;
            }

            var flangeTarget = next with { FlangeT = tVal };
            plan = BuildSingleDomainPlanCore(
                $"桁架分段对接法兰板 G8 板厚 {tVal:0.#} mm",
                "SINGLE_G8_FLANGE",
                flangeTarget,
                modG2C: false, modG3: false, modG4: false, modG6: false,
                whitelist,
                modG8: true);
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

    /// <summary>
    /// Builds a zero-interference SolidWorks 8-domain confirmation plan directly from any valid custom
    /// FiveDomainParameterTarget (e.g., synthesized and verified by the LLM Design Agent).
    /// </summary>
    public static FiveDomainCadPlan BuildPlanFromCustomTarget(
        string schemeLabel,
        string scenarioTag,
        DesignProjectRecord? activeProject,
        FiveDomainParameterTarget target)
    {
        var current = BuildCurrentState(activeProject);
        var whitelist = FiveDomainCadWhitelistLoader.Load();
        return BuildPlanFromTarget(
            schemeLabel,
            scenarioTag,
            current,
            target,
            whitelist,
            forceIncludeChangedOnly: true);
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
        var modG5 = target.PortalTf != current.PortalTf || target.PortalTw != current.PortalTw ||
                    !forceIncludeChangedOnly && (target.PortalTf != 7.0m || target.PortalTw != 10.0m);
        var modG6 = target.PlateMidT != current.PlateMidT || target.PlateIncT != current.PlateIncT || Math.Abs(target.PlateMatRatio - current.PlateMatRatio) > 0.05 ||
                    !forceIncludeChangedOnly && (target.PlateMidT != 4.0m || target.PlateIncT != 4.0m || target.PlateMatRatio < 0.6);
        var modG7 = target.GuardrailT != current.GuardrailT || !forceIncludeChangedOnly && target.GuardrailT != 3.0m;
        var modG8 = target.FlangeT != current.FlangeT || !forceIncludeChangedOnly && target.FlangeT != 20.0m;

        // If scheme leaves G1/G2 unchanged vs baseline & current (e.g. Scheme A S02 only touches G4 + G6), avoid unnecessary writes!
        if (target.UpperB == current.UpperB && target.UpperH == current.UpperH && target.UpperT == current.UpperT) modG1 = false;
        if (target.LowerB == current.LowerB && target.LowerH == current.LowerH && target.LowerT == current.LowerT) modG2 = false;

        // If everything already matches current state, include all non-baseline domains of the scheme so user can re-apply idempotently
        if (!modG1 && !modG2 && !modG2C && !modG3 && !modG4 && !modG5 && !modG6 && !modG7 && !modG8)
        {
            modG1 = target.UpperB != 70m || target.UpperT != 5m;
            modG2 = target.LowerB != 70m || target.LowerT != 5m;
            modG2C = target.Col70T != 5m;
            modG3 = target.WebT != 5m;
            modG4 = target.TowerT != 5m;
            modG5 = target.PortalTf != 7.0m || target.PortalTw != 10.0m;
            modG6 = target.PlateMidT != 4.0m || target.PlateIncT != 4.0m || target.PlateMatRatio < 0.6;
            modG7 = target.GuardrailT != 3.0m;
            modG8 = target.FlangeT != 20.0m;
        }

        // Still nothing different from baseline -> apply baseline restore across main truss & plates
        if (!modG1 && !modG2 && !modG2C && !modG3 && !modG4 && !modG5 && !modG6 && !modG7 && !modG8)
        {
            modG1 = modG2 = modG2C = modG3 = modG4 = modG5 = modG6 = modG7 = modG8 = true;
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
            changes.Add(new("G3", "主桁架 50 系腹杆/斜撑/横撑", $"外廓 50×50 锁定，壁厚 → {target.WebT:0.#} mm", d?.PartCount ?? 24, d?.InstanceCount ?? 151, "Tier 1 全量闭合零干涉"));
        }

        if (modG4)
        {
            var d = FindDomain(whitelist, "G4_END_TOWER");
            changes.Add(new("G4", "悬臂端部塔架与上下爬梯骨架", $"外廓 50×50 锁定，壁厚 → {target.TowerT:0.#} mm", d?.PartCount ?? 11, d?.InstanceCount ?? 108, "Tier 1 100%闭合零干涉"));
        }

        decimal? stiffW = null;
        decimal? stiffH = null;
        if (modG5)
        {
            var d = FindDomain(whitelist, "G5_PORTAL_HBEAM");
            stiffW = (150m - target.PortalTw) / 2m - 0.5m;
            stiffH = 150m - 2m * target.PortalTf - 0.5m;
            changes.Add(new("G5", "上部固定/活动门架 H150（含内焊加劲肋联动）",
                $"外廓 150×150 锁定，翼缘 {target.PortalTf:0.#} mm / 腹板 {target.PortalTw:0.#} mm，加劲肋自动修切至 {stiffW:0.##}×{stiffH:0.##} mm",
                d?.PartCount ?? 5, d?.InstanceCount ?? 44, "双跨零件联动零干涉"));
        }

        if (modG6)
        {
            var d = FindDomain(whitelist, "G6_WALKWAY_PLATES");
            var plateText = target.PlateMatRatio < 0.6
                ? $"5052 铝花纹板 {target.PlateMidT:0.#} mm（含3件折弯板双壁厚联动）"
                : target.PlateMidT == target.PlateIncT
                    ? $"Q355B 钢花纹板 {target.PlateMidT:0.#} mm（含3件折弯板双壁厚联动）"
                    : $"中跨钢 {target.PlateMidT:0.#} mm / 斜段钢 {target.PlateIncT:0.#} mm";
            changes.Add(new("G6", "全车走道花纹板与端平台板", plateText, d?.PartCount ?? 11, d?.InstanceCount ?? 45, "Tier 1 零干涉 + 3.5kN局部校核通过"));
        }

        if (modG7)
        {
            var d = FindDomain(whitelist, "G7_SAFETY_GUARDRAILS");
            changes.Add(new("G7", "全车安全护栏 30×30 方管", $"外廓 30×30 锁定，壁厚 → {target.GuardrailT:0.#} mm", d?.PartCount ?? 4, d?.InstanceCount ?? 12, "Tier 1 100%闭合零干涉"));
        }

        if (modG8)
        {
            var d = FindDomain(whitelist, "G8_SPLICE_FLANGES");
            changes.Add(new("G8", "桁架分段对接法兰板", $"板厚 → {target.FlangeT:0.#} mm（自动排除29号筋板贴合件）", d?.PartCount ?? 3, d?.InstanceCount ?? 24, "Tier 1 零干涉"));
        }

        var includeRedTube = modG1 && target.UpperB != 70m;
        decimal? redTubeLen = includeRedTube ? 1280m + (70m - target.UpperB) : null;
        var advisories = new List<string>();
        if (target.RatedLiveLoadKg > 1650.0)
        {
            advisories.Add($"本方案按额定载重 {target.RatedLiveLoadKg:0} kg（+50%）协同强化，已同步补强上部门架翼缘与分段对接法兰，改模后建议同步核对螺栓等级与焊脚尺寸。");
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
            Advisories: advisories,
            ModifyG5Portal: modG5,
            ModifyG7Guardrails: modG7,
            ModifyG8Flanges: modG8,
            IncludePortalStiffenerLinkage: modG5,
            PortalStiffenerWidthMm: stiffW,
            PortalStiffenerHeightMm: stiffH);
    }

    private static FiveDomainCadPlan BuildSingleDomainPlanCore(
        string schemeLabel,
        string scenarioTag,
        FiveDomainParameterTarget target,
        bool modG2C,
        bool modG3,
        bool modG4,
        bool modG6,
        FiveDomainCadWhitelistDocument whitelist,
        bool modG5 = false,
        bool modG7 = false,
        bool modG8 = false)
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
            changes.Add(new("G3", "主桁架 50 系腹杆/斜撑/横撑", $"外廓 50×50 锁定，壁厚 → {target.WebT:0.#} mm", d?.PartCount ?? 24, d?.InstanceCount ?? 151, "Tier 1 全量闭合零干涉"));
        }

        if (modG4)
        {
            var d = FindDomain(whitelist, "G4_END_TOWER");
            changes.Add(new("G4", "悬臂端部塔架与上下爬梯骨架", $"外廓 50×50 锁定，壁厚 → {target.TowerT:0.#} mm", d?.PartCount ?? 11, d?.InstanceCount ?? 108, "Tier 1 100%闭合零干涉"));
        }

        decimal? stiffW = null;
        decimal? stiffH = null;
        if (modG5)
        {
            var d = FindDomain(whitelist, "G5_PORTAL_HBEAM");
            stiffW = (150m - target.PortalTw) / 2m - 0.5m;
            stiffH = 150m - 2m * target.PortalTf - 0.5m;
            changes.Add(new("G5", "上部固定/活动门架 H150（含内焊加劲肋联动）",
                $"外廓 150×150 锁定，翼缘 {target.PortalTf:0.#} mm / 腹板 {target.PortalTw:0.#} mm，加劲肋自动修切至 {stiffW:0.##}×{stiffH:0.##} mm",
                d?.PartCount ?? 5, d?.InstanceCount ?? 44, "双跨零件联动零干涉"));
        }

        if (modG6)
        {
            var d = FindDomain(whitelist, "G6_WALKWAY_PLATES");
            var desc = target.PlateMatRatio < 0.6
                ? $"5052 铝花纹板 {target.PlateMidT:0.#} mm（含3件折弯板双壁厚联动）"
                : $"Q355B 钢花纹板 {target.PlateMidT:0.#} mm（含3件折弯板双壁厚联动）";
            changes.Add(new("G6", "全车走道花纹板与端平台板", desc, d?.PartCount ?? 11, d?.InstanceCount ?? 45, "Tier 1 零干涉 + 3.5kN局部校核通过"));
        }

        if (modG7)
        {
            var d = FindDomain(whitelist, "G7_SAFETY_GUARDRAILS");
            changes.Add(new("G7", "全车安全护栏 30×30 方管", $"外廓 30×30 锁定，壁厚 → {target.GuardrailT:0.#} mm", d?.PartCount ?? 4, d?.InstanceCount ?? 12, "Tier 1 100%闭合零干涉"));
        }

        if (modG8)
        {
            var d = FindDomain(whitelist, "G8_SPLICE_FLANGES");
            changes.Add(new("G8", "桁架分段对接法兰板", $"板厚 → {target.FlangeT:0.#} mm（自动排除29号筋板贴合件）", d?.PartCount ?? 3, d?.InstanceCount ?? 24, "Tier 1 零干涉"));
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
            Advisories: [],
            ModifyG5Portal: modG5,
            ModifyG7Guardrails: modG7,
            ModifyG8Flanges: modG8,
            IncludePortalStiffenerLinkage: modG5,
            PortalStiffenerWidthMm: stiffW,
            PortalStiffenerHeightMm: stiffH);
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

        // --- G4: End Tower & Access Ladder 50 Skeleton (11 parts / 108 inst, wall thickness only) ---
        if (plan.ModifyG4EndTower)
        {
            AppendWallOnlyWhitelistDomain(whitelist, "G4_END_TOWER", "g4.tower50", "悬臂端部塔架与爬梯", t.TowerT, AddReq);
        }

        // --- G5: Upper Fixed/Movable Portal H150 + Automatic Internal Stiffener Linkage (5 parts / 44 inst) ---
        if (plan.ModifyG5Portal)
        {
            var portalDomain = FindDomain(whitelist, "G5_PORTAL_HBEAM");
            if (portalDomain is not null)
            {
                var stiffW = (150m - t.PortalTw) / 2m - 0.5m;
                var stiffH = 150m - 2m * t.PortalTf - 0.5m;
                var cornerSize = Math.Min(70m, stiffW);
                var idx = 0;
                foreach (var part in portalDomain.Parts)
                {
                    idx++;
                    var partBase = Path.GetFileNameWithoutExtension(part.RelPath);
                    if (string.Equals(part.Modeling, "HBeamFlangeWeb", StringComparison.OrdinalIgnoreCase))
                    {
                        var fIdx = 0;
                        foreach (var fDim in part.Dims.ThicknessDims)
                        {
                            fIdx++;
                            AddReq($"g5.portal.{idx}.tf.{fIdx}", $"门架H150翼缘厚({partBase})", part.RelPath, fDim, t.PortalTf);
                        }
                        if (!string.IsNullOrWhiteSpace(part.Dims.Thickness))
                        {
                            AddReq($"g5.portal.{idx}.tw", $"门架H150腹板厚({partBase})", part.RelPath, part.Dims.Thickness, t.PortalTw);
                        }
                    }
                    else if (string.Equals(part.Modeling, "LinkedPortalWebStiffener", StringComparison.OrdinalIgnoreCase))
                    {
                        if (!string.IsNullOrWhiteSpace(part.Dims.Width))
                        {
                            AddReq("g5.portal.linked_stiffener.width", $"门架联动加劲肋宽({partBase})", part.RelPath, part.Dims.Width, stiffW);
                        }
                        if (!string.IsNullOrWhiteSpace(part.Dims.Height))
                        {
                            AddReq("g5.portal.linked_stiffener.height", $"门架联动加劲肋高({partBase})", part.RelPath, part.Dims.Height, stiffH);
                        }
                    }
                    else if (string.Equals(part.Modeling, "LinkedPortalCornerStiffener", StringComparison.OrdinalIgnoreCase))
                    {
                        if (!string.IsNullOrWhiteSpace(part.Dims.Width))
                        {
                            AddReq("g5.portal.linked_corner.width", $"门架角部筋板宽({partBase})", part.RelPath, part.Dims.Width, cornerSize);
                        }
                        if (!string.IsNullOrWhiteSpace(part.Dims.Height))
                        {
                            AddReq("g5.portal.linked_corner.height", $"门架角部筋板高({partBase})", part.RelPath, part.Dims.Height, cornerSize);
                        }
                    }
                }
            }
        }

        // --- G6: Walkway Checker Plates (11 parts / 45 inst incl. 3 bent dual-thickness plates & 16-花纹板) ---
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

        // --- G7: Safety Guardrails 30x30 (4 parts / 12 inst, wall thickness only, outer 30x30 locked) ---
        if (plan.ModifyG7Guardrails)
        {
            AppendWallOnlyWhitelistDomain(whitelist, "G7_SAFETY_GUARDRAILS", "g7.guard30", "安全护栏30方管", t.GuardrailT, AddReq);
        }

        // --- G8: Truss Splice Flanges (3 parts / 24 inst, plate thickness only) ---
        if (plan.ModifyG8Flanges)
        {
            var flangeDomain = FindDomain(whitelist, "G8_SPLICE_FLANGES");
            if (flangeDomain is not null)
            {
                var idx = 0;
                foreach (var part in flangeDomain.Parts)
                {
                    idx++;
                    var dimIdx = 0;
                    foreach (var dimName in part.Dims.ThicknessDims)
                    {
                        dimIdx++;
                        AddReq($"g8.flange.{idx}.{dimIdx}", $"对接法兰板厚度({Path.GetFileNameWithoutExtension(part.RelPath)})",
                            part.RelPath, dimName, t.FlangeT);
                    }
                }
            }
        }

        logWriter($"[EightDomainCAD] PlannedRequests={requests.Count}; UniqueParts={requests.Select(r => r.PartFilePath).Distinct(StringComparer.OrdinalIgnoreCase).Count()}; Scheme={plan.SchemeLabel}");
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

        if (t.PortalTf < 5.5m || t.PortalTf > 8.5m || t.PortalTw < 7.0m || t.PortalTw > 10.0m)
        {
            blockMessage = $"已拦截：上部门架 H150 翼缘/腹板壁厚（tf={t.PortalTf:0.#} mm / tw={t.PortalTw:0.#} mm）超出零干涉安全范围（tf∈[5.5, 8.5] mm, tw∈[7.0, 10.0] mm）。";
            return false;
        }

        if (t.GuardrailT < 2.5m || t.GuardrailT > 4.5m)
        {
            blockMessage = $"已拦截：安全护栏壁厚 {t.GuardrailT:0.#} mm 超出零干涉安全范围（2.5~4.5 mm）。";
            return false;
        }

        if (t.FlangeT < 16.0m || t.FlangeT > 24.0m)
        {
            blockMessage = $"已拦截：对接法兰板厚度 {t.FlangeT:0.#} mm 超出安全范围（16.0~24.0 mm）。";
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
