using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

public sealed record WholeVehicleSafetyAuditResult(
    double SymRailReactionKn,
    double SymWheelLoadKn,
    double HeavyRailReactionKn,
    double HeavyWheelLoadKn,
    double LightRailReactionKn,
    bool AntiLiftPassed,
    double StabilizingMomentKnm,
    double OverturningMomentCase1Knm,
    double KOverturningCase1,
    double OverturningMomentCase2Knm,
    double KOverturningCase2,
    bool OverturningPassed,
    double RequiredBrakeForceKn,
    double AdhesionCapacityKn,
    bool AntiSlipPassed,
    double LowerChordSlenderness,
    double LowerChordPhi,
    double LowerChordBucklingEtaPct,
    double WebSlenderness,
    double WebPhi,
    double WebBucklingEtaPct,
    bool BucklingPassed,
    bool OverallHardPassed,
    IReadOnlyList<string> HardViolations,
    IReadOnlyList<string> Advisories,
    string CompactSummary,
    string BucklingStandardRef = "GB 50017-2017 附录D c类",
    double LowerChordEqAxialStressMpa = 0.0,
    double WebEqAxialStressMpa = 0.0);

/// <summary>
/// Front-loaded whole-vehicle physics safety audit (GB/T 3811-2008 Table 54/55 + GB 50017-2017 Annex D + GB 50429-2007 Table 5.1.2-2):
///   1. Twin-rail wheel loads &amp; light-rail anti-lift stability (prevents ultra-lightweight aluminum vehicle
///      from lifting off the rear rail under unbalanced heavy cantilever load + strong wind!),
///   2. Overturning stability ratios K_case1 (1.5x unbalanced live) and K_case2 (1.3x live + working wind),
///   3. Horizontal rail wind anti-slip check (Eq. 142-143),
///   4. Compression member overall buckling reduction factor phi (exact GB 50017-2017 Annex D Class c / GB 50429-2007 Class a/b)
///      paired with H_truss=1.60m cantilever equilibrium axial stress lower bound &amp; APDL combined stress envelope.
/// Shared consistently by live ANSYS compliance checks, ReAct reflection, Release Gate 3, and Word reports.
/// </summary>
public static class WholeVehicleSafetyAuditService
{
    public const double RailGaugeM = 4.20;
    public const double CantileverLengthM = VehicleModelBaselineProfile.NominalCantileverMm / 1000.0;
    public const double TrussDepthM = 1.60; // Exact verified APDL main-truss upper/lower chord center height (0..1600 mm)
    public const double WindCentroidHeightM = 2.60;
    public const double WindDragFactorCx = 1.30;
    public const double WindNetAreaM2 = 18.38;

    private const double LowerChordBucklingLengthMm = 1050.0; // welded rigid-node mu=0.80 * 1312 mm
    private const double WebBucklingLengthMm = 1160.0;        // welded rigid-node mu=0.80 * 1450 mm

    public static WholeVehicleSafetyAuditResult Evaluate(
        FiveDomainParameterTarget target,
        double suspendedMassKg,
        double vehicleMassKg,
        double lc2G2StressMpa,
        double lc2G3StressMpa,
        double railGaugeM = RailGaugeM,
        double cantileverLengthM = CantileverLengthM)
    {
        ArgumentNullException.ThrowIfNull(target);
        var effRailGaugeM = railGaugeM > 1.0 ? railGaugeM : RailGaugeM;
        var effCantileverM = cantileverLengthM > 1.0 ? cantileverLengthM : CantileverLengthM;
        var trussMat = VehicleMaterialCatalogService.GetMaterial(target.TrussMaterialCode, "Q355B");
        var effSuspKg = suspendedMassKg > 100.0 ? suspendedMassKg : 5587.65;
        var effVehKg = vehicleMassKg > effSuspKg ? vehicleMassKg : effSuspKg + 498.8;

        var deadSuspKn = effSuspKg * 9.80665 / 1000.0;
        var deadVehKn = effVehKg * 9.80665 / 1000.0;
        var liveTotalKn = target.RatedLiveLoadKg * 9.80665 / 1000.0;
        var liveMidKn = liveTotalKn * 0.5;
        var liveEndKn = liveTotalKn * 0.25;
        var windPa = target.WindPressurePa > 10.0 ? target.WindPressurePa : 125.0;
        var windTotalKn = windPa * WindDragFactorCx * WindNetAreaM2 / 1000.0;

        // 1. Rail reactions & anti-lift check (twin rail carries full vehicle mass: suspended truss + rigidly bolted H150 portal frame)
        var rSymRailKn = (deadVehKn + liveTotalKn) / 2.0;
        var rSymWheelKn = rSymRailKn / 2.0;
        var rHeavyRailKn = (deadVehKn + liveMidKn) / 2.0 + liveEndKn * (effRailGaugeM + effCantileverM) / effRailGaugeM;
        var rLightRailKn = (deadVehKn + liveMidKn) / 2.0 - liveEndKn * effCantileverM / effRailGaugeM;
        var rHeavyWheelKn = rHeavyRailKn / 2.0;
        var antiLiftPassed = rLightRailKn > 0.5;

        // 2. GB/T 3811 Table 54 overturning stability (stabilizing moment from full vehicle deadweight riding on twin rails)
        var mStabKnm = deadVehKn * (effRailGaugeM / 2.0);
        var mOvCase1 = 1.5 * liveEndKn * effCantileverM;
        var kCase1 = mOvCase1 > 0.01 ? mStabKnm / mOvCase1 : 99.0;
        var mOvCase2 = 1.3 * liveEndKn * effCantileverM + windTotalKn * WindCentroidHeightM;
        var kCase2 = mOvCase2 > 0.01 ? mStabKnm / mOvCase2 : 99.0;
        var overturningPassed = kCase1 > 1.0 && kCase2 > 1.0;

        // 3. Wind anti-slip check (GB/T 3811 Eq. 142-143)
        var pFrictionKn = 0.006 * (deadVehKn + liveTotalKn);
        var pBrakeReqKn = Math.Max(0.0, 1.1 * windTotalKn - pFrictionKn);
        var pAdhesionCapKn = 0.14 * (0.5 * deadVehKn);
        var antiSlipPassed = pAdhesionCapKn >= pBrakeReqKn;

        // 4. Compression member overall buckling stability phi (exact GB 50017-2017 Annex D Class c / GB 50429-2007 Class a/b)
        //    Coupled with first-principles H_truss=1.60m cantilever equilibrium axial force & APDL BEAM188 stress envelope.
        var effYieldForBuckling = trussMat.IsAluminum && trussMat.WeldedHazStrengthMpa > 30.0
            ? trussMat.WeldedHazStrengthMpa
            : trussMat.YieldStrengthMpa;
        var isStrongHardeningAl = trussMat.IsAluminum &&
            (trussMat.Code.StartsWith("50", StringComparison.OrdinalIgnoreCase) ||
             trussMat.Code.StartsWith("30", StringComparison.OrdinalIgnoreCase));
        var bucklingStdRef = trussMat.IsAluminum
            ? (isStrongHardeningAl ? "GB 50429-2007 表5.1.2-2 b类(强硬化铝)" : "GB 50429-2007 表5.1.2-2 a类(弱硬化铝)")
            : "GB 50017-2017 附录D c类(冷弯焊接方矩管)";

        // Cantilever root statics (twin trusses, H_truss=1.60 m, cantilever self-weight share 0.35 + end live load)
        var cantileverRootMomentKnm = 0.35 * deadSuspKn * (effCantileverM * 0.5) + liveEndKn * effCantileverM;
        var cantileverRootShearKn = 0.35 * deadSuspKn + liveEndKn;
        var nG2EqKn = cantileverRootMomentKnm / (2.0 * TrussDepthM);
        var nG3EqKn = cantileverRootShearKn / (2.0 * 0.70710678); // diagonal inclination ~45 deg

        var g2Calc = SectionMechanicsCalculator.CalculateRectangularTube(target.LowerB, target.LowerH, target.LowerT);
        var g2AreaMm2 = g2Calc.IsGeometryValid && g2Calc.AreaMm2 > 0m ? (double)g2Calc.AreaMm2 : 1236.0;
        var g2RMin = g2Calc.IsGeometryValid && g2Calc.AreaMm2 > 0m
            ? Math.Sqrt((double)(Math.Min(g2Calc.IxMm4, g2Calc.IyMm4) / g2Calc.AreaMm2))
            : 25.0;
        var lambdaG2 = LowerChordBucklingLengthMm / Math.Max(5.0, g2RMin);
        var phiG2 = ComputeColumnStabilityFactorPhi(lambdaG2, trussMat.ElasticModulusMpa, effYieldForBuckling, trussMat.IsAluminum, isStrongHardeningAl);
        var g2EqAxialMpa = (nG2EqKn * 1000.0) / g2AreaMm2;
        var g2CompNominal = Math.Max(g2EqAxialMpa, lc2G2StressMpa * 0.65);
        var g2BucklingAllow = Math.Max(10.0, phiG2 * trussMat.AllowableComboBMpa);
        var g2BucklingEta = g2CompNominal > 0.0 ? g2CompNominal / g2BucklingAllow * 100.0 : 0.0;

        var g3Calc = SectionMechanicsCalculator.CalculateRectangularTube(50m, 50m, target.WebT);
        var g3AreaMm2 = g3Calc.IsGeometryValid && g3Calc.AreaMm2 > 0m ? (double)g3Calc.AreaMm2 : 836.0;
        var g3RMin = g3Calc.IsGeometryValid && g3Calc.AreaMm2 > 0m
            ? Math.Sqrt((double)(Math.Min(g3Calc.IxMm4, g3Calc.IyMm4) / g3Calc.AreaMm2))
            : 18.0;
        var lambdaG3 = WebBucklingLengthMm / Math.Max(5.0, g3RMin);
        var phiG3 = ComputeColumnStabilityFactorPhi(lambdaG3, trussMat.ElasticModulusMpa, effYieldForBuckling, trussMat.IsAluminum, isStrongHardeningAl);
        var g3EqAxialMpa = (nG3EqKn * 1000.0) / g3AreaMm2;
        var g3CompNominal = Math.Max(g3EqAxialMpa, lc2G3StressMpa * 0.55);
        var g3BucklingAllow = Math.Max(10.0, phiG3 * trussMat.AllowableComboBMpa);
        var g3BucklingEta = g3CompNominal > 0.0 ? g3CompNominal / g3BucklingAllow * 100.0 : 0.0;

        var bucklingPassed = g2BucklingEta <= 100.0 && g3BucklingEta <= 100.0;

        var violations = new List<string>();
        var advisories = new List<string>();

        if (!antiLiftPassed)
        {
            violations.Add($"轨道防抬轮失稳：单侧偏载下轻载侧轨道支反力 R_min = {rLightRailKn:0.00} kN ≤ 0（自重过轻导致轻载轮脱轨抬轮风险，需降低偏载或增设防倾覆反扣钩/配重）。");
        }
        if (!overturningPassed)
        {
            violations.Add($"整机抗倾覆稳定比不足（GB/T 3811 表 54 要求 > 1.0）：工况Ⅰ K₁ = {kCase1:0.00}，工况Ⅱ（含 {windPa:0} Pa 工作风）K₂ = {kCase2:0.00}。");
        }
        else if (kCase2 < 1.25)
        {
            advisories.Add($"抗倾覆安全裕度偏紧（工况Ⅱ K₂ = {kCase2:0.00} < 1.25，轻量化铝车在高载/大风工况建议增设轨道防倾覆反扣轮）。");
        }
        if (!antiSlipPassed)
        {
            advisories.Add($"工作态轮轨抗风防滑黏着力不足（需制动力 {pBrakeReqKn:0.00} kN > 轮轨黏着上限 {pAdhesionCapKn:0.00} kN），高风速作业须同步投入夹轨器或双侧驱动制动。");
        }
        if (!bucklingPassed)
        {
            if (g2BucklingEta > 100.0)
            {
                violations.Add($"G2 受压下弦杆整体屈曲稳定超限（λ={lambdaG2:0.0}，φ={phiG2:0.000}，折减后利用比 {g2BucklingEta:0.0}% > 100%）。");
            }
            if (g3BucklingEta > 100.0)
            {
                violations.Add($"G3 50系受压腹杆整体屈曲稳定超限（λ={lambdaG3:0.0}，φ={phiG3:0.000}，折减后利用比 {g3BucklingEta:0.0}% > 100%）。");
            }
        }

        var overallHardPassed = antiLiftPassed && overturningPassed && bucklingPassed;
        var summary =
            $"抗倾覆 K₁={kCase1:0.00}/K₂={kCase2:0.00}（轻载轨 R_min={rLightRailKn:0.0} kN{(antiLiftPassed ? " 无抬轮" : " ⚠️抬轮风险")}），" +
            $"压杆稳定 G2(φ={phiG2:0.00},η={g2BucklingEta:0}%)/G3(φ={phiG3:0.00},η={g3BucklingEta:0}%)，" +
            $"防滑黏着 {(antiSlipPassed ? "充足" : "偏紧需夹轨器")}";

        return new WholeVehicleSafetyAuditResult(
            SymRailReactionKn: Math.Round(rSymRailKn, 2),
            SymWheelLoadKn: Math.Round(rSymWheelKn, 2),
            HeavyRailReactionKn: Math.Round(rHeavyRailKn, 2),
            HeavyWheelLoadKn: Math.Round(rHeavyWheelKn, 2),
            LightRailReactionKn: Math.Round(rLightRailKn, 2),
            AntiLiftPassed: antiLiftPassed,
            StabilizingMomentKnm: Math.Round(mStabKnm, 2),
            OverturningMomentCase1Knm: Math.Round(mOvCase1, 2),
            KOverturningCase1: Math.Round(kCase1, 2),
            OverturningMomentCase2Knm: Math.Round(mOvCase2, 2),
            KOverturningCase2: Math.Round(kCase2, 2),
            OverturningPassed: overturningPassed,
            RequiredBrakeForceKn: Math.Round(pBrakeReqKn, 2),
            AdhesionCapacityKn: Math.Round(pAdhesionCapKn, 2),
            AntiSlipPassed: antiSlipPassed,
            LowerChordSlenderness: Math.Round(lambdaG2, 1),
            LowerChordPhi: Math.Round(phiG2, 3),
            LowerChordBucklingEtaPct: Math.Round(g2BucklingEta, 1),
            WebSlenderness: Math.Round(lambdaG3, 1),
            WebPhi: Math.Round(phiG3, 3),
            WebBucklingEtaPct: Math.Round(g3BucklingEta, 1),
            BucklingPassed: bucklingPassed,
            OverallHardPassed: overallHardPassed,
            HardViolations: violations,
            Advisories: advisories,
            CompactSummary: summary,
            BucklingStandardRef: bucklingStdRef,
            LowerChordEqAxialStressMpa: Math.Round(g2EqAxialMpa, 2),
            WebEqAxialStressMpa: Math.Round(g3EqAxialMpa, 2));
    }

    /// <summary>
    /// Exact Chinese National Standard column overall buckling stability factor phi:
    ///   - Steel welded cold-formed hollow tubes: GB 50017-2017 Annex D Table D.0.1 Class c
    ///     (lambda_n &lt;= 0.215: 1 - 0.730*lambda_n^2;
    ///      0.215 &lt; lambda_n &lt;= 1.05: alpha2=0.906, alpha3=0.595;
    ///      lambda_n &gt; 1.05: alpha2=1.216, alpha3=0.302)
    ///   - Extruded aluminum hollow tubes: GB 50429-2007 Section 5.1.2 / Table 5.1.2-2 &amp; Annex B
    ///     (Class a weak-hardening 6061-T6/6082-T6: alpha=0.20, lambda_0=0.15;
    ///      Class b strong-hardening 5083/5052: alpha=0.32, lambda_0=0.00)
    /// </summary>
    public static double ComputeColumnStabilityFactorPhi(
        double slendernessLambda,
        double elasticModulusMpa,
        double yieldMpa,
        bool isAluminum,
        bool isStrongHardeningAl = false)
    {
        var effE = Math.Max(40000.0, elasticModulusMpa);
        var effFy = Math.Max(60.0, yieldMpa);
        var lambdaN = (slendernessLambda / Math.PI) * Math.Sqrt(effFy / effE);
        if (lambdaN <= 1e-6)
        {
            return 1.0;
        }

        if (isAluminum)
        {
            var alpha = isStrongHardeningAl ? 0.32 : 0.20;
            var lambda0 = isStrongHardeningAl ? 0.00 : 0.15;
            if (lambdaN <= lambda0)
            {
                return 1.0;
            }
            var eta0 = alpha * (lambdaN - lambda0);
            var sum = 1.0 + eta0 + lambdaN * lambdaN;
            var disc = Math.Max(0.0, sum * sum - 4.0 * lambdaN * lambdaN);
            var phiAl = (sum - Math.Sqrt(disc)) / (2.0 * lambdaN * lambdaN);
            return Math.Clamp(phiAl, 0.10, 1.0);
        }

        // GB 50017-2017 Annex D Class c (cold-formed welded hollow rectangular/square tubes)
        if (lambdaN <= 0.215)
        {
            return Math.Clamp(1.0 - 0.730 * lambdaN * lambdaN, 0.10, 1.0);
        }

        var alpha2 = lambdaN <= 1.05 ? 0.906 : 1.216;
        var alpha3 = lambdaN <= 1.05 ? 0.595 : 0.302;
        var term = alpha2 + alpha3 * lambdaN + lambdaN * lambdaN;
        var discSteel = Math.Max(0.0, term * term - 4.0 * lambdaN * lambdaN);
        var phiSteel = (term - Math.Sqrt(discSteel)) / (2.0 * lambdaN * lambdaN);
        return Math.Clamp(phiSteel, 0.10, 1.0);
    }
}
