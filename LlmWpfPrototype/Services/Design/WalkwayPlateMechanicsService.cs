using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

public sealed record WalkwayPlateEvaluationResult(
    string MaterialCode,
    bool IsAluminum,
    double ElasticModulusMpa,
    double AllowableStressMpa,
    double StandingLoadN,
    decimal PlateMidT,
    decimal PlateIncT,
    decimal PlateKickT,
    double P35EstStressMpa,
    double P35EstWrelMm,
    double P35EtaPct,
    bool P35PassedStrength,
    bool P35ComfortOk,
    double P17EstStressMpa,
    double P17EstWrelMm,
    double P17EtaPct,
    bool P17PassedStrength,
    bool P17ComfortOk,
    decimal MinStrengthSafeMidMm,
    decimal MinStrengthSafeIncMm,
    decimal RecommendedComfortMidMm,
    decimal RecommendedComfortIncMm,
    decimal RecommendedKickMm,
    double KickplateDeltaMassKg,
    bool PassedStrength,
    bool HasComfortAdvisory,
    string StatusBadgeText,
    string DetailSummary)
{
    public string PlateMaterialCode => MaterialCode;
    public double Part35StressMpa => P35EstStressMpa;
    public double Part35RelDeflMm => P35EstWrelMm;
    public double Part17StressMpa => P17EstStressMpa;
    public double Part17RelDeflMm => P17EstWrelMm;
    public double GoverningStressMpa => Math.Max(P35EstStressMpa, P17EstStressMpa);
    public double GoverningRelDeflMm => Math.Max(P35EstWrelMm, P17EstWrelMm);
    public decimal RecommendedMinSafeThicknessMm => Math.Max(MinStrengthSafeMidMm, MinStrengthSafeIncMm);
    public bool StrengthPassed => PassedStrength;
    public bool ComfortDeflPassed => !HasComfortAdvisory && P35ComfortOk && P17ComfortOk;
    public double KickplateMassSavedVs4MmKg => Math.Max(0.0, Math.Round((4.0 - (double)PlateKickT) / 4.0 * 273.7 * (IsAluminum ? 2700.0 / 7850.0 : 1.0), 1));
    public double KickplateApdlMassSavedVs4MmKg => Math.Max(0.0, Math.Round((4.0 - (double)PlateKickT) / 4.0 * 95.44 * (IsAluminum ? 2700.0 / 7850.0 : 1.0), 1));
    public string StrengthVerdict => PassedStrength ? "合格" : "超限";
}

/// <summary>
/// Real-time JT/T 1430 3.5 kN local standing mechanics evaluator &amp; minimum-thickness solver
/// anchored to verified ANSYS 18.0 29-plate SHELL181 baseline runs:
///   - Part-35 Mid Walkway (570 mm worst bay, 4.0 mm Q355B, 3500 N): sigma_0 = 157.37 MPa, w_rel_0 = 8.20 mm
///   - Part-17 Inclined L-Folded Stair Step 6 (4.0 mm Q355B, 3500 N): sigma_0 = 162.56 MPa, w_rel_0 = 6.19 mm
/// Uses thin-plate bending similarity laws (sigma ~ F/t^2, w_rel ~ F/(E*t^3)) for millisecond UI preview,
/// dynamic per-grade guardrails (distinguishing 3003 vs 5052 vs Q235B vs Q355B vs 304/316L),
/// and automatic minimum safe thickness synthesis.
/// </summary>
public static class WalkwayPlateMechanicsService
{
    public const double DefaultStandingLoadN = 3500.0;
    public const double ComfortDeflectionLimitMm = 10.0;

    private const double AnchorThicknessMm = 4.0;
    private const double AnchorElasticModulusMpa = 206000.0;
    private const double AnchorP35StressMpa = 157.94;
    private const double AnchorP35WrelMm = 8.24;
    private const double AnchorP17StressMpa = 162.56;
    private const double AnchorP17WrelMm = 6.18;
    private const double KickplateBaselineSteelMassKg = 273.7;

    /// <summary>
    /// Computes the dynamic minimum safe thickness (rounded up to 0.5 mm commercial plate step)
    /// for a given walkway plate material grade under JT/T 1430 local standing load.
    /// </summary>
    public static decimal ComputeMinSafeLoadBearingThicknessMm(
        EngineeringMaterialSpec plateMaterial,
        double standingLoadN = DefaultStandingLoadN,
        bool includeComfortDeflection = false)
    {
        ArgumentNullException.ThrowIfNull(plateMaterial);
        var loadFactor = Math.Clamp(standingLoadN, 1500.0, 8000.0) / DefaultStandingLoadN;
        var allowable = Math.Max(40.0, plateMaterial.AllowableComboAMpa);
        var governingAnchorStress = Math.Max(AnchorP35StressMpa, AnchorP17StressMpa);

        // sigma = sigma_0 * loadFactor * (4/t)^2 <= allowable  =>  t >= 4 * sqrt(sigma_0 * loadFactor / allowable)
        var tStrength = AnchorThicknessMm * Math.Sqrt(governingAnchorStress * loadFactor / allowable);
        var floorMin = plateMaterial.IsAluminum ? 5.0 : 3.5;
        var required = Math.Max(floorMin, tStrength);

        if (includeComfortDeflection)
        {
            var eRatio = AnchorElasticModulusMpa / Math.Max(40000.0, plateMaterial.ElasticModulusMpa);
            var tComfort = AnchorThicknessMm * Math.Cbrt(AnchorP35WrelMm * loadFactor * eRatio / ComfortDeflectionLimitMm);
            required = Math.Max(required, tComfort);
        }

        // Round up to nearest 0.5 mm standard commercial plate thickness
        var snapped = Math.Ceiling(required * 2.0 - 1e-6) / 2.0;
        return (decimal)Math.Clamp(snapped, floorMin, 8.0);
    }

    public static decimal RecommendThinnestSafeThicknessMm(
        string? plateMaterialCode,
        double standingLoadN = DefaultStandingLoadN,
        bool includeComfortDeflection = false)
    {
        var plateMat = VehicleMaterialCatalogService.GetMaterial(plateMaterialCode, "Q355B");
        return ComputeMinSafeLoadBearingThicknessMm(plateMat, standingLoadN, includeComfortDeflection);
    }

    public static decimal ComputeMinSafeKickplateThicknessMm(EngineeringMaterialSpec plateMaterial)
    {
        ArgumentNullException.ThrowIfNull(plateMaterial);
        return plateMaterial.IsAluminum ? 3.0m : 2.5m;
    }

    public static decimal ComputeRecommendedKickplateThicknessMm(EngineeringMaterialSpec plateMaterial)
    {
        ArgumentNullException.ThrowIfNull(plateMaterial);
        return plateMaterial.IsAluminum ? 3.5m : 3.0m;
    }

    internal static string DescribeBendingPrecheck(string material, decimal mid, decimal inclined, double loadN)
    {
        if (Math.Min(mid, inclined) < 1.5m)
            return "板厚超出局部弯曲预估范围，需重新选取承人区板厚。";
        var check = Evaluate(material, 1, mid, inclined, 0, loadN);
        return $"按 {check.StandingLoadN / 1000:0.##} kN 集中荷载进行局部板弯曲预检，" +
            $"中跨与斜段估算应力分别为 {check.P35EstStressMpa:0.0}、{check.P17EstStressMpa:0.0} MPa，" +
            $"{check.MaterialCode} 许用应力 {check.AllowableStressMpa:0.0} MPa。请结合实际支承间距复核板壳强度与挠度。";
    }

    public static WalkwayPlateEvaluationResult Evaluate(
        string? plateMaterialCode,
        double plateMatRatio,
        decimal plateMidT,
        decimal plateIncT,
        decimal plateKickT,
        double standingLoadN = DefaultStandingLoadN)
    {
        var plateMat = VehicleMaterialCatalogService.GetMaterial(
            string.IsNullOrWhiteSpace(plateMaterialCode)
                ? (plateMatRatio < 0.6 ? "5052-H32" : "Q355B")
                : plateMaterialCode,
            plateMatRatio < 0.6 ? "5052-H32" : "Q355B");

        var effMid = Math.Max(1.5m, plateMidT);
        var effInc = Math.Max(1.5m, plateIncT);
        var effKick = plateKickT > 0m ? Math.Max(1.5m, plateKickT) : effInc;
        var effLoad = Math.Clamp(standingLoadN <= 0.0 ? DefaultStandingLoadN : standingLoadN, 1500.0, 8000.0);
        var loadFactor = effLoad / DefaultStandingLoadN;
        var eRatio = AnchorElasticModulusMpa / Math.Max(40000.0, plateMat.ElasticModulusMpa);
        var allow = Math.Max(40.0, plateMat.AllowableComboAMpa);

        var tMid = (double)effMid;
        var tInc = (double)effInc;
        var p35Stress = AnchorP35StressMpa * loadFactor * Math.Pow(AnchorThicknessMm / tMid, 2);
        var p35Wrel = AnchorP35WrelMm * loadFactor * eRatio * Math.Pow(AnchorThicknessMm / tMid, 3);
        var p35Eta = p35Stress / allow * 100.0;
        var p35Pass = p35Stress <= allow + 0.5;
        var p35Comfort = p35Wrel <= ComfortDeflectionLimitMm + 0.05;

        var p17Stress = AnchorP17StressMpa * loadFactor * Math.Pow(AnchorThicknessMm / tInc, 2);
        var p17Wrel = AnchorP17WrelMm * loadFactor * eRatio * Math.Pow(AnchorThicknessMm / tInc, 3);
        var p17Eta = p17Stress / allow * 100.0;
        var p17Pass = p17Stress <= allow + 0.5;
        var p17Comfort = p17Wrel <= ComfortDeflectionLimitMm + 0.05;

        var minMid = ComputeMinSafeLoadBearingThicknessMm(plateMat, effLoad, includeComfortDeflection: false);
        var minInc = minMid;
        var comfortMid = ComputeMinSafeLoadBearingThicknessMm(plateMat, effLoad, includeComfortDeflection: true);
        var comfortInc = Math.Max(minInc, (decimal)(Math.Ceiling(AnchorThicknessMm * Math.Cbrt(AnchorP17WrelMm * loadFactor * eRatio / ComfortDeflectionLimitMm) * 2.0 - 1e-6) / 2.0));
        comfortInc = Math.Clamp(comfortInc, minInc, 8.0m);
        var recKick = ComputeRecommendedKickplateThicknessMm(plateMat);

        var kickMassCur = KickplateBaselineSteelMassKg * ((double)effKick / AnchorThicknessMm) * plateMat.DensityRatioVsSteel;
        var kickMassRef = KickplateBaselineSteelMassKg * ((double)effInc / AnchorThicknessMm) * plateMat.DensityRatioVsSteel;
        var kickDeltaKg = kickMassCur - kickMassRef;

        var passedStrength = p35Pass && p17Pass;
        var hasComfortAdvisory = passedStrength && (!p35Comfort || !p17Comfort);

        string badge;
        if (!passedStrength)
        {
            badge = $"⚠️ 3.5kN 踩踏超限（{plateMat.Code} 建议 ≥ {minMid:0.#} mm）";
        }
        else if (hasComfortAdvisory)
        {
            badge = $"🟡 强度通过 · 脚感偏软（w={Math.Max(p35Wrel, p17Wrel):0.0} mm > 10 mm）";
        }
        else
        {
            badge = $"✅ 3.5kN 踩踏双达标（η={Math.Max(p35Eta, p17Eta):0}% / w={Math.Max(p35Wrel, p17Wrel):0.0} mm）";
        }

        var kickNote = Math.Abs(kickDeltaKg) >= 1.0
            ? $"；踢脚板 t={effKick:0.#} mm 较随板厚联动{(kickDeltaKg < 0 ? $"省重 {Math.Abs(kickDeltaKg):0.0} kg" : $"增重 {kickDeltaKg:0.0} kg")}"
            : string.Empty;

        var detail =
            $"[{plateMat.Code} · 许用 {allow:0.0} MPa · {effLoad / 1000.0:0.#} kN 踩踏预估] " +
            $"中跨Part-35: {p35Stress:0.0} MPa(η={p35Eta:0}%)/挠度{p35Wrel:0.0}mm；" +
            $"斜梯Part-17: {p17Stress:0.0} MPa(η={p17Eta:0}%)/挠度{p17Wrel:0.0}mm" +
            kickNote +
            (!passedStrength
                ? $"。需加厚至 ≥{minMid:0.#} mm 满足强度！"
                : hasComfortAdvisory
                    ? $"。强度合格，若需更佳脚感建议中跨 ≥{comfortMid:0.#} mm。"
                    : "。强度与脚感舒适度均优良。");

        return new WalkwayPlateEvaluationResult(
            MaterialCode: plateMat.Code,
            IsAluminum: plateMat.IsAluminum,
            ElasticModulusMpa: plateMat.ElasticModulusMpa,
            AllowableStressMpa: allow,
            StandingLoadN: effLoad,
            PlateMidT: effMid,
            PlateIncT: effInc,
            PlateKickT: effKick,
            P35EstStressMpa: Math.Round(p35Stress, 1),
            P35EstWrelMm: Math.Round(p35Wrel, 2),
            P35EtaPct: Math.Round(p35Eta, 1),
            P35PassedStrength: p35Pass,
            P35ComfortOk: p35Comfort,
            P17EstStressMpa: Math.Round(p17Stress, 1),
            P17EstWrelMm: Math.Round(p17Wrel, 2),
            P17EtaPct: Math.Round(p17Eta, 1),
            P17PassedStrength: p17Pass,
            P17ComfortOk: p17Comfort,
            MinStrengthSafeMidMm: minMid,
            MinStrengthSafeIncMm: minInc,
            RecommendedComfortMidMm: comfortMid,
            RecommendedComfortIncMm: comfortInc,
            RecommendedKickMm: recKick,
            KickplateDeltaMassKg: Math.Round(kickDeltaKg, 1),
            PassedStrength: passedStrength,
            HasComfortAdvisory: hasComfortAdvisory,
            StatusBadgeText: badge,
            DetailSummary: detail);
    }

    public static WalkwayPlateEvaluationResult Evaluate(FiveDomainParameterTarget target) =>
        Evaluate(
            target.EffectivePlateMaterialCode,
            target.PlateMatRatio,
            target.PlateMidT,
            target.PlateIncT,
            target.EffectivePlateKickT,
            target.StandingLoadN);

    public static WalkwayPlateEvaluationResult Evaluate(FiveDomainStateRecord state) =>
        Evaluate(
            state.EffectivePlateMaterialCode,
            state.PlateMatRatio,
            state.PlateMidT,
            state.PlateIncT,
            state.EffectivePlateKickT,
            state.StandingLoadN);
}
