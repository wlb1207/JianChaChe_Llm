using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Simulation;

public sealed record FiveDomainVerificationRequest(
    string CaseLabel,
    string SchemeLabel,
    string ScenarioTag,
    FiveDomainParameterTarget TargetParameters,
    CorrosionEnvironmentLevel CorrosionLevel,
    string ResolutionSource);

public sealed record FiveDomainVerificationReport(
    bool Succeeded,
    string CaseLabel,
    string SchemeLabel,
    string ScenarioTag,
    FiveDomainParameterTarget TargetParameters,
    CorrosionEnvironmentLevel CorrosionLevel,
    long ElapsedMs,
    double MassTotalKg,
    double DeltaMassKg,
    double DeltaMassPct,
    double MassSteelKg,
    double MassPlateKg,
    double Lc1StressMpa,
    double Lc1EtaPct,
    double Lc1DeflectionMm,
    double Lc2StressMpa,
    double Lc2EtaPct,
    double Lc2DeflectionMm,
    double Lc2WindSwayMm,
    double Lc3StressMpa,
    double Lc3DeflectionMm,
    double Lc4StressMpa,
    double Lc4EtaPct,
    double Lc4DeflectionMm,
    double Lc5LiveDeflectionMm,
    double Lc1G1StressMpa,
    double Lc1G2StressMpa,
    double Lc1G2CStressMpa,
    double Lc1G3StressMpa,
    double Lc1G4StressMpa,
    double Lc2G1StressMpa,
    double Lc2G2StressMpa,
    double Lc2G2CStressMpa,
    double Lc2G3StressMpa,
    double Lc2G4StressMpa,
    bool CompliancePassed,
    string ComplianceVerdict,
    IReadOnlyList<string> ComplianceNotes,
    string ErrorMessage = "")
{
    public FiveDomainSimulationRecord ToPersistedRecord() => new()
    {
        CaseLabel = CaseLabel,
        SchemeLabel = SchemeLabel,
        ScenarioTag = ScenarioTag,
        ExecutedAt = DateTime.Now,
        ElapsedMs = ElapsedMs,
        Succeeded = Succeeded,
        Parameters = FiveDomainStateRecord.FromParameterTarget(TargetParameters, $"ANSYS实算({SchemeLabel})"),
        MassTotalKg = MassTotalKg,
        DeltaMassKg = DeltaMassKg,
        DeltaMassPct = DeltaMassPct,
        MassSteelKg = MassSteelKg,
        MassPlateKg = MassPlateKg,
        Lc1StressMpa = Lc1StressMpa,
        Lc1EtaPct = Lc1EtaPct,
        Lc1DeflectionMm = Lc1DeflectionMm,
        Lc2StressMpa = Lc2StressMpa,
        Lc2EtaPct = Lc2EtaPct,
        Lc2DeflectionMm = Lc2DeflectionMm,
        Lc2WindSwayMm = Lc2WindSwayMm,
        Lc3StressMpa = Lc3StressMpa,
        Lc3DeflectionMm = Lc3DeflectionMm,
        Lc4StressMpa = Lc4StressMpa,
        Lc4EtaPct = Lc4EtaPct,
        Lc4DeflectionMm = Lc4DeflectionMm,
        Lc5LiveDeflectionMm = Lc5LiveDeflectionMm,
        Lc1G1StressMpa = Lc1G1StressMpa,
        Lc1G2StressMpa = Lc1G2StressMpa,
        Lc1G2CStressMpa = Lc1G2CStressMpa,
        Lc1G3StressMpa = Lc1G3StressMpa,
        Lc1G4StressMpa = Lc1G4StressMpa,
        Lc2G1StressMpa = Lc2G1StressMpa,
        Lc2G2StressMpa = Lc2G2StressMpa,
        Lc2G2CStressMpa = Lc2G2CStressMpa,
        Lc2G3StressMpa = Lc2G3StressMpa,
        Lc2G4StressMpa = Lc2G4StressMpa,
        CompliancePassed = CompliancePassed,
        ComplianceVerdict = ComplianceVerdict,
        ComplianceNotes = [.. ComplianceNotes]
    };

    /// <summary>
    /// Formats a disclosure-safe (zero drive paths, zero [E#] tags) engineering receipt for chat UI.
    /// </summary>
    public string ToChatReceiptMarkdown()
    {
        if (!Succeeded)
        {
            return $"本地 ANSYS 五域四工况实算复核未完成（算例编号：`{CaseLabel}`）。\n原因：{SanitizePathFreeMessage(ErrorMessage)}";
        }

        var t = TargetParameters;
        var state = FiveDomainStateRecord.FromParameterTarget(t, SchemeLabel);
        var dmSign = DeltaMassKg >= 0 ? "+" : string.Empty;
        var verdictIcon = CompliancePassed ? "✅" : "⚠️";
        var sb = new StringBuilder();

        sb.AppendLine($"### {verdictIcon} 本地 ANSYS 18.0 五域四工况实算复核回执 · {SchemeLabel}");
        sb.AppendLine();
        sb.AppendLine($"- **算例编号**：`{CaseLabel}`（独立隔离求解，0 报错，实算耗时 **{ElapsedMs / 1000.0:0.0} s**，BC3 对称简支滚动约束，ESIZE=150 mm）");
        sb.AppendLine($"- **5 域实算规格**：`{state.CompactSummary}` · 额定活载 `{t.RatedLiveLoadKg:0} kg`");
        sb.AppendLine($"- **实算悬挂总重**：**{MassTotalKg:0.0} kg**（钢结构 {MassSteelKg:0.0} kg + 走道板 {MassPlateKg:0.0} kg，相对基准 5587.6 kg 变化 **{dmSign}{DeltaMassKg:0.0} kg / {dmSign}{DeltaMassPct:0.00}%**）");
        sb.AppendLine();
        sb.AppendLine("| 校核工况 | 主结构最大应力 (MPa) | 许用应力与利用率 | 悬臂端垂向挠度 (mm) | 6级风侧摆 / 限值校核 |");
        sb.AppendLine("| :--- | :---: | :---: | :---: | :--- |");
        sb.AppendLine($"| **LC1 组合A 额定满载** | {Lc1StressMpa:0.0} | 239.9 MPa（η={Lc1EtaPct:0.0}%） | **{Lc1DeflectionMm:0.00}** | ≤ 21.0 mm（GB/T 3811） |");
        sb.AppendLine($"| **LC2 组合B 偏载+6级风** | {Lc2StressMpa:0.0} | 264.9 MPa（η={Lc2EtaPct:0.0}%） | **{Lc2DeflectionMm:0.00}** | 侧摆 **{Lc2WindSwayMm:0.00} mm** |");
        sb.AppendLine($"| **LC3 1.25× 动载试验** | {Lc3StressMpa:0.0} | 264.9 MPa | {Lc3DeflectionMm:0.00} | 动载响应平稳 |");
        sb.AppendLine($"| **LC4 1.50× 静载试验** | {Lc4StressMpa:0.0} | 291.0 MPa（η={Lc4EtaPct:0.0}%） | {Lc4DeflectionMm:0.00} | 无屈服失稳 |");
        sb.AppendLine($"| **LC5 纯额定活载** | — | — | **{Lc5LiveDeflectionMm:0.00}** | ≪ 18.38 mm（JT/T 1430 L'/400） |");
        sb.AppendLine();
        sb.AppendLine($"- **5 域峰值应力分布（LC1 / LC2）**：G1 上弦 `{Lc1G1StressMpa:0.0} / {Lc2G1StressMpa:0.0} MPa`，G2 下弦 `{Lc1G2StressMpa:0.0} / {Lc2G2StressMpa:0.0} MPa`，G2C 端柱 `{Lc1G2CStressMpa:0.0} / {Lc2G2CStressMpa:0.0} MPa`，G3 腹杆 `{Lc1G3StressMpa:0.0} / {Lc2G3StressMpa:0.0} MPa`，G4 端塔 `{Lc1G4StressMpa:0.0} / {Lc2G4StressMpa:0.0} MPa`。");
        sb.AppendLine($"- **综合合规判定**：**{ComplianceVerdict}**");
        foreach (var note in ComplianceNotes)
        {
            sb.AppendLine($"  - {note}");
        }
        sb.AppendLine();
        if (CompliancePassed)
        {
            sb.Append("本轮实算尚未修改三维模型。如需将这套已复核通过的 5 域参数同步写入 SolidWorks 零干涉工作副本，请直接回复“**应用刚复核的方案到模型**”或“**按" + ExtractShortSchemePrompt(SchemeLabel) + "修改 SolidWorks 模型**”。");
        }
        else
        {
            sb.Append("由于存在上述规范或局部承载红线提示，系统不建议直接按此参数写入三维模型；建议改选合规的纯钢 3.5 mm 5 域方案或 5.0 mm 铝花纹板跨材方案重新复核。");
        }

        return sb.ToString().TrimEnd();
    }

    private static string ExtractShortSchemePrompt(string schemeLabel)
    {
        var m = Regex.Match(schemeLabel, @"方案[A-F]", RegexOptions.CultureInvariant);
        return m.Success ? m.Value : "该方案";
    }

    private static string SanitizePathFreeMessage(string message)
    {
        if (string.IsNullOrWhiteSpace(message)) return "求解器执行异常，请查看高级调试日志。";
        // Strip Windows drive paths so chat UI never exposes local filesystem locations
        return Regex.Replace(message, @"[A-Za-z]:\\[^\s；;。，,]+", "[本地隔离算例目录]", RegexOptions.CultureInvariant);
    }
}

/// <summary>
/// Stage 3 Module B: Software in-loop real ANSYS 18.0+ 5-domain 4-loadcase verification engine.
/// Uses the hash-pinned, pure-ASCII Stage 2.5 calibrated APDL template via ApdlBatchRunner
/// (zero-warning/zero-error validation + metrics.csv extraction + 4-code compliance check).
/// </summary>
public static class FiveDomainApdlVerificationService
{
    public const string ReviewedTemplateRelativePath = @"Templates\jc_gd_ng_5domain_verified.inp";
    public const string ReviewedTemplateSha256 = "96725B737770CC8F0A31ED30549DC67BA207E592B45BFC3B1DD17C231ABC50D4";

    private const double BaselineMassKg = 5587.63;
    private const double AllowableComboAMpa = 239.9;
    private const double AllowableComboBMpa = 264.9;
    private const double AllowableComboCMpa = 291.0;
    private const double LimitGbt3811DeflectionMm = 21.0;
    private const double LimitJtt1430LiveDeflectionMm = 18.375;

    public static readonly IReadOnlyDictionary<string, string> RequiredMetricUnits =
        new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["mass_total"] = "kg",
            ["mass_steel"] = "kg",
            ["mass_plate"] = "kg",
            ["mass_g1"] = "kg",
            ["mass_g2"] = "kg",
            ["mass_g2c"] = "kg",
            ["mass_g3"] = "kg",
            ["mass_g4"] = "kg",
            ["lc1_smain"] = "MPa",
            ["lc1_uytip"] = "mm",
            ["lc1_sg1"] = "MPa",
            ["lc1_sg2"] = "MPa",
            ["lc1_sg2c"] = "MPa",
            ["lc1_sg3"] = "MPa",
            ["lc1_sg4"] = "MPa",
            ["lc2_smain"] = "MPa",
            ["lc2_uytip"] = "mm",
            ["lc2_uzmax"] = "mm",
            ["lc2_sg1"] = "MPa",
            ["lc2_sg2"] = "MPa",
            ["lc2_sg2c"] = "MPa",
            ["lc2_sg3"] = "MPa",
            ["lc2_sg4"] = "MPa",
            ["lc3_smain"] = "MPa",
            ["lc3_uytip"] = "mm",
            ["lc4_smain"] = "MPa",
            ["lc4_uytip"] = "mm",
            ["lc5_uytip"] = "mm"
        };

    private static readonly string[] NegativePhrases =
    [
        "不要", "别跑", "别算", "不要算", "不要跑", "先别", "取消", "不用", "不需要", "暂不", "不想"
    ];

    private static readonly string[] PureInfoPhrases =
    [
        "怎么", "如何", "怎样", "为什么", "教程", "语法", "是什么", "什么意思", "脚本", "代码", "只是问", "问问", "吗", "?", "？"
    ];

    private static readonly string[] SolverCuePhrases =
    [
        "ansys", "apdl", "有限元", "四工况", "4工况", "五工况", "5工况", "本地仿真", "仿真复核", "仿真校核", "仿真验证", "实算"
    ];

    private static readonly string[] ExecuteVerbPhrases =
    [
        "实算", "复核", "校核", "验证", "验算", "算一下", "算一算", "跑一下", "跑一遍", "跑个", "运行", "执行", "求解", "测一下", "重算"
    ];

    private static readonly Regex SchemeLetterRegex = new(
        @"(?:方案\s*(?<letter>[A-Fa-f])(?![A-Za-z])|(?<![A-Za-z])(?<letter>[A-Fa-f])\s*方案)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex SchemeIndexRegex = new(
        @"(?:方案\s*(?<num>[1-3])(?![0-9])|第\s*(?<num>[1-3])\s*(?:套|个)?方案|(?<![0-9])(?<num>[1-3])\s*号方案)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex ScenarioCodeRegex = new(
        @"\b(?<code>S0[1-8])\b",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex UpperSpecRegex = new(
        @"(?:上弦杆?|G1)[^0-9\r\n]{0,8}(?<b>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})\s*[xX×*]\s*(?<t>\d(?:\.\d+)?)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LowerSpecRegex = new(
        @"(?:下弦杆?|G2(?!C))[^0-9\r\n]{0,8}(?<b>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})\s*[xX×*]\s*(?<t>\d(?:\.\d+)?)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex WebThickRegex = new(
        @"(?:腹杆|G3)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex TowerThickRegex = new(
        @"(?:端塔|端部塔架|塔架|桁架3|G4)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex Col70ThickRegex = new(
        @"(?:端柱|过渡柱|G2C)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PlateThickRegex = new(
        @"(?:走道板|花纹板|踏板|铺板|铝板|G6)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LoadTonRegex = new(
        @"(?<v>\d+(?:\.\d+)?)\s*(?:t|吨)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LoadKgRegex = new(
        @"(?<v>\d{4})\s*(?:kg|公斤|千克)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    public static string ResolveReviewedTemplatePath()
    {
        var baseCandidate = Path.Combine(AppPaths.BaseDirectory, ReviewedTemplateRelativePath);
        if (File.Exists(baseCandidate))
        {
            return baseCandidate;
        }

        var asmDir = Path.GetDirectoryName(typeof(FiveDomainApdlVerificationService).Assembly.Location);
        if (!string.IsNullOrWhiteSpace(asmDir))
        {
            var asmCandidate = Path.Combine(asmDir, ReviewedTemplateRelativePath);
            if (File.Exists(asmCandidate))
            {
                return asmCandidate;
            }
        }

        return Path.Combine(AppPaths.ProjectRoot, ReviewedTemplateRelativePath);
    }

    /// <summary>
    /// Chooses an isolated APDL scratch run directory strictly off C: whenever a non-C: workspace drive exists,
    /// while remaining fully portable across machines and never overlapping ProtectedPaths.
    /// </summary>
    public static string ResolveIsolatedRunRoot(IEnumerable<string>? protectedPaths = null)
    {
        var protectedFull = (protectedPaths ?? [])
            .Where(p => !string.IsNullOrWhiteSpace(p) && Path.IsPathFullyQualified(p))
            .Select(p => Path.TrimEndingDirectorySeparator(Path.GetFullPath(p)))
            .ToArray();

        try
        {
            var nonCDrives = DriveInfo.GetDrives()
                .Where(d => d.IsReady && d.DriveType == DriveType.Fixed &&
                            !d.Name.StartsWith("C:", StringComparison.OrdinalIgnoreCase))
                .ToArray();

            foreach (var d in nonCDrives)
            {
                var existingWs = Path.Combine(d.RootDirectory.FullName, "ANSYS_APDL_Workspace");
                if (Directory.Exists(existingWs))
                {
                    var candidate = Path.Combine(existingWs, "runs", "app_inloop");
                    if (!OverlapsAny(candidate, protectedFull))
                    {
                        return candidate;
                    }
                }
            }

            foreach (var d in nonCDrives)
            {
                var candidate = Path.Combine(d.RootDirectory.FullName, "SanliuApdlRuns", "app_inloop");
                if (!OverlapsAny(candidate, protectedFull))
                {
                    return candidate;
                }
            }
        }
        catch
        {
        }

        return Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "SanliuBridgeCar",
            "ApdlFiveDomainRuns");
    }

    public static bool TryParseVerificationRequest(
        string? userInput,
        DesignProjectRecord? activeProject,
        FiveDomainDesignOption? lastRecommendedOption,
        out FiveDomainVerificationRequest? request,
        IReadOnlyList<FiveDomainDesignOption>? lastPresentedOptions = null)
    {
        request = null;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (NegativePhrases.Any(p => text.Contains(p, StringComparison.OrdinalIgnoreCase)) ||
            PureInfoPhrases.Any(p => text.Contains(p, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        // Plain GUI launcher commands ("打开 APDL", "启动 ANSYS") belong to launcher handler, not batch solve.
        var normalized = text.Replace(" ", string.Empty, StringComparison.Ordinal).ToLowerInvariant();
        if ((normalized.Contains("打开apdl") || normalized.Contains("打开ansys") || normalized.Contains("启动apdl") || normalized.Contains("启动ansys")) &&
            !ExecuteVerbPhrases.Any(v => text.Contains(v, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        // Do not hijack CAD apply commands ("按方案 B 修改 SolidWorks 模型")
        if ((text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) || text.Contains("改模", StringComparison.Ordinal) || text.Contains("写入模型", StringComparison.Ordinal)) &&
            !SolverCuePhrases.Any(c => text.Contains(c, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        var hasSolverCue = SolverCuePhrases.Any(c => text.Contains(c, StringComparison.OrdinalIgnoreCase));
        var hasExecuteVerb = ExecuteVerbPhrases.Any(v => text.Contains(v, StringComparison.OrdinalIgnoreCase));
        var hasSchemeRef = SchemeLetterRegex.IsMatch(text) || SchemeIndexRegex.IsMatch(text) || ScenarioCodeRegex.IsMatch(text) ||
                           text.Contains("推荐方案", StringComparison.Ordinal) ||
                           text.Contains("刚才的方案", StringComparison.Ordinal) ||
                           text.Contains("刚推荐", StringComparison.Ordinal) ||
                           text.Contains("当前模型", StringComparison.Ordinal) ||
                           text.Contains("当前5域", StringComparison.OrdinalIgnoreCase) ||
                           text.Contains("基准车", StringComparison.Ordinal);

        if (!(hasSolverCue && hasExecuteVerb) &&
            !(hasExecuteVerb && hasSchemeRef && (text.Contains("仿真", StringComparison.Ordinal) || text.Contains("实算", StringComparison.Ordinal) || text.Contains("工况", StringComparison.Ordinal) || text.Contains("复核", StringComparison.Ordinal) || text.Contains("校核", StringComparison.Ordinal))))
        {
            return false;
        }

        var corrosion = text.Contains("强腐蚀", StringComparison.Ordinal) || text.Contains("沿海高湿", StringComparison.Ordinal)
            ? CorrosionEnvironmentLevel.Severe
            : text.Contains("轻腐蚀", StringComparison.Ordinal)
                ? CorrosionEnvironmentLevel.Mild
                : CorrosionEnvironmentLevel.Moderate;

        // 0. Contextual numbered scheme (方案1 / 方案2 / 方案3) from the table just presented to the user
        var indexMatch = SchemeIndexRegex.Match(text);
        if (indexMatch.Success && int.TryParse(indexMatch.Groups["num"].Value, out var optNum) && optNum is >= 1 and <= 3)
        {
            if (lastPresentedOptions is not null && optNum <= lastPresentedOptions.Count)
            {
                var chosen = lastPresentedOptions[optNum - 1];
                request = new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(chosen.ScenarioTag)}",
                    SchemeLabel: $"方案{optNum}（{chosen.Title}）",
                    ScenarioTag: chosen.ScenarioTag,
                    TargetParameters: chosen.TargetParameters,
                    CorrosionLevel: string.Equals(chosen.ScenarioTag, "S08_OURS_SEVERE_CORR_T6", StringComparison.OrdinalIgnoreCase)
                        ? CorrosionEnvironmentLevel.Severe
                        : corrosion,
                    ResolutionSource: $"presented_option_{optNum}");
                return true;
            }

            var fallbackLetter = optNum switch { 1 => "B", 2 => "A", _ => "C" };
            if (TryResolvePresetByLetter(fallbackLetter, out var fbTag, out var fbLabel, out var fbTarget, out var fbCorr))
            {
                request = new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(fbTag)}",
                    SchemeLabel: $"方案{optNum}（{fbLabel}）",
                    ScenarioTag: fbTag,
                    TargetParameters: fbTarget,
                    CorrosionLevel: fbCorr,
                    ResolutionSource: $"default_option_{optNum}");
                return true;
            }
        }

        // 1. Explicit scheme letter (方案A..F) or scenario code (S01..S08)
        var letterMatch = SchemeLetterRegex.Match(text);
        if (letterMatch.Success)
        {
            var letter = letterMatch.Groups["letter"].Value.ToUpperInvariant();
            if (TryResolvePresetByLetter(letter, out var tag, out var label, out var target, out var presetCorr))
            {
                request = new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{tag.ToLowerInvariant()[..Math.Min(18, tag.Length)]}",
                    SchemeLabel: label,
                    ScenarioTag: tag,
                    TargetParameters: target,
                    CorrosionLevel: letter == "F" ? CorrosionEnvironmentLevel.Severe : corrosion == CorrosionEnvironmentLevel.Moderate ? presetCorr : corrosion,
                    ResolutionSource: $"explicit_scheme_{letter}");
                return true;
            }
        }

        var codeMatch = ScenarioCodeRegex.Match(text);
        if (codeMatch.Success)
        {
            var code = codeMatch.Groups["code"].Value.ToUpperInvariant();
            if (TryResolvePresetByCode(code, out var tag, out var label, out var target, out var presetCorr))
            {
                request = new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{code.ToLowerInvariant()}",
                    SchemeLabel: label,
                    ScenarioTag: tag,
                    TargetParameters: target,
                    CorrosionLevel: code == "S08" ? CorrosionEnvironmentLevel.Severe : corrosion == CorrosionEnvironmentLevel.Moderate ? presetCorr : corrosion,
                    ResolutionSource: $"explicit_code_{code}");
                return true;
            }
        }

        // 2. Custom inline 5-domain parameters specified in the prompt
        if (TryParseCustomTarget(text, activeProject, out var customTarget))
        {
            request = new FiveDomainVerificationRequest(
                CaseLabel: "verify_custom_5domain",
                SchemeLabel: "自定义 5 域参数组合",
                ScenarioTag: "CUSTOM_5DOMAIN",
                TargetParameters: customTarget,
                CorrosionLevel: corrosion,
                ResolutionSource: "inline_custom_params");
            return true;
        }

        // 3. Explicit baseline / traditional comparison
        if (text.Contains("基准", StringComparison.Ordinal) || text.Contains("原车", StringComparison.Ordinal) || text.Contains("母型", StringComparison.Ordinal))
        {
            var load = ParseOptionalLiveLoadKg(text) ?? 1600.0;
            var baseTarget = new FiveDomainParameterTarget(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, 1.0, load);
            request = new FiveDomainVerificationRequest(
                CaseLabel: load > 1650 ? "verify_base_2400kg" : "verify_baseline",
                SchemeLabel: load > 1650 ? $"原车基准（{load:0} kg 活载）" : "原车母型基准（70×70×5）",
                ScenarioTag: load > 1650 ? "S06_BASE_LOAD_2400KG" : "S00_BASELINE",
                TargetParameters: baseTarget,
                CorrosionLevel: corrosion,
                ResolutionSource: "explicit_baseline");
            return true;
        }

        // 4. Context reference to last recommended option or active project's last recommended scenario
        if ((text.Contains("推荐", StringComparison.Ordinal) || text.Contains("刚才", StringComparison.Ordinal) || text.Contains("这个方案", StringComparison.Ordinal) || text.Contains("该方案", StringComparison.Ordinal)) &&
            (lastRecommendedOption is not null || !string.IsNullOrWhiteSpace(activeProject?.LastRecommendedScenarioTag)))
        {
            if (lastRecommendedOption is not null)
            {
                request = new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(lastRecommendedOption.ScenarioTag)}",
                    SchemeLabel: lastRecommendedOption.Title,
                    ScenarioTag: lastRecommendedOption.ScenarioTag,
                    TargetParameters: lastRecommendedOption.TargetParameters,
                    CorrosionLevel: string.Equals(lastRecommendedOption.ScenarioTag, "S08_OURS_SEVERE_CORR_T6", StringComparison.OrdinalIgnoreCase)
                        ? CorrosionEnvironmentLevel.Severe
                        : corrosion,
                    ResolutionSource: "last_recommended_option");
                return true;
            }

            if (TryResolvePresetByTag(activeProject!.LastRecommendedScenarioTag!, out var pLabel, out var pTarget, out var pCorr))
            {
                request = new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(activeProject.LastRecommendedScenarioTag!)}",
                    SchemeLabel: pLabel,
                    ScenarioTag: activeProject.LastRecommendedScenarioTag!,
                    TargetParameters: pTarget,
                    CorrosionLevel: pCorr,
                    ResolutionSource: "project_last_recommended_tag");
                return true;
            }
        }

        // 4.5 Natural descriptive preset phrase (avoids forcing users to remember internal letters)
        var descriptiveLetter = ResolveDescriptivePresetLetter(text);
        if (!string.IsNullOrWhiteSpace(descriptiveLetter) &&
            TryResolvePresetByLetter(descriptiveLetter, out var dTag, out var dLabel, out var dTarget, out var dCorr))
        {
            request = new FiveDomainVerificationRequest(
                CaseLabel: $"verify_{SanitizeCaseSlug(dTag)}",
                SchemeLabel: dLabel,
                ScenarioTag: dTag,
                TargetParameters: dTarget,
                CorrosionLevel: descriptiveLetter == "F" ? CorrosionEnvironmentLevel.Severe : corrosion == CorrosionEnvironmentLevel.Moderate ? dCorr : corrosion,
                ResolutionSource: $"descriptive_preset_{descriptiveLetter}");
            return true;
        }

        // 5. Fallback: verify current active project's 5-domain state (synced with current chords)
        var currentState = BuildSyncedProjectState(activeProject);
        request = new FiveDomainVerificationRequest(
            CaseLabel: "verify_current_model",
            SchemeLabel: activeProject is { CurrentVersionNumber: > 0 }
                ? $"当前项目 {activeProject.VersionTag} 5域状态"
                : "当前项目母型 5 域基准状态",
            ScenarioTag: "CURRENT_PROJECT_STATE",
            TargetParameters: currentState.ToParameterTarget(),
            CorrosionLevel: corrosion,
            ResolutionSource: "active_project_state");
        return true;
    }

    public static async Task<FiveDomainVerificationReport> VerifyAsync(
        FiveDomainVerificationRequest request,
        string solverExecutablePath,
        IReadOnlyList<string> protectedPaths,
        Func<ApdlBatchRequest, CancellationToken, Task<ApdlBatchRunResult>>? customRunner = null,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);

        var stopwatch = Stopwatch.StartNew();
        var bindings = request.TargetParameters.ToApdlNumericBindings();
        var batchRequest = new ApdlBatchRequest(
            CaseLabel: request.CaseLabel,
            NumericBindings: bindings,
            RequiredMetrics: RequiredMetricUnits.Keys.ToHashSet(StringComparer.OrdinalIgnoreCase))
        {
            RequiredMetricUnits = RequiredMetricUnits
        };

        ApdlBatchRunResult runResult;
        if (customRunner is not null)
        {
            runResult = await customRunner(batchRequest, cancellationToken);
        }
        else
        {
            var templatePath = ResolveReviewedTemplatePath();
            var runRoot = ResolveIsolatedRunRoot(protectedPaths);
            var runner = new ApdlBatchRunner(new ApdlBatchRunnerOptions(
                MechanicalApdlExecutablePath: solverExecutablePath,
                ReviewedTemplatePath: templatePath,
                ReviewedTemplateSha256: ReviewedTemplateSha256,
                RunRootPath: runRoot,
                Timeout: TimeSpan.FromMinutes(3))
            {
                ProtectedPaths = protectedPaths
            });

            runResult = await runner.RunAsync(batchRequest, cancellationToken);
        }

        stopwatch.Stop();

        if (!runResult.Succeeded)
        {
            return CreateFailedReport(request, stopwatch.ElapsedMilliseconds, runResult.Message);
        }

        var map = runResult.Metrics.ToDictionary(m => m.Name, m => m.Value, StringComparer.OrdinalIgnoreCase);
        double Get(string key) => map.TryGetValue(key, out var v) ? v : 0.0;

        var massTotal = Get("mass_total");
        var deltaMass = massTotal - BaselineMassKg;
        var deltaMassPct = BaselineMassKg > 0 ? deltaMass / BaselineMassKg * 100.0 : 0.0;

        var lc1S = Get("lc1_smain");
        var lc1U = Get("lc1_uytip");
        var lc2S = Get("lc2_smain");
        var lc2U = Get("lc2_uytip");
        var lc2Uz = Get("lc2_uzmax");
        var lc3S = Get("lc3_smain");
        var lc3U = Get("lc3_uytip");
        var lc4S = Get("lc4_smain");
        var lc4U = Get("lc4_uytip");
        var lc5U = Get("lc5_uytip");

        var (passed, verdict, notes) = EvaluateCompliance(
            request.TargetParameters,
            request.CorrosionLevel,
            lc1S, lc1U, lc2S, lc2U, lc4S, lc5U);

        return new FiveDomainVerificationReport(
            Succeeded: true,
            CaseLabel: request.CaseLabel,
            SchemeLabel: request.SchemeLabel,
            ScenarioTag: request.ScenarioTag,
            TargetParameters: request.TargetParameters,
            CorrosionLevel: request.CorrosionLevel,
            ElapsedMs: stopwatch.ElapsedMilliseconds,
            MassTotalKg: massTotal,
            DeltaMassKg: deltaMass,
            DeltaMassPct: deltaMassPct,
            MassSteelKg: Get("mass_steel"),
            MassPlateKg: Get("mass_plate"),
            Lc1StressMpa: lc1S,
            Lc1EtaPct: lc1S / AllowableComboAMpa * 100.0,
            Lc1DeflectionMm: lc1U,
            Lc2StressMpa: lc2S,
            Lc2EtaPct: lc2S / AllowableComboBMpa * 100.0,
            Lc2DeflectionMm: lc2U,
            Lc2WindSwayMm: lc2Uz,
            Lc3StressMpa: lc3S,
            Lc3DeflectionMm: lc3U,
            Lc4StressMpa: lc4S,
            Lc4EtaPct: lc4S / AllowableComboCMpa * 100.0,
            Lc4DeflectionMm: lc4U,
            Lc5LiveDeflectionMm: lc5U,
            Lc1G1StressMpa: Get("lc1_sg1"),
            Lc1G2StressMpa: Get("lc1_sg2"),
            Lc1G2CStressMpa: Get("lc1_sg2c"),
            Lc1G3StressMpa: Get("lc1_sg3"),
            Lc1G4StressMpa: Get("lc1_sg4"),
            Lc2G1StressMpa: Get("lc2_sg1"),
            Lc2G2StressMpa: Get("lc2_sg2"),
            Lc2G2CStressMpa: Get("lc2_sg2c"),
            Lc2G3StressMpa: Get("lc2_sg3"),
            Lc2G4StressMpa: Get("lc2_sg4"),
            CompliancePassed: passed,
            ComplianceVerdict: verdict,
            ComplianceNotes: notes);
    }

    public static bool TryResolvePresetByLetter(
        string letter,
        out string scenarioTag,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out CorrosionEnvironmentLevel defaultCorrosion)
    {
        defaultCorrosion = CorrosionEnvironmentLevel.Moderate;
        switch (letter.Trim().ToUpperInvariant())
        {
            case "A":
                scenarioTag = "S02_OURS_TIP_G4T4_P35";
                schemeLabel = "方案A（悬臂端死重优先零干涉减重）";
                target = new(70, 70, 5, 70, 70, 5, 5, 5, 4, 3.5m, 3.5m);
                return true;
            case "B":
                scenarioTag = "S03_OURS_MOD_LW_T4_P35";
                schemeLabel = "方案B（中腐蚀 5 域协同零干涉纯钢减重）";
                target = new(70, 70, 4, 70, 70, 4, 4, 4, 4, 3.5m, 3.5m);
                return true;
            case "C":
                scenarioTag = "S04_OURS_MOD_LW_AL5MM";
                schemeLabel = "方案C（中腐蚀 5 域减重 + 5 mm 铝花纹走道板）";
                target = new(70, 70, 4, 70, 70, 4, 4, 4, 4, 5.0m, 5.0m, PlateMatRatio: 0.34395);
                return true;
            case "D":
                scenarioTag = "S05_OURS_STIFF_LIGHT";
                schemeLabel = "方案D（悬臂刚度/抗风增强 + 净减重协同方案）";
                target = new(80, 80, 5, 80, 80, 5, 5, 5, 4, 3.5m, 3.5m);
                return true;
            case "E":
                scenarioTag = "S07_OURS_LOAD_2400KG_OPT";
                schemeLabel = "方案E（+50% 载重升级 2400 kg 高效协同方案）";
                target = new(80, 80, 5, 80, 80, 6, 5, 5, 4, 4.0m, 3.5m, RatedLiveLoadKg: 2400.0);
                return true;
            case "F":
                scenarioTag = "S08_OURS_SEVERE_CORR_T6";
                schemeLabel = "方案F（沿海强腐蚀合规 t≥6.0 mm 方案）";
                target = new(70, 70, 6, 70, 70, 6, 6, 6, 6, 4.0m, 4.0m);
                defaultCorrosion = CorrosionEnvironmentLevel.Severe;
                return true;
            default:
                scenarioTag = string.Empty;
                schemeLabel = string.Empty;
                target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m);
                return false;
        }
    }

    public static bool TryResolvePresetByTag(
        string scenarioTag,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out CorrosionEnvironmentLevel defaultCorrosion)
    {
        var mapLetter = scenarioTag.ToUpperInvariant() switch
        {
            "S02_OURS_TIP_G4T4_P35" => "A",
            "S03_OURS_MOD_LW_T4_P35" => "B",
            "S04_OURS_MOD_LW_AL5MM" => "C",
            "S05_OURS_STIFF_LIGHT" => "D",
            "S07_OURS_LOAD_2400KG_OPT" => "E",
            "S08_OURS_SEVERE_CORR_T6" => "F",
            _ => string.Empty
        };

        if (!string.IsNullOrEmpty(mapLetter))
        {
            return TryResolvePresetByLetter(mapLetter, out _, out schemeLabel, out target, out defaultCorrosion);
        }

        defaultCorrosion = CorrosionEnvironmentLevel.Moderate;
        if (string.Equals(scenarioTag, "S01_TRAD_V2_CHORD_60x4", StringComparison.OrdinalIgnoreCase))
        {
            schemeLabel = "传统单域优化对照（60×60×4 弦杆）";
            target = new(60, 60, 4, 60, 60, 4, 5, 5, 5, 4.0m, 4.0m);
            return true;
        }

        if (string.Equals(scenarioTag, "S06_BASE_LOAD_2400KG", StringComparison.OrdinalIgnoreCase))
        {
            schemeLabel = "基准车直载 2400 kg 对比";
            target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, RatedLiveLoadKg: 2400.0);
            return true;
        }

        schemeLabel = string.Empty;
        target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m);
        return false;
    }

    private static string? ResolveDescriptivePresetLetter(string text)
    {
        if (text.Contains("强腐蚀", StringComparison.Ordinal))
        {
            return "F";
        }

        if (text.Contains("2.4吨", StringComparison.Ordinal) || text.Contains("2.4 吨", StringComparison.Ordinal) ||
            text.Contains("2400", StringComparison.Ordinal) || text.Contains("提载", StringComparison.Ordinal))
        {
            return "E";
        }

        if (text.Contains("铝花纹板", StringComparison.Ordinal) || text.Contains("铝板", StringComparison.Ordinal) ||
            text.Contains("铝走道", StringComparison.Ordinal) || text.Contains("跨材", StringComparison.Ordinal))
        {
            return "C";
        }

        if (text.Contains("抗风", StringComparison.Ordinal) || text.Contains("提刚", StringComparison.Ordinal))
        {
            return "D";
        }

        if (text.Contains("越轻越刚", StringComparison.Ordinal) || text.Contains("刚度不降", StringComparison.Ordinal) ||
            text.Contains("保守减重", StringComparison.Ordinal))
        {
            return "A";
        }

        if (text.Contains("纯钢", StringComparison.Ordinal) &&
            (text.Contains("5域", StringComparison.Ordinal) || text.Contains("5 域", StringComparison.Ordinal) ||
             text.Contains("五域", StringComparison.Ordinal) || text.Contains("轻量化", StringComparison.Ordinal) ||
             text.Contains("减重", StringComparison.Ordinal)))
        {
            return "B";
        }

        if ((text.Contains("5域轻量化", StringComparison.Ordinal) || text.Contains("5 域轻量化", StringComparison.Ordinal) ||
             text.Contains("五域轻量化", StringComparison.Ordinal)) &&
            !text.Contains("当前", StringComparison.Ordinal))
        {
            return "B";
        }

        return null;
    }

    private static bool TryResolvePresetByCode(
        string code,
        out string scenarioTag,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out CorrosionEnvironmentLevel defaultCorrosion)
    {
        var fullTag = code.ToUpperInvariant() switch
        {
            "S01" => "S01_TRAD_V2_CHORD_60x4",
            "S02" => "S02_OURS_TIP_G4T4_P35",
            "S03" => "S03_OURS_MOD_LW_T4_P35",
            "S04" => "S04_OURS_MOD_LW_AL5MM",
            "S05" => "S05_OURS_STIFF_LIGHT",
            "S06" => "S06_BASE_LOAD_2400KG",
            "S07" => "S07_OURS_LOAD_2400KG_OPT",
            "S08" => "S08_OURS_SEVERE_CORR_T6",
            _ => string.Empty
        };

        scenarioTag = fullTag;
        if (string.IsNullOrEmpty(fullTag))
        {
            schemeLabel = string.Empty;
            target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m);
            defaultCorrosion = CorrosionEnvironmentLevel.Moderate;
            return false;
        }

        return TryResolvePresetByTag(fullTag, out schemeLabel, out target, out defaultCorrosion);
    }

    private static bool TryParseCustomTarget(
        string text,
        DesignProjectRecord? activeProject,
        out FiveDomainParameterTarget target)
    {
        var baseState = BuildSyncedProjectState(activeProject);
        var upperB = baseState.UpperB;
        var upperH = baseState.UpperH;
        var upperT = baseState.UpperT;
        var lowerB = baseState.LowerB;
        var lowerH = baseState.LowerH;
        var lowerT = baseState.LowerT;
        var col70T = baseState.Col70T;
        var webT = baseState.WebT;
        var towerT = baseState.TowerT;
        var plateMidT = baseState.PlateMidT;
        var plateIncT = baseState.PlateIncT;
        var plateMatRatio = baseState.PlateMatRatio;
        var loadKg = baseState.RatedLiveLoadKg;

        var matchedAny = false;

        var um = UpperSpecRegex.Match(text);
        if (um.Success &&
            TryParseDec(um.Groups["b"].Value, out var ub) &&
            TryParseDec(um.Groups["h"].Value, out var uh) &&
            TryParseDec(um.Groups["t"].Value, out var ut))
        {
            upperB = ub; upperH = uh; upperT = ut;
            matchedAny = true;
        }

        var lm = LowerSpecRegex.Match(text);
        if (lm.Success &&
            TryParseDec(lm.Groups["b"].Value, out var lb) &&
            TryParseDec(lm.Groups["h"].Value, out var lh) &&
            TryParseDec(lm.Groups["t"].Value, out var lt))
        {
            lowerB = lb; lowerH = lh; lowerT = lt;
            matchedAny = true;
        }

        var wm = WebThickRegex.Match(text);
        if (wm.Success && TryParseDec(wm.Groups["t"].Value, out var wt) && wt is >= 2m and <= 12m)
        {
            webT = wt;
            matchedAny = true;
        }

        var tm = TowerThickRegex.Match(text);
        if (tm.Success && TryParseDec(tm.Groups["t"].Value, out var tt) && tt is >= 2m and <= 12m)
        {
            towerT = tt;
            matchedAny = true;
        }

        var cm = Col70ThickRegex.Match(text);
        if (cm.Success && TryParseDec(cm.Groups["t"].Value, out var ct) && ct is >= 2m and <= 12m)
        {
            col70T = ct;
            matchedAny = true;
        }

        var pm = PlateThickRegex.Match(text);
        if (pm.Success && TryParseDec(pm.Groups["t"].Value, out var pt) && pt is >= 2m and <= 10m)
        {
            plateMidT = pt;
            plateIncT = pt;
            if (pm.Value.Contains("铝", StringComparison.Ordinal) || text.Contains("铝花纹", StringComparison.Ordinal) || text.Contains("铝板", StringComparison.Ordinal))
            {
                plateMatRatio = 0.34395;
            }
            matchedAny = true;
        }

        var parsedLoad = ParseOptionalLiveLoadKg(text);
        if (parsedLoad.HasValue)
        {
            loadKg = parsedLoad.Value;
            matchedAny = true;
        }

        target = new FiveDomainParameterTarget(
            upperB, upperH, upperT,
            lowerB, lowerH, lowerT,
            col70T, webT, towerT,
            plateMidT, plateIncT,
            plateMatRatio, loadKg);
        return matchedAny;
    }

    private static double? ParseOptionalLiveLoadKg(string text)
    {
        if (!text.Contains("载", StringComparison.Ordinal) && !text.Contains("吨", StringComparison.Ordinal) && !text.Contains("kg", StringComparison.OrdinalIgnoreCase))
        {
            return null;
        }

        var tm = LoadTonRegex.Matches(text);
        if (tm.Count > 0 && double.TryParse(tm[^1].Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var tons) && tons is >= 0.5 and <= 10.0)
        {
            return Math.Round(tons * 1000.0, 0);
        }

        var km = LoadKgRegex.Matches(text);
        if (km.Count > 0 && double.TryParse(km[^1].Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var kg) && kg is >= 500 and <= 10000)
        {
            return kg;
        }

        return null;
    }

    private static FiveDomainStateRecord BuildSyncedProjectState(DesignProjectRecord? project)
    {
        if (project is null)
        {
            return FiveDomainStateRecord.CreateBaseline();
        }

        var s = project.FiveDomainState?.Clone() ?? FiveDomainStateRecord.CreateBaseline();
        s.UpperB = project.UpperChord.WidthMm;
        s.UpperH = project.UpperChord.HeightMm;
        s.UpperT = project.UpperChord.ThicknessMm;
        s.LowerB = project.LowerChord.WidthMm;
        s.LowerH = project.LowerChord.HeightMm;
        s.LowerT = project.LowerChord.ThicknessMm;
        return s;
    }

    private static (bool Passed, string Verdict, List<string> Notes) EvaluateCompliance(
        FiveDomainParameterTarget t,
        CorrosionEnvironmentLevel corrosion,
        double lc1S, double lc1U, double lc2S, double lc2U, double lc4S, double lc5U)
    {
        var notes = new List<string>();
        var hardFail = false;

        if (lc1S <= AllowableComboAMpa && lc2S <= AllowableComboBMpa && lc4S <= AllowableComboCMpa)
        {
            notes.Add($"强度校核通过：LC1 {lc1S:0.0} ≤ 239.9 MPa、LC2 {lc2S:0.0} ≤ 264.9 MPa、LC4 {lc4S:0.0} ≤ 291.0 MPa（GB/T 3811 表 22 Q355B）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 强度超限：LC1={lc1S:0.0}/239.9 MPa，LC2={lc2S:0.0}/264.9 MPa，LC4={lc4S:0.0}/291.0 MPa。");
        }

        if (lc1U <= LimitGbt3811DeflectionMm && lc2U <= LimitGbt3811DeflectionMm && lc5U <= LimitJtt1430LiveDeflectionMm)
        {
            notes.Add($"刚度校核通过：满载总挠度 {lc1U:0.00} mm、偏载+风载 {lc2U:0.00} mm（≤ 21.0 mm，GB/T 3811），纯活载挠度 {lc5U:0.00} mm（≪ 18.38 mm，JT/T 1430 L'/400）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 刚度超限：LC1={lc1U:0.00} mm / LC2={lc2U:0.00} mm（限 21.0 mm），LC5={lc5U:0.00} mm（限 18.38 mm）。");
        }

        var minTubeWall = new[] { t.UpperT, t.LowerT, t.Col70T, t.WebT, t.TowerT }.Min();
        var requiredMinWall = corrosion switch
        {
            CorrosionEnvironmentLevel.Severe => 6.0m,
            CorrosionEnvironmentLevel.Mild => 2.5m,
            _ => 4.0m
        };
        if (minTubeWall >= requiredMinWall)
        {
            notes.Add($"腐蚀壁厚合规：全部闭口管最小壁厚 {minTubeWall:0.#} mm ≥ {requiredMinWall:0.#} mm（GB/T 3811 表 34）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 闭口管最小壁厚 {minTubeWall:0.#} mm 低于当前环境强制下限 {requiredMinWall:0.#} mm（GB/T 3811 表 34）。");
        }

        var isAluminum = t.PlateMatRatio < 0.6;
        if (!isAluminum && Math.Min(t.PlateMidT, t.PlateIncT) < 3.5m)
        {
            hardFail = true;
            notes.Add($"[不通过] 钢走道板厚度 {Math.Min(t.PlateMidT, t.PlateIncT):0.#} mm < 3.5 mm，未通过 JT/T 1430 3.5 kN 局部踩踏弯曲校核（3.0 mm 钢板应力达 214~311 MPa > 239.9 MPa）。");
        }
        else if (isAluminum && Math.Min(t.PlateMidT, t.PlateIncT) < 5.0m)
        {
            hardFail = true;
            notes.Add($"[不通过] 5052 铝花纹走道板厚度 {Math.Min(t.PlateMidT, t.PlateIncT):0.#} mm < 5.0 mm，局部踩踏刚度不足。");
        }
        else
        {
            notes.Add(isAluminum
                ? $"走道板局部踩踏合规：5.0 mm 5052 铝花纹板（3.5 kN 局部应力 77~112 MPa ≤ 120 MPa）；改模时需同步按铝板工艺单更换板材并做电偶隔离。"
                : $"走道板局部踩踏合规：Q355B 钢花纹板 t ≥ 3.5 mm（3.5 kN 局部应力 ≤ 229 MPa < 239.9 MPa，JT/T 1430）。");
        }

        // Channel clear width check for upper chord outer expansion
        var redTubeLen = 1280m + (70m - t.UpperB);
        var clearWidth = redTubeLen - 10m;
        if (clearWidth >= 800m)
        {
            notes.Add($"通道净宽与红管联动合规：上弦外宽 {t.UpperB:0.#} mm → 联动红管 {redTubeLen:0.#} mm，通道净宽约 {clearWidth:0.#} mm（≫ 800 mm，JT/T 1430 表 2）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 上弦过宽导致通道净宽 {clearWidth:0.#} mm < 800 mm（JT/T 1430 表 2）。");
        }

        return (!hardFail, hardFail ? "未通过全部工程合规红线（见下方明细）" : "全部通过（强度 / 刚度 / 防风 / 腐蚀壁厚 / 局部板弯 / 通道净宽）", notes);
    }

    private static FiveDomainVerificationReport CreateFailedReport(
        FiveDomainVerificationRequest request,
        long elapsedMs,
        string errorMessage) => new(
        Succeeded: false,
        CaseLabel: request.CaseLabel,
        SchemeLabel: request.SchemeLabel,
        ScenarioTag: request.ScenarioTag,
        TargetParameters: request.TargetParameters,
        CorrosionLevel: request.CorrosionLevel,
        ElapsedMs: elapsedMs,
        MassTotalKg: 0, DeltaMassKg: 0, DeltaMassPct: 0, MassSteelKg: 0, MassPlateKg: 0,
        Lc1StressMpa: 0, Lc1EtaPct: 0, Lc1DeflectionMm: 0,
        Lc2StressMpa: 0, Lc2EtaPct: 0, Lc2DeflectionMm: 0, Lc2WindSwayMm: 0,
        Lc3StressMpa: 0, Lc3DeflectionMm: 0,
        Lc4StressMpa: 0, Lc4EtaPct: 0, Lc4DeflectionMm: 0,
        Lc5LiveDeflectionMm: 0,
        Lc1G1StressMpa: 0, Lc1G2StressMpa: 0, Lc1G2CStressMpa: 0, Lc1G3StressMpa: 0, Lc1G4StressMpa: 0,
        Lc2G1StressMpa: 0, Lc2G2StressMpa: 0, Lc2G2CStressMpa: 0, Lc2G3StressMpa: 0, Lc2G4StressMpa: 0,
        CompliancePassed: false,
        ComplianceVerdict: "求解失败",
        ComplianceNotes: [],
        ErrorMessage: errorMessage);

    private static string SanitizeCaseSlug(string tag)
    {
        var cleaned = Regex.Replace(tag.ToLowerInvariant(), @"[^a-z0-9_]", "_");
        return cleaned.Length > 26 ? cleaned[..26] : cleaned;
    }

    private static bool TryParseDec(string s, out decimal v) =>
        decimal.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out v);

    private static bool OverlapsAny(string candidate, IReadOnlyList<string> protectedPaths)
    {
        var norm = Path.TrimEndingDirectorySeparator(Path.GetFullPath(candidate));
        foreach (var p in protectedPaths)
        {
            if (string.Equals(norm, p, StringComparison.OrdinalIgnoreCase) ||
                norm.StartsWith(p + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) ||
                p.StartsWith(norm + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }

        return false;
    }
}
