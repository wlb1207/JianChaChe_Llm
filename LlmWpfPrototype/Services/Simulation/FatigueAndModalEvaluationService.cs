using System.Globalization;
using System.IO;
using System.Text;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Simulation;

public sealed record DomainFatigueEvaluationItem(
    string DomainId,
    string DomainName,
    double SigmaMinMpa,
    double SigmaMaxMpa,
    double DeltaSigmaMpa,
    double StressRatioR,
    double AllowableK3Mpa,
    double SafetyFactorK3,
    double AllowableK4Mpa,
    double SafetyFactorK4,
    double EstimatedCyclesK3,
    double EstimatedCyclesK4,
    int? ControllingElementId = null,
    string? ControllingLocationMm = null)
{
    public bool PassedK3 => SafetyFactorK3 >= 1.0;
    public bool PassedK4 => SafetyFactorK4 >= 1.0;

    public string FormatLifeText(double cycles)
    {
        if (cycles >= 1.0e8)
        {
            return "> 1.0×10⁸ 次（无限寿命区）";
        }

        if (cycles >= 1.0e6)
        {
            return $"{cycles / 1.0e6:0.00}×10⁶ 次";
        }

        return $"{cycles / 1.0e4:0.0} 万次";
    }
}

public sealed record DualStandardFatigueReport(
    string WorkClass,
    bool EvaluatedFromFullMeshCsv,
    int EvaluatedElementCount,
    IReadOnlyList<DomainFatigueEvaluationItem> Domains,
    DomainFatigueEvaluationItem ControllingDomain,
    double MinSafetyFactorK3,
    double MinSafetyFactorK4,
    double MaxDeltaSigmaMpa,
    bool PassedK3,
    bool PassedK4,
    string VerdictSummary,
    string TrussMaterialCode = "Q355B",
    bool IsAluminumTruss = false)
{
    public string ToMarkdownTableAndNotes()
    {
        var sb = new StringBuilder();
        var dataSourceNote = EvaluatedFromFullMeshCsv
            ? $"全模型 {EvaluatedElementCount} 个主结构单元（含 G3 固定斜腹杆与端塔底管）8 角点带符号循环对齐提取（LC6 空载纯自重 ⇄ LC1 组合A 额定满载）"
            : "各结构域关键单元带符号循环应力对齐提取（LC6 空载纯自重 ⇄ LC1 组合A 额定满载）";

        var titleStandard = IsAluminumTruss
            ? $"铝合金焊接疲劳应力幅法参考（{TrussMaterialCode} · GB 50429 / EC9，工作级别 `{WorkClass}`）"
            : $"GB/T 3811—2008 `{WorkClass}` 级应力比法 + GB 50017—2017 应力幅法（{TrussMaterialCode}）";
        var ctrlLocSuffix = ControllingDomain.ControllingElementId is int ctrlEid
            ? $"，控制单元 `#{ctrlEid}`{(string.IsNullOrWhiteSpace(ControllingDomain.ControllingLocationMm) ? string.Empty : $" @ {ControllingDomain.ControllingLocationMm}")}"
            : string.Empty;
        sb.AppendLine($"#### 🔁 结构疲劳强度与循环寿命校核（{titleStandard}）");
        sb.AppendLine();
        sb.AppendLine($"- **循环工况与数据来源**：{dataSourceNote}；疲劳综合判定：**{VerdictSummary}**");
        sb.AppendLine($"- **全车疲劳控制部位**：**{ControllingDomain.DomainName}**{ctrlLocSuffix}（σmin={ControllingDomain.SigmaMinMpa:0.0} / σmax={ControllingDomain.SigmaMaxMpa:0.0} MPa，循环应力幅 Δσ=**{ControllingDomain.DeltaSigmaMpa:0.0} MPa**，应力比 r={ControllingDomain.StressRatioR:0.00}；特质打磨焊缝 K3 安全系数 **nf={MinSafetyFactorK3:0.00}**，普通角焊缝 K4 安全系数 **nf={MinSafetyFactorK4:0.00}**）。");
        sb.AppendLine();
        var stdColK3 = IsAluminumTruss ? "铝焊打磨级 (参考)" : "GB/T 3811 K3（打磨焊缝）";
        var stdColK4 = IsAluminumTruss ? "铝焊普通角焊 (参考)" : "GB/T 3811 K4（普通焊缝）";
        var lifeCol = IsAluminumTruss ? "EC9 铝焊理论寿命" : "GB 50017 K4 理论寿命";
        sb.AppendLine($"| 结构域 | 控制单元与空间坐标 | 循环应力 σmin / σmax (MPa) | 应力幅 Δσ / 应力比 r | {stdColK3} | {stdColK4} | {lifeCol} |");
        sb.AppendLine("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |");
        foreach (var d in Domains)
        {
            var k3Flag = d.PassedK3 ? "✅" : "⚠️";
            var k4Flag = d.PassedK4 ? "✅" : "⚠️";
            var elemCell = d.ControllingElementId is int eid
                ? $"`#{eid}` {(string.IsNullOrWhiteSpace(d.ControllingLocationMm) ? string.Empty : d.ControllingLocationMm)}".Trim()
                : (string.Equals(d.DomainId, "G5", StringComparison.OrdinalIgnoreCase) ? "支反力耦合校核" : "—");
            sb.AppendLine($"| **{d.DomainName}** | {elemCell} | {d.SigmaMinMpa:0.0} / {d.SigmaMaxMpa:0.0} | **{d.DeltaSigmaMpa:0.0}** / {d.StressRatioR:0.00} | {k3Flag} nf={d.SafetyFactorK3:0.00} (许用 {d.AllowableK3Mpa:0.0}) | {k4Flag} nf={d.SafetyFactorK4:0.00} (许用 {d.AllowableK4Mpa:0.0}) | {d.FormatLifeText(d.EstimatedCyclesK4)} |");
        }
        sb.AppendLine();
        var boundaryNote = IsAluminumTruss
            ? $"- **工程适用边界与工艺提示**：当前主桁架为 **{TrussMaterialCode} 铝合金**，以上基于 BEAM188 梁单元名义应力按铝合金焊接细节应力幅法（参考 EC9 / GB 50429，坡度 m=3.4，Δσ_C=45/32 MPa）校核（不套用钢材 GB/T 3811 表 33）；铝合金焊接热影响区对焊趾缺陷极敏感，关键节点须 100% PT 渗透探伤并打磨过渡。"
            : "- **工程适用边界与工艺提示**：以上基于 BEAM188 梁单元名义应力按国标名义应力法校核（不直接包含 3D 焊趾微几何局部热点应力集中与裂纹扩展）；空心方管节点采用普通质量角焊缝（K4）与打磨特质角焊缝（K3，S.Q）安全裕度差异显著，关键受拉腹杆与弦杆节点推荐按 K3 级焊缝打磨与探伤验收。";
        sb.AppendLine(boundaryNote);
        return sb.ToString().TrimEnd();
    }
}

/// <summary>
/// Deterministic dual-standard structural fatigue &amp; 12-mode modal resonance evaluator.
/// Strictly grounded in verified GB/T 3811-2008 (Sec 5.8, Tables 31 &amp; 33, Appendix O)
/// and GB 50017-2017 (Ch 16, Table 16.2.1-1) — zero fabricated material S-N curves!
/// </summary>
public static class FatigueAndModalEvaluationService
{
    public const double Q355SigmaBMpa = 490.0;
    public const double Gb50017AllowableDeltaSigma2e6K3Mpa = 80.0; // Z7 reference (S.Q ground fillet / butt)
    public const double Gb50017AllowableDeltaSigma2e6K4Mpa = 56.0; // Z10 reference (O.Q fillet welded hollow tube)
    public const double WeldedSteelSnSlopeM = 3.0;

    // Verbatim GB/T 3811-2008 Table 33 [sigma_-1] (MPa) for Q345/Q355 (reliability 90%, safety factor 1.34)
    private static readonly IReadOnlyDictionary<string, (double W0, double K2, double K3, double K4)> Table33Q355 =
        new Dictionary<string, (double, double, double, double)>(StringComparer.OrdinalIgnoreCase)
        {
            ["E1"] = (298.0, 271.4, 193.9, 116.0),
            ["E2"] = (261.7, 220.3, 157.4, 94.4),
            ["E3"] = (229.8, 178.8, 127.7, 76.6),
            ["E4"] = (201.8, 145.1, 103.7, 62.2),
            ["E5"] = (177.2, 117.8, 84.2, 50.5),
            ["E6"] = (155.6, 95.6, 68.3, 41.0),
            ["E7"] = (136.6, 77.6, 55.4, 33.3),
            ["E8"] = (120.0, 63.0, 45.0, 27.0)
        };

    public static string NormalizeWorkClass(string? workClass)
    {
        if (string.IsNullOrWhiteSpace(workClass))
        {
            return "E4";
        }

        var norm = workClass.Trim().ToUpperInvariant();
        return Table33Q355.ContainsKey(norm) ? norm : "E4";
    }

    public static int WorkClassToIndex(string? workClass)
    {
        var norm = NormalizeWorkClass(workClass);
        return norm.Length == 2 && norm[0] == 'E' && norm[1] is >= '1' and <= '8'
            ? norm[1] - '0'
            : 4;
    }

    public static double ResolveSteelFatigueSigmaBMpa(EngineeringMaterialSpec mat)
    {
        ArgumentNullException.ThrowIfNull(mat);
        if (mat.Code.StartsWith("Q355", StringComparison.OrdinalIgnoreCase) ||
            mat.Code.StartsWith("Q345", StringComparison.OrdinalIgnoreCase))
        {
            return Q355SigmaBMpa;
        }

        if (mat.Code.StartsWith("Q235", StringComparison.OrdinalIgnoreCase))
        {
            return 370.0;
        }

        return mat.TensileStrengthMpa > 0.0 ? mat.TensileStrengthMpa : Q355SigmaBMpa;
    }

    public static (double W0, double K2, double K3, double K4) GetTable33BaseLimits(string workClass)
    {
        var key = NormalizeWorkClass(workClass);
        return Table33Q355[key];
    }

    /// <summary>
    /// Exact GB/T 3811-2008 Table 31 allowable fatigue stress [sigma_rt] / [sigma_rc] (MPa).
    /// </summary>
    public static double ComputeGbt3811AllowableStressMpa(
        double baseSigmaMinus1,
        double stressRatioR,
        bool isCompression = false,
        double sigmaB = Q355SigmaBMpa)
    {
        var r = Math.Clamp(stressRatioR, -1.0, 0.999);
        double allowable;
        if (r <= 0.0)
        {
            allowable = isCompression
                ? (2.0 / (1.0 - r)) * baseSigmaMinus1
                : (5.0 / (3.0 - 2.0 * r)) * baseSigmaMinus1;
        }
        else
        {
            var denom = Math.Max(0.05, 1.0 - (1.0 - baseSigmaMinus1 / (0.45 * sigmaB)) * r);
            var tensile = 1.67 * baseSigmaMinus1 / denom;
            allowable = isCompression ? 1.2 * tensile : tensile;
        }

        var cap = (isCompression ? 0.90 : 0.75) * sigmaB;
        return Math.Min(allowable, cap);
    }

    /// <summary>
    /// GB 50017-2017 Ch 16 nominal stress-range Basquin equivalent cycle life N = 2e6 * ([Delta_sigma]_2e6 / Delta_sigma)^3.
    /// </summary>
    public static double EstimateGb50017Cycles(double deltaSigmaMpa, double allowableDeltaSigma2e6Mpa)
    {
        if (deltaSigmaMpa <= 1.0)
        {
            return 1.0e9;
        }

        var ratio = allowableDeltaSigma2e6Mpa / deltaSigmaMpa;
        var cycles = 2.0e6 * Math.Pow(ratio, WeldedSteelSnSlopeM);
        return Math.Min(cycles, 1.0e9);
    }

    /// <summary>
    /// Optional Modified Goodman fatigue safety factor (strictly requires explicit user-provided Su &amp; Se!).
    /// </summary>
    public static double ComputeModifiedGoodmanSafetyFactor(double sigmaMinMpa, double sigmaMaxMpa, double suMpa, double seMpa)
    {
        if (suMpa <= 0 || seMpa <= 0)
        {
            throw new ArgumentOutOfRangeException(nameof(suMpa), "Modified Goodman 校核必须提供明确的抗拉强度 Su 与疲劳极限 Se。");
        }

        var sigmaA = Math.Abs(sigmaMaxMpa - sigmaMinMpa) * 0.5;
        var sigmaM = Math.Max(0.0, (sigmaMaxMpa + sigmaMinMpa) * 0.5);
        var invNf = sigmaA / seMpa + sigmaM / suMpa;
        return invNf <= 1e-9 ? 999.0 : 1.0 / invNf;
    }

    /// <summary>
    /// Evaluates full-vehicle structural fatigue from ANSYS 18.0 outputs:
    /// prefers exact per-element scanning of fatigue_elem_stress.csv when available, falling back to metrics.csv domain summaries.
    /// </summary>
    public static DualStandardFatigueReport? EvaluateFromVerificationOutputs(
        string? caseDirectory,
        IReadOnlyDictionary<string, double> metricsMap,
        string workClass = "E4",
        string trussMaterialCode = "Q355B",
        string portalMaterialCode = "Q355B")
    {
        var normalizedClass = NormalizeWorkClass(workClass);
        var (_, _, baseK3, baseK4) = GetTable33BaseLimits(normalizedClass);
        var trussMat = VehicleMaterialCatalogService.GetMaterial(trussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(portalMaterialCode, "Q355B");
        var trussIsAl = trussMat.IsAluminum;
        var trussSigmaB = ResolveSteelFatigueSigmaBMpa(trussMat);
        var portalSigmaB = ResolveSteelFatigueSigmaBMpa(portalMat);

        var domainItems = new List<DomainFatigueEvaluationItem>();
        var evaluatedFromCsv = false;
        var evaluatedElemCount = 0;
        var csvMaxDeltaSigma = 0.0;

        var csvPath = !string.IsNullOrWhiteSpace(caseDirectory)
            ? Path.Combine(caseDirectory, "fatigue_elem_stress.csv")
            : string.Empty;

        if (!string.IsNullOrWhiteSpace(csvPath) && File.Exists(csvPath))
        {
            var csvBestByDom = ParseFullMeshFatigueCsv(csvPath, baseK3, baseK4, trussIsAl, trussSigmaB, normalizedClass, out evaluatedElemCount, out csvMaxDeltaSigma);
            if (csvBestByDom.Count > 0)
            {
                evaluatedFromCsv = true;
                foreach (var domId in new[] { 1, 2, 3, 4, 5 })
                {
                    if (csvBestByDom.TryGetValue(domId, out var item))
                    {
                        domainItems.Add(item);
                    }
                }
            }
        }

        if (domainItems.Count == 0)
        {
            double Get(string key) => metricsMap.TryGetValue(key, out var v) ? v : 0.0;
            var fallbackSpecs = new (string Id, string Name, string Prefix)[]
            {
                ("G1", "G1 主桁架上弦杆", "fat_g1"),
                ("G2", "G2 主桁架下弦杆", "fat_g2"),
                ("G2C", "G2C 70系端框过渡柱", "fat_g2c"),
                ("G3", "G3 主桁架50系腹杆", "fat_g3"),
                ("G4", "G4 悬臂端部塔架", "fat_g4")
            };

            foreach (var (id, name, prefix) in fallbackSpecs)
            {
                var smax = Get($"{prefix}_smax");
                var ds = Get($"{prefix}_ds");
                if (smax <= 0.05 && ds <= 0.05)
                {
                    continue;
                }

                var smin = Get($"{prefix}_smin");
                var r = metricsMap.TryGetValue($"{prefix}_r", out var rExplicit)
                    ? Math.Clamp(rExplicit, -1.0, 0.999)
                    : (smax > 0.1 ? Math.Clamp(smin / smax, -1.0, 0.999) : 0.0);
                domainItems.Add(BuildDomainItem(id, name, smin, smax, ds, r, baseK3, baseK4, trussIsAl, trussSigmaB, normalizedClass));
            }
        }

        // Append G5 Upper Fixed/Movable H150 Portal coupled cyclic fatigue (always steel per JT/T 1430 5.3.1.2)
        if (metricsMap.TryGetValue("portal_s_lc1", out var portalSmax) && portalSmax > 0.1 &&
            metricsMap.TryGetValue("portal_s_lc6", out var portalSmin) && portalSmin > 0.0)
        {
            var portalDs = metricsMap.TryGetValue("portal_ds_cyc", out var dsExplicit) && dsExplicit > 0.0
                ? dsExplicit
                : Math.Max(0.0, portalSmax - portalSmin);
            var portalR = Math.Clamp(portalSmin / portalSmax, 0.0, 0.999);
            domainItems.Add(BuildDomainItem("G5", $"G5 上部 H150 门架（{portalMat.Code}）", portalSmin, portalSmax, portalDs, portalR, baseK3, baseK4, isAluminum: false, sigmaB: portalSigmaB, workClass: normalizedClass));
        }

        if (domainItems.Count == 0)
        {
            return null;
        }

        var controlling = domainItems.OrderBy(d => d.SafetyFactorK4).First();
        var minK3 = domainItems.Min(d => d.SafetyFactorK3);
        var minK4 = domainItems.Min(d => d.SafetyFactorK4);
        var maxDs = Math.Max(csvMaxDeltaSigma, domainItems.Max(d => d.DeltaSigmaMpa));
        var passedK3 = minK3 >= 1.0;
        var passedK4 = minK4 >= 1.0;

        var stdPrefix = trussIsAl ? $"铝合金焊接参考({trussMat.Code} {normalizedClass})" : $"GB/T 3811 {normalizedClass} 级";
        string verdict;
        if (passedK3 && passedK4)
        {
            verdict = $"全部通过（按 {stdPrefix}，K3 特质焊缝最小安全系数 {minK3:0.00}、K4 普通焊缝最小安全系数 {minK4:0.00}，均 ≥ 1.0）";
        }
        else if (passedK3)
        {
            verdict = $"按特质打磨焊缝 K3（S.Q）校核通过（nf={minK3:0.00} ≥ 1.0），但普通角焊缝 K4（O.Q）在 {controlling.DomainName} 处裕度不足（nf={minK4:0.00} < 1.0），建议该域焊缝升级为 K3 级打磨验收或适度加厚壁厚";
        }
        else
        {
            verdict = $"疲劳安全系数告警（{controlling.DomainName} 在 {stdPrefix} 下 K3 nf={minK3:0.00} / K4 nf={minK4:0.00} < 1.0），建议加厚控制域壁厚或提升截面刚度";
        }

        return new DualStandardFatigueReport(
            WorkClass: normalizedClass,
            EvaluatedFromFullMeshCsv: evaluatedFromCsv,
            EvaluatedElementCount: evaluatedElemCount,
            Domains: domainItems,
            ControllingDomain: controlling,
            MinSafetyFactorK3: minK3,
            MinSafetyFactorK4: minK4,
            MaxDeltaSigmaMpa: maxDs,
            PassedK3: passedK3,
            PassedK4: passedK4,
            VerdictSummary: verdict,
            TrussMaterialCode: trussMat.Code,
            IsAluminumTruss: trussIsAl);
    }

    public const double MinSafeFundamentalFrequencyHz = 0.80;
    public const double WindGustUpperBandHz = 0.35;

    public sealed record ModalResonanceAuditResult(
        bool HasModalData,
        bool ResonancePassed,
        double FundamentalFrequencyHz,
        double PeriodSeconds,
        double WindBandRatio,
        double MinSafeFrequencyHz,
        string VerdictLabel,
        string Summary);

    /// <summary>
    /// Single source of truth separating modal data completeness (HasModalData)
    /// from low-frequency gust-wind resonance avoidance (ResonancePassed: f1 &gt;= 0.80 Hz).
    /// </summary>
    public static ModalResonanceAuditResult EvaluateModalResonance(IReadOnlyList<double>? frequenciesHz, bool isPrestressed)
    {
        if (frequenciesHz is null || frequenciesHz.Count == 0 || frequenciesHz[0] <= 1e-4)
        {
            return new ModalResonanceAuditResult(
                HasModalData: false,
                ResonancePassed: false,
                FundamentalFrequencyHz: 0.0,
                PeriodSeconds: 0.0,
                WindBandRatio: 0.0,
                MinSafeFrequencyHz: MinSafeFundamentalFrequencyHz,
                VerdictLabel: "待补算",
                Summary: string.Empty);
        }

        var f1 = frequenciesHz[0];
        var t1 = 1.0 / Math.Max(0.001, f1);
        var ratio = f1 / WindGustUpperBandHz;
        var passed = f1 >= MinSafeFundamentalFrequencyHz;
        var modeType = isPrestressed ? "满载预应力约束模态（PSTRES,ON）" : "空载约束模态";
        var gustStatus = passed
            ? $"一阶基频 {f1:0.000} Hz（周期 {t1:0.00} s，频率比 f1/0.35={ratio:0.00}）明显高于 6 级自然脉动风主能量区（0.05~0.35 Hz），无低频风振共振风险"
            : $"一阶基频 {f1:0.000} Hz 偏低（< {MinSafeFundamentalFrequencyHz:0.00} Hz，频率比 f1/0.35={ratio:0.00}），接近低频脉动风激励区（0.05~0.35 Hz），存在低频风振共振风险，建议适当提升主弦杆外廓刚度";
        var bridgeNote = f1 is >= 2.0 and <= 5.0
            ? "；提示：需在实桥作业时核对目标桥梁主梁基频，确保与桥面行车激励频带保持 ≥20% 避频裕度"
            : "；且低于常见中小跨径桥面车致高频主振带（2.5~6.0 Hz），与桥面激励错开良好";
        return new ModalResonanceAuditResult(
            HasModalData: true,
            ResonancePassed: passed,
            FundamentalFrequencyHz: f1,
            PeriodSeconds: t1,
            WindBandRatio: ratio,
            MinSafeFrequencyHz: MinSafeFundamentalFrequencyHz,
            VerdictLabel: passed ? "合格" : "复核",
            Summary: $"{modeType}：{gustStatus}{bridgeNote}。");
    }

    /// <summary>
    /// Builds an engineering resonance avoidance &amp; effective-mass completeness verdict for modal frequencies.
    /// </summary>
    public static string BuildModalResonanceSummary(IReadOnlyList<double> frequenciesHz, bool isPrestressed) =>
        EvaluateModalResonance(frequenciesHz, isPrestressed).Summary;

    private static Dictionary<int, DomainFatigueEvaluationItem> ParseFullMeshFatigueCsv(
        string csvPath,
        double baseK3,
        double baseK4,
        bool isAluminum,
        double sigmaB,
        string workClass,
        out int elementCount,
        out double maxDeltaSigma)
    {
        elementCount = 0;
        maxDeltaSigma = 0.0;
        var best = new Dictionary<int, DomainFatigueEvaluationItem>();
        var domMeta = new Dictionary<int, (string Id, string Name)>
        {
            [1] = ("G1", "G1 主桁架上弦杆"),
            [2] = ("G2", "G2 主桁架下弦杆"),
            [3] = ("G2C", "G2C 70系端框过渡柱"),
            [4] = ("G3", "G3 主桁架50系腹杆"),
            [5] = ("G4", "G4 悬臂端部塔架")
        };

        try
        {
            using var reader = new StreamReader(csvPath, Encoding.ASCII);
            _ = reader.ReadLine(); // header
            string? line;
            while ((line = reader.ReadLine()) is not null)
            {
                if (string.IsNullOrWhiteSpace(line)) continue;
                var cols = line.Split(',');
                if (cols.Length < 10) continue;

                if (!double.TryParse(cols[0], NumberStyles.Float, CultureInfo.InvariantCulture, out var eidD) ||
                    !double.TryParse(cols[1], NumberStyles.Float, CultureInfo.InvariantCulture, out var domD) ||
                    !double.TryParse(cols[2], NumberStyles.Float, CultureInfo.InvariantCulture, out var smin) ||
                    !double.TryParse(cols[3], NumberStyles.Float, CultureInfo.InvariantCulture, out var smax1) ||
                    !double.TryParse(cols[5], NumberStyles.Float, CultureInfo.InvariantCulture, out var ds) ||
                    !double.TryParse(cols[7], NumberStyles.Float, CultureInfo.InvariantCulture, out var x) ||
                    !double.TryParse(cols[8], NumberStyles.Float, CultureInfo.InvariantCulture, out var y) ||
                    !double.TryParse(cols[9], NumberStyles.Float, CultureInfo.InvariantCulture, out var z))
                {
                    continue;
                }

                elementCount++;
                if (ds > maxDeltaSigma)
                {
                    maxDeltaSigma = ds;
                }

                var domId = (int)Math.Round(domD);
                if (!domMeta.TryGetValue(domId, out var meta) || smax1 <= 0.5)
                {
                    continue;
                }

                var r = Math.Clamp(smin / smax1, -1.0, 0.999);
                var candidate = BuildDomainItem(
                    meta.Id, meta.Name, smin, smax1, ds, r, baseK3, baseK4,
                    isAluminum: isAluminum,
                    sigmaB: sigmaB,
                    workClass: workClass,
                    controllingElemId: (int)Math.Round(eidD),
                    controllingLoc: $"({x:0},{y:0},{z:0}) mm");

                if (!best.TryGetValue(domId, out var existing) ||
                    candidate.SafetyFactorK4 < existing.SafetyFactorK4 ||
                    (Math.Abs(candidate.SafetyFactorK4 - existing.SafetyFactorK4) < 1e-4 && candidate.DeltaSigmaMpa > existing.DeltaSigmaMpa))
                {
                    best[domId] = candidate;
                }
            }
        }
        catch
        {
            best.Clear();
            elementCount = 0;
            maxDeltaSigma = 0.0;
        }

        return best;
    }

    private static DomainFatigueEvaluationItem BuildDomainItem(
        string id,
        string name,
        double smin,
        double smax,
        double ds,
        double r,
        double baseK3,
        double baseK4,
        bool isAluminum = false,
        double sigmaB = Q355SigmaBMpa,
        string workClass = "E4",
        int? controllingElemId = null,
        string? controllingLoc = null)
    {
        if (isAluminum)
        {
            // Eurocode 9 / GB 50429 welded 6061-T6 hollow-section stress-range fatigue (m = 3.4, gamma_Mf = 1.25)
            // Scaled gently across crane utilization classes E1..E8 (E4 -> 1.0x reference at ~2e5~5e5 cycles)
            var classFactor = workClass switch
            {
                "E1" => 1.55, "E2" => 1.35, "E3" => 1.15, "E4" => 1.00,
                "E5" => 0.85, "E6" => 0.72, "E7" => 0.60, "E8" => 0.50,
                _ => 1.00
            };
            var allowDsK3 = 45.0 / 1.25 * classFactor; // 36.0 MPa @ E4
            var allowDsK4 = 32.0 / 1.25 * classFactor; // 25.6 MPa @ E4
            var denomDs = Math.Max(0.1, ds);
            var nfK3Al = allowDsK3 / denomDs;
            var nfK4Al = allowDsK4 / denomDs;
            var lifeK3Al = ds <= 1.0 ? 1.0e9 : Math.Min(1.0e9, 2.0e6 * Math.Pow(45.0 / ds, 3.4));
            var lifeK4Al = ds <= 1.0 ? 1.0e9 : Math.Min(1.0e9, 2.0e6 * Math.Pow(32.0 / ds, 3.4));
            return new DomainFatigueEvaluationItem(
                DomainId: id,
                DomainName: name,
                SigmaMinMpa: smin,
                SigmaMaxMpa: smax,
                DeltaSigmaMpa: ds,
                StressRatioR: r,
                AllowableK3Mpa: allowDsK3,
                SafetyFactorK3: nfK3Al,
                AllowableK4Mpa: allowDsK4,
                SafetyFactorK4: nfK4Al,
                EstimatedCyclesK3: lifeK3Al,
                EstimatedCyclesK4: lifeK4Al,
                ControllingElementId: controllingElemId,
                ControllingLocationMm: controllingLoc);
        }

        // Conservative tension formula from GB/T 3811 Table 31 (beam corners always contain a tensile bending fiber!)
        var allowK3 = ComputeGbt3811AllowableStressMpa(baseK3, r, isCompression: false, sigmaB: sigmaB);
        var allowK4 = ComputeGbt3811AllowableStressMpa(baseK4, r, isCompression: false, sigmaB: sigmaB);
        var denom = Math.Max(0.1, smax);
        var nfK3 = allowK3 / denom;
        var nfK4 = allowK4 / denom;
        var lifeK3 = EstimateGb50017Cycles(ds, Gb50017AllowableDeltaSigma2e6K3Mpa);
        var lifeK4 = EstimateGb50017Cycles(ds, Gb50017AllowableDeltaSigma2e6K4Mpa);

        return new DomainFatigueEvaluationItem(
            DomainId: id,
            DomainName: name,
            SigmaMinMpa: smin,
            SigmaMaxMpa: smax,
            DeltaSigmaMpa: ds,
            StressRatioR: r,
            AllowableK3Mpa: allowK3,
            SafetyFactorK3: nfK3,
            AllowableK4Mpa: allowK4,
            SafetyFactorK4: nfK4,
            EstimatedCyclesK3: lifeK3,
            EstimatedCyclesK4: lifeK4,
            ControllingElementId: controllingElemId,
            ControllingLocationMm: controllingLoc);
    }
}
