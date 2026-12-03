using System.Globalization;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Database;

public sealed record LhsDoeCaseSpec(
    int Index,
    string CaseLabel,
    string SchemeLabel,
    FiveDomainParameterTarget Target,
    CorrosionEnvironmentLevel Corrosion);

public sealed record LhsDoeBatchRunSummary(
    int RequestedCount,
    int SucceededCount,
    int CacheSkippedCount,
    int FailedCount,
    long TotalElapsedMs,
    double MeanMassErrPct,
    double MeanLc2StressErrPct,
    double MeanLc2DeflErrPct,
    string DatabasePath);

/// <summary>
/// Offline stratified Latin Hypercube Sampling (LHS) Design-of-Experiments batch sampler.
/// Generates reproducible multi-material / rect-chord / 3-zone walkway / load / wind combinations,
/// invokes real local ANSYS 18.0 unattended (fast numeric mode without PNG overhead),
/// and persists every verified sample + surrogate calibration error log directly into SQLite.
/// </summary>
public static class LhsDoeBatchSamplerService
{
    private static readonly (string TrussMat, string PlateMat, string PortalMat, string Label)[] MaterialStrata =
    [
        ("Q355B", "Q355B", "Q355B", "全钢Q355B"),
        ("Q355B", "5052-H32", "Q355B", "钢桁架+5052铝板"),
        ("Q355B", "5083-H111", "Q355B", "钢桁架+5083海铝板"),
        ("Q390B", "5052-H32", "Q355B", "Q390高强+5052铝板"),
        ("6061-T6", "5052-H32", "Q355B", "6061铝桁架+钢门架"),
        ("6082-T6", "5052-H32", "Q355B", "6082铝桁架+钢门架"),
        ("Q355B", "3003-H24", "Q355B", "钢桁架+3003铝板")
    ];

    private static readonly (decimal B, decimal H)[] ChordStrata =
    [
        (70m, 70m),
        (60m, 80m),
        (80m, 80m),
        (60m, 100m),
        (80m, 100m),
        (90m, 90m),
        (100m, 100m)
    ];

    private static readonly double[] WindStrataPa = [125.0, 195.0, 280.0];

    public static IReadOnlyList<LhsDoeCaseSpec> GenerateLatinHypercubeTargets(int sampleCount, int seed = 20261203)
    {
        var n = Math.Clamp(sampleCount, 1, 200);
        var rng = new Random(seed);

        double[] MakeLhsColumn()
        {
            var perm = Enumerable.Range(0, n).OrderBy(_ => rng.Next()).ToArray();
            var vals = new double[n];
            for (var i = 0; i < n; i++)
            {
                vals[i] = (perm[i] + rng.NextDouble()) / n;
            }
            return vals;
        }

        var cMat = MakeLhsColumn();
        var cUpSec = MakeLhsColumn();
        var cLoSec = MakeLhsColumn();
        var cUpT = MakeLhsColumn();
        var cLoT = MakeLhsColumn();
        var cWebT = MakeLhsColumn();
        var cTowT = MakeLhsColumn();
        var cPlateMid = MakeLhsColumn();
        var cPlateKick = MakeLhsColumn();
        var cLive = MakeLhsColumn();
        var cWind = MakeLhsColumn();
        var cGuardT = MakeLhsColumn();

        static decimal SnapHalf(double v, decimal min, decimal max)
        {
            var snapped = Math.Round(v * 2.0, MidpointRounding.AwayFromZero) / 2.0;
            return Math.Clamp((decimal)snapped, min, max);
        }

        var specs = new List<LhsDoeCaseSpec>(n);
        for (var i = 0; i < n; i++)
        {
            var mat = MaterialStrata[Math.Min(MaterialStrata.Length - 1, (int)(cMat[i] * MaterialStrata.Length))];
            var upSec = ChordStrata[Math.Min(ChordStrata.Length - 1, (int)(cUpSec[i] * ChordStrata.Length))];
            var loSec = ChordStrata[Math.Min(ChordStrata.Length - 1, (int)(cLoSec[i] * ChordStrata.Length))];
            var windPa = WindStrataPa[Math.Min(WindStrataPa.Length - 1, (int)(cWind[i] * WindStrataPa.Length))];

            var trussSpec = VehicleMaterialCatalogService.GetMaterial(mat.TrussMat, "Q355B");
            var plateSpec = VehicleMaterialCatalogService.GetMaterial(mat.PlateMat, "Q355B");

            // For aluminum truss, favor stiffer chord sections (index >= 2) to keep real samples inside practical design space
            if (trussSpec.IsAluminum && upSec.H < 80m)
            {
                upSec = (80m, 100m);
            }
            if (trussSpec.IsAluminum && loSec.H < 80m)
            {
                loSec = (80m, 100m);
            }

            var upT = SnapHalf(4.0 + cUpT[i] * 2.0, 4.0m, 6.0m);
            var loT = SnapHalf(4.0 + cLoT[i] * 2.0, 4.0m, 6.0m);
            var webT = SnapHalf(4.0 + cWebT[i] * 2.0, 4.0m, 6.0m);
            var towT = SnapHalf(4.0 + cTowT[i] * 2.0, 4.0m, 6.0m);
            var col70T = SnapHalf(((double)upT + (double)loT) * 0.5, 4.0m, 6.0m);

            var plateMin = plateSpec.IsAluminum ? 5.0 : 3.5;
            var plateMax = plateSpec.IsAluminum ? 8.0 : 6.0;
            var plateMid = SnapHalf(plateMin + cPlateMid[i] * (plateMax - plateMin), (decimal)plateMin, (decimal)plateMax);
            var plateInc = plateMid;
            var plateKick = SnapHalf(2.5 + cPlateKick[i] * 1.5, 2.5m, 4.0m);

            var liveLoadKg = Math.Round((1200.0 + cLive[i] * 1600.0) / 100.0, MidpointRounding.AwayFromZero) * 100.0;
            var guardT = SnapHalf(2.5 + cGuardT[i] * 1.5, 2.5m, 4.0m);
            var portalTf = liveLoadKg >= 2200.0 ? 8.0m : 7.0m;
            var portalTw = liveLoadKg >= 2200.0 ? 10.0m : 8.0m;
            var flangeT = liveLoadKg >= 2200.0 ? 22.0m : 18.0m;

            var rawTarget = new FiveDomainParameterTarget(
                UpperB: upSec.B,
                UpperH: upSec.H,
                UpperT: upT,
                LowerB: loSec.B,
                LowerH: loSec.H,
                LowerT: loT,
                Col70T: col70T,
                WebT: webT,
                TowerT: towT,
                PlateMidT: plateMid,
                PlateIncT: plateInc,
                PlateMatRatio: plateSpec.DensityRatioVsSteel,
                RatedLiveLoadKg: liveLoadKg,
                PortalTf: portalTf,
                PortalTw: portalTw,
                GuardrailT: guardT,
                FlangeT: flangeT,
                TrussMaterialCode: mat.TrussMat,
                PortalMaterialCode: mat.PortalMat,
                GuardrailMaterialCode: mat.TrussMat,
                PlateMaterialCode: mat.PlateMat,
                GuardrailB: 30.0m,
                WindPressurePa: windPa,
                PlateKickT: plateKick,
                StandingLoadN: 3500.0);

            var corr = Math.Min(upT, Math.Min(loT, Math.Min(webT, towT))) >= 6.0m
                ? CorrosionEnvironmentLevel.Severe
                : CorrosionEnvironmentLevel.Moderate;

            // Snap strictly to verified GB/T 6728-2025 stock sections & commercial plate thicknesses (DFM)
            var target = GbT6728SectionCatalogService.EvaluateTargetManufacturability(rawTarget, corr).SnappedStandardTarget;
            var actualCorr = Math.Min(target.UpperT, Math.Min(target.LowerT, Math.Min(target.WebT, target.TowerT))) >= 6.0m
                ? CorrosionEnvironmentLevel.Severe
                : CorrosionEnvironmentLevel.Moderate;

            specs.Add(new LhsDoeCaseSpec(
                Index: i + 1,
                CaseLabel: $"lhs_doe_{i + 1:D3}_{mat.TrussMat.Replace("-", "").ToLowerInvariant()}",
                SchemeLabel: $"LHS抽样 #{i + 1:D2}（{mat.Label} · {target.UpperB:0.#}×{target.UpperH:0.#}×{target.UpperT:0.#} · {liveLoadKg:0}kg/{windPa:0}Pa）",
                Target: target,
                Corrosion: actualCorr));
        }

        return specs;
    }

    public static async Task<LhsDoeBatchRunSummary> RunBatchAsync(
        EngineeringDatabaseService db,
        int sampleCount,
        string solverExecutablePath,
        IReadOnlyList<string> protectedPaths,
        int seed = 20261203,
        Func<ApdlBatchRequest, CancellationToken, Task<ApdlBatchRunResult>>? customRunner = null,
        Action<string>? onProgress = null,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(db);
        var specs = GenerateLatinHypercubeTargets(sampleCount, seed);
        var sw = System.Diagnostics.Stopwatch.StartNew();

        var succeeded = 0;
        var cacheSkipped = 0;
        var failed = 0;

        foreach (var spec in specs)
        {
            cancellationToken.ThrowIfCancellationRequested();

            var cached = db.TryFindCachedSample(spec.Target, spec.Corrosion, FiveDomainApdlVerificationService.ReviewedTemplateSha256);
            if (cached is not null)
            {
                cacheSkipped++;
                onProgress?.Invoke($"[{spec.Index}/{specs.Count}] SKIP(已缓存 #{cached.Id}) {spec.SchemeLabel}");
                continue;
            }

            onProgress?.Invoke($"[{spec.Index}/{specs.Count}] SOLVING {spec.SchemeLabel} ...");
            var req = new FiveDomainVerificationRequest(
                CaseLabel: spec.CaseLabel,
                SchemeLabel: spec.SchemeLabel,
                ScenarioTag: "LHS_DOE_BATCH",
                TargetParameters: spec.Target,
                CorrosionLevel: spec.Corrosion,
                ResolutionSource: "lhs_doe_sampler",
                IncludeModal: false,
                RenderContours: false,
                ModalPrestressed: false,
                IncludeFatigue: true,
                FatigueWorkClass: "E4",
                IncludeShellContours: false);

            var report = await FiveDomainApdlVerificationService.VerifyAsync(
                req,
                solverExecutablePath,
                protectedPaths,
                customRunner: customRunner,
                cancellationToken: cancellationToken,
                includeDeterministicPostDiagnosis: false,
                experienceDb: db,
                allowFingerprintCache: false,
                databaseSourceKind: "lhs_doe",
                projectId: "LHS_DOE");

            if (report.Succeeded)
            {
                succeeded++;
                onProgress?.Invoke(
                    $"[{spec.Index}/{specs.Count}] OK ({report.ElapsedMs / 1000.0:0.0}s) | Mass={report.MassTotalKg:0.0}kg | LC2={report.Lc2StressMpa:0.0}MPa/{report.Lc2DeflectionMm:0.00}mm | {(report.CompliancePassed ? "PASS" : "FAIL")}");
            }
            else
            {
                failed++;
                onProgress?.Invoke($"[{spec.Index}/{specs.Count}] FAIL: {report.ErrorMessage}");
            }
        }

        sw.Stop();
        var summary = db.GetSummary();
        return new LhsDoeBatchRunSummary(
            RequestedCount: specs.Count,
            SucceededCount: succeeded,
            CacheSkippedCount: cacheSkipped,
            FailedCount: failed,
            TotalElapsedMs: sw.ElapsedMilliseconds,
            MeanMassErrPct: summary.MeanMassErrPct,
            MeanLc2StressErrPct: summary.MeanLc2StressErrPct,
            MeanLc2DeflErrPct: summary.MeanLc2DeflErrPct,
            DatabasePath: db.DatabasePath);
    }
}
