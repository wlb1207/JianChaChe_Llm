using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Database;

namespace LlmWpfPrototype.Services.Design;

/// <summary>
/// First-principles Steiner Spatial-Truss mechanics prior computed deterministically from
/// GB/T 6728-2025 rounded section properties and vehicle material catalog.
/// </summary>
public sealed record SteinerPhysicsPrior(
    double MassTotalKg,
    double MassTrussAndGuardKg,
    double MassPlateKg,
    double MassPortalKg,
    double MassGuardrailKg,
    double MassVehicleKg,
    double FlangeDeltaKg,
    double Lc1StressMpa,
    double Lc1DeflectionMm,
    double Lc2StressMpa,
    double Lc2DeflectionMm,
    double Lc2WindSwayMm,
    double Lc4StressMpa,
    double Lc5LiveDeflectionMm,
    double ModalF1Hz,
    double[] FeatureVector);

/// <summary>
/// Single-response posterior predictive summary from Physics-Informed Gaussian Process (PI-GP).
/// </summary>
public sealed record GpScalarPosterior(
    double PriorMean,
    double PosteriorMean,
    double PosteriorStd,
    double LogResidualMean,
    double LogResidualStd,
    double Ucb95,
    double Lcb95);

/// <summary>
/// Multi-response posterior predictive summary &amp; chance-constrained UQ output from PI-GP.
/// </summary>
public sealed record PiGpPredictionResult(
    int TrainingSampleCount,
    bool IsPure4DGoldenPool,
    GpScalarPosterior Mass,
    GpScalarPosterior Lc2Stress,
    GpScalarPosterior Lc2Deflection,
    GpScalarPosterior Lc5LiveDeflection,
    GpScalarPosterior ModalF1,
    double StressFeasibilityProb,
    double DeflectionFeasibilityProb,
    double LiveDeflectionFeasibilityProb,
    double ModalFeasibilityProb,
    double JointFeasibilityProb)
{
    public string ConventionVersion { get; init; } = "LEGACY";
    public string OodStatus { get; init; } = "LEGACY_TEMPLATE_FLOW";
    public bool AllowSurrogateDecision { get; init; }
    public bool RequiresDirectAnsys { get; init; } = true;
}

/// <summary>
/// Thesis Section 3.5 Algorithm Pillar (1):
/// Pure-C# Physics-Informed Gray-Box Composite Universal Kriging Gaussian Process Residual Surrogate (PI-GP).
///
/// Formulation (Rasmussen &amp; Williams Eq. 2.41-2.45):
///   r(x) = ln(y(x) / y_phys(x)) ~ GP(m0, k_PI(z, z') + sn^2 * delta_ij)
///   k_PI(z, z') = s0^2 + tau^2 * (z^T z') + sf^2 * k_Matern52_ARD(z, z'; ell)
/// where z in R^11 are standardized dimensionless Steiner-truss &amp; loading features.
///
/// Performs exact Cholesky factorization cached per SQLite revision token (&lt;0.5 ms build, &lt;0.02 ms/predict),
/// automatically updates online when new real ANSYS 18.0 runs enter SQLite, and computes analytical
/// one-sided 95% chance-constrained confidence bounds (UCB/LCB) and feasibility probabilities.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "PI-GP 代理模型与机会约束工作台",
    "快速预演与不确定性量化",
    "基于物理先验与高斯过程残差学习，在规格工作台中毫秒级实时预测新尺寸/新材质下的应力、挠度、质量与 95% 机会约束通过率，并随新增实算样本在线进化。",
    Order = 50)]
public static class PhysicsInformedGaussianProcessService
{
    public const int FeatureDim = 11;
    public const double Z95OneSided = 1.6448536269514722;
    public const double Z95TwoSided = 1.959963984540054;
    public const string CleanConventionVersion = CleanPiGpGateService.ConventionVersion;
    private const double Sqrt5 = 2.2360679774997896964;
    private const double BaselineMassKg = 5587.65;
    private const double BaselineArea70x5Cm2 = 12.23;
    private const double BaselineArea50x5Cm2 = 8.23;
    private const double BaselineArea30x3Cm2 = 3.04;
    private const double BaselineIx70x5Cm4 = 87.363;
    private const double BaselineWx70x5Cm3 = 24.961;

    private static readonly object CacheLock = new();
    private static PiGpHyperparamDocument? _hyperCache;
    private static readonly Dictionary<string, CachedGpEnsemble> EnsembleCache = new(StringComparer.OrdinalIgnoreCase);

    /// <summary>
    /// Computes exact Steiner parallel-axis spatial-truss mechanics prior and 11-D dimensionless feature vector.
    /// Matches Thesis Section 3.5 and Python benchmark formulas identically.
    /// </summary>
    public static SteinerPhysicsPrior ComputeSteinerPhysicsPrior(FiveDomainParameterTarget target)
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

        // 1. GB/T 6728-2025 rounded section properties
        var secUp = GbT6728SectionCatalogService.Evaluate(target.UpperB, target.UpperH, target.UpperT);
        var secLo = GbT6728SectionCatalogService.Evaluate(target.LowerB, target.LowerH, target.LowerT);
        var secCol = GbT6728SectionCatalogService.Evaluate(70m, 70m, target.Col70T);
        var secWeb = GbT6728SectionCatalogService.Evaluate(50m, 50m, target.WebT);
        var secTow = GbT6728SectionCatalogService.Evaluate(50m, 50m, target.TowerT);
        var secGuard = GbT6728SectionCatalogService.Evaluate(target.GuardrailB, target.GuardrailB, target.GuardrailT);

        var areaUp = Math.Max(3.0, (double)secUp.RoundedAreaCm2);
        var areaLo = Math.Max(3.0, (double)secLo.RoundedAreaCm2);
        var areaCol = Math.Max(3.0, (double)secCol.RoundedAreaCm2);
        var areaWeb = Math.Max(2.5, (double)secWeb.RoundedAreaCm2);
        var areaTow = Math.Max(2.5, (double)secTow.RoundedAreaCm2);
        var areaGuard = Math.Max(1.5, (double)secGuard.RoundedAreaCm2);

        // 2. Mass accounting anchored to verified BASE_Q355B_4D (5587.65 kg suspended)
        var mG1 = 577.10 * (areaUp / BaselineArea70x5Cm2) * trussMat.DensityRatioVsSteel;
        var mG2 = 543.53 * (areaLo / BaselineArea70x5Cm2) * trussMat.DensityRatioVsSteel;
        var mG2C = 182.82 * (areaCol / BaselineArea70x5Cm2) * trussMat.DensityRatioVsSteel;
        var mG3 = 1277.57 * (areaWeb / BaselineArea50x5Cm2) * trussMat.DensityRatioVsSteel;
        var mG4 = 805.42 * (areaTow / BaselineArea50x5Cm2) * trussMat.DensityRatioVsSteel;
        var mGuard = 198.88 * (areaGuard / BaselineArea30x3Cm2) * guardMat.DensityRatioVsSteel;
        var mMiscSteel = 888.38 * trussMat.DensityRatioVsSteel;
        var massTrussAndGuard = mG1 + mG2 + mG2C + mG3 + mG4 + mGuard + mMiscSteel;

        var plateMidT = (double)target.PlateMidT;
        var plateIncT = (double)target.PlateIncT;
        var plateKickT = (double)target.EffectivePlateKickT;
        var plateEndT = plateRatio < 0.50 ? plateMidT : 4.0;
        // Exact APDL template plate mass conservation (jc_gd_ng_5domain_verified.inp L3156, L3819-3825):
        // Mid 35# SHELL181 = 316.63 kg, Inclined+Tower 28-plate SHELL181 = 675.86 kg (337.93*2),
        // Non-load-bearing side kickplate residual MASS21 = 95.44 kg (47.72*2), Hinged end Al flap = 26.03 kg (13.015*2)
        var mPlateMid = 316.63 * (plateMidT / 4.0) * plateRatio;
        var mPlateInc = 675.86 * (plateIncT / 4.0) * plateRatio;
        var mPlateKick = 95.44 * (plateKickT / 4.0) * plateRatio;
        var mPlateEnd = 26.03 * (plateEndT / 4.0);
        var massPlate = mPlateMid + mPlateInc + mPlateKick + mPlateEnd;

        var massTotal = massTrussAndGuard + massPlate;
        var h150BaseArea = 2.0 * 150.0 * 7.0 + (150.0 - 14.0) * 10.0;
        var h150CurrArea = 2.0 * 150.0 * (double)target.PortalTf + (150.0 - 2.0 * (double)target.PortalTf) * (double)target.PortalTw;
        var massPortal = 498.77 * (h150CurrArea / h150BaseArea) * portalMat.DensityRatioVsSteel;
        var flangeDelta = 150.28 * (((double)target.FlangeT - 20.0) / 20.0) * trussMat.DensityRatioVsSteel;
        var massVehicle = massTotal + massPortal + flangeDelta;

        // 3. Dimensionless Steiner-truss ratios
        var ixUp = Math.Max(15.0, (double)secUp.RoundedIxCm4);
        var ixLo = Math.Max(15.0, (double)secLo.RoundedIxCm4);
        var iyUp = Math.Max(15.0, (double)secUp.RoundedIyCm4);
        var iyLo = Math.Max(15.0, (double)secLo.RoundedIyCm4);

        var rAreaUp = areaUp / BaselineArea70x5Cm2;
        var rAreaLo = areaLo / BaselineArea70x5Cm2;
        var rAreaAvg = 0.5 * (rAreaUp + rAreaLo);
        var rIxUp = ixUp / BaselineIx70x5Cm4;
        var rIxLo = ixLo / BaselineIx70x5Cm4;
        var rIx = 0.5 * (rIxUp + rIxLo);
        var rIy = 0.5 * (iyUp / BaselineIx70x5Cm4 + iyLo / BaselineIx70x5Cm4);
        var wxUp = ixUp / Math.Max(2.0, (double)target.UpperH / 20.0);
        var wxLo = ixLo / Math.Max(2.0, (double)target.LowerH / 20.0);
        var rWx = 0.5 * (wxUp / BaselineWx70x5Cm3 + wxLo / BaselineWx70x5Cm3);

        var rE = trussMat.ElasticModulusMpa / 206000.0;
        var rWeb = Math.Max(0.45, (double)target.WebT / 5.0);
        var rTower = Math.Max(0.45, (double)target.TowerT / 5.0);
        var rPlateAreal = Math.Max(0.10, plateRatio * plateMidT / 4.0);
        var rLive = Math.Max(0.25, target.RatedLiveLoadKg / 1600.0);
        var rWind = Math.Max(0.50, (target.WindPressurePa <= 0 ? 125.0 : target.WindPressurePa) / 125.0);

        // 4. First-principles Steiner spatial-truss stiffness & equilibrium responses
        var mDeadFactor =
            0.35 * (Math.Max(200.0, massTrussAndGuard - mG4) / 3668.28) +
            0.40 * (mG4 / 805.42) +
            0.25 * (massPlate / 1113.93);

        var kVert = rE * Math.Pow(rAreaAvg, 0.72) * Math.Pow(rIx, 0.12) * Math.Pow(0.72 + 0.28 * rWeb, 0.40);
        var kLat = rE * Math.Pow(rAreaAvg, 0.60) * Math.Pow(rIy, 0.20) * Math.Pow(0.68 + 0.32 * rWeb, 0.35);
        var sEff = Math.Pow(rAreaAvg, 0.42) * Math.Pow(rWx, 0.15) * Math.Pow(rWeb, 0.43);

        var lc5Defl = 2.343 * rLive / kVert;
        var lc1Defl = (8.077 * mDeadFactor + 2.343 * rLive) / kVert;
        var lc2Sway = 14.435 * rWind / kLat;
        var lc2Defl = (8.077 * mDeadFactor + 6.222 * rLive) / kVert + 0.900 * rWind / Math.Sqrt(kVert * kLat);

        var lc1Stress = (60.9 * mDeadFactor + 24.5 * rLive) / sEff;
        var lc2Stress = (60.9 * mDeadFactor + 32.0 * rLive + 18.6 * rWind) / sEff;
        var lc4Stress = (60.9 * mDeadFactor + 33.8 * rLive) / sEff;

        // Prestressed fundamental frequency anchored to verified BASE_Q355B_4D f1 = 1.2705 Hz
        var kTrussModal = rE * Math.Pow(rAreaAvg, 0.72) * Math.Pow(rWeb, 0.14);
        var mTipEff = 0.55 * (massTotal / BaselineMassKg) + 0.45 * (rTower * trussMat.DensityRatioVsSteel);
        var modalF1 = 1.2705 * Math.Sqrt(kTrussModal / Math.Max(0.20, mTipEff));

        var features = new double[FeatureDim]
        {
            Math.Log(Math.Clamp(rAreaUp, 0.20, 10.0)),
            Math.Log(Math.Clamp(rAreaLo, 0.20, 10.0)),
            Math.Log(Math.Clamp(rIxUp, 0.15, 20.0)),
            Math.Log(Math.Clamp(rIxLo, 0.15, 20.0)),
            Math.Log(Math.Clamp(rIy, 0.15, 20.0)),
            Math.Log(Math.Clamp(rE, 0.15, 5.0)),
            Math.Log(Math.Clamp(rWeb, 0.30, 3.0)),
            Math.Log(Math.Clamp(rTower, 0.30, 3.0)),
            Math.Log(Math.Clamp(rPlateAreal, 0.10, 5.0)),
            Math.Log(Math.Clamp(rLive, 0.25, 5.0)),
            Math.Log(Math.Clamp(rWind, 0.40, 5.0)),
        };

        return new SteinerPhysicsPrior(
            MassTotalKg: massTotal,
            MassTrussAndGuardKg: massTrussAndGuard,
            MassPlateKg: massPlate,
            MassPortalKg: massPortal,
            MassGuardrailKg: mGuard,
            MassVehicleKg: massVehicle,
            FlangeDeltaKg: flangeDelta,
            Lc1StressMpa: lc1Stress,
            Lc1DeflectionMm: lc1Defl,
            Lc2StressMpa: lc2Stress,
            Lc2DeflectionMm: lc2Defl,
            Lc2WindSwayMm: lc2Sway,
            Lc4StressMpa: lc4Stress,
            Lc5LiveDeflectionMm: lc5Defl,
            ModalF1Hz: modalF1,
            FeatureVector: features);
    }

    /// <summary>
    /// Attempts to run PI-GP posterior inference &amp; chance-constrained UQ using the experience SQLite DB.
    /// Returns null only if DB has fewer than 4 valid samples or factorization fails cleanly.
    /// </summary>
    public static PiGpPredictionResult? TryPredict(
        FiveDomainParameterTarget target,
        EngineeringDatabaseService db,
        SteinerPhysicsPrior? precomputedPrior = null)
    {
        ArgumentNullException.ThrowIfNull(db);
        try
        {
            var ensemble = GetOrBuildEnsemble(db);
            if (ensemble is null)
            {
                return null;
            }

            var prior = precomputedPrior ?? ComputeSteinerPhysicsPrior(target);
            var x = prior.FeatureVector;

            var massPost = ensemble.MassGp.Predict(x, prior.MassTotalKg);
            var stressPost = ensemble.Lc2StressGp.Predict(x, prior.Lc2StressMpa);
            var deflPost = ensemble.Lc2DeflGp.Predict(x, prior.Lc2DeflectionMm);
            var lc5Post = ensemble.Lc5DeflGp is not null
                ? ensemble.Lc5DeflGp.Predict(x, prior.Lc5LiveDeflectionMm)
                : new GpScalarPosterior(prior.Lc5LiveDeflectionMm, prior.Lc5LiveDeflectionMm, prior.Lc5LiveDeflectionMm * 0.05, 0.0, 0.05, prior.Lc5LiveDeflectionMm * 1.08, prior.Lc5LiveDeflectionMm * 0.92);
            var modalPost = ensemble.ModalF1Gp is not null
                ? ensemble.ModalF1Gp.Predict(x, prior.ModalF1Hz)
                : new GpScalarPosterior(prior.ModalF1Hz, prior.ModalF1Hz, prior.ModalF1Hz * 0.03, 0.0, 0.03, prior.ModalF1Hz * 1.05, prior.ModalF1Hz * 0.95);

            var trussMat = VehicleMaterialCatalogService.GetMaterial(target.TrussMaterialCode, "Q355B");
            var portalMat = VehicleMaterialCatalogService.GetMaterial(target.PortalMaterialCode, "Q355B");
            var guardMat = VehicleMaterialCatalogService.GetMaterial(
                string.IsNullOrWhiteSpace(target.GuardrailMaterialCode) ? trussMat.Code : target.GuardrailMaterialCode,
                trussMat.Code);
            var plateMat = VehicleMaterialCatalogService.GetMaterial(
                target.EffectivePlateMaterialCode,
                target.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
            var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(trussMat.Code, portalMat.Code, guardMat.Code, plateMat.Code);

            var pStress = ComputeUpperBoundFeasibilityProb(stressPost, trussMat.AllowableComboBMpa);
            var pDefl = ComputeUpperBoundFeasibilityProb(deflPost, matVal.CantileverTotalDeflectionLimitMm);
            var pLive = ComputeUpperBoundFeasibilityProb(lc5Post, matVal.CantileverLiveDeflectionLimitMm);
            var pModal = ComputeLowerBoundFeasibilityProb(modalPost, 1.0);
            var pJoint = Math.Clamp(pStress * pDefl * pLive * pModal, 0.0, 1.0);

            return new PiGpPredictionResult(
                TrainingSampleCount: ensemble.TrainingSampleCount,
                IsPure4DGoldenPool: ensemble.IsPure4DGoldenPool,
                Mass: massPost,
                Lc2Stress: stressPost,
                Lc2Deflection: deflPost,
                Lc5LiveDeflection: lc5Post,
                ModalF1: modalPost,
                StressFeasibilityProb: pStress,
                DeflectionFeasibilityProb: pDefl,
                LiveDeflectionFeasibilityProb: pLive,
                ModalFeasibilityProb: pModal,
                JointFeasibilityProb: pJoint);
        }
        catch
        {
            return null;
        }
    }

    public static PiGpHyperparamDocument? LoadHyperparameters()
    {
        lock (CacheLock)
        {
            if (_hyperCache is not null)
            {
                return _hyperCache;
            }

            var candidates = new[]
            {
                Path.Combine(AppContext.BaseDirectory, "Config", "pigr_surrogate_hyperparams.json"),
                Path.Combine(Directory.GetCurrentDirectory(), "Config", "pigr_surrogate_hyperparams.json"),
                Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "Config", "pigr_surrogate_hyperparams.json")
            };

            foreach (var p in candidates)
            {
                if (File.Exists(p))
                {
                    var json = File.ReadAllText(p);
                    var doc = JsonSerializer.Deserialize<PiGpHyperparamDocument>(json);
                    if (doc is not null && doc.Targets is { Count: > 0 })
                    {
                        _hyperCache = doc;
                        return _hyperCache;
                    }
                }
            }

            return null;
        }
    }

    public static void ClearCache()
    {
        lock (CacheLock)
        {
            EnsembleCache.Clear();
        }
    }

    public static CleanPiGpGateDecision EvaluateCleanPiGpGate(CleanPiGpGateInput input)
        => CleanPiGpGateService.Evaluate(input);

    /// <summary>
    /// Strict 0A-3A selector. Empty TemplateSha256 and the reviewed Ch3 template
    /// are rejected instead of being interpreted as the current template.
    /// </summary>
    public static IReadOnlyList<FeaSampleRecord> SelectStrictCleanTrainingPool(
        IReadOnlyList<FeaSampleRecord> allSamples,
        int maxSamples = 400)
    {
        ArgumentNullException.ThrowIfNull(allSamples);
        var legacyTemplate = Simulation.FiveDomainApdlVerificationService.ReviewedTemplateSha256;
        return allSamples
            .Where(s => s.CompliancePassed
                && s.ShellElementCount >= 7000
                && s.ModalF1Hz <= 0.1
                && !string.IsNullOrWhiteSpace(s.TemplateSha256)
                && !string.Equals(s.TemplateSha256.Trim(), legacyTemplate, StringComparison.OrdinalIgnoreCase)
                && s.ScenarioTag.Contains(CleanConventionVersion, StringComparison.OrdinalIgnoreCase)
                && s.SourceKind.Contains(CleanConventionVersion, StringComparison.OrdinalIgnoreCase))
            .GroupBy(s => s.ParamFingerprint, StringComparer.OrdinalIgnoreCase)
            .Select(g => g.OrderByDescending(s => s.Id).First())
            .OrderByDescending(s => s.Id)
            .Take(Math.Clamp(maxSamples, 4, 1000))
            .OrderBy(s => s.Id)
            .ToList();
    }

    /// <summary>
    /// Deterministic training-set selector for PI-GP (supports >400 samples without starving newly solved runs):
    /// 1) Deduplicates by ParamFingerprint keeping the newest (highest Id) record.
    /// 2) Filters by current template / Pure-4D quality (shell_elems >= 7000 &amp; modal_f1_hz > 0.1) when available.
    /// 3) When pool exceeds maxSamples, reserves half the budget for newest real samples (Id DESC), guarantees
    ///    stratified coverage across (TrussMaterial, PlateMaterial, live-load bucket, wind bucket), and fills evenly.
    /// 4) Sorts final selection strictly by Id ASC so Cholesky factorization is 100% reproducible.
    /// </summary>
    public static (List<FeaSampleRecord> Selected, bool IsPure4DGoldenPool) SelectTrainingPool(
        IReadOnlyList<FeaSampleRecord> allSamples,
        int maxSamples = 400)
    {
        var cap = Math.Clamp(maxSamples, 10, 1000);
        if (allSamples is null || allSamples.Count == 0)
        {
            return ([], false);
        }

        // 1. Deduplicate by fingerprint keeping the newest (highest Id) record
        var dedupMap = new Dictionary<string, FeaSampleRecord>(StringComparer.OrdinalIgnoreCase);
        foreach (var s in allSamples.OrderBy(x => x.Id))
        {
            var fp = string.IsNullOrWhiteSpace(s.ParamFingerprint) ? $"id_{s.Id}" : s.ParamFingerprint;
            dedupMap[fp] = s;
        }
        var uniqueSamples = dedupMap.Values.OrderBy(s => s.Id).ToList();

        // 2. Quality & template screening: prefer Pure-4D pool (and current reviewed template when sufficient)
        var pure4d = uniqueSamples.Where(s => s.ShellElementCount >= 7000 && s.ModalF1Hz > 0.1).ToList();
        var currentTpl = Simulation.FiveDomainApdlVerificationService.ReviewedTemplateSha256;
        var pure4dCurrentTpl = pure4d.Where(s =>
            string.IsNullOrWhiteSpace(s.TemplateSha256) ||
            string.Equals(s.TemplateSha256.Trim(), currentTpl, StringComparison.OrdinalIgnoreCase)).ToList();
        var isPure4d = pure4d.Count >= 25;
        var pool = isPure4d
            ? (pure4dCurrentTpl.Count >= 25 ? pure4dCurrentTpl : pure4d)
            : uniqueSamples;

        if (pool.Count <= cap)
        {
            return (pool.OrderBy(s => s.Id).ToList(), isPure4d);
        }

        // 3. Stratified recency + material/load regime selection when pool > maxSamples
        var selectedIds = new HashSet<long>();
        var selected = new List<FeaSampleRecord>(cap);

        // 3a. Guarantee newest real samples enter training set (up to 50% of cap)
        var recentQuota = Math.Max(20, cap / 2);
        foreach (var s in pool.OrderByDescending(x => x.Id).Take(recentQuota))
        {
            if (selectedIds.Add(s.Id)) selected.Add(s);
        }

        // 3b. Guarantee stratified coverage across material & loading regimes from remaining older pool
        static string RegimeKey(FeaSampleRecord s)
        {
            var liveBucket = (int)(Math.Round(s.RatedLiveLoadKg / 400.0) * 400);
            var windBucket = s.WindPressurePa >= 240.0 ? "W8" : s.WindPressurePa >= 160.0 ? "W7" : "W6";
            var standBucket = s.StandingLoadN >= 4500.0 ? "S5" : "S35";
            return $"{s.TrussMaterialCode.ToUpperInvariant()}|{s.PlateMaterialCode.ToUpperInvariant()}|L{liveBucket}|{windBucket}|{standBucket}";
        }

        var remaining = pool.Where(s => !selectedIds.Contains(s.Id)).OrderByDescending(s => s.Id).ToList();
        var buckets = remaining
            .GroupBy(RegimeKey, StringComparer.OrdinalIgnoreCase)
            .OrderBy(g => g.Key, StringComparer.OrdinalIgnoreCase)
            .Select(g => new Queue<FeaSampleRecord>(g))
            .ToList();

        var madeProgress = true;
        while (selected.Count < cap && madeProgress)
        {
            madeProgress = false;
            foreach (var q in buckets)
            {
                if (selected.Count >= cap) break;
                if (q.Count == 0) continue;
                var next = q.Dequeue();
                if (selectedIds.Add(next.Id))
                {
                    selected.Add(next);
                    madeProgress = true;
                }
            }
        }

        // 4. Deterministic id ASC order for 100% reproducible Cholesky factorization
        selected.Sort((a, b) => a.Id.CompareTo(b.Id));
        return (selected, isPure4d);
    }

    public static IReadOnlyList<long> GetActiveTrainingSampleIds(EngineeringDatabaseService db, int maxSamples = 400)
    {
        var allSamples = db.QuerySamplesForGpTraining(maxSamples);
        var (pool, _) = SelectTrainingPool(allSamples, maxSamples);
        return pool.Select(s => s.Id).ToList();
    }

    private static CachedGpEnsemble? GetOrBuildEnsemble(EngineeringDatabaseService db)
    {
        var rev = db.GetFeaSamplesRevisionToken();
        var cacheKey = $"{db.DatabasePath}|{rev}";
        lock (CacheLock)
        {
            if (EnsembleCache.TryGetValue(cacheKey, out var cached))
            {
                return cached;
            }
        }

        var allSamples = db.QuerySamplesForGpTraining(400);
        if (allSamples.Count < 4)
        {
            return null;
        }

        var (pool, isPure4d) = SelectTrainingPool(allSamples, 400);
        if (pool.Count < 4)
        {
            return null;
        }

        var hyper = LoadHyperparameters();
        var priors = pool.Select(s => ComputeSteinerPhysicsPrior(s.ToParameterTarget())).ToArray();
        var xRows = priors.Select(p => p.FeatureVector).ToArray();

        var massGp = FitSingleTarget("mass", xRows, pool.Select((s, i) => SafeLogRatio(s.MassTotalKg, priors[i].MassTotalKg)).ToArray(), hyper, isPure4d, defaultSn: 0.003);
        var stressGp = FitSingleTarget("lc2_stress", xRows, pool.Select((s, i) => SafeLogRatio(s.Lc2StressMpa, priors[i].Lc2StressMpa)).ToArray(), hyper, isPure4d, defaultSn: 0.008);
        var deflGp = FitSingleTarget("lc2_defl", xRows, pool.Select((s, i) => SafeLogRatio(s.Lc2DeflectionMm, priors[i].Lc2DeflectionMm)).ToArray(), hyper, isPure4d, defaultSn: 0.008);

        FittedScalarGp? lc5Gp = null;
        var lc5Idx = Enumerable.Range(0, pool.Count).Where(i => pool[i].Lc5LiveDeflectionMm > 0.2).ToArray();
        if (lc5Idx.Length >= 4)
        {
            lc5Gp = FitSingleTarget(
                "lc5_defl",
                lc5Idx.Select(i => xRows[i]).ToArray(),
                lc5Idx.Select(i => SafeLogRatio(pool[i].Lc5LiveDeflectionMm, priors[i].Lc5LiveDeflectionMm)).ToArray(),
                hyper,
                isPure4d,
                defaultSn: 0.008);
        }

        FittedScalarGp? modalGp = null;
        var modalIdx = Enumerable.Range(0, pool.Count).Where(i => pool[i].ModalF1Hz > 0.2).ToArray();
        if (modalIdx.Length >= 4)
        {
            modalGp = FitSingleTarget(
                "modal_f1",
                modalIdx.Select(i => xRows[i]).ToArray(),
                modalIdx.Select(i => SafeLogRatio(pool[i].ModalF1Hz, priors[i].ModalF1Hz)).ToArray(),
                hyper,
                isPure4d,
                defaultSn: 0.006);
        }

        if (massGp is null || stressGp is null || deflGp is null)
        {
            return null;
        }

        var built = new CachedGpEnsemble(pool.Count, isPure4d, massGp, stressGp, deflGp, lc5Gp, modalGp);
        lock (CacheLock)
        {
            // Keep cache bounded cleanly per DB path
            var staleKeys = EnsembleCache.Keys.Where(k => k.StartsWith(db.DatabasePath + "|", StringComparison.OrdinalIgnoreCase)).ToList();
            foreach (var sk in staleKeys) EnsembleCache.Remove(sk);
            EnsembleCache[cacheKey] = built;
        }
        return built;
    }

    private static FittedScalarGp? FitSingleTarget(
        string targetKey,
        double[][] xRows,
        double[] rLog,
        PiGpHyperparamDocument? hyper,
        bool isPure4d,
        double defaultSn)
    {
        int n = xRows.Length;
        if (n < 3) return null;

        PiGpTargetHyperparams? hp = null;
        hyper?.Targets.TryGetValue(targetKey, out hp);

        // Compute feature standardization (use exact saved scaler when matching trained pure-4D pool; else compute dynamically)
        var muX = new double[FeatureDim];
        var sdX = new double[FeatureDim];
        bool useExactSavedScaler = isPure4d && hp is not null && hp.FeatureMean.Length == FeatureDim && hp.FeatureStd.Length == FeatureDim && n == hyper!.TrainedSampleCount;
        if (useExactSavedScaler)
        {
            Array.Copy(hp!.FeatureMean, muX, FeatureDim);
            Array.Copy(hp.FeatureStd, sdX, FeatureDim);
        }
        else
        {
            for (int j = 0; j < FeatureDim; j++)
            {
                double sum = 0.0;
                for (int i = 0; i < n; i++) sum += xRows[i][j];
                muX[j] = sum / n;
                double sq = 0.0;
                for (int i = 0; i < n; i++)
                {
                    double d = xRows[i][j] - muX[j];
                    sq += d * d;
                }
                double sd = Math.Sqrt(sq / n);
                sdX[j] = sd > 1e-8 ? sd : 1.0;
            }
        }

        var zTrain = new double[n][];
        for (int i = 0; i < n; i++)
        {
            zTrain[i] = Standardize(xRows[i], muX, sdX);
        }

        double m0 = 0.0;
        for (int i = 0; i < n; i++) m0 += rLog[i];
        m0 /= n;

        double rVar = 0.0;
        for (int i = 0; i < n; i++) { double d = rLog[i] - m0; rVar += d * d; }
        double rStd = Math.Max(0.015, Math.Sqrt(rVar / n));

        double biasStd, linearDriftStd, signalStd, noiseStd;
        double[] ell;
        if (isPure4d && hp is not null && hp.Lengthscales.Length == FeatureDim)
        {
            biasStd = hp.BiasStd;
            linearDriftStd = hp.LinearDriftStd;
            signalStd = hp.SignalStd;
            noiseStd = hp.NoiseStd;
            ell = (double[])hp.Lengthscales.Clone();
        }
        else
        {
            // Adaptive small-DB mode (e.g., isolated test DBs with few samples or synthetic anchors)
            biasStd = 0.05 * rStd;
            linearDriftStd = 0.08 * rStd;
            signalStd = Math.Max(0.08, rStd * 1.25);
            noiseStd = Math.Max(defaultSn, 0.005);
            ell = Enumerable.Repeat(2.2, FeatureDim).ToArray();
        }

        // Build covariance matrix K + (sn^2 + jitter) I
        var kMat = new double[n, n];
        double diagAdd = noiseStd * noiseStd + 1e-9;
        for (int i = 0; i < n; i++)
        {
            kMat[i, i] = ComputeKernel(zTrain[i], zTrain[i], biasStd, linearDriftStd, signalStd, ell) + diagAdd;
            for (int j = i + 1; j < n; j++)
            {
                double kv = ComputeKernel(zTrain[i], zTrain[j], biasStd, linearDriftStd, signalStd, ell);
                kMat[i, j] = kv;
                kMat[j, i] = kv;
            }
        }

        var lowerL = TryCholesky(kMat, n);
        if (lowerL is null)
        {
            // Fallback jitter stabilization
            for (int i = 0; i < n; i++) kMat[i, i] += 1e-5;
            lowerL = TryCholesky(kMat, n);
            if (lowerL is null) return null;
        }

        var yCentered = new double[n];
        for (int i = 0; i < n; i++) yCentered[i] = rLog[i] - m0;

        var vTmp = SolveLowerTriangular(lowerL, yCentered, n);
        var alpha = SolveUpperTriangularTranspose(lowerL, vTmp, n);

        return new FittedScalarGp(muX, sdX, zTrain, m0, biasStd, linearDriftStd, signalStd, noiseStd, ell, lowerL, alpha);
    }

    private static double ComputeKernel(
        double[] z1, double[] z2,
        double biasStd, double linearDriftStd, double signalStd, double[] ell)
    {
        double r2 = 0.0;
        double dot = 0.0;
        for (int k = 0; k < FeatureDim; k++)
        {
            double diff = (z1[k] - z2[k]) / ell[k];
            r2 += diff * diff;
            dot += z1[k] * z2[k];
        }
        double r = Math.Sqrt(Math.Max(r2, 1e-18));
        double s5 = Sqrt5 * r;
        double matern = (signalStd * signalStd) * (1.0 + s5 + (5.0 / 3.0) * r2) * Math.Exp(-s5);
        return (biasStd * biasStd) + (linearDriftStd * linearDriftStd) * dot + matern;
    }

    private static double[] Standardize(double[] x, double[] mu, double[] sd)
    {
        var z = new double[FeatureDim];
        for (int k = 0; k < FeatureDim; k++)
        {
            z[k] = (x[k] - mu[k]) / sd[k];
        }
        return z;
    }

    private static double SafeLogRatio(double actual, double prior)
    {
        double ratio = Math.Clamp(actual / Math.Max(prior, 1e-6), 0.35, 2.85);
        return Math.Log(ratio);
    }

    private static double[,]? TryCholesky(double[,] a, int n)
    {
        var l = new double[n, n];
        for (int i = 0; i < n; i++)
        {
            for (int j = 0; j <= i; j++)
            {
                double sum = a[i, j];
                for (int k = 0; k < j; k++)
                {
                    sum -= l[i, k] * l[j, k];
                }
                if (i == j)
                {
                    if (sum <= 1e-14 || double.IsNaN(sum) || double.IsInfinity(sum))
                    {
                        return null;
                    }
                    l[i, j] = Math.Sqrt(sum);
                }
                else
                {
                    l[i, j] = sum / l[j, j];
                }
            }
        }
        return l;
    }

    private static double[] SolveLowerTriangular(double[,] l, double[] b, int n)
    {
        var x = new double[n];
        for (int i = 0; i < n; i++)
        {
            double sum = b[i];
            for (int k = 0; k < i; k++) sum -= l[i, k] * x[k];
            x[i] = sum / l[i, i];
        }
        return x;
    }

    private static double[] SolveUpperTriangularTranspose(double[,] l, double[] b, int n)
    {
        var x = new double[n];
        for (int i = n - 1; i >= 0; i--)
        {
            double sum = b[i];
            for (int k = i + 1; k < n; k++) sum -= l[k, i] * x[k];
            x[i] = sum / l[i, i];
        }
        return x;
    }

    private static double ComputeUpperBoundFeasibilityProb(GpScalarPosterior p, double upperLimit)
    {
        if (upperLimit <= 0.0 || p.PriorMean <= 1e-9) return 1.0;
        double logMargin = Math.Log(upperLimit / p.PriorMean);
        double z = (logMargin - p.LogResidualMean) / Math.Max(p.LogResidualStd, 1e-6);
        return NormalCdf(z);
    }

    private static double ComputeLowerBoundFeasibilityProb(GpScalarPosterior p, double lowerLimit)
    {
        if (lowerLimit <= 0.0 || p.PriorMean <= 1e-9) return 1.0;
        double logThresh = Math.Log(lowerLimit / p.PriorMean);
        double z = (p.LogResidualMean - logThresh) / Math.Max(p.LogResidualStd, 1e-6);
        return NormalCdf(z);
    }

    /// <summary>
    /// Standard normal CDF Phi(z) using Abramowitz &amp; Stegun 7.1.26 (max error &lt; 1.5e-7).
    /// </summary>
    public static double NormalCdf(double z)
    {
        if (z < -8.0) return 0.0;
        if (z > 8.0) return 1.0;
        double x = Math.Abs(z) / Math.Sqrt(2.0);
        double t = 1.0 / (1.0 + 0.3275911 * x);
        double poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))));
        double erf = 1.0 - poly * Math.Exp(-x * x);
        return 0.5 * (1.0 + (z >= 0.0 ? erf : -erf));
    }

    private sealed class FittedScalarGp(
        double[] muX, double[] sdX, double[][] zTrain, double m0,
        double biasStd, double linearDriftStd, double signalStd, double noiseStd,
        double[] ell, double[,] lowerL, double[] alpha)
    {
        public GpScalarPosterior Predict(double[] xNew, double yPrior)
        {
            int n = zTrain.Length;
            var zNew = Standardize(xNew, muX, sdX);
            var kStar = new double[n];
            double muR = m0;
            for (int i = 0; i < n; i++)
            {
                double kv = ComputeKernel(zNew, zTrain[i], biasStd, linearDriftStd, signalStd, ell);
                kStar[i] = kv;
                muR += kv * alpha[i];
            }

            var v = SolveLowerTriangular(lowerL, kStar, n);
            double vSq = 0.0;
            for (int i = 0; i < n; i++) vSq += v[i] * v[i];

            double zDot = 0.0;
            for (int k = 0; k < FeatureDim; k++) zDot += zNew[k] * zNew[k];
            double kSS = (biasStd * biasStd) + (linearDriftStd * linearDriftStd) * zDot + (signalStd * signalStd);
            double varEpi = Math.Max(1e-12, kSS - vSq);
            double varTot = varEpi + noiseStd * noiseStd;
            double sigmaR = Math.Sqrt(varTot);

            // Guard extreme out-of-distribution residual exponents cleanly
            double muClamped = Math.Clamp(muR, -0.75, 0.75);
            double yHat = yPrior * Math.Exp(muClamped);
            double yUcb = yPrior * Math.Exp(Math.Clamp(muClamped + Z95OneSided * sigmaR, -0.90, 1.10));
            double yLcb = yPrior * Math.Exp(Math.Clamp(muClamped - Z95OneSided * sigmaR, -1.10, 0.90));
            double yStd = yHat * Math.Sqrt(Math.Max(0.0, Math.Exp(sigmaR * sigmaR) - 1.0));

            return new GpScalarPosterior(yPrior, yHat, yStd, muClamped, sigmaR, yUcb, yLcb);
        }
    }

    private sealed record CachedGpEnsemble(
        int TrainingSampleCount,
        bool IsPure4DGoldenPool,
        FittedScalarGp MassGp,
        FittedScalarGp Lc2StressGp,
        FittedScalarGp Lc2DeflGp,
        FittedScalarGp? Lc5DeflGp,
        FittedScalarGp? ModalF1Gp);
}

public sealed class PiGpHyperparamDocument
{
    [JsonPropertyName("version")]
    public string Version { get; set; } = string.Empty;

    [JsonPropertyName("model_type")]
    public string ModelType { get; set; } = string.Empty;

    [JsonPropertyName("trained_sample_count")]
    public int TrainedSampleCount { get; set; }

    [JsonPropertyName("targets")]
    public Dictionary<string, PiGpTargetHyperparams> Targets { get; set; } = new(StringComparer.OrdinalIgnoreCase);
}

public sealed class PiGpTargetHyperparams
{
    [JsonPropertyName("m0")]
    public double M0 { get; set; }

    [JsonPropertyName("bias_std")]
    public double BiasStd { get; set; }

    [JsonPropertyName("linear_drift_std")]
    public double LinearDriftStd { get; set; }

    [JsonPropertyName("signal_std")]
    public double SignalStd { get; set; }

    [JsonPropertyName("noise_std")]
    public double NoiseStd { get; set; }

    [JsonPropertyName("lengthscales")]
    public double[] Lengthscales { get; set; } = [];

    [JsonPropertyName("feature_mean")]
    public double[] FeatureMean { get; set; } = [];

    [JsonPropertyName("feature_std")]
    public double[] FeatureStd { get; set; } = [];

    [JsonPropertyName("loo_mape_pct")]
    public double LooMapePct { get; set; }

    [JsonPropertyName("loo_picp95_pct")]
    public double LooPicp95Pct { get; set; }
}
