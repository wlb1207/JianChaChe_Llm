using System.Text;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Database;

namespace LlmWpfPrototype.Services.Design;

public sealed record FiveDomainSurrogatePrediction(
    FiveDomainParameterTarget Target,
    double MassTotalKg,
    double MassTrussAndGuardKg,
    double MassPlateKg,
    double MassPortalKg,
    double MassGuardrailKg,
    double MassVehicleKg,
    double DeltaMassKg,
    double DeltaMassPct,
    double Lc1StressMpa,
    double Lc1EtaPct,
    double Lc1DeflectionMm,
    double Lc2StressMpa,
    double Lc2EtaPct,
    double Lc2DeflectionMm,
    double Lc2WindSwayMm,
    double Lc4StressMpa,
    double Lc4EtaPct,
    double Lc5LiveDeflectionMm,
    double ModalF1Hz,
    WalkwayPlateEvaluationResult WalkwayEvaluation,
    WholeVehicleSafetyAuditResult SafetyAudit,
    VehicleCostEstimateResult CostEstimate,
    bool AllCompliant,
    string NonComplianceSummary,
    bool PassesSurrogateConfidenceMargin = true,
    string SurrogateMarginNote = "裕度充足",
    double Lc2StressStdMpa = 0.0,
    double Lc2DeflStdMm = 0.0,
    double MassStdKg = 0.0,
    double ModalF1StdHz = 0.0,
    double Lc2StressUcb95Mpa = 0.0,
    double Lc2DeflUcb95Mm = 0.0,
    double ChanceConstrainedPassProbPct = double.NaN,
    string SurrogateBackend = "Physics-Steiner",
    bool HasStatisticalUq = false);

/// <summary>
/// Physics-grounded 8-domain Steiner spatial-truss + Physics-Informed Gaussian Process (PI-GP) residual surrogate
/// for JC-GD-NG bridge inspection vehicles.
/// Enables real-time multi-objective Pareto exploration with analytical 95% chance-constrained confidence bounds
/// across arbitrary materials (Steel / Aluminum / Stainless), live loads (800..4000 kg), wind grades (6..8),
/// V5 strong-axis rectangular sections (60..100 mm), 3-zone walkway plates, and GB/T 6728 standard snapping.
/// </summary>
public static class FiveDomainSurrogateModelService
{
    private const double BaselineMassKg = 5587.65;
    private const double BaselineIx70x5Cm4 = 87.363;

    // GB/T 6728-2025 standard hollow sections within the zero-interference [60, 100] mm chord envelope (B <= H for strong axis)
    private static readonly (decimal B, decimal H)[] StandardChordEnvelopes =
    [
        (60m, 60m),
        (60m, 80m),
        (70m, 70m),
        (60m, 100m),
        (75m, 75m),
        (80m, 80m),
        (80m, 100m),
        (90m, 90m),
        (100m, 100m)
    ];

    public static FiveDomainSurrogatePrediction Predict(
        FiveDomainParameterTarget target,
        CorrosionEnvironmentLevel corrosion = CorrosionEnvironmentLevel.Moderate,
        IReadOnlyList<FiveDomainSimulationRecord>? historicalRecords = null,
        EngineeringDatabaseService? experienceDb = null,
        bool useExperienceDb = true)
    {
        var trussMat = VehicleMaterialCatalogService.GetMaterial(target.TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(target.PortalMaterialCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(
            string.IsNullOrWhiteSpace(target.GuardrailMaterialCode) ? trussMat.Code : target.GuardrailMaterialCode,
            trussMat.Code);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(
            target.EffectivePlateMaterialCode,
            target.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var plateRatio = !string.IsNullOrWhiteSpace(target.PlateMaterialCode)
            ? plateMat.DensityRatioVsSteel
            : target.PlateMatRatio;
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            trussMat.Code, portalMat.Code, guardMat.Code, plateMat.Code);

        // 1-3. Exact first-principles Steiner spatial-truss mechanics prior (single source of truth shared with PI-GP)
        var prior = PhysicsInformedGaussianProcessService.ComputeSteinerPhysicsPrior(target);
        var massTrussAndGuard = prior.MassTrussAndGuardKg;
        var massPlate = prior.MassPlateKg;
        var massPortal = prior.MassPortalKg;
        var mGuard = prior.MassGuardrailKg;
        var flangeDelta = prior.FlangeDeltaKg;
        var massTotal = prior.MassTotalKg;
        var deltaMass = massTotal - BaselineMassKg;
        var deltaMassPct = deltaMass / BaselineMassKg * 100.0;
        var massVehicle = prior.MassVehicleKg;

        var lc1Stress = prior.Lc1StressMpa;
        var lc2Stress = prior.Lc2StressMpa;
        var lc4Stress = prior.Lc4StressMpa;
        var lc1Defl = prior.Lc1DeflectionMm;
        var lc2Defl = prior.Lc2DeflectionMm;
        var lc2Sway = prior.Lc2WindSwayMm;
        var lc5Defl = prior.Lc5LiveDeflectionMm;
        var modalF1 = prior.ModalF1Hz;

        var secUp = GbT6728SectionCatalogService.Evaluate(target.UpperB, target.UpperH, target.UpperT);
        var secLo = GbT6728SectionCatalogService.Evaluate(target.LowerB, target.LowerH, target.LowerT);
        var rIx = 0.5 * (Math.Max(15.0, (double)secUp.RoundedIxCm4) / BaselineIx70x5Cm4 +
                         Math.Max(15.0, (double)secLo.RoundedIxCm4) / BaselineIx70x5Cm4);

        // Loop 2 (Upgraded — Thesis Section 3.5):
        // Primary backend: Physics-Informed Gray-Box Composite Universal Kriging GP (PI-GP) over SQLite FEA DB,
        // yielding analytical posterior mean + uncertainty sigma + 95% chance-constrained UCB/LCB.
        // Fallback when DB has < 4 samples: IDW local residual calibration -> single-anchor historical calibration.
        PiGpPredictionResult? gpResult = null;
        var calibratedByDb = false;
        var surrogateBackend = "Physics-Steiner";
        if (useExperienceDb)
        {
            var db = experienceDb ?? EngineeringDatabaseService.AmbientOverrideForTests;
            if (db is null)
            {
                try
                {
                    if (System.IO.File.Exists(EngineeringDatabaseService.ResolveDefaultDatabasePath()))
                    {
                        db = EngineeringDatabaseService.Default;
                    }
                }
                catch
                {
                    db = null;
                }
            }

            if (db is not null)
            {
                gpResult = PhysicsInformedGaussianProcessService.TryPredict(target, db, prior);
                if (gpResult is not null)
                {
                    massTotal = gpResult.Mass.PosteriorMean;
                    deltaMass = massTotal - BaselineMassKg;
                    deltaMassPct = deltaMass / BaselineMassKg * 100.0;
                    massVehicle = massTotal + massPortal + flangeDelta;

                    var sRatio = Math.Clamp(gpResult.Lc2Stress.PosteriorMean / Math.Max(1.0, prior.Lc2StressMpa), 0.50, 2.00);
                    var dRatio = Math.Clamp(gpResult.Lc2Deflection.PosteriorMean / Math.Max(0.5, prior.Lc2DeflectionMm), 0.50, 2.00);
                    lc2Stress = gpResult.Lc2Stress.PosteriorMean;
                    lc1Stress = prior.Lc1StressMpa * sRatio;
                    lc4Stress = prior.Lc4StressMpa * sRatio;
                    lc2Defl = gpResult.Lc2Deflection.PosteriorMean;
                    lc1Defl = prior.Lc1DeflectionMm * dRatio;
                    lc5Defl = gpResult.Lc5LiveDeflection.PosteriorMean;
                    modalF1 = gpResult.ModalF1.PosteriorMean;

                    calibratedByDb = true;
                    surrogateBackend = gpResult.IsPure4DGoldenPool
                        ? $"PI-GP (N={gpResult.TrainingSampleCount}, Pure4D)"
                        : $"PI-GP (N={gpResult.TrainingSampleCount})";
                }
                else
                {
                    try
                    {
                        var candidates = db.QuerySamplesForIdwCalibration(trussMat.Code, maxCandidates: 50);
                        if (candidates.Count > 0)
                        {
                            var scored = new List<(FeaSampleRecord Sample, double DistSq)>(candidates.Count);
                            var qWind = target.WindPressurePa <= 0 ? 125.0 : target.WindPressurePa;
                            foreach (var c in candidates)
                            {
                                var cUp = GbT6728SectionCatalogService.Evaluate(c.UpperB, c.UpperH, c.UpperT);
                                var cLo = GbT6728SectionCatalogService.Evaluate(c.LowerB, c.LowerH, c.LowerT);
                                var cRIx = 0.5 * (Math.Max(15.0, (double)cUp.RoundedIxCm4) / BaselineIx70x5Cm4 +
                                                  Math.Max(15.0, (double)cLo.RoundedIxCm4) / BaselineIx70x5Cm4);
                                var dIx = Math.Log(Math.Max(0.2, cRIx) / Math.Max(0.2, rIx));
                                var dWeb = ((double)c.WebT - (double)target.WebT) / 2.0;
                                var dLoad = (c.RatedLiveLoadKg - target.RatedLiveLoadKg) / 1000.0;
                                var dWind = ((c.WindPressurePa <= 0 ? 125.0 : c.WindPressurePa) - qWind) / 120.0;
                                var dMat = string.Equals(c.TrussMaterialCode, trussMat.Code, StringComparison.OrdinalIgnoreCase) ? 0.0 : 0.7;

                                var distSq = 2.5 * dIx * dIx + 1.8 * dWeb * dWeb + 1.4 * dLoad * dLoad + 1.4 * dWind * dWind + 1.5 * dMat * dMat;
                                if (distSq <= 4.0)
                                {
                                    scored.Add((c, distSq));
                                }
                            }

                            if (scored.Count > 0)
                            {
                                var topNeighbors = scored.OrderBy(x => x.DistSq).Take(5).ToArray();
                                double sumW = 0.0, sumSBias = 0.0, sumDBias = 0.0, sumMBias = 0.0;
                                foreach (var (s, distSq) in topNeighbors)
                                {
                                    var basePred = PredictUncalibratedCore(s.ToParameterTarget());
                                    if (basePred.Lc2Stress <= 5.0 || basePred.Lc2Defl <= 1.0 || basePred.MassTotal <= 500.0)
                                    {
                                        continue;
                                    }

                                    var w = 1.0 / (distSq + 0.04);
                                    var sRatio = Math.Clamp(s.Lc2StressMpa / basePred.Lc2Stress, 0.72, 1.38);
                                    var dRatio = Math.Clamp(s.Lc2DeflectionMm / basePred.Lc2Defl, 0.72, 1.38);
                                    var mRatio = Math.Clamp(s.MassTotalKg / basePred.MassTotal, 0.85, 1.15);

                                    sumW += w;
                                    sumSBias += w * sRatio;
                                    sumDBias += w * dRatio;
                                    sumMBias += w * mRatio;
                                }

                                if (sumW > 1e-6)
                                {
                                    var confidence = sumW / (sumW + 0.35);
                                    var sBias = 1.0 + confidence * (sumSBias / sumW - 1.0);
                                    var dBias = 1.0 + confidence * (sumDBias / sumW - 1.0);
                                    var mBias = 1.0 + confidence * (sumMBias / sumW - 1.0);

                                    lc1Stress *= sBias;
                                    lc2Stress *= sBias;
                                    lc4Stress *= sBias;
                                    lc1Defl *= dBias;
                                    lc2Defl *= dBias;
                                    lc5Defl *= dBias;
                                    massTotal *= mBias;
                                    deltaMass = massTotal - BaselineMassKg;
                                    deltaMassPct = deltaMass / BaselineMassKg * 100.0;
                                    massVehicle = massTotal + massPortal + flangeDelta;
                                    calibratedByDb = true;
                                    surrogateBackend = "Physics+IDW";
                                }
                            }
                        }
                    }
                    catch
                    {
                        calibratedByDb = false;
                    }
                }
            }
        }

        if (!calibratedByDb && historicalRecords is { Count: > 0 })
        {
            var anchor = historicalRecords
                .Where(r => r.Succeeded && r.MassTotalKg > 500 &&
                            string.Equals(r.Parameters.TrussMaterialCode, trussMat.Code, StringComparison.OrdinalIgnoreCase))
                .LastOrDefault();
            if (anchor is not null)
            {
                var anchorPred = PredictUncalibratedCore(anchor.Parameters.ToParameterTarget());
                if (anchorPred.Lc2Stress > 5.0 && anchorPred.Lc2Defl > 1.0)
                {
                    var sBias = Math.Clamp(anchor.Lc2StressMpa / anchorPred.Lc2Stress, 0.78, 1.32);
                    var dBias = Math.Clamp(anchor.Lc2DeflectionMm / anchorPred.Lc2Defl, 0.78, 1.32);
                    lc1Stress *= sBias;
                    lc2Stress *= sBias;
                    lc4Stress *= sBias;
                    lc1Defl *= dBias;
                    lc2Defl *= dBias;
                    lc5Defl *= dBias;
                    surrogateBackend = "Physics+Anchor";
                }
            }
        }

        var lc1Eta = lc1Stress / Math.Max(1.0, trussMat.AllowableComboAMpa) * 100.0;
        var lc2Eta = lc2Stress / Math.Max(1.0, trussMat.AllowableComboBMpa) * 100.0;
        var lc4Eta = lc4Stress / Math.Max(1.0, trussMat.AllowableComboCMpa) * 100.0;

        // 4. Walkway 3.5 kN standing check, Whole-Vehicle Safety Audit & Cost Estimate
        var walkwayEval = WalkwayPlateMechanicsService.Evaluate(target);
        var safetyAudit = WholeVehicleSafetyAuditService.Evaluate(
            target,
            suspendedMassKg: massTotal,
            vehicleMassKg: massVehicle,
            lc2G2StressMpa: lc2Stress * 0.72,
            lc2G3StressMpa: lc2Stress);
        var cost = VehicleMaterialCatalogService.EstimateVehicleCost(
            target,
            massSteelInclGuardKg: massTrussAndGuard,
            massGuardrailKg: mGuard,
            massPlateKg: massPlate,
            massPortalKg: massPortal,
            massTotalSuspendedKg: massTotal);

        var fails = new List<string>();
        var guard = LlmDesignAgentService.ValidateParametersAgainstGuardrails(target, corrosion);
        if (!guard.Passed) fails.Add("护栏越界");
        if (lc1Stress > trussMat.AllowableComboAMpa) fails.Add($"LC1超限({lc1Stress:0.0}>{trussMat.AllowableComboAMpa:0.0})");
        if (lc2Stress > trussMat.AllowableComboBMpa) fails.Add($"LC2超限({lc2Stress:0.0}>{trussMat.AllowableComboBMpa:0.0})");
        if (lc4Stress > trussMat.AllowableComboCMpa) fails.Add($"LC4超限({lc4Stress:0.0}>{trussMat.AllowableComboCMpa:0.0})");
        if (lc2Defl > matVal.CantileverTotalDeflectionLimitMm) fails.Add($"LC2挠度超限({lc2Defl:0.0}>{matVal.CantileverTotalDeflectionLimitMm:0.0})");
        if (lc5Defl > matVal.CantileverLiveDeflectionLimitMm) fails.Add($"LC5活载挠度超限({lc5Defl:0.0}>{matVal.CantileverLiveDeflectionLimitMm:0.0})");
        if (!walkwayEval.StrengthPassed) fails.Add($"走道踩踏超限({walkwayEval.GoverningStressMpa:0.0}>{walkwayEval.AllowableStressMpa:0.0})");
        if (!safetyAudit.OverallHardPassed) fails.Add("倾覆/屈曲不通过");
        if (modalF1 < 1.0) fails.Add($"一阶频率偏低({modalF1:0.00}Hz)");

        // Chance-Constrained Confidence Verification (Thesis Section 3.5):
        // When PI-GP is active, checks BOTH analytical 95% one-sided UCB/LCB chance constraints
        // (P(y <= y_allow) >= 95%) AND minimum engineering fabrication/CAD buffer (<=94% stress, <=91% deflection).
        const double StressConfidenceFactor = 0.94;
        const double DeflectionConfidenceFactor = 0.91;
        var marginWarnings = new List<string>();
        var hasStatisticalUq = gpResult is not null;
        var lc2StressStd = gpResult?.Lc2Stress.PosteriorStd ?? 0.0;
        var lc2DeflStd = gpResult?.Lc2Deflection.PosteriorStd ?? 0.0;
        var massStd = gpResult?.Mass.PosteriorStd ?? 0.0;
        var modalF1Std = gpResult?.ModalF1.PosteriorStd ?? 0.0;
        var lc2StressUcb95 = gpResult?.Lc2Stress.Ucb95 ?? 0.0;
        var lc2DeflUcb95 = gpResult?.Lc2Deflection.Ucb95 ?? 0.0;
        var passProbPct = gpResult is not null ? Math.Round(gpResult.JointFeasibilityProb * 100.0, 1) : double.NaN;

        if (gpResult is not null)
        {
            if (gpResult.Lc2Stress.Ucb95 > trussMat.AllowableComboBMpa)
                marginWarnings.Add($"PI-GP 95%应力上界超限({gpResult.Lc2Stress.Ucb95:0.0}>{trussMat.AllowableComboBMpa:0.0}MPa)");
            if (gpResult.Lc2Deflection.Ucb95 > matVal.CantileverTotalDeflectionLimitMm)
                marginWarnings.Add($"PI-GP 95%挠度上界超限({gpResult.Lc2Deflection.Ucb95:0.00}>{matVal.CantileverTotalDeflectionLimitMm:0.0}mm)");
            if (gpResult.Lc5LiveDeflection.Ucb95 > matVal.CantileverLiveDeflectionLimitMm)
                marginWarnings.Add($"PI-GP 95%活载挠度上界超限({gpResult.Lc5LiveDeflection.Ucb95:0.00}>{matVal.CantileverLiveDeflectionLimitMm:0.00}mm)");
            if (gpResult.ModalF1.Lcb95 < 1.0)
                marginWarnings.Add($"PI-GP 95%基频下界偏低({gpResult.ModalF1.Lcb95:0.00}Hz)");
        }

        if (lc1Stress > trussMat.AllowableComboAMpa * StressConfidenceFactor) marginWarnings.Add("LC1应力临近限值");
        if (lc2Stress > trussMat.AllowableComboBMpa * StressConfidenceFactor) marginWarnings.Add("LC2应力临近限值");
        if (lc4Stress > trussMat.AllowableComboCMpa * StressConfidenceFactor) marginWarnings.Add("LC4应力临近限值");
        if (lc2Defl > matVal.CantileverTotalDeflectionLimitMm * DeflectionConfidenceFactor) marginWarnings.Add($"LC2挠度逼近限值({lc2Defl:0.0}/{matVal.CantileverTotalDeflectionLimitMm:0.0}mm)");
        if (lc5Defl > matVal.CantileverLiveDeflectionLimitMm * DeflectionConfidenceFactor) marginWarnings.Add($"LC5挠度逼近限值({lc5Defl:0.0}/{matVal.CantileverLiveDeflectionLimitMm:0.0}mm)");
        if (safetyAudit.KOverturningCase2 < 1.25) marginWarnings.Add($"抗倾覆裕度偏紧(K2={safetyAudit.KOverturningCase2:0.00})");

        var passesConfidenceMargin = fails.Count == 0 && marginWarnings.Count == 0;
        var marginNote = fails.Count > 0
            ? "存在硬指标超限"
            : (marginWarnings.Count == 0
                ? (hasStatisticalUq
                    ? $"PI-GP 95% 机会约束通过（四项边际概率独立近似乘积 P={passProbPct:0.0}%，LC2≤{lc2DeflUcb95:0.00}mm，σ=±{lc2DeflStd:0.00}mm）"
                    : "物理预估通过，概率未计算（未启用 PI-GP 统计底座，已按 6%/9% 确定性裕度初筛）")
                : string.Join("；", marginWarnings));

        return new FiveDomainSurrogatePrediction(
            Target: target,
            MassTotalKg: Math.Round(massTotal, 1),
            MassTrussAndGuardKg: Math.Round(massTrussAndGuard, 1),
            MassPlateKg: Math.Round(massPlate, 1),
            MassPortalKg: Math.Round(massPortal, 1),
            MassGuardrailKg: Math.Round(mGuard, 1),
            MassVehicleKg: Math.Round(massVehicle, 1),
            DeltaMassKg: Math.Round(deltaMass, 1),
            DeltaMassPct: Math.Round(deltaMassPct, 2),
            Lc1StressMpa: Math.Round(lc1Stress, 1),
            Lc1EtaPct: Math.Round(lc1Eta, 1),
            Lc1DeflectionMm: Math.Round(lc1Defl, 2),
            Lc2StressMpa: Math.Round(lc2Stress, 1),
            Lc2EtaPct: Math.Round(lc2Eta, 1),
            Lc2DeflectionMm: Math.Round(lc2Defl, 2),
            Lc2WindSwayMm: Math.Round(lc2Sway, 2),
            Lc4StressMpa: Math.Round(lc4Stress, 1),
            Lc4EtaPct: Math.Round(lc4Eta, 1),
            Lc5LiveDeflectionMm: Math.Round(lc5Defl, 2),
            ModalF1Hz: Math.Round(modalF1, 3),
            WalkwayEvaluation: walkwayEval,
            SafetyAudit: safetyAudit,
            CostEstimate: cost,
            AllCompliant: fails.Count == 0,
            NonComplianceSummary: fails.Count == 0 ? "全部合规" : string.Join("；", fails),
            PassesSurrogateConfidenceMargin: passesConfidenceMargin,
            SurrogateMarginNote: marginNote,
            Lc2StressStdMpa: Math.Round(lc2StressStd, 2),
            Lc2DeflStdMm: Math.Round(lc2DeflStd, 3),
            MassStdKg: Math.Round(massStd, 1),
            ModalF1StdHz: Math.Round(modalF1Std, 4),
            Lc2StressUcb95Mpa: hasStatisticalUq ? Math.Round(lc2StressUcb95, 1) : 0.0,
            Lc2DeflUcb95Mm: hasStatisticalUq ? Math.Round(lc2DeflUcb95, 2) : 0.0,
            ChanceConstrainedPassProbPct: passProbPct,
            SurrogateBackend: surrogateBackend,
            HasStatisticalUq: hasStatisticalUq);
    }

    private static (double MassTotal, double Lc2Stress, double Lc2Defl) PredictUncalibratedCore(FiveDomainParameterTarget t)
    {
        var p = Predict(t, CorrosionEnvironmentLevel.Moderate, historicalRecords: null, experienceDb: null, useExperienceDb: false);
        return (p.MassTotalKg, p.Lc2StressMpa, p.Lc2DeflectionMm);
    }

    /// <summary>
    /// Snaps any chord envelope (B, H) into the nearest GB/T 6728-2025 standard strong-axis hollow section within [60, 100] mm.
    /// </summary>
    public static (decimal B, decimal H) SnapToGbT6728StandardChord(decimal widthMm, decimal heightMm)
    {
        var b = Math.Clamp(widthMm, 60m, 100m);
        var h = Math.Clamp(heightMm, 60m, 100m);
        if (b > h) (b, h) = (h, b); // Strong-axis orientation (H >= B)

        return StandardChordEnvelopes
            .OrderBy(s =>
            {
                var db = (double)(s.B - b);
                var dh = (double)(s.H - h);
                return db * db + dh * dh;
            })
            .First();
    }

    /// <summary>
    /// Synthesizes 3 custom Pareto-optimal schemes tailored to ANY material combination, live load, wind pressure,
    /// corrosion environment, and engineering perspective (lightweight / balanced / high-stiffness).
    /// </summary>
    public static IReadOnlyList<FiveDomainDesignOption> GenerateCustomParetoOptions(
        ParsedEngineeringDemand demand,
        DesignProjectRecord? activeProject = null,
        EngineeringDatabaseService? experienceDb = null)
    {
        var state = activeProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var trussCode = state.TrussMaterialCode;
        var portalCode = state.PortalMaterialCode;
        var guardCode = string.IsNullOrWhiteSpace(state.GuardrailMaterialCode) ? trussCode : state.GuardrailMaterialCode;
        var plateCode = state.EffectivePlateMaterialCode;
        var liveLoadKg = demand.TargetRatedLiveLoadKg > 100.0 ? demand.TargetRatedLiveLoadKg : state.RatedLiveLoadKg;
        var windPa = state.WindPressurePa <= 0 ? 125.0 : state.WindPressurePa;

        var trussMat = VehicleMaterialCatalogService.GetMaterial(trussCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(portalCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(guardCode, trussMat.Code);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(plateCode, "Q355B");
        var minTubeWall = trussMat.IsAluminum
            ? (demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe ? 5.0m : 4.0m)
            : (demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe ? 6.0m : (demand.CorrosionLevel == CorrosionEnvironmentLevel.Mild ? 3.5m : 4.0m));

        var plateSeries = plateMat.IsAluminum
            ? GbT6728SectionCatalogService.StandardAluminumPlateThicknesses
            : GbT6728SectionCatalogService.StandardSteelPlateThicknesses;
        var safePlateMin = GbT6728SectionCatalogService.SnapToDiscreteList(
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0, includeComfortDeflection: false),
            plateSeries, 3.5m, 8.0m);
        var safePlateComfort = GbT6728SectionCatalogService.SnapToDiscreteList(
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0, includeComfortDeflection: true),
            plateSeries, safePlateMin, 8.0m);
        if (safePlateComfort < safePlateMin) safePlateComfort = safePlateMin;
        var safePlateReserve = GbT6728SectionCatalogService.StepDiscreteValue(safePlateComfort, +1, plateSeries, safePlateComfort, 8.0m);
        var kickLight = plateMat.IsAluminum ? 3.0m : 2.5m;
        var kickStd = plateMat.IsAluminum ? 3.5m : 3.0m;

        // Candidate standard chord sections (square + strong-axis rectangular GB/T 6728)
        var chordCandidates = trussMat.IsAluminum || liveLoadKg >= 2000.0 || windPa >= 180.0
            ? new (decimal B, decimal H)[] { (70m, 70m), (60m, 80m), (80m, 80m), (60m, 100m), (80m, 100m), (90m, 90m), (100m, 100m) }
            : new (decimal B, decimal H)[] { (60m, 60m), (70m, 70m), (60m, 80m), (80m, 80m), (80m, 100m), (90m, 90m) };

        decimal[] chordWalls = minTubeWall >= 6.0m
            ? [6.0m, 8.0m]
            : [minTubeWall, minTubeWall + 1.0m, Math.Min(6.0m, minTubeWall + 2.0m)];
        decimal[] webWalls = minTubeWall >= 6.0m
            ? [6.0m]
            : [minTubeWall, Math.Min(6.0m, minTubeWall + 1.0m)];
        decimal[] towerWalls = [minTubeWall, Math.Min(6.0m, minTubeWall + 1.0m)];

        var history = activeProject?.FiveDomainSimulations;
        var allPredictions = new List<FiveDomainSurrogatePrediction>();

        foreach (var (cb, ch) in chordCandidates)
        {
            foreach (var ct in chordWalls)
            {
                if (ct > cb / 4m) continue;
                if (!GbT6728SectionCatalogService.IsStandardCatalogSpec(cb, ch, ct)) continue;
                foreach (var wt in webWalls)
                {
                    foreach (var tt in towerWalls)
                    {
                        var isHeavy = liveLoadKg >= 2000.0 || windPa >= 190.0 || demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe;
                        var portalTf = isHeavy ? 8.0m : (ct <= minTubeWall ? 6.0m : 7.0m);
                        var portalTw = isHeavy ? 10.0m : (ct <= minTubeWall ? 8.0m : 9.0m);
                        var guardB = windPa >= 190.0 ? 35.0m : 30.0m;
                        var guardT = demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe ? 4.0m : (isHeavy ? 3.5m : 3.0m);
                        var flangeT = isHeavy ? 22.0m : (ct <= minTubeWall ? 16.0m : 18.0m);
                        // Differentiate 3 realistic walkway plate tiers across light / balanced / high-stiffness candidates
                        // so both Part-35 mid deck and Part-17 stair steps step together instead of pinning Part-17 to thinnest plate.
                        decimal pMid, pInc;
                        if (ct <= minTubeWall)
                        {
                            pMid = safePlateMin;
                            pInc = safePlateMin;
                        }
                        else if (ct >= minTubeWall + 2.0m)
                        {
                            pMid = safePlateReserve;
                            pInc = safePlateReserve;
                        }
                        else
                        {
                            pMid = safePlateComfort;
                            pInc = safePlateComfort;
                        }
                        var pKick = ct <= minTubeWall ? kickLight : kickStd;

                        var rawCandidate = new FiveDomainParameterTarget(
                            UpperB: cb, UpperH: ch, UpperT: ct,
                            LowerB: cb, LowerH: ch, LowerT: ct,
                            Col70T: Math.Max(minTubeWall, Math.Min(ct, 6.0m)),
                            WebT: wt,
                            TowerT: tt,
                            PlateMidT: pMid,
                            PlateIncT: pInc,
                            PlateMatRatio: plateMat.DensityRatioVsSteel,
                            RatedLiveLoadKg: liveLoadKg,
                            PortalTf: portalTf,
                            PortalTw: portalTw,
                            GuardrailT: guardT,
                            FlangeT: flangeT,
                            TrussMaterialCode: trussMat.Code,
                            PortalMaterialCode: portalMat.Code,
                            GuardrailMaterialCode: guardMat.Code,
                            PlateMaterialCode: plateMat.Code,
                            GuardrailB: guardB,
                            WindPressurePa: windPa,
                            PlateKickT: pKick,
                            StandingLoadN: 3500.0);

                        var candidate = GbT6728SectionCatalogService.EvaluateTargetManufacturability(rawCandidate, demand.CorrosionLevel).SnappedStandardTarget;
                        allPredictions.Add(Predict(candidate, demand.CorrosionLevel, history, experienceDb));
                    }
                }
            }
        }

        // Prefer schemes that leave full surrogate confidence margin (stress >= 6%, deflection >= 9%)
        // so Pareto frontier recommendations do not sit razor-thin on a redline (e.g. 21.0/21.0 mm).
        var marginSafe = allPredictions.Where(p => p.PassesSurrogateConfidenceMargin).ToList();
        var compliant = allPredictions.Where(p => p.AllCompliant).ToList();
        var pool = marginSafe.Count >= 3
            ? marginSafe
            : (compliant.Count >= 3
                ? compliant
                : allPredictions
                    .OrderBy(p => p.PassesSurrogateConfidenceMargin ? 0 : (p.AllCompliant ? 1 : 2))
                    .ThenBy(p => p.Lc2DeflectionMm)
                    .ThenBy(p => p.Lc2StressMpa)
                    .Take(24)
                    .ToList());

        if (pool.Count == 0)
        {
            return [];
        }

        // Option 1: Lightweight / Cost-Optimized Pareto leader (still respects surrogate confidence margin)
        var optLight = pool
            .OrderBy(p => p.MassTotalKg)
            .ThenBy(p => p.Lc2DeflectionMm)
            .First();

        // Option 3: High-Stiffness / High-Safety-Margin Pareto leader (prefers comfortable walkway w <= 10 mm)
        var optStiff = pool
            .Where(p => p.Target != optLight.Target)
            .OrderBy(p => p.WalkwayEvaluation.ComfortDeflPassed ? 0 : 1)
            .ThenBy(p => p.Lc2DeflectionMm)
            .ThenBy(p => p.Lc2EtaPct)
            .ThenByDescending(p => p.SafetyAudit.KOverturningCase2)
            .FirstOrDefault() ?? optLight;

        // Option 2: Balanced Knee-Point (prefers comfortable walkway w <= 10 mm + normalized mass/deflection/stress)
        var minM = pool.Min(p => p.MassTotalKg);
        var spanM = Math.Max(1.0, pool.Max(p => p.MassTotalKg) - minM);
        var minD = pool.Min(p => p.Lc2DeflectionMm);
        var spanD = Math.Max(0.5, pool.Max(p => p.Lc2DeflectionMm) - minD);
        var minS = pool.Min(p => p.Lc2EtaPct);
        var spanS = Math.Max(1.0, pool.Max(p => p.Lc2EtaPct) - minS);

        var optBalanced = pool
            .Where(p => p.Target != optLight.Target && p.Target != optStiff.Target)
            .OrderBy(p => p.WalkwayEvaluation.ComfortDeflPassed ? 0 : 1)
            .ThenBy(p =>
            {
                var nm = (p.MassTotalKg - minM) / spanM;
                var nd = (p.Lc2DeflectionMm - minD) / spanD;
                var ns = (p.Lc2EtaPct - minS) / spanS;
                return demand.PrimaryPerspective == DesignDemandPerspective.StiffnessAndWind
                    ? 0.25 * nm + 0.50 * nd + 0.25 * ns
                    : demand.PrimaryPerspective == DesignDemandPerspective.StrengthAndLoadUpgrade
                        ? 0.25 * nm + 0.30 * nd + 0.45 * ns
                        : 0.40 * nm + 0.35 * nd + 0.25 * ns;
            })
            .FirstOrDefault() ?? optLight;

        var ordered = new List<(string Code, string Tag, string Title, FiveDomainSurrogatePrediction Pred)>();
        if (demand.PrimaryPerspective is DesignDemandPerspective.StiffnessAndWind or DesignDemandPerspective.StrengthAndLoadUpgrade)
        {
            ordered.Add(("方案1（综合均衡首选 ★ · GB/T 6728 定制）", "SURROGATE_CUSTOM_BALANCED", "定制多目标均衡优选方案", optBalanced));
            ordered.Add(("方案2（高刚度高裕度储备 · 强轴定制）", "SURROGATE_CUSTOM_STIFF", "定制高刚度抗风/重载储备方案", optStiff));
            ordered.Add(("方案3（极限轻量化经济方案 · 三分区走道）", "SURROGATE_CUSTOM_LIGHT", "定制极致轻量化经济方案", optLight));
        }
        else
        {
            ordered.Add(("方案1（轻量化首选 ★ · 三分区走道+国标截面）", "SURROGATE_CUSTOM_LIGHT", "定制多目标轻量化首选方案", optLight));
            ordered.Add(("方案2（综合均衡推荐 · 刚度与造价双优）", "SURROGATE_CUSTOM_BALANCED", "定制刚度-重量-造价均衡方案", optBalanced));
            ordered.Add(("方案3（高刚度高裕度储备 · 强轴大惯性矩）", "SURROGATE_CUSTOM_STIFF", "定制高刚度高安全裕度方案", optStiff));
        }

        // Deduplicate in edge cases where pool is very small
        var seen = new HashSet<FiveDomainParameterTarget>();
        var result = new List<FiveDomainDesignOption>();
        foreach (var (code, tag, title, p) in ordered)
        {
            if (!seen.Add(p.Target)) continue;
            var t = p.Target;
            var isRect = t.UpperB != t.UpperH || t.LowerB != t.LowerH;
            var rectTag = isRect ? "强轴矩形管" : "标准方管";
            var spec =
                $"上弦 {t.UpperB:0.#}×{t.UpperH:0.#}×{t.UpperT:0.#} / 下弦 {t.LowerB:0.#}×{t.LowerH:0.#}×{t.LowerT:0.#}（{trussMat.Code} {rectTag}）· " +
                $"腹杆 {t.WebT:0.#} / 端塔 {t.TowerT:0.#} · 走道({plateMat.Code}) 中{t.PlateMidT:0.#}/斜{t.PlateIncT:0.#}/踢脚{t.EffectivePlateKickT:0.#}mm · " +
                $"门架 tf={t.PortalTf:0.#}/tw={t.PortalTw:0.#} · 护栏 {t.GuardrailB:0.#}×{t.GuardrailT:0.#} · 法兰 {t.FlangeT:0.#}mm";
            var uqNote = p.SurrogateBackend.Contains("PI-GP", StringComparison.OrdinalIgnoreCase)
                ? $"{p.SurrogateBackend} 95% UCB 应力 {p.Lc2StressUcb95Mpa:0.0} MPa / 挠度 {p.Lc2DeflUcb95Mm:0.00} mm（±95% CI: ±{1.96 * p.Lc2StressStdMpa:0.0} MPa / ±{1.96 * p.Lc2DeflStdMm:0.00} mm，机会约束达标概率 {p.ChanceConstrainedPassProbPct:0.0}%，{p.SurrogateMarginNote}）"
                : $"{p.SurrogateBackend} 代理初筛（{p.SurrogateMarginNote}）";
            var rationale =
                $"{uqNote}，终审待本机 ANSYS 实算确认：结构估价约 ¥{p.CostEstimate.TotalEstimatedCostRmb / 10000.0:0.00}万（仅金属结构材料与制造涂装），" +
                $"LC7 3.5kN 踩踏峰值 {p.WalkwayEvaluation.GoverningStressMpa:0.0}/{p.WalkwayEvaluation.AllowableStressMpa:0.0} MPa（{p.WalkwayEvaluation.StrengthVerdict}{(p.WalkwayEvaluation.ComfortDeflPassed ? "·脚感舒适" : "·脚感偏软")}），" +
                $"抗倾覆 K2={p.SafetyAudit.KOverturningCase2:0.00}、名义压杆屈曲 {Math.Max(p.SafetyAudit.LowerChordBucklingEtaPct, p.SafetyAudit.WebBucklingEtaPct):0.0}%，" +
                $"初估一阶频率 f1≈{p.ModalF1Hz:0.00} Hz。";

            result.Add(new FiveDomainDesignOption(
                OptionCode: code,
                ScenarioTag: tag,
                Title: $"{title}（{trussMat.Code}/{plateMat.Code} · 活载 {t.RatedLiveLoadKg:0}kg · 风压 {t.WindPressurePa:0}Pa）",
                SpecSummary: spec,
                TargetParameters: t,
                CadTierBadge: "Tier 1 零干涉 + GB/T 6728 国标截面",
                IsFullyAutoCadExecutable: true,
                RequiresMaterialChangeNote: plateMat.IsAluminum != trussMat.IsAluminum,
                MassTotalKg: p.MassTotalKg,
                DeltaMassKg: p.DeltaMassKg,
                DeltaMassPct: p.DeltaMassPct,
                Lc1StressMpa: p.Lc1StressMpa,
                Lc1EtaPct: p.Lc1EtaPct,
                Lc1DeflectionMm: p.Lc1DeflectionMm,
                Lc2StressMpa: p.Lc2StressMpa,
                Lc2EtaPct: p.Lc2EtaPct,
                Lc2DeflectionMm: p.Lc2DeflectionMm,
                Lc2WindSwayMm: p.Lc2WindSwayMm,
                Lc4StaticStressMpa: p.Lc4StressMpa,
                Lc4EtaPct: p.Lc4EtaPct,
                RationaleSummary: rationale));
        }

        return result;
    }

    /// <summary>
    /// Builds a concise surrogate warm-start block for ReAct Round 1 so the LLM immediately starts near the Pareto frontier
    /// instead of wasting Round 1 on infeasible sections.
    /// </summary>
    public static string BuildSurrogateWarmStartBlock(
        string userGoal,
        DesignProjectRecord? activeProject,
        CorrosionEnvironmentLevel corrosion,
        EngineeringDatabaseService? experienceDb = null)
    {
        var demand = IntelligentDesignPlannerService.ParseDemand(userGoal, activeProject) with
        {
            CorrosionLevel = corrosion
        };
        var options = GenerateCustomParetoOptions(demand, activeProject, experienceDb);
        if (options.Count == 0)
        {
            return string.Empty;
        }

        var sb = new StringBuilder();
        sb.AppendLine("【PI-GP 物理引导灰箱代理热启动参考前沿（含 95% 机会约束置信上界 UCB、GB/T 6728 国标截面、LC7 3.5 kN 踩踏与抗倾覆/屈曲预检，供第 1 轮高起点决策参考）】");
        for (var i = 0; i < options.Count; i++)
        {
            var o = options[i];
            sb.AppendLine($"- 预筛前沿 {i + 1}：{o.SpecSummary} | 预估重 {o.MassTotalKg:0.0} kg ({o.DeltaMassKg:+0.0;-0.0} kg)，LC2≈{o.Lc2StressMpa:0.0} MPa / {o.Lc2DeflectionMm:0.00} mm | {o.RationaleSummary}");
        }
        return sb.ToString().TrimEnd();
    }
}
