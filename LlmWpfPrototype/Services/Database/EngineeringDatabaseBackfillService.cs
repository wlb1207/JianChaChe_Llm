using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Database;

/// <summary>
/// Real-data backfill engine for EngineeringDatabaseService:
/// 1. Ingests verified baseline + 8 calibrated scenarios (S01..S08) + 12 efficiency matrix points (P01..P17)
///    from Config/five-domain-design-calibration.json and populates classic CBR design_cases;
/// 2. Recursively scans local ANSYS run directories (default E:\ANSYS_APDL_Workspace\runs) for real
///    metrics.csv + model.dat + fatigue_elem_stress.csv runs, deduplicating strictly by param_fingerprint.
/// </summary>
public static class EngineeringDatabaseBackfillService
{
    private const double BaselineMassKg = 5587.65;

    private static readonly Regex ApdlAssignRegex = new(
        @"^\s*(?<key>[A-Z0-9_]+)\s*=\s*(?<val>[-+]?\d+(?:\.\d+)?(?:[Ee][-+]?\d+)?)\b",
        RegexOptions.Compiled | RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);

    private static readonly Regex BoxSpecRegex = new(
        @"(?<b>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})\s*[xX×*]\s*(?<t>\d(?:\.\d+)?)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    public static BackfillSummaryResult BackfillCalibrationAndLocalRuns(
        EngineeringDatabaseService db,
        string? localAnsysRunsRoot = null,
        bool includeLocalRuns = true)
    {
        ArgumentNullException.ThrowIfNull(db);

        var calAdded = 0;
        var runsAdded = 0;
        var skipped = 0;

        // 1. Backfill verified calibration JSON (Baseline + 8 scenarios + 12 efficiency sensitivity runs)
        var profile = FiveDomainCalibrationProfileLoader.Load();
        var calItems = BuildCalibrationSamplesAndCases(profile);
        foreach (var (sample, caseMeta) in calItems)
        {
            if (db.SampleExistsByFingerprint(sample.ParamFingerprint))
            {
                skipped++;
                continue;
            }

            var sid = db.UpsertFeaSample(sample);
            calAdded++;

            if (caseMeta is not null)
            {
                caseMeta.FeaSampleId = sid;
                db.UpsertDesignCase(caseMeta);
            }
        }

        // 2. Backfill real local ANSYS run folders (metrics.csv + model.dat + fatigue_elem_stress.csv)
        if (includeLocalRuns)
        {
            var runsRoot = !string.IsNullOrWhiteSpace(localAnsysRunsRoot)
                ? localAnsysRunsRoot
                : ResolveDefaultLocalAnsysRunsRoot();

            if (!string.IsNullOrWhiteSpace(runsRoot) && Directory.Exists(runsRoot))
            {
                IEnumerable<string> metricsFiles;
                try
                {
                    metricsFiles = Directory.EnumerateFiles(runsRoot, "metrics.csv", SearchOption.AllDirectories)
                        .OrderBy(p => File.GetLastWriteTimeUtc(p))
                        .ToArray();
                }
                catch
                {
                    metricsFiles = [];
                }

                var existingCaseDirs = new HashSet<string>(
                    db.QuerySamples(new FeaSampleQueryFilter { Pure4DOnly = false, Limit = 5000 })
                      .Where(s => !string.IsNullOrWhiteSpace(s.CaseDirectory))
                      .Select(s => NormalizeDirectoryPath(s.CaseDirectory)),
                    StringComparer.OrdinalIgnoreCase);

                foreach (var metricsPath in metricsFiles)
                {
                    try
                    {
                        var dir = Path.GetDirectoryName(metricsPath);
                        if (string.IsNullOrWhiteSpace(dir)) continue;

                        if (existingCaseDirs.Contains(NormalizeDirectoryPath(dir)))
                        {
                            skipped++;
                            continue;
                        }

                        var folderName = Path.GetFileName(dir);
                        var parentFolderName = Path.GetFileName(Path.GetDirectoryName(dir) ?? string.Empty);
                        if (IsDevScratchRunFolder(folderName) ||
                            (!string.Equals(Path.GetDirectoryName(dir), runsRoot, StringComparison.OrdinalIgnoreCase) &&
                             IsDevScratchRunFolder(parentFolderName)))
                        {
                            continue;
                        }

                        if (!TryParseLocalAnsysRun(dir, metricsPath, out var sample, out var hotspots))
                        {
                            continue;
                        }

                        if (db.SampleExistsByFingerprint(sample.ParamFingerprint))
                        {
                            skipped++;
                            continue;
                        }

                        FiveDomainSurrogatePrediction? preInsertPred = null;
                        var trainingCountBefore = 0;
                        if (sample.Lc2StressMpa > 5.0 && sample.Lc2DeflectionMm > 1.0)
                        {
                            // Evaluate strictly out-of-sample PI-GP BEFORE inserting the new sample (zero leakage!)
                            var sumBefore = db.GetSummary();
                            trainingCountBefore = sumBefore.Pure4DSamples > 0 ? sumBefore.Pure4DSamples : sumBefore.TotalSamples;
                            preInsertPred = FiveDomainSurrogateModelService.Predict(
                                sample.ToParameterTarget(),
                                sample.CorrosionLevel,
                                historicalRecords: null,
                                experienceDb: db,
                                useExperienceDb: true);
                        }

                        var sid = db.UpsertFeaSample(sample, hotspots);
                        runsAdded++;
                        existingCaseDirs.Add(NormalizeDirectoryPath(dir));
                        // Log out-of-sample PI-GP surrogate accuracy against this real ANSYS run
                        if (sid > 0 && preInsertPred is not null)
                        {
                            var actualLc7 = Math.Max(sample.ShellLc7P35StressMpa, sample.ShellLc7P17StressMpa);
                            db.RecordSurrogateCalibrationLog(new SurrogateCalibrationLogRecord
                            {
                                SampleId = sid,
                                TrainingSampleCount = trainingCountBefore,
                                TrussMaterialCode = sample.TrussMaterialCode,
                                PredMassKg = preInsertPred.MassTotalKg,
                                ActualMassKg = sample.MassTotalKg,
                                PredLc2StressMpa = preInsertPred.Lc2StressMpa,
                                ActualLc2StressMpa = sample.Lc2StressMpa,
                                PredLc2DeflMm = preInsertPred.Lc2DeflectionMm,
                                ActualLc2DeflMm = sample.Lc2DeflectionMm,
                                PredLc7StressMpa = preInsertPred.WalkwayEvaluation.GoverningStressMpa,
                                ActualLc7StressMpa = actualLc7,
                                ErrMassPct = EngineeringDatabaseService.ComputeRelErrPct(preInsertPred.MassTotalKg, sample.MassTotalKg),
                                ErrLc2StressPct = EngineeringDatabaseService.ComputeRelErrPct(preInsertPred.Lc2StressMpa, sample.Lc2StressMpa),
                                ErrLc2DeflPct = EngineeringDatabaseService.ComputeRelErrPct(preInsertPred.Lc2DeflectionMm, sample.Lc2DeflectionMm),
                                ErrLc7Pct = actualLc7 > 1.0
                                    ? EngineeringDatabaseService.ComputeRelErrPct(preInsertPred.WalkwayEvaluation.GoverningStressMpa, actualLc7)
                                    : 0.0,
                                CreatedAtUtc = sample.CreatedAtUtc
                            });
                        }
                    }
                    catch
                    {
                        // Skip malformed or partial scratch run folders gracefully
                    }
                }
            }
        }

        var totalAfter = db.GetSummary().TotalSamples;
        var msg = $"回填完成：标定库新增 {calAdded} 条，本机实算目录新增 {runsAdded} 条，指纹去重跳过 {skipped} 条，库内现存样本总计 {totalAfter} 条。";
        return new BackfillSummaryResult(calAdded, runsAdded, skipped, totalAfter, msg);
    }

    public static string? ResolveDefaultLocalAnsysRunsRoot()
    {
        var candidates = new[]
        {
            @"E:\ANSYS_APDL_Workspace\runs",
            @"D:\ANSYS_APDL_Workspace\runs"
        };
        return candidates.FirstOrDefault(Directory.Exists);
    }

    private static List<(FeaSampleRecord Sample, DesignCaseRecord? CaseMeta)> BuildCalibrationSamplesAndCases(
        FiveDomainCalibrationProfile profile)
    {
        var results = new List<(FeaSampleRecord, DesignCaseRecord?)>();

        // 0. Baseline Q355B
        var baseTarget = new FiveDomainParameterTarget(70m, 70m, 5m, 70m, 70m, 5m, 5m, 5m, 5m, 4m, 4m, 1.0, 1600.0);
        var baseSample = BuildCalibrationSample(
            baseTarget,
            CorrosionEnvironmentLevel.Moderate,
            caseLabel: "BASE_Q355B_70x70x5",
            schemeLabel: "平台全钢母型基准（Q355B · 70×70×5 / 50×50×5 / 钢4mm）",
            scenarioTag: "BASELINE_Q355B",
            massTotal: profile.Baseline.MassTotalKg,
            massSteel: profile.Baseline.MassSteelKg,
            massPlate: profile.Baseline.MassPlateKg,
            lc1S: profile.Baseline.Lc1StressMpa,
            lc1U: profile.Baseline.Lc1DeflectionMm,
            lc2S: profile.Baseline.Lc2StressMpa,
            lc2U: profile.Baseline.Lc2DeflectionMm,
            lc2Uz: profile.Baseline.Lc2WindSwayMm,
            lc4S: profile.Baseline.Lc4StaticStressMpa,
            lc5U: profile.Baseline.Lc5LiveDeflectionMm,
            modalF1: profile.ModalFrequenciesHz.F1,
            modalF2: profile.ModalFrequenciesHz.F2,
            modalF3: profile.ModalFrequenciesHz.F3);
        var baseCase = new DesignCaseRecord
        {
            CaseCode = "CASE_BASE_Q355B",
            Title = "平台全钢基准车型（JC-GD-NG · 1600 kg / 6级风）",
            SceneTags = "全钢,Q355B,基准,1600kg,6级风",
            IsOfficialRelease = true,
            GatesPassedCount = 5,
            Notes = "原厂 SolidWorks 113 零件 / 714 实例校准母型基准。"
        };
        results.Add((baseSample, baseCase));

        // 1. 8 Calibrated Scenarios (S01..S08)
        foreach (var sc in profile.CalibratedScenarios)
        {
            var target = ParseScenarioTarget(sc, out var corr);
            var sample = BuildCalibrationSample(
                target,
                corr,
                caseLabel: sc.Tag,
                schemeLabel: sc.Title,
                scenarioTag: sc.Tag,
                massTotal: sc.MassTotalKg,
                massSteel: sc.MassTotalKg * 0.80,
                massPlate: sc.MassTotalKg * 0.20,
                lc1S: sc.Lc1StressMpa,
                lc1U: sc.Lc1DeflectionMm,
                lc2S: sc.Lc2StressMpa,
                lc2U: sc.Lc2DeflectionMm,
                lc2Uz: sc.Lc2WindSwayMm,
                lc4S: sc.Lc4StaticStressMpa,
                lc5U: sc.Lc5LiveDeflectionMm);
            var caseMeta = new DesignCaseRecord
            {
                CaseCode = $"CASE_{sc.Tag}",
                Title = sc.Title,
                SceneTags = $"{target.TrussMaterialCode},{target.EffectivePlateMaterialCode},{target.RatedLiveLoadKg:0}kg,{corr}",
                IsOfficialRelease = false,
                GatesPassedCount = sample.CompliancePassed ? 4 : 2,
                Notes = sc.EngineeringNotes
            };
            results.Add((sample, caseMeta));
        }

        // 2. 12 Efficiency Matrix Sensitivity Points (P01..P17)
        foreach (var eff in profile.EfficiencyMatrix)
        {
            var target = ParseEfficiencyTarget(eff);
            var massTotal = BaselineMassKg + eff.DeltaMassKg;
            var sample = BuildCalibrationSample(
                target,
                CorrosionEnvironmentLevel.Moderate,
                caseLabel: eff.Tag,
                schemeLabel: $"单域敏度标定 · {eff.ActionLabel}",
                scenarioTag: eff.Tag,
                massTotal: massTotal,
                massSteel: massTotal * 0.80,
                massPlate: massTotal * 0.20,
                lc1S: eff.Lc1StressMpa,
                lc1U: eff.Lc1DeflectionMm,
                lc2S: eff.Lc2StressMpa,
                lc2U: eff.Lc2DeflectionMm,
                lc2Uz: eff.Lc2WindSwayMm,
                lc4S: eff.Lc1StressMpa * 1.11,
                lc5U: profile.Baseline.Lc5LiveDeflectionMm * (eff.Lc1DeflectionMm / Math.Max(1.0, profile.Baseline.Lc1DeflectionMm)));
            results.Add((sample, null));
        }

        return results;
    }

    private static FeaSampleRecord BuildCalibrationSample(
        FiveDomainParameterTarget target,
        CorrosionEnvironmentLevel corrosion,
        string caseLabel,
        string schemeLabel,
        string scenarioTag,
        double massTotal,
        double massSteel,
        double massPlate,
        double lc1S,
        double lc1U,
        double lc2S,
        double lc2U,
        double lc2Uz,
        double lc4S,
        double lc5U,
        double modalF1 = 0.0,
        double modalF2 = 0.0,
        double modalF3 = 0.0)
    {
        var trussMat = VehicleMaterialCatalogService.GetMaterial(target.TrussMaterialCode, "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            target.TrussMaterialCode, target.PortalMaterialCode, target.GuardrailMaterialCode, target.EffectivePlateMaterialCode);
        var massPortal = 498.77;
        var massVehicle = massTotal + massPortal;
        var safety = WholeVehicleSafetyAuditService.Evaluate(target, massTotal, massVehicle, lc2S * 0.72, lc2S);
        var walkway = WalkwayPlateMechanicsService.Evaluate(target);
        var cost = VehicleMaterialCatalogService.EstimateVehicleCost(
            target, massSteel, 198.88, massPlate, massPortal, massTotal);

        var compliant =
            lc1S <= trussMat.AllowableComboAMpa + 0.5 &&
            lc2S <= trussMat.AllowableComboBMpa + 0.5 &&
            lc4S <= trussMat.AllowableComboCMpa + 0.5 &&
            lc2U <= matVal.CantileverTotalDeflectionLimitMm + 0.1 &&
            lc5U <= matVal.CantileverLiveDeflectionLimitMm + 0.1 &&
            walkway.StrengthPassed &&
            safety.OverallHardPassed;

        return new FeaSampleRecord
        {
            ParamFingerprint = EngineeringDatabaseService.ComputeParameterFingerprint(
                target, corrosion, FiveDomainApdlVerificationService.ReviewedTemplateSha256),
            SourceKind = "calibration",
            CaseLabel = caseLabel,
            SchemeLabel = schemeLabel,
            ScenarioTag = scenarioTag,
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            UpperB = target.UpperB,
            UpperH = target.UpperH,
            UpperT = target.UpperT,
            LowerB = target.LowerB,
            LowerH = target.LowerH,
            LowerT = target.LowerT,
            Col70T = target.Col70T,
            WebT = target.WebT,
            TowerT = target.TowerT,
            PlateMidT = target.PlateMidT,
            PlateIncT = target.PlateIncT,
            PlateKickT = target.EffectivePlateKickT,
            PortalTf = target.PortalTf,
            PortalTw = target.PortalTw,
            GuardrailB = target.GuardrailB,
            GuardrailT = target.GuardrailT,
            FlangeT = target.FlangeT,
            TrussMaterialCode = target.TrussMaterialCode,
            PortalMaterialCode = target.PortalMaterialCode,
            GuardrailMaterialCode = target.GuardrailMaterialCode,
            PlateMaterialCode = target.EffectivePlateMaterialCode,
            PlateMatRatio = target.PlateMatRatio,
            RatedLiveLoadKg = target.RatedLiveLoadKg,
            WindPressurePa = target.WindPressurePa,
            StandingLoadN = target.StandingLoadN,
            CorrosionLevel = corrosion,
            MassTotalKg = Math.Round(massTotal, 2),
            DeltaMassKg = Math.Round(massTotal - BaselineMassKg, 2),
            DeltaMassPct = Math.Round((massTotal - BaselineMassKg) / BaselineMassKg * 100.0, 2),
            MassSteelKg = Math.Round(massSteel, 2),
            MassPlateKg = Math.Round(massPlate, 2),
            MassPortalKg = massPortal,
            MassGuardrailKg = 198.88,
            MassVehicleKg = Math.Round(massVehicle, 2),
            Lc1StressMpa = Math.Round(lc1S, 2),
            Lc1EtaPct = Math.Round(lc1S / Math.Max(1.0, trussMat.AllowableComboAMpa) * 100.0, 2),
            Lc1DeflectionMm = Math.Round(lc1U, 3),
            Lc2StressMpa = Math.Round(lc2S, 2),
            Lc2EtaPct = Math.Round(lc2S / Math.Max(1.0, trussMat.AllowableComboBMpa) * 100.0, 2),
            Lc2DeflectionMm = Math.Round(lc2U, 3),
            Lc2WindSwayMm = Math.Round(lc2Uz, 3),
            Lc3StressMpa = Math.Round(lc1S * 1.055, 2),
            Lc3DeflectionMm = Math.Round(lc1U * 1.055, 3),
            Lc4StressMpa = Math.Round(lc4S, 2),
            Lc4EtaPct = Math.Round(lc4S / Math.Max(1.0, trussMat.AllowableComboCMpa) * 100.0, 2),
            Lc4DeflectionMm = Math.Round(lc1U * 1.11, 3),
            Lc5LiveDeflectionMm = Math.Round(lc5U, 3),
            ShellAllowableMpa = walkway.AllowableStressMpa,
            ShellLc7P35StressMpa = walkway.P35EstStressMpa,
            ShellLc7P35WrelMm = walkway.P35EstWrelMm,
            ShellLc7P17StressMpa = walkway.P17EstStressMpa,
            ShellLc7P17WrelMm = walkway.P17EstWrelMm,
            ShellLc7Passed = walkway.StrengthPassed,
            ModalF1Hz = modalF1,
            ModalF2Hz = modalF2,
            ModalF3Hz = modalF3,
            OverturningK1 = safety.KOverturningCase1,
            OverturningK2 = safety.KOverturningCase2,
            LightRailReactionKn = safety.LightRailReactionKn,
            BucklingG2EtaPct = safety.LowerChordBucklingEtaPct,
            BucklingG3EtaPct = safety.WebBucklingEtaPct,
            WholeVehicleSafetyPassed = safety.OverallHardPassed,
            EstimatedVehicleCostRmb = cost.TotalEstimatedCostRmb,
            CompliancePassed = compliant,
            ComplianceVerdict = compliant ? "全部合规（ANSYS标定基准）" : "存在超限项",
            CreatedAtUtc = new DateTime(2026, 12, 2, 0, 0, 0, DateTimeKind.Utc)
        };
    }

    private static FiveDomainParameterTarget ParseScenarioTarget(CalibratedScenarioItem sc, out CorrosionEnvironmentLevel corr)
    {
        corr = string.Equals(sc.MinCorrosionCompliance, "Severe", StringComparison.OrdinalIgnoreCase)
            ? CorrosionEnvironmentLevel.Severe
            : string.Equals(sc.MinCorrosionCompliance, "Mild", StringComparison.OrdinalIgnoreCase)
                ? CorrosionEnvironmentLevel.Mild
                : CorrosionEnvironmentLevel.Moderate;

        decimal ub = 70m, uh = 70m, ut = 5m, lb = 70m, lh = 70m, lt = 5m, c70 = 5m, wt = 5m, tt = 5m, pm = 4m, pi = 4m;
        var plateMat = "Q355B";
        var plateRatio = 1.0;
        var liveLoad = sc.Tag.Contains("2400", StringComparison.OrdinalIgnoreCase) ? 2400.0 : 1600.0;

        if (sc.DomainSpecs.TryGetValue("G1", out var g1) && TryParseBox(g1, out var b1, out var h1, out var t1))
        { ub = b1; uh = h1; ut = t1; }
        if (sc.DomainSpecs.TryGetValue("G2", out var g2) && TryParseBox(g2, out var b2, out var h2, out var t2))
        { lb = b2; lh = h2; lt = t2; }
        if (sc.DomainSpecs.TryGetValue("G2C", out var g2c) && TryParseBox(g2c, out _, out _, out var t2c))
        { c70 = t2c; }
        if (sc.DomainSpecs.TryGetValue("G3", out var g3) && TryParseBox(g3, out _, out _, out var t3))
        { wt = t3; }
        if (sc.DomainSpecs.TryGetValue("G4", out var g4) && TryParseBox(g4, out _, out _, out var t4))
        { tt = t4; }
        if (sc.DomainSpecs.TryGetValue("G6", out var g6))
        {
            if (g6.Contains("铝", StringComparison.Ordinal) || g6.Contains("5052", StringComparison.OrdinalIgnoreCase))
            {
                plateMat = "5052-H32";
                plateRatio = 0.34395;
            }
            var nums = Regex.Matches(g6, @"\d+(?:\.\d+)?")
                .Select(m => decimal.Parse(m.Value, CultureInfo.InvariantCulture))
                .Where(v => v >= 2.0m && v <= 12.0m)
                .ToArray();
            if (nums.Length >= 2 && g6.Contains("中跨", StringComparison.Ordinal))
            {
                pm = nums[0];
                pi = nums[1];
            }
            else if (nums.Length >= 1)
            {
                pm = nums[0];
                pi = nums[0];
            }
        }

        return new FiveDomainParameterTarget(
            ub, uh, ut, lb, lh, lt, c70, wt, tt, pm, pi,
            PlateMatRatio: plateRatio,
            RatedLiveLoadKg: liveLoad,
            PlateMaterialCode: plateMat,
            PlateKickT: pi);
    }

    private static FiveDomainParameterTarget ParseEfficiencyTarget(EfficiencyMatrixItem eff)
    {
        decimal ub = 70m, uh = 70m, ut = 5m, lb = 70m, lh = 70m, lt = 5m, c70 = 5m, wt = 5m, tt = 5m, pm = 4m, pi = 4m;
        var plateMat = "Q355B";
        var plateRatio = 1.0;
        var desc = eff.ParamDescription ?? string.Empty;

        if (eff.DomainId.StartsWith("G1", StringComparison.OrdinalIgnoreCase) && TryParseBox(desc, out var b1, out var h1, out var t1))
        { ub = b1; uh = h1; ut = t1; }
        else if (eff.DomainId.Equals("G2_LOWER", StringComparison.OrdinalIgnoreCase) && TryParseBox(desc, out var b2, out var h2, out var t2))
        { lb = b2; lh = h2; lt = t2; }
        else if (eff.DomainId.StartsWith("G2C", StringComparison.OrdinalIgnoreCase))
        {
            var m = Regex.Match(desc, @"COL70_T\s*=\s*(\d+(?:\.\d+)?)", RegexOptions.IgnoreCase);
            if (m.Success) c70 = decimal.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture);
        }
        else if (eff.DomainId.StartsWith("G3", StringComparison.OrdinalIgnoreCase))
        {
            var m = Regex.Match(desc, @"WEB_T\s*=\s*(\d+(?:\.\d+)?)", RegexOptions.IgnoreCase);
            if (m.Success) wt = decimal.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture);
        }
        else if (eff.DomainId.StartsWith("G4", StringComparison.OrdinalIgnoreCase))
        {
            var m = Regex.Match(desc, @"TOWER_T\s*=\s*(\d+(?:\.\d+)?)", RegexOptions.IgnoreCase);
            if (m.Success) tt = decimal.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture);
        }
        else if (eff.DomainId.StartsWith("G6", StringComparison.OrdinalIgnoreCase))
        {
            if (desc.Contains("铝", StringComparison.Ordinal) || desc.Contains("5052", StringComparison.OrdinalIgnoreCase))
            {
                plateMat = "5052-H32";
                plateRatio = 0.34395;
                pm = 5.0m;
                pi = 5.0m;
            }
            else if (desc.Contains("3.5", StringComparison.Ordinal))
            {
                pm = 3.5m;
                pi = 3.5m;
            }
        }

        return new FiveDomainParameterTarget(
            ub, uh, ut, lb, lh, lt, c70, wt, tt, pm, pi,
            PlateMatRatio: plateRatio,
            RatedLiveLoadKg: 1600.0,
            PlateMaterialCode: plateMat,
            PlateKickT: pi);
    }

    private static bool TryParseBox(string text, out decimal b, out decimal h, out decimal t)
    {
        b = h = t = 0m;
        var m = BoxSpecRegex.Match(text ?? string.Empty);
        if (!m.Success) return false;
        b = decimal.Parse(m.Groups["b"].Value, CultureInfo.InvariantCulture);
        h = decimal.Parse(m.Groups["h"].Value, CultureInfo.InvariantCulture);
        t = decimal.Parse(m.Groups["t"].Value, CultureInfo.InvariantCulture);
        return true;
    }

    public static bool TryParseLocalAnsysRun(
        string runDir,
        string metricsCsvPath,
        out FeaSampleRecord sample,
        out List<FeaFatigueHotspotRecord> hotspots)
    {
        sample = new FeaSampleRecord();
        hotspots = [];

        var metrics = ParseMetricsCsv(metricsCsvPath);
        if (!metrics.TryGetValue("mass_total", out var massTotal) || massTotal <= 500.0 ||
            !metrics.TryGetValue("lc2_smain", out var lc2S) || lc2S <= 1.0 ||
            !metrics.TryGetValue("lc2_uytip", out var lc2U) || lc2U <= 0.1)
        {
            return false;
        }

        var apdlParams = ParseApdlInputParams(runDir);
        double P(string key, double fallback) => apdlParams.TryGetValue(key, out var v) ? v : fallback;
        double M(string key, double fallback = 0.0) => metrics.TryGetValue(key, out var v) ? v : fallback;

        var ub = (decimal)Math.Round(P("UPPER_B", 70.0), 2);
        var uh = (decimal)Math.Round(P("UPPER_H", (double)ub), 2);
        var ut = (decimal)Math.Round(P("UPPER_T", 5.0), 2);
        var lb = (decimal)Math.Round(P("LOWER_B", 70.0), 2);
        var lh = (decimal)Math.Round(P("LOWER_H", (double)lb), 2);
        var lt = (decimal)Math.Round(P("LOWER_T", 5.0), 2);
        var c70 = (decimal)Math.Round(P("COL70_T", 5.0), 2);
        var wt = (decimal)Math.Round(P("WEB_T", 5.0), 2);
        var tt = (decimal)Math.Round(P("TOWER_T", 5.0), 2);
        var pm = (decimal)Math.Round(P("T_PLATE_MID", 4.0), 2);
        var pi = (decimal)Math.Round(P("T_PLATE_INC", (double)pm), 2);
        var pk = (decimal)Math.Round(P("T_PLATE_KICK", (double)pi), 2);
        var ptf = (decimal)Math.Round(P("PORTAL_TF", 7.0), 2);
        var ptw = (decimal)Math.Round(P("PORTAL_TW", 10.0), 2);
        var gb = (decimal)Math.Round(P("GUARD_B", 30.0), 2);
        var gt = (decimal)Math.Round(P("GUARD_T", 3.0), 2);
        var ft = (decimal)Math.Round(P("FLANGE_T", 20.0), 2);

        var liveMidN = P("LIVE_MID_N", 7845.32);
        var liveLoadKg = Math.Round(liveMidN / (0.5 * 9.80665), 0);
        if (liveLoadKg < 400 || liveLoadKg > 6000) liveLoadKg = 1600.0;
        var windPa = Math.Round(P("WIND_Q_PA", 125.0), 1);
        var standN = Math.Round(P("F_STAND_N", 3500.0), 0);

        var runFolderName = Path.GetFileName(runDir);
        var trussE = P("TRUSS_E", 206000.0);
        var trussRho = P("TRUSS_RHO", 7.85e-9);
        var trussMat = InferMaterialCode(trussE, trussRho, P("FAT_SIGMA_B", 490.0), isPlate: false, 1.0, 0.0, runFolderName);

        var portalRho = P("PORTAL_RHO", 7.85e-9);
        var portalMat = portalRho < 4.5e-9 ? "6061-T6" : "Q355B";

        var guardE = P("GUARD_E", trussE);
        var guardRho = P("GUARD_RHO", trussRho);
        var guardMat = InferMaterialCode(guardE, guardRho, 490.0, isPlate: false, 1.0, 0.0, null);

        var plateRatio = P("PLATE_MAT_RATIO", 1.0);
        var dkEx = P("DK_EX_OVR", plateRatio < 0.5 ? 70000.0 : 206000.0);
        var dkAllow = P("DK_ALLOW_OVR", plateRatio < 0.5 ? 120.0 : 239.9);
        var plateMat = InferMaterialCode(dkEx, plateRatio * 7.85e-9, 0.0, isPlate: true, plateRatio, dkAllow, runFolderName);

        var target = new FiveDomainParameterTarget(
            ub, uh, ut, lb, lh, lt, c70, wt, tt, pm, pi,
            PlateMatRatio: plateRatio,
            RatedLiveLoadKg: liveLoadKg,
            PortalTf: ptf,
            PortalTw: ptw,
            GuardrailT: gt,
            FlangeT: ft,
            TrussMaterialCode: trussMat,
            PortalMaterialCode: portalMat,
            GuardrailMaterialCode: guardMat,
            PlateMaterialCode: plateMat,
            GuardrailB: gb,
            WindPressurePa: windPa,
            PlateKickT: pk,
            StandingLoadN: standN);

        var corrosion = Math.Min(ut, Math.Min(lt, Math.Min(wt, tt))) >= 6.0m
            ? CorrosionEnvironmentLevel.Severe
            : CorrosionEnvironmentLevel.Moderate;

        var trussSpec = VehicleMaterialCatalogService.GetMaterial(trussMat, "Q355B");
        var plateSpec = VehicleMaterialCatalogService.GetMaterial(plateMat, "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(trussMat, portalMat, guardMat, plateMat);

        var massSteel = M("mass_steel");
        var massPlate = M("mass_plate");
        var massPortal = M("mass_portal", 498.7);
        var massGuard = M("mass_guard", 208.3);
        var massVehicle = M("mass_vehicle", massTotal + massPortal);
        var lc1S = M("lc1_smain");
        var lc1U = M("lc1_uytip");
        var lc2Uz = M("lc2_uzmax");
        var lc3S = M("lc3_smain");
        var lc3U = M("lc3_uytip");
        var lc4S = M("lc4_smain");
        var lc4U = M("lc4_uytip");
        var lc5U = M("lc5_uytip");
        var lc2Sg2 = M("lc2_sg2", lc2S * 0.72);
        var lc2Sg3 = M("lc2_sg3", lc2S);

        var shellElems = (int)Math.Round(M("shell_elems"));
        var shellAllow = M("shell_allow_mpa", plateSpec.AllowableComboAMpa);
        var shellP35 = M("shell_lc7_p35_mpa");
        var shellP35W = M("shell_lc7_p35_wrel_mm");
        var shellP17 = M("shell_lc7_p17_mpa");
        var shellP17W = M("shell_lc7_p17_wrel_mm");
        var hasShell = shellElems > 0 && (shellP35 > 0.1 || shellP17 > 0.1);
        var shellPassed = !hasShell || (shellP35 <= shellAllow + 0.5 && shellP17 <= shellAllow + 0.5);

        var safety = WholeVehicleSafetyAuditService.Evaluate(target, massTotal, massVehicle, lc2Sg2, lc2Sg3);
        var cost = VehicleMaterialCatalogService.EstimateVehicleCost(target, massSteel, massGuard, massPlate, massPortal, massTotal);

        var compliant =
            lc1S <= trussSpec.AllowableComboAMpa + 0.5 &&
            lc2S <= trussSpec.AllowableComboBMpa + 0.5 &&
            lc4S <= trussSpec.AllowableComboCMpa + 0.5 &&
            lc2U <= matVal.CantileverTotalDeflectionLimitMm + 0.1 &&
            lc5U <= matVal.CantileverLiveDeflectionLimitMm + 0.1 &&
            shellPassed &&
            safety.OverallHardPassed;

        var dirName = Path.GetFileName(runDir);
        var createdUtc = File.GetLastWriteTimeUtc(metricsCsvPath);
        var fatReport = FatigueAndModalEvaluationService.EvaluateFromVerificationOutputs(
            runDir,
            metrics,
            "E4",
            trussMat,
            portalMat);

        if (fatReport is not null)
        {
            foreach (var d in fatReport.Domains)
            {
                hotspots.Add(new FeaFatigueHotspotRecord
                {
                    DomainId = d.DomainId,
                    DomainName = d.DomainName,
                    ControllingElementId = d.ControllingElementId ?? 0,
                    ControllingLocationMm = d.ControllingLocationMm ?? string.Empty,
                    SigmaMinMpa = d.SigmaMinMpa,
                    SigmaMaxMpa = d.SigmaMaxMpa,
                    DeltaSigmaMpa = d.DeltaSigmaMpa,
                    StressRatioR = d.StressRatioR,
                    SafetyFactorK3 = d.SafetyFactorK3,
                    SafetyFactorK4 = d.SafetyFactorK4,
                    LifeTextK4 = d.FormatLifeText(d.EstimatedCyclesK4)
                });
            }
        }

        sample = new FeaSampleRecord
        {
            ParamFingerprint = EngineeringDatabaseService.ComputeParameterFingerprint(
                target, corrosion, FiveDomainApdlVerificationService.ReviewedTemplateSha256),
            SourceKind = "ansys_backfill",
            CaseLabel = dirName,
            SchemeLabel = BuildChineseEngineeringTitle(target, hasShell, dirName),
            ScenarioTag = "LOCAL_ANSYS_BACKFILL",
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            UpperB = ub,
            UpperH = uh,
            UpperT = ut,
            LowerB = lb,
            LowerH = lh,
            LowerT = lt,
            Col70T = c70,
            WebT = wt,
            TowerT = tt,
            PlateMidT = pm,
            PlateIncT = pi,
            PlateKickT = pk,
            PortalTf = ptf,
            PortalTw = ptw,
            GuardrailB = gb,
            GuardrailT = gt,
            FlangeT = ft,
            TrussMaterialCode = trussMat,
            PortalMaterialCode = portalMat,
            GuardrailMaterialCode = guardMat,
            PlateMaterialCode = plateMat,
            PlateMatRatio = plateRatio,
            RatedLiveLoadKg = liveLoadKg,
            WindPressurePa = windPa,
            StandingLoadN = standN,
            CorrosionLevel = corrosion,
            MassTotalKg = Math.Round(massTotal, 2),
            DeltaMassKg = Math.Round(massTotal - BaselineMassKg, 2),
            DeltaMassPct = Math.Round((massTotal - BaselineMassKg) / BaselineMassKg * 100.0, 2),
            MassSteelKg = Math.Round(massSteel, 2),
            MassPlateKg = Math.Round(massPlate, 2),
            MassPortalKg = Math.Round(massPortal, 2),
            MassGuardrailKg = Math.Round(massGuard, 2),
            MassVehicleKg = Math.Round(massVehicle, 2),
            Lc1StressMpa = Math.Round(lc1S, 2),
            Lc1EtaPct = Math.Round(lc1S / Math.Max(1.0, trussSpec.AllowableComboAMpa) * 100.0, 2),
            Lc1DeflectionMm = Math.Round(lc1U, 3),
            Lc2StressMpa = Math.Round(lc2S, 2),
            Lc2EtaPct = Math.Round(lc2S / Math.Max(1.0, trussSpec.AllowableComboBMpa) * 100.0, 2),
            Lc2DeflectionMm = Math.Round(lc2U, 3),
            Lc2WindSwayMm = Math.Round(lc2Uz, 3),
            Lc3StressMpa = Math.Round(lc3S, 2),
            Lc3DeflectionMm = Math.Round(lc3U, 3),
            Lc4StressMpa = Math.Round(lc4S, 2),
            Lc4EtaPct = Math.Round(lc4S / Math.Max(1.0, trussSpec.AllowableComboCMpa) * 100.0, 2),
            Lc4DeflectionMm = Math.Round(lc4U, 3),
            Lc5LiveDeflectionMm = Math.Round(lc5U, 3),
            Lc1G1StressMpa = M("lc1_sg1"),
            Lc1G2StressMpa = M("lc1_sg2"),
            Lc1G2CStressMpa = M("lc1_sg2c"),
            Lc1G3StressMpa = M("lc1_sg3"),
            Lc1G4StressMpa = M("lc1_sg4"),
            Lc2G1StressMpa = M("lc2_sg1"),
            Lc2G2StressMpa = lc2Sg2,
            Lc2G2CStressMpa = M("lc2_sg2c"),
            Lc2G3StressMpa = lc2Sg3,
            Lc2G4StressMpa = M("lc2_sg4"),
            PortalStressLc1Mpa = M("portal_s_lc1"),
            PortalStressLc2Mpa = M("portal_s_lc2"),
            PortalStressLc4Mpa = M("portal_s_lc4"),
            ShellElementCount = shellElems,
            ShellMassKg = M("shell_mass_kg"),
            ShellAllowableMpa = shellAllow,
            ShellLc1P35StressMpa = M("shell_lc1_p35_mpa"),
            ShellLc7P35StressMpa = shellP35,
            ShellLc7P35WrelMm = shellP35W,
            ShellLc7P17StressMpa = shellP17,
            ShellLc7P17WrelMm = shellP17W,
            ShellLc7P11StressMpa = M("shell_lc7_p11_mpa"),
            ShellLc7P18StressMpa = M("shell_lc7_p18_mpa"),
            ShellLc7P16StressMpa = M("shell_lc7_p16_mpa"),
            ShellLc7Passed = shellPassed,
            ModalF1Hz = M("f_mode1"),
            ModalF2Hz = M("f_mode2"),
            ModalF3Hz = M("f_mode3"),
            FatigueMinK3 = fatReport?.MinSafetyFactorK3 ?? 0.0,
            FatigueMinK4 = fatReport?.MinSafetyFactorK4 ?? 0.0,
            FatigueMaxDeltaSigmaMpa = fatReport?.MaxDeltaSigmaMpa ?? 0.0,
            FatigueControllingDomain = fatReport?.ControllingDomain?.DomainName ?? string.Empty,
            OverturningK1 = safety.KOverturningCase1,
            OverturningK2 = safety.KOverturningCase2,
            LightRailReactionKn = safety.LightRailReactionKn,
            BucklingG2EtaPct = safety.LowerChordBucklingEtaPct,
            BucklingG3EtaPct = safety.WebBucklingEtaPct,
            WholeVehicleSafetyPassed = safety.OverallHardPassed,
            EstimatedVehicleCostRmb = cost.TotalEstimatedCostRmb,
            CompliancePassed = compliant,
            ComplianceVerdict = compliant ? "全部合规（ANSYS 18.0 实算回填）" : BuildFailureVerdict(lc2S, trussSpec.AllowableComboBMpa, lc2U, matVal.CantileverTotalDeflectionLimitMm, shellPassed, safety.OverallHardPassed),
            CaseDirectory = runDir,
            ContourDispPath = File.Exists(Path.Combine(runDir, "truss_case000.png")) ? Path.Combine(runDir, "truss_case000.png") : string.Empty,
            ContourStressPath = File.Exists(Path.Combine(runDir, "truss_case001.png")) ? Path.Combine(runDir, "truss_case001.png") : string.Empty,
            CreatedAtUtc = createdUtc
        };
        return true;
    }

    private static string BuildFailureVerdict(double lc2S, double allowB, double lc2U, double limU, bool shellPass, bool safePass)
    {
        var reasons = new List<string>();
        if (lc2S > allowB + 0.5) reasons.Add($"LC2应力超限({lc2S:0.0}>{allowB:0.0})");
        if (lc2U > limU + 0.1) reasons.Add($"LC2挠度超限({lc2U:0.00}>{limU:0.0})");
        if (!shellPass) reasons.Add("LC7走道踩踏超限");
        if (!safePass) reasons.Add("倾覆/屈曲不通过");
        return reasons.Count == 0 ? "部分工况超限" : string.Join("；", reasons);
    }

    private static Dictionary<string, double> ParseMetricsCsv(string path)
    {
        var map = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
        foreach (var raw in File.ReadLines(path, Encoding.UTF8))
        {
            var line = raw.Trim();
            if (string.IsNullOrWhiteSpace(line) || line.StartsWith("metric", StringComparison.OrdinalIgnoreCase)) continue;
            var parts = line.Split(',');
            if (parts.Length < 2) continue;
            var key = parts[0].Trim();
            if (double.TryParse(parts[1].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var val))
            {
                map[key] = val;
            }
        }
        return map;
    }

    private static Dictionary<string, double> ParseApdlInputParams(string runDir)
    {
        var map = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
        var scriptPath = Path.Combine(runDir, "model.dat");
        if (!File.Exists(scriptPath))
        {
            scriptPath = Directory.EnumerateFiles(runDir, "*.inp").FirstOrDefault() ?? string.Empty;
        }
        if (string.IsNullOrWhiteSpace(scriptPath) || !File.Exists(scriptPath))
        {
            return map;
        }

        var lineCount = 0;
        foreach (var raw in File.ReadLines(scriptPath, Encoding.UTF8))
        {
            lineCount++;
            if (lineCount > 180) break;
            var m = ApdlAssignRegex.Match(raw);
            if (!m.Success) continue;
            if (double.TryParse(m.Groups["val"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var val))
            {
                map[m.Groups["key"].Value] = val;
            }
        }

        // Also apply optional params_override.mac if present
        var ovr = Path.Combine(runDir, "params_override.mac");
        if (File.Exists(ovr))
        {
            foreach (var raw in File.ReadLines(ovr, Encoding.UTF8))
            {
                var m = ApdlAssignRegex.Match(raw);
                if (!m.Success) continue;
                if (double.TryParse(m.Groups["val"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var val))
                {
                    map[m.Groups["key"].Value] = val;
                }
            }
        }

        return map;
    }

    private static string NormalizeDirectoryPath(string path)
    {
        try
        {
            return Path.GetFullPath(path.Trim()).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        }
        catch
        {
            return path.Trim().TrimEnd('\\', '/');
        }
    }

    private static string InferMaterialCode(
        double elasticModulusMpa,
        double densityTonneMm3,
        double sigmaB,
        bool isPlate,
        double plateRatio,
        double dkAllow,
        string? runFolderNameHint = null)
    {
        if (elasticModulusMpa < 100000.0 || densityTonneMm3 < 4.5e-9 || (isPlate && plateRatio < 0.55))
        {
            if (isPlate)
            {
                // Catalog exact allowA: 3003=77.7, 5052-H32=108.1 (legacy default=120.0), 5083-H116=145.3 MPa
                if (dkAllow > 1.0 && dkAllow <= 95.0) return "3003";
                if (dkAllow >= 130.0) return "5083-H116";
                return "5052-H32";
            }
            if (!string.IsNullOrWhiteSpace(runFolderNameHint) &&
                runFolderNameHint.Contains("6061", StringComparison.OrdinalIgnoreCase))
            {
                return "6061-T6";
            }
            return sigmaB >= 295.0 ? "6082-T6" : "6061-T6";
        }

        if (elasticModulusMpa < 199000.0)
        {
            return dkAllow > 1.0 && dkAllow < 145.0 ? "316L" : "304";
        }

        // APDL template writes FAT_SIGMA_B=490 for both Q355B and Q390B; default 490 -> Q355B unless folder hint says Q390.
        // Catalog exact fu: Q235B=375, Q355B=470 (APDL fatigue 490), Q390B=490, Q420B=520, Q460C=550 MPa.
        if ((isPlate && dkAllow > 1.0 && dkAllow < 180.0) || (sigmaB > 100.0 && sigmaB <= 420.0)) return "Q235B";
        if (sigmaB >= 540.0) return "Q460C";
        if (sigmaB >= 515.0) return "Q420B";
        if (!string.IsNullOrWhiteSpace(runFolderNameHint) &&
            runFolderNameHint.Contains("q390", StringComparison.OrdinalIgnoreCase))
        {
            return "Q390B";
        }
        return "Q355B";
    }

    public static bool IsDevScratchRunFolder(string? folderName)
    {
        if (string.IsNullOrWhiteSpace(folderName)) return false;
        var lower = folderName.Trim().ToLowerInvariant();
        return lower.StartsWith("verify_final", StringComparison.Ordinal) ||
               lower.StartsWith("verify_unified", StringComparison.Ordinal) ||
               lower.StartsWith("smoke_", StringComparison.Ordinal) ||
               lower.StartsWith("tmp_", StringComparison.Ordinal) ||
               lower.StartsWith("ch4_", StringComparison.Ordinal) ||
               lower.StartsWith("ch3_", StringComparison.Ordinal) ||
               lower.StartsWith("t5_", StringComparison.Ordinal) ||
               lower.StartsWith("solid186_", StringComparison.Ordinal) ||
               lower.StartsWith("mesh_", StringComparison.Ordinal);
    }

    public static string BuildChineseEngineeringTitle(FiveDomainParameterTarget target, bool hasShellLc7 = false, string? rawDirName = null)
    {
        var trussSpec = VehicleMaterialCatalogService.GetMaterial(target.TrussMaterialCode, "Q355B");
        var plateSpec = VehicleMaterialCatalogService.GetMaterial(target.EffectivePlateMaterialCode, "Q355B");
        var matTag = trussSpec.IsAluminum
            ? $"铝桁架 {trussSpec.Code}"
            : (!plateSpec.IsAluminum
                ? $"全钢 {trussSpec.Code}"
                : $"钢铝混材 {trussSpec.Code}+{plateSpec.Code}");
        var windGrade = target.WindPressurePa >= 240.0 ? "8级风" : (target.WindPressurePa >= 160.0 ? "7级风" : "6级风");
        var loadTag = $"{target.RatedLiveLoadKg / 1000.0:0.#}t/{windGrade}";
        var chordTag = $"{target.UpperB:0.#}×{target.UpperH:0.#}×{target.UpperT:0.#}";
        var extraTag = hasShellLc7 ? " · 含LC7壳板" : (rawDirName is not null && rawDirName.Contains("react", StringComparison.OrdinalIgnoreCase) ? " · 寻优实算" : string.Empty);
        return $"{matTag} · 上弦{chordTag} · {loadTag}{extraTag}";
    }

    public static string FormatDisplaySampleTitle(FeaSampleRecord s)
    {
        var lbl = (s.SchemeLabel ?? string.Empty).Trim();
        if (string.IsNullOrWhiteSpace(lbl) ||
            lbl.Contains("llm_react", StringComparison.OrdinalIgnoreCase) ||
            lbl.Contains("live_shell", StringComparison.OrdinalIgnoreCase) ||
            lbl.Contains("v5_e2e", StringComparison.OrdinalIgnoreCase) ||
            lbl.Contains("verify_", StringComparison.OrdinalIgnoreCase) ||
            lbl.Contains("case_", StringComparison.OrdinalIgnoreCase) ||
            lbl.Contains("本机历史实算 ·", StringComparison.Ordinal))
        {
            return BuildChineseEngineeringTitle(s.ToParameterTarget(), s.ShellElementCount > 0, s.CaseLabel);
        }
        return lbl;
    }

    private static string ShortenRunName(string name)
    {
        if (string.IsNullOrWhiteSpace(name)) return "ansys_run";
        var idx = name.IndexOf("-202", StringComparison.Ordinal);
        if (idx > 2) return name[..idx];
        return name.Length > 34 ? name[..34] : name;
    }
}
